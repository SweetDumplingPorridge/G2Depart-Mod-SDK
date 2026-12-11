"""Copy import handles while preserving their complete owner chain."""
from copy import deepcopy


def add_names(asset, names):
    asset['NameMap'].extend(name for name in dict.fromkeys(names) if name not in asset['NameMap'])


def object_import(asset, object_path, kind):
    """Import a verified object using the same package/object shape as retail."""
    package, name = object_path.rsplit('.', 1)

    def add(object_name, outer, class_name, class_package):
        item = {'$type': 'UAssetAPI.Import, UAssetAPI', 'ObjectName': object_name,
                'OuterIndex': outer, 'ClassName': class_name, 'ClassPackage': class_package,
                'PackageName': None, 'bImportOptional': False}
        if item not in asset['Imports']:
            asset['Imports'].append(item)
        add_names(asset, (object_name, class_name, class_package))
        return -asset['Imports'].index(item) - 1

    return add(name, add(package, 0, 'Package', '/Script/CoreUObject'),
               kind, '/Script/Engine')


def texture_import(asset, object_path):
    return object_import(asset, object_path, 'Texture2D')


def remap_import(asset, donor, index):
    if not index:
        return 0
    if not -len(donor['Imports']) <= index < 0:
        raise ValueError('native widget refers to an invalid donor import')
    item = deepcopy(donor['Imports'][-index - 1])
    item['OuterIndex'] = remap_import(asset, donor, item['OuterIndex'])
    add_names(asset, (item['ObjectName'], item['ClassName'], item['ClassPackage']))
    if item not in asset['Imports']:
        asset['Imports'].append(item)
    return -asset['Imports'].index(item) - 1
