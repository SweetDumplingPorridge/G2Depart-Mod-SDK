'''Contract tests for sdk.content_registry.compile_registry (official ABI).

The suite imports only pytest and the sdk package under test. It never starts
engine processes, reads Pak archives, or calls the CLI.
'''

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from sdk import platform_sdk
from sdk.content_registry import compile_registry

MOD_ID = 'mod.alpha'
OTHER_MOD_ID = 'mod.beta'
VERSION = '1.0.0'
KINDS = ('character', 'weapon', 'attachment', 'talent', 'daily-quest')
TARGET = {
    'gameId': 'g2depart',
    'gameVersion': '>=1.0.52 <1.0.53',
    'engineVersion': '4.27',
    'pakVersion': 'V11',
}
LIMITS = {'character': 4, 'weapon': 8, 'attachment': 4, 'talent': 4, 'daily-quest': 4}


def _artifact(mod_id, version):
    payload = (mod_id + ':' + version).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _descriptor(mod_id=MOD_ID, version=VERSION, registrations=None, **extra):
    descriptor = {
        'descriptorVersion': 1,
        'id': mod_id,
        'name': 'Alpha' if mod_id == MOD_ID else 'Beta',
        'version': version,
        'target': copy.deepcopy(TARGET),
        'artifact': {'sha256': _artifact(mod_id, version)},
        'registrations': copy.deepcopy(registrations or []),
    }
    descriptor.update(copy.deepcopy(extra))
    return descriptor


def _registration(kind, local_name, detail=None, mod_id=MOD_ID):
    if detail is None:
        detail = {'displayName': local_name}
    return {'id': mod_id + ':' + kind + '/' + local_name, 'kind': kind, 'detail': copy.deepcopy(detail)}


def _contents(result):
    assert result['schema'] == 'g2.content-registry.v1'
    assert set(('resolution', 'contentLock', 'contents', 'fingerprint')).issubset(result)
    assert isinstance(result['contents'], dict)
    return result['contents']


def _entry(result, content_id):
    return _contents(result)[content_id]


def _fingerprint(result):
    payload = {key: value for key, value in result.items() if key != 'fingerprint'}
    return platform_sdk.sha256_text(platform_sdk.canonical_json(payload))


def _slot_key(entry):
    return json.dumps(entry['slot'], sort_keys=True)


def _assert_entry(entry, kind, detail, mod_id=MOD_ID, version=VERSION):
    assert set(('kind', 'slot', 'detail', 'provenance')).issubset(entry)
    assert entry['kind'] == kind
    assert entry['detail'] == detail
    provenance = entry['provenance']
    assert provenance['modId'] == mod_id
    assert provenance['version'] == version
    assert provenance['build'] is None
    assert provenance['artifactSha256'] == _artifact(mod_id, version)
    assert len(provenance['descriptorSha256']) == 64


def test_result_shape_and_top_level_fingerprint():
    detail = {'displayName': 'Example', 'values': {'cooldown': 1.5}}
    result = compile_registry([_descriptor(registrations=[_registration('weapon', 'example', detail)])], LIMITS)
    contents = _contents(result)
    assert list(contents) == ['mod.alpha:weapon/example']
    assert len(result['fingerprint']) == 64
    assert result['fingerprint'] == result['fingerprint'].lower()
    assert result['fingerprint'] == _fingerprint(result)
    _assert_entry(contents['mod.alpha:weapon/example'], 'weapon', detail)


def test_top_level_fingerprint_is_deterministic_and_content_sensitive():
    base = _descriptor(registrations=[_registration('weapon', 'example', {'displayName': 'A'})])
    changed = _descriptor(registrations=[_registration('weapon', 'example', {'displayName': 'B'})])
    first = compile_registry([copy.deepcopy(base)], LIMITS)
    second = compile_registry([copy.deepcopy(base)], LIMITS)
    other = compile_registry([changed], LIMITS)
    assert first['fingerprint'] == second['fingerprint'] == _fingerprint(first)
    assert first['fingerprint'] != other['fingerprint']


