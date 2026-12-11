"""Extend the native dynamic save and level-up routes for registered talent users."""
from copy import deepcopy

import r71_ammo_shoot_bytecode as bytecode
from r7_heavy_dualammo_common import vm_size
from r7_merged_cooked_common import function_export, named_export
from sdk_cooked_character_progression import CLASS, OWNER, _field_name, _measure, _paths, _route

POINTS = ('Point_skill_current', 'Point_skill_total')
FIELD_ROUTES = {
    **{field: tuple(f'{prefix}_{field}{suffix}' for prefix in ('GSS', 'SSS') for suffix in ('', '_target'))
       for field in ('Spell_map_save_data', *(f'skill_class_count_{x}' for x in ('special', 'battle', 'survival', 'support')),
                     *(f'Floor_count_1-{end}' for end in (3, 6, 9)))},
    POINTS[0]: ('GSS_Point_skill_current', 'GSS_Point_skill_current_check', 'GSS_Point_skill_current_target',
                'SSS_Point_skill_current', 'SSS_Point_skill_current_target', 'SSS_Point_skill_current_character'),
    POINTS[1]: ('GSS_Point_skill_total', 'GSS_Point_skill_total_check', 'GSS_Point_skill_total_target',
                'SSS_Point_skill_total', 'SSS_Point_skill_total_character'),
}


def _extend_level_awards(player, fields_by_ordinal):
    fn = function_export(player, 'LV_up_get_point_all')
    code = fn['ScriptBytecode']
    nodes = bytecode.decode(player, fn)['nodes']
    if len(nodes) != 37 or nodes[34]['text'] != 'save_D_slot_loco_end(player_ID)':
        raise ValueError('unexpected stock level-up save route')
    awards = []
    for ordinal, fields in fields_by_ordinal.items():
        for field, index, parameter in ((POINTS[0], 11, 1), (POINTS[1], 18, 1),
                                        ('Point_state_current', 25, 0), ('Point_state_total', 32, 0)):
            if field not in fields:
                continue
            term = deepcopy(code[index]['Expression'])
            if _paths(term, [field + '_AYA'], _field_name(field, ordinal)) != 2:
                raise ValueError(f'unexpected native level-up formula for {field}')
            target = deepcopy(term['Parameters'][parameter])
            op = dict(code[index], Value=deepcopy(target['RValuePointer']), Variable=target, Expression=term)
            awards.append(op)
    bytecode.relocate(fn, nodes[34]['address'], sum(vm_size(op, player) for op in awards))
    code[34:34] = awards
    bytecode.decode(player, fn)


def extend_talent_character_state(player, save, starting_points):
    """Keep learned ranks, currency and tier counts independent by frozen role."""
    player, save = deepcopy((player, save))
    if not starting_points:
        return player, save
    for ordinal, value in starting_points.items():
        if type(ordinal) is not int or not 6 <= ordinal <= 254 or type(value) is not int or not 0 <= value <= 100:
            raise ValueError('invalid frozen role or starting skill points')
    if player['Imports'][-OWNER - 1]['ObjectName'] != CLASS:
        raise ValueError('unexpected dynamic save class reference')
    props = named_export(save, CLASS)['LoadedProperties']
    defaults = named_export(save, 'Default__' + CLASS)['Data']
    by_name, values = ({p['Name']: p for p in items} for items in (props, defaults))
    ordinals = sorted(starting_points)
    fields_by_ordinal = {ordinal: [*POINTS, *(field for field in ('Point_state_current', 'Point_state_total')
                         if _field_name(field, ordinal) in by_name)] for ordinal in ordinals}
    for field, routes in FIELD_ROUTES.items():
        donor = by_name[field + '_AYA']
        is_map = field == 'Spell_map_save_data'
        if donor['SerializedType'] != ('MapProperty' if is_map else 'IntProperty'):
            raise ValueError(f'invalid native field type for {field}')
        for ordinal in ordinals:
            name = _field_name(field, ordinal)
            if name in by_name:
                raise ValueError(f'duplicate talent field {name}')
            prop = dict(deepcopy(donor), Name=name)
            props.append(prop)
            if is_map:
                prop['KeyProp']['Name'] = name
                prop['ValueProp']['Name'] = name + '_Value'
                if name + '_Value' not in save['NameMap']:
                    save['NameMap'].append(name + '_Value')
            elif field in POINTS:
                defaults.append(dict(deepcopy(values[field + '_AYA']), Name=name, Value=starting_points[ordinal]))
            for asset in (save, player):
                if name not in asset['NameMap']:
                    asset['NameMap'].append(name)
        for route in routes:
            fn = function_export(player, route)
            ret, end = _measure(player, fn, route)
            _route(fn, field, ordinals, ret, end)
            bytecode.decode(player, fn)
    _extend_level_awards(player, fields_by_ordinal)
    return player, save
