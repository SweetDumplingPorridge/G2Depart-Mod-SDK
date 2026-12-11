"""Extend both directions of the backpack, abilities, and talent role selectors."""
import copy
import hashlib
import json

import r71_ammo_shoot_bytecode as D
import r7_heavy_dualammo_common as VM
from r7_merged_cooked_common import function_export, named_export, switches_in

BACKPACK = 'UI_layer_1_backpack'
STATE = 'UI_layer_2_state'
CHILD = 'UI_child_L1_layer_char_slot'
TALENT = 'UI_child_L4_main'
CONFIGURATION = 'UI_layer_5_team'
GRAPH_HASHES = {
    STATE: '588b66dce5e255f447cfbeca2e192d331c192e34935dbb6de2ccc541693c275e',
    CHILD: '9390f2a047da9f07144ee0686dcea0a9cfa86a40878fd940e62906bbd96c214f',
    TALENT: '7ea453fc7504f9e46c4360d140f70a00d499ce34e62af44f472c66f8d358f7f2',
    CONFIGURATION: '47d8c018600d4ba1509c53e40561495881c52841eedec0a98c95459f2301f621',
}
CONFIGURATION_NAMES = (36, 118, 183, 253, 318, 379, 450, 516, 587, 665)
CONFIGURATION_PORTRAITS = (47, 129, 194, 264, 329, 391, 462, 528, 599, 676)
CONFIGURATION_1054_HASH = 'a9500dc037e48ca0b6c98f6a32414d306faa076c431aac965b3b7f02d4b3b8c6'


def _literal(kind, value):
    return {'$type': f'UAssetAPI.Kismet.Bytecode.Expressions.{kind}, UAssetAPI', 'Value': value}


def _text(label):
    return _literal('EX_TextConst', {
        '$type': 'UAssetAPI.Kismet.Bytecode.FScriptText, UAssetAPI',
        'TextLiteralType': 'InvariantText',
        'InvariantLiteralString': _literal('EX_UnicodeStringConst', label),
        'LocalizedSource': None,
        'LocalizedKey': None,
        'LocalizedNamespace': None,
        'LiteralString': None,
        'StringTableAsset': None,
        'StringTableId': None,
        'StringTableKey': None,
    })


def _append_switch(asset, fn, index, values, *, entry_calls=()):
    node = fn['ScriptBytecode'][index]
    switches = list(switches_in(node))
    if len(switches) != 1:
        raise ValueError(f'{fn["ObjectName"]}:{index}: expected one switch')
    switch = switches[0]
    cases = switch['Cases']
    if [c['CaseIndexValueTerm']['Value'] for c in cases] != list(range(6)):
        raise ValueError('expected six stock switch keys')
    start = cases[-1]['NextOffset']
    if start + VM.vm_size(switch['DefaultTerm'], asset, native_text=True) != switch['EndGotoOffset']:
        raise ValueError('stock switch default width mismatch')
    new_cases = []
    end = start
    for key, term in values:
        case = copy.deepcopy(cases[0])
        case['CaseIndexValueTerm']['Value'] = key
        case['CaseTerm'] = term
        end += 4 + sum(VM.vm_size(case[k], asset, native_text=True)
                       for k in ('CaseIndexValueTerm', 'CaseTerm'))
        case['NextOffset'] = end
        new_cases.append(case)
    growth = end - start
    _relocate(fn, start, growth, entry_calls)
    for item in VM.walk(node):
        if D.type_name(item) == 'EX_Context' and any(
            member is switch for member in VM.walk(item['ContextExpression'])
        ):
            item['Offset'] += growth
    cases[-1]['NextOffset'] = start
    cases.extend(new_cases)


def _require_pinned_graph(fn, *digests):
    raw = json.dumps(fn['ScriptBytecode'], sort_keys=True, ensure_ascii=True,
                     separators=(',', ':')).encode()
    if hashlib.sha256(raw).hexdigest() not in digests:
        raise ValueError(f'{fn["ObjectName"]}: unverified stock bytecode')


def _relocate(fn, start, growth, entry_calls):
    D.relocate(fn, start, growth)
    for entry in entry_calls:
        if entry['Value'] >= start:
            entry['Value'] += growth
    for item in VM.walk(fn['ScriptBytecode']):
        if D.type_name(item) == 'EX_SkipOffsetConst' and item['Value'] >= start:
            item['Value'] += growth


