"""Owner-scoped StaticMesh overrides for the stock attachment display table."""

from copy import deepcopy
import re

from .asset_namespace import asset_namespace
from .weapon_id_allocator import rows, value


DISPLAY_TABLE = 'G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_attach_backpack_data.uasset'
PACKAGE = re.compile(r'(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+')
SOFT_OBJECT_PATH = 'UAssetAPI.PropertyTypes.Structs.SoftObjectPathPropertyData, UAssetAPI'


def display_mesh_assets(registry):
    assets = {}
    for cid, record in registry['contents'].items():
        if record['kind'] != 'attachment' or 'displayMesh' not in record['detail']:
            continue
        owner = record['provenance']['modId']
        path = record['detail']['displayMesh']
        scope = asset_namespace(owner)
        prefix = scope['unrealRoot'] + '/'
        if not isinstance(path, str) or not path.startswith(prefix):
            raise ValueError(f'{cid}: displayMesh must be in the attachment owner namespace')
        package, separator, export = path[len(prefix):].rpartition('.')
        if not separator or not PACKAGE.fullmatch(package) or export != package.rsplit('/', 1)[-1]:
            raise ValueError(f'{cid}: displayMesh must be a canonical asset object path')
        assets[cid] = (path, f'{scope["pakRoot"]}/{package}.uasset', owner)
    return assets


def verify_display_mesh(asset, path):
    name = path.rsplit('.', 1)[-1]
    imports = asset['Imports']
    exports = [record for record in asset['Exports']
               if record['ObjectName'] == name and record['OuterIndex'] == 0]
    if len(exports) == 1:
        index = exports[0]['ClassIndex']
        if -len(imports) <= index < 0 and 'RF_Public' in exports[0]['ObjectFlags']:
            cls = imports[-index - 1]
            outer = cls['OuterIndex']
            if (cls['ClassName'] == 'Class' and cls['ObjectName'] == 'StaticMesh'
                    and -len(imports) <= outer < 0
                    and imports[-outer - 1]['ClassName'] == 'Package'
                    and imports[-outer - 1]['ObjectName'] == '/Script/Engine'):
                return
    raise ValueError(f'{path}: displayMesh must be a public native StaticMesh')


def compile_display_table(stock, registry, bindings, verified_meshes):
    asset = deepcopy(stock)
    target = rows(asset)
    by_id = {row['Name']: row for row in target}
    names = asset['NameMap']
    for cid, path in sorted(verified_meshes.items()):
        binding = bindings[cid]
        donor_id = str(binding['donorAttachRow'] if 'donorAttachRow' in binding
                       else registry['contents'][cid]['detail']['donorAttachRow'])
        row_id = str(bindings[cid]['attachRow'])
        if row_id in by_id:
            raise ValueError(f'{cid}: display row {row_id} is already allocated')
        if donor_id not in by_id:
            raise ValueError(f'{cid}: donor {donor_id} has no stock display transform')
        clone = deepcopy(by_id[donor_id])
        clone['Name'] = row_id
        template = value(clone, 'attach_mesh_path')
        if (value(clone, 'attach_mesh') != 0 or len(template) != 1
                or template[0]['$type'] != SOFT_OBJECT_PATH):
            raise ValueError(f'{cid}: donor {donor_id} is not a stock soft-mesh display row')
        reference = template[0]['Value']
        if reference['AssetPath']['PackageName'] is not None or reference['SubPathString']:
            raise ValueError(f'{cid}: unsupported stock display mesh path layout')
        reference['AssetPath']['AssetName'] = path
        target.append(clone)
        by_id[row_id] = clone
        for token in (row_id, path):
            if token not in names:
                names.append(token)
    return asset
