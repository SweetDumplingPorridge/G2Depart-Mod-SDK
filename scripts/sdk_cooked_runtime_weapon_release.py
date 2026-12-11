"""Offer one original semi-automatic shot on release for a bound author weapon."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, WEAPON_FIRE_ON_RELEASE
from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _prop
from scripts.sdk_cooked_runtime_events import FIRE_BINDINGS


GRAPH = 'ExecuteUbergraph_' + PAWNS['player']
COMPONENT = 'G2SDKPendingFireComponent'
ROW = 'G2SDKPendingFireRow'
SLOT = 'G2SDKPendingFireSlot'
CANCEL_FLAGS = {
    'Is_changeing_weapon? := true': 13,
    'Is_reloading? := true': 2,
}
CANCEL_PREFIXES = {'Is_down? := ': 4, 'handle_weapon := ': 2}
ACTION_BLOCKERS = ('Is_reloading?', 'Is_changeing_weapon?', 'Is_down?', 'Is_death?',
                   'CC_AYA_U_skill_begin_attack', 'CC_YUK_U_skill_IK',
                   'CC_ten_U_skill_mode', 'CC_MMJ_skill_GunShield_mode')


def _native_input(asset, event, graph):
    wrapper = _export(asset, FIRE_BINDINGS[event][0])
    code = wrapper['ScriptBytecode']
    if (len(code) < 4 or vm.type_name(code[0]) != 'EX_LetValueOnPersistentFrame'
            or [vm.type_name(node) for node in code[-2:]] != ['EX_Return', 'EX_EndOfScript']
            or not _entry_call(code[1], asset['Exports'].index(graph) + 1, GRAPH)
            or len(code[1].get('Parameters', ())) != 1
            or vm.type_name(code[1]['Parameters'][0]) != 'EX_IntConst'):
        raise ValueError(f'weapon.fire-on-release: native {event} wrapper changed')
    return wrapper


def _clear_pending(component):
    return _assign(deepcopy(component), _op('EX_NoObject'), 'EX_LetObj')


def _invalidate(asset, graph, pending, pending_row):
    code = graph['ScriptBytecode']
    lines = [render(asset, op) for op in code]
    sites = []
    for signature, count in (*CANCEL_FLAGS.items(), *CANCEL_PREFIXES.items()):
        found = [n for n, line in enumerate(lines)
                 if line == signature or (signature.endswith(' := ') and line.startswith(signature))]
        if len(found) != count:
            raise ValueError(f'weapon.fire-on-release: native cancellation transaction changed: {signature}')
        sites.extend(found)
    original = capture_graph(asset, GRAPH)
    for n in sorted(sites, reverse=True):
        code[n + 1:n + 1] = [
            _clear_pending(pending),
            _assign(deepcopy(pending_row), _op('EX_IntConst', Value=-1)),
        ]
    relocate_graph(asset, GRAPH, original)


def _install_edge(asset, wrapper, dispatch):
    original = capture_graph(asset, wrapper['ObjectName'])
    code = wrapper['ScriptBytecode']
    code[1:1] = dispatch.body
    relocate_graph(asset, wrapper['ObjectName'], original)
    dispatch.offsets(expression_size(code[0]))
    if not audit_graph(asset, wrapper['ObjectName'])['exact']:
        raise ValueError('weapon.fire-on-release: native input wrapper failed readback audit')


def extend_weapon_fire_on_release(asset, listeners):
    if not listeners:
        return asset
    result = deepcopy(asset)
    graph = _export(result, GRAPH)
    press = _native_input(result, 'fire.pressed', graph)
    release = _native_input(result, 'fire.released', graph)
    native_press = deepcopy(press['ScriptBytecode'][1])
    bypass_press = expression_size(press['ScriptBytecode'][0]) + expression_size(native_press)
    pawn = _export(result, PAWNS['player'] + '_C')
    owner = result['Exports'].index(pawn) + 1
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    number = _prop(graph, '___int_Variable_55', 'IntProperty')
    bool_template = _prop(pawn, 'Is_DOT_hit', 'BoolProperty')
    check_press = _Dispatch(result, press, actor, component_name='G2SDKPressComponent')
    check_release = _Dispatch(result, release, actor, component_name='G2SDKReleaseComponent')
    engine = check_press._ref('/Script/Engine', 0, 'Package')
    component = check_press._ref('ActorComponent', engine, 'Class')
    for prop in (dict(actor, Name=COMPONENT, PropertyClass=component),
                 dict(number, Name=ROW), dict(number, Name=SLOT)):
        if any(existing['Name'] == prop['Name'] for existing in pawn['LoadedProperties']):
            raise ValueError('weapon.fire-on-release: pending state already exists')
        pawn['LoadedProperties'].append(dict(prop, PropertyFlags='CPF_Transient'))
        check_press.names.add(prop['Name'])
    pending, pending_row, pending_slot = (_var(name, owner) for name in (COMPONENT, ROW, SLOT))
    row, slot, ammo, mode, handle, ready = (_inherited(result, name) for name in (
        'Gun_type_number_current', 'weapon_in_used', 'Ammo_current_state', 'CW_Firemodes',
        'handle_weapon', 'FireDelayComplete'))
    blockers = [_inherited(result, name) for name in ACTION_BLOCKERS]
    math = _import(result, 'KismetMathLibrary')

    def call(dispatch, name, *args):
        return _op('EX_CallMath', StackNode=dispatch._ref(name, math), Parameters=deepcopy(list(args)))

    def eligible(dispatch):
        conditions = [
            _op('EX_LocalVirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]),
            deepcopy(handle),
            call(dispatch, 'EqualEqual_ByteByte', mode, _op('EX_ByteConst', Value=0)),
            call(dispatch, 'Greater_IntInt', ammo, _op('EX_IntConst', Value=0)),
            *(call(dispatch, 'Not_PreBool', value) for value in blockers),
        ]
        return [dispatch.guard(condition) for condition in conditions]

    check_press.body.append(_clear_pending(pending))
    skip = check_press.scope() + eligible(check_press)
    for row_id, path in sorted(listeners.items()):
        other = check_press.guard(call(check_press, 'EqualEqual_IntInt', row, _op('EX_IntConst', Value=row_id)))
        absent, _ = check_press.bind_component(path)
        check_press.body.extend([
            _assign(deepcopy(pending), deepcopy(check_press.local), 'EX_LetObj'),
            _assign(deepcopy(pending_row), deepcopy(row)),
            _assign(deepcopy(pending_slot), deepcopy(slot)),
            _op('EX_Jump', CodeOffset=bypass_press),
        ])
        check_press.skip_to([other, absent])
    check_press.skip_to(skip)
    _install_edge(result, press, check_press)

    original_component = check_release.declare(actor, 'G2SDKRequestedFireComponent', PropertyClass=component)
    allowed = check_release.declare(bool_template, 'G2SDKReleaseFireAllowed')
    check_release.body.extend([
        _assign(deepcopy(original_component), deepcopy(pending), 'EX_LetObj'),
        _clear_pending(pending),
    ])
    skip = check_release.scope()
    skip.append(check_release.guard(check_release.valid(original_component)))
    skip += eligible(check_release)
    skip.extend([check_release.guard(deepcopy(ready)),
                 check_release.guard(call(check_release, 'EqualEqual_IntInt', row, pending_row)),
                 check_release.guard(call(check_release, 'EqualEqual_IntInt', slot, pending_slot))])
    callback_name = GAMEPLAY_EVENTS[WEAPON_FIRE_ON_RELEASE]
    for row_id, path in sorted(listeners.items()):
        other = check_release.guard(call(check_release, 'EqualEqual_IntInt', row, _op('EX_IntConst', Value=row_id)))
        absent, callback = check_release.callback(path, callback_name, None, [slot, row, ammo])
        skip.extend([absent, check_release.guard(call(check_release, 'EqualEqual_ObjectObject',
                                                       original_component, check_release.local))])
        value = _context(deepcopy(check_release.local), callback, allowed['Variable'])
        check_release.body.append(_assign(deepcopy(allowed), value, 'EX_LetBool'))
        skip.append(check_release.guard(deepcopy(allowed)))
        # The callback can change gameplay state synchronously. The stock press
        # still handles normal action guards, ammo payment and the shot itself.
        skip += eligible(check_release)
        skip.extend([check_release.guard(deepcopy(ready)),
                     check_release.guard(call(check_release, 'EqualEqual_IntInt', row, pending_row)),
                     check_release.guard(call(check_release, 'EqualEqual_IntInt', slot, pending_slot))])
        absent, _ = check_release.bind_component(path)
        skip.extend([absent, check_release.guard(call(check_release, 'EqualEqual_ObjectObject',
                                                       original_component, check_release.local))])
        check_release.body.append(deepcopy(native_press))
        done = _op('EX_Jump', CodeOffset=0)
        check_release.body.append(done)
        skip.append(done)
        check_release.skip_to([other])
    check_release.skip_to(skip)
    _install_edge(result, release, check_release)
    _invalidate(result, graph, pending, pending_row)
    return result
