"""Cooked read-only achievement fact for the independent talent tree."""
from copy import deepcopy

from scripts.r71_ammo_shoot_bytecode import render
from scripts.sdk_character_action_audit import audit_player_asset, expression_size
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _op, _pointer, _var


QUERY_NAME = 'G2SDKHasAchievement'
_INDEX = 'achi_index'
_RESULT = 'ReturnValue'
_SLOT = 'CallFunc_Concat_StrStr_ReturnValue_2'
_BANK = 'K2Node_DynamicCast_AsGG_Save_S'
_COUNTER = '___int_Loop_Counter_Variable'
_LENGTH = 'CallFunc_Array_Length_ReturnValue'
_ELEMENT = 'CallFunc_Array_Get_Item'


def _unique_instruction(player, function, prefix):
    matches = [op for op in function['ScriptBytecode'] if render(player, op).startswith(prefix)]
    if len(matches) != 1:
        raise ValueError(f'expected native achievement instruction {prefix!r}')
    return matches[0]


def achievement_query(function_index, achievement_id):
    """Create an expression on the owned player for a frozen achievement ID."""
    if type(function_index) is not int or function_index < 1:
        raise ValueError('invalid native achievement query export')
    if type(achievement_id) is not int or not 0 <= achievement_id <= 2**31 - 1:
        raise ValueError('invalid native achievement index')
    return _op('EX_LocalFinalFunction', StackNode=function_index,
               Parameters=[_op('EX_IntConst', Value=achievement_id)])


