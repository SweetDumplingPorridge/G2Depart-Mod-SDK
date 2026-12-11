'''Contract tests for the sdk.content_lock allocation ABI.

These tests pin only the agreed public behaviour of the content lock:
- ContentID.parse and str round-tripping for canonical modId:kind/name ids.
- allocate(ids, limits, previous=None) accepts canonical id strings only.
- deterministic, order-independent numbering in per-kind numeric domains.
- tombstone persistence, reinstatement and the no-reuse guarantee.
- a canonical SHA-256 consistency fingerprint, not a cryptographic signature.
- rejection of duplicates, inconsistent locks, overflows and malformed input.

Only exception types are asserted; messages are not part of the contract.
'''

from __future__ import annotations

import copy
import random

import pytest

from sdk.content_lock import ContentID, allocate

SCHEMA = 'g2.content-lock.v1'
KINDS = ('character', 'weapon', 'attachment', 'talent', 'daily-quest')


def make_limits(overrides=None):
    '''Return a complete limits mapping with exactly the five contract keys.'''
    base = {kind: 16 for kind in KINDS}
    if overrides:
        base.update(overrides)
    return base


def cid(text):
    '''Return the canonical string form accepted by allocate.'''
    return str(ContentID.parse(text))


def test_world_content_allows_additions_and_requires_active_saved_ids_at_original_slots():
    from sdk.content_lock import compare_world_content

    limits = make_limits({'world-state': 16})
    counter = 'example.beta:world-state/counter'
    flag = 'example.alpha:world-state/flag'
    historical = 'example.beta:world-state/obsolete'
    saved = allocate([counter], limits, previous=allocate([counter, historical], limits))

    added = allocate([flag, counter], limits, previous=saved)
    assert compare_world_content(saved, added, limits).compatible

    disabled = allocate([flag], limits, previous=added)
    verdict = compare_world_content(saved, disabled, limits)
    assert not verdict.compatible
    assert verdict.missing == (counter,)
    assert verdict.remapped == ()

    independently_rebuilt = allocate([flag, counter], limits)
    verdict = compare_world_content(saved, independently_rebuilt, limits)
    assert not verdict.compatible
    assert verdict.missing == ()
    assert verdict.remapped == ((counter, 1, 2),)


def test_world_content_validates_both_locks_even_if_the_world_has_no_requirements():
    from sdk.content_lock import ContentLockError, compare_world_content

    limits = make_limits()
    empty = allocate([], limits)
    corrupted = {**empty, 'fingerprint': '0' * 64}
    for saved, active in ((empty, corrupted), (corrupted, empty)):
        with pytest.raises(ContentLockError):
            compare_world_content(saved, active, limits)


@pytest.mark.parametrize(
    'text',
    [
        'author.one:character/hero',
        'author.one:weapon/rifle',
        'author.one:attachment/scope',
        'author.one:talent/steady-aim',
        'author.one:daily-quest/day_01',
        'author.one:weapon/a',
        'author.one:weapon/0start',
        'author.one:weapon/' + 'a' * 64,
    ],
)
def test_parse_and_str_round_trip(text):
    assert cid(text) == text
    assert str(ContentID.parse(text)) == text


@pytest.mark.parametrize(
    'text',
    [
        '',
        'author.one',
        'author.one:weapon',
        'author.one:weapon/',
        ':weapon/rifle',
        'author.one:armor/plate',
        'author.one:Character/hero',
        'author.one:weapon/Rifle',
        'author.one:weapon/-rifle',
        'author.one:weapon/_rifle',
        'author.one:weapon/a/b',
        'author.one:weapon/a!',
        'author.one:weapon/' + 'a' * 65,
        ' author.one:weapon/rifle',
        'author.one:weapon/rifle ',
    ],
)
def test_parse_rejects_non_canonical_ids(text):
    with pytest.raises(ValueError):
        ContentID.parse(text)


@pytest.mark.parametrize('text', [':weapon/rifle', 'author one:weapon/rifle'])
def test_parse_rejects_unusable_owner_namespaces(text):
    with pytest.raises(ValueError):
        ContentID.parse(text)


def test_content_id_owner_mismatch_does_not_collapse_ids():
    one = cid('author.one:weapon/rifle')
    two = cid('author.two:weapon/rifle')
    assert one != two
    assert one.split(':', 1)[0] != two.split(':', 1)[0]
    lock = allocate([one, two], make_limits({'weapon': 2}))
    assert set(lock['slots']) == {one, two}
    assert sorted(lock['slots'].values()) == [1, 2]


