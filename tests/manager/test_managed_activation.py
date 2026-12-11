from hashlib import sha256
import json
from pathlib import Path

import pytest

from manager.g2mod_manager import activation
from manager.g2mod_manager.cli import main
from manager.g2mod_manager.managed_receipt import managed_build_receipt
from manager.g2mod_manager.profile_cli import check_package_profile
from sdk.content_lock import LEGACY_KINDS, allocate
from sdk.daily_quest_package import package_declaration_mod
from sdk.platform_sdk import SdkError

from test_check_profile import _dep, _package


def _record(path, data):
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


@pytest.fixture
def vault(tmp_path, monkeypatch):
    isolated = tmp_path / 'trial'
    root = isolated / 'runtime'
    base = root / activation.BASE_MEMBER
    base.parent.mkdir(parents=True)
    base.write_bytes(b'fixture stock')
    (isolated / 'user').mkdir()
    _record(isolated / 'staging-receipt.json', {
        'runtime': str(root), 'user': str(isolated / 'user'),
        'base': {'path': str(base), 'sha256': sha256(base.read_bytes()).hexdigest()},
    })
    monkeypatch.setattr(activation, 'ISOLATED_ROOT', tmp_path)
    monkeypatch.setattr(activation, 'BASE_SHA256', sha256(base.read_bytes()).hexdigest())
    monkeypatch.setattr(activation, '_require_game_closed', lambda: None)
    mod = _package(tmp_path, 'author.base', '1.4.0')
    dependent = _package(tmp_path, 'author.addon', dependencies=[_dep()])
    source = tmp_path / 'source.pak'
    source.write_bytes(b'fixture authored fusion')
    plan = check_package_profile([mod, dependent])
    build = {
        'schema': 'g2.managed-activation.v1', 'deployable': True,
        'pak': {'path': source.name, 'sha256': sha256(source.read_bytes()).hexdigest()},
        'profile': {'gameVersion': plan.game_version, 'fingerprint': plan.fingerprint,
                    'selected': [item.as_dict() for item in plan.selected], 'resolvedOrder': list(plan.order)},
    }
    receipt = _record(tmp_path / 'build.json', build)
    return isolated, (mod, dependent), receipt, build, source, base


@pytest.mark.parametrize(('overrides', 'valid'), [
    ({}, False),
    ({'deployable': False}, False),
    ({'deployable': 'true'}, False),
    ({'deployable': True, 'l2CookedReadback': 'FAIL'}, False),
    ({'deployable': True, 'l3': 'PENDING'}, False),
    ({'deployable': True, 'scope': 'DATA_ONLY'}, False),
    ({'deployable': True}, True),
])
def test_managed_mixed_build_receipt_requires_deployable_and_verified(vault, overrides, valid):
    _, packages, _, activation_receipt, source, _ = vault
    build = {
        'schema': 'g2.mixed-runtime-build.v1',
        'l2CookedReadback': 'PASS',
        'l3': 'PASS',
        'pak': {'path': str(source), 'sha256': activation_receipt['pak']['sha256']},
        'registry': {'resolution': activation_receipt['profile']},
        **overrides,
    }
    if valid:
        receipt = managed_build_receipt(build, reversed(packages))
        assert receipt['schema'] == 'g2.managed-activation.v1'
        assert receipt['profile'] == activation_receipt['profile']
        assert receipt['pak'] == activation_receipt['pak']
    else:
        with pytest.raises(ValueError, match='verified runtime build'):
            managed_build_receipt(build, packages)


def test_legacy_activation_rejects_official_overlay(vault):
    isolated, _, _, _, _, base = vault
    patch = base.with_name(activation.OFFICIAL_PATCH_REL.name)
    patch.write_bytes(b'fixture official patch')
    with pytest.raises(SdkError, match=r'official 1\.0\.54 overlay detected'):
        activation._layout(isolated)
    assert not (base.parent / activation.ACTIVE_PAK).exists()


