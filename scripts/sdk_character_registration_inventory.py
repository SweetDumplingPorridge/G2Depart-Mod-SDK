"""Inventory typed role switches and native save dispatches without editing assets."""
from collections import defaultdict
import json
from scripts import r7_heavy_dualammo_common as C

def path(node):
    return node.get('Variable', {}).get('New', {}).get('Path', [])

def inventory(asset):
    result = []
    for fn in asset.get('Exports', []):
        code = fn.get('ScriptBytecode') or []
        if not code:
            continue
        fields = {p['Name']: p for p in fn.get('LoadedProperties', [])}
        sources = defaultdict(set)
        for name, prop in fields.items():
            enum = prop.get('Enum', 0)
            if isinstance(enum, int) and enum < 0 and 'character_type' in asset['Imports'][-enum-1]['ObjectName']:
                sources[name].add('typed-character-enum')
        def refs(value):
            found = set()
            kind = C.type_name(value)
            if kind == 'EX_Context':
                return refs(value['ContextExpression'])
            if kind == 'EX_PrimitiveCast':
                return refs(value.get('Target') or value.get('TargetExpression') or {})
            if kind not in ('EX_LocalVariable', 'EX_InstanceVariable', 'EX_LocalOutVariable'):
                return found
            for name in path(value):
                if name in ('character_type', 'GG_AI_friend_type', 'character_current',
                            'character_type_target', 'character_type_check'):
                    found.add(name)
                found.update(sources[name])
            return found
        assignments = []
        for index, root in enumerate(code):
            for node in C.walk(root):
                if not isinstance(node, dict):
                    continue
                kind = C.type_name(node)
                if kind in ('EX_Let', 'EX_LetBool', 'EX_LetObj'):
                    lhs = node.get('Variable') or node.get('VariableExpression') or {}
                    rhs = node.get('Expression') or node.get('AssignmentExpression') or {}
                    if path(lhs):
                        assignments.append((path(lhs)[0], rhs))
        for _ in range(8):
            changed = False
            for name, rhs in assignments:
                before = len(sources[name]); sources[name].update(refs(rhs))
                changed |= before != len(sources[name])
            if not changed:
                break
        for index, root in enumerate(code):
            for node in C.walk(root):
                if not isinstance(node, dict) or C.type_name(node) != 'EX_SwitchValue':
                    continue
                keys = [c['CaseIndexValueTerm'].get('Value') for c in node['Cases']]
                evidence = sorted(refs(node['IndexTerm']))
                result.append(dict(function=fn['ObjectName'], rootIndex=index,
                                   selector=path(node['IndexTerm']), cases=keys,
                                   roleEvidence=evidence,
                                   classOfTerms=sorted(set(C.type_name(c['CaseTerm']) for c in node['Cases']))))
    return result

if __name__ == '__main__':
    import argparse
    from pathlib import Path
    p = argparse.ArgumentParser(); p.add_argument('input'); p.add_argument('output')
    args = p.parse_args()
    data = inventory(json.loads(Path(args.input).read_bytes()))
    Path(args.output).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(dict(switches=len(data), provenRoleSwitches=sum(bool(x['roleEvidence']) for x in data),
                          missing6or7=sum(bool(x['roleEvidence']) and not {6,7} <= set(x['cases']) for x in data))))
