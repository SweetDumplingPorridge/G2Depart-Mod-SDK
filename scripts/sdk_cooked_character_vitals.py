"""Pure, exact-bytecode adapters for registered character vitals and AI names.

Only native six-way accessors with the verified assignment template are edited.
This does not repair quest input locks, replenish HP, invent armor equipment,
or adapt AI_VIP policies. Inherited AI EXP accessors and other unprovided parent
assets remain outside this adapter's evidence and must be tracked separately.
"""
from copy import deepcopy
import math

from scripts import r71_ammo_shoot_bytecode as D
from scripts.sdk_cooked_character_menu_identity import _name_switches


ATTRIBUTES = tuple('State_' + stat + '_gain' for stat in ('STR', 'AGI', 'VIT', 'DEX', 'INT', 'POW'))
PLAYER_ROUTES = {
    **{prefix + '_Armor_current': ('Armor_current',) for prefix in ('GSS', 'SSS')},
    **{prefix + '_AI_HP_current_cache': ('AI_HP_current',) for prefix in ('GSS', 'SSS')},
    **{prefix + '_AI_armor_current_cache': ('AI_armor_current',) for prefix in ('GSS', 'SSS')},
    'SSS_LV_current_character': ('LV_current',),
    'SSS_EXP_current_character': ('EXP_current',),
}
COMPANION_ROUTES = {
    **{prefix + '_' + field: (field,) for prefix in ('GSS', 'SSS')
       for field in ('LV_current', 'HP_current', 'Armor_current')},
    'GSS_State_gain_all': ATTRIBUTES,
    **{'SSS_State_gain_' + stat: ('State_' + stat + '_gain',)
       for stat in ('STR', 'AGI', 'VIT', 'DEX', 'INT', 'POW')},
}
PENDING_ROUTES = ('AI inherited EXP accessors', 'AI_VIP_event_selecter policy',
                  'HP initialization and save migration runtime acceptance', 'quest input locks')


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _export(asset, name):
    matches = [e for e in asset.get('Exports', ()) if e.get('ObjectName') == name]
    _require(len(matches) == 1, 'expected one export: ' + name)
    return matches[0]


def _field(field, ordinal):
    return f'G2SDK_{field}_{ordinal:03d}'


def _roles(roles):
    _require(isinstance(roles, dict), 'roles must be a mapping')
    for ordinal, role in roles.items():
        _require(type(ordinal) is int and 6 <= ordinal <= 254, 'invalid role ordinal')
        _require(isinstance(role, dict), 'role must be a mapping')
        _require(isinstance(role.get('displayName'), str) and bool(role['displayName'].strip()),
                 'role displayName is required')
        _require(type(role.get('LV_current')) is int and role['LV_current'] > 0, 'invalid LV default')
        for field in ('EXP_current', 'HP_current', 'Armor_current'):
            value = role.get(field)
            _require(type(value) in (int, float) and math.isfinite(value)
                     and (value > 0 if field == 'HP_current' else value >= 0),
                     'invalid default: ' + field)
    return sorted(roles)


def _add_save_fields(save, roles):
    props = _export(save, 'GG_save_D_C')['LoadedProperties']
    defaults = _export(save, 'Default__GG_save_D_C')['Data']
    by_name, values = ({x['Name']: x for x in items} for items in (props, defaults))
    _require(len(by_name) == len(props) and len(values) == len(defaults), 'duplicate save fields')
    required = ('LV_current', 'EXP_current', 'HP_current', 'Armor_current',
                'AI_HP_current', 'AI_armor_current', *ATTRIBUTES)
    for field in required:
        donor = by_name.get(field + '_AYA')
        _require(donor is not None, 'missing save field donor: ' + field)
        for ordinal in sorted(roles):
            name = _field(field, ordinal)
            if name in by_name:
                _require(by_name[name]['SerializedType'] == donor['SerializedType'],
                         'existing field type mismatch: ' + name)
                continue
            # LV/EXP/HP/attributes belong to existing registration. Never invent
            # their defaults or mask a missing upstream progression adapter.
            _require(field in ('Armor_current', 'AI_HP_current', 'AI_armor_current'),
                     'missing registered save field: ' + name)
            _require(donor['SerializedType'] == 'FloatProperty', 'unexpected vitals field type')
            prop = deepcopy(donor)
            prop['Name'] = name
            props.append(prop)
            by_name[name] = prop
            donor_value = values.get(field + '_AYA')
            _require(donor_value is not None, 'missing save default donor: ' + field)
            item = deepcopy(donor_value)
            item['Name'] = name
            default_field = 'HP_current' if field == 'AI_HP_current' else 'Armor_current'
            value = float(roles[ordinal][default_field])
            item['Value'] = '+0' if value == 0 else value
            defaults.append(item)
            values[name] = item
            if name not in save['NameMap']:
                save['NameMap'].append(name)


