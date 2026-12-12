"""Bind a verified animation blueprint at the native body mesh switch."""

from collections import Counter
from copy import deepcopy

from scripts.sdk_cooked_graph_layout import C, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names, object_import


FUNCTION = 'A0_update_character_mesh'
# UE 4.27 exposes SetAnimClass to reflection. SetAnimInstanceClass is C++ only.
CALL = 'SetAnimClass'
PLAY = 'PlayAnimation'


def _body_swap(asset, previous, node):
    call = node.get('ContextExpression', {})
    params = previous.get('Parameters', ())
    if (C.variable_name(node.get('ObjectExpression')) == 'Mesh'
            and call.get('VirtualFunctionName') == 'SetSkeletalMesh'
            and (previous.get('VirtualFunctionName') or C.import_name(asset, previous.get('StackNode')))
            == 'A0_get_asset_table'
            and params and C.type_name(params[0]) == 'EX_NameConst'):
        return params[0]['Value']
    return None


def bind_animation_classes(asset, by_row):
    graph = C.function_export(asset, FUNCTION)
    code = graph['ScriptBytecode']
    swaps = [(index, row) for index in range(1, len(code))
             if (row := _body_swap(asset, code[index - 1], code[index])) is not None]
    count = Counter(row for _, row in swaps if row in by_row)
    if count != {row: 1 for row in by_row}:
        raise ValueError(f'{FUNCTION}: missing or duplicate native body swaps for animation classes')
    [owner] = [item for item in asset['Exports'] if item['ObjectName'] in ('Player_BP_Child_C', 'Player_BP_AI_friend_C')]
    [stock] = [prop['Value'] for item in asset['Exports'] if item['ObjectName'] == 'CharacterMesh0'
               for prop in item.get('Data', ()) if prop['Name'] == 'AnimClass']
    old = capture_graph(asset, FUNCTION)
    refs = {row: (object_import(asset, path, kind), kind) for row, (path, kind) in by_row.items()}
    add_names(asset, (CALL, PLAY))
    deps = graph['CreateBeforeSerializationDependencies']
    preload = owner['SerializationBeforeSerializationDependencies']
    for ref in {ref for ref, _ in refs.values()} | {stock}:
        if ref not in deps:
            deps.append(ref)
        if ref not in preload:
            preload.append(ref)
    for index, row in reversed(swaps):
        bind = deepcopy(code[index])
        call = bind['ContextExpression']
        ref, kind = refs.get(row, (stock, 'AnimBlueprintGeneratedClass'))
        call['VirtualFunctionName'] = PLAY if kind == 'AnimSequence' else CALL
        call['Parameters'] = [{'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.EX_ObjectConst, UAssetAPI',
                               'Value': ref}]
        if kind == 'AnimSequence':
            call['Parameters'].append({'$type': 'UAssetAPI.Kismet.Bytecode.Expressions.EX_True, UAssetAPI'})
        code.insert(index + 1, bind)
    relocate_graph(asset, FUNCTION, old)
