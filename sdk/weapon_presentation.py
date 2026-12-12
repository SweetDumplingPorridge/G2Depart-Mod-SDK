"""Create a per-weapon actor presentation from the selected native template."""

from copy import deepcopy
import math
import re

from scripts.sdk_cooked_imports import add_names, object_import

from .asset_namespace import asset_namespace
from .weapon_id_allocator import rows


MOUNTS = {
    'muzzle': ('actor_muzzle',),
    'muzzleFlash': ('Muzzle',),
    'shotOrigin': ('W_shoot_point',),
    'ejection': ('shell',),
    'aim': ('aim_point',),
    'laser': ('actor_S_01_laser',),
    'grip': ('Actor_Grip', 'actor_Grip'),
    'knife': ('actor_S_02_Knife',),
    'stock': ('actor_butt',),
    'magazine': ('actor_Mag',),
    'scope': ('actor_Scope',),
    'tripod': ('actor_Tripod', 'actor_tripod'),
}
MESH_TYPES = ('StaticMesh', 'SkeletalMesh')
TRANSFORMS = {
    'meshScale': ('RelativeScale3D', 'XYZ', [1, 1, 1]),
    'meshRotation': ('RelativeRotation', ('Pitch', 'Yaw', 'Roll'), [0, 0, 0]),
}
CLASS_PATH = re.compile(r'/Game/WeaponFactory/(?:[A-Za-z0-9_]+/)+([A-Za-z0-9_]+)\.\1_C')


def _vector(value, field, cid):
    if (not isinstance(value, (list, tuple)) or len(value) != 3
            or any(type(axis) not in (int, float) or not math.isfinite(axis) or abs(axis) > 1e7
                   for axis in value)):
        raise ValueError(f'{cid}: {field} requires three finite coordinates')


def weapon_presentation_requests(registry):
    result = {}
    for cid, record in registry['contents'].items():
        detail = record['detail']
        if record['kind'] != 'weapon' or 'appearance' not in detail:
            continue
        appearance = detail['appearance']
        if (not isinstance(appearance, dict) or 'mesh' not in appearance
                or appearance.keys() - {'mesh', 'meshType', 'meshComponent', 'meshLocation', 'mounts', *TRANSFORMS}):
            raise ValueError(f'{cid}: invalid weapon appearance')
        kind = appearance.get('meshType', 'StaticMesh')
        for field in TRANSFORMS.keys() & appearance.keys():
            _vector(appearance[field], field, cid)
            if kind != 'StaticMesh' or (field == 'meshScale' and min(appearance[field]) <= 0):
                raise ValueError(f'{cid}: {field} requires a static mesh and positive scale')
        if kind not in MESH_TYPES:
            raise ValueError(f'{cid}: meshType must be StaticMesh or SkeletalMesh')
        if 'meshComponent' in appearance and (not isinstance(appearance['meshComponent'], str)
                                              or not appearance['meshComponent'].isidentifier()):
            raise ValueError(f'{cid}: invalid meshComponent')
        if 'meshLocation' in appearance:
            _vector(appearance['meshLocation'], 'meshLocation', cid)
        mounts = appearance.get('mounts', {})
        if not isinstance(mounts, dict) or mounts.keys() - MOUNTS.keys():
            raise ValueError(f'{cid}: unknown weapon mount')
        for key, value in mounts.items():
            _vector(value, key, cid)
        result[record['provenance']['modId'], cid, 'appearance.mesh'] = appearance['mesh'], kind
    return result


def _rename(asset, old, new):
    if isinstance(asset, str):
        return asset.replace(old, new)
    if isinstance(asset, list):
        return [_rename(value, old, new) for value in asset]
    if isinstance(asset, dict):
        return {key: _rename(value, old, new) for key, value in asset.items()}
    return asset


def _property(export, name):
    return next((p for p in export.get('Data', ()) if p['Name'] == name), None)


