#!/usr/bin/env python3
'''Read-only UAssetGUI cooked UI JSON contract analysis; no editor, no runtime.'''
import argparse, hashlib, json, os, re, sys
WIDGET_PATTERN = 'UI_character_select_[1-6]_[a-z]+'; WIDGET_RE = re.compile(WIDGET_PATTERN)
DEP_ARRAYS = ('SerializationBeforeSerializationDependencies', 'CreateBeforeSerializationDependencies', 'SerializationBeforeCreateDependencies', 'CreateBeforeCreateDependencies')
META_NAMES = ('DependsMap', 'DependencyMap', 'ExportDependencies', 'PreloadDependencies', 'EDL', 'EventDrivenLoader')
def is_int(value): return isinstance(value, int) and not isinstance(value, bool)
def name_of(entry):
    if isinstance(entry, dict):
        for key in ('ObjectName', 'Name', 'ClassName'):
            if isinstance(entry.get(key), str): return entry[key]
    return None
def resolve(value, exports, imports):
    if not is_int(value): return 'malformed', None, None
    if value == 0: return 'null', None, None
    if value > 0:
        name = name_of(exports[value - 1]) if value <= len(exports) else None
        return ('export', name, value) if name else ('unresolved', None, value)
    index = -value - 1
    name = name_of(imports[index]) if index < len(imports) else None
    return ('import', name, value) if name else ('unresolved', None, value)
def class_fields(exports):
    return {prop['Name']: {'owner': entry['ObjectName'], '$type': prop.get('$type'),
                           'PropertyClass': prop.get('PropertyClass'),
                           'flags': prop.get('PropertyFlags')}
            for entry in exports if name_of(entry) == 'UI_main_character_select_C'
            for prop in entry.get('LoadedProperties', []) if WIDGET_RE.fullmatch(prop['Name'])}

def object_refs(export_index, entry, exports, imports, note):
    if not isinstance(entry, dict):
        note('malformed', 'exports[%d]' % export_index, type(entry).__name__); return []
    data = entry.get('Data')
    if not isinstance(data, list):
        if data is not None: note('malformed', 'exports[%d].Data' % export_index, type(data).__name__)
        return []
    refs = []
    for position, prop in enumerate(data):
        if not isinstance(prop, dict):
            note('malformed', 'exports[%d].Data[%d]' % (export_index, position), type(prop).__name__); continue
        prop_type = prop.get('$type')
        if not (isinstance(prop_type, str) and prop_type.split(',', 1)[0].rsplit('.', 1)[-1] == 'ObjectPropertyData'): continue
        prop_name = prop.get('Name') if isinstance(prop.get('Name'), str) else None
        raw = prop.get('Value'); kind, target, package_index = resolve(raw, exports, imports)
        if kind in ('malformed', 'unresolved'):
            safe = raw if raw is None or isinstance(raw, (str, int, float, bool)) else type(raw).__name__
            note(kind, 'exports[%d].Data[%d]' % (export_index, position), {'property': prop_name, 'rawType': type(raw).__name__, 'rawValue': safe})
        refs.append({'property': prop_name, 'value': raw if is_int(raw) else None, 'kind': kind, 'target': target, 'packageIndex': package_index})
    return refs
def shape(value):
    item = {'shape': type(value).__name__}
    if isinstance(value, list): item.update(count=len(value), intItems=sum(1 for x in value if is_int(x)))
    elif isinstance(value, dict): item['count'] = len(value)
    return item
