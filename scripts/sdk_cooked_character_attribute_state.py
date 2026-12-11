"""Extend stock attribute allocation transactions and their dynamic save fields."""
import copy

import r71_ammo_shoot_bytecode as D
from r7_merged_cooked_common import function_export, named_export
from sdk_cooked_character_progression import CLASS, OWNER, _field_name, _pair, _paths

STATS = ('STR', 'AGI', 'VIT', 'DEX', 'INT', 'POW')
GAINS = tuple(f'State_{key}_gain' for key in STATS)
POINTS = ('Point_state_current', 'Point_state_total')
ROUTES = {
    'GSS_State_gain_all': GAINS, 'GSS_State_gain_all_target': GAINS,
    **{f'SSS_State_gain_{key}{suffix}': (f'State_{key}_gain',)
       for key in STATS for suffix in ('', '_target')},
    **{f'{prefix}_{field}{suffix}': (field,) for field in POINTS
       for prefix, suffix in (('GSS', ''), ('GSS', '_check'), ('SSS', ''), ('SSS', '_character'))},
    'GSS_Point_state_current_target': (POINTS[0],),
    'SSS_Point_state_current_target': (POINTS[0],),
}


def _extend_route(player, name, fields, ordinals):
    fn = function_export(player, name)
    code = fn['ScriptBytecode']
    nodes = D.decode(player, fn)['nodes']
    body_size = 49 * len(fields) + 5
    old_return = 275 + 6 * body_size - 5  # Last stock arm falls through to Return.
    old_end = old_return + 2
    if (fn['ScriptBytecodeSize'], code[12]['CodeOffset'], nodes[-1]['address']) != (
        old_end + 1, old_return, old_end
    ):
        raise ValueError(f'{name}: unexpected stock return or layout')
    for ordinal in range(6):
        guard, jump = code[2*ordinal:2*ordinal+2]
        if (guard['AssignmentExpression']['Parameters'][1]['Value'] != ordinal
                or jump['CodeOffset'] != 275 + ordinal * body_size):
            raise ValueError(f'{name}: unexpected stock ordinal {ordinal}')
    donor = code[13:13+len(fields)]
    if any(n['size'] != 49 or n['kind'] != 'EX_Let' for n in nodes[13:13+len(fields)]):
        raise ValueError(f'{name}: unexpected stock assignments')
    growth = 45 * len(ordinals)
    arms, bodies = [], []
    for slot, ordinal in enumerate(ordinals):
        arms.extend(_pair(code, ordinal, old_end + growth + slot * body_size))
        for field, assignment in zip(fields, donor):
            op = copy.deepcopy(assignment)
            expected_refs = 2 if name.startswith('GSS_') else 3
            if _paths(op, [field + '_AYA'], _field_name(field, ordinal)) != expected_refs:
                raise ValueError(f'{name}: donor is missing the expected saved field {field}')
            bodies.append(op)
        jump = copy.deepcopy(code[12])
        jump['CodeOffset'] = old_return + growth
        bodies.append(jump)
    D.relocate(fn, 270, growth)
    D.relocate(fn, old_end + growth, len(ordinals) * body_size)
    code[12:12] = arms
    code[-1:-1] = bodies
    D.decode(player, fn)


def extend_character_attributes(player, save, points_by_ordinal):
    """Keep each registered role's allocation and saved gains independent."""
    for ordinal, points in points_by_ordinal.items():
        if type(ordinal) is not int or not 6 <= ordinal <= 254:
            raise ValueError('invalid attribute state ordinal')
        if type(points) is not int or not 0 <= points <= 2**31 - 1:
            raise ValueError('starting attribute points must be a non-negative int32')
    player, save = copy.deepcopy((player, save))
    if not points_by_ordinal:
        return player, save
    if player['Imports'][-OWNER - 1]['ObjectName'] != CLASS:
        raise ValueError('unexpected dynamic save import')
    ordinals = sorted(points_by_ordinal)
    props = named_export(save, CLASS)['LoadedProperties']
    cdo = named_export(save, 'Default__' + CLASS)['Data']
    by_name, defaults = ({p['Name']: p for p in items} for items in (props, cdo))
    for field in (*POINTS, *GAINS):
        donor = by_name[field + '_AYA']
        point_field = field in POINTS
        if donor['SerializedType'] != ('IntProperty' if point_field else 'FloatProperty'):
            raise ValueError(f'{field}: unexpected saved property type')
        default = defaults[field + '_AYA' if point_field else 'HP_current_AYA']
        for ordinal in ordinals:
            name = _field_name(field, ordinal)
            if name in by_name or name in defaults:
                raise ValueError(f'repeated attribute field {name}')
            prop, value = copy.deepcopy((donor, default))
            prop['Name'] = value['Name'] = name
            value['Value'] = points_by_ordinal[ordinal] if point_field else '+0'
            props.append(prop)
            cdo.append(value)
            for asset in (player, save):
                if name not in asset['NameMap']:
                    asset['NameMap'].append(name)
    for name, fields in ROUTES.items():
        _extend_route(player, name, fields, ordinals)
    return player, save
