"""Attach registered passive talents to the stock skill tree and its refresh paths."""
from collections import defaultdict
from copy import deepcopy

import r71_ammo_shoot_bytecode as bytecode
from r7_heavy_dualammo_common import vm_size
from r7_merged_cooked_common import function_export, named_export, switches_in, verify_blueprint_structure
from sdk_cooked_character_scroll import append_scroll_pair
from sdk_cooked_character_widgets import _remap, _remap_edl, _remap_index_fields, _ensure_names
from sdk_cooked_talent_character_state import extend_talent_character_state
from sdk.talent_data_adapter import compile_talent_table
from sdk.weapon_id_allocator import key, rows

STOCK_COUNT = 120
TALENTS_PER_FLOOR = 12
FLOORS = 10
CATEGORY_WIDTH = 3


def _property(export, name):
    found = [p for p in export['Data'] if p['Name'] == name]
    if len(found) != 1:
        raise ValueError(f'{export["ObjectName"]}: expected one {name} property')
    return found[0]


def _ref(node):
    path = node.get('Variable', {}).get('New', {}).get('Path', [])
    return path[0] if path else None


def _extend_icon_arrays(asset, names_after):
    start_indices, end_indices = {}, {}
    expected = [None, *(f'S_{i}' for i in range(1, STOCK_COUNT + 1))]
    for fname, index in (('get_all_skill_icon_array', 0), ('get_skill_icon_array_by_floor', 31)):
        fn = function_export(asset, fname)
        nodes = bytecode.decode(asset, fn)['nodes']
        op = fn['ScriptBytecode'][index]
        original = op['Elements']
        if [_ref(x) for x in original] != expected:
            raise ValueError(f'{fname}: stock icon enumeration changed')
        updated = original[:1]
        for i, term in enumerate(original[1:], 1):
            floor = (i - 1) // TALENTS_PER_FLOOR + 1
            if (i - 1) % TALENTS_PER_FLOOR == 0:
                start_indices[floor] = len(updated)
            updated.append(term)
            for name in names_after.get(i, ()):
                new = deepcopy(term)
                new['Variable']['New']['Path'] = [name]
                updated.append(new)
            end_indices[floor] = len(updated) - 1
        width = sum(vm_size(original[position], asset) * len(entries)
                    for position, entries in names_after.items())
        bytecode.relocate(fn, nodes[index]['address'] + nodes[index]['size'], width)
        op['Elements'] = updated
        if index:
            locals_by_name = {_ref(op.get('Variable', {})): op['Expression']
                              for op in fn['ScriptBytecode'][:26] if 'Expression' in op}
            # The native refresh includes the following floor, bounded at floor ten.
            for sw_index, selector in ((13, start_indices), (26, end_indices)):
                switch, = switches_in(fn['ScriptBytecode'][sw_index])
                for case in switch['Cases'][1:]:
                    floor = case['CaseIndexValueTerm']['Value']
                    target_floor = floor if sw_index == 13 else min(floor + 1, FLOORS)
                    current = locals_by_name[_ref(case['CaseTerm'])]
                    stock = (floor - 1) * TALENTS_PER_FLOOR + 1 if sw_index == 13 else target_floor * TALENTS_PER_FLOOR
                    if current.get('Value') != stock:
                        raise ValueError('stock floor refresh boundary changed')
                    current['Value'] = selector[target_floor]
        bytecode.decode(asset, fn)


