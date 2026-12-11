"""Relay an authored cleanse request to the native player DOT transaction."""

from copy import deepcopy

from sdk.runtime import CHARACTER_DOT_CLEANSE, GAMEPLAY_EVENTS
from scripts.r71_ammo_shoot_bytecode import render
from scripts.r7_heavy_dualammo_common import type_name
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, _Dispatch, _prop
from scripts.sdk_cooked_runtime_recovery import TICK


NATIVE_CLEANSE = 'DOT_remove_all_dot'
GRAPH = 'ExecuteUbergraph_Player_BP_Child'


def _verify_native_cleanse(asset, graph, graph_index):
    wrapper = _export(asset, NATIVE_CLEANSE)['ScriptBytecode']
    if (len(wrapper) != 3 or not _entry_call(wrapper[0], graph_index, GRAPH)
            or type_name(wrapper[0]['Parameters'][0]) != 'EX_IntConst'):
        raise ValueError('character.dot-cleanse-request: native cleanse wrapper changed')
    offsets, cursor = {}, 0
    for i, opcode in enumerate(graph['ScriptBytecode']):
        offsets[cursor] = i
        cursor += expression_size(opcode)
    code = graph['ScriptBytecode']
    entry = offsets[wrapper[0]['Parameters'][0]['Value']]
    for call in ('DOT_attach_monster_DMG_loop_end()', 'DOT_poison_loop_end()', 'DOT_fire_loop_end()'):
        jump = code[entry]
        if type_name(jump) != 'EX_Jump':
            raise ValueError('character.dot-cleanse-request: native cleanup flow changed')
        entry = offsets[jump['CodeOffset']]
        if render(asset, code[entry]) != call:
            raise ValueError('character.dot-cleanse-request: native cleanup effect changed')
        entry += 1


def extend_character_dot_cleanse(asset, handlers):
    if not handlers:
        return asset
    result = deepcopy(asset)
    tick = _export(result, TICK)
    graph = _export(result, GRAPH)
    graph_index = result['Exports'].index(graph) + 1
    code = tick['ScriptBytecode']
    if type_name(code[0]) != 'EX_LetValueOnPersistentFrame' or not _entry_call(code[1], graph_index, GRAPH):
        raise ValueError('character.dot-cleanse-request: native Tick wrapper changed')
    _verify_native_cleanse(result, graph, graph_index)
    layout = capture_graph(result, TICK)
    pawn = _export(result, 'Player_BP_Child_C')
    component = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, tick, component, component_name='G2SDKDotCleanseComponent')
    requested = dispatch.declare(_prop(pawn, 'Is_DOT_hit', 'BoolProperty'), 'G2SDKDotCleanseRequested')
    dispatch.names.add(NATIVE_CLEANSE)
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    role = _inherited(result, 'character_type')

    def calc(function, *args):
        return _op('EX_CallMath', StackNode=dispatch._ref(function, math), Parameters=deepcopy(list(args)))

    def eligible():
        return [dispatch.guard(test) for test in (
            _op('EX_LocalVirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]),
            calc('Greater_FloatFloat', _inherited(result, 'HP_current'), _op('EX_FloatConst', Value='+0')),
            *(calc('Not_PreBool', _inherited(result, flag))
              for flag in ('Is_death?', 'Is_down?', 'Is_down/GetUp_anim')),
        )]

    resume = dispatch.scope() + eligible()
    for ordinal, (cid, path) in sorted(handlers.items()):
        matches = calc('EqualEqual_ByteByte', role, _op('EX_ByteConst', Value=ordinal))
        other = dispatch.guard(deepcopy(matches))
        missing, callback = dispatch.callback(path, GAMEPLAY_EVENTS[CHARACTER_DOT_CLEANSE], None,
                                               [_op('EX_StringConst', Value=cid)])
        dispatch.body.append(_assign(deepcopy(requested), _context(deepcopy(dispatch.local), callback,
                                                                   requested['Variable']), 'EX_LetBool'))
        resume.extend((missing, dispatch.guard(deepcopy(requested)), dispatch.guard(dispatch.valid(_op('EX_Self'))),
                       dispatch.guard(matches), *eligible()))
        dispatch.body.append(_op('EX_LocalVirtualFunction', VirtualFunctionName=NATIVE_CLEANSE, Parameters=[]))
        done = _op('EX_Jump', CodeOffset=0)
        dispatch.body.append(done)
        resume.append(done)
        dispatch.skip_to([other])
    dispatch.skip_to(resume)
    code[2:2] = dispatch.body
    relocate_graph(result, TICK, layout)
    dispatch.offsets(sum(expression_size(node) for node in code[:2]))
    if not audit_graph(result, TICK)['exact']:
        raise ValueError('character.dot-cleanse-request: relocated Tick is not exact')
    return result
