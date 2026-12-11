"""Allow an owned weapon to replace a normal native trace after ammo is spent."""

from copy import deepcopy

from sdk.runtime import GAMEPLAY_EVENTS, WEAPON_RELOAD_COMMITTED
from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _inherited, _op
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _prop


CALLBACK = 'G2SDKHandleWeaponTrace'
AUTHORIZE = 'G2SDKCanFireWeapon'
CONTINUATION = {
    'player': ('recoil_event', 'EVE_play_shooting_montage'),
    'companion': ('EVE_play_shooting_montage',),
}


def _trace_sites(code, target):
    sites = []
    suffix = CONTINUATION[target]
    for i, (cost, trace) in enumerate(zip(code, code[1:]), 1):
        if (cost.get('VirtualFunctionName') == 'shooting_cost_ammo'
                and trace.get('VirtualFunctionName') == 'shooting_trace_event'):
            tail = tuple(op.get('VirtualFunctionName') for op in code[i + 1:i + 1 + len(suffix)])
            if tail != suffix or len(cost.get('Parameters', ())) != 1 or trace.get('Parameters') != []:
                raise ValueError(f'weapon.trace: native paid {target} shot changed')
            sites.append(i)
    if len(sites) != (2 if target == 'player' else 1):
        raise ValueError(f'weapon.trace: expected native paid {target} shots')
    return sites


def _authorization_sites(asset, code):
    sites = []
    for trace in _trace_sites(code, 'player'):
        cost = trace - 1
        site, = [i + 2 for i in range(cost - 12, cost) if
                 'Greater_IntInt(Ammo_current_state, 0)' in render(asset, code[i])]
        guard, continuation = code[site - 1:site + 1]
        if (vm.type_name(guard) != 'EX_JumpIfNot'
                or guard.get('BooleanExpression') != code[site - 2].get('VariableExpression')
                or vm.type_name(continuation) != 'EX_PushExecutionFlow'
                or vm.type_name(code[site - 3]) != 'EX_PopExecutionFlow'):
            raise ValueError('weapon.can-fire: native ammo guard changed')
        special = None
        if render(asset, code[site + 1]) == 'On_shooting_event := true':
            match_slot, needs_bypass, invert, branch = code[site + 2:site + 6]
            if (not render(asset, match_slot).endswith('EqualEqual_IntInt(weapon_in_used, 3)')
                    or 'BooleanAND(CC_ten_U_skill_mode,' not in render(asset, needs_bypass)
                    or vm.type_name(branch) != 'EX_JumpIfNot'
                    or branch['BooleanExpression'] != invert['VariableExpression']):
                raise ValueError('weapon.can-fire: native free shot branch changed')
            if (needs_bypass['AssignmentExpression']['Parameters'][1] != match_slot['VariableExpression']
                    or invert['AssignmentExpression']['Parameters'] != [needs_bypass['VariableExpression']]):
                raise ValueError('weapon.can-fire: native free shot predicate changed')
            combined = deepcopy(needs_bypass['AssignmentExpression'])
            combined['Parameters'][1] = deepcopy(match_slot['AssignmentExpression'])
            special = deepcopy(invert['AssignmentExpression'])
            special['Parameters'][0] = combined
        elif render(asset, code[site + 3]).split('(')[0] != 'CC_AYA_A91_cast_ammo':
            raise ValueError('weapon.can-fire: native semi-auto cost selection changed')
        sites.append((site, special, code[site - 2]['AssignmentExpression']['Parameters'][0]))
    if sum(special is not None for _, special, _ in sites) != 1:
        raise ValueError('weapon.can-fire: expected one native free shot bypass')
    return sites


def extend_weapon_fire_authorization(asset, listeners):
    """Authorize the player's normal shot before native payment or presentation."""
    if not listeners:
        return asset
    result = deepcopy(asset)
    name = 'ExecuteUbergraph_' + PAWNS['player']
    graph = _export(result, name)
    old = capture_graph(result, name)
    code = graph['ScriptBytecode']
    sites = _authorization_sites(result, code)
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    pawn = _export(result, PAWNS['player'] + '_C')
    dispatch = _Dispatch(result, graph, actor, component_name='G2SDKWeaponAuthorizationComponent')
    allowed = dispatch.declare(_prop(pawn, 'Is_DOT_hit', 'BoolProperty'), 'G2SDKWeaponAuthorized')
    row = _inherited(result, 'Gun_type_number_current')
    slot = _inherited(result, 'weapon_in_used')
    equal = dispatch._ref('EqualEqual_IntInt', _import(result, 'KismetMathLibrary'))
    layouts = []
    for index, special, ammo in reversed(sites):
        original_pc = old[id(code[index])][0]
        dispatch.body, dispatch.jumps = [], []
        resume = dispatch.scope()
        if special is not None:
            resume.append(dispatch.guard(special))
        for row_id, path in sorted(listeners.items()):
            matches = _op('EX_CallMath', StackNode=equal,
                          Parameters=[deepcopy(row), _op('EX_IntConst', Value=row_id)])
            other_weapon = dispatch.guard(matches)
            missing, callback = dispatch.callback(path, AUTHORIZE, None, [slot, row, ammo])
            resume.append(missing)
            value = _context(deepcopy(dispatch.local), callback, allowed['Variable'])
            dispatch.body.append(_assign(deepcopy(allowed), value, 'EX_LetBool'))
            denied = dispatch.guard(deepcopy(allowed))
            dispatch.body.append(_op('EX_Jump', CodeOffset=original_pc))
            dispatch.skip_to([denied])
            # This is the native status-veto unwind before the shot pushes its own continuations.
            dispatch.body.append(deepcopy(code[index - 3]))
            dispatch.skip_to([other_weapon])
        dispatch.skip_to(resume)
        code[index:index] = dispatch.body
        layouts.append((dispatch.body, dispatch.jumps))
    relocate_graph(result, name, old)
    _finalize_dispatches(result, name, code, dispatch, layouts)
    return result