def extend_talent_tree(asset, scroll_donor, talents):
    """Clone real skill widgets from floor, category, level and prerequisite bindings."""
    result = deepcopy(asset)
    if not talents:
        return result
    exports, depends = result['Exports'], result['DependsMap']
    tree = named_export(result, 'WidgetTree')
    tree_id = next(i for i, e in enumerate(exports, 1) if e is tree)
    cls = named_export(result, 'UI_child_L4_main_C')
    old_names = {e['ObjectName']: i for i, e in enumerate(exports, 1) if e['OuterIndex'] == tree_id}
    properties = {p['Name']: p for p in cls['LoadedProperties']}
    icon_template = named_export(result, 'S_119')
    names_after, touched_panels = defaultdict(list), {}
    for row, (floor, category, max_level, prerequisite, required_level) in sorted(talents.items()):
        if (type(row) is not int or not STOCK_COUNT < row <= 2**31 - 1
                or type(floor) is not int or not 1 <= floor <= FLOORS
                or type(category) is not int or not 0 <= category <= 3
                or type(max_level) is not int or not 1 <= max_level <= 3):
            raise ValueError(f'unsupported talent tree binding {row}')
        after = (floor - 1) * TALENTS_PER_FLOOR + (category + 1) * CATEGORY_WIDTH
        old_icon_id = old_names[f'S_{after}']
        old_icon = exports[old_icon_id - 1]
        old_slot_id = _property(old_icon, 'Slot')['Value']
        old_slot = exports[old_slot_id - 1]
        panel_id = old_slot['OuterIndex']
        panel = exports[panel_id - 1]
        panel_slot = _property(panel, 'Slot')['Value']
        if (_property(old_slot, 'Content')['Value'] != old_icon_id
                or _property(old_slot, 'Parent')['Value'] != panel_id
                or old_icon['OuterIndex'] != tree_id):
            raise ValueError(f'invalid stock skill slot for row {row}')
        icons = _property(panel, 'Slots')['Value']
        icon_entry = next(entry for entry in icons if entry['Value'] == old_slot_id)
        icon_id, slot_id = len(exports) + 1, len(exports) + 2
        mapping = {old_icon_id: icon_id, old_slot_id: slot_id}
        icon, slot = deepcopy((old_icon, old_slot))
        icon_name, slot_name = f'G2SDK_Talent_ID{row}', f'G2SDK_TalentSlot_ID{row}'
        if icon_name in result['NameMap'] or slot_name in result['NameMap']:
            raise ValueError(f'duplicate added talent widget {row}')
        for export, name in ((icon, icon_name), (slot, slot_name)):
            export['ObjectName'] = name
            _remap_index_fields(export, mapping)
            _remap(export, mapping)
            _remap_edl(export, mapping, name)
        values = {prop['Name']: prop for prop in icon['Data']}
        for field, value in (('spell_type', row), ('spell_floor', floor), ('spell_max_LV', max_level),
                             ('spell_need_spell_type', prerequisite), ('spell_need_spell_type_LV', required_level),
                             ('spell_class', f'spell_class_Enum::NewEnumerator{category}')):
            if field not in values:
                prototype = _property(icon_template, 'spell_type' if field.startswith('spell_need_') else field)
                prop = dict(deepcopy(prototype), Name=field)
                values[field] = prop
                icon['Data'].append(prop)
            values[field]['EnumValue' if field == 'spell_class' else 'Value'] = value
        icons.append(dict(icon_entry, Name=str(len(icons)), Value=slot_id))
        panel['CreateBeforeSerializationDependencies'].append(slot_id)
        cls['LoadedProperties'].append(dict(properties[f'S_{after}'], Name=icon_name))
        exports.extend((icon, slot))
        depends.extend(([], []))
        names_after[after].append(icon_name)
        touched_panels[panel_id] = panel_slot
        _ensure_names(result, (icon_name, slot_name, *values.keys(), values['spell_class']['EnumValue']))
    for panel_id, slot_id in touched_panels.items():
        append_scroll_pair(result, scroll_donor, name=f'ScrollBox_G2SDK_Talent_Panel{panel_id}', tree_id=tree_id,
                           outer_slot_id=slot_id, content_id=panel_id, orientation='Orient_Horizontal')
    _extend_icon_arrays(result, names_after)
    verify_blueprint_structure(result)
    return result


def compile_talent_batch(registry, table, class_enum, gain_enum, widget, scroll_donor, *, character_state=None):
    """Generate the table and menu from one frozen SDK registry."""
    data = compile_talent_table(registry, table, class_enum, gain_enum)
    if data['treeBindings']:
        raise ValueError('independent talent trees need new native layout and learning routes')
    by_id = {int(row['Name']): row for row in rows(data['table'])}
    categories = {item['Item1']: item['Item2'] for item in class_enum['Exports'][0]['Enum']['Names']}
    records = {}
    for ident in data['bindings'].values():
        fields = {key(prop['Name']): prop for prop in by_id[ident]['Value']}
        if fields['spell_need_point']['Value'] != 1:
            raise ValueError('native talent learning currently debits exactly one point')
        records[ident] = (fields['spill_floor']['Value'], categories[fields['spill_class']['EnumValue']],
                          fields['spell_max_Lv']['Value'], fields['spell_need_spell_type']['Value'],
                          fields['spell_need_spell_type_LV']['Value'])
    data['widget'] = extend_talent_tree(widget, scroll_donor, records)
    if character_state is not None:
        player, save, starting_points = character_state
        data['player'], data['save'] = extend_talent_character_state(player, save, starting_points)
    data['pendingRoutes'] = tuple(route for route in data['pendingRoutes'] if route != 'UILayout')
    return data
