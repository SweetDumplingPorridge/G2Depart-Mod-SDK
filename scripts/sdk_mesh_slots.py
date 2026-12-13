"""UE4.27 cooked slot references. Preserve imported names, LOD mapping and UV data."""
import base64
import struct

from scripts.sdk_cooked_imports import object_import


def _field(fields, name):
    found = [p for p in fields if p['Name'] == name]
    if len(found) != 1:
        raise ValueError(f'expected one {name} field')
    return found[0]


def _layout(asset, export, kind):
    fields = {}
    raw = None
    if kind == 'StaticMesh':
        for slot in _field(export['Data'], 'StaticMaterials')['Value']:
            name = _field(slot['Value'], 'MaterialSlotName')['Value']
            fields.setdefault(name, []).append(_field(slot['Value'], 'MaterialInterface'))
    elif kind == 'SkeletalMesh':
        # Cooked 4.27 strip flags, bounds, then TArray<FSkeletalMaterial>.
        raw = bytearray(base64.b64decode(export['Extras'], validate=True))
        if len(raw) < 34 or raw[:2] != b'\x01\x00':
            raise ValueError('unsupported skeletal material header')
        count, = struct.unpack_from('<i', raw, 30)
        if not 0 < count <= (len(raw) - 34) // 40:
            raise ValueError('invalid skeletal material count')
        for pos in range(34, 34 + count * 40, 40):
            ref, index, number, flags, initialized, override = struct.unpack_from('<6i', raw, pos)
            if (not 0 <= index < len(asset['NameMap']) or number or flags
                    or initialized not in (0, 1) or override not in (0, 1)):
                raise ValueError('unsupported cooked skeletal slot layout')
            fields.setdefault(asset['NameMap'][index], []).append({'Value': ref, 'offset': pos})
    else:
        raise ValueError('expected StaticMesh or SkeletalMesh')
    if not fields or len({n.casefold() for n in fields}) != len(fields):
        raise ValueError('missing or ambiguous material slots')
    for name, items in fields.items():
        if not name or name.casefold() == 'none' or len(items) != 1:
            raise ValueError(f'ambiguous material slot {name}')
        ref = items[0]['Value']
        if type(ref) is not int or not -len(asset['Imports']) <= ref <= 0:
            raise ValueError(f'invalid material index for {name}')
        if ref and asset['Imports'][-ref - 1]['ClassName'] not in ('Material', 'MaterialInstanceConstant'):
            raise ValueError(f'unexpected material type for {name}')
    return raw, {name: values[0] for name, values in fields.items()}


def slots(asset, export, kind):
    return {name: item['Value'] for name, item in _layout(asset, export, kind)[1].items()}


def bind(asset, export, kind, bindings):
    raw, fields = _layout(asset, export, kind)
    if not bindings or bindings.keys() - fields.keys():
        raise ValueError(f'expected named slots from {list(fields)}')
    deps = export['CreateBeforeSerializationDependencies']
    for name, (path, cls) in sorted(bindings.items()):
        ref = object_import(asset, path, cls)
        if ref not in deps:
            deps.append(ref)
        if raw is None:
            fields[name]['Value'] = ref
        else:
            struct.pack_into('<i', raw, fields[name]['offset'], ref)
    if raw is not None:
        export['Extras'] = base64.b64encode(raw).decode('ascii')
