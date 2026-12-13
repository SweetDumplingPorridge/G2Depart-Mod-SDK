"""Optional per-character camera attachment and local owner visibility on UE 4.27."""
import re
from copy import deepcopy

from scripts.sdk_cooked_character_animation_class import CALL, FUNCTION, PLAY, _body_swap
from scripts.sdk_cooked_graph_layout import C, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import add_names

GRAPH = 'ExecuteUbergraph_Player_BP_Child'
PREFIX = 'UAssetAPI.Kismet.Bytecode.Expressions.'
OWNER = 'SetOwnerNoSee'
ATTACH = 'K2_AttachToComponent'


def validate_bone_name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name) or name.lower() == 'none':
        raise ValueError('expected an ASCII bone or socket name (1 to 64 characters)')
    return name


def _op(kind, **fields):
    return {'$type': PREFIX + 'EX_' + kind + ', UAssetAPI', **fields}


def _arm(asset):
    nodes = {}
    for index, item in enumerate(asset['Exports'], 1):
        if item['ObjectName'].startswith('SCS_Node'):
            nodes[index] = {p['Name']: p['Value'] for p in item.get('Data', ())}
    arm, = [n for n in nodes.values() if n.get('InternalVariableName') == 'SpringArm1']
    if (arm.get('ParentComponentOrVariableName') != 'CharacterMesh0' or not arm.get('AttachToName')
            or not any(nodes.get(child['Value'], {}).get('InternalVariableName') == '1st_camera'
                       for child in arm['ChildNodes'])):
        raise ValueError('unsupported native first-person camera hierarchy')
    return arm['AttachToName']


def _field(code, name):
    for node in C.walk(code):
        if isinstance(node, dict) and C.type_name(node) == 'EX_InstanceVariable' and C.variable_name(node) == name:
            return deepcopy(node)
    raise ValueError('missing native field ' + name)


def _call(template, receiver, method, *params):
    node = deepcopy(template)
    node['ObjectExpression'] = deepcopy(receiver)
    node['ContextExpression'] = _op('VirtualFunction', VirtualFunctionName=method, Parameters=list(params))
    return node


def _sites(asset, code):
    sites = {}
    for index, node in enumerate(code):
        call = node.get('ContextExpression', {})
        if C.type_name(call) != 'EX_FinalFunction':
            continue
        method = C.import_name(asset, call['StackNode'])
        if method not in ('HideBoneByName', 'UnHideBoneByName'):
            continue
        if (method in sites or C.variable_name(node['ObjectExpression']) != 'Mesh'
                or C.variable_name(call['Parameters'][0]) != 'Head_bone_name'):
            raise ValueError('ambiguous head visibility site')
        sites[method] = index
    if set(sites) != {'HideBoneByName', 'UnHideBoneByName'}:
        raise ValueError('missing native head visibility pair')
    return sites


def _enabled(selector, profiles):
    keys = set(range(6)) | {int(k) for k in profiles}
    keys.add(max(keys) + 1)
    return _op('SwitchValue', IndexTerm=deepcopy(selector), DefaultTerm=_op('False'), EndGotoOffset=0,
               Cases=[{'$type': PREFIX + 'FKismetSwitchCase, UAssetAPI', 'NextOffset': 0,
                       'CaseIndexValueTerm': _op('ByteConst', Value=k),
                       'CaseTerm': _op('True' if profiles.get(str(k)) else 'False')} for k in sorted(keys)])


def _attach_rules(custom):
    # Snap only translation. Keeping the native lever arm scales it by the socket's world scale.
    return [_op('ByteConst', Value=v) for v in (2 if custom else 0, 0, 0)]


def _native_location(asset):
    arm, = [e for e in asset['Exports'] if e['ObjectName'] == 'SpringArm1_GEN_VARIABLE']
    loc, = [p['Value'][0]['Value'] for p in arm['Data'] if p['Name'] == 'RelativeLocation']
    return tuple(float(loc[k]) for k in 'XYZ')


