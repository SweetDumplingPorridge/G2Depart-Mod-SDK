import pytest

from sdk.talent_unlocks import bind_unlock_conditions, evaluate_unlock, validate_unlock


STORY = {'type': 'story-milestone', 'quest': 13}
QUEST = {'type': 'quest-complete', 'quest': 'example.daily:daily-quest/patrol'}
ACHIEVEMENT = {'type': 'achievement-unlocked', 'index': 20}
CUSTOM = {'type': 'custom', 'id': 'example.recon:condition/recon-ready'}
RULE = {'type': 'all', 'conditions': [
    STORY, QUEST, {'type': 'any', 'conditions': [ACHIEVEMENT, CUSTOM]},
]}


@pytest.mark.parametrize(('states', 'expected'), [
    ((True, True, False, True), True),
    ((True, True, True, None), True),
    ((True, False, True, True), False),
    ((True, True, False, False), False),
    ((True, True, False, None), None),
])
def test_rule_combines_native_and_custom_state(states, expected):
    facts = dict(zip((c['type'] for c in (STORY, QUEST, ACHIEVEMENT, CUSTOM)), states))
    assert evaluate_unlock(validate_unlock(RULE), lambda condition: facts[condition['type']]) is expected


@pytest.mark.parametrize('bad', [
    {'type': 'all', 'conditions': []},
    {'type': 'story-milestone', 'quest': True},
    {'type': 'achievement-unlocked', 'index': -1},
    {'type': 'quest-complete', 'quest': 'example.recon:talent/not-a-quest'},
    {'type': 'custom', 'id': 'recon-ready'},
    {'type': 'custom', 'id': 'example.recon:condition/recon-ready', 'default': True},
])
def test_malformed_rules_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_unlock(bad)


def test_author_condition_binds_to_custom_map_rule():
    mapping = {CUSTOM['id']: {'type': 'map-is', 'name': 'MP_036_HV_main'}}
    rule = bind_unlock_conditions(CUSTOM, mapping)
    assert rule == mapping[CUSTOM['id']]
    assert evaluate_unlock(rule, lambda leaf: leaf['name'] == 'MP_036_HV_main') is True


def test_missing_or_cyclic_author_condition_is_rejected():
    with pytest.raises(ValueError, match='unregistered'):
        bind_unlock_conditions(CUSTOM, {})
    with pytest.raises(ValueError, match='cycle'):
        bind_unlock_conditions(CUSTOM, {CUSTOM['id']: CUSTOM})
