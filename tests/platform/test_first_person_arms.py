import pytest

from sdk.character_stock_build import character_presentation_requests


CID = 'example:character/test'
MOD = 'example'
BASE = {'displayName': 'Test', 'actionProfile': 'aya'}
ARMS = {'mesh': 'mesh', 'idleAnimation': 'idle'}


def _registry(detail, *, cid=CID, mod_id=MOD, kind='character'):
    return {'contents': {cid: {
        'kind': kind,
        'provenance': {'modId': mod_id},
        'detail': detail,
    }}}


def _detail(**extra):
    detail = dict(BASE)
    detail.update(extra)
    return detail


def test_first_person_arms_requests_are_typed_and_keyed():
    registry = _registry(_detail(
        meshVariants=[{'body': 'a'}] * 3,
        firstPersonAnchor='head',
        firstPersonArms=dict(ARMS),
    ))
    requests = character_presentation_requests(registry)

    assert requests[(MOD, CID, 'firstPersonArms.mesh')] == ('mesh', 'SkeletalMesh')
    assert requests[(MOD, CID, 'firstPersonArms.idleAnimation')] == ('idle', 'AnimSequence')
    assert requests[(MOD, CID, 'meshVariants[0].body')] == ('a', 'SkeletalMesh')
    assert requests[(MOD, CID, 'meshVariants[2].body')] == ('a', 'SkeletalMesh')
    assert set(requests) == {
        (MOD, CID, 'firstPersonArms.mesh'),
        (MOD, CID, 'firstPersonArms.idleAnimation'),
        (MOD, CID, 'meshVariants[0].body'),
        (MOD, CID, 'meshVariants[1].body'),
        (MOD, CID, 'meshVariants[2].body'),
    }


@pytest.mark.parametrize(('detail', 'message'), [
    (
        _detail(meshVariants=[{'body': 'a'}] * 3, firstPersonArms=dict(ARMS)),
        'firstPersonArms requires firstPersonAnchor',
    ),
    (
        _detail(meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
                firstPersonArms={'mesh': 'mesh'}),
        'firstPersonArms requires mesh and idleAnimation',
    ),
    (
        _detail(meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
                firstPersonArms={'idleAnimation': 'idle'}),
        'firstPersonArms requires mesh and idleAnimation',
    ),
    (
        _detail(meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
                firstPersonArms={'mesh': 'mesh', 'idleAnimation': 'idle', 'extra': True}),
        'firstPersonArms requires mesh and idleAnimation',
    ),
    (
        _detail(meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
                firstPersonArms=['mesh', 'idle']),
        'firstPersonArms requires mesh and idleAnimation',
    ),
    (
        _detail(firstPersonAnchor='head', firstPersonArms=dict(ARMS)),
        'firstPersonAnchor requires owned meshVariants',
    ),
])
def test_malformed_first_person_declarations_raise(detail, message):
    with pytest.raises(ValueError, match=message):
        character_presentation_requests(_registry(detail))


@pytest.mark.parametrize('detail', [None, [], 'character', 7])
def test_non_mapping_detail_is_rejected(detail):
    with pytest.raises(ValueError):
        character_presentation_requests(_registry(detail))


def test_missing_detail_is_rejected():
    registry = {'contents': {CID: {
        'kind': 'character',
        'provenance': {'modId': MOD},
    }}}
    with pytest.raises(ValueError):
        character_presentation_requests(registry)


def test_all_optional_presentation_fields_may_be_omitted():
    assert character_presentation_requests(_registry(_detail())) == {}


def test_anchor_without_arms_is_accepted():
    requests = character_presentation_requests(_registry(_detail(
        meshVariants=[{'body': 'a'}] * 3,
        firstPersonAnchor='head',
    )))
    assert requests == {
        (MOD, CID, 'meshVariants[0].body'): ('a', 'SkeletalMesh'),
        (MOD, CID, 'meshVariants[1].body'): ('a', 'SkeletalMesh'),
        (MOD, CID, 'meshVariants[2].body'): ('a', 'SkeletalMesh'),
    }


RIGGED_ARMS = {
    'mesh': ARMS['mesh'],
    'animationClass': '/Game/Arms/ABP_FirstPersonArms.ABP_FirstPersonArms_C',
    'equipmentSocket': 'hand_r_equipment',
}


def test_first_person_arms_animation_class_and_equipment_socket():
    requests = character_presentation_requests(_registry(_detail(
        meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
        firstPersonArms=dict(RIGGED_ARMS),
    )))
    assert requests[MOD, CID, 'firstPersonArms.animationClass'] == (
        RIGGED_ARMS['animationClass'], 'AnimBlueprintGeneratedClass')
    assert (MOD, CID, 'firstPersonArms.equipmentSocket') not in requests
    assert (MOD, CID, 'firstPersonArms.idleAnimation') not in requests


@pytest.mark.parametrize('extra', [{'idleAnimation': 'clip'}, {'equipmentSocket': 'None'},
                                    {'equipmentSocket': 'a/b'}, {'equipmentSocket': 42}])
def test_arm_animation_mode_and_socket_validation(extra):
    with pytest.raises(ValueError):
        character_presentation_requests(_registry(_detail(
            meshVariants=[{'body': 'a'}] * 3, firstPersonAnchor='head',
            firstPersonArms={**RIGGED_ARMS, **extra},
        )))
