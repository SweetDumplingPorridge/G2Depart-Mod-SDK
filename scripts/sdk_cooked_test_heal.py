"""Developer-candidate F6: native full-health setter and normal down recovery."""
from copy import deepcopy
from scripts.sdk_cooked_blink_module import _op, _var, _export, _import, _assign, _inherited
from scripts.sdk_cooked_daily_console import _message
from scripts.sdk_cooked_test_controls import _prop, _key
from scripts.sdk_cooked_character_probe_export import PERSIST, INT_FIELDS
from scripts.sdk_character_action_audit import expression_size, audit_player_asset

COMMAND = 'G2SDKTestHeal'
HANDLER = 'G2SDKTestHealKey'


def extend_test_heal(player):
    result = deepcopy(player)
    if any(e['ObjectName'] == COMMAND for e in result['Exports']):
        raise ValueError('test heal already registered')
    persist = _export(result, PERSIST)
    cls = _export(result, 'Player_BP_Child_C')
    cls_id = result['Exports'].index(cls) + 1
    def call(name, *args): return _op('EX_LocalVirtualFunction', VirtualFunctionName=name, Parameters=list(args))
    def math(name, *args): return _op('EX_CallMath', StackNode=_import(result, name), Parameters=list(args))
    ret = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
    local = _op('EX_JumpIfNot', BooleanExpression=_op('EX_VirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]), CodeOffset=0)
    ready = _op('EX_JumpIfNot', BooleanExpression=math('Greater_FloatFloat', _inherited(result, 'HP_max'), _op('EX_FloatConst', Value='+0')), CodeOffset=0)
    down = _op('EX_JumpIfNot', BooleanExpression=math('BooleanOR', _inherited(result, 'Is_down?'), _inherited(result, 'is_player_down')), CodeOffset=0)
    code = [local, ready, call('set_HP_current', _inherited(result, 'HP_max')), down,
            call('DEF_stop_player_down_anim'), call('player_get_up'), call('OFL_HP_check'),
            _assign(_var(INT_FIELDS[0], cls_id), _op('EX_IntConst', Value=4)),
            _op('EX_LocalFinalFunction', StackNode=result['Exports'].index(persist) + 1, Parameters=[]),
            _message(result, '[SDK] Full health restored through native health/recovery functions. Diagnostic snapshot saved.'),
            deepcopy(ret), _message(result, '[SDK] Health maximum is not ready. Enter the gameplay map first.'),
            deepcopy(ret), _op('EX_EndOfScript')]
    offsets, offset = [], 0
    for n in code: offsets.append(offset); offset += expression_size(n)
    local['CodeOffset'], ready['CodeOffset'], down['CodeOffset'] = offsets[12], offsets[11], offsets[6]
    fn = deepcopy(_export(result, 'reset_steamina_current_to_max'))
    fn.update(ObjectName=COMMAND, LoadedProperties=[], Children=[], SuperStruct=0, SuperIndex=0,
              FunctionFlags='FUNC_Public, FUNC_Exec, FUNC_BlueprintCallable, FUNC_BlueprintEvent',
              ScriptBytecode=code, ScriptBytecodeRaw=None, ScriptBytecodeSize=offset)
    def register(export):
        result['Exports'].append(export)
        idx = len(result['Exports']); result['DependsMap'].append([])
        cls['FuncMap'].append([export['ObjectName'], idx]); cls['Children'].insert(0, idx)
        cls['CreateBeforeSerializationDependencies'].append(idx)
        return idx
    command_id = register(fn)
    items = _prop(_export(result, 'InputKeyDelegateBinding_0')['Data'], 'InputKeyDelegateBindings')['Value']
    if any(_key(item)['Value'] == 'F6' for item in items): raise ValueError('F6 is occupied')
    event = deepcopy(items[0]); donor = _export(result, _prop(event['Value'], 'FunctionNameToBind')['Value'])
    _key(event)['Value'] = 'F6'
    for name in ('bShift','bCtrl','bAlt','bCmd'):
        _prop(_prop(event['Value'], 'InputChord')['Value'], name)['Value'] = False
    _prop(event['Value'], 'InputKeyEvent')['EnumValue'] = 'IE_Pressed'
    _prop(event['Value'], 'FunctionNameToBind')['Value'] = HANDLER
    for name in ('bConsumeInput','bExecuteWhenPaused','bOverrideParentBinding'): _prop(event['Value'], name)['Value'] = False
    items.append(event)
    event_fn = deepcopy(donor)
    event_code = [_op('EX_LocalFinalFunction', StackNode=command_id, Parameters=[]), deepcopy(ret), _op('EX_EndOfScript')]
    event_fn.update(ObjectName=HANDLER, Children=[], SuperStruct=0, SuperIndex=0, FunctionFlags='FUNC_BlueprintEvent',
                    ScriptBytecode=event_code, ScriptBytecodeRaw=None,
                    ScriptBytecodeSize=sum(expression_size(n) for n in event_code))
    idx = register(event_fn); event_fn['CreateBeforeSerializationDependencies'] = [idx]
    for name in (COMMAND, HANDLER, 'F6'):
        if name not in result['NameMap']: result['NameMap'].append(name)
    assert audit_player_asset(result, COMMAND)['exact']
    assert audit_player_asset(result, HANDLER)['exact']
    return result
