"""Bind declarative blink modules to the existing pressed skill input.

No original Ubergraph or stable identity is replaced. A separately compiled
Actor owns swept movement and native state restoration; its completion delegate
restores the original game's additional rolling invulnerability flag here.
"""
from copy import deepcopy
import math

from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts import r7_heavy_dualammo_common as C

MODULE = '/Game/MCPGenerated/SDK/Skills/BP_G2SDK_BlinkProxy.BP_G2SDK_BlinkProxy_C'
PRESS = 'InpActEvt_skill_K2Node_InputActionEvent_24'
ACTIVE = 'G2SDK_BlinkActive'
PREVIOUS = 'G2SDK_BlinkPreviousInvulnerable'
NEXT = 'G2SDK_BlinkNextAllowed'
PROXY = 'G2SDK_BlinkProxy'
TRY = 'G2SDK_TryBlink'
FINISH = 'G2SDK_BlinkFinished'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _op(kind, **fields):
    return {'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.' + kind + ', UAssetAPI', **fields}


def _pointer(name, owner):
    return {'$type': 'UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI',
            'New': {'$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI',
                    'Path': [name] if name else [], 'ResolvedOwner': owner}}


def _var(name, owner, local=False):
    return _op('EX_LocalVariable' if local else 'EX_InstanceVariable', Variable=_pointer(name, owner))


def _assign(target, value, kind='EX_Let'):
    if kind == 'EX_Let':
        return _op(kind, Value=deepcopy(target['Variable']), Variable=target, Expression=value)
    return _op(kind, VariableExpression=target, AssignmentExpression=value)


def _export(asset, name):
    items = [e for e in asset['Exports'] if e.get('ObjectName') == name]
    _require(len(items) == 1, 'expected one export: ' + name)
    return items[0]


def _import(asset, name, outer=None, class_name='Function', class_package='/Script/CoreUObject'):
    found = [-i-1 for i, value in enumerate(asset['Imports'])
             if value['ObjectName'] == name and (outer is None or value['OuterIndex'] == outer)]
    if found:
        _require(len(found) == 1, 'ambiguous import: ' + name)
        return found[0]
    _require(outer is not None, 'missing required native import: ' + name)
    template = deepcopy(asset['Imports'][0])
    template.update(ObjectName=name, OuterIndex=outer, ClassName=class_name, ClassPackage=class_package)
    asset['Imports'].append(template)
    return -len(asset['Imports'])


def _inherited(asset, name):
    found = []
    for export in asset['Exports']:
        for term in C.walk(export.get('ScriptBytecode', [])):
            if isinstance(term, dict) and C.type_name(term) == 'EX_InstanceVariable':
                p = term.get('Variable', {}).get('New', {})
                if p.get('Path') == [name]:
                    found.append(term)
                    if p.get('ResolvedOwner', 0) < 0:
                        return deepcopy(term)
    _require(bool(found), 'missing native field reference: ' + name)
    return deepcopy(found[0])


def _context(obj, term, result=None):
    return _op('EX_Context', ObjectExpression=obj, Offset=expression_size(term), PropertyType=0,
               RValuePointer=deepcopy(result or _pointer('', 0)), ContextExpression=term)


def _finish_code(fn, code):
    fn['ScriptBytecode'] = code
    fn['ScriptBytecodeSize'] = sum(expression_size(op) for op in code)
    fn['ScriptBytecodeRaw'] = None


def _default_property(name, typ, value):
    return {'$type': 'UAssetAPI.PropertyTypes.Objects.' + typ + 'PropertyData, UAssetAPI',
            'Name': name, 'ArrayIndex': 0, 'PropertyGuid': None, 'IsZero': False,
            'PropertyTagFlags': 'None', 'PropertyTypeName': None,
            'PropertyTagExtensions': 'NoExtension', 'Value': value}


