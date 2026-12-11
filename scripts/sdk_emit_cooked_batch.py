'''Emit a verified cooked-asset pak batch for internal trusted adapters.'''
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Callable, Collection, Mapping

import r7_merged_cooked_common as C

ROOT = 'G2_depart/Content/'
PAK_NAME = 'cooked_batch.pak'
MOUNT = '../../../'
PACKAGE_PART = re.compile(r'[A-Za-z0-9_-]+')
DEVICE = re.compile(r'(?:con|prn|aux|nul|com[0-9]|lpt[0-9])', re.IGNORECASE)
__all__ = ['emit_cooked_batch']

def _plain(path):
    info = os.lstat(path)
    return not stat.S_ISLNK(info.st_mode) and not (
        getattr(info, 'st_file_attributes', 0) & 0x400)

def _text(value):
    return value.decode('utf-8', 'replace') if isinstance(value, bytes) else str(value)

def _prepare(destination):
    dest = Path(destination)
    if not dest.is_absolute() or ".." in dest.parts or os.path.lexists(dest):
        raise ValueError(f'destination must be new and absolute: {dest}')
    if not dest.parent.is_dir():
        raise ValueError(f'destination parent missing: {dest.parent}')
    for chain in (dest.parent, *dest.parent.parents):
        if not _plain(chain):
            raise ValueError(f'reparse/symlink in destination chain: {chain}')
    try:
        dest.mkdir()
    except OSError as exc:
        raise ValueError(f'cannot create destination {dest}: {exc}') from exc
    return dest

def _member(path):
    if not isinstance(path, str) or not path.startswith(ROOT) or not path.endswith('.uasset'):
        raise ValueError(f'unsupported package path: {path!r}')
    components = path[:-len('.uasset')].split('/')
    if any(not PACKAGE_PART.fullmatch(part) or DEVICE.fullmatch(part) for part in components):
        raise ValueError(f'bad package path: {path!r}')
    return PurePosixPath(path)


def _plan(assets, allowlist, owned_assets):
    if not assets and not owned_assets:
        raise ValueError('no assets supplied')
    allowed = list(allowlist)
    if (len(set(allowed)) != len(allowed)
            or set(allowed) != set(assets)):
        raise ValueError('allowlist must be exact, unique, and non-empty')
    seen, members = {}, []
    for name in sorted(assets):
        side = str(_member(name).with_suffix('.uexp'))
        for entry in (name, side):
            if entry.lower() in seen:
                raise ValueError(f'path case collision: {entry!r}')
            seen[entry.lower()] = entry
        members.extend((name, side))
    for name in owned_assets:
        if name.casefold() in seen:
            raise ValueError(f'author asset collides with a generated member: {name}')
        seen[name.casefold()] = name
        members.append(name)
    return sorted(members), sorted(assets)

def _verify(name, wanted, actual, verifier):
    try:
        verifier(name, wanted, actual)
    except Exception as exc:
        raise ValueError(f'reload/verification failed for {name}: {exc}') from exc

def emit_cooked_batch(assets: Mapping[str, dict], allowlist: Collection[str],
                      destination: Path, *,
                      verify_asset: Callable[[str, dict, dict], None],
                      owned_assets: Mapping | None = None) -> dict:
    if not callable(verify_asset):
        raise TypeError("verify_asset must be callable")
    from manager.g2mod_manager.owned_assets import combine_owned_pak_members

    owned_assets = owned_assets or {}
    by_owner = {}
    for member, (_, checksum, owner) in owned_assets.items():
        by_owner.setdefault(owner, {})[member] = checksum
    combine_owned_pak_members(by_owner)
    members, sources = _plan(assets, allowlist, owned_assets)
    dest = _prepare(destination)
    staging, expected = dest / 'staging', dest / 'expected'
    readback, staged = dest / 'readback', {}
    for name in sources:
        rel = _member(name)
        spath = staging.joinpath(*rel.parts)
        want = Path(str(expected.joinpath(*rel.parts)) + '.json')
        back = Path(str(readback.joinpath(*rel.parts)) + '.json')
        for made in (spath.parent, want.parent, back.parent):
            made.mkdir(parents=True, exist_ok=True)
        C.dump_json_compact(assets[name], want)
        C.gui_from_json(want, spath)
        actual = C.gui_to_json(spath, back)
        _verify(name, assets[name], actual, verify_asset)
    for name, (source, checksum, _) in sorted(owned_assets.items()):
        data = C.repak('get', source, name, binary=True)
        if not isinstance(data, bytes) or hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError(f'owned asset digest changed since input verification: {name}')
        target = staging.joinpath(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(data)
    for name in members:
        path = staging.joinpath(*PurePosixPath(name).parts)
        if not path.is_file():
            raise ValueError(f'missing staged package file: {name}')
        staged[name] = C.sha256_file(path)
    found = sorted(p.relative_to(staging).as_posix()
                   for p in staging.rglob('*') if p.is_file())
    if found != members:
        raise ValueError('unexpected staged output set')
    pak = dest / PAK_NAME
    C.repak('pack', staging, pak, '--version', 'V11', '--compression', 'Zlib')
    info = _text(C.repak('info', pak))
    if f'mount point: {MOUNT}' not in info.splitlines():
        raise ValueError('unexpected pak mount point')
    listed = _text(C.repak('list', pak)).splitlines()
    if len(listed) != len(set(listed)):
        raise ValueError('duplicate members in pak listing')
    if sorted(listed) != members:
        raise ValueError('pak listing differs from planned members')
    for name in members:
        data = C.repak('get', pak, name, binary=True)
        if not isinstance(data, bytes):
            raise ValueError(f'non-binary extraction for {name}')
        if hashlib.sha256(data).hexdigest() != staged[name]:
            raise ValueError(f'extraction digest mismatch: {name}')
    receipt = {
        'taskId': 'SDK-M1-COOKED-BATCH-EMITTER',
        'deployable': False,
        'game': 'PENDING',
        'pak': {'name': PAK_NAME, 'mount': MOUNT,
                'sha256': C.sha256_file(pak)},
        'members': [{'path': n, 'sha256': staged[n]} for n in members],
        'sourceAssets': sources,
    }
    C.dump_json_compact(receipt, dest / 'receipt.json')
    return receipt
