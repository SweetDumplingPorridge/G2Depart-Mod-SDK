"""Generate shared, read-only retail talent unlock queries."""
from copy import deepcopy
from functools import reduce

from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import audit_player_asset, expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _inherited, _op, _var

QUERY = 'G2SDKTalentUnlocked'
QUEST_QUERY = 'G2SDKTalentQuestComplete'


def call_query(function, argument):
    return _op('EX_LocalFinalFunction', StackNode=function, Parameters=[argument])


def _int(value):
    return _op('EX_IntConst', Value=value)


def _math(asset, name, *args):
    return _op('EX_CallMath', StackNode=_import(asset, name), Parameters=list(args))


def _declare(player, name, locals=()):
    if any(e['ObjectName'] == name for e in player['Exports']):
        raise ValueError(f'duplicate talent query {name}')
    cls = _export(player, 'Player_BP_Child_C')
    source = _export(player, 'Load_S_Slot_Loco')
    arg = deepcopy(next(p for p in source['LoadedProperties'] if p['Name'] == 'Slot_ID'))
    arg['Name'] = 'Row'
    ret = deepcopy(next(
        p for e in player['Exports'] for p in e.get('LoadedProperties', [])
        if p['Name'] == 'ReturnValue' and p.get('SerializedType') == 'BoolProperty'
    ))
    fn = deepcopy(_export(player, 'reset_steamina_current_to_max'))
    fn.update(ObjectName=name, LoadedProperties=[arg, ret, *locals], Children=[], SuperStruct=0,
              SuperIndex=0, FunctionFlags='FUNC_Public, FUNC_HasOutParms, FUNC_BlueprintCallable')
    idx = len(player['Exports']) + 1
    player['Exports'].append(fn)
    player['DependsMap'].append([])
    cls['FuncMap'].append([name, idx])
    cls['Children'].insert(0, idx)
    cls['CreateBeforeSerializationDependencies'].append(idx)
    for prop in (name, *(p['Name'] for p in fn['LoadedProperties'])):
        if prop not in player['NameMap']:
            player['NameMap'].append(prop)
    return fn, idx


def _return(owner, expression):
    result = _var('ReturnValue', owner, True)
    result['$type'] = 'UAssetAPI.Kismet.Bytecode.Expressions.EX_LocalOutVariable, UAssetAPI'
    return [
        _assign(deepcopy(result), expression, 'EX_LetBool'),
        _op('EX_Return', ReturnExpression=result),
    ]


def _finish(player, fn, code, jumps):
    offsets = [0]
    for op in code:
        offsets.append(offsets[-1] + expression_size(op))
    for branch, target in jumps:
        branch['CodeOffset'] = offsets[target]
    fn.update(ScriptBytecode=code, ScriptBytecodeRaw=None, ScriptBytecodeSize=offsets[-1])
    audit = audit_player_asset(player, fn['ObjectName'])
    if not audit['exact']:
        raise ValueError(f"{fn['ObjectName']} invalid VM: {audit['unresolved'][:3]}")


def _quest_query(player):
    source = _export(player, 'Load_S_Slot_Loco')
    bank = deepcopy(next(p for p in source['LoadedProperties'] if p['Name'] == 'K2Node_DynamicCast_AsGG_Save_S'))
    bank['Name'] = 'TalentQuestBank'
    fn, idx = _declare(player, QUEST_QUERY, [bank])
    bank_class = bank['PropertyClass']
    slot = _math(player, 'Concat_StrStr', _inherited(player, 'save_slot_name_S'),
                 _math(player, 'Conv_IntToString', _inherited(player, 'player_ID')))
    local = _op('EX_JumpIfNot', BooleanExpression=_op('EX_VirtualFunction',
                VirtualFunctionName='IsLocallyControlled', Parameters=[]), CodeOffset=0)
    exists = _op('EX_JumpIfNot', BooleanExpression=_math(
        player, 'DoesSaveGameExist', deepcopy(slot), _int(0)), CodeOffset=0)
    load = _assign(_var(bank['Name'], idx, True), _op(
        'EX_DynamicCast', ClassPtr=bank_class, Target=_math(player, 'LoadGameFromSlot', slot, _int(0))),
        'EX_LetObj')
    valid = _op('EX_JumpIfNot', BooleanExpression=_math(
        player, 'IsValid', _var(bank['Name'], idx, True)), CodeOffset=0)
    stock = _export(player, 'SS_achi_complete_side_quest')['ScriptBytecode']
    donor, = (node for node in stock if 'Array_Contains(' in render(player, node))
    contains = deepcopy(donor['AssignmentExpression'])
    array = _var('QS_quest_index_03_complete', bank_class)
    ret = _var('ReturnValue', idx, True)
    contains['RValuePointer'] = deepcopy(ret['Variable'])
    contains['ContextExpression']['Parameters'] = [
        _context(_var(bank['Name'], idx, True), array, array['Variable']), _var('Row', idx, True),
    ]
    contains['Offset'] = expression_size(contains['ContextExpression'])
    code = [local, exists, load, valid, *_return(idx, contains), *_return(idx, _op('EX_False')),
            _op('EX_EndOfScript')]
    _finish(player, fn, code, [(branch, 6) for branch in (local, exists, valid)])
    return idx


