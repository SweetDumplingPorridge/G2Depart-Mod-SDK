"""Prepare a standalone Save Infrastructure Mod candidate in a fresh isolated directory."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mods.save_infrastructure.broker import extract_header
from mods.save_infrastructure.launch import BASE, digest

ENGINEERING = ROOT / 'build/Verification/SDK-Engineering'
REFERENCE = ENGINEERING / 'character-talent-tree-isolated-v11/staging-receipt.json'
FIXTURES = {
    0: ENGINEERING / 'character-suite-isolated-v1/user/Saved/SaveGames',
    13: ENGINEERING / 'equipment-isolated-v1/user/Saved/SaveGames',
}
HEADER_DONOR = ENGINEERING / 'character-talent-tree-isolated-v11/user/Saved/SaveGames/GG_save_S_0.sav'
FILES = ('mods/save_infrastructure/backend.py', 'mods/save_infrastructure/broker.py',
         'mods/save_infrastructure/launch.py', 'frameworks/native_save_pair.py',
         'frameworks/save_framework.py')


def require_plain(path):
    for part in (path, *path.parents):
        item = part.lstat()
        if part.is_symlink() or getattr(item, 'st_file_attributes', 0) & 0x400:
            raise ValueError(f'expected a non-linked path: {part}')


def stage(candidate, isolated, *, write_bundle=True):
    candidate, isolated = candidate.absolute(), isolated.absolute()
    allowed = ROOT / 'build/Verification/SaveInfrastructure'
    if (not isolated.is_relative_to(allowed) or isolated.parent != allowed
            or 'isolated' not in isolated.name or isolated.exists()):
        raise ValueError('use a fresh verification directory named isolated-*')
    require_plain(isolated.parent)
    manifest = json.loads((candidate / 'mod-manifest.json').read_bytes())
    previous = json.loads(REFERENCE.read_bytes())
    stock = Path(previous['runtime'])
    pak = candidate / 'cooked_batch.pak'
    locations = candidate / 'preview-locations.json'
    location_path = 'mods/save_infrastructure/preview-locations.json'
    pak_sha = digest(pak)
    if pak_sha != manifest['build']['pak']['sha256']:
        raise ValueError('candidate digest mismatch')
    if digest(locations) != manifest['previewLocationsSha256']:
        raise ValueError('preview location digest mismatch')
    installed_pak_name = f'G2Infra_SaveSlots_{pak_sha[:12]}_P.pak'
    isolated.mkdir()
    runtime, user = isolated / 'runtime', isolated / 'user'
    saves = user / 'Saved/SaveGames'
    saves.mkdir(parents=True)
    host, backups, logs = (isolated / name for name in ('host', 'backups', 'logs'))
    for folder in (host, backups, logs):
        folder.mkdir()

    for item in previous['files']:
        relative = Path(item['runtime'])
        if relative.is_absolute() or '..' in relative.parts or {'saved', 'user'} & set(map(str.lower, relative.parts)):
            raise ValueError('stock receipt contains a nonruntime path')
        source = stock / relative
        require_plain(source)
        if source.stat().st_size != item['bytes']:
            raise ValueError(f'stock size changed: {source}')
        dest = runtime / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, dest)  # immutable stock components, never Saved
    shutil.copyfile(pak, runtime / 'G2_depart/Content/Paks' / installed_pak_name)
    for path in FILES:
        target = host / path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, target)
    shutil.copyfile(locations, host / location_path)
    (host / 'static-save-header.bin').write_bytes(extract_header(HEADER_DONOR.read_bytes()))

    immutable = {}
    for slot, fixtures in FIXTURES.items():
        for bank in 'DS':
            original = fixtures / f'GG_save_{bank}_0.sav'
            require_plain(original)
            immutable[str(original)] = digest(original)
            copy = saves / f'GG_save_{bank}_{slot}.sav'
            shutil.copyfile(original, copy)
            if digest(copy) != immutable[str(original)]:
                raise ValueError('fixture hash mismatch')
    launch = (
        '@echo off\r\nsetlocal\r\ncd /d "%~dp0host"\r\n'
        'python -B -m mods.save_infrastructure.launch'
        ' --runtime "%~dp0runtime" --user "%~dp0user" --header "%~dp0host\\static-save-header.bin"'
        f' --expect {pak_sha} --backups "%~dp0backups" --log-dir "%~dp0logs"\r\n'
        'set "result=%ERRORLEVEL%"\r\n'
        'if not "%result%"=="0" if /i not "%~1"=="--no-pause" pause\r\nexit /b %result%\r\n'
    )
    (isolated / 'Launch-Isolated.cmd').write_bytes(launch.encode('ascii'))
    rollback_script = f"""$ErrorActionPreference = 'Stop'
if (Get-Process -Name G2_depart -ErrorAction SilentlyContinue) {{ throw 'Close G2Depart first' }}
$file = Join-Path $PSScriptRoot 'runtime/G2_depart/Content/Paks/{installed_pak_name}'
if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne '{pak_sha}') {{ throw 'Pak digest mismatch' }}
$target = Join-Path $PSScriptRoot ('rollback-' + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
New-Item -ItemType Directory -Path $target -ErrorAction Stop | Out-Null
[IO.File]::Move($file, (Join-Path $target '{installed_pak_name}'))
Write-Output "Parked the isolated mod: $target"
"""
    (isolated / 'Rollback-Isolated.ps1').write_text(rollback_script, encoding='ascii')
    (isolated / 'Rollback-Isolated.cmd').write_bytes(
        b'@echo off\r\npowershell.exe -NoProfile -File "%~dp0Rollback-Isolated.ps1"\r\nexit /b %ERRORLEVEL%\r\n')
    receipt = {'modId': manifest['modId'], 'sdkRequired': False, 'runtime': str(runtime), 'user': str(user),
               'pak': installed_pak_name, 'sha256': pak_sha, 'initialSlots': [0, 13],
               'fixtureSourceDigests': immutable,
               'launch': str(isolated / 'Launch-Isolated.cmd')}
    (isolated / 'isolation.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')

    if not write_bundle:
        print(json.dumps(receipt, indent=2))
        return
    bundle = candidate / 'Save-Infrastructure-Verification.zip'
    with zipfile.ZipFile(bundle, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(pak, f'Pak/{installed_pak_name}')
        archive.write(candidate / 'mod-manifest.json', 'mod-manifest.json')
        for entry in (*FILES, location_path, 'static-save-header.bin'):
            archive.write(host / entry, 'host/' + entry)
        archive.writestr('README.txt',
            'Save Infrastructure Mod | G2Depart 1.0.52\n'
            'Pak and Windows companion only. No SDK install required.\n'
            'Use the installed verification directory and Launch-Isolated.cmd on the build host.\n'
            'The stock game and any save files are not distributed in this archive.\n')
    with zipfile.ZipFile(bundle) as archive:
        if archive.testzip() or sha256(archive.read(f'Pak/{installed_pak_name}')).hexdigest() != pak_sha:
            raise ValueError('verification archive does not match the built Pak')
    print(json.dumps({**receipt, 'archive': str(bundle), 'archiveSha256': digest(bundle)}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True, type=Path)
    parser.add_argument('--isolated', required=True, type=Path)
    parser.add_argument('--no-bundle', action='store_true')
    args = parser.parse_args()
    stage(args.candidate, args.isolated, write_bundle=not args.no_bundle)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
