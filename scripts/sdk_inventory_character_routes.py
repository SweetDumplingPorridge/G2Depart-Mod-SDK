"""Enumerate direct character discriminators without an allowlist of labels.

Nearest graph entry names are context hints, never a recovered call graph.
This read-only inventory deliberately reports rather than mutates save/model
identity consumers. The action adapter must classify proven stock profiles.
"""
import argparse
import json
from pathlib import Path
from scripts import sdk_character_action_audit as A
from scripts import r71_ammo_shoot_bytecode as D


def name(node):
    return node.get('Variable', {}).get('New', {}).get('Path') if isinstance(node, dict) else None


def inventory(asset):
    functions = []
    entries_by_graph = {}
    for export in asset['Exports']:
        for node in export.get('ScriptBytecode', []) or []:
            if A.C.type_name(node) == 'EX_LocalFinalFunction':
                ps = node.get('Parameters', [])
                if ps and A.C.type_name(ps[0]) == 'EX_IntConst':
                    entries_by_graph.setdefault(node['StackNode'], {}).setdefault(
                        ps[0]['Value'], []).append(export['ObjectName'])
    for export_index, graph in enumerate(asset['Exports'], 1):
        code = graph.get('ScriptBytecode')
        if not code:
            continue
        if not any(isinstance(term, dict) and name(term) == ['character_type']
                   for node in code for term in A.C.walk(node)):
            continue
        offs = [0]
        try:
            for node in code:
                offs.append(offs[-1] + A.expression_size(node))
        except Exception as exc:
            functions.append(dict(function=graph['ObjectName'], measurementError=str(exc),
                                  gates=[], selectors=[], direct=[]))
            continue
        byoff = {v: i for i, v in enumerate(offs[:-1])}
        entries = entries_by_graph.get(export_index, {})
        entrysort = sorted(entries)

        def event(index):
            keys = [v for v in entrysort if v <= offs[index]]
            return entries[keys[-1]] if keys else []

        gates, aliases, selectors, direct = {}, {}, [], []
        for index, node in enumerate(code):
            kind = A.C.type_name(node)
            if kind == 'EX_LetBool':
                call = node.get('AssignmentExpression', {})
                args = call.get('Parameters', [])
                if (A.C.type_name(call) == 'EX_CallMath' and len(args) == 2
                        and name(args[0]) == ['character_type'] and A.C.type_name(args[1]) == 'EX_ByteConst'):
                    target = name(node['VariableExpression'])
                    gates.setdefault(target[0], []).append(dict(ast=index, address=offs[index],
                        value=args[1]['Value'], target=code[index + 1].get('CodeOffset')))
            if kind in ('EX_Let', 'EX_LetBool'):
                source = node.get('Expression', node.get('AssignmentExpression', {}))
                target = node.get('Variable', node.get('VariableExpression', {}))
                target_name = name(target)
                if name(source) == ['character_type'] and target_name:
                    aliases[target_name[0]] = dict(ast=index, address=offs[index])
            if any(isinstance(term, dict) and name(term) == ['character_type'] for term in A.C.walk(node)):
                direct.append(dict(ast=index, address=offs[index], text=D.render(asset, node), eventHint=event(index)))
        for index, node in enumerate(code):
            for term in A.C.walk(node):
                if isinstance(term, dict) and A.C.type_name(term) == 'EX_SwitchValue':
                    ns = name(term['IndexTerm'])
                    if ns and (ns[0] in aliases or ns == ['character_type']):
                        selectors.append(dict(selector=ns[0], ast=index, address=offs[index],
                            cases=[c['CaseIndexValueTerm'].get('Value') for c in term['Cases']],
                            eventHint=event(index), text=D.render(asset, node), alias=aliases.get(ns[0])))
        out = []
        for label, items in gates.items():
            targets = sorted(set(x['target'] for x in items if x['target'] is not None))
            out.append(dict(label=label, ast=items[0]['ast'], address=items[0]['address'],
                cases=[x['value'] for x in items], contiguous=[x['ast'] for x in items] == list(
                    range(items[0]['ast'], items[-1]['ast'] + 1, 2)),
                eventHint=event(items[0]['ast']), routes=items,
                defaultKind=A.C.type_name(code[items[-1]['ast'] + 2]) if items[-1]['ast'] + 2 < len(code) else None,
                targets=[dict(address=t, ast=byoff[t], text='; '.join(D.render(asset, z)
                    for z in code[byoff[t]:byoff[t] + 4])) for t in targets if t in byoff]))
        if direct or selectors:
            functions.append(dict(function=graph['ObjectName'], size=offs[-1], declaredSize=graph['ScriptBytecodeSize'],
                                  gates=out, selectors=selectors, direct=direct))
    return dict(scope='READONLY_DISCRIMINATOR_INVENTORY_NOT_CALLGRAPH', functions=functions)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('asset')
    args.add_argument('--output', required=True)
    ns = args.parse_args()
    result = inventory(json.loads(Path(ns.asset).read_bytes()))
    Path(ns.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(functions=len(result['functions']), gates=sum(len(f['gates']) for f in result['functions']),
                         selectors=sum(len(f['selectors']) for f in result['functions']))))
