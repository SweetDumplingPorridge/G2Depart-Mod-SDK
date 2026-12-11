"""Authorize and settle native sprint stamina shortfalls against player health."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, SPRINT_HEALTH_RATIO
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _listeners, _prop
from scripts.sdk_cooked_stamina_cost import GRAPH, SCALED_COST, SUBTRACTION


SPRINT_GATES = {
    'CallFunc_Greater_FloatFloat_ReturnValue_54': 'Greater_FloatFloat(stamina_current, +0)',
    'CallFunc_Greater_FloatFloat_ReturnValue_56': 'Greater_FloatFloat(stamina_current, +0)',
    'CallFunc_GreaterEqual_FloatFloat_ReturnValue_25': 'GreaterEqual_FloatFloat(stamina_current, stamina_cost_sprint_base)',
    'CallFunc_GreaterEqual_FloatFloat_ReturnValue_16': 'GreaterEqual_FloatFloat(stamina_current, stamina_cost_sprint_base)',
}


def extend_sprint_health(asset, subscriptions):
    providers = _listeners(subscriptions, SPRINT_HEALTH_RATIO)
    if not providers:
        return asset

    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    native = {f'{name} := {comparison}': name for name, comparison in SPRINT_GATES.items()}
    payment = f'let {SUBTRACTION} := Subtract_FloatFloat(stamina_current, {SCALED_COST})'
    anchors = {}
    sprint_spends = []
    for index, node in enumerate(code):
        line = render(result, node)
        if line.startswith('cost_stamina(0, '):
            sprint_spends.append(line)
        if line in native or line == payment:
            if line in anchors:
                raise ValueError(f'stamina.sprint-health-ratio: ambiguous site: {line}')
            anchors[line] = index
    if set(anchors) != {*native, payment}:
        raise ValueError('stamina.sprint-health-ratio: native checks or deduction site changed')
    if sprint_spends != ['cost_stamina(0, stamina_cost_sprint_base, true)',
                         'cost_stamina(0, K2Node_CustomEvent_stamina_cost, false)']:
        raise ValueError('stamina.sprint-health-ratio: sprint deduction callers changed')

    donor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    float_field = _prop(graph, SCALED_COST, 'FloatProperty')
    hp_change = _export(result, 'reset_HP_step')
    parameters = [p['SerializedType'] for p in hp_change['LoadedProperties'] if 'CPF_Parm' in p['PropertyFlags']]
    if parameters != ['FloatProperty', 'BoolProperty', 'BoolProperty']:
        raise ValueError('stamina.sprint-health-ratio: native health entry signature changed')
    current, maximum, health, max_health = [_inherited(result, name) for name in
                                           ('stamina_current', 'stamina_max', 'HP_current', 'HP_max')]
    zero = _op('EX_FloatConst', Value='+0')

    original = capture_graph(result, GRAPH)
    blocks = {}
    for serial, (line, index) in enumerate(anchors.items()):
        dispatch = _Dispatch(result, graph, donor, component_name=f'G2SDKSprintHealthComponent{serial}')
        ratio = dispatch.declare(float_field, f'G2SDKSprintHealthRatio{serial}')
        engine = dispatch._ref('/Script/Engine', 0, 'Package')
        math = dispatch._ref('KismetMathLibrary', engine, 'Class')

        def call_math(name, *args):
            return _op('EX_CallMath', StackNode=dispatch._ref(name, math), Parameters=deepcopy(list(args)))

        done = dispatch.scope()
        done.append(dispatch.guard(call_math('Greater_FloatFloat', health, zero)))
        if line == payment:
            cost = code[index]['Expression']['Parameters'][1]
            deficit = call_math('Subtract_FloatFloat', cost, current)
            done.extend([
                dispatch.guard(call_math('EqualEqual_ByteByte', _inherited(result, 'stamina_cost_type'),
                                         _op('EX_ByteConst', Value=0))),
                dispatch.guard(call_math('Greater_FloatFloat', deficit, zero)),
            ])
            debit = call_math('FMin', health, call_math('Multiply_FloatFloat', ratio, deficit))
            dispatch.names.add('reset_HP_step')
            apply = _op('EX_VirtualFunction', VirtualFunctionName='reset_HP_step', Parameters=[
                call_math('Subtract_FloatFloat', zero, debit), _op('EX_False'), _op('EX_False'),
            ])
            address, _ = original.pop(id(code[index]))
            original[id(dispatch.body[0])] = (address, 0)
        else:
            allowed = code[index]['VariableExpression']
            done.append(dispatch.guard(call_math('Not_PreBool', allowed)))
            apply = _assign(deepcopy(allowed), _op('EX_True'), 'EX_LetBool')
            index += 1

        for provider in providers:
            missing, query = dispatch.callback(provider, GAMEPLAY_EVENTS[SPRINT_HEALTH_RATIO], None,
                                               [current, maximum, health, max_health])
            dispatch.body.append(_assign(deepcopy(ratio), _context(deepcopy(dispatch.local), query,
                                                                   ratio['Variable'])))
            inactive = dispatch.guard(call_math('Greater_FloatFloat', ratio, zero))
            nonfinite = dispatch.guard(call_math('EqualEqual_FloatFloat',
                                                 call_math('Subtract_FloatFloat', ratio, ratio), zero))
            dispatch.body.append(deepcopy(apply))
            success = _op('EX_Jump', CodeOffset=0)
            dispatch.body.append(success)
            done.append(success)
            dispatch.skip_to([missing, inactive, nonfinite])
        dispatch.skip_to(done)
        blocks[index] = dispatch

    for index, dispatch in sorted(blocks.items(), reverse=True):
        code[index:index] = dispatch.body
    relocate_graph(result, GRAPH, original)
    pending = {id(block.body[0]): block for block in blocks.values()}
    offset = 0
    for node in code:
        block = pending.pop(id(node), None)
        if block:
            block.offsets(offset)
        offset += expression_size(node)
    if pending or not audit_graph(result, GRAPH)['exact']:
        raise ValueError('stamina.sprint-health-ratio: relocated graph failed validation')
    return result