def test_empty_allocation_produces_fingerprinted_empty_lock():
    lock = allocate([], make_limits())
    assert lock['schema'] == SCHEMA
    assert lock['slots'] == {}
    assert lock['tombstones'] == {}
    assert isinstance(lock['fingerprint'], str)
    assert lock['fingerprint'] != ''


@pytest.mark.parametrize('kind', KINDS)
def test_first_number_in_each_kind_is_one(kind):
    ident = cid(f'author.one:{kind}/entry')
    lock = allocate([ident], make_limits())
    assert lock['slots'] == {ident: 1}
    assert lock['tombstones'] == {}


def test_lock_envelope_shape():
    ident = cid('author.one:talent/steady-aim')
    lock = allocate([ident], make_limits())
    assert set(lock) == {'schema', 'slots', 'tombstones', 'fingerprint'}
    assert lock['schema'] == SCHEMA
    assert isinstance(lock['slots'], dict)
    assert isinstance(lock['tombstones'], dict)
    assert list(lock['slots']) == [ident]
    assert all(isinstance(value, int) for value in lock['slots'].values())
    assert all(isinstance(value, int) for value in lock['tombstones'].values())
    assert isinstance(lock['fingerprint'], str)


def test_kinds_use_independent_domains():
    characters = [cid('author.one:character/hero'), cid('author.one:character/sidekick')]
    weapons = [cid('author.one:weapon/rifle'), cid('author.one:weapon/smg')]
    lock = allocate(characters + weapons, make_limits({'character': 2, 'weapon': 2}))
    assert sorted(lock['slots'][item] for item in characters) == [1, 2]
    assert sorted(lock['slots'][item] for item in weapons) == [1, 2]


def test_cap_is_inclusive_and_per_kind():
    weapons = [
        cid('author.one:weapon/w1'),
        cid('author.one:weapon/w2'),
        cid('author.one:weapon/w3'),
    ]
    lock = allocate(weapons, make_limits({'weapon': 3}))
    assert sorted(lock['slots'].values()) == [1, 2, 3]

    with pytest.raises(ValueError):
        allocate(weapons + [cid('author.one:weapon/w4')], make_limits({'weapon': 3}))

    hero = cid('author.one:character/hero')
    other = allocate([hero], make_limits({'character': 1, 'weapon': 3}))
    assert other['slots'] == {hero: 1}


def test_allocation_is_independent_of_input_order():
    ids = [
        cid('author.one:weapon/rifle'),
        cid('author.one:weapon/smg'),
        cid('author.one:weapon/pistol'),
        cid('author.one:weapon/launcher'),
    ]
    baseline = allocate(ids, make_limits({'weapon': 8}))
    assert sorted(baseline['slots'].values()) == [1, 2, 3, 4]
    for seed in range(6):
        shuffled = list(ids)
        random.Random(seed).shuffle(shuffled)
        assert allocate(shuffled, make_limits({'weapon': 8})) == baseline


def test_mixed_kind_allocation_is_order_independent():
    ids = [
        cid('author.one:weapon/rifle'),
        cid('author.one:weapon/smg'),
        cid('author.one:character/hero'),
        cid('author.two:weapon/rifle'),
        cid('author.two:weapon/smg'),
        cid('author.one:talent/steady-aim'),
    ]
    baseline = allocate(ids, make_limits())
    for seed in range(4):
        shuffled = list(ids)
        random.Random(seed).shuffle(shuffled)
        assert allocate(shuffled, make_limits()) == baseline


def test_allocation_is_reproducible_across_calls():
    ids = [cid('author.one:weapon/rifle'), cid('author.one:weapon/smg')]
    first = allocate(ids, make_limits({'weapon': 4}))
    second = allocate(list(reversed(ids)), make_limits({'weapon': 4}))
    assert first == second


def test_unchanged_input_reproduces_previous_lock():
    ids = [cid('author.one:weapon/alpha'), cid('author.one:weapon/beta')]
    first = allocate(ids, make_limits({'weapon': 5}))
    again = allocate(list(reversed(ids)), make_limits({'weapon': 5}), previous=first)
    assert again == first