def test_managed_1054_uses_a_higher_priority_pak_and_verifies_patch(vault, monkeypatch):
    isolated, _, receipt, recipe, source, base = vault
    patch = base.with_name(activation.OFFICIAL_PATCH_REL.name)
    patch.write_bytes(b'fixture official patch')
    patch_sha = sha256(patch.read_bytes()).hexdigest()
    monkeypatch.setattr(activation, 'OFFICIAL_PATCH_SHA', patch_sha)
    layout_path = isolated / 'staging-receipt.json'
    layout = json.loads(layout_path.read_bytes())
    layout.update(gameVersion='1.0.54', officialPatch={'path': str(patch), 'sha256': patch_sha})
    _record(layout_path, layout)
    package = _package(receipt.parent, 'author.patched', game_version='>=1.0.54 <1.0.55')
    plan = check_package_profile([package], game_version='1.0.54')
    recipe.update(officialPatchSha256=patch_sha, profile={
        'gameVersion': '1.0.54', 'fingerprint': plan.fingerprint,
        'selected': [item.as_dict() for item in plan.selected], 'resolvedOrder': list(plan.order),
    })
    _record(receipt, recipe)
    installed = activation.activate_isolated([package], receipt, isolated)
    assert Path(installed['pak']) == base.with_name(activation.PATCHED_ACTIVE_PAK)
    assert Path(installed['pak']).read_bytes() == source.read_bytes()
    assert activation.verify_isolated_activation([package], receipt, isolated)['status'] == 'VERIFIED'
    activation.rollback_isolated(isolated)
    assert patch.read_bytes() == b'fixture official patch'
    assert not Path(installed['pak']).exists()
    patch.write_bytes(b'changed patch')
    with pytest.raises(SdkError, match=r'official 1\.0\.54 patch identity'):
        activation.activate_isolated([package], receipt, isolated)


def test_verified_profile_activates_and_rolls_back_preserving_candidate(vault, capsys):
    isolated, packages, receipt, build, source, base = vault
    args = ['--receipt', str(receipt), '--isolated-root', str(isolated), *map(str, reversed(packages))]
    assert main(['activate-isolated', *args]) == 0
    active = base.parent / activation.ACTIVE_PAK
    assert active.read_bytes() == source.read_bytes()
    assert main(['verify-isolated-activation', *args]) == 0
    assert len(json.loads(capsys.readouterr().out.splitlines()[0])['profile']['selected']) == 2
    rolled = activation.rollback_isolated(isolated)
    assert not active.exists()
    assert base.read_bytes() == b'fixture stock'
    assert source.is_file()
    assert rolled['status'] == 'ROLLED_BACK'
    assert any(p.read_bytes() == source.read_bytes() for p in (isolated / 'managed-activation').rglob('*.pak'))


@pytest.mark.parametrize('include_package_identities', [False, True])
def test_managed_activation_preserves_verified_frozen_content_lock(vault, include_package_identities):
    from manager.g2mod_manager.world_profile import build_world_profile

    isolated, _, recipe_file, recipe, source, _ = vault
    example = Path(__file__).resolve().parents[2] / 'examples/daily-quests/alpha'
    package = recipe_file.parent / 'declared.g2mod'
    package_declaration_mod(example, package)
    packages = [package]
    registrations = ['example.daily-alpha:daily-quest/patrol', 'example.daily-alpha:daily-quest/supply']
    plan = check_package_profile(packages)
    limits = dict.fromkeys(LEGACY_KINDS, 9999) | {'world-state': 9999}
    history = allocate(['author.retired:world-state/counter', *registrations], limits)
    lock = allocate(registrations, limits, previous=history)
    build = {
        'schema': 'g2.mixed-runtime-build.v1', 'deployable': True,
        'l2CookedReadback': 'PASS', 'l3': 'PASS',
        'pak': {'path': str(source), 'sha256': recipe['pak']['sha256']},
        'registry': {'resolution': {
            'gameVersion': plan.game_version, 'resolvedOrder': list(plan.order),
            'selected': [item.as_dict() for item in plan.selected],
        }, 'contentLock': lock},
    }
    save_profile = build_world_profile(plan.game_version, build['registry']['resolution']['selected'], lock,
                                      order=plan.order if include_package_identities else None)
    build['bindings'] = {'saveProfile': save_profile}
    managed = managed_build_receipt(build, packages)
    assert managed['contentLock'] == lock
    assert managed['saveProfile'] == save_profile
    _record(recipe_file, managed)
    assert activation.activate_isolated(packages, recipe_file, isolated)['contentLock'] == lock
    verification = activation.verify_isolated_activation(packages, recipe_file, isolated)
    assert verification['contentLock'] == lock
    assert verification['worldProfile'] == verification['saveProfile'] == save_profile

    managed['contentLock']['fingerprint'] = '0' * 64
    _record(recipe_file, managed)
    with pytest.raises(SdkError, match='content lock'):
        activation.verify_isolated_activation(packages, recipe_file, isolated)

    build['registry']['contentLock'] = allocate(['author.addon:world-state/unregistered'], limits)
    with pytest.raises(ValueError, match='content lock'):
        managed_build_receipt(build, packages)