def _location(actor, component, coordinates, cid, name='RelativeLocation', axes='XYZ'):
    prop = _property(component, name)
    if prop is None:
        donor = next((p for node in actor['Exports'] if (p := _property(node, name))), None)
        if donor is None:
            raise ValueError(f'{cid}: no native {name} property template')
        prop = deepcopy(donor)
        component['Data'].append(prop)
    target = prop['Value'][0]['Value']
    target.update(zip(axes, (float(axis) if axis else '+0' for axis in coordinates), strict=True))


def _component(actor, names, cid, label):
    accepted = {name + '_GEN_VARIABLE' for name in names}
    matches = [item for item in actor['Exports'] if item['ObjectName'] in accepted]
    if len(matches) != 1:
        raise ValueError(f'{cid}: template has no unique component for {label}')
    return matches[0]


def _mesh_component(actor, appearance, cid):
    kind = appearance.get('meshType', 'StaticMesh')
    if 'meshComponent' in appearance:
        result = _component(actor, (appearance['meshComponent'],), cid, 'appearance.meshComponent')
    elif kind == 'SkeletalMesh':
        result = _component(actor, ('GunBase_grip',), cid, 'appearance.mesh')
    else:
        matches = [e for e in actor['Exports'] if e['ObjectName'].endswith('_GEN_VARIABLE')
                   and (p := _property(e, kind)) is not None and p['Value'] == 0]
        if len(matches) != 1:
            raise ValueError(f'{cid}: specify meshComponent for this native StaticMesh template')
        result = matches[0]
    if _property(result, kind) is None:
        raise ValueError(f'{cid}: {result["ObjectName"]} does not support {kind}')
    return result


def _hide_template_body(actor, component):
    grip = next((item for item in actor['Exports'] if item['ObjectName'] == 'GunBase_grip_GEN_VARIABLE'), None)
    if grip is None or grip is component:
        return
    prop = _property(grip, 'bVisible')
    if prop is None:
        prop = {'$type': 'UAssetAPI.PropertyTypes.Objects.BoolPropertyData, UAssetAPI',
                'Name': 'bVisible', 'Value': False, 'ArrayIndex': 0, 'PropertyGuid': None,
                'IsZero': False, 'PropertyTagFlags': 'None', 'PropertyTypeName': None,
                'PropertyTagExtensions': 'NoExtension'}
        grip['Data'].append(prop)
    else:
        prop['Value'] = False
    add_names(actor, ('bVisible', 'BoolProperty'))


def _show_mesh(component):
    for name, enabled in (('bVisible', True), ('bHiddenInGame', False)):
        prop = _property(component, name)
        if prop is not None:
            prop['Value'] = enabled


def _class_path(row):
    [prop] = [p for p in row['Value'] if p['Name'].startswith('weapon_class_path_')]
    [soft] = prop['Value']
    path = soft['Value']['AssetPath']
    if path['PackageName'] is not None or soft['Value']['SubPathString']:
        raise ValueError('unsupported native weapon class soft path layout')
    return path


