"""Optional first-person arms, owned by the local camera's Pawn."""
from copy import deepcopy

from scripts.sdk_cooked_blink_module import _import, _export, _assign, _var
from scripts.sdk_cooked_graph_layout import C, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names, object_import
from scripts.sdk_cooked_view_bones import ATTACH, CALL, FUNCTION, OWNER, PLAY, _body_swap, _call, _op

FIELD = 'G2SDKFirstPersonArms'
METHODS = ('SetAbsolute', 'SetOnlyOwnerSee', 'SetCastShadow', ATTACH, 'SetSkeletalMesh', PLAY, 'SetVisibility')


def valid(asset, field):
    return _op('CallMath', StackNode=_import(asset, 'IsValid'), Parameters=[deepcopy(field)])


def _identity(asset):
    vec = 'UAssetAPI.UnrealTypes.FVector, UAssetAPI'
    return _op('CallMath', StackNode=_import(asset, 'MakeTransform'), Parameters=[
        _op('VectorConst', Value={'$type': vec, 'X': '+0', 'Y': '+0', 'Z': '+0'}),
        _op('RotationConst', Value={'$type': 'UAssetAPI.UnrealTypes.FRotator, UAssetAPI',
                                    'Pitch': '+0', 'Yaw': '+0', 'Roll': '+0'}),
        _op('VectorConst', Value={'$type': vec, 'X': 1.0, 'Y': 1.0, 'Z': 1.0}),
    ])


def _sites(asset, code):
    for i in range(1, len(code)):
        row = _body_swap(asset, code[i-1], code[i])
        if row is not None:
            j, = [k for k in range(i+1, i+10) if k < len(code)
                  and code[k].get('ContextExpression', {}).get('VirtualFunctionName') == OWNER
                  and C.variable_name(code[k]['ObjectExpression']) == 'Mesh']
            yield row, j


def bind_arms(asset, arms, field, create, camera, first):
    graph = C.function_export(asset, FUNCTION)
    owner = _export(asset, 'Player_BP_Child_C')
    code = graph['ScriptBytecode']
    old = capture_graph(asset, FUNCTION)
    add_names(asset, METHODS)
    if any('animationClass' in spec for spec in arms.values()):
        add_names(asset, [CALL])
    for row, j in reversed(list(_sites(asset, code))):
        template = code[j]
        def invoke(name, *params):
            return _call(template, field, name, *params)
        # An inactive route must never retain the previous character's arms.
        ops = [_op('JumpIfNot', CodeOffset=old[id(code[j+1])][0], BooleanExpression=valid(asset, field))]
        if row not in arms:
            ops.append(invoke('SetSkeletalMesh', _op('NoObject'), _op('True')))
        else:
            dynamic = 'animationClass' in arms[row]
            clip = ('animationClass', 'AnimBlueprintGeneratedClass') if dynamic else ('idleAnimation', 'AnimSequence')
            refs = [object_import(asset, arms[row][k], kind) for k, kind in
                    [('mesh', 'SkeletalMesh'), clip]]
            for deps in (graph['CreateBeforeSerializationDependencies'],
                         owner['SerializationBeforeSerializationDependencies']):
                deps.extend(ref for ref in refs if ref not in deps)
            ops.extend([
                invoke('SetAbsolute', _op('False'), _op('False'), _op('True')),
                invoke('SetOnlyOwnerSee', _op('True')),
                invoke('SetCastShadow', _op('False')),
                invoke(ATTACH, deepcopy(camera), _op('NameConst', Value='None'),
                       _op('ByteConst', Value=2), _op('ByteConst', Value=2),
                       _op('ByteConst', Value=0), _op('False')),
                invoke('SetSkeletalMesh', _op('ObjectConst', Value=refs[0]), _op('True')),
                invoke(CALL, _op('ObjectConst', Value=refs[1])) if dynamic else invoke(PLAY, _op('ObjectConst', Value=refs[1]), _op('True')),
                invoke('SetVisibility', deepcopy(first), _op('False')),
            ])
        code[j+1:j+1] = ops
        if row in arms:
            missing = _op('CallMath', StackNode=_import(asset, 'Not_PreBool'), Parameters=[valid(asset, field)])
            code[j:j] = [_op('JumpIfNot', BooleanExpression=missing, CodeOffset=old[id(template)][0]),
                         create(_identity(asset))]
    relocate_graph(asset, FUNCTION, old)


def verify_arms(asset, arms):
    code = C.function_export(asset, FUNCTION)['ScriptBytecode']
    seen = set()
    for row, j in _sites(asset, code):
        dynamic = 'animationClass' in arms.get(row, {})
        methods = METHODS if row in arms else ('SetSkeletalMesh',)
        if dynamic:
            methods = (*METHODS[:5], CALL, METHODS[-1])
        nodes = code[j+2:j+2+len(methods)]
        if (code[j+1].get('BooleanExpression') != valid(asset, _var(FIELD, asset['Exports'].index(_export(asset, 'Player_BP_Child_C')) + 1))
                or any(C.variable_name(n.get('ObjectExpression')) != FIELD for n in nodes)
                or tuple(n['ContextExpression'].get('VirtualFunctionName') for n in nodes) != methods):
            raise ValueError('first-person arm route changed')
        params = [n['ContextExpression']['Parameters'] for n in nodes]
        if row not in arms:
            if params[0][0] != _op('NoObject'):
                raise ValueError('arms not cleared')
            continue
        seen.add(row)
        if (C.variable_name(params[3][0]) != '1st_camera' or params[1] != [_op('True')]
                or C.variable_name(params[6][0]) != 'is_1st_camera'):
            raise ValueError('invalid first-person camera binding')
        for index, key in [(4, 'mesh'), (5, 'animationClass' if dynamic else 'idleAnimation')]:
            ref = params[index][0]['Value']
            item = asset['Imports'][-ref - 1]
            package = asset['Imports'][-item['OuterIndex'] - 1]['ObjectName']
            if package + '.' + item['ObjectName'] != arms[row][key]:
                raise ValueError('arm asset reference changed')
    if seen != set(arms):
        raise ValueError('missing arm route')


def declare_arms(asset, graph_name):
    owner = _export(asset, 'Player_BP_Child_C')
    graph = _export(asset, graph_name)
    mesh = _import(asset, 'SkeletalMeshComponent')
    add = _import(asset, 'AddComponentByClass', _import(asset, 'Actor'))
    add_names(asset, (FIELD, 'AddComponentByClass'))
    if any(p['Name'] == FIELD for p in owner['LoadedProperties']):
        raise ValueError('first-person arms already installed')
    template, = [p for p in owner['LoadedProperties'] if p['Name'] == '1st_camera']
    owner['LoadedProperties'].append(dict(template, Name=FIELD, PropertyClass=mesh, PropertyFlags='CPF_None'))
    arms = _var(FIELD, asset['Exports'].index(owner) + 1)
    deps = graph['CreateBeforeSerializationDependencies']
    deps.extend(ref for ref in (mesh, add) if ref not in deps)

    def create(transform):
        call = _op('FinalFunction', StackNode=add, Parameters=[
            _op('ObjectConst', Value=mesh), _op('True'), transform, _op('False')])
        return _assign(deepcopy(arms), call, 'EX_LetObj')

    return arms, create
