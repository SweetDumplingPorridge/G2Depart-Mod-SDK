"""Batch author research grants through the original local economy transaction."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, RESEARCH_REQUEST
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _inherited, _op
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _listeners, _prop


TICK = 'ReceiveTick'
GRANT = 'get_ECO_tech'
GRAPH = 'ExecuteUbergraph_' + PAWNS['player']


def _verify_native_grant(asset, wrapper):
    graph = _export(asset, GRAPH)
    graph_index = asset['Exports'].index(graph) + 1
    code = graph['ScriptBytecode']
    offsets, address = {}, 0
    for index, node in enumerate(code):
        offsets[address] = index
        address += expression_size(node)
    entry = wrapper['ScriptBytecode'][2]
    if not _entry_call(entry, graph_index, GRAPH) or len(entry['Parameters']) != 1:
        raise ValueError('economy.research-request: native research wrapper changed')
    forwarding = offsets[entry['Parameters'][0]['Value']]
    guarded = offsets[code[forwarding]['CodeOffset']]
    if ('IsLocallyControlled()' not in render(asset, code[guarded])
            or not render(asset, code[guarded + 1]).startswith('if !(')):
        raise ValueError('economy.research-request: native control guard changed')
    transaction = offsets[code[guarded + 2]['CodeOffset']]
    lines = [render(asset, node) for node in code[transaction:transaction + 14]]
    if (lines[0] != 'load_ECO_tech()'
            or not lines[1].startswith('save_S_slot_loco_start(player_ID,')
            or '1 => K2Node_Event_tech_get' not in lines[6]
            or '10000000.0' not in lines[8]
            or lines[10] != 'let GG_save_S.ECO_tech := ECO_tech'
            or lines[11] != 'save_s_slot_loco_end(player_ID)'):
        raise ValueError('economy.research-request: native exact-amount save path changed')


def extend_research_requests(asset, subscriptions):
    listeners = _listeners(subscriptions, RESEARCH_REQUEST)
    if not listeners:
        return asset
    result = deepcopy(asset)
    wrapper = _export(result, GRANT)
    _verify_native_grant(result, wrapper)
    tick = _export(result, TICK)
    code = tick['ScriptBytecode']
    grant_type = _prop(wrapper, 'tech_get', 'FloatProperty')
    slot_type = _prop(_export(result, 'Load_S_Slot_Loco'), 'Slot_ID', 'IntProperty')
    dispatch = _Dispatch(result, tick, _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty'),
                         component_name='G2SDKResearchComponent')
    amount = dispatch.declare(grant_type, 'G2SDKResearchAmount')
    total = dispatch.declare(grant_type, 'G2SDKResearchTotal')
    slot = dispatch.declare(slot_type, 'G2SDKResearchPlayer')
    current_slot = _inherited(result, 'player_ID')
    bank = _inherited(result, 'GG_save_S')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    zero = _op('EX_FloatConst', Value='+0')
    cap = _op('EX_FloatConst', Value=10_000_000.0)

    def math_call(name, *args):
        return _op('EX_CallMath', StackNode=dispatch._ref(name, math), Parameters=deepcopy(list(args)))

    def locally_controlled():
        return _op('EX_LocalVirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[])

    dispatch.names.update(('IsLocallyControlled', GRANT))
    bypass = dispatch.scope() + [dispatch.guard(locally_controlled()), dispatch.guard(dispatch.valid(bank))]
    dispatch.body.extend([_assign(deepcopy(total), deepcopy(zero)),
                          _assign(deepcopy(slot), deepcopy(current_slot))])
    for path in listeners:
        missing, callback = dispatch.callback(path, GAMEPLAY_EVENTS[RESEARCH_REQUEST], None, [])
        dispatch.body.append(_assign(deepcopy(amount), _context(deepcopy(dispatch.local), callback,
                                                                amount['Variable'])))
        bypass.extend([dispatch.guard(dispatch.valid(_op('EX_Self'))), dispatch.guard(locally_controlled()),
                       dispatch.guard(math_call('EqualEqual_IntInt', slot, current_slot))])
        nonpositive = dispatch.guard(math_call('Greater_FloatFloat', amount, zero))
        nonfinite = dispatch.guard(math_call('EqualEqual_FloatFloat',
                                             math_call('Subtract_FloatFloat', amount, amount), zero))
        bounded = math_call('FMin', amount, cap)
        dispatch.body.append(_assign(deepcopy(total), math_call('Add_FloatFloat', total, bounded)))
        dispatch.skip_to([missing, nonpositive, nonfinite])
    bypass.append(dispatch.guard(math_call('Greater_FloatFloat', total, zero)))
    dispatch.body.append(_op('EX_LocalVirtualFunction', VirtualFunctionName=GRANT,
                             Parameters=[_op('EX_ByteConst', Value=1), deepcopy(total)]))
    dispatch.skip_to(bypass)
    # Earlier adapters may already have branches in this wrapper.
    original = capture_graph(result, TICK)
    tick['ScriptBytecode'] = [*code[:2], *dispatch.body, *code[2:]]
    relocate_graph(result, TICK, original)
    dispatch.offsets(sum(expression_size(node) for node in code[:2]))
    if not audit_graph(result, TICK)['exact']:
        raise ValueError('economy.research-request: Tick branch relocation failed')
    return result
