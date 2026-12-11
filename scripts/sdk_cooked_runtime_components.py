"""Attach verified author Blueprint components at the native Pawn BeginPlay."""

from copy import deepcopy

from scripts import r7_heavy_dualammo_common as vm
from scripts.sdk_character_action_audit import expression_size
from scripts.sdk_cooked_blink_module import _assign, _export, _finish_code, _import, _op, _var
from scripts.sdk_cooked_graph_layout import audit_graph
from scripts.sdk_cooked_imports import add_names

PLAYER = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child.uasset'
COMPANION = 'G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_AI_friend.uasset'
TARGETS = {'player': PLAYER, 'companion': COMPANION}
BEGIN = 'ReceiveBeginPlay'


def verify_component_class(asset, class_path):
    """Require a public BlueprintGeneratedClass with a direct native ActorComponent parent."""
    package, name = class_path.rsplit('.', 1)
    entry = _export(asset, name)
    imports = asset['Imports']

    def require_import(ref, expected, kind, owner):
        if not -len(imports) <= ref < 0:
            raise ValueError(f'{class_path}: missing native {expected} import')
        value = imports[-ref - 1]
        outer = value['OuterIndex']
        if (value['ObjectName'] != expected or value['ClassName'] != kind
                or not -len(imports) <= outer < 0 or imports[-outer - 1]['ObjectName'] != owner):
            raise ValueError(f'{class_path}: expected {owner}.{expected}')

    if ('ClassExport' not in vm.type_name(entry) or entry['OuterIndex'] != 0
            or package not in asset['NameMap'] or 'RF_Public' not in entry['ObjectFlags']):
        raise ValueError(f'{class_path}: package has no matching public generated Blueprint class')
    require_import(entry['ClassIndex'], 'BlueprintGeneratedClass', 'Class', '/Script/Engine')
    require_import(entry['SuperIndex'], 'ActorComponent', 'Class', '/Script/Engine')
    stock_pawns = {'/Game/' + path.split('/Content/', 1)[1].removesuffix('.uasset')
                   for path in TARGETS.values()}
    if any(item['ObjectName'] in stock_pawns for item in imports):
        raise ValueError(f'{class_path}: component must use native Pawn rather than import a bound stock Blueprint')


def extend_runtime_components(source, classes):
    asset = deepcopy(source)
    begin = _export(asset, BEGIN)
    code = begin['ScriptBytecode']
    if [vm.type_name(node) for node in code] not in (
            ['EX_LocalFinalFunction', 'EX_Return', 'EX_EndOfScript'],
            ['EX_LocalVirtualFunction', 'EX_Return', 'EX_EndOfScript']):
        raise ValueError('native Pawn BeginPlay wrapper has changed')
    index = asset['Exports'].index(begin) + 1
    owner = asset['Exports'][begin['OuterIndex'] - 1]
    actor = _import(asset, 'Actor')
    engine = _import(asset, '/Script/Engine', 0, 'Package')
    component = _import(asset, 'ActorComponent', engine, 'Class')
    add = _import(asset, 'AddComponentByClass', actor)
    authority = _import(asset, 'HasAuthority', actor)
    make = _import(asset, 'MakeTransform')
    base_graph = asset['Exports'][code[0]['StackNode'] - 1] if 'StackNode' in code[0] else _export(
        asset, code[0]['VirtualFunctionName'])
    transform_name, result_name = 'G2SDKComponentTransform', 'G2SDKComponentResult'
    template = next(p for p in base_graph['LoadedProperties']
                    if p['Name'].startswith('CallFunc_MakeTransform_ReturnValue'))
    object_property = next(p for p in owner['LoadedProperties']
                           if vm.type_name(p) == 'FObjectProperty')
    begin['LoadedProperties'].extend([
        dict(template, Name=transform_name, PropertyFlags='CPF_None'),
        dict(object_property, Name=result_name, PropertyClass=component, PropertyFlags='CPF_None'),
    ])
    transform = _var(transform_name, index, local=True)
    result = _var(result_name, index, local=True)
    create_transform = _op('EX_CallMath', StackNode=make, Parameters=[
        _op('EX_VectorConst', Value={'$type': 'UAssetAPI.UnrealTypes.FVector, UAssetAPI',
                                     'X': '+0', 'Y': '+0', 'Z': '+0'}),
        _op('EX_RotationConst', Value={'$type': 'UAssetAPI.UnrealTypes.FRotator, UAssetAPI',
                                       'Pitch': '+0', 'Yaw': '+0', 'Roll': '+0'}),
        _op('EX_VectorConst', Value={'$type': 'UAssetAPI.UnrealTypes.FVector, UAssetAPI',
                                     'X': 1.0, 'Y': 1.0, 'Z': 1.0}),
    ])
    guard = _op('EX_JumpIfNot', BooleanExpression=_op('EX_FinalFunction', StackNode=authority, Parameters=[]),
                CodeOffset=0)
    body = [guard, _assign(transform, create_transform)]
    class_imports = []
    for class_path in classes:
        package, name = class_path.rsplit('.', 1)
        package_index = _import(asset, package, 0, 'Package')
        class_ref = _import(asset, name, package_index, 'BlueprintGeneratedClass', '/Script/Engine')
        class_imports.append(class_ref)
        call = _op('EX_FinalFunction', StackNode=add, Parameters=[
            _op('EX_ObjectConst', Value=class_ref), _op('EX_False'),
            deepcopy(transform), _op('EX_False'),
        ])
        body.append(_assign(deepcopy(result), call, 'EX_LetObj'))
    deps = begin['CreateBeforeSerializationDependencies']
    for ref in (actor, component, add, authority, make, *class_imports):
        if ref not in deps:
            deps.append(ref)
    # Class constants must preload before BeginPlay can instantiate them.
    serialization = owner['SerializationBeforeSerializationDependencies']
    serialization.extend(ref for ref in class_imports if ref not in serialization)
    new_imports = (asset['Imports'][-ref - 1] for ref in (component, add, authority, *class_imports))
    import_names = (entry[key] for entry in new_imports for key in ('ObjectName', 'ClassName', 'ClassPackage'))
    package_names = (class_path.rsplit('.', 1)[0] for class_path in classes)
    add_names(asset, (transform_name, result_name, *import_names, *package_names))
    guard['CodeOffset'] = sum(expression_size(node) for node in [code[0], *body])
    _finish_code(begin, [code[0], *body, *code[1:]])
    verify_runtime_components(asset)
    return asset


def verify_runtime_components(asset):
    proof = audit_graph(asset, BEGIN)
    if not proof['exact']:
        raise ValueError(f'Pawn BeginPlay graph does not have exact transfers: {proof["errors"][:3]}')
