'''Contract tests for scripts.sdk_cooked_view_bones.validate_bone_name.'''

from __future__ import annotations

import pytest

from scripts.sdk_cooked_view_bones import validate_bone_name


VALID_BONE_NAMES = [
    'A',
    'a',
    '_',
    'root',
    'Root',
    '_Root',
    'bone_01',
    'BoneName',
    'A0',
    '_0',
    'A' * 64,
    '_' * 64,
    'A' * 63,
    'NoneBone',
    'none_bone',
    'NONE_01',
    '_None',
]


@pytest.mark.parametrize('name', VALID_BONE_NAMES)
def test_valid_bone_name_returns_same_string(name: str) -> None:
    result = validate_bone_name(name)
    assert result == name
    assert isinstance(result, str)


@pytest.mark.parametrize(
    'name',
    [
        '',
        ' ',
        '  ',
        '\t',
        '\n',
        '\r',
        '\r\n',
        ' root',
        'root ',
        ' root ',
        'ro ot',
        '\troot',
        'root\t',
        '\nroot',
        'root\n',
        'root\r\n',
    ],
)
def test_whitespace_and_empty_names_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


@pytest.mark.parametrize(
    'name',
    [
        '\x00',
        'ro\x00ot',
        '\x01',
        'root\x1f',
        '\x7f',
        '\x07root',
        'root\x0b',
        '\x1b[31m',
    ],
)
def test_ascii_control_characters_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


@pytest.mark.parametrize(
    'name',
    [
        'A' * 65,
        '_' * 65,
        'a' * 65,
        'A' * 100,
        'Bone' * 17,
    ],
)
def test_names_longer_than_64_characters_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


@pytest.mark.parametrize(
    'name',
    [
        'böne',
        'Böne',
        '骨',
        'root骨',
        'r\u00f6ot',
        'root\u00a0',
        'root\u200b',
        'ＲＯＯＴ',
        'root😀',
        'e\u0301',
        'root١',
        'Ａ',
    ],
)
def test_non_ascii_names_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


@pytest.mark.parametrize(
    'name',
    ['None', 'none', 'NONE', 'NoNe', 'nOnE'],
)
def test_reserved_name_none_is_rejected_case_insensitively(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


@pytest.mark.parametrize(
    'name',
    [
        '0',
        '1root',
        '9Bone',
        '-root',
        '.root',
        'root-bone',
        'root.bone',
        'root bone',
        'root/bone',
        'root:1',
        'root!',
        '$root',
        'root()',
        'root,1',
    ],
)
def test_invalid_first_characters_and_punctuation_are_rejected(name: str) -> None:
    with pytest.raises(ValueError):
        validate_bone_name(name)


def test_camera_and_short_label_are_opt_in():
    from sdk.character_stock_build import _profiles
    import pytest
    d = dict(displayName='Player Name', actionProfile='aya', hudName='UNIT',
             meshVariants=[{'body': 'sample'}], firstPersonAnchor='head_cam')
    registry = {'contents': {'c': {'kind': 'character', 'detail': d}}}
    assert _profiles(registry) == {'c': 'aya'}
    for value in ('', '   ', 'x'*13, 'a\nb', None, 2):
        with pytest.raises(ValueError, match='hudName'):
            _profiles({'contents': {'c': {'kind': 'character', 'detail': dict(d, hudName=value)}}})
    del d['meshVariants']
    with pytest.raises(ValueError, match='meshVariants'):
        _profiles(registry)


def test_visibility_only_selects_requested_ordinals():
    from scripts.sdk_cooked_view_bones import _enabled, C
    expr = _enabled({'index': 1}, {'6': False, '7': True})
    cases = {c['CaseIndexValueTerm']['Value']: C.type_name(c['CaseTerm']) for c in expr['Cases']}
    assert cases == {i: 'EX_True' if i == 7 else 'EX_False' for i in range(9)}
    assert C.type_name(expr['DefaultTerm']) == 'EX_False'
