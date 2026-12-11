"""Publish current-character talent ranks after native reads and committed learning."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, TALENT_LEVEL
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _finish_code, _import, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _prop
from scripts.sdk_cooked_runtime_state import (
    _INPUT, _int, _local_call, _map_call, _property, _register_function, _return,
)


GRAPH = 'ExecuteUbergraph_Player_BP_Child'
PUBLISH = 'G2SDKPublishTalentLevels'
LOADS = (
    'let Spell_map_LOCO := CallFunc_GSS_Spell_map_save_data_Spell_map_save_data',
    'let Spell_map_LOCO := CallFunc_GSS_Spell_map_save_data_Spell_map_save_data_1',
)
SAVE = 'SSS_Spell_map_save_data(GG_save_D, Spell_map_LOCO)'


def extend_talent_level_events(asset, bindings):
    if not bindings:
        return asset

    result = deepcopy(asset)
    player = _export(result, 'Player_BP_Child_C')
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    routes = {}
    for index, node in enumerate(code):
        line = render(result, node)
        if line in (*LOADS, SAVE):
            if line in routes:
                raise ValueError('talent.level: ambiguous native rank transaction')
            routes[line] = index
    if set(routes) != {*LOADS, SAVE}:
        raise ValueError('talent.level: native rank-load or rank-save site changed')
    saved = routes[SAVE] + 1
    if render(result, code[saved]) != 'save_D_slot_loco_end(player_ID)':
        raise ValueError('talent.level: native rank-save commit changed')

    donor = _prop(_export(result, 'Load_S_Slot_Loco'), 'Slot_ID', 'IntProperty')
    flag = _prop(graph, 'CallFunc_IsLocallyControlled_ReturnValue_225', 'BoolProperty')
    function, index = _register_function(result, player, PUBLISH, [_property(donor, 'ChangedRow', _INPUT)])
    dispatch = _Dispatch(result, function, _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty'),
                         component_name='G2SDKTalentLevelComponent')
    key = dispatch.declare(donor, 'G2SDKTalentRow')
    level = dispatch.declare(donor, 'G2SDKTalentLevel')
    found = dispatch.declare(flag, 'G2SDKTalentLevelFound')
    changed = _var('ChangedRow', index, local=True)
    ranks = _inherited(result, 'Spell_map_LOCO')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    equal = dispatch._ref('EqualEqual_IntInt', math)
    either = dispatch._ref('BooleanOR', math)
    dispatch.required.update((_import(result, 'Map_Find'), _import(result, 'Default__BlueprintMapLibrary')))

    def matches(row):
        return _op('EX_CallMath', StackNode=equal, Parameters=[deepcopy(changed), _int(row)])

    done = dispatch.scope()
    dispatch.names.add('IsLocallyControlled')
    done.append(dispatch.guard(_op('EX_VirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[])))
    for component, subscriptions in bindings.items():
        missing, component_class = dispatch.bind_component(component)
        for name, row in sorted(subscriptions.items()):
            other = dispatch.guard(_op('EX_CallMath', StackNode=either, Parameters=[matches(0), matches(row)]))
            query = _map_call(result, 'Map_Find', [deepcopy(ranks), deepcopy(key), deepcopy(level)], found['Variable'])
            dispatch.body.extend([
                _assign(deepcopy(key), _int(row)),
                _assign(deepcopy(level), _int(0)),
                _assign(deepcopy(found), query, 'EX_LetBool'),
            ])
            callback = dispatch.component_call(component_class, GAMEPLAY_EVENTS[TALENT_LEVEL],
                                               [_op('EX_StringConst', Value=name), level])
            dispatch.body.append(_context(deepcopy(dispatch.local), callback, None))
            dispatch.skip_to([other])
        dispatch.skip_to([missing])
    dispatch.skip_to(done)
    dispatch.offsets(0)
    _finish_code(function, [*dispatch.body, _return(), _op('EX_EndOfScript')])

    original = capture_graph(result, GRAPH)
    inserts = {routes[line] + 1: _local_call(index, _int(0)) for line in LOADS}
    inserts[saved + 1] = _local_call(index, _inherited(result, 'Add_Spell_type'))
    for location in sorted(inserts, reverse=True):
        code.insert(location, inserts[location])
    graph['CreateBeforeSerializationDependencies'].append(index)
    relocate_graph(result, GRAPH, original)
    if not audit_graph(result, PUBLISH)['exact']:
        raise ValueError('talent.level: generated rank notification graph failed audit')
    return result