def _finalize_dispatches(result, name, code, dispatch, layouts):
    pending = {id(body[0]): (body, jumps) for body, jumps in layouts}
    pc = 0
    for node in code:
        if id(node) in pending:
            dispatch.body, dispatch.jumps = pending[id(node)]
            dispatch.offsets(pc)
        pc += expression_size(node)
    if not audit_graph(result, name)['exact']:
        raise ValueError('weapon dispatch failed exact VM verification')


def extend_weapon_reload_started(asset, listeners):
    """Notify an owned weapon when native loading changes from inactive to active."""
    if not listeners:
        return asset
    result = deepcopy(asset)
    name = 'ExecuteUbergraph_' + PAWNS['player']
    graph = _export(result, name)
    old = capture_graph(result, name)
    code = graph['ScriptBytecode']
    lines = [render(result, op) for op in code]
    sites = [i for i, line in enumerate(lines) if line == 'Is_reloading? := true']
    if len(sites) != 2:
        raise ValueError('weapon.reload-started: expected both native reload commits')
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    pawn = _export(result, PAWNS['player'] + '_C')
    dispatch = _Dispatch(result, graph, actor, component_name='G2SDKWeaponReloadComponent')
    was_reloading = dispatch.declare(_prop(pawn, 'Is_DOT_hit', 'BoolProperty'), 'G2SDKWasReloading')
    row = _inherited(result, 'Gun_type_number_current')
    slot = _inherited(result, 'weapon_in_used')
    ammo = _inherited(result, 'Ammo_current_state')
    math = _import(result, 'KismetMathLibrary')
    equal = dispatch._ref('EqualEqual_IntInt', math)
    negate = dispatch._ref('Not_PreBool', math)
    layouts = []
    for index in reversed(sites):
        end = index + (3 if lines[index + 1] == 'Is_N-shotgun_reloading? := true' else 2)
        if lines[end - 1:end + 1] != ['reloading_montage_stop := false', 'AOI_MMJ_skill_GunShield_reload(true)']:
            raise ValueError('weapon.reload-started: native reload commit sequence changed')
        dispatch.body, dispatch.jumps = [], []
        bypass = dispatch.scope()
        bypass.append(dispatch.guard(_op('EX_CallMath', StackNode=negate, Parameters=[deepcopy(was_reloading)])))
        for row_id, path in sorted(listeners.items()):
            other = dispatch.guard(_op('EX_CallMath', StackNode=equal,
                                       Parameters=[deepcopy(row), _op('EX_IntConst', Value=row_id)]))
            missing, callback = dispatch.callback(path, 'G2SDKWeaponReloadStarted', None, [slot, row, ammo])
            dispatch.body.append(_context(deepcopy(dispatch.local), callback))
            dispatch.skip_to([other, missing])
        dispatch.skip_to(bypass)
        code[end:end] = dispatch.body
        layouts.append((dispatch.body, dispatch.jumps))
        native = code[index]
        snapshot = _assign(deepcopy(was_reloading), deepcopy(native['VariableExpression']), 'EX_LetBool')
        old[id(snapshot)] = old.pop(id(native))
        code.insert(index, snapshot)
    relocate_graph(result, name, old)
    _finalize_dispatches(result, name, code, dispatch, layouts)
    return result


def _reload_commit_sites(asset, code, layout):
    lines = [render(asset, op) for op in code]
    indices = {layout[id(node)][0]: index for index, node in enumerate(code)}
    cache_write = 'let Ammo_current_cache := Ammo_current_state'
    refresh = [
        'save_ammo_pack_current_by_weaopn()', 'save_ammo_mag_current_by_weapon()',
        'check_ammo_low()', 'UI_update_ammo_current(Ammo_current_state)',
        'UI_update_ammo_pack(Ammo_pack_current)',
    ]
    writes, notifications = [], set()
    for i, line in enumerate(lines[:-1]):
        if not line.startswith('let Ammo_current_state := ') or vm.type_name(code[i + 1]) != 'EX_Jump':
            continue
        destination = indices.get(code[i + 1]['CodeOffset'])
        if destination is None or lines[destination] != cache_write:
            continue
        start = destination + 1
        if lines[start] == 'let Ammo_pack_current := 0' and vm.type_name(code[start + 1]) == 'EX_Jump':
            start = indices[code[start + 1]['CodeOffset']]
        if lines[start:start + len(refresh)] == refresh:
            writes.append(i)
            notifications.add(start + len(refresh))
    if (len(writes), len(notifications)) != (10, 8):
        raise ValueError('weapon.reload-committed: stock ammo writes or reload settlement changed')
    return writes, notifications


