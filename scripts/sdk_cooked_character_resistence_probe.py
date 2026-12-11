"""Opt-in developer probe: observe endurance without changing balance or damage.

F7 and G2SDKCharacterState show current/max, last pre-hit remaining endurance
and the actual endurance cost. This distinguishes missing initialization from
a hit whose cost legitimately exceeds a low-level character's capacity.
"""
from copy import deepcopy
from scripts.r7_heavy_dualammo_common import type_name
from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts.sdk_cooked_daily_console import _op, _export, _field, _message
from scripts.sdk_cooked_blink_module import _import, _pointer, _default_property
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function
from scripts.sdk_cooked_test_controls import _prop, _key

COMMAND = 'G2SDKCharacterState'
HANDLER = 'G2SDKCharacterStateKey'
FIELDS = ('G2SDK_LastResistenceBefore', 'G2SDK_LastResistenceCost', 'G2SDK_LastResistenceMax')


def extend_resistence_probe(player):
    result = deepcopy(player)
    if any(e['ObjectName'] == COMMAND for e in result['Exports']):
        raise ValueError('endurance probe already registered')
    cls = _export(result, 'Player_BP_Child_C')
    cls_id = result['Exports'].index(cls) + 1
    cdo = result['Exports'][cls['ClassDefaultObject'] - 1]
    for name in FIELDS:
        prop = deepcopy(next(p for p in cls['LoadedProperties'] if p['SerializedType'] == 'FloatProperty'))
        prop.update(Name=name, PropertyFlags='CPF_Transient', RepNotifyFunc='None', Flags='RF_Public')
        cls['LoadedProperties'].append(prop)
        cdo['Data'].append(_default_property(name, 'Float', '+0'))

    def field(name):
        return _op('EX_InstanceVariable', Variable=_pointer(name, cls_id)) if name in FIELDS else _field(result, name)

    def assign(lhs, rhs):
        return _op('EX_Let', Value=deepcopy(lhs['Variable']), Variable=lhs, Expression=rhs)

    def capture(fn):
        source = fn['ScriptBytecode'][0]['AssignmentExpression']
        if type_name(source) != 'EX_LocalVariable':
            raise ValueError('native endurance cost wrapper drift')
        fn['ScriptBytecode'][0:0] = [assign(field(FIELDS[0]), field('resistence_state_current')),
            assign(field(FIELDS[1]), deepcopy(source)), assign(field(FIELDS[2]), field('resistence_state_max'))]
    rewrite_vm_function(result, 'OFL_resistence_cost', capture)

    template = deepcopy(_export(result, 'reset_steamina_current_to_max'))
    fn = deepcopy(template)
    fn.update(ObjectName=COMMAND, LoadedProperties=[], Children=[], SuperStruct=0, SuperIndex=0,
              FunctionFlags='FUNC_Public, FUNC_Exec, FUNC_BlueprintCallable, FUNC_BlueprintEvent')
    index = len(result['Exports']) + 1
    local_name = 'G2SDK_StateMessage'
    text_prop = next(p for e in result['Exports'] for p in e.get('LoadedProperties', [])
                     if p.get('SerializedType') == 'TextProperty')
    text_prop = deepcopy(text_prop)
    text_prop.update(Name=local_name, PropertyFlags='CPF_None')
    fn['LoadedProperties'] = [text_prop]
    local = _op('EX_LocalVariable', Variable=_pointer(local_name, index))
    int_fn = _import(result, 'Conv_IntToString')
    library = result['Imports'][-int_fn - 1]['OuterIndex']
    float_fn = _import(result, 'Conv_FloatToString', library)
    byte_fn = _import(result, 'Conv_ByteToString', library)

    def math(name, *parameters):
        return _op('EX_CallMath', StackNode=_import(result, name), Parameters=list(parameters))

    def converted(name, kind):
        target = {'byte': byte_fn, 'float': float_fn, 'int': int_fn}[kind]
        return _op('EX_CallMath', StackNode=target, Parameters=[field(name)])

    pieces = [_op('EX_StringConst', Value='[SDK] ID='), converted('character_type', 'byte'),
              _op('EX_StringConst', Value=' LV='), converted('LV_current', 'int'),
              _op('EX_StringConst', Value=' VIT='), converted('State_VIT', 'int'),
              _op('EX_StringConst', Value=' endurance remaining/max='), converted('resistence_state_current', 'float'),
              _op('EX_StringConst', Value='/'), converted('resistence_state_max', 'float'),
              _op('EX_StringConst', Value=' last before/cost/max='), converted(FIELDS[0], 'float'),
              _op('EX_StringConst', Value='/'), converted(FIELDS[1], 'float'),
              _op('EX_StringConst', Value='/'), converted(FIELDS[2], 'float')]
    message = pieces[0]
    for part in pieces[1:]:
        message = math('Concat_StrStr', message, part)
    console = _message(result, '')
    console['ContextExpression']['Parameters'][0] = deepcopy(message)
    console['Offset'] = expression_size(console['ContextExpression'])
    ret = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
    guard = _op('EX_JumpIfNot', BooleanExpression=_op('EX_VirtualFunction',
                VirtualFunctionName='IsLocallyControlled', Parameters=[]), CodeOffset=0)
    code = [guard, assign(local, math('Conv_StringToText', message)),
            _op('EX_LocalVirtualFunction', VirtualFunctionName='ST_add_talk_text', Parameters=[deepcopy(local)]),
            console, ret, _op('EX_EndOfScript')]
    guard['CodeOffset'] = sum(expression_size(n) for n in code[:4])
    fn.update(ScriptBytecode=code, ScriptBytecodeRaw=None,
              ScriptBytecodeSize=sum(expression_size(n) for n in code))

    def register(export):
        result['Exports'].append(export)
        idx = len(result['Exports'])
        result['DependsMap'].append([])
        cls['FuncMap'].append([export['ObjectName'], idx])
        cls['Children'].insert(0, idx)
        cls['CreateBeforeSerializationDependencies'].append(idx)
        return idx
    command_index = register(fn)
    binding = _export(result, 'InputKeyDelegateBinding_0')
    items = _prop(binding['Data'], 'InputKeyDelegateBindings')['Value']
    if any(_key(item)['Value'] == 'F7' for item in items):
        raise ValueError('F7 is occupied')
    event = deepcopy(items[0])
    donor = _export(result, _prop(event['Value'], 'FunctionNameToBind')['Value'])
    _key(event)['Value'] = 'F7'
    chord = _prop(event['Value'], 'InputChord')
    for name in ('bShift', 'bCtrl', 'bAlt', 'bCmd'):
        _prop(chord['Value'], name)['Value'] = False
    _prop(event['Value'], 'InputKeyEvent')['EnumValue'] = 'IE_Pressed'
    _prop(event['Value'], 'FunctionNameToBind')['Value'] = HANDLER
    for name in ('bConsumeInput', 'bExecuteWhenPaused', 'bOverrideParentBinding'):
        _prop(event['Value'], name)['Value'] = False
    items.append(event)
    key_fn = deepcopy(donor)
    key_fn.update(ObjectName=HANDLER, Children=[], SuperStruct=0, SuperIndex=0, FunctionFlags='FUNC_BlueprintEvent')
    key_code = [_op('EX_LocalFinalFunction', StackNode=command_index, Parameters=[]), deepcopy(ret), _op('EX_EndOfScript')]
    key_fn.update(ScriptBytecode=key_code, ScriptBytecodeRaw=None,
                  ScriptBytecodeSize=sum(expression_size(n) for n in key_code))
    key_index = register(key_fn)
    key_fn['CreateBeforeSerializationDependencies'] = [key_index]
    for name in (*FIELDS, COMMAND, HANDLER, local_name, 'F7', 'Conv_FloatToString', 'Conv_ByteToString'):
        if name not in result['NameMap']:
            result['NameMap'].append(name)
    for name in (COMMAND, HANDLER, 'OFL_resistence_cost'):
        if not audit_player_asset(result, name)['exact']:
            raise ValueError('endurance probe VM is not exact: ' + name)
    return result
