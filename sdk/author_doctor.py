#!/usr/bin/env python3
'''Read-only readiness report for the G2Depart authoring SDK.
Usage: python -B -m sdk.author_doctor --game-root PATH --ue-root PATH
       --repak PATH --uassetgui PATH [--blender PATH]
Only paths and fingerprints are inspected. Nothing is executed and no file is
written. stdout carries one JSON object with schema g2sdk.author-doctor.v1.
Exit status is 2 when a required check fails, otherwise 0.
'''
import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

SCHEMA = 'g2sdk.author-doctor.v1'
CHUNK = 1024 * 1024
PAK_REL = Path('G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak')
OFFICIAL_PATCH_REL = PAK_REL.with_name('G2_depart-WindowsNoEditor_0_P.pak')
TARGET_GAME_VERSION = '1.0.54'
VERIFIED_BUILD_GAME_VERSION = '1.0.52'
EXE_REL = Path('G2_depart/Binaries/Win64/G2_depart.exe')
BUILD_REL = Path('Engine/Build/Build.version')
EDITOR_REL = Path('Engine/Binaries/Win64/UE4Editor-Cmd.exe')
PAK_SHA = 'fb307bb742a560766141675392f29eb8a497395f233921f74dc43f7efec217fd'
OFFICIAL_PATCH_SHA = '1283614d3ef98e80926b3789ff517835abf8cbdd80749311074ece7b55cbee3d'
REPAK_SHA = 'fcd538e5994b9bb833622d425ae346f4e0692f02d4b0025114a559f9b6286022'
UASSET_SHA = 'b7d75c0893f1a60e565853ae638bc21f2416cd12c2d9d854e297abb87ceb3263'
ROOT_ENV = {'game_root': 'G2_GAME_ROOT', 'ue_root': 'UE427_ROOT'}
TOOLS = (
    ('repak', 'repak 0.2.3 (Windows)', '--repak', 'REPAK_PATH', ('repak', 'repak.exe')),
    ('uassetgui', 'UAssetGUI 1.1.0 (Windows)', '--uassetgui', 'UASSETGUI_PATH',
     ('UAssetGUI', 'UAssetGUI.exe', 'uassetgui', 'uassetgui.exe')))
BLENDER_ENV = 'BLENDER_PATH'


def choose(explicit, env_name, names=(), env=None, which=None):
    env = os.environ if env is None else env
    which = shutil.which if which is None else which
    for value, source in ((explicit, 'argument'), (env.get(env_name), 'environment')):
        if value and str(value).strip():
            return Path(os.path.abspath(os.path.expanduser(str(value).strip()))), source
    for name in names:
        found = which(name)
        if found:
            return Path(os.path.abspath(str(found))), 'path'
    return None, 'missing'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(CHUNK), b''):
            value.update(block)
    return value.hexdigest()


def record(checks, check_id, required, status, message, path=None, expected=None, actual=None):
    checks.append({'id': check_id, 'required': required, 'status': status,
                   'message': message, 'path': str(path) if path else None,
                   'expected': expected, 'actual': actual})


def file_check(checks, check_id, label, path, sha, hint):
    if path is None:
        return record(checks, check_id, True, 'FAIL', label + ' is not configured' + hint)
    if not os.path.isfile(path):
        return record(checks, check_id, True, 'FAIL',
                      label + ' is missing or not a regular file: ' + str(path), path)
    try:
        actual = digest(path)
    except OSError as exc:
        return record(checks, check_id, True, 'FAIL',
                      label + ' could not be read: ' + type(exc).__name__ + ': ' + str(exc), path)
    ok = actual == sha
    return record(checks, check_id, True, 'PASS' if ok else 'FAIL',
                  label + (' fingerprint matched' if ok else
                           ' fingerprint mismatch at ' + str(path) + ': expected ' + sha + ', got ' + actual),
                  path, sha, actual)


