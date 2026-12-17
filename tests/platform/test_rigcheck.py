'''Tests for sdk.owned_presentation.verify_owned_objects.'''

import pytest

from sdk.asset_namespace import asset_namespace
from sdk.owned_presentation import verify_owned_objects


MOD = 'fixture.role'
CID = 'hero'
NS = asset_namespace(MOD)
ROOT = NS['unrealRoot']
PAK = NS['pakRoot']
ENGINE = '/Script/Engine'
RIG = '/Game/Shared/Rig/SK_Mannequin'
OTHER_RIG = '/Game/Other/Rig/SK_Mannequin'


def _object_path(folder, stem, generated=False):
    package = f'{ROOT}/{folder}/{stem}'
    suffix = '_C' if generated else ''
    return f'{package}.{stem}{suffix}'


def _header(path):
    package = path.rsplit('.', 1)[0].removeprefix(ROOT + '/')
    return f'{PAK}/{package}.uasset'


def _import(klass, name, outer=0):
    return {'ClassName': klass, 'ObjectName': name, 'OuterIndex': outer}


def _cooked(path, kind, *, skeleton=RIG, stripped=False):
    leaf = path.rsplit('.', 1)[0].rsplit('/', 1)[-1]
    generated = kind in {'AnimBlueprintGeneratedClass', 'BlueprintGeneratedClass'}
    suffix = '_C' if generated else ''
    imports = [_import('Package', ENGINE), _import('Class', kind, -1)]
    data = []
    if not stripped:
        imports.append(_import('Package', skeleton))
        imports.append(
            _import('Skeleton', skeleton.rsplit('/', 1)[-1] + '_Skeleton', -3)
        )
        prop = 'TargetSkeleton' if kind == 'AnimBlueprintGeneratedClass' else 'Skeleton'
        data.append({'Name': prop, 'Value': -4})
    return {
        'Imports': imports,
        'Exports': [
            {
                'ObjectName': leaf + suffix,
                'OuterIndex': 0,
                'ClassIndex': -2,
                'ObjectFlags': ['RF_Public'],
                'Data': data,
            }
        ],
    }


class _Fixture:
    def __init__(self):
        self.requests = {}
        self.owned = {}

    def add(self, field, path, kind, *, skeleton=RIG, stripped=False):
        self.requests[(MOD, CID, field)] = (path, kind)
        header = _header(path)
        sidecar = header.removesuffix('.uasset') + '.uexp'
        asset = _cooked(path, kind, skeleton=skeleton, stripped=stripped)
        self.owned[header] = (asset, None, MOD)
        self.owned[sidecar] = (None, None, MOD)
        return path


def _run(fixture, *, with_report=False):
    calls = []

    def decode(payload, header, owner):
        calls.append(header)
        return payload

    report = {} if with_report else None
    kwargs = {'rig_report': report} if with_report else {}
    result = verify_owned_objects(fixture.requests, fixture.owned, decode, **kwargs)
    return result, report, calls


def test_matching_mesh_and_animations():
    fixture = _Fixture()
    mesh = fixture.add(
        'meshVariants[0].body', _object_path('Rig', 'SK_Body'), 'SkeletalMesh'
    )
    animation_class = fixture.add(
        'animationClass',
        _object_path('Rig', 'ABP_Hero', generated=True),
        'AnimBlueprintGeneratedClass',
    )
    idle = fixture.add(
        'idleAnimation', _object_path('Rig', 'Idle'), 'AnimSequence'
    )

    result, report, calls = _run(fixture, with_report=True)

    assert result == {CID: {mesh, animation_class, idle}}
    assert report[CID]['status'] == 'MATCH'
    assert report[CID]['fields']['animationClass'] == RIG + '.SK_Mannequin_Skeleton'
    assert report[CID]['fields']['idleAnimation'] == RIG + '.SK_Mannequin_Skeleton'
    assert calls == [_header(mesh), _header(animation_class), _header(idle)]


def test_cross_package_same_leaf_rig_raises():
    fixture = _Fixture()
    fixture.add(
        'meshVariants[0].body',
        _object_path('Rig', 'SK_Body'),
        'SkeletalMesh',
        skeleton=RIG,
    )
    fixture.add(
        'idleAnimation',
        _object_path('Rig', 'Idle'),
        'AnimSequence',
        skeleton=OTHER_RIG,
    )

    with pytest.raises(ValueError):
        _run(fixture, with_report=True)


def test_stripped_skeleton_reference_is_unknown():
    fixture = _Fixture()
    mesh = fixture.add(
        'meshVariants[0].body', _object_path('Rig', 'SK_Body'), 'SkeletalMesh'
    )
    idle = fixture.add(
        'idleAnimation',
        _object_path('Rig', 'Idle'),
        'AnimSequence',
        stripped=True,
    )

    result, report, calls = _run(fixture, with_report=True)

    assert result == {CID: {mesh, idle}}
    assert report[CID]['status'] == 'UNKNOWN'
    assert report[CID]['fields']['idleAnimation'] is None
    assert calls == [_header(mesh), _header(idle)]


