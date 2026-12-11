"""Stage only reviewed immutable files and copy a selected isolated profile."""
import hashlib
import json
import os
import subprocess
import sys

import pytest

from scripts import stage_managed_sdk_candidate as managed
from scripts import stage_talent_progression_candidate as stager


def digest(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(stager, 'ENGINEERING', tmp_path)
    monkeypatch.setattr(stager, '_require_game_closed', lambda: None)
    monkeypatch.setattr(stager, 'BASE_SHA', digest(b'stock game data'))
    baseline = tmp_path / 'character-blink-isolated-v6'
    files = []
    for rel, data in ((stager.BASE, b'stock game data'), (stager.EXE, b'stock executable')):
        path = baseline / 'runtime' / rel
        path.parent.mkdir(parents=True)
        path.write_bytes(data)
        files.append({'runtime': rel, 'bytes': len(data), 'sha256': digest(data)})
    receipt = baseline / 'staging-receipt.json'
    receipt.write_text(json.dumps({
        'taskId': 'SDK-CHARACTER-BLINK-V6', 'runtime': str(baseline / 'runtime'),
        'base': {'path': str(baseline / 'runtime' / stager.BASE), 'sha256': stager.BASE_SHA},
        'files': files,
    }), encoding='utf-8')
    for version in ('v3', 'v6'):
        saves = tmp_path / f'character-blink-isolated-{version}' / stager.SAVE_DIR
        saves.mkdir(parents=True)
        for name in ('GG_save_D_0.sav', 'GG_save_S_0.sav', 'GG_save_S_ACHI.sav'):
            (saves / name).write_bytes(f'{version}/{name}'.encode())
        (saves / 'G2SDK_CharacterProbe.sav').write_bytes(b'diagnostic snapshot')
    candidate = tmp_path / 'fused.pak'
    candidate.write_bytes(b'fused candidate')
    return candidate, tmp_path / 'stage', baseline, receipt


@pytest.mark.skipif(not stager.CONTROL_TEMPLATE.is_file(), reason="requires a locally built launcher template")
def test_stages_selected_native_profile_and_standalone_controls(library):
    candidate, out, baseline, _ = library
    receipt = stager.stage(candidate, out, 'v3')
    assert receipt['profile'] == 'v3' and receipt['launched'] is False
    assert os.path.samefile(out / 'runtime' / stager.BASE, baseline / 'runtime' / stager.BASE)
    pak_copy = out / 'Source-Candidate.pak'
    assert pak_copy.read_bytes() == candidate.read_bytes()
    assert not os.path.samefile(pak_copy, candidate)
    saves = out / stager.SAVE_DIR
    assert sorted(p.name for p in saves.iterdir()) == ['GG_save_D_0.sav', 'GG_save_S_0.sav', 'GG_save_S_ACHI.sav']
    assert (saves / 'GG_save_S_0.sav').read_bytes().startswith(b'v3/')
    prior = baseline.parent / 'character-blink-isolated-v3' / stager.SAVE_DIR
    assert not os.path.samefile(saves / 'GG_save_S_0.sav', prior / 'GG_save_S_0.sav')
    control = (out / 'Isolated-Control.ps1').read_text(encoding='utf-8-sig')
    assert '$isolated = $PSScriptRoot' in control
    assert "$input = (Join-Path $PSScriptRoot 'Source-Candidate.pak')" in control
    assert '-UserDir="' in control
    assert 'probeWatcher' not in control and 'isolated-v6' not in control
    for action in ('Launch', 'Verify', 'Rollback', 'Install'):
        assert f'-Action {action}' in (out / f'{action}-Isolated.cmd').read_text()
    result = subprocess.run([
        'powershell.exe', '-NoProfile', '-NonInteractive', '-File', str(out / 'Isolated-Control.ps1'),
        '-Action', 'Verify',
    ], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'Verified' in result.stdout


@pytest.mark.skipif(not stager.CONTROL_TEMPLATE.is_file(), reason="requires a locally built launcher template")
def test_clean_profile_uses_stock_runtime_with_no_inherited_user_files(library):
    candidate, out, baseline, _ = library
    config = baseline / 'user/Saved/Config/WindowsNoEditor/Input.ini'
    config.parent.mkdir(parents=True)
    config.write_bytes(b'fixture input bindings')

    receipt = stager.stage(candidate, out, 'clean', prepare_only=True)

    assert receipt['profile'] == 'clean'
    assert receipt['sourceProfile'] is None
    assert receipt['saves'] == []
    assert receipt['launched'] is False
    assert (out / 'user').is_dir()
    assert not list((out / 'user').iterdir())
    assert os.path.samefile(out / 'runtime' / stager.BASE, baseline / 'runtime' / stager.BASE)
    assert not (out / 'runtime' / stager.BASE).with_name('G2SDK_Managed_P.pak').exists()
    assert config.read_bytes() == b'fixture input bindings'


def test_clean_profile_rejects_previous_saves(library):
    candidate, out, _, _ = library
    with pytest.raises(ValueError, match='clean.*from.previous'):
        stager.stage(candidate, out, 'clean', from_previous=True)
    assert not out.exists()


def test_managed_cli_accepts_clean_profile(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', [
        'stage_managed_sdk_candidate.py', 'first.g2mod', '--build-receipt', 'build.json',
        '--output', 'destination', '--source-profile', 'clean',
    ])

    def fake_prepare(receipt, packages, output, *, profile, from_previous):
        return [receipt, packages, output, profile, from_previous]

    monkeypatch.setattr(managed, 'prepare', fake_prepare)
    managed.main()

    assert json.loads(capsys.readouterr().out) == [
        'build.json', ['first.g2mod'], 'destination', 'clean', False,
    ]


def test_unknown_candidate_and_unreviewed_paths_fail_before_staging(library):
    candidate, out, _, receipt = library
    with pytest.raises(ValueError, match='candidate SHA-256'):
        stager.stage(candidate, out, 'v6', expected_sha='0' * 64)
    assert not out.exists()
    document = json.loads(receipt.read_bytes())
    document['files'].append({'runtime': '../escape.exe', 'bytes': 1, 'sha256': '0' * 64})
    receipt.write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(ValueError, match='unsafe runtime path'):
        stager.stage(candidate, out, 'v6')
    assert not out.exists()