def extend_weapon_reload_committed(asset, listeners):
    """Only notify positive, native ammo transfers after stock save and UI refresh."""
    if not listeners:
        return asset
    result = deepcopy(asset)
    name = 'ExecuteUbergraph_' + PAWNS['player']
    graph = _export(result, name)
    old = capture_graph(result, name)
    code = graph['ScriptBytecode']
    writes, notifications = _reload_commit_sites(result, code, old)
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, actor, component_name='G2SDKReloadCommitComponent')
    previous = dispatch.declare(_prop(graph, '___int_Variable_55', 'IntProperty'), 'G2SDKMagazineBeforeReload')
    row, slot, ammo, reserve = (_inherited(result, prop) for prop in (
        'Gun_type_number_current', 'weapon_in_used', 'Ammo_current_state', 'Ammo_pack_current'))
    math = _import(result, 'KismetMathLibrary')
    equal = dispatch._ref('EqualEqual_IntInt', math)
    greater = dispatch._ref('Greater_IntInt', math)
    edits, layouts = {}, []
    for index in sorted(notifications):
        dispatch.body, dispatch.jumps = [], []
        bypass = dispatch.scope()
        bypass.append(dispatch.guard(_op('EX_LocalVirtualFunction',
                                         VirtualFunctionName='IsLocallyControlled', Parameters=[])))
        bypass.append(dispatch.guard(_op('EX_CallMath', StackNode=greater,
                                         Parameters=[deepcopy(ammo), deepcopy(previous)])))
        for row_id, path in sorted(listeners.items()):
            other = dispatch.guard(_op('EX_CallMath', StackNode=equal,
                                       Parameters=[deepcopy(row), _op('EX_IntConst', Value=row_id)]))
            missing, callback = dispatch.callback(path, GAMEPLAY_EVENTS[WEAPON_RELOAD_COMMITTED],
                                                  None, [slot, row, previous, ammo, reserve])
            dispatch.body.append(_context(deepcopy(dispatch.local), callback))
            dispatch.skip_to([other, missing])
        dispatch.skip_to(bypass)
        edits[index] = dispatch.body
        layouts.append((dispatch.body, dispatch.jumps))
    for index in writes:
        snapshot = _assign(deepcopy(previous), deepcopy(ammo))
        old[id(snapshot)] = old.pop(id(code[index]))
        edits[index] = [snapshot]
    for index in sorted(edits, reverse=True):
        code[index:index] = edits[index]
    relocate_graph(result, name, old)
    _finalize_dispatches(result, name, code, dispatch, layouts)
    return result


def extend_weapon_trace(asset, listeners, *, target):
    """Keep stock ammo, action and special trace routes on the original Pawn."""
    if not listeners:
        return asset
    result = deepcopy(asset)
    name = 'ExecuteUbergraph_' + PAWNS[target]
    graph = _export(result, name)
    old = capture_graph(result, name)
    code = graph['ScriptBytecode']
    sites = _trace_sites(code, target)
    actor = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    pawn = _export(result, PAWNS[target] + '_C')
    flag = _prop(pawn, 'Is_DOT_hit', 'BoolProperty')
    dispatch = _Dispatch(result, graph, actor, component_name='G2SDKWeaponTraceComponent')
    handled = dispatch.declare(flag, 'G2SDKWeaponTraceHandled')
    row = _inherited(result, 'Gun_type_number_current')
    slot = _inherited(result, 'weapon_in_used')
    math = _import(result, 'KismetMathLibrary')
    equal = dispatch._ref('EqualEqual_IntInt', math)
    layouts = []

    for i in reversed(sites):
        continuation = code[i + 1]
        continuation_pc = old[id(continuation)][0]
        dispatch.body, dispatch.jumps = [], []
        outside_scope = dispatch.scope()
        for row_id, path in sorted(listeners.items()):
            matches = _op('EX_CallMath', StackNode=equal, Parameters=[deepcopy(row), _op('EX_IntConst', Value=row_id)])
            wrong_weapon = dispatch.guard(matches)
            missing, callback = dispatch.callback(path, CALLBACK, None, [slot, row])
            result_value = _context(deepcopy(dispatch.local), callback, handled['Variable'])
            dispatch.body.append(_assign(deepcopy(handled), result_value, 'EX_LetBool'))
            fallback = dispatch.guard(deepcopy(handled))
            dispatch.body.append(_op('EX_Jump', CodeOffset=continuation_pc))
            dispatch.skip_to([wrong_weapon])
            outside_scope.extend((missing, fallback))
        dispatch.skip_to(outside_scope)
        code[i:i] = dispatch.body
        layouts.append((dispatch.body, dispatch.jumps))

    relocate_graph(result, name, old)
    _finalize_dispatches(result, name, code, dispatch, layouts)
    return result
