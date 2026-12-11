"""Package public SDK declarations without executing external tools."""
from __future__ import annotations

import hashlib
import json
import stat
import zipfile
from pathlib import Path

from .author_cli import ensure_parent, parse_source, read_bytes, source_path as resolve_source_path, validate_source
from .author_package import AuthorPackageError, SCHEMA, _zip_entry
from manager.g2mod_manager.container import inspect_container

DECLARATION_KINDS = frozenset({'attachment', 'character', 'daily-quest', 'talent', 'talent-tree', 'weapon'})


def _safe_path(value):
    path = Path(value).absolute()
    if '..' in path.parts or ':' in path.name:
        raise AuthorPackageError('path must not contain traversal or alternate streams')
    for candidate in [path, *path.parents]:
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise AuthorPackageError('path must not contain a link or reparse point')
    return path


def package_daily_quest_mod(source_path, output, *, repak_path=None):
    """Create a daily-only .g2mod. The legacy repak_path argument is unused."""
    return _package(source_path, output, {'daily-quest'})


def package_declaration_mod(source_path, output):
    """Create a .g2mod containing validated, data-only SDK registrations."""
    return _package(source_path, output, DECLARATION_KINDS)


def _package(source_path, output, allowed):
    out = _safe_path(output)
    if out.suffix.lower() != '.g2mod':
        raise AuthorPackageError('output needs a .g2mod path')
    ensure_parent(out)
    if out.exists() or out.is_symlink():
        raise AuthorPackageError('output already exists: ' + str(out))
    source_file = _safe_path(resolve_source_path(str(_safe_path(source_path))))
    source_bytes = read_bytes(source_file)
    source = parse_source(source_bytes)
    descriptor, _ = validate_source(source, source_bytes)
    if 'g2runtime' in (descriptor.extensions or {}):
        raise AuthorPackageError('runtime components require package --pak with their owned assets')
    registrations = source['registrations']
    if not registrations or any(item['kind'] not in allowed for item in registrations):
        allowed_kinds = ', '.join(sorted(allowed))
        raise AuthorPackageError(
            'declarations-only packaging requires non-empty registrations of supported kinds: ' + allowed_kinds
        )
    declaration = {'schema': SCHEMA, 'registrations': registrations}
    payload = json.dumps(declaration, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    manifest = {key: value for key, value in source.items() if key not in ('sourceVersion', 'registrations')}
    member = 'payload/declarations.json'
    manifest.update(formatVersion=1, files=[{'path': member, 'size': len(payload),
                    'sha256': hashlib.sha256(payload).hexdigest()}],
                    payloads=[{'type': 'sdk-declarations', 'path': member}],
                    extensions={**(descriptor.extensions or {}), 'g2sdk': declaration})
    manifest_bytes = json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
    _safe_path(out)
    with zipfile.ZipFile(out, 'x', compression=zipfile.ZIP_STORED) as archive:
        archive.writestr(_zip_entry('g2mod.json'), manifest_bytes)
        archive.writestr(_zip_entry(member), payload)
    verified = inspect_container(out)
    return {'ok': True, 'status': 'OFFLINE', 'archive': str(out), 'formatVersion': 1,
            'mod_id': descriptor.mod_id, 'sha256': verified.descriptor.artifact_sha256,
            'size': verified.descriptor.artifact_size, 'runtime': 'NOT_RUN',
            'payload_type': 'sdk-declarations',
            'readiness': {'scope': 'OFFLINE_DECLARATION_PACKAGING', 'game_claim': False}}
