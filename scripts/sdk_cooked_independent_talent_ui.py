"""Add independently laid-out passive tree sections to the native skill menu."""
from collections import defaultdict
from copy import deepcopy
from functools import reduce

from scripts.r71_ammo_shoot_bytecode import render
from scripts.r7_merged_cooked_common import function_export, named_export, verify_blueprint_structure
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_character_scroll import append_scroll_pair
from scripts.sdk_cooked_character_widgets import _ensure_names, _remap, _remap_edl, _remap_index_fields
from scripts.sdk_cooked_graph_layout import audit_graph, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import texture_import


UNLOCK = 'G2SDKTalentUnlocked'
CHECK = 'check_all_skill_icon_state'
MIN_SECTION_TOP = 1940.0


def _prop(export, name):
    matches = [p for p in export['Data'] if p['Name'] == name]
    if len(matches) != 1:
        raise ValueError(f'{export["ObjectName"]}: expected one {name} property')
    return matches[0]


def _index(asset, name):
    return asset['Exports'].index(named_export(asset, name)) + 1


def _clone_pair(asset, widget_id, slot_id, parent, widget_name, slot_name):
    exports = asset['Exports']
    widget, slot = deepcopy((exports[widget_id - 1], exports[slot_id - 1]))
    new_widget, new_slot = len(exports) + 1, len(exports) + 2
    if _prop(widget, 'Slot')['Value'] != slot_id or _prop(slot, 'Content')['Value'] != widget_id:
        raise ValueError('native independent tree widget donor has a disconnected slot')
    old_parent = _prop(slot, 'Parent')['Value']
    mapping = {widget_id: new_widget, slot_id: new_slot, old_parent: parent}
    for export, name in ((widget, widget_name), (slot, slot_name)):
        if name in asset['NameMap']:
            raise ValueError(f'duplicate independent tree widget {name}')
        export['ObjectName'] = name
        _remap_index_fields(export, mapping)
        _remap(export, mapping)
        _remap_edl(export, mapping, name)
    owner = exports[parent - 1]
    slots = _prop(owner, 'Slots')['Value']
    prototype = _prop(exports[old_parent - 1], 'Slots')['Value'][0]
    slots.append(dict(prototype, Name=str(len(slots)), Value=new_slot))
    owner['CreateBeforeSerializationDependencies'].append(new_slot)
    exports.extend((widget, slot))
    asset['DependsMap'].extend(([], []))
    _ensure_names(asset, (widget_name, slot_name, slots[-1]['Name']))
    return new_widget, new_slot


def _offsets(slot):
    layout = _prop(slot, 'LayoutData')['Value']
    return next(p['Value'] for p in layout if p['Name'] == 'Offsets')


def _bounds(asset, slot_id, top, height):
    slot = asset['Exports'][slot_id - 1]
    offsets = _offsets(slot)
    if {p['Name'] for p in offsets} != {'Left', 'Top', 'Right', 'Bottom'}:
        raise ValueError('independent tree Canvas slot donor has unexpected bounds')
    box = dict(Left=24.0, Top=top, Right=1760.0, Bottom=height)
    for prop in offsets:
        prop['Value'] = box[prop['Name']]


def _set_icon_data(asset, export, values, donor):
    for field, data in values.items():
        prop = next((p for p in export['Data'] if p['Name'] == field), None)
        if prop is None:
            template = _prop(donor, 'spell_class' if field == 'spell_class' else 'spell_type')
            prop = dict(deepcopy(template), Name=field)
            export['Data'].append(prop)
        prop['EnumValue' if field == 'spell_class' else 'Value'] = data
    _ensure_names(asset, (*values, values['spell_class']))


