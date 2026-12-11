"""Bind character registration capacity and paired skill scaling to stock Cooked consumers."""
import copy

import r71_ammo_shoot_bytecode as D
from r7_heavy_dualammo_common import vm_size
from r7_merged_cooked_common import function_export, named_export, switches_in
from sdk_cooked_character_menu_identity import _literal
from sdk_cooked_character_progression import CLASS, OWNER, _field_name, _measure, _route
from sdk.character_data_adapter import character_runtime_options

PREFIX = 'UAssetAPI.Kismet.Bytecode.'


def _expression(kind, **fields):
    return {'$type': PREFIX + f'Expressions.{kind}, UAssetAPI', **fields}


def _pointer(name, owner):
    return {'$type': PREFIX + 'KismetPropertyPointer, UAssetAPI', 'New': {
        '$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI',
        'Path': [name] if name else [], 'ResolvedOwner': owner,
    }}


def _variable(kind, name, owner):
    return _expression(kind, Variable=_pointer(name, owner))


def _assign(variable, expression):
    return _expression('EX_Let', Value=copy.deepcopy(variable['Variable']),
                       Variable=variable, Expression=expression)


def _jump_if_not(condition, address=0):
    return _expression('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=address)


def _call_math(asset, name, *args):
    indices = [-i for i, imp in enumerate(asset['Imports'], 1)
               if imp['ClassName'] == 'Function' and imp['ObjectName'] == name]
    if len(indices) != 1:
        raise ValueError(f'expected one stock import for {name}')
    return _expression('EX_CallMath', StackNode=indices[0], Parameters=list(args))


def _context(asset, object_term, term, result=None):
    return _expression('EX_Context', ObjectExpression=object_term, ContextExpression=term,
                       PropertyType=0, RValuePointer=copy.deepcopy(result or _pointer('', 0)),
                       Offset=vm_size(term, asset))


def _owner(asset, export):
    return next(index for index, item in enumerate(asset['Exports'], 1) if item is export)


def _capacity_select(asset, template, destination, selector, default, capacities, start):
    switch = copy.deepcopy(template)
    switch.update(IndexTerm=selector, DefaultTerm=default, Cases=[])
    assignment = _assign(destination, switch)
    for ordinal, capacity in capacities.items():
        case = copy.deepcopy(template['Cases'][0])
        case.update(CaseIndexValueTerm=_literal('EX_ByteConst', ordinal),
                    CaseTerm=_literal('EX_IntConst', capacity), NextOffset=0)
        switch['Cases'].append(case)
        case['NextOffset'] = start + vm_size(assignment, asset) - vm_size(default, asset)
    switch['EndGotoOffset'] = start + vm_size(assignment, asset)
    return assignment


def _current_capacity(player, capacities):
    fn = function_export(player, 'get_bag_slot_count')
    nodes = D.decode(player, fn)['nodes']
    formula = fn['ScriptBytecode'][1]
    params = formula['Expression']['Parameters']
    if (nodes[1]['address'], params[0]['Variable']['New']['Path']) != (32, ['backpack_slot_state']):
        raise ValueError('unexpected stock capacity formula')
    template, = switches_in(function_export(player, 'skill_get_bagpack_gain_BagEquip_only')['ScriptBytecode'][2])
    selector = function_export(player, 'set_skill_damage')['ScriptBytecode'][7]['AssignmentExpression']['Parameters'][0]
    local = copy.deepcopy(formula['Variable'])
    select = _capacity_select(player, template, local, copy.deepcopy(selector), params[0], capacities, 32)
    params[0] = copy.deepcopy(local)
    fn['ScriptBytecode'].insert(1, select)
    fn['ScriptBytecodeSize'] += vm_size(select, player)
    D.decode(player, fn)
    return template


def _specialties(player, roles):
    fn = function_export(player, 'set_skill_damage')
    nodes = D.decode(player, fn)['nodes']
    code = fn['ScriptBytecode']
    if ([nodes[i]['address'] for i in (7, 15, 16, 20, 48)] != [256, 436, 441, 598, 1590]
            or 'State_DEX, State_AGI' not in nodes[16]['text']):
        raise ValueError('unexpected stock skill damage formula')
    growth = 45 * len(roles)
    stock_end = 1590 + growth
    common = 598 + growth
    D.relocate(fn, 436, growth)
    pairs, bodies = [], []
    offset = stock_end
    for ordinal, (first, second) in roles.items():
        guard, jump = copy.deepcopy(code[7:9])
        guard['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
        jump['CodeOffset'] = offset
        pairs.extend([guard, jump])
        branch = copy.deepcopy(code[16:20])
        for term, stat in zip(branch[0]['Expression']['Parameters'], (first, second)):
            term['Variable']['New']['Path'] = ['State_' + stat]
        branch.append(_expression('EX_Jump', CodeOffset=common))
        offset += sum(vm_size(node, player) for node in branch)
        bodies.extend(branch)
    D.relocate(fn, stock_end, offset - stock_end)
    code[15:15] = pairs
    code[-1:-1] = bodies
    D.decode(player, fn)


def extend_ability_specialty_highlight(abilities, roles):
    """Use the stock yellow style for both registered attributes."""
    abilities = copy.deepcopy(abilities)
    if not roles:
        return abilities
    fn = function_export(abilities, 'UI_set_gain_state_color')
    D.decode(abilities, fn)
    code = fn['ScriptBytecode']
    expected = ['EX_LetValueOnPersistentFrame', 'EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']
    if [D.type_name(op) for op in code] != expected:
        raise ValueError('unexpected stock specialty highlight wrapper')
    selection = code[0]['AssignmentExpression']
    if selection['Variable']['New']['Path'] != ['Selection']:
        raise ValueError('unexpected stock specialty selection input')
    graph = function_export(abilities, 'ExecuteUbergraph_UI_layer_2_state')['ScriptBytecode']
    donors = {op['ObjectExpression']['Variable']['New']['Path'][0].removeprefix('UI_child_L2_state_'): op
              for op in graph[465:482] if D.type_name(op) == 'EX_Context'
              and op['ContextExpression'].get('VirtualFunctionName') == 'set_gain_state_color'}
    guards = [_jump_if_not(_call_math(abilities, 'NotEqual_ByteByte', copy.deepcopy(selection),
                                       _literal('EX_ByteConst', ordinal))) for ordinal in sorted(roles)]
    offset = sum(vm_size(op, abilities) for op in [*guards, *code[:-1]])
    bodies = []
    for guard, ordinal in zip(guards, sorted(roles)):
        guard['CodeOffset'] = offset
        first, second = roles[ordinal]
        body = copy.deepcopy([donors[first], donors[second], code[2]])
        offset += sum(vm_size(op, abilities) for op in body)
        bodies.extend(body)
    fn['ScriptBytecode'] = [*guards, *code[:-1], *bodies, code[-1]]
    fn['ScriptBytecodeSize'] = offset + vm_size(code[-1], abilities)
    D.decode(abilities, fn)
    return abilities


def _save_backpacks(player, save, ordinals):
    if player['Imports'][-OWNER - 1]['ObjectName'] != CLASS:
        raise ValueError('unexpected dynamic save import')
    props = named_export(save, CLASS)['LoadedProperties']
    data = named_export(save, 'Default__' + CLASS)['Data']
    for field, element, target in (('bag_index_array', 'IntProperty', '_target'),
                                   ('EQ_backpack_array', 'StructProperty', '_target_character')):
        donor = next(item for item in props if item['Name'] == field + '_AYA')
        if donor['SerializedType'] != 'ArrayProperty' or donor['Inner']['SerializedType'] != element:
            raise ValueError(f'unexpected saved type for {field}')
        default = next((item for item in data if item['Name'] == field + '_AYA'), None)
        for ordinal in ordinals:
            name = _field_name(field, ordinal)
            if any(item['Name'] == name for item in props + data):
                raise ValueError(f'duplicate bag field: {name}')
            prop = copy.deepcopy(donor)
            prop['Name'] = prop['Inner']['Name'] = name
            props.append(prop)
            if default is not None:
                value = copy.deepcopy(default)
                value.update(Name=name, Value=[], DummyStruct=None)
                data.append(value)
            for asset in (player, save):
                if name not in asset['NameMap']:
                    asset['NameMap'].append(name)
        for prefix in ('GSS_', 'SSS_'):
            for suffix in ('', target):
                name = prefix + field + suffix
                fn = function_export(player, name)
                ret, end = _measure(player, fn, name)
                _route(fn, field, ordinals, ret, end)
                D.decode(player, fn)


def _target_capacity(menu, template, capacities):
    fn = function_export(menu, 'get_bag_count')
    nodes = D.decode(menu, fn)['nodes']
    code = fn['ScriptBytecode']
    if len(code) != 7 or nodes[0]['text'] != 'player_REF.item_update_bag_count()':
        raise ValueError('unexpected stock backpack count function')
    owner = _owner(menu, fn)
    int_field = next(p for p in fn['LoadedProperties'] if p['Name'] == 'bag_count_max')
    array_field = next(p for p in function_export(menu, 'EQ_update_suit_gain_show')['LoadedProperties']
                       if p['Name'] == 'EQ_suit_count')
    locals_by_name = {}
    for key, don in (('index', int_field), ('count', int_field), ('item', int_field), ('length', int_field),
                     ('indices', array_field)):
        name = 'G2SDK_Backpack_' + key
        prop = copy.deepcopy(don)
        prop['Name'], prop['PropertyFlags'] = name, 'CPF_None'
        if 'Inner' in prop:
            prop['Inner']['Name'] = name
        fn['LoadedProperties'].append(prop)
        menu['NameMap'].append(name)
        locals_by_name[key] = _variable('EX_LocalVariable', name, owner)
    index, count, item, length, indices = (locals_by_name[key] for key in ('index', 'count', 'item', 'length', 'indices'))
    current, maximum = (copy.deepcopy(code[i]['Variable']) for i in (2, 3))
    full = copy.deepcopy(code[4]['VariableExpression'])
    check = function_export(menu, 'UI_check_combo_character')['ScriptBytecode'][0]['AssignmentExpression']
    current_role, inspected = copy.deepcopy(check['Parameters'])
    player = copy.deepcopy(current_role['ObjectExpression'])
    child_owner = next(-n for n, imp in enumerate(menu['Imports'], 1) if imp['ObjectName'] == 'Player_BP_Child_C')
    for name in ('item_load_bag_array_target', 'bag_index_array_target_cache'):
        if name not in menu['NameMap']:
            menu['NameMap'].append(name)
    target_cache = _variable('EX_InstanceVariable', 'bag_index_array_target_cache', child_owner)
    array_lib = function_export(menu, 'get_a_empty_bag_slot_index')['ScriptBytecode']
    size_call = copy.deepcopy(array_lib[7]['Expression']['ContextExpression'])
    size_call['Parameters'] = [indices]
    get_call = copy.deepcopy(array_lib[13]['ContextExpression'])
    get_call['Parameters'] = [indices, index, item]
    array_context = array_lib[13]['ObjectExpression']
    zero = _literal('EX_IntConst', 0)
    one = _literal('EX_IntConst', 1)
    math = lambda name, *args: _call_math(menu, name, *args)
    target_capacities = dict.fromkeys(range(6), 0) | capacities
    capacity = _capacity_select(menu, template, maximum, inspected, zero, target_capacities, 0)
    skip_unregistered = _jump_if_not(math('GreaterEqual_IntInt', maximum, one))
    # When inspecting the active role, use the live stock calculation with bonuses.
    inspect_other = _jump_if_not(math('EqualEqual_ByteByte', current_role, inspected))
    to_stock = _expression('EX_Jump', CodeOffset=0)
    load = _context(menu, player, _expression('EX_LocalVirtualFunction',
                                             VirtualFunctionName='item_load_bag_array_target',
                                             Parameters=[inspected]))
    initialize = [load, _assign(indices, _context(menu, player, target_cache, target_cache['Variable'])),
                  _assign(length, _context(menu, array_context, size_call, length['Variable'])),
                  _assign(index, zero), _assign(count, zero)]
    check_length = _jump_if_not(math('Less_IntInt', index, length))
    skip_empty = _jump_if_not(math('GreaterEqual_IntInt', item, zero))
    advance = _assign(index, math('Add_IntInt', index, one))
    restart = _expression('EX_Jump', CodeOffset=0)
    use_target = [_assign(current, count),
                  _expression('EX_LetBool', VariableExpression=full,
                              AssignmentExpression=math('GreaterEqual_IntInt', count, maximum)),
                  code[5]]
    prelude = [capacity, skip_unregistered, inspect_other, to_stock, *initialize, check_length,
               _context(menu, array_context, get_call), skip_empty, _assign(count, math('Add_IntInt', count, one)),
               advance, restart, *use_target]
    addr = {}
    width = 0
    for op in prelude:
        addr[id(op)] = width
        width += vm_size(op, menu)
    for jump, target in ((skip_unregistered, width), (inspect_other, addr[id(load)]),
                         (to_stock, width), (check_length, addr[id(use_target[0])]),
                         (skip_empty, addr[id(advance)]), (restart, addr[id(check_length)])):
        jump['CodeOffset'] = target
    code[:0] = copy.deepcopy(prelude)
    fn['ScriptBytecodeSize'] += width
    D.decode(menu, fn)


def extend_character_runtime_registration(player, save, backpack, roles):
    """Apply declared roles, preserving stock routes and undeclared roles."""
    options = {}
    for ordinal, role in sorted(roles.items()):
        if type(ordinal) is not int or not 6 <= ordinal <= 254:
            raise ValueError('invalid registered character ordinal')
        options[ordinal] = character_runtime_options(str(ordinal), role)
    caps = {ordinal: role['backpackCapacity'] for ordinal, role in options.items() if 'backpackCapacity' in role}
    specialty = {ordinal: role['skillSpecialties'] for ordinal, role in options.items() if 'skillSpecialties' in role}
    player, save, backpack = copy.deepcopy((player, save, backpack))
    if caps:
        if save is None or backpack is None:
            raise ValueError('backpackCapacity requires dynamic save and backpack source assets')
        template = _current_capacity(player, caps)
        _save_backpacks(player, save, list(caps))
        _target_capacity(backpack, template, caps)
    if specialty:
        _specialties(player, specialty)
    return player, save, backpack
