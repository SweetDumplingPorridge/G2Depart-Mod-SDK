"""Route native player movement input to the registered character's component."""

from copy import deepcopy

from sdk.runtime import CHARACTER_LOCOMOTION_INPUT, CHARACTER_ROLL_REQUEST, GAMEPLAY_EVENTS
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_character_speed import append_movement_refresh, native_movement_refresh
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _prop


GRAPH = 'ExecuteUbergraph_' + PAWNS['player']


def _native_commit(asset, code, layout):
    lines = [render(asset, op) for op in code]
    dispatches = [i for i in range(1, len(code) - 3)
                  if lines[i:i + 4] == ['play_sprint_rolling()', 'pop', 'play_rolling()', 'pop']]
    if len(dispatches) != 1:
        raise ValueError('character.roll-request: native roll dispatch changed')
    choice = dispatches[0] - 1
    if (not lines[choice].startswith('if !(IsSprinting) goto ')
            or code[choice]['CodeOffset'] != layout[id(code[choice + 3])][0]):
        raise ValueError('character.roll-request: native sprint branch changed')
    address = layout[id(code[choice])][0]
    commits = [i - 1 for i, line in enumerate(lines) if line == f'goto {address}']
    if len(commits) != 1 or not lines[commits[0]].startswith('push '):
        raise ValueError('character.roll-request: native roll commit changed')
    index = commits[0]
    entry = layout[id(code[index])][0]
    ingress = [i for i, op in enumerate(code) if op.get('CodeOffset') == entry]
    if (len(ingress) != 1 or not lines[ingress[0]].startswith('if !(')
            or 'QS_lock_roll)' not in lines[ingress[0] - 1] or lines[ingress[0] + 1] != 'pop'):
        raise ValueError('character.roll-request: native movement guards changed')
    return index


def extend_character_roll_requests(asset, handlers, *, speed_roles=()):
    if not handlers:
        return asset
    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    old = capture_graph(result, GRAPH)
    index = _native_commit(result, code, old)
    _insert_request(result, graph, old, index, handlers, CHARACTER_ROLL_REQUEST, 'RollRequest',
                    speed_roles=speed_roles)
    return result


def extend_character_locomotion_inputs(asset, handlers, *, speed_roles=()):
    if not handlers:
        return asset
    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    graph_index = result['Exports'].index(graph) + 1
    for action, key, next_op in (
            ('Jump', 8, 'NotEqual_ByteByte(character_type, 0)'), ('Sprint', 10, 'Sprint_press := true')):
        name = f'InpActEvt_{action}_K2Node_InputActionEvent_{key}'
        wrapper = _export(result, name)['ScriptBytecode']
        if not _entry_call(wrapper[1], graph_index, GRAPH):
            raise ValueError(f'{name}: native press wrapper changed')
        old = capture_graph(result, GRAPH)
        entry = wrapper[1]['Parameters'][0]['Value']
        index = next(i for i, op in enumerate(code) if old[id(op)][0] == entry)
        if (not render(result, code[index]).endswith(f' := K2Node_InputActionEvent_Key_{key}')
                or next_op not in render(result, code[index + 1])):
            raise ValueError(f'{name}: native press entry changed')
        blocked = ('stop_move_input', 'ragdoll_stop_input', 'Is_death?', 'Is_down?', 'Is_down/GetUp_anim',
                   f'QS_lock_{action.lower()}', 'SH_player_sit_or_lay', 'player_talking', 'player_showing')
        _insert_request(result, graph, old, index + 1, handlers, CHARACTER_LOCOMOTION_INPUT,
                        action + 'Input', (_op('EX_StringConst', Value=action.lower()),), blocked,
                        speed_roles=speed_roles)
    return result


def _insert_request(result, graph, old, index, handlers, event, token, extra=(), blocked=(), *, speed_roles=()):
    code = graph['ScriptBytecode']
    pawn = _export(result, PAWNS['player'] + '_C')
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, actor, component_name=f'G2SDK{token}Component')
    handled = dispatch.declare(_prop(pawn, 'Is_DOT_hit', 'BoolProperty'), f'G2SDK{token}Handled')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    equal = dispatch._ref('EqualEqual_ByteByte', math)
    role, forward, right, sprint = (_inherited(result, prop)
                                    for prop in ('character_type', 'move_F/B', 'move_L/R', 'IsSprinting'))

    def unless(flags):
        negate = dispatch._ref('Not_PreBool', math)
        return [dispatch.guard(_op('EX_CallMath', StackNode=negate,
                                   Parameters=[_inherited(result, prop)])) for prop in flags]

    fallback = dispatch.scope()
    fallback.append(dispatch.guard(_op('EX_LocalVirtualFunction',
                                        VirtualFunctionName='IsLocallyControlled', Parameters=[])))
    if blocked:
        fallback.extend(unless(blocked))
    refresh = native_movement_refresh(result) if set(handlers).intersection(speed_roles) else None
    for ordinal, (cid, component) in sorted(handlers.items()):
        other = dispatch.guard(_op('EX_CallMath', StackNode=equal,
                                    Parameters=[deepcopy(role), _op('EX_ByteConst', Value=ordinal)]))
        missing, callback = dispatch.callback(component, GAMEPLAY_EVENTS[event], None,
                                               [_op('EX_StringConst', Value=cid), *extra, forward, right, sprint])
        value = _context(deepcopy(dispatch.local), callback, handled['Variable'])
        dispatch.body.append(_assign(deepcopy(handled), value, 'EX_LetBool'))
        if ordinal in speed_roles:
            append_movement_refresh(result, dispatch, refresh)
        fallback.extend([missing, dispatch.guard(deepcopy(handled))])
        dispatch.body.append(_op('EX_PopExecutionFlow'))
        dispatch.skip_to([other])
    dispatch.skip_to(fallback)

    start, _ = old.pop(id(code[index]))
    old[id(dispatch.body[0])] = (start, 0)
    code[index:index] = dispatch.body
    relocate_graph(result, GRAPH, old)
    dispatch.offsets(sum(expression_size(node) for node in code[:index]))
    if not audit_graph(result, GRAPH)['exact']:
        raise ValueError(f'{event}: relocated input dispatch is not exact')
