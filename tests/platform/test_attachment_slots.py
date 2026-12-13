import pytest

from sdk.attachment_data_adapter import choose_attachment_donor


def row(index, slot, *, gun='rifle', scripted=False):
    return {'Name': str(index), 'Value': [
        {'Name': 'attach_type_class', 'Value': f'MP_weapon_attach_type_Enum::NewEnumerator{slot}'},
        {'Name': 'gun_type_class', 'Value': gun},
        {'Name': 'attach_only_script', 'Value': False},
        {'Name': 'attach_have_script', 'Value': scripted},
    ]}


def test_semantic_slot_selects_matching_non_scripted_donor():
    rows = {r['Name']: r for r in (row(12, 6), row(2, 6, scripted=True),
                                  row(5, 6, gun='pistol'), row(3, 4), row(9, 6))}
    assert choose_attachment_donor(rows, 'rifle', {'slot': 'muzzle'}, 'test:a') == (
        9, 'MP_weapon_attach_type_Enum::NewEnumerator6',
    )


def test_explicit_donor_must_match_slot_but_legacy_still_works():
    rows = {'3': row(3, 4), '9': row(9, 6)}
    assert choose_attachment_donor(rows, 'rifle', {'donorAttachRow': 3}, 'test:a')[0] == 3
    with pytest.raises(ValueError, match='muzzle'):
        choose_attachment_donor(rows, 'rifle', {'slot': 'muzzle', 'donorAttachRow': 3}, 'test:a')
    with pytest.raises(ValueError, match='no stock donor'):
        choose_attachment_donor(rows, 'rifle', {'slot': 'scope'}, 'test:a')


def test_equipped_transform_is_optional_and_requires_a_mesh():
    from sdk.attachment_data_adapter import _detail
    detail = dict(weaponId='sample:weapon/item', displayName='Sample', description='Example',
                  researchPoints=10, slot='scope', equippedTransform={'meshLocation': [0, 0, 0]})
    with pytest.raises(ValueError, match='equippedMesh'):
        _detail('item', {'detail': detail}, None)
    detail['equippedMesh'] = '/Game/View.View'
    assert _detail('item', {'detail': detail}, None)['slot'] == 'scope'
    for invalid in ({}, {'meshRotation': [1, 2]}, {'meshScale': [0, 1, 1]},
                    {'meshLocation': [1, float('nan'), 1]}, {'other': [1, 2, 3]}):
        detail['equippedTransform'] = invalid
        with pytest.raises(ValueError):
            _detail('item', {'detail': detail}, None)