def _icons(asset, scroll_donor, bindings, talents):
    exports = asset['Exports']
    owner = named_export(asset, 'UI_child_L4_main_C')
    tree_id = _index(asset, 'WidgetTree')
    canvas = _index(asset, 'CanvasPanel_97')
    if _prop(exports[canvas - 1], 'Slot')['Value'] != _index(asset, 'ScrollBoxSlot_0'):
        raise ValueError('independent tree expects the native skill scroll content')
    title_id = _index(asset, 'TextBlock_5')
    title_slot = _prop(exports[title_id - 1], 'Slot')['Value']
    panel_id = _index(asset, 'HorizontalBox_U_skill_2')
    panel_slot = _prop(exports[panel_id - 1], 'Slot')['Value']
    icon_id = _index(asset, 'S_119')
    icon_slot = _prop(exports[icon_id - 1], 'Slot')['Value']
    icon_donor = next(p for p in owner['LoadedProperties'] if p['Name'] == 'S_119')
    grouped = defaultdict(lambda: defaultdict(list))
    for row, (floor, ordinal, maximum, prerequisite, level) in sorted(talents.items()):
        if (type(row) is not int or not 120 < row <= 2**31 - 1
                or type(floor) is not int or not 1 <= floor <= 10
                or type(ordinal) is not int or ordinal not in bindings
                or type(maximum) is not int or not 1 <= maximum <= 3
                or type(prerequisite) is not int or not 0 <= prerequisite <= 2**31 - 1
                or type(level) is not int or not 0 <= level <= 3 or bool(prerequisite) != bool(level)):
            raise ValueError(f'invalid independent talent row {row}')
        grouped[ordinal][floor].append((row, maximum, prerequisite, level))

    top, names = MIN_SECTION_TOP, {}
    for ordinal, floors in sorted(grouped.items()):
        tree = bindings[ordinal]
        suffix = f'{ordinal:03d}'
        header, slot = _clone_pair(asset, title_id, title_slot, canvas,
                                   f'G2SDK_TalentTreeTitle_{suffix}', f'G2SDK_TalentTreeTitleSlot_{suffix}')
        label = _prop(exports[header - 1], 'Text')
        label.update(CultureInvariantString=tree['name'], Namespace='G2ModSDK',
                     Value=f'{tree["id"]}.displayName')
        _prop(exports[slot - 1], 'LayoutData')['Value'] = deepcopy(
            _prop(exports[panel_slot - 1], 'LayoutData')['Value'])
        _bounds(asset, slot, top, 42.0)
        top += 48.0
        for floor, nodes in sorted(floors.items()):
            row_suffix = f'{suffix}_{floor:02d}'
            body, slot = _clone_pair(asset, panel_id, panel_slot, canvas,
                                     f'G2SDK_TalentTreeRow_{row_suffix}', f'G2SDK_TalentTreeRowSlot_{row_suffix}')
            panel = exports[body - 1]
            _prop(panel, 'RenderOpacity')['Value'] = 1.0
            _prop(panel, 'bIsVariable')['Value'] = False
            template_slots = _prop(panel, 'Slots')['Value']
            donor_children = {p['Value'] for p in template_slots}
            template_slots.clear()
            panel['CreateBeforeSerializationDependencies'] = [
                ref for ref in panel['CreateBeforeSerializationDependencies'] if ref not in donor_children
            ]
            _bounds(asset, slot, top, 78.0)
            top += 84.0
            for row, maximum, prerequisite, level in nodes:
                name = f'G2SDK_IndependentTalent_ID{row}'
                icon, _ = _clone_pair(asset, icon_id, icon_slot, body, name, f'G2SDK_IndependentTalentSlot_ID{row}')
                export = exports[icon - 1]
                values = dict(spell_type=row, spell_floor=floor, spell_max_LV=maximum,
                              spell_need_spell_type=prerequisite, spell_need_spell_type_LV=level,
                              spell_class=tree['member'])
                _set_icon_data(asset, export, values, exports[icon_id - 1])
                owner['LoadedProperties'].append(dict(icon_donor, Name=name))
                _ensure_names(asset, (name,))
                names[row] = name
            append_scroll_pair(asset, scroll_donor, name=f'ScrollBox_G2SDK_TalentTree_{row_suffix}',
                               tree_id=tree_id, outer_slot_id=slot, content_id=body,
                               orientation='Orient_Horizontal')
        top += 24.0
    return names