def _replace_field(asset, node, field, ordinal):
    hits = 0
    for pointer in D.C.walk(node):
        if not isinstance(pointer, dict) or pointer.get('Path') != [field + '_AYA']:
            continue
        owner = pointer.get('ResolvedOwner')
        _require(type(owner) is int and owner < 0
                 and asset['Imports'][-owner - 1]['ObjectName'] == 'GG_save_D_C',
                 'unexpected save field owner')
        pointer['Path'] = [_field(field, ordinal)]
        hits += 1
    _require(hits in (2, 3), 'missing or ambiguous donor field: ' + field)


def _extend_route(asset, name, fields, ordinals):
    fn = _export(asset, name)
    decoded = D.decode(asset, fn)  # Never use approximate addresses to mutate.
    code, nodes = fn['ScriptBytecode'], decoded['nodes']
    _require(len(code) >= 16 and nodes[12]['address'] == 270
             and nodes[13]['address'] == 275 and D.type_name(code[12]) == 'EX_Jump'
             and D.type_name(code[-2]) == 'EX_Return' and D.type_name(code[-1]) == 'EX_EndOfScript',
             name + ': unknown six-way accessor layout or repeated extension')
    selector = 'GG_AI_friend_type' if '_AI_' in name else 'character_type'
    for index in range(6):
        guard, jump = code[index * 2:index * 2 + 2]
        _require(D.type_name(guard) == 'EX_LetBool'
                 and D.type_name(jump) == 'EX_JumpIfNot'
                 and guard['AssignmentExpression']['Parameters'][1].get('Value') == index
                 and f'NotEqual_ByteByte({selector}, {index})' in nodes[index * 2]['text'],
                 name + ': stock selector drift')
    ret, end = nodes[-2]['address'], nodes[-1]['address']
    _require(code[12]['CodeOffset'] == ret, name + ': unexpected default destination')
    donor = code[13:13 + len(fields)]
    _require(all(D.type_name(op) == 'EX_Let' and nodes[13 + i]['size'] == 49
                 for i, op in enumerate(donor)), name + ': unverified assignment donor')
    for field, op in zip(fields, donor):
        _require(field + '_AYA' in D.render(asset, op), name + ': donor field mismatch')
    # Exact stock functions either have one shared setter body or six complete
    # bodies. Reject unrelated instructions despite matching initial guards.
    expected_sizes = {327, 597} if len(fields) == 1 else {2067}
    _require(fn['ScriptBytecodeSize'] in expected_sizes, name + ': unexpected stock function size')
    body_size = 49 * len(fields) + 5
    count = len(ordinals)
    bodies, pairs = [], []
    base, new_return = end + 45 * count, ret + 45 * count
    for position, ordinal in enumerate(ordinals):
        pair = deepcopy(code[:2])
        pair[0]['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        pair[1]['CodeOffset'] = base + body_size * position
        pairs.extend(pair)
        for field, op in zip(fields, donor):
            new_op = deepcopy(op)
            _replace_field(asset, new_op, field, ordinal)
            bodies.append(new_op)
            name_field = _field(field, ordinal)
            if name_field not in asset['NameMap']:
                asset['NameMap'].append(name_field)
        jump = deepcopy(code[12])
        jump['CodeOffset'] = new_return
        bodies.append(jump)
    D.relocate(fn, 270, 45 * count)
    D.relocate(fn, end + 45 * count, body_size * count)
    code[12:12] = pairs
    code[-1:-1] = bodies
    final = D.decode(asset, fn)
    _require(final['size'] == decoded['size'] + (45 + body_size) * count,
             name + ': extended size mismatch')


def extend_character_vitals(player, companion, save, hud, roles):
    """Return player/companion/dynamicSave/aiHud copies with verified routes.

    Ordinary and AI-cache HP/armor retain their distinct native save semantics.
    Existing registered save fields and defaults are preserved. An absent
    required upstream field or an unfamiliar accessor layout raises ValueError.
    """
    ordinals = _roles(roles)
    player, companion, save, hud = deepcopy((player, companion, save, hud))
    result = dict(player=player, companion=companion, dynamicSave=save, aiHud=hud)
    if not ordinals:
        return result
    _add_save_fields(save, roles)
    for asset, routes in ((player, PLAYER_ROUTES), (companion, COMPANION_ROUTES)):
        for name, fields in routes.items():
            _extend_route(asset, name, fields, ordinals)
    fn = _export(hud, 'update_character_info')
    before = D.decode(hud, fn, native_text=True)
    _require(before['size'] == 766 and len(before['nodes']) == 15
             and before['nodes'][7]['address'] == 404,
             'unverified AI HUD name switch')
    # SetText consumes const FText&: a literal SwitchValue case leaves the
    # index's MostRecentPropertyAddress behind. Use initialized text locals.
    _name_switches(hud, 'update_character_info', (7,),
                   {ordinal: roles[ordinal]['displayName'] for ordinal in ordinals})
    D.decode(hud, fn, native_text=True)
    return result
