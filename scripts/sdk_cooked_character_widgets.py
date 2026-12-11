'''SDK-M2: clone stock character widgets in UI_main_character_select_C.

Pure deep-copy transform. Click/new-character runtime stays pending; getter
wiring is delegated to sdk_cooked_character_selector.
'''
from __future__ import annotations

import copy
import re

import r7_merged_cooked_common as C

CLASS_NAME = 'UI_main_character_select_C'
ENUM_TYPE = '01_character_type_Enum'
ENUM_MEMBER = re.compile('01_character_type_Enum::NewEnumerator[0-9]+')
PANEL = 'HorizontalBox_slot'
SLOT = 'HorizontalBoxSlot_1'
WIDGET = 'UI_character_select_2_mmj'
WIDGET_TREE = 'WidgetTree'
EDL = ('CreateBeforeSerializationDependencies', 'SerializationBeforeSerializationDependencies', 'SerializationBeforeCreateDependencies', 'CreateBeforeCreateDependencies')


def _validate_bindings(bindings):
    if not isinstance(bindings, dict) or not bindings:
        raise ValueError('bindings must be a non-empty dict')
    valid = {}
    for ordinal, member in bindings.items():
        if type(ordinal) is not int or not 6 <= ordinal <= 254:
            raise ValueError('ordinal outside 6..254: %r' % (ordinal,))
        if not isinstance(member, str) or ENUM_MEMBER.fullmatch(member) is None:
            raise ValueError('invalid enum member: %r' % (member,))
        valid[ordinal] = member
    if len(set(valid.values())) != len(valid):
        raise ValueError('duplicate enum members')
    return valid


def _find(exports, name):
    hits = [i for i, export in enumerate(exports) if export.get('ObjectName') == name]
    if len(hits) != 1:
        raise ValueError('expected one %r export, found %d' % (name, len(hits)))
    return hits[0]


def _export(exports, value, label):
    if type(value) is not int or value <= 0 or value > len(exports):
        raise ValueError('%s is not an export package index: %r' % (label, value))
    return value - 1


def _pkg(index):
    return index + 1


def _props(export, label):
    data = export.get('Data')
    if not isinstance(data, list):
        raise ValueError('%s Data must be a list' % label)
    return data


def _prop(props, name, label):
    hits = [prop for prop in props if isinstance(prop, dict) and prop.get('Name') == name]
    if len(hits) != 1:
        raise ValueError('%s property %r: expected one, found %d' % (label, name, len(hits)))
    return hits[0]


def _remap(node, mapping):
    if isinstance(node, dict):
        if node.get('$type') and C.type_name(node) == 'ObjectPropertyData':
            value = node.get('Value')
            if type(value) is int and value in mapping:
                node['Value'] = mapping[value]
        for value in node.values():
            _remap(value, mapping)
    elif isinstance(node, list):
        for item in node:
            _remap(item, mapping)


def _remap_index_fields(export, mapping):
    for key in ('ClassIndex', 'SuperIndex', 'TemplateIndex', 'OuterIndex'):
        value = export.get(key)
        if type(value) is int and value in mapping:
            export[key] = mapping[value]


def _remap_edl(export, mapping, label):
    for key in EDL:
        values = export.get(key)
        if not isinstance(values, list) or not all(type(value) is int for value in values):
            raise ValueError('%s %s must be an integer list' % (label, key))
        export[key] = [mapping.get(value, value) for value in values]


def _set_enum(export, member):
    label = export['ObjectName']
    prop = _prop(_props(export, label), 'slot_state_type', label)
    if C.type_name(prop) != 'BytePropertyData':
        raise ValueError('%s slot_state_type must be BytePropertyData' % label)
    prop['EnumValue'] = member


def _clone_loaded(class_export, new_name):
    loaded = class_export.get('LoadedProperties')
    if not isinstance(loaded, list):
        raise ValueError('class LoadedProperties must be a list')
    hits = [prop for prop in loaded if isinstance(prop, dict) and prop.get('Name') == WIDGET]
    if len(hits) != 1 or any(isinstance(prop, dict) and prop.get('Name') == new_name for prop in loaded):
        raise ValueError('LoadedProperties donor ambiguity: %r' % new_name)
    prop = copy.deepcopy(hits[0])
    prop['Name'] = new_name
    loaded.append(prop)


def _ensure_names(asset, names):
    name_map = asset.get('NameMap')
    if not isinstance(name_map, list) or not all(isinstance(name, str) for name in name_map):
        raise ValueError('NameMap must be a list of strings')
    known = set(name_map)
    for name in names:
        if name not in known:
            name_map.append(name)
            known.add(name)


