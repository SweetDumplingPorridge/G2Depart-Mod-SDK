"""Let author components adjust the native player's computed stamina cost."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, STAMINA_COST
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _listeners, _prop


GRAPH = 'ExecuteUbergraph_' + PAWNS['player']
SCALED_COST = 'CallFunc_Multiply_FloatFloat_ReturnValue_155'
CONTINUOUS = 'K2Node_CustomEvent_is_Loop_cost_'
SUBTRACTION = 'CallFunc_Subtract_FloatFloat_ReturnValue_44'
CLAMP = 'CallFunc_FClamp_ReturnValue_76'


def extend_stamina_cost(asset, subscriptions):
    listeners = _listeners(subscriptions, STAMINA_COST)
    if not listeners:
        return asset

    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    native = f'let {SUBTRACTION} := Subtract_FloatFloat(stamina_current, {SCALED_COST})'
    sites = [i for i, node in enumerate(code) if render(result, node) == native]
    if len(sites) != 1:
        raise ValueError('stamina.cost: native subtraction site changed')
    index = sites[0]
    if (not render(result, code[index - 1]).startswith(f'let {SCALED_COST} := Multiply_FloatFloat(')
            or render(result, code[index + 1]) != f'let {CLAMP} := FClamp({SUBTRACTION}, +0, stamina_max)'
            or render(result, code[index + 2]) != f'let stamina_current := {CLAMP}'):
        raise ValueError('stamina.cost: native scaling, clamp or write changed')

    original = capture_graph(result, GRAPH)
    donor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, donor, component_name='G2SDKStaminaCostComponent')
    cost = deepcopy(code[index]['Expression']['Parameters'][1])
    proposal = dispatch.declare(_prop(graph, SCALED_COST, 'FloatProperty'), 'G2SDKProposedStaminaCost')
    _prop(graph, CONTINUOUS, 'BoolProperty')
    args = [_inherited(result, 'stamina_cost_type'), cost, _inherited(result, 'stamina_current'),
            _inherited(result, 'stamina_max'), _var(CONTINUOUS, dispatch.owner, local=True)]
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    nonnegative = dispatch._ref('GreaterEqual_FloatFloat', math)
    equals = dispatch._ref('EqualEqual_FloatFloat', math)
    subtract = dispatch._ref('Subtract_FloatFloat', math)
    zero = _op('EX_FloatConst', Value='+0')

    def math_call(ref, *parameters):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(parameters)))

    restricted = dispatch.scope()
    for component in listeners:
        missing, call = dispatch.callback(component, GAMEPLAY_EVENTS[STAMINA_COST], None, args)
        dispatch.body.append(_assign(deepcopy(proposal), _context(deepcopy(dispatch.local), call,
                                                                   proposal['Variable'])))
        invalid = dispatch.guard(math_call(nonnegative, proposal, zero))
        nonfinite = dispatch.guard(math_call(equals, math_call(subtract, proposal, proposal), zero))
        dispatch.body.append(_assign(deepcopy(cost), deepcopy(proposal)))
        dispatch.skip_to([missing, invalid, nonfinite])
    dispatch.skip_to(restricted)

    start, _ = original.pop(id(code[index]))
    original[id(dispatch.body[0])] = (start, 0)
    code[index:index] = dispatch.body
    relocate_graph(result, GRAPH, original)
    dispatch.offsets(sum(expression_size(node) for node in code[:index]))
    if not audit_graph(result, GRAPH)['exact']:
        raise ValueError('stamina.cost: relocated graph failed validation')
    return result
