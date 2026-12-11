"""Apply a role-owned speed multiplier after native ordinary speed calculation."""

from copy import deepcopy

from sdk.runtime import CHARACTER_MOVEMENT_SPEED, GAMEPLAY_EVENTS
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _prop


MOVEMENT_SPEED_GRAPH = 'update_move_speed'
SPEED_FIELDS = ('move_speed_walk', 'move_speed_walk_aim', 'move_speed_sprint',
                'move_speed_crouch', 'move_speed_crouch_aim')


def native_movement_refresh(asset):
    code = _export(asset, 'ExecuteUbergraph_Player_BP_Child')['ScriptBytecode']
    calls = [op for op in code if render(asset, op) == 'CC_player_update_movement_speed()']
    if not calls or any(op != calls[0] for op in calls):
        raise ValueError('native movement refresh changed')
    return calls[0]


def append_movement_refresh(asset, dispatch, refresh):
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    negate = dispatch._ref('Not_PreBool', math)
    busy = ('stop_move_input', 'ragdoll_stop_input', 'rolling', 'rolling_Anim', 'fall_rolling_stop_move_input',
            'is_mantle', 'melee_montage', 'skill_anim', 'U_skill_anim', 'Is_using?', 'Is_death?',
            'Is_down?', 'Is_down/GetUp_anim', 'SH_player_sit_or_lay')
    guards = [dispatch.guard(_op('EX_CallMath', StackNode=negate, Parameters=[_inherited(asset, prop)]))
              for prop in busy]
    dispatch.body.append(deepcopy(refresh))
    dispatch.skip_to(guards)


def extend_character_movement_speed(asset, handlers):
    if not handlers:
        return asset
    result = deepcopy(asset)
    graph = _export(result, MOVEMENT_SPEED_GRAPH)
    code = graph['ScriptBytecode']
    layout = capture_graph(result, MOVEMENT_SPEED_GRAPH)
    boundary = code[-2]
    end = layout[id(boundary)][0]
    if render(result, boundary) != 'return none' or not render(result, code[-3]).startswith('goto '):
        raise ValueError('character.movement-speed: native speed return changed')
    entries = [i for i, op in enumerate(code) if op.get('CodeOffset') == end]
    normal = [code[i] for i in entries
              if render(result, code[i - 1]).startswith('let move_speed_crouch_aim := CallFunc_Multiply_')]
    if len(normal) != 3 or len(entries) != 8:
        raise ValueError('character.movement-speed: native speed exits changed')

    dispatch = _Dispatch(result, graph, _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty'),
                         component_name='G2SDKMovementSpeedComponent')
    template = _prop(graph, 'CallFunc_Multiply_FloatFloat_ReturnValue_12', 'FloatProperty')
    ratio = dispatch.declare(template, 'G2SDKMovementSpeedRatio')
    scaled_peak = dispatch.declare(template, 'G2SDKMovementSpeedPeak')
    speed = [_inherited(result, name) for name in SPEED_FIELDS]
    role = _inherited(result, 'character_type')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    zero = _op('EX_FloatConst', Value='+0')

    def apply(name, *values):
        return _op('EX_CallMath', StackNode=dispatch._ref(name, math), Parameters=deepcopy(list(values)))

    peak = speed[0]
    for value in speed[1:]:
        peak = apply('FMax', peak, value)
    fallback = dispatch.scope()
    fallback.append(dispatch.guard(_op('EX_LocalVirtualFunction', VirtualFunctionName='IsLocallyControlled',
                                        Parameters=[])))
    for ordinal, (cid, component) in sorted(handlers.items()):
        other = dispatch.guard(apply('EqualEqual_ByteByte', role, _op('EX_ByteConst', Value=ordinal)))
        missing, callback = dispatch.callback(component, GAMEPLAY_EVENTS[CHARACTER_MOVEMENT_SPEED], None,
                                               [_op('EX_StringConst', Value=cid)])
        dispatch.body.append(_assign(deepcopy(ratio), _context(deepcopy(dispatch.local), callback,
                                                               ratio['Variable'])))
        invalid = dispatch.guard(apply('GreaterEqual_FloatFloat', ratio, zero))
        dispatch.body.append(_assign(deepcopy(scaled_peak), apply('Multiply_FloatFloat', peak, ratio)))
        oversized = dispatch.guard(apply('EqualEqual_FloatFloat',
                                         apply('Subtract_FloatFloat', scaled_peak, scaled_peak), zero))
        for value in speed:
            dispatch.body.append(_assign(deepcopy(value), apply('Multiply_FloatFloat', value, ratio)))
        fallback.extend((missing, invalid, oversized))
        dispatch.body.append(deepcopy(boundary))
        dispatch.skip_to([other])
    dispatch.skip_to(fallback)
    code[-2:-2] = dispatch.body
    relocate_graph(result, MOVEMENT_SPEED_GRAPH, layout)
    dispatch.offsets(end)
    for op in normal:
        op['CodeOffset'] = end
    if not audit_graph(result, MOVEMENT_SPEED_GRAPH)['exact']:
        raise ValueError('character.movement-speed: relocated speed calculation is not exact')
    return result