def test_two_owners_same_local_name():
    detail = {'displayName': 'Example'}
    alpha = _descriptor(registrations=[_registration('weapon', 'example', detail)])
    beta = _descriptor(mod_id=OTHER_MOD_ID, registrations=[_registration('weapon', 'example', detail, mod_id=OTHER_MOD_ID)])
    result = compile_registry([alpha, beta], LIMITS)
    assert set(_contents(result)) == {'mod.alpha:weapon/example', 'mod.beta:weapon/example'}
    alpha_entry = _entry(result, 'mod.alpha:weapon/example')
    beta_entry = _entry(result, 'mod.beta:weapon/example')
    _assert_entry(alpha_entry, 'weapon', detail)
    _assert_entry(beta_entry, 'weapon', detail, OTHER_MOD_ID)
    assert _slot_key(alpha_entry) != _slot_key(beta_entry)


def test_mod_with_multiple_items_of_same_kind():
    registrations = [_registration('weapon', name) for name in ('alpha', 'beta', 'gamma')]
    result = compile_registry([_descriptor(registrations=registrations)], LIMITS)
    ids = ['mod.alpha:weapon/alpha', 'mod.alpha:weapon/beta', 'mod.alpha:weapon/gamma']
    assert set(_contents(result)) == set(ids)
    assert len({_slot_key(_entry(result, content_id)) for content_id in ids}) == 3


@pytest.mark.parametrize('kind', KINDS)
def test_all_supported_kinds(kind):
    result = compile_registry([_descriptor(registrations=[_registration(kind, 'sample')])], LIMITS)
    assert _entry(result, 'mod.alpha:' + kind + '/sample')['kind'] == kind


def test_descriptor_order_does_not_change_result():
    alpha = _descriptor(registrations=[_registration('weapon', 'example'), _registration('attachment', 'scope')])
    beta = _descriptor(mod_id=OTHER_MOD_ID, registrations=[_registration('weapon', 'example', mod_id=OTHER_MOD_ID)])
    forward = compile_registry([alpha, beta], LIMITS)
    reverse = compile_registry([copy.deepcopy(beta), copy.deepcopy(alpha)], LIMITS)
    assert json.dumps(forward, sort_keys=True) == json.dumps(reverse, sort_keys=True)


def test_previous_content_lock_preserves_slots():
    alpha = _descriptor(registrations=[_registration('weapon', 'example')])
    beta = _descriptor(mod_id=OTHER_MOD_ID, registrations=[_registration('weapon', 'example', mod_id=OTHER_MOD_ID)])
    first = compile_registry([alpha, beta], LIMITS)
    second = compile_registry([copy.deepcopy(alpha), copy.deepcopy(beta)], LIMITS, previous=first['contentLock'])
    for content_id, entry in first['contents'].items():
        assert second['contents'][content_id]['slot'] == entry['slot']


def test_removed_declaration_keeps_slot_on_restore():
    alpha = _descriptor(registrations=[_registration('weapon', 'example')])
    beta = _descriptor(mod_id=OTHER_MOD_ID, registrations=[_registration('weapon', 'example', mod_id=OTHER_MOD_ID)])
    first = compile_registry([alpha, beta], LIMITS)
    alpha_slot = first['contents']['mod.alpha:weapon/example']['slot']
    beta_slot = first['contents']['mod.beta:weapon/example']['slot']

    removed = compile_registry([copy.deepcopy(beta)], LIMITS, previous=first['contentLock'])
    assert 'mod.alpha:weapon/example' not in removed['contents']
    assert removed['contents']['mod.beta:weapon/example']['slot'] == beta_slot

    restored = compile_registry([copy.deepcopy(alpha), copy.deepcopy(beta)], LIMITS, previous=removed['contentLock'])
    assert restored['contents']['mod.alpha:weapon/example']['slot'] == alpha_slot
    assert restored['contents']['mod.beta:weapon/example']['slot'] == beta_slot


def test_dependency_only_descriptor_is_active():
    alpha = _descriptor(registrations=[_registration('weapon', 'example')])
    dependency = _descriptor(mod_id=OTHER_MOD_ID, registrations=[])
    dependency['dependencies'] = [{'id': MOD_ID, 'version': '>=1.0.0', 'kind': 'required'}]
    result = compile_registry([alpha, dependency], LIMITS)
    assert set(_contents(result)) == {'mod.alpha:weapon/example'}


def test_empty_descriptor_list_raises_profile_empty():
    with pytest.raises(platform_sdk.DescriptorError) as caught:
        compile_registry([], LIMITS)
    assert caught.value.code == 'PROFILE_EMPTY'


def test_descriptor_without_registrations_is_valid():
    result = compile_registry([_descriptor()], LIMITS)
    assert _contents(result) == {}


