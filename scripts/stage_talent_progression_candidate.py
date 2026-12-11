"""Stage a talent candidate with a fresh game runtime and isolated save profile."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.sdk_stage_isolated_runtime import BASE, BASE_SHA, EXE, PREFIXES, link_free, sha, under


ENGINEERING = Path(__file__).resolve().parents[1] / 'build/Verification/SDK-Engineering'
CONTROL_TEMPLATE = ENGINEERING / 'daily-quest-loop-v1/fusion/Isolated-Control.ps1'
PROFILE_NAMES = ('v3', 'v6', 'clean')
SAVE_DIR = 'user/Saved/SaveGames'
REQUIRED_SAVES = {'GG_save_D_0.sav', 'GG_save_S_0.sav', 'GG_save_S_ACHI.sav'}
SOURCE_PAK = 'Source-Candidate.pak'
SHA256 = re.compile(r'[0-9a-f]{64}')


def _require_game_closed():
    status = subprocess.run([
        'powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        'if (Get-Process -Name G2_depart -ErrorAction SilentlyContinue) { exit 1 }',
    ], check=False, capture_output=True)
    if status.returncode:
        raise ValueError('Close all G2_depart processes before staging an isolated save snapshot')


def _plain_file(path):
    if not path.is_file() or not link_free(path):
        raise ValueError(f'unsafe or missing file: {path}')
    return path


def _runtime_plan(baseline):
    receipt = json.loads(_plain_file(baseline / 'staging-receipt.json').read_bytes())
    runtime = baseline / 'runtime'
    base = receipt.get('base', {})
    if (receipt.get('taskId') != 'SDK-CHARACTER-BLINK-V6'
            or Path(receipt.get('runtime', '')) != runtime
            or Path(base.get('path', '')) != runtime / BASE
            or base.get('sha256') != BASE_SHA):
        raise ValueError('unexpected isolated v6 receipt')
    plan = {}
    seen = set()
    for item in receipt['files']:
        raw = item['runtime']
        rel = PurePosixPath(raw)
        if (rel.is_absolute() or raw != rel.as_posix() or '..' in rel.parts or '\\' in raw
                or any(':' in part for part in rel.parts)
                or any(part.casefold() in {'saved', 'user'} for part in rel.parts)
                or not (raw == BASE or raw.startswith(PREFIXES))
                or (raw.casefold().endswith('.pak') and raw != BASE)):
            raise ValueError(f'unsafe runtime path: {raw}')
        if raw.casefold() in seen:
            raise ValueError(f'duplicate runtime path: {raw}')
        seen.add(raw.casefold())
        source = _plain_file(runtime.joinpath(*rel.parts))
        digest = item['sha256']
        if (not SHA256.fullmatch(digest) or type(item['bytes']) is not int
                or source.stat().st_size != item['bytes']
                or (raw == BASE and digest != BASE_SHA) or sha(source) != digest):
            raise ValueError(f'isolated v6 runtime SHA-256 or size mismatch: {source}')
        plan[raw] = (source, item['bytes'], digest)
    if not {BASE, EXE} <= plan.keys():
        raise ValueError('runtime receipt is missing its stock Pak or executable')
    return plan


def _save_plan(profile):
    source = profile / SAVE_DIR
    if not source.is_dir() or not link_free(source):
        raise ValueError(f'unsafe or missing native save directory: {source}')
    saves = {}
    for path in sorted(source.iterdir()):
        if re.fullmatch(r'GG_save_[A-Za-z0-9_]+[.]sav', path.name):
            _plain_file(path)
            saves[path.name] = (path, path.stat().st_size, sha(path))
    if not REQUIRED_SAVES <= saves.keys():
        raise ValueError('selected profile is missing its native world pair or achievement bank')
    return saves


def _ctrl_template(digest):
    text = _plain_file(CONTROL_TEMPLATE).read_text(encoding='utf-8-sig')
    changes = {
        'isolated': '$PSScriptRoot',
        'input': f"(Join-Path $PSScriptRoot '{SOURCE_PAK}')",
        'baseSha': f"'{BASE_SHA}'",
        'candidateSha': f"'{digest}'",
    }
    for key, value in changes.items():
        text, count = re.subn(rf'^\${key} = .+$', lambda _: f'${key} = {value}', text, flags=re.M)
        if count != 1:
            raise ValueError(f'unexpected isolated control template field: {key}')
    if 'probeWatcher' in text or '$probeArgs' in text or '-UserDir="' not in text:
        raise ValueError('isolation template has an unexpected launch path')
    return text


def _copy_checked(source, target, digest):
    shutil.copyfile(source, target)
    if sha(source) != digest or sha(target) != digest:
        raise ValueError(f'copied source failed SHA-256 verification: {source}')


def stage(candidate, output, profile='v6', *, expected_sha=None, from_previous=False,
          prepare_only=False):
    if profile not in PROFILE_NAMES:
        raise ValueError(f'unknown isolated profile: {profile}')
    if profile == 'clean' and from_previous:
        raise ValueError('clean profile cannot be combined with --from-previous')
    destination = Path(output).absolute()
    source_v6 = ENGINEERING / 'character-blink-isolated-v6'
    source_profile = None if profile == 'clean' else ENGINEERING / f'character-blink-isolated-{profile}'
    if from_previous:
        source_profile = ENGINEERING / f'talent-progression-isolated-{profile}'
        previous = json.loads(_plain_file(source_profile / 'staging-receipt.json').read_bytes())
        if (previous.get('taskId'), previous.get('profile'), Path(previous.get('user', ''))) != (
            'SDK-TALENT-PROGRESSION', profile, source_profile / 'user',
        ):
            raise ValueError('unexpected previous talent profile receipt')
    sources = [source_v6]
    if source_profile is not None:
        sources.append(source_profile)
    if ('..' in destination.parts or destination.exists() or destination.is_symlink()
            or destination == ENGINEERING or not under(destination, ENGINEERING)
            or not destination.parent.is_dir() or not link_free(destination.parent)
            or any(under(destination, root) or under(root, destination)
                   for root in sources)):
        raise ValueError(f'output must be fresh and disjoint from both source profiles: {destination}')
    pak = _plain_file(Path(candidate).absolute())
    hashed = sha(pak)
    if (pak.suffix.casefold() != '.pak' or hashed == BASE_SHA
            or (expected_sha is not None and hashed != expected_sha.lower())):
        raise ValueError('candidate SHA-256 or file name mismatch')
    _require_game_closed()
    runtime_plan = _runtime_plan(source_v6)
    saves = _save_plan(source_profile) if source_profile is not None else {}
    controls = _ctrl_template(hashed)
    _require_game_closed()

    destination.mkdir()
    runtime, user = destination / 'runtime', destination / 'user'
    stock = []
    for relative, (source, size, digest) in runtime_plan.items():
        target = runtime / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, target)
        if not os.path.samefile(source, target) or target.stat().st_size != size:
            raise ValueError(f'isolated runtime hardlink mismatch: {target}')
        stock.append({'source': str(source), 'runtime': relative, 'bytes': size, 'sha256': digest,
                      'method': 'verified immutable hardlink'})
    source_copy = destination / SOURCE_PAK
    installed = (runtime / BASE).with_name(
        'G2SDK_Managed_P.pak' if prepare_only else f'G2SDK_{hashed[:12]}_P.pak')
    _copy_checked(pak, source_copy, hashed)
    if not prepare_only:
        _copy_checked(source_copy, installed, hashed)

    user.mkdir()
    save_dir = destination / SAVE_DIR
    if source_profile is not None:
        save_dir.mkdir(parents=True)
    copied = []
    for name, (source, size, digest) in saves.items():
        target = save_dir / name
        _copy_checked(source, target, digest)
        copied.append({'source': str(source), 'destination': str(target), 'bytes': size, 'sha256': digest})
    _require_game_closed()
    if any(sha(item[0]) != item[2] for item in saves.values()):
        raise ValueError('an isolated native save changed while staging')
    if source_profile is not None:
        input_config = source_profile / 'user/Saved/Config/WindowsNoEditor/Input.ini'
        if input_config.exists():
            _plain_file(input_config)
            isolated_config = user / 'Saved/Config/WindowsNoEditor/Input.ini'
            isolated_config.parent.mkdir(parents=True)
            _copy_checked(input_config, isolated_config, sha(input_config))

    receipt = {
        'taskId': 'SDK-TALENT-PROGRESSION', 'profile': profile,
        'sourceProfile': str(source_profile) if source_profile is not None else None,
        'runtime': str(runtime), 'user': str(user), 'executable': str(runtime / EXE),
        'files': stock, 'base': {'path': str(runtime / BASE), 'sha256': BASE_SHA},
        'candidate': {'source': str(pak), 'localCopy': str(source_copy), 'staged': str(installed), 'sha256': hashed},
        'saves': copied, 'launched': False, 'game': 'PENDING',
    }
    (destination / 'staging-receipt.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    if prepare_only:
        return receipt
    (destination / 'Isolated-Control.ps1').write_text(controls, encoding='utf-8-sig')
    for action in ('Launch', 'Verify', 'Rollback', 'Install'):
        (destination / f'{action}-Isolated.cmd').write_text(
            f'@echo off\nsetlocal\npowershell.exe -NoProfile -File "%~dp0Isolated-Control.ps1" -Action {action}\n'
            'set "result=%ERRORLEVEL%"\n'
            'if not "%result%"=="0" if /i not "%~1"=="--no-pause" pause\n'
            'exit /b %result%\n', encoding='ascii',
        )
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pak', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-profile', choices=PROFILE_NAMES, default='v6')
    parser.add_argument('--sha256')
    parser.add_argument('--from-previous', action='store_true', help='copy the existing talent test profile')
    args = parser.parse_args()
    try:
        result = stage(args.pak, args.output, args.source_profile, expected_sha=args.sha256,
                       from_previous=args.from_previous)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
