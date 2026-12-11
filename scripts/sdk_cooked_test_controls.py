"""Explicit developer-candidate controls, independent of opening UConsole.

F8 is a physical Pawn input binding calling the already registered native daily
refresh console adapter. This module is opt-in for test candidates, not global
SDK/player configuration. It does not create quest completion or grant rewards.
"""
from copy import deepcopy

from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts.sdk_cooked_daily_console import _op, _export, _import, _field

HANDLER = 'G2SDKTestRefreshDailyKey'
KEY = 'F8'


def _require(value, message):
    if not value:
        raise ValueError(message)


def _prop(values, name):
    found = [x for x in values if x.get('Name') == name]
    _require(len(found) == 1, 'expected one property: ' + name)
    return found[0]


def _key(item):
    chord = _prop(item['Value'], 'InputChord')
    return _prop(_prop(chord['Value'], 'Key')['Value'], 'KeyName')


def _text(message):
    return _op('EX_TextConst', Value={
        '$type': 'UAssetAPI.Kismet.Bytecode.FScriptText, UAssetAPI',
        'TextLiteralType': 'InvariantText',
        'InvariantLiteralString': _op('EX_UnicodeStringConst', Value=message),
        'LocalizedSource': None, 'LocalizedKey': None, 'LocalizedNamespace': None,
        'LiteralString': None, 'StringTableAsset': None,
        'StringTableId': None, 'StringTableKey': None,
    })


def saved_input_console_config():
    """Final Saved/Config INI syntax, unlike DefaultInput merge instructions.

    UE4 LoadAnIniFile parses generated config with bDoCombine=false. Prefixes
    such as +ConsoleKeys or !ConsoleKeys would become literal property names.
    """
    return '[/Script/Engine.InputSettings]\r\nConsoleKeys=Tilde\r\n'


def extend_test_controls(player):
    """Add the unmodified F8 pressed chord and a guarded FKey event wrapper.

    Close menus and unpause before pressing F8, then reopen daily quests after
    the stock close animation. A game talk-line confirms the refresh request;
    the original console command and stock random eligibility remain intact.
    """
    _require(not any(e.get('ObjectName') == HANDLER for e in player.get('Exports', [])),
             'test controls already registered')
    _require(audit_player_asset(player)['exact'], 'source Player VM must be exact')
    result = deepcopy(player)
    cls = _export(result, 'Player_BP_Child_C')
    command = _export(result, 'G2SDKRefreshDaily')
    _require('FUNC_Exec' in command.get('FunctionFlags', ''), 'daily console command must be registered first')
    talk = _export(result, 'ST_add_talk_text')
    params = [p for p in talk['LoadedProperties'] if 'CPF_Parm' in p.get('PropertyFlags', '')]
    _require(len(params) == 1 and params[0]['Name'] == 'talk_info'
             and params[0]['SerializedType'] == 'TextProperty', 'native talk function signature drift')
    binding = _export(result, 'InputKeyDelegateBinding_0')
    binding_index = result['Exports'].index(binding) + 1
    dynamic = _prop(cls['Data'], 'DynamicBindingObjects')['Value']
    _require(any(x.get('Value') == binding_index for x in dynamic), 'input binding not registered in generated class')
    items = _prop(binding['Data'], 'InputKeyDelegateBindings')['Value']
    _require(bool(items), 'missing physical key event donor')
    _require(not any(_key(item)['Value'] == KEY for item in items), 'F8 physical key is occupied')
    donor = items[0]
    source_function = _export(result, _prop(donor['Value'], 'FunctionNameToBind')['Value'])
    _require(len(source_function['LoadedProperties']) == 1
             and source_function['LoadedProperties'][0]['Name'] == 'Key'
             and source_function['LoadedProperties'][0]['SerializedType'] == 'StructProperty',
             'physical input donor signature drift')
    event = deepcopy(donor)
    _key(event)['Value'] = KEY
    chord = _prop(event['Value'], 'InputChord')
    for modifier in ('bShift', 'bCtrl', 'bAlt', 'bCmd'):
        _prop(chord['Value'], modifier)['Value'] = False
    _prop(event['Value'], 'InputKeyEvent')['EnumValue'] = 'IE_Pressed'
    _prop(event['Value'], 'FunctionNameToBind')['Value'] = HANDLER
    _prop(event['Value'], 'bConsumeInput')['Value'] = False
    _prop(event['Value'], 'bExecuteWhenPaused')['Value'] = False
    _prop(event['Value'], 'bOverrideParentBinding')['Value'] = False
    items.append(event)
    fn = deepcopy(source_function)
    fn.update(ObjectName=HANDLER, Children=[], SuperStruct=0, SuperIndex=0,
              FunctionFlags='FUNC_BlueprintEvent')
    ret = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
    local = _op('EX_JumpIfNot', BooleanExpression=_op('EX_VirtualFunction',
                VirtualFunctionName='IsLocallyControlled', Parameters=[]), CodeOffset=0)
    ready = _op('EX_JumpIfNot', BooleanExpression=_op('EX_CallMath',
                StackNode=_import(result, 'IsValid'), Parameters=[_field(result, 'QS_Quest_Master')]), CodeOffset=0)
    request = _op('EX_LocalFinalFunction', StackNode=result['Exports'].index(command) + 1, Parameters=[])
    def message(text):
        return _op('EX_LocalFinalFunction', StackNode=result['Exports'].index(talk) + 1, Parameters=[_text(text)])
    code = [local, ready, request,
            message('【SDK测试】已请求刷新日常委托，请重新打开日常列表。未接任务随机重抽，已接任务进度保留。'),
            deepcopy(ret),
            message('【SDK测试】日常任务主控尚未就绪，请先进入实际游戏地图。'),
            deepcopy(ret), _op('EX_EndOfScript')]
    ready['CodeOffset'] = sum(expression_size(op) for op in code[:5])
    local['CodeOffset'] = sum(expression_size(op) for op in code[:6])
    fn.update(ScriptBytecode=code, ScriptBytecodeRaw=None,
              ScriptBytecodeSize=sum(expression_size(op) for op in code))
    result['Exports'].append(fn)
    index = len(result['Exports'])
    # The new wrapper has its own FKey parameter and no persistent-frame writes.
    fn['CreateBeforeSerializationDependencies'] = [index]
    result['DependsMap'].append([])
    cls['FuncMap'].append([HANDLER, index])
    cls['Children'].insert(0, index)
    cls['CreateBeforeSerializationDependencies'].append(index)
    for name in (HANDLER, KEY):
        if name not in result['NameMap']:
            result['NameMap'].append(name)
    _require(audit_player_asset(result)['exact'], 'test input damaged original Player transfers')
    return result