def extend_blink_module(player, skills, *, module_class=MODULE, action_profiles=None):
    """Append two void functions and intercept only configured pressed inputs."""
    _require(isinstance(skills, dict), 'skills must be a mapping')
    for ordinal, cfg in skills.items():
        _require(type(ordinal) is int and 6 <= ordinal <= 254, 'invalid blink ordinal')
        _require(isinstance(cfg, dict) and set(cfg) == {'type', 'cooldownSeconds', 'maxDistanceMeters', 'speedMetersPerSecond'}
                 and cfg['type'] == 'blink', 'unsupported skill module')
        for key, low, high in [('cooldownSeconds', .1, 3600), ('maxDistanceMeters', .0001, 100),
                               ('speedMetersPerSecond', .0001, 1000)]:
            value = cfg[key]
            _require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high,
                     'invalid blink ' + key)
    _require(module_class == MODULE, 'unsupported blink module class')
    result = deepcopy(player)
    if not skills:
        return result
    from scripts.sdk_cooked_blink_presentation import build_blink_presentation
    action_profiles = action_profiles or {ordinal: 0 for ordinal in skills}
    _require(all(action_profiles.get(ordinal) == 0 for ordinal in skills),
             'blink presentation currently requires the verified aya action profile')
    presentation = build_blink_presentation(result)
    _require(not any(e['ObjectName'] in (TRY, FINISH) for e in result['Exports']), 'blink module already bound')
    _require(audit_player_asset(result)['exact'], 'source graph must have an exact VM layout')
    cls = _export(result, 'Player_BP_Child_C')
    cls_id = result['Exports'].index(cls) + 1
    cdo = result['Exports'][cls['ClassDefaultObject'] - 1]
    graph = _export(result, 'ExecuteUbergraph_Player_BP_Child')
    press = _export(result, PRESS)
    _require(len(press['ScriptBytecode']) == 4 and press['ScriptBytecodeSize'] == 36,
             'unexpected original pressed input wrapper')
    gameplay = _import(result, 'GameplayStatics')
    time_fn = _import(result, 'GetTimeSeconds', gameplay)
    package_path, class_name = module_class.split('.')
    package = _import(result, package_path, 0, 'Package')
    actor_class = _import(result, class_name, package, 'BlueprintGeneratedClass', '/Script/Engine')
    signature = _import(result, 'OnFinished__DelegateSignature', actor_class)
    actor_native = _import(result, 'Actor')
    for name, typ, default in [(ACTIVE, 'Bool', False), (PREVIOUS, 'Bool', False),
                                (NEXT, 'Float', '+0'), (PROXY, 'Object', 0)]:
        _require(not any(p['Name'] == name for p in cls['LoadedProperties']), 'duplicate blink field')
        template = deepcopy(next(p for p in cls['LoadedProperties'] if p['SerializedType'] == typ + 'Property'))
        template.update(Name=name, PropertyFlags='CPF_Transient', RepNotifyFunc='None', Flags='RF_Public')
        if typ == 'Object':
            template['PropertyClass'] = actor_native
        if typ == 'Bool':
            template['Value'] = default
        cls['LoadedProperties'].append(template)
        cdo['Data'].append(_default_property(name, typ, default))
    indices = {}
    for name in (TRY, FINISH):
        template = deepcopy(_export(result, 'reset_steamina_current_to_max'))
        template.update(ObjectName=name, LoadedProperties=[], Children=[], SuperStruct=0, SuperIndex=0,
                        FunctionFlags='FUNC_Public, FUNC_BlueprintCallable, FUNC_BlueprintEvent')
        result['Exports'].append(template)
        index = len(result['Exports'])
        indices[name] = index
        result['DependsMap'].append([])
        cls['FuncMap'].append([name, index])
        cls['Children'].insert(0, index)
        cls['CreateBeforeSerializationDependencies'].append(index)
    for dependency in (actor_class, signature):
        if dependency not in cls['SerializationBeforeSerializationDependencies']:
            cls['SerializationBeforeSerializationDependencies'].append(dependency)
    try_fn, finish_fn = (_export(result, name) for name in (TRY, FINISH))
    for name, donor in [('Transform', 'CallFunc_MakeTransform_ReturnValue_2'),
                        ('Delegate', 'K2Node_CreateDelegate_OutputDelegate_31')]:
        prop = deepcopy(next(p for p in graph['LoadedProperties'] if p['Name'] == donor))
        prop['Name'] = 'G2SDK_Blink' + name
        if name == 'Delegate':
            prop['SignatureFunction'] = signature
        try_fn['LoadedProperties'].append(prop)
    def var(name):
        return _var(name, cls_id)
    def math_call(name, *args):
        return _op('EX_CallMath', StackNode=_import(result, name), Parameters=list(args))
    def float_const(value):
        return _op('EX_FloatConst', Value=float(value))
    ret = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
    end = _op('EX_EndOfScript')
    clean = [*deepcopy(presentation['stop']),
        _assign(_inherited(result, 'rolling_no_damage'), var(PREVIOUS), 'EX_LetBool'),
        _assign(var(ACTIVE), _op('EX_False'), 'EX_LetBool'),
        _assign(var(PROXY), _op('EX_NoObject'), 'EX_LetObj'), ret, end,
    ]
    guard = _op('EX_JumpIfNot', BooleanExpression=var(ACTIVE), CodeOffset=0)
    guard['CodeOffset'] = expression_size(guard) + sum(expression_size(op) for op in clean[:-2])
    _finish_code(finish_fn, [guard, *deepcopy(clean)])
    code, exits = [], []
    def require_true(condition):
        node = _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0)
        code.append(node)
        exits.append(node)
    require_true(_op('EX_VirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]))
    require_true(math_call('Not_PreBool', _inherited(result, 'QS_lock_skill')))
    require_true(math_call('Not_PreBool', _inherited(result, 'Is_down?')))
    require_true(math_call('Not_PreBool', _inherited(result, 'Is_death?')))
    # Native caches, timer, HUD and retry feedback share the same cooldown.
    ready = _op('EX_JumpIfNot', BooleanExpression=_inherited(result, 'skill_on_CD'), CodeOffset=0)
    code.extend([ready,
                 _op('EX_LocalFinalFunction', StackNode=result['Exports'].index(_export(result, 'SK_show_skill_CD_text')) + 1,
                     Parameters=[_op('EX_True')]), deepcopy(ret)])
    ready['CodeOffset'] = sum(expression_size(op) for op in code)
    require_true(math_call('Not_PreBool', var(ACTIVE)))
    clock = _op('EX_CallMath', StackNode=time_fn, Parameters=[_op('EX_Self')])
    # Select the one configured role. Each role arm shares the same class while
    # retaining its own declaration's SI-to-centimeter conversion and cooldown.
    role_guards, role_bodies = [], []
    for ordinal, cfg in sorted(skills.items()):
        role_guard = _op('EX_JumpIfNot', BooleanExpression=math_call('NotEqual_ByteByte',
                         _inherited(result, 'character_type'), _op('EX_ByteConst', Value=ordinal)), CodeOffset=0)
        role_guards.append(role_guard)
        role_bodies.append((cfg, []))
    code.extend(role_guards)
    code.append(_op('EX_Return', ReturnExpression=_op('EX_Nothing')))
    for (cfg, body), role_guard in zip(role_bodies, role_guards):
        role_guard['CodeOffset'] = sum(expression_size(op) for op in code)
        transform = _var('G2SDK_BlinkTransform', indices[TRY], True)
        delegate = _var('G2SDK_BlinkDelegate', indices[TRY], True)
        make_transform = math_call('MakeTransform',
            _op('EX_FinalFunction', StackNode=_import(result, 'K2_GetActorLocation'), Parameters=[]),
            _op('EX_FinalFunction', StackNode=_import(result, 'K2_GetActorRotation'), Parameters=[]),
            _op('EX_VectorConst', Value={'$type': 'UAssetAPI.UnrealTypes.FVector, UAssetAPI',
                                        'X': 1.0, 'Y': 1.0, 'Z': 1.0}))
        body.append(_assign(deepcopy(transform), make_transform))
        spawn = math_call('BeginDeferredActorSpawnFromClass', _op('EX_Self'),
                          _op('EX_ObjectConst', Value=actor_class), deepcopy(transform),
                          _op('EX_ByteConst', Value=1), _op('EX_Self'))
        body.append(_assign(var(PROXY), spawn, 'EX_LetObj'))
        valid = _op('EX_JumpIfNot', BooleanExpression=math_call('IsValid', var(PROXY)), CodeOffset=0)
        body.append(valid)
        exits.append(valid)
        body.extend([
            _assign(var(PREVIOUS), _inherited(result, 'rolling_no_damage'), 'EX_LetBool'),
            _assign(_inherited(result, 'rolling_no_damage'), _op('EX_True'), 'EX_LetBool'),
            _assign(var(ACTIVE), _op('EX_True'), 'EX_LetBool'),
            _op('EX_BindDelegate', FunctionName=FINISH, Delegate=deepcopy(delegate), ObjectTerm=_op('EX_Self')),
        ])
        field = _pointer('OnFinished', actor_class)
        body.append(_op('EX_AddMulticastDelegate', Delegate=_context(var(PROXY), _var('OnFinished', actor_class), field),
                        DelegateToAdd=deepcopy(delegate)))
        for name, amount in [('SpeedCmPerSecond', cfg['speedMetersPerSecond'] * 100),
                              ('MaxDistanceCm', cfg['maxDistanceMeters'] * 100)]:
            target = _var(name, actor_class)
            # execLet evaluates its lvalue against Stack.Object. Context must
            # therefore wrap the lvalue, not the entire assignment expression.
            body.append(_op('EX_Let', Value=deepcopy(target['Variable']),
                            Variable=_context(var(PROXY), target, target['Variable']),
                            Expression=float_const(amount)))
        body.append(_assign(var(NEXT), math_call('Add_FloatFloat', deepcopy(clock), float_const(cfg['cooldownSeconds']))))
        for name, parameters in [('AOI_skill_CD', [_op('EX_True')]),
                                 ('update_skill_CD', [float_const(cfg['cooldownSeconds']) for _ in range(3)] + [_op('EX_False')])]:
            body.append(_op('EX_LocalFinalFunction', StackNode=result['Exports'].index(_export(result, name)) + 1,
                            Parameters=parameters))
        body.extend(deepcopy(presentation['start']))
        finish = math_call('FinishSpawningActor', var(PROXY), deepcopy(transform))
        body.append(finish)
        # BeginPlay may have synchronously destroyed the proxy on failure; its
        # EndPlay dispatcher restores our flag. Defensive cleanup is idempotent.
        valid_after = _op('EX_JumpIfNot', BooleanExpression=math_call('IsValid', var(PROXY)), CodeOffset=0)
        body.append(valid_after)
        success_return = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
        body.append(success_return)
        valid_after['CodeOffset'] = sum(expression_size(op) for op in code + body)
        body.append(_op('EX_LocalFinalFunction', StackNode=indices[FINISH], Parameters=[]))
        body.append(deepcopy(success_return))
        code.extend(body)
    return_address = sum(expression_size(op) for op in code)
    for node in exits:
        node['CodeOffset'] = return_address
    code.extend([deepcopy(ret), deepcopy(end)])
    _finish_code(try_fn, code)
    original = deepcopy(press['ScriptBytecode'])
    prefix = []
    for ordinal in sorted(skills):
        guard = _op('EX_JumpIfNot', BooleanExpression=math_call('NotEqual_ByteByte',
                    _inherited(result, 'character_type'), _op('EX_ByteConst', Value=ordinal)), CodeOffset=0)
        prefix.append(guard)
    default = len(prefix)
    prefix.extend(original[:-1])
    branch_address = sum(expression_size(op) for op in prefix)
    for guard in prefix[:default]:
        guard['CodeOffset'] = branch_address
    prefix.extend([_op('EX_LocalFinalFunction', StackNode=indices[TRY], Parameters=[]), deepcopy(ret), deepcopy(end)])
    _finish_code(press, prefix)
    # Update only names actually introduced by this transform. No global scan of
    # source strings or edits to the original game's identity/storage fields.
    strings = {package_path, class_name, 'OnFinished', 'OnFinished__DelegateSignature', 'GetTimeSeconds',
               ACTIVE, PREVIOUS, NEXT, PROXY, TRY, FINISH, 'G2SDK_BlinkTransform', 'G2SDK_BlinkDelegate',
               'SpeedCmPerSecond', 'MaxDistanceCm'}
    result['NameMap'].extend(sorted(strings - set(result['NameMap'])))
    _require(audit_player_asset(result)['exact'], 'blink binding damaged original graph entrypoints')
    return result
