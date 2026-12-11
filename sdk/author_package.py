'''Author a physical G2 mod archive from an already-cooked, trusted Pak.'''
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

from .author_cli import ensure_parent, parse_source, read_bytes, source_path as resolve_source_path, validate_source
from .author_doctor import REPAK_SHA, digest
from .runtime import runtime_component_bindings
from manager.g2mod_manager.container import ContainerLimits, inspect_container
from manager.g2mod_manager.owned_assets import PAK_MOUNT_POINT, validate_owned_pak_members
from manager.g2mod_manager.pak import Repak

SCHEMA = 'g2.sdk-content.v1'


class AuthorPackageError(ValueError):
    '''Raised when authoring inputs or output are unsafe.'''


def _zip_entry(name):
    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o644 << 16
    return info


def package_owned_mod(source_path, pak_path, output, *, repak_path):
    '''Package a trusted cooked Pak and its source metadata as a new archive.'''
    limit = ContainerLimits().max_member_bytes
    out = Path(output).absolute()
    if '..' in out.parts or ':' in out.name or out.suffix.lower() != '.g2mod':
        raise AuthorPackageError('output needs a .g2mod path without traversal')
    ensure_parent(out)
    if out.exists() or out.is_symlink():
        raise AuthorPackageError('output already exists: ' + str(out))

    binary = Path(repak_path).resolve(strict=True)
    if digest(binary) != REPAK_SHA:
        raise AuthorPackageError('repak binary does not match the pinned digest')
    source_bytes = read_bytes(resolve_source_path(str(source_path)))
    source = parse_source(source_bytes)
    descriptor, _ = validate_source(source, source_bytes)
    owner = descriptor.mod_id

    pak = Path(pak_path).resolve(strict=True)
    if not pak.is_file():
        raise AuthorPackageError('Pak is not a local file')
    pak_size = pak.stat().st_size
    if pak_size < 1 or pak_size > limit:
        raise AuthorPackageError('Pak size is outside ContainerLimits.max_member_bytes')
    pak_sha = digest(pak)

    tools = Repak(binary)
    info = tools.info(pak)
    if info.version != 'V11':
        raise AuthorPackageError('Pak info is not V11')
    if info.mount_point != PAK_MOUNT_POINT:
        raise AuthorPackageError('Pak mount point must be exactly ../../../')
    if info.encrypted is not False:
        raise AuthorPackageError('Pak must not be encrypted')
    names = tools.list(pak)
    hashes = tools.hash_list(pak)
    if not (len(set(names)) == len(names) == info.entries == len(hashes)):
        raise AuthorPackageError('Pak index, listing, and hash list disagree')
    if set(names) != set(hashes):
        raise AuthorPackageError('Pak hash list does not match exact listing')
    validate_owned_pak_members(owner, info.mount_point, hashes)
    runtime_component_bindings([descriptor], {name: (pak, checksum, owner) for name, checksum in hashes.items()})

    manifest = {key: value for key, value in source.items() if key not in ('sourceVersion', 'registrations')}
    manifest['formatVersion'] = 1
    manifest['files'] = [{'path': 'payload/owned.pak', 'size': pak_size, 'sha256': pak_sha}]
    manifest['payloads'] = [{'type': 'pak', 'path': 'payload/owned.pak'}]
    manifest['extensions'] = {**(descriptor.extensions or {}),
                              'g2sdk': {'schema': SCHEMA, 'registrations': source['registrations']}}
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

    with zipfile.ZipFile(out, 'x', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(_zip_entry('g2mod.json'), manifest_bytes)
        state = hashlib.sha256()
        total = 0
        with archive.open(_zip_entry('payload/owned.pak'), 'w') as target, open(pak, 'rb') as origin:
            while True:
                chunk = origin.read(1 << 20)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise AuthorPackageError('streamed Pak exceeded the fixed maximum')
                state.update(chunk)
                target.write(chunk)
        if total != pak_size or state.hexdigest() != pak_sha:
            raise AuthorPackageError('Pak changed while streaming into the archive')

    verified = inspect_container(out)
    return {
        'ok': True,
        'status': 'OFFLINE',
        'archive': str(out),
        'formatVersion': 1,
        'mod_id': owner,
        'sha256': verified.descriptor.artifact_sha256,
        'size': verified.descriptor.artifact_size,
        'runtime': 'NOT_RUN',
        'readiness': {'scope': 'OFFLINE_PACKAGING', 'game_claim': False},
    }