def _arm_location(asset, template, arm, body, custom):
    # A repeated attach can be a no-op. Explicitly reset on every swap, including return to stock.
    method, = [-i for i, imp in enumerate(asset['Imports'], 1) if imp['ObjectName'] == 'K2_SetRelativeLocation']
    hit = next(n for n in C.walk(body) if isinstance(n, dict) and C.type_name(n) == 'EX_LocalVariable'
               and (C.variable_name(n) or '').startswith('CallFunc_K2_SetRelativeTransform_SweepHitResult'))
    xyz = (0.0, 0.0, 0.0) if custom else _native_location(asset)
    vector = _op('VectorConst', Value={'$type': 'UAssetAPI.UnrealTypes.FVector, UAssetAPI', **{k: v if v else '+0' for k, v in zip('XYZ', xyz)}})
    node = deepcopy(template)
    node['ObjectExpression'] = deepcopy(arm)
    node['ContextExpression'] = _op('FinalFunction', StackNode=method, Parameters=[
        vector, _op('False'), deepcopy(hit), _op('True')])
    return node


def bind_view(asset, routes, profiles, arms=None, sockets=None):
    stock = _arm(asset)
    add_names(asset, [ATTACH, OWNER, stock, *routes.values()])
    code = C.function_export(asset, GRAPH)['ScriptBytecode']
    arm = _field(code, 'SpringArm1')
    selector = _field(code, 'character_type')
    first = _field(code, 'is_1st_camera')
    if arms:
        from scripts.sdk_cooked_first_person import declare_arms, valid
        field, create = declare_arms(asset, FUNCTION)
        camera = _field(code, '1st_camera')
    old = capture_graph(asset, GRAPH)
    if sockets:
        from scripts.sdk_cooked_view_equipment import equipment_ops, spawn_site
        add_names(asset, [*sockets.values(), 'S_gun_01'])
        i = spawn_site(asset, code)
        code[i+1:i+1] = equipment_ops(asset, code[i], code, selector, profiles, sockets,
                                      field, first, old[id(code[i+1])][0])
    for name, i in sorted(_sites(asset, code).items(), key=lambda x: -x[1]):
        if C.type_name(code[i+1]) != 'EX_PopExecutionFlow':
            raise ValueError('unsupported head visibility continuation')
        skip = _op('JumpIfNot', CodeOffset=old[id(code[i+1])][0], BooleanExpression=_enabled(selector, profiles))
        toggle = _call(code[i], code[i]['ObjectExpression'], OWNER,
                       _op('True' if name == 'HideBoneByName' else 'False'))
        ops = [skip, toggle]
        if arms:
            ops.append(_op('JumpIfNot', CodeOffset=skip['CodeOffset'], BooleanExpression=valid(asset, field)))
            ops.append(_call(code[i], field, 'SetVisibility', deepcopy(toggle['ContextExpression']['Parameters'][0]), _op('False')))
            if sockets:
                ops.extend(equipment_ops(asset, code[i], code, selector, profiles, sockets,
                                         field, name == 'HideBoneByName', skip['CodeOffset']))
        code[i+1:i+1] = ops
    relocate_graph(asset, GRAPH, old)
    del old
    body = C.function_export(asset, FUNCTION)['ScriptBytecode']
    old = capture_graph(asset, FUNCTION)
    for i in range(len(body)-1, 0, -1):
        row = _body_swap(asset, body[i-1], body[i])
        if row is None:
            continue
        mesh = body[i]['ObjectExpression']
        offset = i + 1
        while offset < len(body) and body[offset].get('ContextExpression', {}).get('VirtualFunctionName') in (CALL, PLAY, 'SetMaterial'):
            offset += 1
        attach = _call(body[i], arm, ATTACH, deepcopy(mesh), _op('NameConst', Value=routes.get(row, stock)),
                       *_attach_rules(row in routes), _op('False'))
        reset = _call(body[i], mesh, OWNER, deepcopy(first) if row in routes else _op('False'))
        body[offset:offset] = [attach, _arm_location(asset, body[i], arm, body, row in routes), reset]
    relocate_graph(asset, FUNCTION, old)
    if arms:
        from scripts.sdk_cooked_first_person import bind_arms
        bind_arms(asset, arms, field, create, camera, first)
    verify_view(asset, routes, profiles, arms, sockets)