def test_tombstones_persist_and_block_reuse():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    c = cid('author.one:weapon/gamma')

    first = allocate([a, b], make_limits({'weapon': 5}))
    assert set(first['slots']) == {a, b}
    assert first['tombstones'] == {}
    assert sorted(first['slots'].values()) == [1, 2]
    a_number = first['slots'][a]
    b_number = first['slots'][b]

    second = allocate([a], make_limits({'weapon': 5}), previous=first)
    assert second['slots'] == {a: a_number}
    assert second['tombstones'] == {b: b_number}

    third = allocate([a, c], make_limits({'weapon': 5}), previous=second)
    assert third['slots'][a] == a_number
    assert third['slots'][c] not in (a_number, b_number)
    assert third['tombstones'] == {b: b_number}


def test_removing_all_ids_tombstones_every_number():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    first = allocate([a, b], make_limits({'weapon': 5}))
    empty = allocate([], make_limits({'weapon': 5}), previous=first)
    assert empty['slots'] == {}
    assert empty['tombstones'] == first['slots']


def test_tombstoned_id_is_reinstated_with_original_number():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    c = cid('author.one:weapon/gamma')

    first = allocate([a, b], make_limits({'weapon': 5}))
    b_number = first['slots'][b]
    second = allocate([a], make_limits({'weapon': 5}), previous=first)
    third = allocate([a, c], make_limits({'weapon': 5}), previous=second)
    assert third['slots'][c] != b_number

    restored = allocate([a, b, c], make_limits({'weapon': 5}), previous=third)
    assert restored['slots'][b] == b_number
    assert b not in restored['tombstones']
    assert restored['tombstones'] == {}
    values = list(restored['slots'].values())
    assert len(values) == len(set(values))


def test_tombstones_do_not_expand_capacity():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    c = cid('author.one:weapon/gamma')

    first = allocate([a, b], make_limits({'weapon': 2}))
    second = allocate([a], make_limits({'weapon': 2}), previous=first)
    with pytest.raises(ValueError):
        allocate([a, c], make_limits({'weapon': 2}), previous=second)


def test_cross_owner_tombstone_and_readd():
    one_rifle = cid('author.one:weapon/rifle')
    two_rifle = cid('author.two:weapon/rifle')
    one_smg = cid('author.one:weapon/smg')
    two_smg = cid('author.two:weapon/smg')

    first = allocate([one_rifle, two_rifle, one_smg], make_limits({'weapon': 5}))
    numbers = dict(first['slots'])
    assert set(numbers) == {one_rifle, two_rifle, one_smg}

    second = allocate([two_rifle, one_smg], make_limits({'weapon': 5}), previous=first)
    assert second['slots'] == {two_rifle: numbers[two_rifle], one_smg: numbers[one_smg]}
    assert second['tombstones'] == {one_rifle: numbers[one_rifle]}

    third = allocate(
        [two_rifle, one_smg, two_smg],
        make_limits({'weapon': 5}),
        previous=second,
    )
    assert third['slots'][two_rifle] == numbers[two_rifle]
    assert third['slots'][one_smg] == numbers[one_smg]
    assert third['slots'][two_smg] not in (
        numbers[one_rifle],
        numbers[two_rifle],
        numbers[one_smg],
    )
    assert third['tombstones'] == {one_rifle: numbers[one_rifle]}

    restored = allocate(
        [one_rifle, two_rifle, one_smg, two_smg],
        make_limits({'weapon': 5}),
        previous=third,
    )
    assert restored['slots'][one_rifle] == numbers[one_rifle]
    assert one_rifle not in restored['tombstones']
    assert sorted(restored['slots'].values()) == [1, 2, 3, 4]


def test_duplicate_ids_are_rejected():
    text = 'author.one:weapon/rifle'
    with pytest.raises(ValueError):
        allocate([cid(text), cid(text)], make_limits())


@pytest.mark.parametrize('bad_id', [True, False, 1, 0])
def test_allocate_rejects_bool_and_int_ids(bad_id):
    with pytest.raises(ValueError):
        allocate([bad_id], make_limits())


def test_allocate_rejects_mixed_valid_and_int_ids():
    with pytest.raises(ValueError):
        allocate([cid('author.one:weapon/rifle'), 7], make_limits())


@pytest.mark.parametrize('bad_limits', [True, False, 1, 0])
def test_allocate_rejects_non_mapping_limits(bad_limits):
    with pytest.raises(ValueError):
        allocate([cid('author.one:weapon/rifle')], bad_limits)


@pytest.mark.parametrize('bad_value', [True, False])
def test_limits_reject_bool_capacity(bad_value):
    limits = make_limits()
    limits['weapon'] = bad_value
    with pytest.raises(ValueError):
        allocate([cid('author.one:weapon/rifle')], limits)


