"""Publish changes in the original player's action state after its native Tick."""

from copy import deepcopy

from sdk.runtime import CHARACTER_ACTION_STATE, GAMEPLAY_EVENTS
from scripts.r7_heavy_dualammo_common import type_name
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op, _var
from scripts.sdk_cooked_character_speed import append_movement_refresh, native_movement_refresh
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _prop
from scripts.sdk_cooked_runtime_recovery import TICK


def extend_character_action_state(asset, handlers, *, speed_roles=()):
    if not handlers:
        return asset
    result = deepcopy(asset)
    tick = _export(result, TICK)
    graph_name = 'ExecuteUbergraph_Player_BP_Child'
    graph = _export(result, graph_name)
    code = tick['ScriptBytecode']
    if (type_name(code[0]) != 'EX_LetValueOnPersistentFrame'
            or not _entry_call(code[1], result['Exports'].index(graph) + 1, graph_name)):
        raise ValueError('character.action-state: native Tick wrapper changed')
    layout = capture_graph(result, TICK)
    pawn = _export(result, 'Player_BP_Child_C')
    number = _prop(graph, '___int_Variable_55', 'IntProperty')
    name = 'G2SDKActionStatePublished'
    if any(prop['Name'] == name for prop in pawn['LoadedProperties']):
        raise ValueError('character.action-state: already installed')
    pawn['LoadedProperties'].append(dict(deepcopy(number), Name=name, PropertyFlags='CPF_Transient'))
    published = _var(name, result['Exports'].index(pawn) + 1)
    component = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, tick, component, component_name='G2SDKActionStateComponent')
    dispatch.names.add(name)
    state = dispatch.declare(number, 'G2SDKActionState')
    key = dispatch.declare(number, 'G2SDKActionStateKey')
    refresh = native_movement_refresh(result) if set(handlers).intersection(speed_roles) else None
    if refresh is not None:
        previous = dispatch.declare(number, 'G2SDKActionStatePrevious')
    owner_role = _inherited(result, 'character_type')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')

    def const(value):
        return _op('EX_IntConst', Value=value)

    def compute(function, *args):
        return _op('EX_CallMath', StackNode=dispatch._ref(function, math), Parameters=deepcopy(list(args)))

    bypass = dispatch.scope()
    bypass.append(dispatch.guard(_op('EX_LocalVirtualFunction', VirtualFunctionName='IsLocallyControlled',
                                     Parameters=[])))
    current = const(0)
    for value, flag in ((2, 'Is_down/GetUp_anim'), (1, 'Is_down?'), (3, 'Is_death?')):
        current = compute('SelectInt', const(value), current, _inherited(result, flag))
    dispatch.body.append(_assign(deepcopy(state), current))
    for ordinal, (cid, path) in sorted(handlers.items()):
        other = dispatch.guard(compute('EqualEqual_ByteByte', owner_role, _op('EX_ByteConst', Value=ordinal)))
        # Zero is the unobserved sentinel. Each role has four disjoint state keys.
        active_key = ordinal * 4 + 1
        dispatch.body.append(_assign(deepcopy(key), compute('Add_IntInt', const(active_key), state)))
        unchanged = dispatch.guard(compute('NotEqual_IntInt', published, key))
        missing, callback = dispatch.callback(path, GAMEPLAY_EVENTS[CHARACTER_ACTION_STATE], None,
                                               [_op('EX_StringConst', Value=cid), state])
        if ordinal in speed_roles:
            dispatch.body.append(_assign(deepcopy(previous), deepcopy(published)))
        dispatch.body.append(_assign(deepcopy(published), deepcopy(key)))
        dispatch.body.append(_context(deepcopy(dispatch.local), callback))
        if ordinal in speed_roles:
            no_refresh = [dispatch.guard(compute('EqualEqual_IntInt', state, const(0))),
                          dispatch.guard(compute('Greater_IntInt', previous, const(active_key))),
                          dispatch.guard(compute('LessEqual_IntInt', previous, const(active_key + 3))),
                          dispatch.guard(dispatch.valid(_op('EX_Self')))]
            append_movement_refresh(result, dispatch, refresh)
            dispatch.skip_to(no_refresh)
        # Successful dispatch, an unchanged state, and an absent component all resume the stock Tick.
        resume = _op('EX_Jump', CodeOffset=0)
        dispatch.body.append(resume)
        bypass.extend((unchanged, missing, resume))
        dispatch.skip_to([other])
    dispatch.body.append(_assign(deepcopy(published), const(0)))
    dispatch.skip_to(bypass)
    code[2:2] = dispatch.body
    relocate_graph(result, TICK, layout)
    dispatch.offsets(sum(expression_size(node) for node in code[:2]))
    if not audit_graph(result, TICK)['exact']:
        raise ValueError('character.action-state: relocated Tick is not exact')
    return result
