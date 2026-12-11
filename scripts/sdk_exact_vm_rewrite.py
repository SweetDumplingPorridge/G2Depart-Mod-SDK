"""Rewrite a function by preserving original expression identity as VM anchors."""
from scripts import sdk_character_action_audit as A

def rewrite_vm_function(asset, function_name, mutate):
    """Mutate an owned asset in place; mutate(fn) must retain original roots.

    New branches may clone old absolute targets. Switch/Context operands are
    rebuilt from exact expression sizes. Ordinary UFunction callers are not
    mistaken for Ubergraph offset entrypoints. Unsupported layouts fail closed.
    """
    before=A.audit_player_asset(asset,function_name)
    if not before['exact']:
        raise ValueError(f'{function_name}: source layout is not exact: {before["unresolved"][:2]}')
    fn=next(e for e in asset['Exports'] if e['ObjectName']==function_name)
    originals={id(node):(start,A.expression_size(node))
               for root,offset in zip(fn['ScriptBytecode'],before['offsets'])
               for start,node in A._walk(root,offset)}
    mutate(fn)
    placed=[];offset=0
    for root in fn['ScriptBytecode']:
        placed.extend(A._walk(root,offset));offset+=A.expression_size(root)
    fn['ScriptBytecodeSize']=offset
    ends,starts={},{}
    for start,node in placed:
        if id(node) in originals:
            old,width=originals[id(node)]
            starts[old]=start;ends[old+width]=start+A.expression_size(node)
    moved={**ends,**starts}
    def target(old):
        if old not in moved:raise ValueError(f'{function_name}: lost original VM anchor {old}')
        return moved[old]
    for start,node in placed:
        for field in ('CodeOffset','PushingAddress'):
            if field in node:node[field]=target(node[field])
        kind=A.C.type_name(node)
        if kind=='EX_SkipOffsetConst' and node['Value']!=-1:node['Value']=target(node['Value'])
        if kind=='EX_Context':node['Offset']=A.expression_size(node['ContextExpression'])
        if kind=='EX_SwitchValue':
            node['EndGotoOffset']=start+A.expression_size(node)
            cursor=start+7+A.expression_size(node['IndexTerm'])
            for case in node['Cases']:
                cursor+=A.expression_size(case['CaseIndexValueTerm'])+4+A.expression_size(case['CaseTerm'])
                case['NextOffset']=cursor
    if function_name.startswith('ExecuteUbergraph_'):
        index=asset['Exports'].index(fn)+1
        for export in asset['Exports']:
            if export is fn:continue
            for n in A.C.walk(export.get('ScriptBytecode') or []):
                if not isinstance(n,dict):continue
                direct=A.C.type_name(n) in ('EX_LocalFinalFunction','EX_FinalFunction') and n.get('StackNode')==index
                virtual=A.C.type_name(n) in ('EX_LocalVirtualFunction','EX_VirtualFunction') and n.get('VirtualFunctionName')==function_name
                if direct or virtual:
                    argument=n['Parameters'][0]
                    if A.C.type_name(argument)!='EX_IntConst':raise ValueError('dynamic graph entrypoint')
                    argument['Value']=target(argument['Value'])
    after=A.audit_player_asset(asset,function_name)
    if not after['exact']:raise ValueError(f'{function_name}: invalid rewrite {after["unresolved"][:2]}')
    return after
