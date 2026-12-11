"""Read-only UE4.27 Win64 Player VM layout; no fitted offsets or asset writes.

The three corrections below follow CoreUObject/Public/UObject/
ScriptSerialization.h: StructConst has an additional int32 serialized size;
modern SetArray has no element-count int32; PrimitiveCast has one uint8 cast.
Pointers in the VM are 8 bytes and FScriptName is 12 bytes. This measures VM
offsets, not serialized package offsets. Unsupported expressions fail closed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r7_heavy_dualammo_common as C

FUNCTION = 'ExecuteUbergraph_Player_BP_Child'
CORRECTIONS = {'EX_StructConst': 4, 'EX_SetArray': -4, 'EX_PrimitiveCast': -1}


def _correction(node):
    if isinstance(node, dict):
        return CORRECTIONS.get(C.type_name(node), 0) + sum(_correction(x) for x in node.values())
    if isinstance(node, list):
        return sum(_correction(x) for x in node)
    return 0


def expression_size(node):
    """Exact UE4.27 Win64 width for supported JSON expression trees."""
    return C.vm_size(node, native_text=True) + _correction(node)


def _children(node):
    """Yield direct VM children with offsets relative to their parent opcode."""
    kind = C.type_name(node)
    offset = 1
    fields = []
    if kind in ('EX_CallMath', 'EX_FinalFunction', 'EX_LocalFinalFunction'):
        offset, fields = 9, node.get('Parameters', [])
    elif kind in ('EX_LocalVirtualFunction', 'EX_VirtualFunction'):
        offset, fields = 13, node.get('Parameters', [])
    elif kind in ('EX_LetBool', 'EX_LetObj'):
        fields = [node['VariableExpression'], node['AssignmentExpression']]
    elif kind == 'EX_Let':
        offset, fields = 9, [node['Variable'], node['Expression']]
    elif kind == 'EX_LetValueOnPersistentFrame':
        offset, fields = 9, [node['AssignmentExpression']]
    elif kind == 'EX_Context':
        obj = node['ObjectExpression']
        yield 1, obj
        yield 1 + expression_size(obj) + 12, node['ContextExpression']
        return
    elif kind in ('EX_DynamicCast', 'EX_ObjToInterfaceCast', 'EX_MetaCast'):
        offset, fields = 9, [node['Target']]
    elif kind == 'EX_StructMemberContext':
        offset, fields = 9, [node['StructExpression']]
    elif kind == 'EX_SetArray':
        fields = [node['AssigningProperty'], *node.get('Elements', [])]
    elif kind == 'EX_SetMap':
        target = node['MapProperty']
        yield 1, target
        cursor = 5 + expression_size(target)
        for child in node.get('Elements', []):
            yield cursor, child
            cursor += expression_size(child)
        return
    elif kind == 'EX_JumpIfNot':
        offset, fields = 5, [node['BooleanExpression']]
    elif kind == 'EX_PopExecutionFlowIfNot':
        fields = [node['BooleanExpression']]
    elif kind == 'EX_StructConst':
        offset, fields = 13, node.get('Value', [])
    elif kind == 'EX_SwitchValue':
        offset = 7
        child = node['IndexTerm']
        yield offset, child
        offset += expression_size(child)
        for case in node['Cases']:
            child = case['CaseIndexValueTerm']
            yield offset, child
            offset += expression_size(child) + 4
            child = case['CaseTerm']
            yield offset, child
            offset += expression_size(child)
        yield offset, node['DefaultTerm']
        return
    elif kind == 'EX_TextConst':
        keys = {'Empty': (), 'LocalizedText': ('LocalizedSource', 'LocalizedKey', 'LocalizedNamespace'),
                'InvariantText': ('InvariantLiteralString',), 'LiteralString': ('LiteralString',)}
        value = node['Value']
        offset, fields = 2, [value[key] for key in keys[value['TextLiteralType']]]
    elif kind == 'EX_Return':
        fields = [node['ReturnExpression']]
    elif kind == 'EX_BindDelegate':
        offset, fields = 13, [node['Delegate'], node['ObjectTerm']]
    elif kind == 'EX_AddMulticastDelegate':
        fields = [node['Delegate'], node['DelegateToAdd']]
    elif kind == 'EX_ComputedJump':
        fields = [node['CodeOffsetExpression']]
    elif kind == 'EX_PrimitiveCast':
        offset, fields = 2, [node['Target']]
    elif kind == 'EX_InterfaceContext':
        fields = [node['InterfaceValue']]
    for child in fields:
        yield offset, child
        offset += expression_size(child)


def _walk(node, start):
    yield start, node
    for relative, child in _children(node):
        yield from _walk(child, start + relative)


def audit_player_asset(asset, function=FUNCTION, *, entrypoints=None):
    """Return the wholegraph size map plus every validated transfer operand.

    A passing result checks top-level goto/flow targets, exact nested switch
    next/end locations, latent skip constants, and calls from other functions
    into this graph. It is not a gameplay or native Blueprint compilation claim.
    """
    if entrypoints is None:
        entrypoints = function.startswith('ExecuteUbergraph_')
    matches = [(i + 1, e) for i, e in enumerate(asset['Exports']) if e.get('ObjectName') == function]
    if len(matches) != 1:
        raise ValueError('expected exactly one VM function: ' + function)
    graph_index, graph = matches[0]
    code = graph['ScriptBytecode']
    prefix = [0]
    for node in code:
        prefix.append(prefix[-1] + expression_size(node))
    boundaries = set(prefix[:-1])
    unresolved, transfers = [], []
    counts = dict(absoluteBranches=0, switchCases=0, switchEnds=0, latentLinks=0, entrypoints=0, contexts=0)

    def check(kind, origin, target, valid, **extra):
        row = {'kind': kind, 'origin': origin, 'target': target, **extra}
        transfers.append(row)
        if not valid:
            unresolved.append(row)

    for index, root in enumerate(code):
        for start, node in _walk(root, prefix[index]):
            kind = C.type_name(node)
            for field in ('CodeOffset', 'PushingAddress'):
                if field in node:
                    counts['absoluteBranches'] += 1
                    target = node[field]
                    check('absoluteBranch', start, target, target in boundaries, field=field, index=index)
            if kind == 'EX_Context':
                counts['contexts'] += 1
                check('contextSkip', start, node['Offset'], node['Offset'] == expression_size(node['ContextExpression']), index=index)
            if kind == 'EX_SwitchValue':
                counts['switchEnds'] += 1
                check('switchEnd', start, node['EndGotoOffset'], node['EndGotoOffset'] == start + expression_size(node), index=index)
                cursor = start + 7 + expression_size(node['IndexTerm'])
                for position, case in enumerate(node['Cases']):
                    cursor += expression_size(case['CaseIndexValueTerm']) + 4 + expression_size(case['CaseTerm'])
                    counts['switchCases'] += 1
                    check('switchNext', start, case['NextOffset'], case['NextOffset'] == cursor, case=position, index=index)
            if kind == 'EX_SkipOffsetConst':
                counts['latentLinks'] += 1
                target = node['Value']
                check('latentLink', start, target, target == -1 or target in boundaries, index=index)
    for export in asset['Exports']:
        if export is graph or not entrypoints:
            continue
        for root in export.get('ScriptBytecode') or []:
            for child in C.walk(root):
                if not isinstance(child, dict):
                    continue
                kind = C.type_name(child)
                direct = kind in ('EX_LocalFinalFunction', 'EX_FinalFunction') and child.get('StackNode') == graph_index
                virtual = kind in ('EX_LocalVirtualFunction', 'EX_VirtualFunction') and child.get('VirtualFunctionName') == function
                if direct or virtual:
                    params = child.get('Parameters', [])
                    target = params[0].get('Value') if params and C.type_name(params[0]) == 'EX_IntConst' else None
                    counts['entrypoints'] += 1
                    check('entrypoint', export.get('ObjectName'), target, target in boundaries)
    if prefix[-1] != graph['ScriptBytecodeSize']:
        unresolved.append({'kind': 'declaredSize', 'measured': prefix[-1], 'declared': graph['ScriptBytecodeSize']})
    return {'schema': 'g2sdk.character-action-audit.v1', 'function': function,
            'exact': not unresolved, 'declaredSize': graph['ScriptBytecodeSize'], 'measuredSize': prefix[-1],
            'offsets': prefix, 'sizes': [b - a for a, b in zip(prefix, prefix[1:])],
            'counts': counts, 'transfers': transfers, 'unresolved': unresolved,
            'bytecodeSha256': hashlib.sha256(json.dumps(code, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
            'scope': 'VM_LAYOUT_ONLY_NO_GAME_OR_EDITOR'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('asset')
    parser.add_argument('--output')
    args = parser.parse_args(argv)
    result = audit_player_asset(json.loads(Path(args.asset).read_text(encoding='utf-8-sig')))
    body = json.dumps(result, sort_keys=True, indent=2) + '\n'
    if args.output:
        with Path(args.output).open('x', encoding='utf-8') as handle:
            handle.write(body)
    else:
        print(body, end='')
    return 0 if result['exact'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