def _stock_icons(asset, scroll_donor, talents):
    exports = asset['Exports']
    owner = named_export(asset, 'UI_child_L4_main_C')
    tree = _index(asset, 'WidgetTree')
    data_donor = named_export(asset, 'S_119')
    names, wrapped = {}, set()
    for row, (floor, ordinal, maximum, prerequisite, level) in sorted(talents.items()):
        if (type(row) is not int or not 120 < row <= 2**31 - 1
                or type(floor) is not int or not 1 <= floor <= 10
                or type(ordinal) is not int or not 0 <= ordinal <= 3
                or type(maximum) is not int or not 1 <= maximum <= 3
                or type(prerequisite) is not int or not 0 <= prerequisite <= 2**31 - 1
                or type(level) is not int or not 0 <= level <= 3 or bool(prerequisite) != bool(level)):
            raise ValueError(f'invalid native-category talent row {row}')
        member = f'spell_class_Enum::NewEnumerator{ordinal}'
        first = 12 * (floor - 1) + 3 * ordinal + 1
        donor_id = _index(asset, f'S_{first}')
        donor = exports[donor_id - 1]
        donor_slot = _prop(donor, 'Slot')['Value']
        panel = _prop(exports[donor_slot - 1], 'Parent')['Value']
        panel_slot = _prop(exports[panel - 1], 'Slot')['Value']
        if panel not in wrapped:
            for number in range(first, first + 3):
                stock = named_export(asset, f'S_{number}')
                slot = _prop(stock, 'Slot')['Value']
                category = next((p.get('EnumValue') for p in stock['Data'] if p['Name'] == 'spell_class'),
                                'spell_class_Enum::NewEnumerator0')
                if (category != member or _prop(stock, 'spell_floor')['Value'] != floor
                        or _prop(exports[slot - 1], 'Parent')['Value'] != panel):
                    raise ValueError('native talent lane, category or floor changed')
            # A trailing underscore followed by an unpadded integer is parsed as a numbered FName.
            append_scroll_pair(asset, scroll_donor, name=f'ScrollBox_G2SDK_StockTalent_Class{ordinal}Floor{floor}',
                               tree_id=tree, outer_slot_id=panel_slot, content_id=panel,
                               orientation='Orient_Horizontal')
            wrapped.add(panel)
        name = f'G2SDK_StockTalent_ID{row}'
        icon, _ = _clone_pair(asset, donor_id, donor_slot, panel, name, f'G2SDK_StockTalentSlot_ID{row}')
        values = dict(spell_type=row, spell_floor=floor, spell_max_LV=maximum,
                      spell_need_spell_type=prerequisite, spell_need_spell_type_LV=level, spell_class=member)
        _set_icon_data(asset, exports[icon - 1], values, data_donor)
        property_donor = next(p for p in owner['LoadedProperties'] if p['Name'] == f'S_{first}')
        owner['LoadedProperties'].append(dict(property_donor, Name=name))
        names[row] = name
    return names


def _op(kind, **fields):
    return {'$type': f'UAssetAPI.Kismet.Bytecode.Expressions.{kind}, UAssetAPI', **fields}


def _row_member(asset, row, ids, match=True):
    refs = {entry['ObjectName']: -i for i, entry in enumerate(asset['Imports'], 1)
            if entry['ObjectName'] in ('BooleanAND', 'NotEqual_IntInt', 'Not_PreBool')}

    def call(name, *args):
        return _op('EX_CallMath', StackNode=refs[name], Parameters=list(args))

    absent = reduce(
        lambda left, right: call('BooleanAND', left, right),
        (call('NotEqual_IntInt', deepcopy(row), _op('EX_IntConst', Value=rid)) for rid in ids),
    )
    return call('Not_PreBool', absent) if match else absent


def _replace_icon_ref(op, name):
    ref = deepcopy(op)
    if ref['Variable']['New']['Path'][0] != 'S_120':
        raise ValueError('native skill icon array tail changed')
    ref['Variable']['New']['Path'] = [name]
    return ref


def _wire_icon_arrays(asset, names, stock_floors):
    name = 'get_all_skill_icon_array'
    before = capture_graph(asset, name)
    fn = function_export(asset, name)
    entries = fn['ScriptBytecode'][0]['Elements']
    prototype = entries[-1]
    entries.extend(_replace_icon_ref(prototype, name) for name in names.values())
    relocate_graph(asset, name, before)

    name = 'get_skill_icon_array_by_floor'
    before = capture_graph(asset, name)
    fn = function_export(asset, name)
    code = fn['ScriptBytecode']
    if not render(asset, code[33]).startswith('let CallFunc_Array_AddUnique_ReturnValue := '):
        raise ValueError('native skill icon partial refresh route changed')
    if render(asset, code[35]) != 'let Array := skill_icon_array_loco':
        raise ValueError('native partial refresh return changed')
    floor_argument = code[1].get('Expression')
    if render(asset, code[1]) != 'let ___int_Variable_8 := add_skill_floor':
        raise ValueError('native partial refresh floor argument changed')
    prefix, jumps = [], []
    for row, name in names.items():
        if row in stock_floors:
            floor = stock_floors[row]
            matching_floors = (floor,) if floor == 1 else (floor - 1, floor)
            guard = _op('EX_JumpIfNot', BooleanExpression=_row_member(asset, floor_argument, matching_floors),
                        CodeOffset=0)
            prefix.append(guard)
            jumps.append((guard, len(prefix) + 1))
        op = deepcopy(code[33])
        op['Expression']['ContextExpression']['Parameters'][1] = _replace_icon_ref(prototype, name)
        prefix.append(op)
    # Normal loop exit jumps directly to the result assignment; update both
    # this jump and the fallthrough route to append the independent section.
    before[id(prefix[0])] = before.pop(id(code[35]))
    code[35:35] = prefix
    relocate_graph(asset, 'get_skill_icon_array_by_floor', before)
    offsets = [sum(expression_size(op) for op in code[:35])]
    for op in prefix:
        offsets.append(offsets[-1] + expression_size(op))
    for guard, target in jumps:
        guard['CodeOffset'] = offsets[target]
    if not audit_graph(asset, 'get_skill_icon_array_by_floor')['exact']:
        raise ValueError('native partial talent refresh graph failed validation')


