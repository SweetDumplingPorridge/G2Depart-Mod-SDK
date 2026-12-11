"""Dispatch opt-in author events after verified native consumable effects."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _op, _var
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import COMPONENT, DAMAGE, PAWNS, _Dispatch, _listeners, _prop


EVENT = 'consumable.effect-applied'
CALLBACK = 'G2SDKConsumableEffectApplied'
ELIGIBLE = 'G2SDKConsumableEffectEligible'
RESET = 'reset_HP_step'
RESET_CUTOFFS = ('Is_down?', 'Is_down/GetUp_anim', 'CC_TEN_down_skill_start')
EFFECTS = ('bandage_effect', 'use_food_self')

NATIVE_ARGUMENTS = {
    'player': (
        'reset_HP_step(CallFunc_Multiply_FloatFloat_ReturnValue_141, true, true)',
        'reset_HP_step(CallFunc_Multiply_FloatFloat_ReturnValue_139, false, false)',
    ),
    'companion': (
        'reset_HP_step(CallFunc_Multiply_FloatFloat_ReturnValue_102, true, false)',
        'reset_HP_step(CallFunc_Multiply_FloatFloat_ReturnValue_100, false, false)',
    ),
}


def _entry(asset, graph, wrapper, offsets, frame_writes=0):
    body = wrapper['ScriptBytecode']
    if [vm.type_name(op) for op in body] != (
            ['EX_LetValueOnPersistentFrame'] * frame_writes
            + ['EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']):
        raise ValueError(f'{EVENT}: native {wrapper["ObjectName"]} wrapper changed')
    call = body[frame_writes]
    ref = asset['Exports'].index(graph) + 1
    if not _entry_call(call, ref, graph['ObjectName']) or len(call['Parameters']) != 1:
        raise ValueError(f'{EVENT}: native {wrapper["ObjectName"]} entry changed')
    address = call['Parameters'][0]['Value']
    if address not in offsets:
        raise ValueError(f'{EVENT}: native {wrapper["ObjectName"]} address is invalid')
    return offsets[address]


def _direct_call(template, name, args):
    return (vm.type_name(template) in ('EX_VirtualFunction', 'EX_LocalVirtualFunction')
            and template.get('VirtualFunctionName') == name
            and len(template.get('Parameters', ())) == args)


def _cutoffs(asset, code, start, target):
    start += 4 if target == 'player' else 2
    checks = code[start:start + 6]
    reads = [checks[index].get('AssignmentExpression', {}) for index in (0, 1, 3)]
    if tuple(render(asset, read) for read in reads) != tuple(f'Not_PreBool({flag})' for flag in RESET_CUTOFFS):
        raise ValueError(f'{EVENT}: native reset veto checks changed')
    for op, index in zip((checks[2], checks[4]), ((0, 1), (2, 3))):
        expression = op.get('AssignmentExpression', {})
        operands = expression.get('Parameters', ())
        expected = [checks[index[0]].get('VariableExpression'), checks[index[1]].get('VariableExpression')]
        if len(operands) != 2 or operands != expected or 'BooleanAND(' not in render(asset, expression):
            raise ValueError(f'{EVENT}: native reset veto composition changed')
    flow = checks[5]
    if (vm.type_name(flow) != 'EX_PopExecutionFlowIfNot'
            or flow.get('BooleanExpression') != checks[4].get('VariableExpression')):
        raise ValueError(f'{EVENT}: native reset veto flow changed')
    return tuple(read['Parameters'][0] for read in reads)


def _effect_sites(asset, graph, old, target):
    code = graph['ScriptBytecode']
    offsets = {old[id(node)][0]: index for index, node in enumerate(code)}
    reset = _export(asset, RESET)
    start = _entry(asset, graph, reset, offsets, frame_writes=3)
    local_call = code[start]['AssignmentExpression']
    if (not _direct_call(local_call, 'IsLocallyControlled', 0)
            or code[start + 1].get('BooleanExpression') != code[start]['VariableExpression']):
        raise ValueError(f'{EVENT}: native reset local-control guard changed')
    veto_inputs = _cutoffs(asset, code, start, target)
    veto_jump = code[start + 3] if target == 'player' else None
    if veto_jump is not None and (
            'Not_PreBool(K2Node_Event_down_reset_)' not in render(asset, code[start + 2])
            or veto_jump.get('CodeOffset') != old[id(code[start + 10])][0]):
        raise ValueError(f'{EVENT}: native player reset override changed')

    graph_ref = asset['Exports'].index(graph) + 1
    entries = {op['Parameters'][0]['Value'] for owner in asset['Exports'] if owner is not graph
               for op in vm.walk(owner.get('ScriptBytecode') or ())
               if isinstance(op, dict) and _entry_call(op, graph_ref, graph['ObjectName'])}
    targets = {offset for op in vm.walk(code) if isinstance(op, dict)
               for offset in (op.get('CodeOffset'), op.get('PushingAddress'),
                              op.get('Value') if vm.type_name(op) == 'EX_SkipOffsetConst' else None)}
    sources = []
    for kind, name in enumerate(EFFECTS):
        entry = _entry(asset, graph, _export(asset, name), offsets)
        # Each verified source has one native heal and an invariant next
        # operation. Branches that refuse the effect cannot enter the addition.
        expected = NATIVE_ARGUMENTS[target][kind]
        sites = [index for index in range(entry, min(entry + 20, len(code) - 1))
                 if _direct_call(code[index], RESET, 3) and render(asset, code[index]) == expected]
        following = 'reset_bandage_CD()' if kind == 0 else 'UI_menu_backpack_update_HP()'
        if len(sites) != 1 or render(asset, code[sites[0] + 1]) != following:
            raise ValueError(f'{EVENT}: native {name} success path changed')
        index = sites[0]
        pc = old[id(code[index])][0]
        if pc in entries or pc in targets:
            raise ValueError(f'{EVENT}: native {name} heal has an independent entry')
        checks = veto_inputs if kind != 0 or target == 'companion' else ()
        sources.append((index, kind, checks))
    return reset, local_call, sources


def extend_consumable_effect_events(asset, subscriptions, *, target):
    """Preserve stock action flow and report successful native effect use once."""
    listeners = _listeners(subscriptions, EVENT)
    if not listeners:
        return asset
    if target not in PAWNS:
        raise ValueError(f'{EVENT}: expected player or companion')
    result = deepcopy(asset)
    graph_name = 'ExecuteUbergraph_' + PAWNS[target]
    graph = _export(result, graph_name)
    if any(prop['Name'] in (COMPONENT, ELIGIBLE) for prop in graph['LoadedProperties']):
        raise ValueError(f'{EVENT}: event adapter already installed')
    original = capture_graph(result, graph_name)
    reset, local_call, sources = _effect_sites(result, graph, original, target)
    component_template = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, component_template)
    bool_template = next(prop for prop in reset['LoadedProperties'] if prop['SerializedType'] == 'BoolProperty')
    eligible = dispatch.declare(bool_template, ELIGIBLE)
    math = _import(result, 'KismetMathLibrary')
    negate = dispatch._ref('Not_PreBool', math)
    both = dispatch._ref('BooleanAND', math)
    code = graph['ScriptBytecode']
    planned = []

    for index, kind, veto_inputs in reversed(sources):
        condition = deepcopy(local_call)
        for flag in veto_inputs:
            accept = _op('EX_CallMath', StackNode=negate, Parameters=[deepcopy(flag)])
            condition = _op('EX_CallMath', StackNode=both, Parameters=[condition, accept])
        snapshot = _assign(deepcopy(eligible), condition, 'EX_LetBool')
        dispatch.body, dispatch.jumps = [], []
        blocked = [dispatch.guard(deepcopy(eligible)), *dispatch.scope()]
        for listener in listeners:
            missing, callback = dispatch.callback(listener, CALLBACK, None, [_op('EX_ByteConst', Value=kind)])
            dispatch.body.append(_context(deepcopy(dispatch.local), callback))
            dispatch.skip_to([missing])
        dispatch.skip_to(blocked)
        anchor, continuation = code[index:index + 2]
        continuation_pc = original[id(continuation)][0]
        for jump, _ in dispatch.jumps:
            jump['CodeOffset'] = continuation_pc
        code[index:index + 1] = [snapshot, anchor, *dispatch.body]
        planned.append((dispatch.body, dispatch.jumps))

    relocate_graph(result, graph_name, original)
    pc, placed = 0, {}
    starts = {id(body[0]) for body, _ in planned}
    for node in code:
        if id(node) in starts:
            placed[id(node)] = pc
        pc += expression_size(node)
    for dispatch.body, dispatch.jumps in planned:
        dispatch.offsets(placed[id(dispatch.body[0])])
    if not audit_graph(result, graph_name)['exact']:
        raise ValueError(f'{EVENT}: generated graph failed exact verification')
    return result
