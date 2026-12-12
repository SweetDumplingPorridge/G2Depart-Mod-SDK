"""Extend proven player action sites with explicit stock donor profiles.

Pure JSON transformation: identity, saves, imports and unrelated behavior stay
intact. Every offset is recovered from the native VM layout, never approximated.
This does not establish skeleton compatibility, skill balance or gameplay PASS.
"""
from copy import deepcopy

from scripts import sdk_character_action_audit as A

C = A.C
GATES = ('K2Node_SwitchEnum_CmpSuccess_76', 'K2Node_SwitchEnum_CmpSuccess_77',
         'K2Node_SwitchEnum_CmpSuccess_54',
         'K2Node_SwitchEnum_CmpSuccess_58', 'K2Node_SwitchEnum_CmpSuccess_26',
         'K2Node_SwitchEnum_CmpSuccess_60', 'K2Node_SwitchEnum_CmpSuccess_61',
         'K2Node_SwitchEnum_CmpSuccess_70', 'K2Node_SwitchEnum_CmpSuccess_71',
         'K2Node_SwitchEnum_CmpSuccess_78', 'K2Node_SwitchEnum_CmpSuccess_7',
         'K2Node_SwitchEnum_CmpSuccess_39', 'K2Node_SwitchEnum_CmpSuccess_80',
         'K2Node_SwitchEnum_CmpSuccess_79', 'K2Node_SwitchEnum_CmpSuccess_59',
         'K2Node_SwitchEnum_CmpSuccess_62', 'K2Node_SwitchEnum_CmpSuccess_72',
         'K2Node_SwitchEnum_CmpSuccess_102')
SELECTORS = ('___byte_Variable_143', '___byte_Variable_127', '___byte_Variable_162',
             '___byte_Variable_152', '___byte_Variable_138', '___byte_Variable_137',
             '___byte_Variable_136')
TEXT_SELECTORS = ('___byte_Variable_198', '___byte_Variable_199', '___byte_Variable_26',
                  '___byte_Variable_25', '___byte_Variable_175', '___byte_Variable_56')
PENDING_ROUTES = ('AnimBPSkeletonCompatibility', 'IntrinsicDonorSkillSaveStateIsolation',
                  'L4:full-action-lifecycle')


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _name(node):
    return node.get('Variable', {}).get('New', {}).get('Path')


def _pairs(graph, label):
    code = graph['ScriptBytecode']
    found = []
    for index, node in enumerate(code):
        if C.type_name(node) != 'EX_LetBool' or _name(node.get('VariableExpression', {})) != [label]:
            continue
        call = node.get('AssignmentExpression', {})
        args = call.get('Parameters', [])
        _require(C.type_name(call) == 'EX_CallMath' and len(args) == 2
                 and _name(args[0]) == ['character_type'] and C.type_name(args[1]) == 'EX_ByteConst',
                 'action comparator donor drift: ' + label)
        jump = code[index + 1]
        _require(C.type_name(jump) == 'EX_JumpIfNot' and _name(jump['BooleanExpression']) == [label],
                 'action comparator jump drift: ' + label)
        found.append((index, args[1]['Value'], node, jump))
    _require(bool(found), 'missing action gate: ' + label)
    return found


def gate_routes(graph, label):
    """Expose exact execution destinations for offline route assertions."""
    return {ordinal: jump['CodeOffset'] for _, ordinal, _, jump in _pairs(graph, label)}


def _selector(graph, variable):
    found = [node for root in graph['ScriptBytecode'] for node in C.walk(root)
             if isinstance(node, dict) and C.type_name(node) == 'EX_SwitchValue'
             and _name(node['IndexTerm']) == [variable]]
    _require(len(found) == 1, 'missing or duplicate action selector: ' + variable)
    return found[0]


def selector_cases(graph, variable):
    return {case['CaseIndexValueTerm']['Value']: case for case in _selector(graph, variable)['Cases']}


def _role_compare(asset, node):
    """Only genuine native byte comparisons of the identity, never its writes."""
    if not isinstance(node, dict) or C.type_name(node) != 'EX_CallMath':
        return False
    index = node.get('StackNode', 0)
    args = node.get('Parameters', [])
    return (index < 0 and asset['Imports'][-index - 1]['ObjectName'] in
            ('EqualEqual_ByteByte', 'NotEqual_ByteByte') and len(args) == 2
            and _name(args[0]) == ['character_type'] and C.type_name(args[1]) == 'EX_ByteConst'
            and type(args[1].get('Value')) is int and 0 <= args[1]['Value'] <= 5)