def test_repeated_variant_decodes_once():
    fixture = _Fixture()
    mesh = fixture.add(
        'meshVariants[0].body', _object_path('Rig', 'SK_Body'), 'SkeletalMesh'
    )
    fixture.requests[(MOD, CID, 'meshVariants[1].body')] = (mesh, 'SkeletalMesh')

    result, report, calls = _run(fixture)

    assert result == {CID: {mesh}}
    assert report is None
    assert calls == [_header(mesh)]


def test_hair_does_not_determine_body_compatibility():
    fixture = _Fixture()
    fixture.add('meshVariants[0].body', _object_path('Rig', 'Body'), 'SkeletalMesh')
    fixture.add('meshVariants[0].hair1', _object_path('Rig', 'Hair'), 'SkeletalMesh', skeleton=OTHER_RIG)
    fixture.add('idleAnimation', _object_path('Rig', 'Idle'), 'AnimSequence')
    _, report, _ = _run(fixture, with_report=True)
    assert report[CID]['status'] == 'MATCH'
    assert 'meshVariants[0].hair1' not in report[CID]['fields']


@pytest.mark.parametrize('ref', [0, True, -30, -2, 40, None])
def test_invalid_reference_never_falls_back_to_an_unrelated_import(ref):
    fixture = _Fixture()
    fixture.add('meshVariants[0].body', _object_path('Rig', 'Body'), 'SkeletalMesh')
    path = fixture.add('idleAnimation', _object_path('Rig', 'Idle'), 'AnimSequence')
    fixture.owned[_header(path)][0]['Exports'][0]['Data'][0]['Value'] = ref
    _, report, _ = _run(fixture, with_report=True)
    assert report[CID]['status'] == 'UNKNOWN'


def test_local_skeleton_uses_the_owning_package():
    fixture = _Fixture()
    fixture.add('meshVariants[0].body', _object_path('Rig', 'Body'), 'SkeletalMesh',
                skeleton=f'{ROOT}/Rig/Idle')
    path = fixture.add('idleAnimation', _object_path('Rig', 'Idle'), 'AnimSequence')
    asset = fixture.owned[_header(path)][0]
    asset['Imports'].append(_import('Class', 'Skeleton', -1))
    asset['Exports'].append({'OuterIndex': 0, 'ClassIndex': -5, 'ObjectName': 'Idle_Skeleton'})
    asset['Exports'][0]['Data'][0]['Value'] = 2
    _, report, _ = _run(fixture, with_report=True)
    assert report[CID]['status'] == 'MATCH'


@pytest.mark.parametrize('mode', ['match', 'mismatch', 'missing', 'foreign'])
def test_view_arms_have_an_independent_owned_rig(mode):
    fixture = _Fixture()
    fixture.add('meshVariants[0].body', _object_path('Body', 'Body'), 'SkeletalMesh')
    fixture.add('idleAnimation', _object_path('Body', 'Idle'), 'AnimSequence')
    for key, stem, kind in [('mesh', 'Arms', 'SkeletalMesh'), ('idleAnimation', 'Pose', 'AnimSequence')]:
        name = 'OtherRig' if mode == 'mismatch' and key == 'idleAnimation' else 'ArmRig'
        rig = _object_path('View', name)
        path = fixture.add('firstPersonArms.' + key, _object_path('View', stem), kind,
                           skeleton=rig.split('.')[0], stripped=mode == 'missing')
        if mode != 'missing':
            fixture.owned[_header(path)][0]['Imports'][-1]['ObjectName'] = name
        header = _header(rig)
        fixture.owned[header] = (_cooked(rig, 'Skeleton', stripped=True), None, MOD)
        fixture.owned[header[:-7] + '.uexp'] = (None, None, 'foreign' if mode == 'foreign' else MOD)
    if mode == 'match':
        verified, report, _ = _run(fixture, with_report=True)
        with pytest.raises(ValueError, match='equipmentSocket'):
            verify_owned_objects(fixture.requests, fixture.owned, lambda asset, *args: asset,
                                 arm_sockets={CID: 'MissingSocket'})
        assert len(verified[CID]) == 4
        assert report[CID]['status'] == 'MATCH'
    else:
        with pytest.raises(ValueError, match='firstPersonArms'):
            _run(fixture)


@pytest.mark.parametrize('mode', ['match','mismatch','missing'])
def test_montages_require_matching_body_and_class(mode):
    fixture = _Fixture()
    fixture.add('meshVariants[0].body', _object_path('Body', 'Body'), 'SkeletalMesh')
    fixture.add('animationClass', _object_path('Body', 'ABP', True), 'AnimBlueprintGeneratedClass')
    fixture.add('actionMontages.fire', _object_path('Body', 'AM'), 'AnimMontage',
                skeleton=OTHER_RIG if mode == 'mismatch' else RIG, stripped=mode == 'missing')
    if mode == 'match':
        assert _run(fixture, with_report=True)[1][CID]['status'] == 'MATCH'
    else:
        with pytest.raises(ValueError, match='rig mismatch|unresolved'):
            _run(fixture, with_report=True)
