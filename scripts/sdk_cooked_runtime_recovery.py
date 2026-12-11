"""Read opted-in recovery requests and commit through the Pawn's native setters."""

from copy import deepcopy

from sdk.runtime import CHARACTER_RECOVERY, GAMEPLAY_EVENTS
from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _finish_code, _inherited, _op
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _listeners, _prop


TICK = 'ReceiveTick'
CALLBACK = GAMEPLAY_EVENTS[CHARACTER_RECOVERY]
HEAL = 'reset_HP_step'
STAMINA = 'reset_steamina_current_to_max'
RESISTANCE = 'OFL_resistence_full'


def _native_entries(asset, target, resources):
    name = 'ExecuteUbergraph_' + PAWNS[target]
    graph = _export(asset, name)
    graph_index = asset['Exports'].index(graph) + 1
    code = graph['ScriptBytecode']
    offsets, pc = {}, 0
    for index, node in enumerate(code):
        offsets[pc] = index
        pc += expression_size(node)

    def entry(wrapper, parameters):
        body = wrapper['ScriptBytecode']
        shape = [vm.type_name(node) for node in body]
        if (shape[:parameters] != ['EX_LetValueOnPersistentFrame'] * parameters
                or shape[parameters + 1:] != ['EX_Return', 'EX_EndOfScript']
                or not _entry_call(body[parameters], graph_index, name)):
            raise ValueError(f'character recovery: native {wrapper["ObjectName"]} wrapper changed')
        args = body[parameters]['Parameters']
        if len(args) != 1 or vm.type_name(args[0]) != 'EX_IntConst' or args[0]['Value'] not in offsets:
            raise ValueError(f'character recovery: invalid {wrapper["ObjectName"]} entry')
        return offsets[args[0]['Value']]

    tick = _export(asset, TICK)
    entry(tick, 1)
    recovery = {
        HEAL: (3, 22, ('IsLocallyControlled()', 'Not_PreBool(Is_down?)',
                       'FClamp(', 'set_HP_current(', 'OFL_HP_check()')),
        STAMINA: (0, 8, ('IsLocallyControlled()', 'stamina_current := stamina_max',
                         'UI_update_stamina_text_current(stamina_current, false, true)',
                         '"reset_stamina_current"', 'is_stamina_reseting? := false')),
        RESISTANCE: (0, 3, ('resistence_state_current := resistence_state_max',
                            'UI_update_resistence_current(resistence_state_current)')),
    }
    for _, _, _, function in resources:
        arity, size, expected = recovery[function]
        start = entry(_export(asset, function), arity)
        lines = '\n'.join(render(asset, node) for node in code[start:start + size])
        if not all(marker in lines for marker in expected):
            raise ValueError(f'character recovery: original effects for {function} changed')
    return tick


def extend_recovery_requests(asset, subscriptions, *, target):
    listeners = _listeners(subscriptions, CHARACTER_RECOVERY)
    if not listeners:
        return asset
    if target not in PAWNS:
        raise ValueError('character recovery requires a player or companion')
    resources = [(0, 'HP_current', 'HP_max', HEAL),
                 (2, 'resistence_state_current', 'resistence_state_max', RESISTANCE)]
    if target == 'player':
        resources.insert(1, (1, 'stamina_current', 'stamina_max', STAMINA))

    result = deepcopy(asset)
    tick = _native_entries(result, target, resources)
    code = tick['ScriptBytecode']
    donor = _prop(_export(result, HEAL), 'HP_to_reset', 'FloatProperty')
    component = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, tick, component, component_name='G2SDKRecoveryComponent')
    amount = dispatch.declare(donor, 'G2SDKRecoveryAmount')
    engine = dispatch._ref('/Script/Engine', 0, 'Package')
    math = dispatch._ref('KismetMathLibrary', engine, 'Class')
    greater = dispatch._ref('Greater_FloatFloat', math)
    subtract = dispatch._ref('Subtract_FloatFloat', math)
    equal = dispatch._ref('EqualEqual_FloatFloat', math)
    negate = dispatch._ref('Not_PreBool', math)
    zero = _op('EX_FloatConst', Value='+0')
    hp = _inherited(result, 'HP_current')
    hp_max = _inherited(result, 'HP_max')
    down_flags = [_inherited(result, name)
                  for name in ('Is_down?', 'Is_down/GetUp_anim', 'CC_TEN_down_skill_start')]
    resource_fields = [(resource, _inherited(result, current), _inherited(result, maximum), function)
                       for resource, current, maximum, function in resources]

    def math_call(ref, *args):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(args)))

    def native(function, *args):
        return _op('EX_LocalVirtualFunction', VirtualFunctionName=function,
                   Parameters=deepcopy(list(args)))

    def alive():
        return [dispatch.guard(test) for test in (
            native('IsLocallyControlled'), math_call(greater, hp, zero), math_call(greater, hp_max, zero),
            *(math_call(negate, flag) for flag in down_flags),
        )]

    bypass = dispatch.scope() + alive()
    for path in listeners:
        missing, role = dispatch.bind_component(path)
        unavailable = [missing]
        for resource, current, maximum, function in resource_fields:
            callback = dispatch.component_call(role, CALLBACK, [
                _op('EX_ByteConst', Value=resource), current, maximum,
            ])
            dispatch.body.append(_assign(deepcopy(amount), _context(deepcopy(dispatch.local), callback,
                                                                    amount['Variable'])))
            # The author can run arbitrary gameplay during a synchronous callback.
            bypass += [dispatch.guard(dispatch.valid(_op('EX_Self'))), *alive()]
            unavailable.append(dispatch.guard(dispatch.valid(dispatch.local)))
            invalid = [dispatch.guard(math_call(greater, amount, zero)),
                       dispatch.guard(math_call(equal, math_call(subtract, amount, amount), zero))]
            invalid.append(dispatch.guard(math_call(greater, maximum, current)))
            args = (amount, _op('EX_False'), _op('EX_False')) if function == HEAL else ()
            dispatch.body.append(native(function, *args))
            dispatch.skip_to(invalid)
        dispatch.skip_to(unavailable)
    dispatch.skip_to(bypass)
    dispatch.offsets(sum(expression_size(node) for node in code[:2]))
    _finish_code(tick, [*code[:2], *dispatch.body, *code[2:]])
    if not audit_graph(result, TICK)['exact']:
        raise ValueError('character recovery: generated ReceiveTick failed exact VM verification')
    return result