def _sites(asset, graph):
    """Discover role branches and selectors from their actual input provenance.

    Equalities outside generated enum chains include jump-release and donor
    special-action resets. Only comparison operands are normalized; the stored
    character identity and save/event arguments keep the independent ID.
    """
    labels, aliases = [], set()
    for node in graph['ScriptBytecode']:
        kind = C.type_name(node)
        if kind == 'EX_LetBool' and _role_compare(asset, node.get('AssignmentExpression')):
            label = _name(node.get('VariableExpression'))
            if label and label[0].startswith('K2Node_SwitchEnum_CmpSuccess') and label[0] not in labels:
                labels.append(label[0])
        if kind in ('EX_Let', 'EX_LetBool'):
            source = node.get('Expression', node.get('AssignmentExpression', {}))
            target = _name(node.get('Variable', node.get('VariableExpression', {})))
            if _name(source) == ['character_type'] and target:
                aliases.add(target[0])
    selectors = []
    for root in graph['ScriptBytecode']:
        for node in C.walk(root):
            if not isinstance(node, dict) or C.type_name(node) != 'EX_SwitchValue':
                continue
            source = _name(node['IndexTerm'])
            if source and (source == ['character_type'] or source[0] in aliases):
                selectors.append((source[0], node))
    return labels, selectors


def _profile_operand(original, profiles):
    def op(kind, **fields):
        return {'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.' + kind + ', UAssetAPI', **fields}
    # UE serializes the no-companion selection as the trailing enum MAX.
    # EX_SwitchValue warns on a miss even when DefaultTerm preserves the byte.
    mapping = {**{i: i for i in range(6)}, **profiles}
    sentinel = max(mapping) + 1
    mapping[sentinel] = sentinel
    return op('EX_SwitchValue', IndexTerm=deepcopy(original), EndGotoOffset=0,
              Cases=[{'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.FKismetSwitchCase, UAssetAPI',
                      'CaseIndexValueTerm': op('EX_ByteConst', Value=ordinal), 'NextOffset': 0,
                      'CaseTerm': op('EX_ByteConst', Value=donor)}
                     for ordinal, donor in sorted(mapping.items())],
              DefaultTerm=deepcopy(original))


