import base64
import struct

import pytest
import scripts.sdk_mesh_slots as mesh


def _static(pairs):
    values = [{"Value": [{"Name": "MaterialSlotName", "Value": name},
                         {"Name": "MaterialInterface", "Value": ref}]} for name, ref in pairs]
    return {"Data": [{"Name": "StaticMaterials", "Value": values}]}

def _skel(pairs, count=None):
    b = bytearray([1] + [0] * 29) + struct.pack("<i", len(pairs) if count is None else count)
    for r, i in pairs:
        b += struct.pack("<iiiiii", r, i, 0, 0, 1, 0) + struct.pack("<4f", 0, 0, 0, 0)
    return base64.b64encode(bytes(b)).decode()


def _fixture(names):
    deps = []
    return {"NameMap": names, "Imports": [{"ClassName": "Material"}] * 4}, deps


def test_bind_staticmesh():
    asset, deps = _fixture(["Body", "Glass"])
    export = _static([("Body", -3), ("Glass", -4)])
    export["CreateBeforeSerializationDependencies"] = deps
    assert mesh.slots(asset, export, "StaticMesh") == {"Body": -3, "Glass": -4}
    mesh.bind(asset, export, "StaticMesh", {"Glass": ("/Game/M/Glass.Glass", "Material")})
    after = mesh.slots(asset, export, "StaticMesh")
    assert after["Body"] == -3 and after["Glass"] == -6 and -6 in deps


def test_bind_skeletalmesh():
    asset, deps = _fixture(["Body", "Glass"])
    export = {"Extras": _skel([(-3, 0), (-4, 1)]), "CreateBeforeSerializationDependencies": deps}
    assert mesh.slots(asset, export, "SkeletalMesh") == {"Body": -3, "Glass": -4}
    mesh.bind(asset, export, "SkeletalMesh", {"Body": ("/Game/M/Body.Body", "MaterialInstanceConstant")})
    assert mesh.slots(asset, export, "SkeletalMesh")["Body"] == -6


def test_missing_slot():
    asset, deps = _fixture(["Body"])
    export = {"Extras": _skel([(-3, 0)]), "CreateBeforeSerializationDependencies": deps}
    with pytest.raises(ValueError):
        mesh.bind(asset, export, "SkeletalMesh", {"Nope": ("/Game/M/Nope", "Material")})


def test_duplicate_slot():
    asset, deps = _fixture(["Body", "Body"])
    export = _static([("Body", -3), ("Body", -4)])
    with pytest.raises(ValueError):
        mesh.slots(asset, export, "StaticMesh")


def test_truncated_extras():
    asset, deps = _fixture(["Body"])
    blob = _skel([(-3, 0)], count=2)
    export = {"Extras": blob, "CreateBeforeSerializationDependencies": deps}
    with pytest.raises(ValueError):
        mesh.slots(asset, export, "SkeletalMesh")


def test_owner_scoped_defaults_and_readback():
    from sdk.asset_namespace import asset_namespace
    from sdk.mesh_materials import collect_materials, prepare_materials, verify_materials

    owner = 'sample.mod'
    ns = asset_namespace(owner)
    root = ns['unrealRoot'] + '/'
    path = root + 'Shape.Shape'
    material = root + 'Finish.Finish'
    item = {'kind': 'attachment', 'provenance': {'modId': owner},
            'detail': {'displayMesh': path, 'meshMaterials': {path: {'Outer': material}}}}
    contents = {'first': item}
    rules = collect_materials(contents)
    owned, assets = {}, {}
    for stem, kind in [('Shape', 'StaticMesh'), ('Finish', 'Material')]:
        key = ns['pakRoot'] + '/' + stem
        for ext in ('.uasset', '.uexp'):
            owned[key + ext] = ('pak', 'digest', owner)
        export = dict(ObjectName=stem, OuterIndex=0, ClassIndex=-2, ObjectFlags='RF_Public',
                      CreateBeforeSerializationDependencies=[])
        if stem == 'Shape':
            export.update(_static([('Outer', 0), ('Inner', 0)]))
        assets[key + '.uasset'] = dict(
            Exports=[export], NameMap=[],
            Imports=[dict(ClassName='Package', ObjectName='/Script/Engine'),
                     dict(ClassName='Class', ObjectName=kind, OuterIndex=-1)])

    def decode(pak, member, author):
        assert author == owner
        return assets[member]

    meshes, plans = prepare_materials(contents, rules, owned, decode)
    key, = plans
    verify_materials(meshes[key], plans[key])
    assert mesh.slots(meshes[key], meshes[key]['Exports'][0], 'StaticMesh')['Inner'] == 0
    meshes[key]['Exports'][0]['CreateBeforeSerializationDependencies'].clear()
    with pytest.raises(ValueError, match='dependency'):
        verify_materials(meshes[key], plans[key])
    for bad in [root + 'Shape.Shape', '/Game/Other/M.M', root + 'Missing.Missing']:
        with pytest.raises(ValueError):
            prepare_materials(contents, {'first': {path: {'Outer': bad}}}, owned, decode)
    with pytest.raises(ValueError, match='registered mesh'):
        prepare_materials(contents, {'first': {material: {'Outer': material}}}, owned, decode)