def bind_achievement_query(player):
    """Append a bool query to an owned Player_BP_Child asset and return its index.

    The retail ACHI loader creates a bank on missing saves. This query copies
    its native slot naming and load path, without using the creating wrapper.
    """
    if any(export['ObjectName'] == QUERY_NAME for export in player['Exports']):
        raise ValueError('achievement condition query already registered')
    cls = _export(player, 'Player_BP_Child_C')
    loader = _export(player, 'Load_S_Slot_Loco_ACHI')
    membership = _export(player, 'SS_achi_complete_and_save')
    bool_donor = _export(player, 'Set Actor Location and Rotation(Update Target)')
    fn_id = len(player['Exports']) + 1
    local = lambda name: _var(name, fn_id, True)
    integer = lambda value: _op('EX_IntConst', Value=value)
    output = _op('EX_LocalOutVariable', Variable=_pointer(_RESULT, fn_id))

    prop_names = {
        loader['ObjectName']: (_SLOT, _BANK),
        membership['ObjectName']: (_INDEX, _COUNTER, _LENGTH, _ELEMENT),
        bool_donor['ObjectName']: (_RESULT,),
    }
    properties = {prop['Name']: prop for donor in (loader, membership, bool_donor)
                  for prop in donor['LoadedProperties'] if prop['Name'] in prop_names[donor['ObjectName']]}
    property_order = (_INDEX, _RESULT, _SLOT, _BANK, _COUNTER, _LENGTH, _ELEMENT)
    if set(properties) != set(property_order):
        raise ValueError('native achievement query property layout changed')

    def native(name, *params):
        return _op('EX_CallMath', StackNode=_import(player, name), Parameters=list(params))

    slot_op = _unique_instruction(player, loader, f'let {_SLOT} := Concat_StrStr(')
    slot = deepcopy(slot_op['Expression'])
    if render(player, slot_op) != f'let {_SLOT} := Concat_StrStr(save_slot_name_S, "ACHI")':
        raise ValueError('native achievement bank slot naming changed')
    bank_class = _import(player, 'GG_save_S_C')
    if properties[_BANK]['PropertyClass'] != bank_class:
        raise ValueError('native achievement bank class changed')
    bank_field = _var('SS_achi_complete', bank_class)
    array = _context(local(_BANK), bank_field, bank_field['Variable'])

    donor_length = _unique_instruction(player, membership, f'let {_LENGTH} := EX_ObjectConst.Array_Length(')
    length = deepcopy(donor_length['Expression'])
    length['ContextExpression']['Parameters'] = [deepcopy(array)]
    length['RValuePointer'] = local(_LENGTH)['Variable']
    length['Offset'] = expression_size(length['ContextExpression'])
    get = deepcopy(_unique_instruction(player, membership, 'EX_ObjectConst.Array_Get('))
    get['ContextExpression']['Parameters'] = [deepcopy(array), local(_COUNTER), local(_ELEMENT)]
    get['Offset'] = expression_size(get['ContextExpression'])
    compare = _unique_instruction(player, membership, 'CallFunc_EqualEqual_IntInt_ReturnValue := EqualEqual_IntInt(')
    item_index = deepcopy(compare['AssignmentExpression']['Parameters'][0])
    item_index['StructExpression'] = local(_ELEMENT)

    code, labels, jumps = [], {}, []

    def mark(label):
        labels[label] = sum(expression_size(op) for op in code)

    def jump(label, condition=None):
        op = (_op('EX_Jump', CodeOffset=0) if condition is None
              else _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0))
        code.append(op)
        jumps.append((op, label))

    def return_bool(value):
        code.append(_assign(deepcopy(output), _op('EX_True' if value else 'EX_False'), 'EX_LetBool'))
        code.append(_op('EX_Return', ReturnExpression=deepcopy(output)))

    jump('miss', _op('EX_VirtualFunction', VirtualFunctionName='IsLocallyControlled', Parameters=[]))
    code.append(_assign(local(_SLOT), slot))
    jump('miss', native('DoesSaveGameExist', local(_SLOT), integer(0)))
    loaded = native('LoadGameFromSlot', local(_SLOT), integer(0))
    code.append(_assign(local(_BANK), _op('EX_DynamicCast', ClassPtr=bank_class, Target=loaded), 'EX_LetObj'))
    jump('miss', native('IsValid', local(_BANK)))
    code.append(_assign(local(_LENGTH), length))
    code.append(_assign(local(_COUNTER), integer(0)))
    mark('iterate')
    jump('miss', native('Less_IntInt', local(_COUNTER), local(_LENGTH)))
    code.append(get)
    jump('next', native('EqualEqual_IntInt', item_index, local(_INDEX)))
    return_bool(True)
    mark('next')
    code.append(_assign(local(_COUNTER), native('Add_IntInt', local(_COUNTER), integer(1))))
    jump('iterate')
    mark('miss')
    return_bool(False)
    code.append(_op('EX_EndOfScript'))
    for branch, label in jumps:
        branch['CodeOffset'] = labels[label]

    fn = deepcopy(membership)
    deps = [fn_id]
    for donor in (membership, loader):
        deps.extend(ref for ref in donor['CreateBeforeSerializationDependencies'] if ref < 0)
    deps.append(_import(player, 'IsValid'))
    fn.update(ObjectName=QUERY_NAME, LoadedProperties=[deepcopy(properties[n]) for n in property_order],
              FunctionFlags='FUNC_Public, FUNC_HasOutParms, FUNC_BlueprintCallable, FUNC_BlueprintPure',
              ScriptBytecode=code, ScriptBytecodeSize=sum(expression_size(op) for op in code),
              ScriptBytecodeRaw=None, CreateBeforeSerializationDependencies=list(dict.fromkeys(deps)))
    player['Exports'].append(fn)
    player['DependsMap'].append([])
    cls['FuncMap'].append([QUERY_NAME, fn_id])
    cls['Children'].insert(0, fn_id)
    cls['CreateBeforeSerializationDependencies'].append(fn_id)
    if QUERY_NAME not in player['NameMap']:
        player['NameMap'].append(QUERY_NAME)
    audit = audit_player_asset(player, QUERY_NAME)
    if not audit['exact']:
        raise ValueError(f'inexact achievement membership query: {audit["unresolved"][:4]}')
    return fn_id