def analyse(document, source):
    issues = []
    def note(kind, where, detail): issues.append({'kind': kind, 'where': where, 'detail': detail})
    exports = document.get('Exports'); imports = document.get('Imports')
    if not isinstance(exports, list): raise ValueError('Exports must be a list')
    if not isinstance(imports, list): note('malformed', 'Imports', 'missing or not a list'); imports = []
    refs = {index: object_refs(index, entry, exports, imports, note) for index, entry in enumerate(exports, 1)}
    widgets = [(int(name.split('_')[3]), name, index) for index, entry in enumerate(exports, 1) for name in [name_of(entry)] if name and WIDGET_RE.fullmatch(name)]
    widgets.sort(); names = [name for _, name, _ in widgets]
    if len(widgets) != 6: note('inventory', 'Exports', 'expected 6 stock widgets, found %d' % len(widgets))
    fields = class_fields(exports)
    records, relevant_exports, relevant_imports = [], set(), set()
    for number, name, index in widgets:
        widget_refs = refs[index]
        slot_ref = next((item for item in widget_refs if item['property'] == 'Slot'), None)
        slot_index = slot_ref['packageIndex'] if slot_ref and slot_ref['kind'] == 'export' else None
        slot_entry = exports[slot_index - 1] if slot_index else None
        slot_refs = refs.get(slot_index, [])
        parent_ref = next((item for item in slot_refs if item['property'] == 'Parent'), None)
        content_ref = next((item for item in slot_refs if item['property'] == 'Content'), None)
        parent_index = parent_ref['packageIndex'] if parent_ref and parent_ref['kind'] == 'export' else None
        content_matches = bool(content_ref and content_ref['value'] == index)
        if slot_ref is None or slot_index is None or (slot_entry is not None and (parent_ref is None or content_ref is None)):
            note('contract-gap', 'widget %s' % name, {'slot': slot_ref, 'hasSlotExport': bool(slot_entry), 'parent': parent_ref, 'content': content_ref})
        if content_ref is not None and not content_matches:
            note('mismatch', 'slot export %d' % slot_index, {'Content': content_ref['value'], 'widgetExport': index})
        slot = {'exportIndex': slot_index, 'name': name_of(slot_entry), 'references': slot_refs}
        if slot_entry is not None: slot['dependencies'] = {field: shape(slot_entry[field]) for field in DEP_ARRAYS if field in slot_entry}
        records.append({'name': name, 'exportIndex': index, 'class': fields.get(name), 'references': widget_refs, 'slot': slot, 'parentPanel': {'value': parent_ref['value'] if parent_ref else None, 'exportIndex': parent_index, 'name': parent_ref['target'] if parent_ref else None}, 'childSelf': {'value': content_ref['value'] if content_ref else None, 'exportIndex': content_ref['packageIndex'] if content_ref else None, 'matchesWidgetExport': content_matches}, 'dependencies': {field: shape(exports[index - 1][field]) for field in DEP_ARRAYS if field in exports[index - 1]}, 'importRefs': [item for item in widget_refs + slot_refs if item['kind'] == 'import']})
        relevant_exports.update(x for x in (index, slot_index, parent_index) if x)
        relevant_imports.update(item['value'] for item in widget_refs + slot_refs if item['kind'] == 'import' and is_int(item['value']))
    nodes, edges = {}, []
    for owner, owner_refs in refs.items():
        for item in owner_refs:
            inbound = item['packageIndex'] is not None and ((item['packageIndex'] > 0 and item['packageIndex'] in relevant_exports) or (item['packageIndex'] < 0 and item['packageIndex'] in relevant_imports))
            if item['value'] is not None and (owner in relevant_exports or inbound):
                edges.append({'from': owner, 'property': item['property'], 'value': item['value'], 'targetKind': item['kind'], 'targetName': item['target']})
                nodes[owner] = {'packageIndex': owner, 'kind': 'export', 'name': name_of(exports[owner - 1])}
                if item['packageIndex'] is not None: nodes[item['packageIndex']] = {'packageIndex': item['packageIndex'], 'kind': item['kind'], 'name': item['target']}
    depends = document.get('DependsMap')
    if isinstance(depends, list) and len(depends) != len(exports): note('metadata', 'DependsMap', 'length %d differs from Exports %d' % (len(depends), len(exports)))
    metadata = [dict({'name': key}, **shape(document[key])) for key in sorted(document) if key in META_NAMES or 'depend' in key.lower()]
    export_arrays = {str(index): {field: shape(exports[index - 1][field]) for field in DEP_ARRAYS if field in exports[index - 1]} for index in sorted(relevant_exports)}
    return {'taskId': 'SDK-M2-CHARACTER-WIDGET-CONTRACT', 'mode': 'read-only', 'source': source, 'contract': {'pattern': WIDGET_PATTERN, 'expectedWidgets': 6, 'foundWidgets': len(names), 'root': names}, 'dependencies': {'topLevel': metadata, 'exportArrays': export_arrays}, 'widgets': records, 'graph': {'edgeType': 'ObjectProperty with integer Value only', 'nodes': sorted(nodes.values(), key=lambda node: node['packageIndex']), 'edges': edges}, 'issues': issues, 'notes': ['No layouts inferred; malformed and unresolved references keep raw package indexes.', 'Input read only; output opened exclusively.']}
def main(argv):
    parser = argparse.ArgumentParser(description='Read-only widget contract analysis.')
    parser.add_argument('--input', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    try:
        with open(args.input, 'rb') as handle:
            raw = handle.read()
        source = {'name': os.path.basename(args.input), 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
        report = analyse(json.loads(raw.decode('utf-8-sig')), source)
        with open(args.output, 'x', encoding='utf-8', newline='') as handle:
            json.dump(report, handle, indent=2, sort_keys=True)
            handle.write(chr(10))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0
if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))