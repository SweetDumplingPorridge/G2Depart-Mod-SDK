"""Bind owned attachment meshes in the weapon's native mounted Actor path."""

from scripts.sdk_cooked_imports import add_names, object_import

from .asset_namespace import asset_namespace
from .attachment_data_adapter import ATTACHMENT_SLOTS
from .weapon_id_allocator import rows, value
from .weapon_presentation import (CLASS_PATH, TRANSFORMS, _location, _property, _rename,
                                  _show_mesh, verify_weapon_presentation)


COMPONENTS = {
    'laser': ('SM_LaserSight',), 'grip': ('grip',), 'magazine': ('Mag_SM',),
    'scope': ('SM_Scope',), 'muzzle': ('SM_Mullze', 'SM_Muzzle'),
}


def select_mesh(actor, slot, explicit, cid):
    imports = actor['Imports']
    available = []
    for export in actor['Exports']:
        index = export['ClassIndex']
        if (export['ObjectName'].endswith('_GEN_VARIABLE') and -len(imports) <= index < 0
                and imports[-index - 1]['ClassName'] == 'Class'
                and imports[-index - 1]['ObjectName'] == 'StaticMeshComponent'):
            available.append(export)
    names = {name + '_GEN_VARIABLE' for name in ((explicit,) if explicit else COMPONENTS.get(slot, ()))}
    candidates = [item for item in available if item['ObjectName'] in names]
    if not candidates and not explicit:
        candidates = [item for item in available if _property(item, 'StaticMesh') is not None]
    if len(candidates) != 1:
        raise ValueError(f'{cid}: equippedMeshComponent must select one native StaticMeshComponent')
    return candidates[0]


def equipped_mesh_requests(registry):
    requests = {}
    for cid, record in registry['contents'].items():
        detail = record['detail']
        if record['kind'] != 'attachment' or 'equippedMesh' not in detail:
            continue
        requests[record['provenance']['modId'], cid, 'equippedMesh'] = detail['equippedMesh'], 'StaticMesh'
    return requests


def _path(row):
    [prop] = value(row, 'attach_actor_class_path')
    soft = prop['Value']
    if soft['AssetPath']['PackageName'] is not None or soft['SubPathString']:
        raise ValueError('unsupported native attachment class soft path layout')
    return soft['AssetPath']


def compile_equipped_attachments(registry, bindings, table, verified, read_stock):
    generated, evidence = {}, {}
    by_row = {row['Name']: row for row in rows(table)}
    slots = {enum: slot for slot, enum in ATTACHMENT_SLOTS.items()}
    for cid, binding in bindings.items():
        record = registry['contents'][cid]
        detail = record['detail']
        if 'equippedMesh' not in detail:
            continue
        mesh = detail['equippedMesh']
        if mesh not in verified.get(cid, ()):
            raise ValueError(f'{cid}: equippedMesh requires a verified author asset')
        path = _path(by_row[str(binding['attachRow'])])
        template = path['AssetName']
        match = CLASS_PATH.fullmatch(template)
        if match is None:
            raise ValueError(f'{cid}: equippedMesh requires a native attachment Actor template')
        stock, _ = template.rsplit('.', 1)
        scope = asset_namespace(record['provenance']['modId'])
        name = f'BP_Attachment_{record["slot"]}_Visual'
        package = f'{scope["unrealRoot"]}/Generated/{name}'
        member = f'{scope["pakRoot"]}/Generated/{name}.uasset'
        actor = _rename(read_stock('G2_depart/Content/' + stock.removeprefix('/Game/') + '.uasset'), stock, package)
        actor = _rename(actor, match[1], name)
        component = select_mesh(actor, slots[binding['slotEnum']], detail.get('equippedMeshComponent'), cid)
        mesh_ref = object_import(actor, mesh, 'StaticMesh')
        prop = _property(component, 'StaticMesh')
        if prop is None:
            prop = {'$type': 'UAssetAPI.PropertyTypes.Objects.ObjectPropertyData, UAssetAPI',
                    'Name': 'StaticMesh', 'ArrayIndex': 0, 'PropertyGuid': None, 'IsZero': False,
                    'PropertyTagFlags': 'None', 'PropertyTypeName': None, 'PropertyTagExtensions': 'NoExtension'}
            component['Data'].append(prop)
            add_names(actor, ('StaticMesh', 'ObjectProperty'))
        prop['Value'] = mesh_ref
        _show_mesh(component)
        transform = detail.get('equippedTransform', {})
        for field, (prop_name, axes, _) in {**TRANSFORMS, 'meshLocation': ('RelativeLocation', 'XYZ', None)}.items():
            if field in transform:
                _location(actor, component, transform[field], cid, prop_name, axes)
        [owner] = [export for export in actor['Exports'] if export['ObjectName'] == name + '_C']
        component['CreateBeforeSerializationDependencies'].append(mesh_ref)
        owner['SerializationBeforeSerializationDependencies'].append(mesh_ref)
        path['AssetName'] = f'{package}.{name}_C'
        add_names(table, (path['AssetName'],))
        generated[member] = actor
        evidence[cid] = {'member': member, 'actorClass': path['AssetName'], 'mesh': mesh, 'meshType': 'StaticMesh',
                         'meshComponent': component['ObjectName'], 'mounts': {}, **transform}
        verify_weapon_presentation(actor, evidence[cid])
    return generated, evidence
