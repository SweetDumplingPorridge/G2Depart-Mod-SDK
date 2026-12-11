"""Stable unlocked-first order on the live 1.0.52 roster panel."""

from copy import deepcopy

from scripts.r7_heavy_dualammo_common import type_name
from scripts.sdk_character_action_audit import audit_player_asset
from scripts.sdk_cooked_blink_module import _assign, _context, _export, _import, _op, _var
from scripts.sdk_cooked_imports import add_names, remap_import
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function


FUNCTION = 'update_all_select_slot'
GETTER = 'get_all_character_select_slot'
PANEL = 'HorizontalBox_slot'
RETURN_SLOT = 'G2SDK_RosterAddedSlot'


def _field(term):
    path = term['Variable']['New']['Path']
    if type_name(term) != 'EX_InstanceVariable' or len(path) != 1:
        raise ValueError('roster card is not a simple widget field')
    return path[0]


def _property(export, name):
    matches = [prop for prop in export['Data'] if prop['Name'] == name]
    if len(matches) != 1:
        raise ValueError(f"roster property {export['ObjectName']}.{name} is missing or ambiguous")
    return matches[0]


def _cards(asset, panel):
    getter = _export(asset, GETTER)['ScriptBytecode'][0]
    if type_name(getter) != 'EX_SetArray':
        raise ValueError('roster getter array donor changed')
    refs = getter['Elements']
    names = [_field(ref) for ref in refs]
    if len(names) < 6 or len(set(names)) != len(names):
        raise ValueError('roster getter is missing unique card fields')
    exports = asset['Exports']
    children = []
    for member in _property(panel, 'Slots')['Value']:
        slot = exports[member['Value'] - 1]
        if {prop['Name'] for prop in slot['Data']} != {'Content', 'Parent'}:
            raise ValueError('roster slots require native default layout')
        children.append(exports[_property(slot, 'Content')['Value'] - 1]['ObjectName'])
    if len(children) != len(names) or set(children) != set(names):
        raise ValueError('roster panel membership differs from card getter')
    # The verified native layout determines stable display order. The getter
    # remains untouched because its separate type lookup is index based.
    by_name = dict(zip(names, refs, strict=True))
    return [deepcopy(by_name[name]) for name in children]


def _declare_panel(asset, donor, panel, update):
    target = _export(asset, 'UI_main_character_select_C')
    source = _export(donor, 'UI_layer_1_backpack_C')
    if any(prop['Name'] == PANEL for prop in target['LoadedProperties']):
        raise ValueError('roster ordering was already installed')
    field, = [p for p in source['LoadedProperties'] if p['Name'] == 'HorizontalBox_suit']
    native_panel = _export(donor, 'HorizontalBox_suit')
    if field['PropertyClass'] != native_panel['ClassIndex']:
        raise ValueError('roster panel field donor changed')
    prop_class = remap_import(asset, donor, field['PropertyClass'])
    if prop_class != panel['ClassIndex']:
        raise ValueError('roster panel class does not match HorizontalBox')
    target['LoadedProperties'].append(dict(deepcopy(field), Name=PANEL, PropertyClass=prop_class))
    panel['Data'].append(deepcopy(_property(native_panel, 'bIsVariable')))

    source_update = _export(donor, 'EQ_update_suit_gain_show')
    clear, add = (source_update['ScriptBytecode'][i] for i in (3, 29))
    if (type_name(clear) != 'EX_Context'
            or clear['ContextExpression']['VirtualFunctionName'] != 'ClearChildren'
            or type_name(add) != 'EX_LetObj'):
        raise ValueError('roster native widget calls drifted')
    expr = add['AssignmentExpression']['ContextExpression']
    if type_name(expr) != 'EX_FinalFunction' or donor['Imports'][-expr['StackNode'] - 1]['ObjectName'] != 'AddChildToHorizontalBox':
        raise ValueError('roster AddChildToHorizontalBox donor changed')
    slot, = [p for p in source_update['LoadedProperties']
             if p['Name'] == 'CallFunc_AddChildToHorizontalBox_ReturnValue']
    update['LoadedProperties'].append(dict(
        deepcopy(slot), Name=RETURN_SLOT, PropertyClass=remap_import(asset, donor, slot['PropertyClass']),
    ))
    add_names(asset, (PANEL, RETURN_SLOT, 'bIsVariable', 'ClearChildren', 'GetChildrenCount', 'GetChildIndex'))
    return asset['Exports'].index(target) + 1, remap_import(asset, donor, expr['StackNode'])


def _int(value):
    return _op('EX_IntConst', Value=value)


def _virtual(name, *params):
    return _op('EX_VirtualFunction', VirtualFunctionName=name, Parameters=list(params))


