"""Replace a registered player's native role skill branch with its owned callback."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _inherited, _op
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _prop


GRAPH = 'ExecuteUbergraph_Player_BP_Child'
CALLBACK = 'G2SDKActivateCharacterSkill'
SLOTS = (
    ('K2Node_SwitchEnum_CmpSuccess_58', 'CallFunc_BooleanOR_ReturnValue_378', 'skill'),
    ('K2Node_SwitchEnum_CmpSuccess_26', 'CallFunc_BooleanOR_ReturnValue_246', 'U_skill'),
)


def _target(asset, code, old, branch, state):
    candidates = [i for i, op in enumerate(code) if vm.type_name(op) == 'EX_LetBool'
                  and op.get('VariableExpression', {}).get('Variable', {}).get('New', {}).get('Path') == [branch]]
    if not candidates:
        raise ValueError('character.skill: native role switch is missing')
    index = candidates[0]
    target = old[id(code[index])][0]
    guard = code[index - 2]
    if (render(asset, code[index]) != f'{branch} := NotEqual_ByteByte(character_type, 0)'
            or render(asset, guard) != f'if !({state}) goto {target}'
            or vm.type_name(code[index - 1]) != 'EX_PopExecutionFlow'):
        raise ValueError('character.skill: native accepted role switch changed')
    return index


def extend_character_skill_runtime(asset, handlers):
    if not handlers:
        return asset
    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    code = graph['ScriptBytecode']
    old = capture_graph(result, GRAPH)
    template = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    duration = _prop(_export(result, 'update_skill_CD'), 'skill_CD_max_state', 'FloatProperty')
    role = _inherited(result, 'character_type')
    math = _import(result, 'KismetMathLibrary')
    dispatch = _Dispatch(result, graph, template, component_name='G2SDKCharacterSkillComponent')
    seconds = dispatch.declare(duration, 'G2SDKCharacterSkillSeconds')
    equal = dispatch._ref('EqualEqual_ByteByte', math)
    negate = dispatch._ref('Not_PreBool', math)
    greater = dispatch._ref('Greater_FloatFloat', math)
    subtract = dispatch._ref('Subtract_FloatFloat', math)
    equal_float = dispatch._ref('EqualEqual_FloatFloat', math)
    both = dispatch._ref('BooleanAND', math)

    def call(ref, *args):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(args)))

    planned = []
    for slot, (branch, state, skill) in enumerate(SLOTS):
        index = _target(result, code, old, branch, state)
        cooldown = _inherited(result, skill + '_on_CD')
        starter = 'AOI_' + skill + '_CD'
        update = 'update_' + skill + '_CD'
        for name, count in ((starter, 1), (update, 4)):
            if not any(op.get('VirtualFunctionName') == name and len(op['Parameters']) == count for op in code):
                raise ValueError(f'character.skill: native cooldown call {name} changed')
        dispatch.body, dispatch.jumps = [], []
        original = dispatch.scope()
        for ordinal, (content_id, component) in sorted(handlers.items()):
            other = dispatch.guard(call(equal, role, _op('EX_ByteConst', Value=ordinal)))
            blocked = dispatch.guard(call(negate, cooldown))
            missing, callback = dispatch.callback(component, CALLBACK, None, [
                _op('EX_StringConst', Value=content_id), _op('EX_ByteConst', Value=slot),
            ])
            dispatch.body.append(_assign(deepcopy(seconds), _context(deepcopy(dispatch.local), callback,
                                                                   seconds['Variable'])))
            zero = _op('EX_FloatConst', Value='+0')
            # A finite value subtracts from itself to zero. Infinity and NaN do not.
            commit = dispatch.guard(call(both, call(greater, seconds, zero),
                                         call(equal_float, call(subtract, seconds, seconds), zero)))
            dispatch.body.extend([
                _op('EX_LocalVirtualFunction', VirtualFunctionName=starter, Parameters=[_op('EX_True')]),
                _op('EX_LocalVirtualFunction', VirtualFunctionName=update,
                    Parameters=[deepcopy(seconds) for _ in range(3)] + [_op('EX_False')]),
            ])
            dispatch.skip_to([blocked, missing, commit])
            dispatch.body.append(_op('EX_PopExecutionFlow'))
            dispatch.skip_to([other])
        dispatch.skip_to(original)
        planned.append((index, dispatch.body, dispatch.jumps))

    for index, body, _ in sorted(planned, reverse=True):
        old[id(body[0])] = old.pop(id(code[index]))
        code[index:index] = body
    relocate_graph(result, GRAPH, old)
    entries = {id(body[0]) for _, body, _ in planned}
    placed, pc = {}, 0
    for op in code:
        if id(op) in entries:
            placed[id(op)] = pc
        pc += expression_size(op)
    for _, dispatch.body, dispatch.jumps in planned:
        dispatch.offsets(placed[id(dispatch.body[0])])
    if not audit_graph(result, GRAPH)['exact']:
        raise ValueError('character.skill: generated role switches failed exact verification')
    return result