def extend_character_actions(player, profiles, *, labels=None):
    """Return a cloned player; profiles map new ordinals 6..254 to donors 0..5."""
    _require(isinstance(profiles, dict) and all(type(k) is int and 6 <= k <= 254
             and type(v) is int and 0 <= v <= 5 for k, v in profiles.items()), 'invalid action profiles')
    _require(labels is None or isinstance(labels, dict) and set(labels) == set(profiles)
             and all(isinstance(v, str) and v.strip() for v in labels.values()), 'invalid action labels')
    source_audit = A.audit_player_asset(player)
    _require(source_audit['exact'], 'source Player VM layout is not exact')
    result = deepcopy(player)
    if not profiles:
        return result
    graph = next(e for e in result['Exports'] if e.get('ObjectName') == A.FUNCTION)
    original_roots = list(graph['ScriptBytecode'])
    old_nodes = {}
    for root, offset in zip(original_roots, source_audit['offsets']):
        for start, node in A._walk(root, offset):
            old_nodes[id(node)] = (start, A.expression_size(node))
    insertions = {}
    gate_labels, selectors = _sites(result, graph)
    _require(set(GATES) <= set(gate_labels), 'required standard action routes are absent')
    for label in gate_labels:
        pairs = _pairs(graph, label)
        values = [item[1] for item in pairs]
        _require(values == sorted(set(values)) and all(0 <= v <= 5 for v in values),
                 'action gate already extended or drifted: ' + label)
        _require([item[0] for item in pairs] == list(range(pairs[0][0], pairs[-1][0] + 1, 2)),
                 'non-contiguous action comparator chain: ' + label)
        position = pairs[-1][0] + 2
        _require(C.type_name(original_roots[position]) == 'EX_PopExecutionFlow', 'action default is not pop')
        extension = []
        for ordinal, donor in sorted(profiles.items()):
            matched = [pair for pair in pairs if pair[1] == donor]
            if not matched:
                continue  # Preserve the original donor's default behavior.
            _, _, comparison, jump = matched[0]
            comparison, jump = deepcopy(comparison), deepcopy(jump)
            comparison['AssignmentExpression']['Parameters'][1]['Value'] = ordinal
            extension.extend((comparison, jump))
        insertions[position] = extension
    _require({s for s, _ in selectors} >= set(TEXT_SELECTORS), 'standard character text routes absent')
    for variable, selector in selectors:
        cases = {case['CaseIndexValueTerm']['Value']: case for case in selector['Cases']}
        _require(list(cases) == list(range(6)), 'action selector already extended or drifted: ' + variable)
        for ordinal, donor in sorted(profiles.items()):
            case = deepcopy(cases[donor])
            case['CaseIndexValueTerm']['Value'] = ordinal
            if labels is not None and variable in TEXT_SELECTORS:
                from scripts.sdk_cooked_character_menu_identity import _text
                _require(C.type_name(case['CaseTerm']) == 'EX_LocalVariable', 'character label template drift')
                case['CaseTerm'] = _text(labels[ordinal])
            selector['Cases'].append(case)
    # A character's conditional-only branches (e.g. jump release for Aya/Nue/
    # Yuuka) must inherit its profile as well. Exclude enum gate comparisons:
    # their independent-ID cases were appended above, retaining native routes.
    for root in original_roots:
        root_label = _name(root.get('VariableExpression', {})) if C.type_name(root) == 'EX_LetBool' else None
        if root_label and root_label[0] in gate_labels:
            continue
        for node in C.walk(root):
            if isinstance(node, dict) and _role_compare(result, node):
                node['Parameters'][0] = _profile_operand(node['Parameters'][0], profiles)
    expanded = []
    for index, root in enumerate(original_roots):
        expanded.extend(insertions.get(index, []))
        expanded.append(root)
    graph['ScriptBytecode'] = expanded
    offset, placed = 0, []
    for root in expanded:
        placed.extend(A._walk(root, offset))
        offset += A.expression_size(root)
    graph['ScriptBytecodeSize'] = offset
    # Original expression starts and ends define every old relocation anchor.
    ends, starts = {}, {}
    for start, node in placed:
        old = old_nodes.get(id(node))
        if old is not None:
            old_start, old_size = old
            ends[old_start + old_size] = start + A.expression_size(node)
            starts[old_start] = start
    relocation = {**ends, **starts}
    def moved(target):
        _require(target in relocation, 'unmapped original VM destination: ' + str(target))
        return relocation[target]
    for start, node in placed:
        for field in ('CodeOffset', 'PushingAddress'):
            if field in node:
                node[field] = moved(node[field])
        kind = C.type_name(node)
        if kind == 'EX_SkipOffsetConst' and node['Value'] != -1:
            node['Value'] = moved(node['Value'])
        if kind == 'EX_Context':
            node['Offset'] = A.expression_size(node['ContextExpression'])
        if kind == 'EX_SwitchValue':
            node['EndGotoOffset'] = start + A.expression_size(node)
            cursor = start + 7 + A.expression_size(node['IndexTerm'])
            for case in node['Cases']:
                cursor += A.expression_size(case['CaseIndexValueTerm']) + 4 + A.expression_size(case['CaseTerm'])
                case['NextOffset'] = cursor
    graph_index = result['Exports'].index(graph) + 1
    for export in result['Exports']:
        if export is graph:
            continue
        for root in export.get('ScriptBytecode') or []:
            for child in C.walk(root):
                if not isinstance(child, dict):
                    continue
                kind = C.type_name(child)
                direct = kind in ('EX_LocalFinalFunction', 'EX_FinalFunction') and child.get('StackNode') == graph_index
                virtual = kind in ('EX_LocalVirtualFunction', 'EX_VirtualFunction') and child.get('VirtualFunctionName') == A.FUNCTION
                if direct or virtual:
                    entry = child['Parameters'][0]
                    _require(C.type_name(entry) == 'EX_IntConst', 'dynamic external graph entrypoint')
                    entry['Value'] = moved(entry['Value'])
    final_audit = A.audit_player_asset(result)
    _require(final_audit['exact'], 'extended Player failed exact VM transfer verification: ' + str(final_audit['unresolved'][:3]))
    return result
