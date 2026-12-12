'''Sentinel tests for cooked character profile switch operands.

Both the action comparator operand builder and the player support helper must
emit one explicit EX_SwitchValue: stock identities 0..5, custom ordinals routed
to donors, and the trailing UE enum MAX identity case.
'''
from copy import deepcopy

import pytest

from scripts.sdk_cooked_character_actions import _profile_operand
from scripts.sdk_cooked_character_player_support import _profile

PREFIX = 'UAssetAPI.Kismet.Bytecode.Expressions.'
SWITCH_TYPE = PREFIX + 'EX_SwitchValue, UAssetAPI'
BYTE_TYPE = PREFIX + 'EX_ByteConst, UAssetAPI'

BUILDERS = (_profile_operand, _profile)

INDEX = {
    'Variable': {'New': {'Path': ['character_type'], 'ResolvedOwner': 17}},
    'UnrelatedDefaultTerm': {'Nested': [1, 2, 3]},
}

PROFILES = (
    {6: 0, 7: 4},
    {9: 2},
    {254: 5},
)


def expected_cases(profiles):
    mapping = {**{i: i for i in range(6)}, **profiles}
    sentinel = max(mapping) + 1
    mapping[sentinel] = sentinel
    return mapping


def switch_cases(switch):
    assert isinstance(switch, dict)
    cases = switch['Cases']
    assert isinstance(cases, list)
    result = {}
    for case in cases:
        assert isinstance(case, dict)
        index = case['CaseIndexValueTerm']
        term = case['CaseTerm']
        assert isinstance(index, dict) and isinstance(term, dict)
        assert type(index['Value']) is int
        assert type(term['Value']) is int
        assert index['$type'] == BYTE_TYPE
        assert term['$type'] == BYTE_TYPE
        assert index['Value'] not in result
        result[index['Value']] = term['Value']
    return result


@pytest.mark.parametrize('build', BUILDERS, ids=('actions', 'player_support'))
@pytest.mark.parametrize('profiles', PROFILES, ids=('dense_6_7', 'sparse_9', 'sparse_254'))
def test_profile_switch_is_identity_preserving_with_enum_max(build, profiles):
    index = deepcopy(INDEX)
    profile_map = dict(profiles)
    index_before = deepcopy(index)
    profiles_before = deepcopy(profile_map)

    switch = build(index, profile_map)

    assert switch['$type'] == SWITCH_TYPE
    assert switch['EndGotoOffset'] == 0
    assert switch['IndexTerm'] == index_before
    assert switch['IndexTerm'] is not index
    assert switch['DefaultTerm'] == index_before
    assert switch['DefaultTerm'] is not index
    assert switch['IndexTerm'] is not switch['DefaultTerm']

    mapping = expected_cases(profiles)
    sentinel = max([5, *profiles]) + 1
    assert sentinel == max(mapping)
    assert mapping[sentinel] == sentinel

    cases = switch_cases(switch)
    assert list(cases) == sorted(mapping)
    assert cases == mapping
    assert [cases[i] for i in range(6)] == list(range(6))
    for ordinal, donor in profiles.items():
        assert 6 <= ordinal <= 254
        assert cases[ordinal] == donor

    assert len(switch['Cases']) == 6 + len(profiles) + 1
    assert index == index_before
    assert profile_map == profiles_before
