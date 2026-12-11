"""Project native point-hit resource writes before a settlement veto."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _inherited, _op, _var
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_runtime_damage_events import DAMAGE, PAWNS, _Dispatch, _listeners, _prop


EVENT = 'damage.settlement-authorize'
CALLBACK = 'G2SDKCanCommitDamage'
ACTIVE = 'G2SDKProjectingDamage'
RESOURCE_HELPERS = {'set_HP_DEF_rate%', 'S114_DEF_debuff', 'S7_S67_DEF_buff', 'S81_DEF_buff',
                    'set_armor_DEF_cover_rate%', 'set_armor_DEF_rate%', 'get_DT_by_int',
                    'S79_shield_cover_rate%_DEF', 'set_shield_DEF_rate%', 'S116_set_DEF_rate%_Near_NNP_shield'}
LOCAL_WRITE = {'EX_Let', 'EX_LetBool'}
RESOURCE_MULTIPLIERS = {'hit_bullet_DMG_rate_HP', 'hit_bullet_DMG_rate_Armor_HP', 'hit_bullet_DMG_rate_shield'}


def _last(code, stop, width, predicate):
    for index in range(stop - 1, max(-1, stop - width - 1), -1):
        if predicate(code[index]):
            return index
    return None


def _calculation(asset, ops, first, resource):
    """Copy only the verified native arithmetic and its local out parameters."""
    if (not ops or ops[0].get('VirtualFunctionName') != first
            or f'Subtract_FloatFloat({resource},' not in ' '.join(render(asset, op) for op in ops)):
        raise ValueError(f'{EVENT}: native {resource} projection changed')
    for op in ops:
        kind = vm.type_name(op)
        if kind in LOCAL_WRITE:
            destination = op.get('VariableExpression', op.get('Variable'))
            value = op.get('AssignmentExpression', op.get('Expression'))
            nested_calls = {node['VirtualFunctionName'] for node in vm.walk(value) if 'VirtualFunctionName' in node}
            if vm.type_name(destination) == 'EX_LocalVariable' and nested_calls <= RESOURCE_MULTIPLIERS:
                continue
        elif op.get('VirtualFunctionName') in RESOURCE_HELPERS:
            if all(vm.type_name(pin) in ('EX_LocalVariable', 'EX_InstanceVariable') for pin in op['Parameters']):
                continue
        raise ValueError(f'{EVENT}: unexpected operation in native {resource} calculator: {render(asset, op)}')
    return deepcopy(ops)


def _sites(asset, code):
    sites = {}
    for index, commit in enumerate(code):
        name = commit.get('VirtualFunctionName')
        params = commit.get('Parameters') or ()
        if name not in ('set_HP_current', 'set_shield_current') or len(params) != 1:
            continue
        if vm.type_name(params[0]) != 'EX_SwitchValue':
            continue
        text = _last(code, index, 30, lambda op: op.get('VirtualFunctionName') == 'API_show_damage_text')
        if text is None:
            continue
        first = code[text + 1].get('VirtualFunctionName')
        proposed = deepcopy(params[0])
        if name == 'set_shield_current' and first == 'S79_shield_cover_rate%_DEF':
            site = (text, _calculation(asset, code[text + 1:index], first, 'shield_current'),
                    {'shield_current': proposed})
            key = 'shield'
        elif name == 'set_HP_current' and first == 'set_HP_DEF_rate%':
            anchor = _last(code, text, 26, lambda op: op.get('VirtualFunctionName') == 'stop_use_trace_loop')
            if anchor is None or render(asset, code[anchor + 1]) != 'UI_remove_get_up_bar(true)':
                raise ValueError(f'{EVENT}: direct HP side-effect boundary changed')
            site = (anchor, _calculation(asset, code[text + 1:index], first, 'HP_current'),
                    {'HP_current': proposed})
            key = 'health'
        elif name == 'set_HP_current' and first == 'set_armor_DEF_cover_rate%':
            armor = _last(code, text, 35, lambda op: op.get('VirtualFunctionName') == 'OFL_set_armor_current')
            start = _last(code, armor, 16, lambda op: op.get('VirtualFunctionName') == first) if armor is not None else None
            if (start is None or vm.type_name(code[start - 3]) != 'EX_PushExecutionFlow'
                    or [render(asset, op) for op in code[start - 2:start]] !=
                    ['stop_use_trace_loop()', 'UI_remove_get_up_bar(true)']
                    or [render(asset, op) for op in code[armor + 3:armor + 6]] !=
                    ['set_DEF_type(3)', 'set_player_phys_material(3)', 'C_AYA_move_speed_gain_shield_break()']):
                raise ValueError(f'{EVENT}: armor write or break boundary changed')
            armor_math = _calculation(asset, code[start:armor], first, 'Armor_current')
            armor_result = deepcopy(code[armor]['Parameters'][0])
            site = (start - 3, [*armor_math, *_calculation(asset, code[text + 1:index], first, 'HP_current')],
                    {'HP_current': proposed, 'Armor_current': armor_result})
            key = 'armor'
        else:
            continue
        if key in sites:
            raise ValueError(f'{EVENT}: repeated native {key} route')
        sites[key] = site
    if sites.keys() != {'health', 'armor', 'shield'}:
        raise ValueError(f'{EVENT}: expected the three verified point-hit routes')
    return sorted(sites.values(), key=lambda item: item[0], reverse=True)


def extend_damage_projection(asset, subscriptions, *, target):
    """Stop an authorized native hit before armor, shield, or health is written."""
    listeners = _listeners(subscriptions, EVENT)
    if not listeners:
        return asset
    result = deepcopy(asset)
    pawn = PAWNS[target]
    name = 'ExecuteUbergraph_' + pawn
    graph = _export(result, name)
    code = graph['ScriptBytecode']
    old = capture_graph(result, name)
    sites = _sites(result, code)
    protected = {old[id(code[index])][0] for index, _, _ in sites}
    for op in vm.walk(code):
        if (op.get('CodeOffset') in protected or op.get('PushingAddress') in protected
                or (vm.type_name(op) == 'EX_SkipOffsetConst' and op.get('Value') in protected)):
            raise ValueError(f'{EVENT}: a branch already enters the proposal boundary')
    graph_ref = result['Exports'].index(graph) + 1
    for export in result['Exports']:
        if export is not graph and any(_entry_call(op, graph_ref, name) and op['Parameters'][0]['Value'] in protected
                                       for op in vm.walk(export.get('ScriptBytecode') or [])):
            raise ValueError(f'{EVENT}: a wrapper already enters the proposal boundary')

    owner = _export(result, pawn + '_C')
    flag = _prop(owner, 'Is_DOT_hit', 'BoolProperty')
    if any(prop['Name'] == ACTIVE for prop in owner['LoadedProperties']):
        raise ValueError(f'{EVENT}: already installed')
    owner['LoadedProperties'].append(dict(deepcopy(flag), Name=ACTIVE, PropertyFlags='CPF_Transient'))
    activity = _var(ACTIVE, result['Exports'].index(owner) + 1)
    causer = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, causer, component_name='G2SDKSettlementAuthorizationComponent')
    dispatch.names.add(ACTIVE)
    allowed = dispatch.declare(flag, 'G2SDKDamageSettlementAuthorized')
    math = _import(result, 'KismetMathLibrary')
    negate = dispatch._ref('Not_PreBool', math)
    greater = dispatch._ref('Greater_FloatFloat', math)
    clamp = dispatch._ref('FClamp', math)
    resources = ('HP_current', 'Armor_current', 'shield_current')
    native = {field: _inherited(result, field) for field in resources}
    maxima = {field: _inherited(result, maximum) for field, maximum in
              [('Armor_current', 'Armor_max'), ('shield_current', 'shield_max')]}
    sources = [_inherited(result, field) for field in ('DMG_cause_loco', 'DMG_type_loco')]
    zero = _op('EX_FloatConst', Value='+0')
    layouts = {}

    def math_call(ref, *args):
        return _op('EX_CallMath', StackNode=ref, Parameters=deepcopy(list(args)))

    for index, calculator, proposals in sites:
        dispatch.body, dispatch.jumps = [], []
        bypass = dispatch.scope()
        bypass.append(dispatch.guard(math_call(negate, activity)))
        if 'HP_current' in proposals:
            bypass.append(dispatch.guard(math_call(greater, native['HP_current'], zero)))
        dispatch.body.extend(calculator)
        args = []
        for field in resources:
            value = proposals.get(field, native[field])
            if field in proposals and field in maxima:
                value = math_call(clamp, value, zero, maxima[field])
            args.extend((native[field], value))
        dispatch.body.append(_assign(deepcopy(activity), _op('EX_True'), 'EX_LetBool'))
        for path in listeners:
            missing, callback = dispatch.callback(path, CALLBACK, None, [*args, *sources])
            value = _context(deepcopy(dispatch.local), callback, allowed['Variable'])
            dispatch.body.append(_assign(deepcopy(allowed), value, 'EX_LetBool'))
            approved = dispatch.guard(math_call(negate, allowed))
            dispatch.body.append(_assign(deepcopy(activity), _op('EX_False'), 'EX_LetBool'))
            dispatch.body.append(_op('EX_PopExecutionFlow'))
            dispatch.skip_to([missing, approved])
        dispatch.body.append(_assign(deepcopy(activity), _op('EX_False'), 'EX_LetBool'))
        dispatch.skip_to(bypass)
        code[index:index] = dispatch.body
        layouts[id(dispatch.body[0])] = (dispatch.body, dispatch.jumps)

    relocate_graph(result, name, old)
    pc = 0
    for node in code:
        if id(node) in layouts:
            dispatch.body, dispatch.jumps = layouts[id(node)]
            dispatch.offsets(pc)
        pc += expression_size(node)
    if not audit_graph(result, name)['exact']:
        raise ValueError(f'{EVENT}: generated graph failed exact verification')
    return result
