"""Exact UE4.27 graph relocation for trusted cooked transformations."""
from scripts import sdk_character_action_audit as A

C = A.C


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _graph(asset, function):
    matches = [(i, e) for i, e in enumerate(asset['Exports'], 1) if e['ObjectName'] == function]
    _require(len(matches) == 1, 'expected one graph: ' + function)
    return matches[0]


def _entry_call(node, graph_index, function):
    # Only generated Ubergraphs take the special VM-entry integer. Ordinary
    # functions have real signature arguments, not graph-offset parameters.
    if not function.startswith('ExecuteUbergraph_'):
        return False
    kind = C.type_name(node)
    return (kind in ('EX_LocalFinalFunction', 'EX_FinalFunction') and node.get('StackNode') == graph_index
            or kind in ('EX_LocalVirtualFunction', 'EX_VirtualFunction')
            and node.get('VirtualFunctionName') == function)


def audit_graph(asset, function):
    graph_index, graph = _graph(asset, function)
    code = graph['ScriptBytecode']
    offsets = [0]
    for node in code:
        offsets.append(offsets[-1] + A.expression_size(node))
    boundaries = set(offsets[:-1])
    errors = []
    counts = dict(branches=0, contexts=0, switches=0, latent=0, entrypoints=0)
    for offset, root in zip(offsets, code):
        for start, node in A._walk(root, offset):
            kind = C.type_name(node)
            for field in ('CodeOffset', 'PushingAddress'):
                if field in node:
                    counts['branches'] += 1
                    if node[field] not in boundaries:
                        errors.append(dict(kind=field, source=start, target=node[field]))
            if kind == 'EX_Context':
                counts['contexts'] += 1
                if node['Offset'] != A.expression_size(node['ContextExpression']):
                    errors.append(dict(kind='context', source=start))
            if kind == 'EX_SwitchValue':
                counts['switches'] += 1
                if node['EndGotoOffset'] != start + A.expression_size(node):
                    errors.append(dict(kind='switchEnd', source=start))
                cursor = start + 7 + A.expression_size(node['IndexTerm'])
                for case in node['Cases']:
                    cursor += A.expression_size(case['CaseIndexValueTerm']) + 4 + A.expression_size(case['CaseTerm'])
                    if case['NextOffset'] != cursor:
                        errors.append(dict(kind='switchNext', source=start))
            if kind == 'EX_SkipOffsetConst':
                counts['latent'] += 1
                if node['Value'] != -1 and node['Value'] not in boundaries:
                    errors.append(dict(kind='latent', source=start, target=node['Value']))
    for export in asset['Exports']:
        if export is graph:
            continue
        for root in export.get('ScriptBytecode', []) or []:
            for node in C.walk(root):
                if isinstance(node, dict) and _entry_call(node, graph_index, function):
                    counts['entrypoints'] += 1
                    params = node.get('Parameters', [])
                    target = params[0].get('Value') if params and C.type_name(params[0]) == 'EX_IntConst' else None
                    if target not in boundaries:
                        errors.append(dict(kind='entrypoint', function=export['ObjectName'], target=target))
    if graph['ScriptBytecodeSize'] != offsets[-1]:
        errors.append(dict(kind='size', declared=graph['ScriptBytecodeSize'], measured=offsets[-1]))
    return dict(function=function, exact=not errors, size=offsets[-1], counts=counts, errors=errors)


def capture_graph(asset, function):
    audit = audit_graph(asset, function)
    _require(audit['exact'], 'source graph is not exact: ' + str(audit['errors'][:3]))
    _, graph = _graph(asset, function)
    old = {}
    offset = 0
    for root in graph['ScriptBytecode']:
        for start, node in A._walk(root, offset):
            old[id(node)] = (start, A.expression_size(node))
        offset += A.expression_size(root)
    return old


def relocate_graph(asset, function, old):
    graph_index, graph = _graph(asset, function)
    placed, offset = [], 0
    for root in graph['ScriptBytecode']:
        placed.extend(A._walk(root, offset))
        offset += A.expression_size(root)
    graph['ScriptBytecodeSize'] = offset
    graph['ScriptBytecodeRaw'] = None
    starts, ends = {}, {}
    for start, node in placed:
        if id(node) in old:
            old_start, old_size = old[id(node)]
            starts[old_start] = start
            ends[old_start + old_size] = start + A.expression_size(node)
    anchors = {**ends, **starts}

    def moved(target):
        _require(target in anchors, 'unmapped graph transfer: ' + str(target))
        return anchors[target]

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
    for export in asset['Exports']:
        if export is graph:
            continue
        for root in export.get('ScriptBytecode', []) or []:
            for node in C.walk(root):
                if isinstance(node, dict) and _entry_call(node, graph_index, function):
                    param = node['Parameters'][0]
                    _require(C.type_name(param) == 'EX_IntConst', 'dynamic external graph entrypoint')
                    param['Value'] = moved(param['Value'])
    result = audit_graph(asset, function)
    _require(result['exact'], 'relocated graph is not exact: ' + str(result['errors'][:3]))
    return result
