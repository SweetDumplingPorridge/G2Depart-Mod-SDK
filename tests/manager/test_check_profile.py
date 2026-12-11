"""Exercise profile policy on real, read-only .g2mod containers."""

import hashlib
import json
import zipfile
from dataclasses import replace

from manager.g2mod_manager.cli import main
from sdk.platform_sdk import ExclusiveGroupRule, resolve_profile


def _package(directory, mod_id, version='1.0.0', dependencies=(), *, game_version='>=1.0.52 <1.0.53'):
    path = directory / f'{mod_id}-{version}.g2mod'
    member = 'payload/sample.pak'
    payload = b'fixture data'
    manifest = {
        'formatVersion': 1,
        'id': mod_id,
        'name': mod_id,
        'version': version,
        'target': {'gameId': 'g2depart', 'gameVersion': game_version,
                   'engineVersion': '4.27', 'pakVersion': 'V11'},
        'dependencies': list(dependencies),
        'files': [{'path': member, 'size': len(payload),
                   'sha256': hashlib.sha256(payload).hexdigest()}],
        'payloads': [{'path': member, 'type': 'pak'}],
    }
    with zipfile.ZipFile(path, 'x') as archive:
        archive.writestr('g2mod.json', json.dumps(manifest))
        archive.writestr(member, payload)
    return path


def _dep(kind='required', version='>=1.0.0 <2.0.0'):
    return {'id': 'author.base', 'kind': kind, 'version': version}


def _run(capsys, *paths, options=()):
    code = main(['check-profile', *(str(p) for p in paths), *options])
    output = capsys.readouterr()
    assert bool(output.out) == (code == 0)
    assert bool(output.err) == (code != 0)
    return code, json.loads(output.out or output.err)


def test_profile_reports_verified_artifacts_in_resolved_order(tmp_path, capsys):
    base = _package(tmp_path, 'author.base', '1.3.0')
    addon = _package(tmp_path, 'author.addon', dependencies=[_dep()])
    before = {p: p.read_bytes() for p in (base, addon)}
    code, result = _run(capsys, addon, base)
    assert code == 0
    assert result['resolvedOrder'] == ['author.base', 'author.addon']
    assert result['gameVersion'] == '1.0.52'
    assert result['selected'][0]['version'] == '1.3.0'
    assert [p['artifactSha256'] for p in result['selected']] == [
        hashlib.sha256(before[path]).hexdigest() for path in (base, addon)
    ]
    assert _run(capsys, base, addon)[1] == result
    from manager.g2mod_manager.profile_cli import check_package_profile

    plan = check_package_profile([addon, str(base)])
    assert list(plan.order) == result['resolvedOrder']
    assert plan.fingerprint == result['fingerprint']
    assert {p: p.read_bytes() for p in (base, addon)} == before


def test_check_profile_rejects_absent_required_dependency(tmp_path, capsys):
    addon = _package(tmp_path, 'author.addon', dependencies=[_dep()])
    code, report = _run(capsys, addon)
    assert code == 2
    assert report['status'] == 'ERROR'
    assert report['error']['code'] == 'DEPENDENCY_RESOLUTION_FAILED'
    assert 'selected' not in report


def test_check_profile_preserves_optional_dependency_policy(tmp_path, capsys):
    addon = _package(tmp_path, 'author.addon', dependencies=[_dep('optional')])
    code, report = _run(capsys, addon)
    assert code == 0
    assert report['warnings'][0]['code'] == 'OPTIONAL_DEPENDENCY_ABSENT'

    wrong = _package(tmp_path, 'author.base', '0.9.0')
    code, report = _run(capsys, addon, wrong)
    assert code == 2
    assert report['error']['code'] == 'PROFILE_ACKNOWLEDGEMENT_REQUIRED'
    assert report['error']['details']['warnings'][0]['code'] == 'OPTIONAL_DEPENDENCY_UNSATISFIED'
    assert 'resolvedOrder' not in report


def test_check_profile_rejects_deactivation(tmp_path, capsys, monkeypatch):
    from manager.g2mod_manager import profile_cli

    def resolve_with_exclusive_group(descriptors, profile):
        rule = ExclusiveGroupRule('sample', winner='author.base', members=('author.base', 'author.addon'))
        return resolve_profile(descriptors, replace(profile, exclusive_groups=(rule,)))

    monkeypatch.setattr(profile_cli, 'resolve_profile', resolve_with_exclusive_group)
    base = _package(tmp_path, 'author.base')
    addon = _package(tmp_path, 'author.addon')
    code, report = _run(capsys, base, addon)
    assert code == 2
    assert report['error']['code'] == 'PROFILE_DEACTIVATED_MODS'
    assert report['error']['details']['deactivated'] == ['author.addon']
    assert 'resolvedOrder' not in report

def test_check_profile_rejects_wrong_dependency_version(tmp_path, capsys):
    old = _package(tmp_path, 'author.base', '0.9.0')
    addon = _package(tmp_path, 'author.addon', dependencies=[_dep()])
    code, report = _run(capsys, addon, old)
    assert code == 2
    assert report['error']['code'] == 'DEPENDENCY_RESOLUTION_FAILED'
    assert report['error']['details']['affected']


def test_check_profile_rejects_duplicate_active_id_and_game_mismatch(tmp_path, capsys):
    old = _package(tmp_path, 'author.base', '1.0.0')
    new = _package(tmp_path, 'author.base', '1.1.0')
    assert _run(capsys, old, new)[1]['error']['code'] == 'DUPLICATE_ACTIVE_ID'
    assert _run(capsys, old, options=('--game-version', '1.0.53'))[1]['error']['code'] == 'TARGET_UNSATISFIED'


def test_check_profile_rejects_tampered_container(tmp_path, capsys):
    path = _package(tmp_path, 'author.base')
    path.write_bytes(path.read_bytes().replace(b'fixture data', b'tampered !!!'))
    code, report = _run(capsys, path)
    assert code == 2
    assert report['error']['code'] == 'INVALID_MOD_PACKAGE'
    assert report['error']['details']['path'] == str(path)