def _graph_entry_calls(asset, graph):
    index = next(i for i, item in enumerate(asset['Exports'], 1) if item is graph)
    calls = []
    for export in asset['Exports']:
        for node in VM.walk(export.get('ScriptBytecode') or []):
            if D.type_name(node) in ('EX_LocalFinalFunction', 'EX_FinalFunction') and node['StackNode'] == index:
                arguments = node['Parameters']
                if len(arguments) != 1 or D.type_name(arguments[0]) != 'EX_IntConst':
                    raise ValueError('unrecognized event graph entry')
                calls.append(arguments[0])
    if not calls:
        raise ValueError('event graph has no entry calls')
    return calls


def _graph(asset, name, edits):
    graph = function_export(asset, 'ExecuteUbergraph_' + name)
    _require_pinned_graph(graph, GRAPH_HASHES[name])
    calls = _graph_entry_calls(asset, graph)
    # Switch cases encode their absolute VM addresses. Descending edits keep
    # those original anchors usable without fitting unrelated VM instructions.
    for index, values in sorted(edits.items(), reverse=True):
        _append_switch(asset, graph, index, values, entry_calls=calls)


def _role_label_locals(asset, fn, donor, labels):
    donor_name = donor['Value']['New']['Path'][0]
    field = next(p for p in fn['LoadedProperties'] if p['Name'] == donor_name)
    if field['SerializedType'] != 'TextProperty':
        raise ValueError('expected a text local')
    assignments, cases = [], []
    for key, label in labels.items():
        local_name = f'G2SDK_RoleLabel_{key:03d}'
        if any(p['Name'] == local_name for p in fn['LoadedProperties']):
            raise ValueError(f'repeated role local {local_name}')
        prop = copy.deepcopy(field)
        prop['Name'] = local_name
        fn['LoadedProperties'].append(prop)
        if local_name not in asset['NameMap']:
            asset['NameMap'].append(local_name)
        op = copy.deepcopy(donor)
        op['Value']['New']['Path'] = [local_name]
        op['Variable']['Variable']['New']['Path'] = [local_name]
        op['Expression'] = _text(label)
        assignments.append(op)
        cases.append((key, copy.deepcopy(op['Variable'])))
    return assignments, cases


def _name_switches(asset, name, indices, labels):
    fn = function_export(asset, name)
    initial = D.decode(asset, fn, native_text=True)['nodes']
    code = fn['ScriptBytecode']
    donor_index = next(node['index'] for node in initial
                       if D.type_name(code[node['index']].get('Expression')) == 'EX_TextConst')
    assignments, cases = _role_label_locals(asset, fn, code[donor_index], labels)
    # Native const-ref consumers use MostRecentPropertyAddress. A literal
    # case leaves the switch index address there. Return an actual text local.
    for index in sorted(indices, reverse=True):
        _append_switch(asset, fn, index, cases)
    insertion = initial[donor_index]['address']
    if any(node.get(field) == insertion for node in code
           for field in ('CodeOffset', 'PushingAddress')):
        raise ValueError('text donor is an existing jump target')
    D.relocate(fn, insertion, sum(VM.vm_size(op, asset, native_text=True)
                                  for op in assignments))
    code[donor_index:donor_index] = assignments
    D.decode(asset, fn, native_text=True)


def _set_text_names(asset, fn, indices, labels, entry_calls=()):
    code = fn['ScriptBytecode']
    donor = code[indices[0] - 2]
    if D.type_name(donor.get('Expression')) != 'EX_TextConst':
        raise ValueError('expected SetText local initializer')
    assignments, cases = _role_label_locals(asset, fn, donor, labels)
    width = sum(VM.vm_size(op, asset, native_text=True) for op in assignments)
    for index in reversed(indices):
        node = code[index]
        call = node['ContextExpression']
        switch, = switches_in(node)
        if (D.type_name(node) != 'EX_Context' or call['VirtualFunctionName'] != 'SetText'
                or call['Parameters'] != [switch]
                or node['Offset'] != VM.vm_size(call, asset, native_text=True)):
            raise ValueError('unexpected SetText switch layout')
        # EndGoto is immediately before the one-byte end-of-parameters opcode.
        start = switch['EndGotoOffset'] + 1 - VM.vm_size(node, asset, native_text=True)
        _append_switch(asset, fn, index, copy.deepcopy(cases), entry_calls=entry_calls)
        # An incoming jump to SetText now enters the local initializers first.
        _relocate(fn, start + 1, width, entry_calls)
        code[index:index] = copy.deepcopy(assignments)