def _leaves(rules):
    for rule in rules:
        if rule['type'] in ('all', 'any'):
            yield from _leaves(rule['conditions'])
        else:
            yield rule['type']


def bind_talent_query(player, rules, daily_ids):
    """Append one bool query used by both gameplay and UMG."""
    leaves = set(_leaves(rules.values()))
    unsupported = leaves - {'quest-complete', 'story-milestone', 'map-is', 'achievement-unlocked'}
    if unsupported:
        raise ValueError(f'unbound talent predicates: {sorted(unsupported)}')
    quest_fn = _quest_query(player) if leaves & {'quest-complete', 'story-milestone'} else None
    achievement = None
    if 'achievement-unlocked' in leaves:
        from scripts.sdk_cooked_talent_achievement import achievement_query, bind_achievement_query
        achi_fn = bind_achievement_query(player)
        achievement = lambda index: achievement_query(achi_fn, index)
    fn, idx = _declare(player, QUERY)

    code, jumps = [], []
    locals_count = 0

    def stage_leaf(expression):
        nonlocal locals_count
        locals_count += 1
        # A trailing underscore-number is serialized as a numbered FName.
        # Keep these generated local names literal in NameMap and bytecode.
        name = f'G2SDKTalentFact{locals_count}'
        prop = dict(deepcopy(fn['LoadedProperties'][1]), Name=name, PropertyFlags='CPF_None')
        fn['LoadedProperties'].append(prop)
        player['NameMap'].append(name)
        local = _var(name, idx, True)
        code.append(_assign(deepcopy(local), expression, 'EX_LetBool'))
        return local

    def expr(rule):
        kind = rule['type']
        if kind in ('all', 'any'):
            native = 'BooleanAND' if kind == 'all' else 'BooleanOR'
            return reduce(lambda a, b: _math(player, native, a, b), map(expr, rule['conditions']))
        if kind == 'map-is':
            return stage_leaf(_math(player, 'EqualEqual_StrStr',
                              _math(player, 'GetCurrentLevelName', _op('EX_Self'), _op('EX_True')),
                              _op('EX_StringConst', Value=rule['name'])))
        if kind == 'achievement-unlocked':
            return stage_leaf(achievement(rule['index']))
        quest = rule['quest']
        if isinstance(quest, str):
            quest = daily_ids.get(quest)
        if type(quest) is not int or not 0 < quest <= 2**31 - 1:
            raise ValueError('talent unlock quest does not resolve to a native quest ID')
        return stage_leaf(call_query(quest_fn, _int(quest)))

    for rid, rule in sorted(rules.items()):
        branch = _op('EX_JumpIfNot', BooleanExpression=_math(
            player, 'EqualEqual_IntInt', _var('Row', idx, True), _int(rid)), CodeOffset=0)
        code.append(branch)
        code.extend(_return(idx, expr(rule)))
        jumps.append((branch, len(code)))
    code.extend([*_return(idx, _op('EX_True')), _op('EX_EndOfScript')])
    _finish(player, fn, code, jumps)
    return idx