def run_doctor(game_root=None, ue_root=None, repak=None, uassetgui=None, blender=None,
               env=None, which=None, *, game_version=TARGET_GAME_VERSION):
    if game_version not in (TARGET_GAME_VERSION, VERIFIED_BUILD_GAME_VERSION):
        raise ValueError('unrecognized G2Depart version for doctor')
    hashes = {'pak': PAK_SHA, 'repak': REPAK_SHA, 'uassetgui': UASSET_SHA}
    game, game_source = choose(game_root, ROOT_ENV['game_root'], env=env, which=which)
    ue, ue_source = choose(ue_root, ROOT_ENV['ue_root'], env=env, which=which)
    checks, paths = [], {}
    for check_id, label, folder, env_name in (
            ('game.root', 'G2Depart game root', game, ROOT_ENV['game_root']),
            ('engine.root', 'UE 4.27 engine root', ue, ROOT_ENV['ue_root'])):
        ok = folder is not None and folder.is_dir()
        note = ' is present' if ok else ' is missing or not a directory; configure ' + env_name + ': ' + str(folder)
        record(checks, check_id, True, 'PASS' if ok else 'FAIL', label + note, folder)
    paths.update(game_root=str(game) if game else None, ue_root=str(ue) if ue else None)
    exe = game / EXE_REL if game else None
    if exe is None:
        record(checks, 'game.executable', True, 'FAIL', 'Game executable needs a game root')
    elif os.path.isfile(exe):
        record(checks, 'game.executable', True, 'PASS',
               'Game Win64 executable is present (not executed)', exe)
    else:
        record(checks, 'game.executable', True, 'FAIL',
               'Game Win64 executable is missing: ' + str(exe), exe)
    file_check(checks, 'game.stock_pak', 'G2Depart v1.0.52 stock pak',
               game / PAK_REL if game else None, hashes['pak'], '; set G2_GAME_ROOT')
    if game_version == TARGET_GAME_VERSION:
        file_check(checks, 'game.official_patch_pak', 'G2Depart v1.0.54 official patch Pak',
                   game / OFFICIAL_PATCH_REL if game else None, OFFICIAL_PATCH_SHA,
                   '; install the official patch into the local game directory')
    build = ue / BUILD_REL if ue else None
    if build is None:
        record(checks, 'engine.build_version', True, 'FAIL', 'Build.version needs an engine root')
    else:
        try:
            data = json.loads(build.read_text(encoding='utf-8-sig'))
            version = [data['MajorVersion'], data['MinorVersion'], data['PatchVersion']]
            ok = all(type(part) is int for part in version) and version == [4, 27, 2]
            message = 'Engine Build.version is ' + '.'.join(str(item) for item in version)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            ok = False
            message = 'Build.version unreadable or malformed: ' + type(exc).__name__ + ': ' + str(exc)
        record(checks, 'engine.build_version', True, 'PASS' if ok else 'FAIL', message, build, '4.27.2')
    editor = ue / EDITOR_REL if ue else None
    if editor is None:
        record(checks, 'engine.editor_command', True, 'FAIL', 'Editor command needs an engine root')
    elif os.path.isfile(editor):
        record(checks, 'engine.editor_command', True, 'PASS',
               'UE4Editor-Cmd.exe is present (not executed)', editor)
    else:
        record(checks, 'engine.editor_command', True, 'FAIL',
               'UE4Editor-Cmd.exe is missing: ' + str(editor), editor)
    explicit = {'repak': repak, 'uassetgui': uassetgui}
    for key, label, flag, env_name, names in TOOLS:
        path, _ = choose(explicit[key], env_name, names, env=env, which=which)
        paths[key] = str(path) if path else None
        file_check(checks, 'tool.' + key, label, path, hashes[key],
                   '; pass ' + flag + ', set ' + env_name + ', or put it on PATH')
    blender_path, _ = choose(blender, BLENDER_ENV, ('blender', 'blender.exe'), env=env, which=which)
    paths['blender'] = str(blender_path) if blender_path else None
    if blender_path is None:
        record(checks, 'tool.blender', False, 'OPTIONAL_MISSING', 'Blender is not configured or found')
    elif os.path.isfile(blender_path):
        record(checks, 'tool.blender', False, 'FOUND_UNVERIFIED',
               'Blender is present but not executed or fingerprinted; version and features are unverified',
               blender_path)
    else:
        record(checks, 'tool.blender', False, 'OPTIONAL_MISSING',
               'Blender is missing or not a regular file: ' + str(blender_path), blender_path)
    failed = [item['id'] for item in checks if item['required'] and item['status'] != 'PASS']
    return {'schema': SCHEMA, 'status': 'NOT_READY' if failed else 'READY',
            'targetGameVersion': game_version,
            'buildCompatibility': 'NOT_VERIFIED' if game_version == TARGET_GAME_VERSION else 'VERIFIED_BASELINE',
            'ready': not failed, 'runtime': {'status': 'NOT_RUN', 'executed': False, 'writes': False},
            'checks': checks, 'failed_checks': failed, 'paths': paths,
            'sources': {'game_root': game_source, 'ue_root': ue_source},
            'diagnostics': [item for item in checks if item['status'] != 'PASS'],
            'exit_code': 2 if failed else 0}


def main(argv=None):
    parser = argparse.ArgumentParser(prog='python -B -m sdk.author_doctor')
    for flag in ('--game-root', '--ue-root', '--repak', '--uassetgui', '--blender'):
        parser.add_argument(flag, metavar='PATH')
    parser.add_argument('--game-version', choices=(TARGET_GAME_VERSION, VERIFIED_BUILD_GAME_VERSION),
                        default=TARGET_GAME_VERSION)
    args = parser.parse_args(argv)
    report = run_doctor(args.game_root, args.ue_root, args.repak, args.uassetgui, args.blender,
                        game_version=args.game_version)
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return report['exit_code']


if __name__ == '__main__':
    sys.exit(main())
