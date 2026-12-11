"""Add a no-argument Pawn console command for the native daily refresh path.

This is a pure cooked-JSON adapter. The command rebuilds only unaccepted native
offers and leaves native current-task exclusion, progress, rewards and saving
in their existing implementations. It never synthesizes completed quests.
"""
from copy import deepcopy

from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts import r7_heavy_dualammo_common as C

COMMAND = 'G2SDKRefreshDaily'
REFRESH = 'QS_day_update_day_quest_random_list'


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _op(kind, **fields):
    return {'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.' + kind + ', UAssetAPI', **fields}


def _export(asset, name):
    found = [e for e in asset['Exports'] if e['ObjectName'] == name]
    _require(len(found) == 1, 'expected one export: ' + name)
    return found[0]


def _import(asset, name):
    found = [-i - 1 for i, value in enumerate(asset['Imports']) if value['ObjectName'] == name]
    _require(len(found) == 1, 'missing or ambiguous native import: ' + name)
    return found[0]


def _field(asset, name):
    for export in asset['Exports']:
        for term in C.walk(export.get('ScriptBytecode', [])):
            if (isinstance(term, dict) and C.type_name(term) == 'EX_InstanceVariable'
                    and term.get('Variable', {}).get('New', {}).get('Path') == [name]):
                return deepcopy(term)
    raise ValueError('missing native field reference: ' + name)


def _message(asset, text):
    # PrintString/PrintText are no-ops in Shipping. ClientMessage's native
    # ClientTeamMessage forwards to the local viewport console without that gate.
    controller = _op('EX_FinalFunction', StackNode=_import(asset, 'GetController'), Parameters=[])
    call = _op('EX_VirtualFunction', VirtualFunctionName='ClientMessage', Parameters=[
        _op('EX_StringConst', Value=text),
        _op('EX_NameConst', Value='None'),
        _op('EX_FloatConst', Value=3.0),
    ])
    return _op('EX_Context', ObjectExpression=controller,
               Offset=expression_size(call), PropertyType=0,
               RValuePointer={'$type': 'UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI',
                              'New': {'$type': 'UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI',
                                      'Path': [], 'ResolvedOwner': 0}},
               ContextExpression=call)


def extend_daily_console(player):
    """Register G2SDKRefreshDaily on the possessed Player_BP_Child Pawn.

    The original command body closes its open daily UI and regenerates the
    stock random pool. Reopen the daily UI afterward. Generation is random;
    this command does not guarantee a particular SDK quest is chosen.
    """
    _require(not any(e.get('ObjectName') == COMMAND for e in player.get('Exports', [])),
             'daily console command already registered')
    _require(audit_player_asset(player)['exact'], 'source Player VM layout must be exact')
    result = deepcopy(player)
    cls = _export(result, 'Player_BP_Child_C')
    refresh = _export(result, REFRESH)
    _require(refresh['ScriptBytecodeSize'] == 137, 'native daily refresh function drift')
    _require(len(refresh.get('LoadedProperties', [])) == 2,
             'unexpected native daily refresh signature')
    fn = deepcopy(_export(result, 'reset_steamina_current_to_max'))
    fn.update(ObjectName=COMMAND, LoadedProperties=[], Children=[], SuperStruct=0,
              SuperIndex=0, FunctionFlags='FUNC_Public, FUNC_Exec, FUNC_BlueprintCallable, FUNC_BlueprintEvent')
    ret = _op('EX_Return', ReturnExpression=_op('EX_Nothing'))
    local = _op('EX_JumpIfNot', BooleanExpression=_op('EX_VirtualFunction',
                VirtualFunctionName='IsLocallyControlled', Parameters=[]), CodeOffset=0)
    ready = _op('EX_JumpIfNot', BooleanExpression=_op('EX_CallMath',
                StackNode=_import(result, 'IsValid'), Parameters=[_field(result, 'QS_Quest_Master')]), CodeOffset=0)
    refresh_call = _op('EX_LocalFinalFunction', StackNode=result['Exports'].index(refresh) + 1, Parameters=[])
    success = _message(result, 'G2SDK daily refresh requested. Reopen daily quests; offers are random. Accepted quests are preserved.')
    fail = _message(result, 'G2SDK daily refresh not ready: continue into a gameplay map first.')
    code = [local, ready, refresh_call, success, deepcopy(ret), fail, deepcopy(ret), _op('EX_EndOfScript')]
    ready['CodeOffset'] = sum(expression_size(op) for op in code[:5])
    local['CodeOffset'] = sum(expression_size(op) for op in code[:6])
    fn.update(ScriptBytecode=code, ScriptBytecodeRaw=None,
              ScriptBytecodeSize=sum(expression_size(op) for op in code))
    result['Exports'].append(fn)
    index = len(result['Exports'])
    result['DependsMap'].append([])
    cls['FuncMap'].append([COMMAND, index])
    cls['Children'].insert(0, index)
    cls['CreateBeforeSerializationDependencies'].append(index)
    for name in (COMMAND, 'ClientMessage'):
        if name not in result['NameMap']:
            result['NameMap'].append(name)
    _require(audit_player_asset(result)['exact'], 'daily console binding changed native Player transfers')
    return result