def test_tampered_slots_are_rejected():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    lock = allocate([a, b], make_limits({'weapon': 5}))

    tampered = copy.deepcopy(lock)
    first_key, second_key = sorted(tampered['slots'])
    tampered['slots'][first_key], tampered['slots'][second_key] = (
        tampered['slots'][second_key],
        tampered['slots'][first_key],
    )
    assert tampered['slots'] != lock['slots']
    with pytest.raises(ValueError):
        allocate([a, b], make_limits({'weapon': 5}), previous=tampered)


def test_tampered_tombstones_are_rejected():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    first = allocate([a, b], make_limits({'weapon': 5}))
    second = allocate([a], make_limits({'weapon': 5}), previous=first)
    b_number = second['tombstones'][b]

    tampered = copy.deepcopy(second)
    tampered['tombstones'][b] = 5 if b_number != 5 else 4
    with pytest.raises(ValueError):
        allocate([a], make_limits({'weapon': 5}), previous=tampered)


def test_unknown_schema_is_rejected():
    a = cid('author.one:weapon/alpha')
    lock = allocate([a], make_limits({'weapon': 5}))
    tampered = copy.deepcopy(lock)
    tampered['schema'] = 'g2.content-lock.v0'
    with pytest.raises(ValueError):
        allocate([a], make_limits({'weapon': 5}), previous=tampered)


def test_fingerprint_is_canonical_sha256():
    lock = allocate([cid('author.one:weapon/rifle')], make_limits())
    fingerprint = lock['fingerprint']
    assert isinstance(fingerprint, str)
    assert len(fingerprint) == 64
    assert fingerprint == fingerprint.lower()
    assert all(char in '0123456789abcdef' for char in fingerprint)


def test_fingerprint_is_consistent_for_identical_content():
    ids = [cid('author.one:weapon/alpha'), cid('author.one:weapon/beta')]
    first = allocate(ids, make_limits({'weapon': 5}))
    second = allocate(list(reversed(ids)), make_limits({'weapon': 5}))
    assert first['fingerprint'] == second['fingerprint']
    rebuilt = allocate(list(reversed(ids)), make_limits({'weapon': 5}), previous=first)
    assert rebuilt['fingerprint'] == first['fingerprint']


def test_fingerprint_mismatch_is_rejected():
    ident = cid('author.one:weapon/alpha')
    lock = allocate([ident], make_limits({'weapon': 5}))
    tampered = copy.deepcopy(lock)
    tampered['fingerprint'] = '0' * 64
    assert tampered['fingerprint'] != lock['fingerprint']
    with pytest.raises(ValueError):
        allocate([ident], make_limits({'weapon': 5}), previous=tampered)


@pytest.mark.parametrize('damage', ['missing', 'extra', 'empty'])
def test_limits_require_exact_contract_keys(damage):
    ident = cid('author.one:weapon/rifle')
    bad = make_limits()
    if damage == 'missing':
        del bad['talent']
    elif damage == 'extra':
        bad['vehicle'] = 4
    else:
        bad = {}
    with pytest.raises(ValueError):
        allocate([ident], bad)


def test_inputs_are_not_mutated_on_success():
    a = cid('author.one:weapon/alpha')
    b = cid('author.one:weapon/beta')
    ids = [a, b]
    previous = allocate([a], make_limits({'weapon': 5}))
    previous_before = copy.deepcopy(previous)
    ids_before = list(ids)

    allocate(ids, make_limits({'weapon': 5}), previous=previous)

    assert ids == ids_before
    assert previous == previous_before


def test_inputs_are_not_mutated_on_failure():
    a = cid('author.one:character/hero')
    b = cid('author.one:character/villain')
    c = cid('author.one:character/rival')
    previous = allocate([a], make_limits({'character': 2}))
    previous_before = copy.deepcopy(previous)
    ids = [a, b, c]
    ids_before = list(ids)

    with pytest.raises(ValueError):
        allocate(ids, make_limits({'character': 2}), previous=previous)

    assert ids == ids_before
    assert previous == previous_before


def test_rejected_lock_is_not_mutated():
    a = cid('author.one:weapon/alpha')
    lock = allocate([a], make_limits({'weapon': 5}))
    tampered = copy.deepcopy(lock)
    tampered['fingerprint'] = '0' * 64
    before = copy.deepcopy(tampered)
    with pytest.raises(ValueError):
        allocate([a], make_limits({'weapon': 5}), previous=tampered)
    assert tampered == before