def compile_weapon_presentations(registry, bindings, table, verified, read_stock):
    data_rows = {row['Name']: row for row in rows(table)}
    generated, evidence = {}, {}
    for cid, binding in bindings.items():
        record = registry['contents'][cid]
        appearance = record['detail'].get('appearance')
        if appearance is None:
            continue
        mesh = appearance['mesh']
        if mesh not in verified.get(cid, ()):
            raise ValueError(f'{cid}: appearance.mesh requires a verified author asset')
        row = data_rows[str(binding['gunDataRow'])]
        path_field = _class_path(row)
        stock_path = path_field['AssetName']
        match = CLASS_PATH.fullmatch(stock_path)
        if match is None:
            raise ValueError(f'{cid}: unsupported native weapon actor template')
        stock_package, _ = stock_path.rsplit('.', 1)
        scope = asset_namespace(record['provenance']['modId'])
        name = f'BP_Weapon_{record["slot"]}_Visual'
        new_package = f'{scope["unrealRoot"]}/Generated/{name}'
        member = f'{scope["pakRoot"]}/Generated/{name}.uasset'
        source = 'G2_depart/Content/' + stock_package.removeprefix('/Game/') + '.uasset'
        actor = _rename(read_stock(source), stock_package, new_package)
        actor = _rename(actor, match[1], name)
        component = _mesh_component(actor, appearance, cid)
        kind = appearance.get('meshType', 'StaticMesh')
        ref = object_import(actor, mesh, kind)
        _property(component, kind)['Value'] = ref
        _show_mesh(component)
        deps = component['CreateBeforeSerializationDependencies']
        if ref not in deps:
            deps.append(ref)
        [cls] = [e for e in actor['Exports'] if e['ObjectName'] == name + '_C']
        preload = cls['SerializationBeforeSerializationDependencies']
        if ref not in preload:
            preload.append(ref)
        transform = {}
        if kind == 'StaticMesh':
            _hide_template_body(actor, component)
            for field, (prop, axes, default) in TRANSFORMS.items():
                transform[field] = list(appearance.get(field, default))
                _location(actor, component, transform[field], cid, prop, axes)
        if 'meshLocation' in appearance:
            transform['meshLocation'] = appearance['meshLocation']
            _location(actor, component, appearance['meshLocation'], cid)
        mount_components = {}
        for key, coordinates in appearance.get('mounts', {}).items():
            anchor = _component(actor, MOUNTS[key], cid, key)
            _location(actor, anchor, coordinates, cid)
            mount_components[key] = {'component': anchor['ObjectName'], 'location': coordinates}
        class_path = f'{new_package}.{name}_C'
        path_field['AssetName'] = class_path
        add_names(table, (class_path,))
        generated[member] = actor
        evidence[cid] = {'member': member, 'actorClass': class_path, 'mesh': mesh, 'meshType': kind,
                         'meshComponent': component['ObjectName'], 'mounts': mount_components, **transform}
    return generated, evidence


def verify_weapon_presentation(asset, evidence):
    components = {e['ObjectName']: e for e in asset['Exports']}
    if evidence['actorClass'].rsplit('.', 1)[-1] not in components:
        raise ValueError('generated weapon actor class absent on readback')
    component = components[evidence['meshComponent']]
    for field, (name, axes, _) in {**TRANSFORMS, 'meshLocation': ('RelativeLocation', 'XYZ', None)}.items():
        if field in evidence:
            prop = _property(component, name)
            if not prop or any(not math.isclose(float(prop['Value'][0]['Value'][axis]), wanted,
                                               rel_tol=1e-6, abs_tol=1e-6)
                               for axis, wanted in zip(axes, evidence[field], strict=True)):
                raise ValueError(f'{field} changed on readback')
    prop = _property(component, evidence['meshType'])
    if (any(_property(component, flag) is not None and _property(component, flag)['Value'] != expected
            for flag, expected in (('bVisible', True), ('bHiddenInGame', False)))):
        raise ValueError('generated weapon mesh is hidden on readback')
    imports = asset['Imports']
    if prop is None or not -len(imports) <= prop['Value'] < 0:
        raise ValueError('generated weapon mesh reference absent on readback')
    item = imports[-1 - prop['Value']]
    if not -len(imports) <= item['OuterIndex'] < 0:
        raise ValueError('generated weapon mesh outer absent on readback')
    package = imports[-1 - item['OuterIndex']]['ObjectName']
    if f'{package}.{item["ObjectName"]}' != evidence['mesh']:
        raise ValueError('generated weapon mesh changed on readback')
    for mount in evidence['mounts'].values():
        location = _property(components[mount['component']], 'RelativeLocation')['Value'][0]['Value']
        if any(not math.isclose(float(location[key]), wanted, rel_tol=1e-6, abs_tol=1e-6)
               for key, wanted in zip('XYZ', mount['location'], strict=True)):
            raise ValueError('generated weapon mount changed on readback')
