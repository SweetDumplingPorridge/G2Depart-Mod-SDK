"""Public character action, initial-state and blink declaration contracts."""
from copy import deepcopy

import pytest

from sdk.character_data_adapter import CharacterDataError, _detail, character_runtime_options
from sdk.character_runtime_profile import compile_character_runtime_profile
from sdk.content_registry import REGISTRY_SCHEMA


def detail(**options):
    return dict(displayName='Example actor', meshVariants=[dict(body='/Game/Demo/Body.Body')] * 3, **options)


def registry(**options):
    return dict(schema=REGISTRY_SCHEMA, contents={
        'author:character/demo': dict(kind='character', detail=detail(**options)),
    })


def initial(**changes):
    return dict(level=2, experience=0, health=1000, armor=0, **changes)


BLINK = dict(type='blink', cooldownSeconds=5, maxDistanceMeters=100, speedMetersPerSecond=200)


def test_public_detail_accepts_options_without_mutating_sources():
    declared = detail(actionProfile='aya', initialState=initial(), skillModule=deepcopy(BLINK),
                      backpackCapacity=40, skillSpecialties=['STR', 'VIT'])
    before = deepcopy(declared)
    label, variants, options = _detail('author:character/demo', {'detail': declared},
                                      'author', {'/Game/Demo/Body.Body'})
    assert declared == before
    assert label == declared['displayName'] and len(variants) == 3
    assert options == {key: before[key] for key in ('actionProfile', 'initialState', 'skillModule',
                                                  'backpackCapacity', 'skillSpecialties')}
    options['initialState']['health'] = 1
    options['skillModule']['maxDistanceMeters'] = 1
    options['skillSpecialties'][0] = 'POW'
    assert declared == before


def test_sparse_bindings_compile_independent_profiles_and_unit_values():
    source = registry(actionProfile='aya', initialState=initial(), skillModule=deepcopy(BLINK))
    source['contents']['other:character/example'] = dict(kind='character', detail=detail(actionProfile='reisen'))
    source['contents']['legacy:character/mesh'] = dict(kind='character', detail=detail())
    bindings = {'other:character/example': {'ordinal': 19}, 'author:character/demo': {'ordinal': 6},
                'legacy:character/mesh': {'ordinal': 8}}
    before = deepcopy((source, bindings))
    result = compile_character_runtime_profile(source, bindings)
    assert (source, bindings) == before
    assert result == dict(
        roles={6: dict(displayName='Example actor', LV_current=2, EXP_current=0.0, HP_current=1000.0,
                       Armor_current=0.0),
               19: dict(displayName='Example actor', LV_current=1, EXP_current=0.0, HP_current=1000.0,
                        Armor_current=0.0)},
        actions={6: 0, 19: 5},
        skills={6: dict(type='blink', cooldownSeconds=5.0, maxDistanceMeters=100.0,
                       speedMetersPerSecond=200.0)},
    )
    assert list(result['roles']) == [6, 19]
    result['skills'][6]['cooldownSeconds'] = 10
    assert (source, bindings) == before


@pytest.mark.parametrize('symbol,donor', list(enumerate(('aya', 'momiji', 'nue', 'yuuka', 'tenshi', 'reisen'))))
def test_all_six_action_profiles(symbol, donor):
    result = compile_character_runtime_profile(registry(actionProfile=donor),
                                               {'author:character/demo': {'ordinal': 21}})
    assert result['actions'] == {21: symbol}


def test_old_declarations_still_return_empty_runtime_profiles():
    assert character_runtime_options('author:character/demo', detail()) == {}
    assert compile_character_runtime_profile(registry(), {'author:character/demo': {'ordinal': 6}}) == {
        'roles': {}, 'actions': {}, 'skills': {},
    }


@pytest.mark.parametrize('options', [
    {'actionProfile': 'unknown'}, {'actionProfile': 0}, {'actionProfile': 'AYA'},
    {'initialState': initial()}, {'skillModule': BLINK},
    {'actionProfile': 'aya', 'initialState': dict(level=True, experience=0, health=1000, armor=0)},
    {'actionProfile': 'aya', 'initialState': dict(level=201, experience=0, health=1000, armor=0)},
    {'actionProfile': 'aya', 'initialState': dict(level=1, experience=-1, health=1000, armor=0)},
    {'actionProfile': 'aya', 'initialState': dict(level=1, experience=0, health=0, armor=0)},
    {'actionProfile': 'aya', 'initialState': dict(level=1, experience=0, health=1000, armor=float('nan'))},
    {'actionProfile': 'aya', 'initialState': dict(level=1, health=1000)},
    {'actionProfile': 'aya', 'initialState': dict(initial(), extra=1)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, maxDistanceMeters=101)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, cooldownSeconds=0.09)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, speedMetersPerSecond=1001)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, speedMetersPerSecond=0)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, maxDistanceMeters=True)},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, cooldownSeconds=float('inf'))},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, type='teleport')},
    {'actionProfile': 'aya', 'skillModule': dict(BLINK, extra=1)},
])
def test_invalid_public_options_rejected(options):
    with pytest.raises(ValueError):
        character_runtime_options('author:character/demo', detail(**options))
    with pytest.raises(ValueError):
        compile_character_runtime_profile(registry(**options), {'author:character/demo': {'ordinal': 6}})


def test_unknown_detail_fields_still_rejected():
    with pytest.raises(CharacterDataError):
        _detail('author:character/demo', {'detail': detail(actionProfile='aya', abilityMagic=123)},
                'author', {'/Game/Demo/Body.Body'})


@pytest.mark.parametrize('bindings', [
    {}, {'author:character/demo': {'ordinal': 5}}, {'author:character/demo': {'ordinal': True}},
    {'author:character/demo': {'ordinal': 255}}, {'missing:character/id': {'ordinal': 6}},
])
def test_invalid_bindings_fail_closed(bindings):
    with pytest.raises(ValueError):
        compile_character_runtime_profile(registry(actionProfile='aya'), bindings)


def test_duplicate_ordinals_rejected():
    source = registry(actionProfile='aya')
    source['contents']['another:character/demo'] = dict(kind='character', detail=detail(actionProfile='nue'))
    with pytest.raises(ValueError):
        compile_character_runtime_profile(source, {'author:character/demo': {'ordinal': 6},
                                                    'another:character/demo': {'ordinal': 6}})