def _append_names(asset, name, labels):
    cdo = named_export(asset, f'Default__{name}_C')
    pairs = next(item['Value'] for item in cdo['Data'] if item['Name'] == 'character_list_state')
    if [key['Value'] for key, _ in pairs] != list(range(6)):
        raise ValueError('expected six stock option map keys')
    existing = {text['CultureInvariantString'].casefold() for _, text in pairs}
    if existing.intersection(label.casefold() for label in labels.values()):
        raise ValueError('display names must be unique across stock and new options')
    for index, label in enumerate(labels.values(), 6):
        key, text = copy.deepcopy(pairs[0])
        key['Value'] = index
        text.update(CultureInvariantString=label, Namespace='G2ModSDK',
                    Value=f'RoleOption.{index}')
        pairs.append([key, text])


def _role_mappings(labels):
    if any(type(key) is not int or not 6 <= key <= 254 for key in labels):
        raise ValueError('role ordinal outside 6..254')
    if any(not isinstance(label, str) or not label.strip() or '\0' in label for label in labels.values()):
        raise ValueError('invalid role label')
    if len({label.casefold() for label in labels.values()}) != len(labels):
        raise ValueError('role labels must be unique')
    labels = dict(sorted(labels.items()))
    reverse = [(i, _literal('EX_ByteConst', role)) for i, role in enumerate(labels, 6)]
    forward = [(role, _literal('EX_IntConst', i)) for i, role in enumerate(labels, 6)]
    return labels, forward, reverse


def extend_character_menu_identity(backpack, state, child, labels):
    labels, forward, reverse = _role_mappings(labels)
    backpack, state, child = copy.deepcopy((backpack, state, child))
    if not labels:
        return backpack, state, child
    for asset, ordinal_index in ((backpack, 43), (state, 42)):
        fn = function_export(asset, 'EQ_load_character_list')
        _append_switch(asset, fn, ordinal_index, forward)
        _name_switches(asset, 'EQ_load_character_list', (ordinal_index-22, ordinal_index-12), labels)
    header = function_export(backpack, 'update_UI_value')
    _require_pinned_graph(header, 'ef87a18609da52923a0a000351e093e1e47d87e7f455d3c63f66f47ae7f7c187')
    _set_text_names(backpack, header, (87,), labels)
    _name_switches(state, 'update_LV_EXP_name', (36,), labels)
    _append_names(state, STATE, labels)
    _append_names(child, CHILD, labels)
    _graph(state, STATE, {227: reverse, 496: forward, 506: forward})
    _graph(child, CHILD, {9: reverse, 79: reverse, 105: forward, 115: forward})
    return backpack, state, child


def extend_talent_menu_identity(talent, labels):
    labels, forward, reverse = _role_mappings(labels)
    talent = copy.deepcopy(talent)
    if labels:
        fn = function_export(talent, 'EQ_load_character_list')
        _append_switch(talent, fn, 42, forward)
        _name_switches(talent, 'EQ_load_character_list', (20, 30), labels)
        _append_names(talent, TALENT, labels)
        _graph(talent, TALENT, {64: reverse, 176: forward, 186: forward})
    return talent


def extend_configuration_identity(configuration, labels, portrait_imports=None):
    labels, _, _ = _role_mappings(labels)
    configuration = copy.deepcopy(configuration)
    if not labels:
        return configuration
    graph = function_export(configuration, 'ExecuteUbergraph_' + CONFIGURATION)
    _require_pinned_graph(graph, GRAPH_HASHES[CONFIGURATION], CONFIGURATION_1054_HASH)
    calls = _graph_entry_calls(configuration, graph)
    if portrait_imports is not None:
        imports = configuration['Imports']
        if (set(portrait_imports) != set(labels) or any(
                type(i) is not int or not -len(imports) <= i < 0
                or imports[-i - 1]['ClassName'] != 'Texture2D'
                for i in portrait_imports.values())):
            raise ValueError('configuration requires one Texture2D import per role')
        for index in reversed(CONFIGURATION_PORTRAITS):
            cases = [(role, _literal('EX_ObjectConst', portrait_imports[role])) for role in labels]
            _append_switch(configuration, graph, index, cases, entry_calls=calls)
    _set_text_names(configuration, graph, CONFIGURATION_NAMES, labels, calls)
    return configuration