def extend_character_widgets(asset, bindings):
    if not isinstance(asset, dict):
        raise ValueError('asset must be a decoded cooked asset object')
    bindings = _validate_bindings(bindings)
    if set(bindings.values()) & {f'{ENUM_TYPE}::NewEnumerator{i}' for i in range(6)}:
        raise ValueError('new binding reuses a stock enum member')
    cloned = copy.deepcopy(asset)
    exports = cloned.get('Exports')
    if not isinstance(exports, list) or not exports:
        raise ValueError('asset Exports must be a non-empty list')

    class_i = _find(exports, CLASS_NAME)
    widget_i = _find(exports, WIDGET)
    slot_i = _find(exports, SLOT)
    panel_i = _find(exports, PANEL)
    tree_i = _find(exports, WIDGET_TREE)
    if len({class_i, widget_i, slot_i, panel_i, tree_i}) != 5:
        raise ValueError('class/donor exports must be distinct')
    class_export, widget = exports[class_i], exports[widget_i]
    slot, panel = exports[slot_i], exports[panel_i]

    if _export(exports, widget.get('OuterIndex'), 'widget OuterIndex') != tree_i:
        raise ValueError('widget OuterIndex must be WidgetTree')
    if _export(exports, slot.get('OuterIndex'), 'slot OuterIndex') != panel_i:
        raise ValueError('slot OuterIndex must be HorizontalBox_slot')

    for name, target, label in (('Parent', panel_i, 'slot Parent'), ('Content', widget_i, 'slot Content')):
        prop = _prop(_props(slot, SLOT), name, SLOT)
        if C.type_name(prop) != 'ObjectPropertyData':
            raise ValueError('%s must be ObjectPropertyData' % label)
        if _export(exports, prop.get('Value'), label) != target:
            raise ValueError('%s has wrong target' % label)

    widget_data = _props(widget, WIDGET)
    if len(widget_data) != 2:
        raise ValueError('donor widget Data must contain exactly two properties')
    enum_prop = _prop(widget_data, 'slot_state_type', WIDGET)
    if C.type_name(enum_prop) != 'BytePropertyData':
        raise ValueError('donor slot_state_type must be BytePropertyData')
    slot_prop = _prop(widget_data, 'Slot', WIDGET)
    if C.type_name(slot_prop) != 'ObjectPropertyData':
        raise ValueError('donor widget Slot must be ObjectPropertyData')
    if _export(exports, slot_prop.get('Value'), 'widget Slot') != slot_i:
        raise ValueError('donor widget Slot must reference HorizontalBoxSlot_1')

    slots = _prop(_props(panel, PANEL), 'Slots', PANEL)
    values = slots.get('Value')
    if C.type_name(slots) != 'ArrayPropertyData' or not isinstance(values, list):
        raise ValueError('panel Slots must be an ObjectPropertyData array')
    if not all(isinstance(entry, dict) and C.type_name(entry) == 'ObjectPropertyData' for entry in values):
        raise ValueError('panel Slots contains a non-object entry')
    donor_entries = [entry for entry in values if entry.get('Value') == _pkg(slot_i)]
    if len(donor_entries) != 1:
        raise ValueError('panel Slots must reference donor slot exactly once')
    donor_entry = donor_entries[0]
    deps = panel.get('CreateBeforeSerializationDependencies')
    if not isinstance(deps, list):
        raise ValueError('panel CreateBeforeSerializationDependencies must be a list')

    depends = cloned.get('DependsMap')
    if not isinstance(depends, list) or len(depends) != len(exports):
        raise ValueError('DependsMap baseline length does not match Exports')
    if not all(isinstance(row, list) for row in depends):
        raise ValueError('DependsMap rows must be lists')

    existing = {export.get('ObjectName') for export in exports}
    plans = []
    seen = set()
    for ordinal in sorted(bindings):
        member = bindings[ordinal]
        suffix = member.split('::', 1)[1]
        widget_name = WIDGET + '_' + suffix
        slot_name = SLOT + '_' + suffix
        for name in (widget_name, slot_name):
            if name in seen or name in existing:
                raise ValueError('duplicate new export name: %r' % name)
            seen.add(name)
        plans.append((ordinal, member, suffix, widget_name, slot_name))

    base = len(exports)
    selector_map = {}
    for offset, (ordinal, member, suffix, widget_name, slot_name) in enumerate(plans):
        widget_index = base + 2 * offset
        slot_index = widget_index + 1
        mapping = {_pkg(widget_i): _pkg(widget_index), _pkg(slot_i): _pkg(slot_index)}
        widget_clone = copy.deepcopy(widget)
        slot_clone = copy.deepcopy(slot)
        widget_clone['ObjectName'] = widget_name
        slot_clone['ObjectName'] = slot_name
        _remap_index_fields(widget_clone, mapping)
        _remap_index_fields(slot_clone, mapping)
        _remap(widget_clone, mapping)
        _remap(slot_clone, mapping)
        _remap_edl(widget_clone, mapping, widget_name)
        _remap_edl(slot_clone, mapping, slot_name)
        _set_enum(widget_clone, member)
        exports.extend((widget_clone, slot_clone))
        entry = copy.deepcopy(donor_entry)
        entry['Name'] = str(len(values))
        entry['Value'] = _pkg(slot_index)
        values.append(entry)
        deps.append(_pkg(slot_index))
        _clone_loaded(class_export, widget_name)
        _ensure_names(cloned, (widget_name, slot_name, ENUM_TYPE, member, suffix))
        selector_map[ordinal] = widget_name

    depends.extend([] for _ in range(2 * len(plans)))
    from scripts.sdk_cooked_character_selector import extend_character_selector
    return extend_character_selector(cloned, selector_map)