def test_verified_launch_holds_activation_lock_during_process_start(vault):
    isolated, packages, recipe_file, _, _, _ = vault
    activation.activate_isolated(packages, recipe_file, isolated)
    with activation.verified_isolated_launch(packages, recipe_file, isolated) as verification:
        assert verification['status'] == 'VERIFIED'
        with pytest.raises(SdkError, match='holds this isolation'):
            activation.rollback_isolated(isolated)
    assert activation.rollback_isolated(isolated)['status'] == 'ROLLED_BACK'


@pytest.mark.parametrize('case', ['missing', 'version', 'order', 'fingerprint', 'data-only', 'tampered', 'unrelated'])
def test_denied_activation_preserves_runtime(vault, case):
    isolated, packages, receipt, build, source, base = vault
    if case == 'missing':
        packages = (packages[1],)
    elif case == 'version':
        build['profile']['selected'][0]['version'] = '1.3.0'
    elif case == 'order':
        build['profile']['resolvedOrder'].reverse()
    elif case == 'fingerprint':
        build['profile']['fingerprint'] = '1' * 64
    elif case == 'data-only':
        build['scope'] = 'DATA ONLY'
    elif case == 'tampered':
        source.write_bytes(b'changed after build')
    else:
        (base.parent / 'other_P.pak').write_bytes(b'unrelated')
    _record(receipt, build)
    before = {p.name: p.read_bytes() for p in base.parent.iterdir()}
    with pytest.raises((ValueError, SdkError)):
        activation.activate_isolated(packages, receipt, isolated)
    assert {p.name: p.read_bytes() for p in base.parent.iterdir()} == before


def test_replace_failure_restores_previous_profile(vault, monkeypatch):
    isolated, packages, receipt, build, source, base = vault
    active = base.parent / activation.ACTIVE_PAK
    activation.activate_isolated(packages, receipt, isolated)
    original = active.read_bytes()
    source.write_bytes(b'replacement fusion')
    build['pak']['sha256'] = sha256(source.read_bytes()).hexdigest()
    _record(receipt, build)
    commit = activation._write_state
    triggers = 0

    def fail_once(path, state):
        nonlocal triggers
        if path.name == 'active.json':
            triggers += 1
            if triggers == 1:
                assert active.read_bytes() == source.read_bytes()
                raise OSError('injected journal commit failure')
        return commit(path, state)

    monkeypatch.setattr(activation, '_write_state', fail_once)
    with pytest.raises(OSError, match='journal commit failure'):
        activation.activate_isolated(packages, receipt, isolated)
    assert active.read_bytes() == original
    assert (isolated / 'managed-activation/active.json').is_file()
    assert not (isolated / 'managed-activation/pending.json').exists()


def test_interrupted_activation_verification_demands_recovery(vault, monkeypatch):
    isolated, packages, receipt, _, _, base = vault
    active = base.parent / activation.ACTIVE_PAK
    store = activation._write_state

    def stop_on_commit(path, state):
        if path.name == 'active.json':
            raise KeyboardInterrupt
        return store(path, state)

    monkeypatch.setattr(activation, '_write_state', stop_on_commit)
    with pytest.raises(KeyboardInterrupt):
        activation.activate_isolated(packages, receipt, isolated)
    assert active.is_file()
    with pytest.raises(SdkError) as caught:
        activation.verify_isolated_activation(packages, receipt, isolated)
    assert caught.value.code == 'ACTIVATION_RECOVERY_REQUIRED'
    monkeypatch.setattr(activation, '_write_state', store)
    activation.rollback_isolated(isolated)
    assert not active.exists()
    assert not (isolated / 'managed-activation/pending.json').exists()
