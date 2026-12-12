import pytest

from sdk.weapon_presentation import weapon_presentation_requests


def registration(appearance):
    return {'contents': {'example.owned:weapon/carbine': {
        'kind': 'weapon', 'slot': 1, 'provenance': {'modId': 'example.owned'},
        'detail': {'appearance': appearance},
    }}}


def test_appearance_collects_static_asset_and_normalizes_mount_contract():
    mesh = '/Game/G2SDK/placeholder/Carbine.Carbine'
    declaration = {'mesh': mesh, 'meshType': 'StaticMesh',
                   'mounts': {'muzzle': [20, 0, 2]}}
    assert list(weapon_presentation_requests(registration(declaration)).values()) == [(mesh, 'StaticMesh')]
    declaration['mounts']['unknown'] = [0, 0, 0]
    with pytest.raises(ValueError, match='mount'):
        weapon_presentation_requests(registration(declaration))


def test_custom_mesh_clears_native_template_visibility_flags():
    from sdk.weapon_presentation import _show_mesh

    component = {'Data': [{'Name': 'bVisible', 'Value': False},
                          {'Name': 'bHiddenInGame', 'Value': True}]}
    _show_mesh(component)
    assert [prop['Value'] for prop in component['Data']] == [True, False]