def verify_view(asset, routes, profiles, arms=None, sockets=None):
    stock = _arm(asset)
    code = C.function_export(asset, GRAPH)['ScriptBytecode']
    selector = _field(code, 'character_type')
    for name, i in _sites(asset, code).items():
        skip, toggle, end = code[i+1:i+4]
        if arms:
            guard, show, end = code[i+3:i+6]
            if (C.type_name(guard) != 'EX_JumpIfNot' or guard['CodeOffset'] != skip['CodeOffset']
                    or C.variable_name(show['ObjectExpression']) != 'G2SDKFirstPersonArms'
                    or show['ContextExpression']['VirtualFunctionName'] != 'SetVisibility'
                    or show['ContextExpression']['Parameters'][0] != toggle['ContextExpression']['Parameters'][0]):
                raise ValueError('arm visibility changed')
            if sockets:
                from scripts.sdk_cooked_view_equipment import verify_equipment
                end = verify_equipment(asset, code, i+5, name == 'HideBoneByName', sockets, profiles)
        expr = skip['BooleanExpression']
        expected = _enabled(selector, profiles)
        if (C.type_name(skip) != 'EX_JumpIfNot' or expr['IndexTerm'] != selector
                or C.type_name(end) != 'EX_PopExecutionFlow'
                or toggle['ContextExpression']['VirtualFunctionName'] != OWNER
                or toggle['ContextExpression']['Parameters'] != [_op('True' if name == 'HideBoneByName' else 'False')]):
            raise ValueError('first-person visibility changed')
        for actual, want in zip(expr['Cases'], expected['Cases'], strict=True):
            if any(actual[k] != want[k] for k in ('CaseIndexValueTerm', 'CaseTerm')):
                raise ValueError('first-person ordinal changed')
    if sockets:
        from scripts.sdk_cooked_view_equipment import spawn_site, verify_equipment
        verify_equipment(asset, code, spawn_site(asset, code)+1, None, sockets, profiles)
    body = C.function_export(asset, FUNCTION)['ScriptBytecode']
    seen = set()
    for i in range(1, len(body)):
        row = _body_swap(asset, body[i-1], body[i])
        if row is None:
            continue
        seen.add(row)
        node, = [n for n in body[i+1:i+4] if n.get('ContextExpression', {}).get('VirtualFunctionName') == ATTACH]
        params = node['ContextExpression']['Parameters']
        location = body[body.index(node, i + 1) + 1]
        call = location['ContextExpression']
        expected_xyz = (0., 0., 0.) if row in routes else _native_location(asset)
        if (params[2:5] != _attach_rules(row in routes)
                or C.variable_name(location['ObjectExpression']) != 'SpringArm1'
                or C.import_name(asset, call.get('StackNode')) != 'K2_SetRelativeLocation'
                or tuple(float(call['Parameters'][0]['Value'][k]) for k in 'XYZ') != expected_xyz):
            raise ValueError('first-person camera offset changed')
        if (C.variable_name(node['ObjectExpression']) != 'SpringArm1'
                or node['ContextExpression']['Parameters'][1]['Value'] != routes.get(row, stock)):
            raise ValueError('first-person attachment changed')
    if arms:
        from scripts.sdk_cooked_first_person import verify_arms
        verify_arms(asset, arms)
    if not set(routes) <= seen:
        raise ValueError('missing camera mesh row')
