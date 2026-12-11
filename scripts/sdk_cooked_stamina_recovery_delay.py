"""Choose the wait for the native stamina recovery transaction by character."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, STAMINA_RECOVERY_DELAY
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _prop


GRAPH = 'ExecuteUbergraph_' + PAWNS['player']
TIMER = 'SP_stamina_reset_timer'


def extend_stamina_recovery_delay(asset, handlers):
    if not handlers:
        return asset
    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    native_hud = f'UI_update_stamina_reset_time({TIMER})'
    matches = [i for i, node in enumerate(code) if node.get('VirtualFunctionName') == 'UI_update_stamina_reset_time'
               and render(result, node) == native_hud]
    if len(matches) != 1:
        raise ValueError('stamina recovery: native delay HUD site changed')
    index = matches[0]
    if (not render(result, code[index - 1]).startswith(f'let {TIMER} := Multiply_FloatFloat(')
            and not render(result, code[index - 1]).startswith(f'let {TIMER} := CallFunc_Multiply_FloatFloat_')):
        raise ValueError('stamina recovery: native delay assignment changed')
    if not render(result, code[index + 1]).startswith(f'RetriggerableDelay(self, {TIMER},'):
        raise ValueError('stamina recovery: shared HUD and latent timer input changed')

    old = capture_graph(result, GRAPH)
    owner = _export(result, PAWNS['player'] + '_C')
    template = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, template, component_name='G2SDKStaminaDelayComponent')
    seconds = dispatch.declare(_prop(owner, TIMER, 'FloatProperty'), 'G2SDKStaminaDelaySeconds')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    role_eq = dispatch._ref('EqualEqual_ByteByte', math)
    greater = dispatch._ref('Greater_FloatFloat', math)
    equals = dispatch._ref('EqualEqual_FloatFloat', math)
    subtract = dispatch._ref('Subtract_FloatFloat', math)
    role = _inherited(result, 'character_type')
    timer = _inherited(result, TIMER)
    current = _inherited(result, 'stamina_current')
    maximum = _inherited(result, 'stamina_max')
    zero = _op('EX_FloatConst', Value='+0')

    def math_call(ref, *args):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(args)))

    done = dispatch.scope()
    for ordinal, (content_id, component) in sorted(handlers.items()):
        same_role = math_call(role_eq, role, _op('EX_ByteConst', Value=ordinal))
        other = dispatch.guard(deepcopy(same_role))
        missing, call = dispatch.callback(component, GAMEPLAY_EVENTS[STAMINA_RECOVERY_DELAY], None,
                                          [_op('EX_StringConst', Value=content_id), timer, current, maximum])
        dispatch.body.append(_assign(deepcopy(seconds), _context(deepcopy(dispatch.local), call,
                                                                 seconds['Variable'])))
        done.extend([missing, dispatch.guard(math_call(greater, seconds, zero)),
                     dispatch.guard(math_call(equals, math_call(subtract, seconds, seconds), zero)),
                     dispatch.guard(same_role)])
        dispatch.body.append(_assign(deepcopy(timer), deepcopy(seconds)))
        finish = _op('EX_Jump', CodeOffset=0)
        dispatch.body.append(finish)
        done.append(finish)
        dispatch.skip_to([other])
    dispatch.skip_to(done)

    start, _ = old.pop(id(code[index]))
    old[id(dispatch.body[0])] = (start, 0)
    code[index:index] = dispatch.body
    relocate_graph(result, GRAPH, old)
    dispatch.offsets(sum(expression_size(node) for node in code[:index]))
    if not audit_graph(result, GRAPH)['exact']:
        raise ValueError('stamina recovery: relocated delay routing is not exact')
    return result
