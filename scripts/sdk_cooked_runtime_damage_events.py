"""Bind synchronous stand-alone combat callbacks to verified retail routes."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import (
    _assign, _context, _export, _finish_code, _import, _inherited, _op, _var,
)
from scripts.sdk_cooked_graph_layout import _entry_call, audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names


DAMAGE = 'ROC_apply_HIT_shield_DMG'
PAWNS = {'player': 'Player_BP_Child', 'companion': 'Player_BP_AI_friend'}
ENEMY = 'MG_AI_enemy_slasher_main'
COMPONENT = 'G2SDKCombatEventComponent'
PROPOSAL = 'G2SDKCombatProposedDamage'
AUTHORIZED = 'G2SDKCombatDamageAuthorized'
DISPATCHING = 'G2SDKCombatDispatchingDamage'
DOT_DISPATCHING = 'G2SDKCombatDispatchingDot'
DOT_AUTHORIZATION = 'damage.dot-authorize'
FLOAT_MAX = 3.4028234663852886e38


def _field(term):
    return term.get('Variable', {}).get('New', {}).get('Path', [])


def _prop(export, name, expected):
    entries = [p for p in export['LoadedProperties'] if p['Name'] == name
               and p['SerializedType'] == expected]
    if len(entries) != 1:
        raise ValueError(f"{export['ObjectName']}: expected {expected} field {name}")
    return entries[0]


def _class_name(asset, prop):
    index = prop.get('PropertyClass', 0)
    return asset['Imports'][-index - 1]['ObjectName'] if -len(asset['Imports']) <= index < 0 else None


def _listeners(subscriptions, event):
    return [path for path, events in subscriptions.items() if event in events]


class _Dispatch:
    def __init__(self, asset, function, actor_template, *, component_name=COMPONENT):
        self.asset = asset
        self.function = function
        self.owner = asset['Exports'].index(function) + 1
        self.required = set()
        self.names = set()
        self.body = []
        self.jumps = []

        engine = self._ref('/Script/Engine', 0, 'Package')
        self.actor = self._ref('Actor', engine, 'Class')
        component = self._ref('ActorComponent', engine, 'Class')
        system = self._ref('KismetSystemLibrary', engine, 'Class')
        self.lookup = self._ref('GetComponentByClass', self.actor)
        self.authority = self._ref('HasAuthority', self.actor)
        self.standalone = self._ref('IsStandalone', system)
        self.is_valid = self._ref('IsValid', system)
        self.local = self.declare(actor_template, component_name, PropertyClass=component)

    def _ref(self, name, owner, cls='Function', package='/Script/CoreUObject'):
        ref = _import(self.asset, name, owner, cls, package)
        self.required.add(ref)
        self.names.update((name, cls, package))
        return ref

    def declare(self, template, name, **fields):
        if any(prop['Name'] == name for prop in self.function['LoadedProperties']):
            raise ValueError(f'{self.function["ObjectName"]}: event adapter already installed')
        self.function['LoadedProperties'].append(dict(
            deepcopy(template), Name=name, PropertyFlags='CPF_None', **fields,
        ))
        self.names.add(name)
        return _var(name, self.owner, local=True)

    def guard(self, condition):
        op = _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0)
        self.body.append(op)
        return op

    def skip_to(self, jumps, destination=None):
        self.jumps.extend((jump, len(self.body) if destination is None else destination) for jump in jumps)

    def scope(self):
        return [
            self.guard(_op('EX_CallMath', StackNode=self.standalone, Parameters=[_op('EX_Self')])),
            self.guard(_op('EX_FinalFunction', StackNode=self.authority, Parameters=[])),
        ]

    def valid(self, value):
        return _op('EX_CallMath', StackNode=self.is_valid, Parameters=[deepcopy(value)])

    def bind_component(self, path, actor=None):
        package, kind = path.rsplit('.', 1)
        outer = self._ref(package, 0, 'Package')
        role = self._ref(kind, outer, 'BlueprintGeneratedClass', '/Script/Engine')
        find = _op('EX_FinalFunction', StackNode=self.lookup,
                   Parameters=[_op('EX_ObjectConst', Value=role)])
        if actor is not None:
            find = _context(deepcopy(actor), find, self.local['Variable'])
        self.body.append(_assign(deepcopy(self.local), find, 'EX_LetObj'))
        return self.guard(self.valid(self.local)), role

    def component_call(self, role, name, parameters):
        handler = self._ref(name, role)
        return _op('EX_FinalFunction', StackNode=handler, Parameters=deepcopy(parameters))

    def callback(self, path, name, actor, parameters):
        present, role = self.bind_component(path, actor)
        return present, self.component_call(role, name, parameters)

    def offsets(self, entry):
        values = [entry]
        for op in self.body:
            values.append(values[-1] + expression_size(op))
        for jump, position in self.jumps:
            jump['CodeOffset'] = values[position]
        dependencies = self.function['CreateBeforeSerializationDependencies']
        dependencies.extend(ref for ref in sorted(self.required) if ref not in dependencies)
        add_names(self.asset, sorted(self.names))


def _verify_damage_source(asset, target):
    wrapper = _export(asset, DAMAGE)
    pawn = PAWNS[target]
    owner = _export(asset, pawn + '_C')
    graph = _export(asset, 'ExecuteUbergraph_' + pawn)
    shape = [vm.type_name(op) for op in wrapper['ScriptBytecode']]
    if not audit_graph(asset, DAMAGE)['exact'] or shape != (
            ['EX_LetValueOnPersistentFrame'] * 11 + ['EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript']):
        if any(p['Name'] == COMPONENT for p in wrapper['LoadedProperties']):
            raise ValueError('damage.before was already installed')
        raise ValueError('damage.before native receiver wrapper changed')
    if 'FUNC_NetClient' not in wrapper['FunctionFlags']:
        raise ValueError('damage.before receiver is not the native client RPC')
    call = wrapper['ScriptBytecode'][-3]
    if asset['Exports'][call['StackNode'] - 1] is not graph:
        raise ValueError('damage.before receiver graph changed')
    args = call['Parameters']
    graph_proof = audit_graph(asset, graph['ObjectName'])
    offsets = []
    address = 0
    for op in graph['ScriptBytecode']:
        offsets.append(address)
        address += expression_size(op)
    if not graph_proof['exact'] or len(args) != 1 or args[0]['Value'] not in offsets:
        raise ValueError('damage.before receiver entrypoint is invalid')
    root = offsets.index(args[0]['Value'])
    native = graph['ScriptBytecode'][root:root + 11]
    names = [_field(op.get('Variable', op.get('VariableExpression', {}))) for op in native[:9]]
    if names != [[name] for name in (
            'Hit_type_loco', 'DMG_loco', 'DMG_type_loco', 'DMG_cause_loco', 'hit_from_loco',
            'hit_location_loco', 'hit_normal_loco', 'hit_bone_name_loco', 'Is_DOT_hit')]:
        raise ValueError('damage.before native pre-resource snapshot changed')
    if ('Not_PreBool(QS_quest_HP_lock)' not in render(asset, native[9])
            or vm.type_name(native[10]) != 'EX_JumpIfNot'):
        raise ValueError('damage.before native quest guard changed')
    return wrapper, owner


def extend_damage_before_events(asset, subscriptions, *, target):
    """Authorize damage, then run modifiers before any native receiver writes."""
    listeners = _listeners(subscriptions, 'damage.before')
    authorizers = _listeners(subscriptions, 'damage.authorize')
    if not listeners and not authorizers:
        return asset
    if target not in PAWNS:
        raise ValueError('damage.before requires a player or companion target')
    result = deepcopy(asset)
    wrapper, owner = _verify_damage_source(result, target)
    amount = _prop(wrapper, 'DMG', 'FloatProperty')
    causer = _prop(wrapper, 'Damage_cause', 'ObjectProperty')
    damage_type = _prop(wrapper, 'Damage_type', 'ObjectProperty')
    _prop(wrapper, 'Hit_type_loco', 'ByteProperty')
    if _class_name(result, causer) != 'Actor' or _class_name(result, damage_type) != 'DamageType':
        raise ValueError('damage.before native causer or damage type changed')
    dispatch = _Dispatch(result, wrapper, causer)
    proposal = dispatch.declare(amount, PROPOSAL) if listeners else None
    owner_ref = result['Exports'].index(owner) + 1
    lock = _var('QS_quest_HP_lock', owner_ref)
    if not any(p['Name'] == 'QS_quest_HP_lock' and p['SerializedType'] == 'BoolProperty'
               for p in owner['LoadedProperties']):
        raise ValueError('damage.before could not resolve native quest lock')
    activity = _var(DISPATCHING, owner_ref)
    owner['LoadedProperties'].append(dict(
        deepcopy(_prop(owner, 'Is_DOT_hit', 'BoolProperty')), Name=DISPATCHING, PropertyFlags='CPF_Transient',
    ))
    dispatch.names.add(DISPATCHING)
    names = ['DMG', 'Damage_cause', 'Damage_type', 'Hit_type_loco']
    params = [_var(name, dispatch.owner, local=True) for name in names]
    math = _import(result, 'KismetMathLibrary')
    negate = dispatch._ref('Not_PreBool', math)
    allow_minimum = dispatch._ref('GreaterEqual_FloatFloat', math)
    allow_maximum = dispatch._ref('LessEqual_FloatFloat', math)

    def call(ref, *arguments):
        return _op('EX_CallMath', StackNode=ref, Parameters=list(arguments))

    def numeric(value):
        return [
            dispatch.guard(call(allow_minimum, deepcopy(value), _op('EX_FloatConst', Value='+0'))),
            dispatch.guard(call(allow_maximum, deepcopy(value), _op('EX_FloatConst', Value=FLOAT_MAX))),
        ]

    bypass = dispatch.scope()
    bypass.extend(dispatch.guard(call(negate, term)) for term in (lock, deepcopy(activity)))
    bypass.extend(numeric(params[0]))
    dispatch.body.append(_assign(deepcopy(activity), _op('EX_True'), 'EX_LetBool'))
    if authorizers:
        authorized = dispatch.declare(_prop(owner, 'Is_DOT_hit', 'BoolProperty'), AUTHORIZED)
        current_health = _inherited(result, 'HP_current')
        max_health = _inherited(result, 'HP_max')
        native_return = wrapper['ScriptBytecode'][-2]
        for path in authorizers:
            missing, callback = dispatch.callback(path, 'G2SDKCanReceiveDamage', None,
                                                  [*params, current_health, max_health])
            dispatch.body.append(_assign(deepcopy(authorized),
                                         _context(deepcopy(dispatch.local), callback, authorized['Variable']),
                                         'EX_LetBool'))
            allowed = dispatch.guard(call(negate, deepcopy(authorized)))
            dispatch.body.append(_assign(deepcopy(activity), _op('EX_False'), 'EX_LetBool'))
            dispatch.body.append(deepcopy(native_return))
            dispatch.skip_to([missing, allowed])
    for path in listeners:
        missing, callback = dispatch.callback(path, 'G2SDKDamageBefore', None, params)
        dispatch.body.append(_assign(deepcopy(proposal),
                                     _context(deepcopy(dispatch.local), callback, proposal['Variable'])))
        invalid = numeric(proposal)
        dispatch.body.append(_assign(deepcopy(params[0]), deepcopy(proposal)))
        dispatch.skip_to([missing, *invalid])
    dispatch.body.append(_assign(activity, _op('EX_False'), 'EX_LetBool'))
    dispatch.skip_to(bypass)
    dispatch.offsets(0)
    _finish_code(wrapper, [*dispatch.body, *wrapper['ScriptBytecode']])
    if not audit_graph(result, DAMAGE)['exact']:
        raise ValueError('damage.before generated graph failed exact verification')
    return result


def extend_dot_authorization(asset, subscriptions, *, target):
    """Let authors veto a native classified DoT before its settlement event."""
    authorizers = _listeners(subscriptions, DOT_AUTHORIZATION)
    if not authorizers:
        return asset
    if target not in PAWNS:
        raise ValueError('damage.dot-authorize requires a player or companion target')
    result = deepcopy(asset)
    pawn = PAWNS[target]
    name = 'ExecuteUbergraph_' + pawn
    graph = _export(result, name)
    old = capture_graph(result, name)
    code = graph['ScriptBytecode']
    candidates = [i for i, op in enumerate(code) if op.get('VirtualFunctionName') == 'DMG_DOT_event']
    if len(candidates) != 1 or candidates[0] < 2:
        raise ValueError('damage.dot-authorize: expected the verified native DoT event')
    index = candidates[0] - 1
    previous, flag, event, pop = code[index - 1:index + 3]
    if (not render(result, previous).startswith('let damage_save := ')
            or render(result, flag) != 'Is_DOT_hit := true'
            or render(result, event) != 'DMG_DOT_event()'
            or vm.type_name(pop) != 'EX_PopExecutionFlow'):
        raise ValueError('damage.dot-authorize: native classification or DoT continuation changed')
    protected = {old[id(node)][0] for node in (flag, event)}
    for op in vm.walk(code):
        targets = (op.get('CodeOffset'), op.get('PushingAddress'),
                   op.get('Value') if vm.type_name(op) == 'EX_SkipOffsetConst' else None)
        if any(type(value) is int and value in protected for value in targets):
            raise ValueError('damage.dot-authorize: a branch enters native settlement independently')
    graph_ref = result['Exports'].index(graph) + 1
    for export in result['Exports']:
        if export is graph:
            continue
        for op in vm.walk(export.get('ScriptBytecode') or []):
            if _entry_call(op, graph_ref, name) and op['Parameters'][0]['Value'] in protected:
                raise ValueError('damage.dot-authorize: a wrapper enters native settlement independently')

    owner = _export(result, pawn + '_C')
    flag_template = _prop(owner, 'Is_DOT_hit', 'BoolProperty')
    if any(prop['Name'] == DOT_DISPATCHING for prop in owner['LoadedProperties']):
        raise ValueError('damage.dot-authorize was already installed')
    owner['LoadedProperties'].append(dict(deepcopy(flag_template), Name=DOT_DISPATCHING,
                                         PropertyFlags='CPF_Transient'))
    activity = _var(DOT_DISPATCHING, result['Exports'].index(owner) + 1)
    causer = _prop(_export(result, DAMAGE), 'Damage_cause', 'ObjectProperty')
    dispatch = _Dispatch(result, graph, causer, component_name='G2SDKDotAuthorizationComponent')
    dispatch.names.add(DOT_DISPATCHING)
    allowed = dispatch.declare(flag_template, 'G2SDKDotAuthorized')
    negate = dispatch._ref('Not_PreBool', _import(result, 'KismetMathLibrary'))

    def is_false(term):
        return _op('EX_CallMath', StackNode=negate, Parameters=[deepcopy(term)])

    inputs = [_inherited(result, field) for field in
              ('damage_save', 'DMG_cause_loco', 'DMG_type_loco', 'HP_current', 'HP_max')]
    bypass = dispatch.scope()
    bypass.append(dispatch.guard(is_false(activity)))
    dispatch.body.append(_assign(deepcopy(activity), _op('EX_True'), 'EX_LetBool'))
    for path in authorizers:
        missing, callback = dispatch.callback(path, 'G2SDKCanReceiveDot', None, inputs)
        value = _context(deepcopy(dispatch.local), callback, allowed['Variable'])
        dispatch.body.append(_assign(deepcopy(allowed), value, 'EX_LetBool'))
        approved = dispatch.guard(is_false(allowed))
        dispatch.body.append(_assign(deepcopy(activity), _op('EX_False'), 'EX_LetBool'))
        dispatch.body.append(deepcopy(pop))
        dispatch.skip_to([missing, approved])
    dispatch.body.append(_assign(activity, _op('EX_False'), 'EX_LetBool'))
    dispatch.skip_to(bypass)
    code[index:index] = dispatch.body
    relocate_graph(result, name, old)
    dispatch.offsets(old[id(flag)][0])
    if not audit_graph(result, name)['exact']:
        raise ValueError('damage.dot-authorize generated graph failed exact verification')
    return result


def extend_kill_confirmed_events(asset, subscriptions):
    """Notify components on the actual credited actor after the native death commit."""
    listeners = _listeners(subscriptions, 'kill.confirmed')
    if not listeners:
        return asset
    result = deepcopy(asset)
    graph_name = 'ExecuteUbergraph_' + ENEMY
    graph = _export(result, graph_name)
    owner = _export(result, ENEMY + '_C')
    body = graph['ScriptBytecode']
    candidates = [i for i, op in enumerate(body) if op.get('ContextExpression', {}).get(
        'VirtualFunctionName') == 'API_kill_enemy_P2P']
    if len(candidates) != 1:
        raise ValueError('kill.confirmed requires one native credit call')
    index = candidates[0]
    if any(prop['Name'] == COMPONENT for prop in graph['LoadedProperties']):
        raise ValueError('kill.confirmed was already installed')
    refs = body[index]['ContextExpression']['Parameters']
    witness = [render(result, op) for op in body[index - 15:index + 2]]
    if (len(refs) != 14 or vm.type_name(refs[11]) != 'EX_Self'
            or [_field(refs[i]) for i in (0, 1, 8, 12)] !=
            [['damage_save'], ['damage_type_cache'], ['damage_causes'], ['AI_row_name']]
            or not all(line in witness for line in (
                'is_death := true', 'kill_causes := damage_causes', 'AOI_death_event()', 'damage_causes := none',
            )) or witness[-1] != 'damage_causes := none'):
        raise ValueError('kill.confirmed native commit or payload changed')
    causer = _prop(owner, 'kill_causes', 'ObjectProperty')
    if _class_name(result, causer) != 'Actor':
        raise ValueError('kill.confirmed native causer is not Actor')
    dispatch = _Dispatch(result, graph, causer)
    actor = _var('kill_causes', result['Exports'].index(owner) + 1)
    bypass = dispatch.scope()
    bypass.append(dispatch.guard(dispatch.valid(actor)))
    for path in listeners:
        missing, callback = dispatch.callback(
            path, 'G2SDKKillConfirmed', actor, [refs[11], refs[12], refs[0], refs[1]],
        )
        dispatch.body.append(_context(deepcopy(dispatch.local), callback))
        dispatch.skip_to([missing])
    dispatch.skip_to(bypass)
    captured = capture_graph(result, graph_name)
    continuation = body[index + 1]
    old_address = captured[id(continuation)][0]
    # The native unsuccessful cast jumps directly to continuation. Only the
    # successful native credit call falls through into the inserted event.
    for jump, _ in dispatch.jumps:
        jump['CodeOffset'] = old_address
    body[index + 1:index + 1] = dispatch.body
    relocate_graph(result, graph_name, captured)
    dispatch.offsets(old_address)
    if not audit_graph(result, graph_name)['exact']:
        raise ValueError('kill.confirmed generated graph failed exact verification')
    return result
