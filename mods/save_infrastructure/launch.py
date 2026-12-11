"""Supervise an isolated G2Depart and its independent Save Infrastructure Mod."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
import time

from .broker import SaveMenuBroker, load_preview_locations
from .backend import _local_directory

BASE = 'G2_depart-WindowsNoEditor.pak'
BASE_SHA256 = 'fb307bb742a560766141675392f29eb8a497395f233921f74dc43f7efec217fd'
TITLE = '/Game/Z_map/00_main_menu/MAP_000_main_menu_001'


def digest(file, *, report=False):
    total = file.stat().st_size
    checkpoint = 10
    hashed = sha256()
    with file.open('rb') as stream:
        while block := stream.read(4 * 1024 * 1024):
            hashed.update(block)
            percent = stream.tell() * 100 // total
            if report and checkpoint <= percent < 100:
                print(f'Base Pak SHA-256: {percent}%', flush=True)
                checkpoint = percent + 10
    return hashed.hexdigest()


def require_absent_game():
    output = subprocess.run(['tasklist.exe', '/FI', 'IMAGENAME eq G2_depart.exe', '/FO', 'CSV', '/NH'],
                            capture_output=True, check=True).stdout
    if b'"g2_depart.exe"' in output.lower():
        raise RuntimeError('Close the existing G2Depart game before opening the isolated release.')


def launch(runtime, user, expect, header, backups, log_dir):
    runtime, user, backups, log_dir = map(_local_directory, (runtime, user, backups, log_dir))
    if runtime == user or user.is_relative_to(runtime) or runtime.is_relative_to(user):
        raise ValueError('the isolated user and runtime roots must be disjoint')
    if 'isolated' not in runtime.parent.name.casefold() or 'isolated' not in user.parent.name.casefold():
        raise ValueError('this verification launcher operates in a named isolated directory')
    if sys.platform != 'win32':
        raise OSError('this verification package requires Windows')
    if not re.fullmatch(r'[a-f0-9]{64}', expect):
        raise ValueError('invalid candidate digest')
    require_absent_game()
    candidate = f'G2Infra_SaveSlots_{expect[:12]}_P.pak'
    paks = _local_directory(runtime / 'G2_depart/Content/Paks')
    found = {path.relative_to(paks).as_posix() for path in paks.rglob('*.pak')}
    if found != {BASE, candidate}:
        raise RuntimeError('unexpected Pak inventory in the isolated runtime')
    print('Checking the original Pak and the independent Save Infrastructure Mod...', flush=True)
    if digest(paks / BASE, report=True) != BASE_SHA256 or digest(paks / candidate) != expect:
        raise RuntimeError('Pak SHA-256 mismatch')
    return supervise_game(*start_game_with_broker(runtime, user, header, backups, log_dir))


def start_game_with_broker(runtime, user, header, backups, log_dir, *, continue_check=None,
                           profile_notice=None, locations=None):
    """Start a runtime whose Pak inventory the selected launcher already verified."""
    require_absent_game()
    save_dir = user / 'Saved/SaveGames'
    save_dir.mkdir(parents=True, exist_ok=True)
    broker = SaveMenuBroker(save_dir, backups, header.read_bytes(),
                            locations=load_preview_locations() if locations is None else locations,
                            continue_check=continue_check, profile_notice=profile_notice)
    log = log_dir / (time.strftime('game-%Y%m%d-%H%M%S') + '.log')
    exe = runtime / 'G2_depart/Binaries/Win64/G2_depart.exe'
    args = [str(exe), TITLE, '-windowed', '-ResX=1280', '-ResY=720', '-WinX=80', '-WinY=80',
            f'-UserDir={user}', f'-abslog={log}']
    process = subprocess.Popen(args, cwd=runtime)
    print(f'Save service ready. Started isolated G2Depart (PID {process.pid}).', flush=True)
    print(f'Log: {log}', flush=True)
    return process, broker


def supervise_game(process, broker):
    while process.poll() is None:
        try:
            if broker.step():
                print('Save menu request processed.', flush=True)
        except PermissionError:
            pass
        except (OSError, ValueError) as error:
            # Game readers can temporarily hold a state packet open.
            print(f'Save menu service: {error}', flush=True)
            time.sleep(0.5)
        time.sleep(0.15)
    return process.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('runtime', 'user', 'header', 'backups', 'log-dir'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--expect', required=True)
    args = parser.parse_args(argv)
    try:
        return launch(args.runtime, args.user, args.expect, args.header, args.backups, args.log_dir)
    except (OSError, RuntimeError, ValueError) as error:
        print(f'Save Infrastructure launch failed: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
