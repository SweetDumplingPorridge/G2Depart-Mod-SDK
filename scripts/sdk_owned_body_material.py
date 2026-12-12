"""Keep retail skin overrides off author-owned character body sections."""
from copy import deepcopy

from scripts.sdk_cooked_character_animation_class import FUNCTION, _body_swap
from scripts.sdk_cooked_graph_layout import C, capture_graph, relocate_graph
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function

MATERIAL = 'update_body_material'
PREFIX = 'UAssetAPI.Kismet.Bytecode.Expressions.'


def _null():
    return {'$type': PREFIX + 'EX_NoObject, UAssetAPI'}


def _output(fn):
    result, = (node for node in fn['ScriptBytecode'] if C.type_name(node) == 'EX_LetObj'
               and C.variable_name(node['VariableExpression']) == 'body_material')
    return result


def protect_body_material(asset, by_ordinal):
    # The stock update may run before or after the mesh swap. Clear a stale
    # override on swap and suppress subsequent stock body material results.
    def mutate(fn):
        result = _output(fn)
        original = result['AssignmentExpression']
        if C.variable_name(original) != 'body_material_LOCO':
            raise ValueError('unsupported native body material result')
        selector = next(n for n in C.walk(fn['ScriptBytecode']) if isinstance(n, dict)
                        and C.type_name(n) == 'EX_LocalVariable' and C.variable_name(n) == 'character_type')
        cases = [{'$type': PREFIX + 'FKismetSwitchCase, UAssetAPI', 'NextOffset': 0,
                  'CaseIndexValueTerm': {'$type': PREFIX + 'EX_ByteConst, UAssetAPI', 'Value': ordinal},
                  'CaseTerm': _null() if ordinal in by_ordinal else deepcopy(original)}
                 for ordinal in sorted(set(range(6)) | set(by_ordinal))]
        result['AssignmentExpression'] = {'$type': PREFIX + 'EX_SwitchValue, UAssetAPI',
            'IndexTerm': deepcopy(selector), 'Cases': cases, 'DefaultTerm': deepcopy(original), 'EndGotoOffset': 0}

    rewrite_vm_function(asset, MATERIAL, mutate)
    graph = C.function_export(asset, 'ExecuteUbergraph_Player_BP_Child')
    template = next(n for n in graph['ScriptBytecode'] if _is_body_set(n))
    rows = {row for values in by_ordinal.values() for row in values}
    code = C.function_export(asset, FUNCTION)['ScriptBytecode']
    old = capture_graph(asset, FUNCTION)
    swaps = [i for i in range(1, len(code)) if _body_swap(asset, code[i-1], code[i]) in rows]
    if len(swaps) != len(rows):
        raise ValueError('unexpected owned body swap count')
    for index in reversed(swaps):
        clear = deepcopy(template)
        clear['ContextExpression']['Parameters'][1] = _null()
        # Preserve the animation binding adjacent to the mesh swap.
        following = code[index+1].get('ContextExpression', {}).get('VirtualFunctionName')
        code.insert(index + (2 if following in ('SetAnimInstanceClass', 'PlayAnimation') else 1), clear)
    relocate_graph(asset, FUNCTION, old)


def _is_body_set(node):
    call = node.get('ContextExpression', {})
    return (C.variable_name(node.get('ObjectExpression')) == 'Mesh'
            and call.get('VirtualFunctionName') == 'SetMaterial'
            and C.variable_name(call['Parameters'][0]) == 'body_material_index')


def verify_body_material(asset, by_ordinal):
    from scripts.sdk_character_action_audit import audit_player_asset
    sw = _output(C.function_export(asset, MATERIAL))['AssignmentExpression']
    actual = {case['CaseIndexValueTerm']['Value'] for case in sw['Cases']
              if C.type_name(case['CaseTerm']) == 'EX_NoObject'}
    if actual != set(by_ordinal) or not audit_player_asset(asset, MATERIAL)['exact']:
        raise ValueError('body material selector changed')
    code = C.function_export(asset, FUNCTION)['ScriptBytecode']
    rows = {_body_swap(asset, code[i-1], code[i]) for i in range(1, len(code)-2)
            if any(_is_body_set(n) and C.type_name(n['ContextExpression']['Parameters'][1]) == 'EX_NoObject'
                   for n in code[i+1:i+3])}
    if rows - {None} != {row for values in by_ordinal.values() for row in values}:
        raise ValueError('missing body material reset')