@pytest.mark.parametrize('content_id', [
    '',
    'mod.alpha',
    'mod.alpha:weapon',
    'mod.alpha:weapon/',
    ':weapon/example',
    'mod.alpha::example',
    ' mod.alpha:weapon/example',
])
def test_malformed_canonical_id_rejected(content_id):
    registration = {'id': content_id, 'kind': 'weapon', 'detail': {}}
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


def test_non_string_id_rejected():
    registration = {'id': 123, 'kind': 'weapon', 'detail': {}}
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


def test_owner_mismatch_rejected():
    registration = _registration('weapon', 'example', mod_id=OTHER_MOD_ID)
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


def test_kind_mismatch_rejected():
    registration = {'id': 'mod.alpha:character/example', 'kind': 'weapon', 'detail': {}}
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


def test_unknown_kind_rejected():
    registration = {'id': 'mod.alpha:vehicle/tank', 'kind': 'vehicle', 'detail': {}}
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


def test_duplicate_registration_rejected():
    registration = _registration('weapon', 'example')
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration, copy.deepcopy(registration)])], LIMITS)


@pytest.mark.parametrize('detail', [
    'not-an-object',
    ['not', 'an', 'object'],
    {'values': (1, 2)},
    {1: 'integer-key'},
    {'nested': {2: 'integer-key'}},
])
def test_non_json_detail_rejected(detail):
    registration = {'id': 'mod.alpha:weapon/example', 'kind': 'weapon', 'detail': detail}
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=[registration])], LIMITS)


@pytest.mark.parametrize('limits', [
    {key: 4 for key in KINDS if key != 'talent'},
    dict(LIMITS, surplus=1),
    dict(LIMITS, weapon=0),
    dict(LIMITS, weapon=-1),
    dict(LIMITS, weapon='4'),
    dict(LIMITS, weapon=2.5),
])
def test_invalid_limits_rejected(limits):
    with pytest.raises(ValueError):
        compile_registry([_descriptor()], limits)


def test_content_lock_overflow_rejected():
    registrations = [_registration('weapon', 'alpha'), _registration('weapon', 'beta')]
    with pytest.raises(ValueError):
        compile_registry([_descriptor(registrations=registrations)], dict(LIMITS, weapon=1))


@pytest.mark.parametrize('patch', [
    {'gameId': 'other'},
    {'engineVersion': '4.26'},
    {'pakVersion': 'V10'},
])
def test_platform_target_mismatch_rejected(patch):
    descriptor = _descriptor(registrations=[_registration('weapon', 'example')])
    descriptor['target'].update(patch)
    with pytest.raises(ValueError):
        compile_registry([descriptor], LIMITS)


def test_missing_target_field_rejected():
    descriptor = _descriptor()
    del descriptor['target']['pakVersion']
    with pytest.raises(ValueError):
        compile_registry([descriptor], LIMITS)


def test_unsupported_descriptor_version_rejected():
    descriptor = _descriptor()
    descriptor['descriptorVersion'] = 2
    with pytest.raises(ValueError):
        compile_registry([descriptor], LIMITS)


def test_input_and_output_mutation_isolation():
    detail = {'displayName': 'Example', 'values': {'tags': ['a']}}
    descriptor = _descriptor(registrations=[_registration('weapon', 'example', detail)])
    snapshot = copy.deepcopy(descriptor)
    limits_snapshot = copy.deepcopy(LIMITS)
    result = compile_registry([descriptor], LIMITS)
    assert descriptor == snapshot
    assert LIMITS == limits_snapshot

    entry = result['contents']['mod.alpha:weapon/example']
    entry['detail']['values']['tags'].append('hacked')
    entry['provenance']['modId'] = 'mod.evil'
    entry['slot'] = 'tampered'
    assert descriptor == snapshot

    fresh = compile_registry([descriptor], LIMITS)
    fresh_entry = fresh['contents']['mod.alpha:weapon/example']
    assert fresh_entry['detail'] == detail
    assert fresh_entry['provenance']['modId'] == MOD_ID
    assert fresh_entry['slot'] != 'tampered'


def test_previous_content_lock_is_not_mutated():
    descriptor = _descriptor(registrations=[_registration('weapon', 'example')])
    first = compile_registry([descriptor], LIMITS)
    lock_snapshot = copy.deepcopy(first['contentLock'])
    compile_registry([copy.deepcopy(descriptor)], LIMITS, previous=first['contentLock'])
    assert first['contentLock'] == lock_snapshot
