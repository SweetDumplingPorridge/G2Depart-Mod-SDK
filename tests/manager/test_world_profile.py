import copy
import json

import pytest

from sdk.content_lock import KINDS, allocate
from sdk.platform_sdk import SdkError


LIMITS = dict.fromkeys(KINDS, 16)
COUNTER = 'example.beta:world-state/counter'
FLAG = 'example.alpha:world-state/flag'


def verified(lock, *mods):
    return {
        'status': 'VERIFIED',
        'profile': {'gameVersion': '1.0.52', 'selected': [{'id': mod} for mod in mods]},
        'contentLock': lock,
    }


def test_profile_verdict_reports_missing_mods_even_without_registrations():
    from manager.g2mod_manager.world_profile import compare_world_profile, world_profile_snapshot

    saved_lock = allocate([COUNTER], LIMITS)
    saved = world_profile_snapshot(verified(saved_lock, 'example.visuals', 'example.beta'))
    active = world_profile_snapshot(verified(saved_lock, 'example.beta'))
    verdict = compare_world_profile(saved, active)
    assert verdict.missing_mods == ('example.visuals',)
    assert verdict.content.compatible
    assert not verdict.compatible

    expanded = allocate([FLAG, COUNTER], LIMITS, previous=saved_lock)
    restored = world_profile_snapshot(verified(expanded, 'example.visuals', 'example.alpha', 'example.beta'))
    assert compare_world_profile(saved, restored).compatible


def test_profile_snapshot_rejects_unverified_or_incomplete_activation():
    from manager.g2mod_manager.world_profile import world_profile_snapshot

    activation = verified(allocate([COUNTER], LIMITS), 'example.beta')
    for changed in ({**activation, 'status': 'ACTIVATED'},
                    {**activation, 'contentLock': None},
                    verified(activation['contentLock'], 'example.alpha')):
        with pytest.raises((ValueError, SdkError)):
            world_profile_snapshot(changed)

    snapshot = world_profile_snapshot(activation)
    original = copy.deepcopy(snapshot)
    activation['contentLock']['slots'][COUNTER] = 2
    assert snapshot == original


def test_profile_denial_explains_missing_packages_and_slot_changes():
    from manager.g2mod_manager.world_profile import saved_world_profile_denial, world_profile_snapshot

    saved = world_profile_snapshot(verified(allocate([COUNTER], LIMITS), 'example.beta', 'example.visuals'))
    active = world_profile_snapshot(verified(allocate([FLAG, COUNTER], LIMITS), 'example.alpha', 'example.beta'))
    reason = saved_world_profile_denial(json.dumps(saved), active)
    assert '缺少 Mod' in reason and 'example.visuals' in reason
    assert '内容槽号已变化' in reason and COUNTER in reason
    assert saved_world_profile_denial(json.dumps(saved), saved) == ''
    assert saved_world_profile_denial('{invalid', saved)


def test_profile_tracks_selection_versions_artifacts_additions_and_order():
    from manager.g2mod_manager.world_profile import build_world_profile, compare_world_profile, saved_world_profile_notice

    lock = allocate([COUNTER], LIMITS)

    def mod(identifier, version='1.0.0', digest='1'):
        return {'id': identifier, 'version': version, 'artifactSha256': digest * 64}

    beta = mod('example.beta')
    audio = mod('example.audio')
    changed_beta = mod('example.beta', version='1.1.0', digest='2')
    changed_audio = mod('example.audio', digest='3')
    added = mod('example.extra')
    saved = build_world_profile('1.0.52', [beta, audio], lock, order=['example.beta', 'example.audio'])
    active = build_world_profile('1.0.52', [changed_beta, added, changed_audio], lock,
                                 order=['example.audio', 'example.extra', 'example.beta'])
    assert saved['schema'] == 'g2.world-profile.v2'
    assert saved['packages'] == [beta, audio]
    result = compare_world_profile(saved, active)
    assert result.compatible and result.order_changed
    assert result.added_mods == ('example.extra',)
    assert result.changed_mods == ('example.audio', 'example.beta')
    notice = saved_world_profile_notice(json.dumps(saved), active)
    assert all(term in notice for term in ('新增', '版本或包哈希有变更', '加载顺序有变更'))


def test_profile_does_not_treat_addition_as_reordering():
    from manager.g2mod_manager.world_profile import build_world_profile, compare_world_profile

    lock = allocate([COUNTER], LIMITS)
    beta = {'id': 'example.beta', 'version': '1.0.0', 'artifactSha256': '1' * 64}
    audio = {**beta, 'id': 'example.audio'}
    saved = build_world_profile('1.0.52', [beta], lock, order=['example.beta'])
    active = build_world_profile('1.0.52', [beta, audio], lock, order=['example.audio', 'example.beta'])
    verdict = compare_world_profile(saved, active)
    assert verdict.compatible and not verdict.order_changed
    assert verdict.added_mods == ('example.audio',)
