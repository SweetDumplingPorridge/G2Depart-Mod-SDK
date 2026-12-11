"""Report committed author daily transitions from native quest transactions."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _context, _export, _import, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import _Dispatch, _prop


LIFECYCLE_FUNCTIONS = ('QS_accept_quest_day_main', 'QS_remove_quest', 'QS_request_complete')
CALLBACK = 'G2SDKDailyLifecycle'


def _native_boundary(asset, function, phase):
    code = function['ScriptBytecode']
    lines = [render(asset, op) for op in code]
    if phase == 1:
        # The alternative native remove=true branch skipped the active row write.
        sites = [i for i, line in enumerate(lines[:-2]) if line.startswith('REF_player.ST_add_talk_text(')
                 and lines[i + 1] == 'remove? := true' and lines[i + 2].startswith('goto ')]
        if len(sites) != 1 or 'REF_player.QS_remove_day_map_used(quest_index_cache)' not in lines[:sites[0]]:
            raise ValueError('daily.lifecycle: native abandonment commit changed')
        return sites[0] + 2, 'quest_index_cache', None

    flag, quest_id = ('accept?', 'quest_index') if phase == 0 else ('complete?', 'complete_index')
    _prop(function, flag, 'BoolProperty')
    writes = [i for i, line in enumerate(lines) if line == f'{flag} := true']
    returns = [i for i, op in enumerate(code) if vm.type_name(op) == 'EX_Return']
    if (len(returns) != 1 or not writes
            or not all(lines[i + 1 if phase == 2 else i + 2].startswith(f'let {quest_id} := ') for i in writes)
            or not any(line.startswith('REF_player.QS_save_index_all_quest(') for line in lines[:writes[0]])):
        raise ValueError('daily.lifecycle: native success outputs changed')
    return returns[0], quest_id, code[writes[0]]['VariableExpression']


def extend_daily_lifecycle(asset, listeners):
    """Notify only the registered owner of each fused daily quest."""
    if not listeners:
        return asset
    result = deepcopy(asset)
    host = _export(result, 'QS_Quest_Master_C')
    template = _prop(host, 'REF_player', 'ObjectProperty')
    player = _var('REF_player', result['Exports'].index(host) + 1)
    math = _import(result, 'KismetMathLibrary')
    for phase, name in enumerate(LIFECYCLE_FUNCTIONS):
        fn = _export(result, name)
        code = fn['ScriptBytecode']
        index, field, accepted = _native_boundary(result, fn, phase)
        _prop(fn, field, 'IntProperty')
        old = capture_graph(result, name)
        dispatch = _Dispatch(result, fn, template, component_name='G2SDKDailyLifecycleComponent')
        current = _var(field, dispatch.owner, local=True)
        if accepted is not None:
            current = _op('EX_LocalOutVariable', Variable=current['Variable'])
        # The quest manager can have a non-authority role even in a standalone world.
        # The transaction's player owns the listener and the original save writes.
        bypass = [
            dispatch.guard(_op('EX_CallMath', StackNode=dispatch.standalone, Parameters=[_op('EX_Self')])),
            dispatch.guard(dispatch.valid(player)),
            dispatch.guard(_context(deepcopy(player), _op('EX_FinalFunction',
                                                         StackNode=dispatch.authority, Parameters=[]))),
        ]
        if accepted is not None:
            bypass.append(dispatch.guard(deepcopy(accepted)))
        equal = dispatch._ref('EqualEqual_IntInt', math)
        for runtime_id, (content_id, component) in sorted(listeners.items()):
            condition = _op('EX_CallMath', StackNode=equal,
                            Parameters=[deepcopy(current), _op('EX_IntConst', Value=runtime_id)])
            other = dispatch.guard(condition)
            absent, callback = dispatch.callback(component, CALLBACK, player, [
                _op('EX_StringConst', Value=content_id), _op('EX_ByteConst', Value=phase),
            ])
            dispatch.body.append(_context(deepcopy(dispatch.local), callback))
            dispatch.skip_to([other, absent])
        dispatch.skip_to(bypass)

        # Accepted/completed share one native return. Redirect its native incoming
        # branches through the notification guard. Abandonment uses fallthrough
        # after the specific write path, so native jumps still skip the addition.
        anchor = code[index]
        if accepted is not None:
            old[id(dispatch.body[0])] = old.pop(id(anchor))
        code[index:index] = dispatch.body
        relocate_graph(result, name, old)
        dispatch.offsets(sum(map(expression_size, code[:index])))
        if not audit_graph(result, name)['exact']:
            raise ValueError(f'daily.lifecycle: {name} failed exact VM verification')
    return result