def _append_reorder(asset, fn, cards, panel, add_child):
    native = fn['ScriptBytecode']
    original_return = native[-2]
    if type_name(original_return) != 'EX_Return' or type_name(native[-1]) != 'EX_EndOfScript':
        raise ValueError('roster refresh return donor changed')
    membership = native[20]
    native_test = membership['AssignmentExpression']['ContextExpression']
    if (type_name(membership) != 'EX_LetBool'
            or asset['Imports'][-native_test['StackNode'] - 1]['ObjectName'] != 'Array_Contains'
            or _field(native_test['Parameters'][0]) != 'character_select_array_LOCO'):
        raise ValueError('roster live native membership test changed')
    old_anchor = audit_player_asset(asset, FUNCTION)['offsets'][len(native) - 2]
    owner = asset['Exports'].index(fn) + 1
    compare = _var('___int_Loop_Counter_Variable', owner, True)
    position = _var('___int_Array_Index_Variable', owner, True)
    slot = _var(RETURN_SLOT, owner, True)
    targets, labels, pending = {}, {}, []
    math = {name: _import(asset, name) for name in ('NotEqual_IntInt', 'Add_IntInt', 'Not_PreBool', 'IsValid')}

    def call(name, *args):
        return _op('EX_CallMath', StackNode=math[name], Parameters=[deepcopy(arg) for arg in args])

    def branch(label, condition=None):
        expr = (_op('EX_Jump', CodeOffset=old_anchor) if condition is None else
                _op('EX_JumpIfNot', CodeOffset=old_anchor, BooleanExpression=condition))
        pending.append(expr)
        targets[id(expr)] = label

    def mark(label):
        labels[label] = len(pending)

    def panel_int(name, *args):
        return _assign(deepcopy(compare), _context(deepcopy(panel), _virtual(name, *args), compare['Variable']))

    branch('return', call('IsValid', panel))
    pending.append(panel_int('GetChildrenCount'))
    branch('return', call('Not_PreBool', call('NotEqual_IntInt', compare, _int(len(cards)))))
    for card in cards:
        branch('return', call('IsValid', card))
    pending.append(_assign(deepcopy(position), _int(0)))

    def pass_cards(phase, enabled, test_only):
        for index, card in enumerate(cards):
            next_card = (phase, index)
            check = deepcopy(membership)
            params = check['AssignmentExpression']['ContextExpression']['Parameters']
            params[1]['ObjectExpression'] = deepcopy(card)
            pending.append(check)
            unlocked = deepcopy(check['VariableExpression'])
            branch(next_card, unlocked if enabled else call('Not_PreBool', unlocked))
            if test_only:
                pending.append(panel_int('GetChildIndex', deepcopy(card)))
                branch('clear', call('Not_PreBool', call('NotEqual_IntInt', compare, position)))
                pending.append(_assign(deepcopy(position), call('Add_IntInt', position, _int(1))))
            else:
                add = _op('EX_FinalFunction', StackNode=add_child, Parameters=[deepcopy(card)])
                pending.append(_assign(deepcopy(slot), _context(deepcopy(panel), add, slot['Variable']),
                                       'EX_LetObj'))
            mark(next_card)

    pass_cards('check-unlocked', True, True)
    pass_cards('check-locked', False, True)
    branch('return')
    mark('clear')
    pending.append(_context(deepcopy(panel), _virtual('ClearChildren')))
    pass_cards('add-unlocked', True, False)
    pass_cards('add-locked', False, False)
    mark('return')
    pending.append(deepcopy(original_return))

    # Preserve the existing return's object identity as the entry anchor so
    # every original branch reaching the return instead runs the sort guard.
    def append(graph):
        first = pending[0]
        original_return.clear()
        original_return.update(first)
        targets[id(original_return)] = targets.pop(id(first))
        pending[0] = original_return
        graph['ScriptBytecode'][-2:-1] = pending
        graph['ScriptBytecodeRaw'] = None

    relocated = rewrite_vm_function(asset, FUNCTION, append)
    first_index = len(fn['ScriptBytecode']) - len(pending) - 1
    offsets = relocated['offsets'][first_index:]
    for expr in pending:
        if id(expr) in targets:
            expr['CodeOffset'] = offsets[labels[targets[id(expr)]]]
    if not audit_player_asset(asset, FUNCTION)['exact']:
        raise ValueError('roster ordering generated invalid VM transfers')


def extend_roster_order(picker, backpack_donor):
    """Reorder displayed card widgets after native unlock state refresh."""
    asset = deepcopy(picker)
    panel = _export(asset, PANEL)
    cards = _cards(asset, panel)
    fn = _export(asset, FUNCTION)
    owner, method = _declare_panel(asset, backpack_donor, panel, fn)
    _append_reorder(asset, fn, cards, _var(PANEL, owner), method)
    return asset