def _wire_unlock(asset, names):
    before = capture_graph(asset, CHECK)
    code = function_export(asset, CHECK)['ScriptBytecode']
    if ('Less_IntInt(skill_LV_loco, skill_data_loco.spell_max_Lv_' not in render(asset, code[51])
            or 'spill_floor_' not in render(asset, code[53])
            or 'update_icon_state()' not in render(asset, code[104])):
        raise ValueError('native skill icon max rank, floor or state route changed')
    context = deepcopy(function_export(asset, 'update_skill_point_target')['ScriptBytecode'][2])
    if context['ContextExpression']['VirtualFunctionName'] != 'UI_menu_update_skill_point_target':
        raise ValueError('native skill menu does not expose Player reference')
    row = code[47]['AssignmentExpression']['ContextExpression']['Parameters'][1]
    context['ContextExpression'].update(VirtualFunctionName=UNLOCK, Parameters=[deepcopy(row)])
    context['RValuePointer'] = deepcopy(code[100]['VariableExpression']['Variable'])
    branch = _op('EX_JumpIfNot', BooleanExpression=_row_member(asset, row, names),
                 CodeOffset=before[id(code[53])][0])
    # Keep the stock prerequisite and rank coloring. Replace only the
    # original floor-cap predicate with the same Player check as purchase.
    body = deepcopy(code[87:106])
    body[13]['AssignmentExpression'] = context
    code[53:53] = [branch, *body]
    _ensure_names(asset, (UNLOCK,))
    relocate_graph(asset, CHECK, before)


def _exclude_from_stock_counts(asset, names):
    for name, expected_index in (('load_all_skill', 24), ('load_all_skill_target', 22)):
        before = capture_graph(asset, name)
        code = function_export(asset, name)['ScriptBytecode']
        if (not render(asset, code[expected_index]).startswith('let skill_LV_current_loco := ')
                or 'Floor_count_1-3' not in render(asset, code[expected_index + 1])):
            raise ValueError(f'{name}: stock floor counting anchor changed')
        rank = code[expected_index - 1]['AssignmentExpression']['ContextExpression']['Parameters'][1]
        code.insert(expected_index + 1, _op('EX_PopExecutionFlowIfNot',
                                            BooleanExpression=_row_member(asset, rank, names, match=False)))
        relocate_graph(asset, name, before)


def extend_independent_talent_ui(widget, scroll_donor, tree_bindings, talents, *,
                                 stock_talents=None, icons=None):
    """Add icons to native categories and independent sections in a single menu pass."""
    asset = deepcopy(widget)
    stock_talents = stock_talents or {}
    if not talents and not stock_talents:
        return asset
    bindings = {}
    for ident, tree in tree_bindings.items():
        ordinal = tree['ordinal']
        if (type(ordinal) is not int or not 6 <= ordinal <= 254 or ordinal in bindings
                or tree['member'] != f'spell_class_Enum::NewEnumerator{ordinal}'
                or not isinstance(tree['name'], str) or not tree['name'].strip()):
            raise ValueError(f'invalid independent tree binding {ident}')
        bindings[ordinal] = dict(tree, id=ident)
    independent = _icons(asset, scroll_donor, bindings, talents) if talents else {}
    stock = _stock_icons(asset, scroll_donor, stock_talents)
    names = independent | stock
    for row, path in (icons or {}).items():
        tile = named_export(asset, names[row])
        prop = next((prop for prop in tile['Data'] if prop['Name'] == 'spell_icon'), None)
        if prop is None:
            prop = deepcopy(_prop(named_export(asset, 'S_119'), 'spell_icon'))
            tile['Data'].append(prop)
        ref = texture_import(asset, path)
        prop['Value'] = ref
        if ref not in tile['CreateBeforeSerializationDependencies']:
            tile['CreateBeforeSerializationDependencies'].append(ref)
    _wire_icon_arrays(asset, names, {row: entry[0] for row, entry in stock_talents.items()})
    if independent:
        _wire_unlock(asset, independent)
        _exclude_from_stock_counts(asset, independent)
    verify_blueprint_structure(asset)
    return asset
