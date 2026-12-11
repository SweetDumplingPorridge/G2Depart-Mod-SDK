from __future__ import annotations

import codecs, hashlib, json, math, re, stat, unicodedata, zipfile, zlib
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping, NamedTuple

from sdk.platform_sdk import ModDescriptor, load_descriptor

__all__ = ['ContainerInspection', 'ContainerLimits', 'inspect_container']
_MANIFEST = 'g2mod.json'
_CHUNK = 1 << 20
_NUL, _BACKSLASH = chr(0), chr(92)
_SHA256 = re.compile('[0-9a-f]{64}')
_DEVICE = re.compile('(?:con|prn|aux|nul|conin[$]|conout[$]|com[1-9¹²³]|lpt[1-9¹²³])(?:[.].*)?$', re.IGNORECASE)
_RESERVED = frozenset('<>:' + chr(34) + '|?*')
_FORBIDDEN = frozenset(('.g2mod', '.zip', '.exe', '.dll', '.so', '.dylib', '.com', '.msi', '.scr', '.bat', '.cmd', '.ps1', '.sh', '.py', '.pyc', '.pyd', '.js', '.mjs', '.cjs', '.lua', '.vbs', '.wsf', '.hta', '.lnk', '.reg', '.jar'))
_COMPRESSION = frozenset((zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED))
_METADATA = ('id', 'name', 'version', 'target', 'build', 'description', 'authors', 'license', 'dependencies', 'incompatibilities', 'loadAfter', 'loadBefore', 'requiredFeatures', 'extensions')
_TOP_KEYS = frozenset(_METADATA + ('formatVersion', 'files', 'payloads'))
_FILE_KEYS = frozenset(('path', 'size', 'sha256'))
_PAYLOAD_KEYS = frozenset(('type', 'path'))
_DECLARATIONS = 'payload/declarations.json'
_SDK_SCHEMA = 'g2.sdk-content.v1'
_INT_LIMITS = ('max_total_compressed', 'max_total_uncompressed', 'max_member_bytes', 'max_members', 'max_manifest_bytes', 'max_path_depth')

@dataclass(frozen=True, slots=True)
class ContainerLimits:
    max_total_compressed: int = 256 << 20
    max_total_uncompressed: int = 512 << 20
    max_member_bytes: int = 128 << 20
    max_members: int = 4096
    max_manifest_bytes: int = 1 << 20
    max_ratio: float = 200.0
    max_path_depth: int = 16

    def __post_init__(self) -> None:
        for name in _INT_LIMITS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f'ContainerLimits.{name} must be a positive integer')
        ratio = self.max_ratio
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or ratio <= 0 or (isinstance(ratio, float) and not math.isfinite(ratio)):
            raise ValueError('ContainerLimits.max_ratio must be a positive finite number')

class ContainerInspection(NamedTuple):
    descriptor: ModDescriptor
    payloads: tuple[str, ...]
    digests: Mapping[str, str]

def _unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f'duplicate JSON key {key!r}')
        out[key] = value
    return out

def _constant(token):
    raise ValueError(f'non-finite JSON number {token}')

def _check_name(name, limits):
    if not name or _NUL in name or _BACKSLASH in name:
        raise ValueError(f'unsafe member name {name!r}')
    if name.startswith('/') or (len(name) > 1 and name[1] == ':'):
        raise ValueError(f'absolute member name {name!r}')
    if unicodedata.normalize('NFC', name) != name:
        raise ValueError(f'member name is not NFC: {name!r}')
    parts = name.split('/')
    if len(parts) > limits.max_path_depth:
        raise ValueError(f'member path is too deep: {name!r}')
    for part in parts:
        if not part or part in ('.', '..'):
            raise ValueError(f'unsafe member path: {name!r}')
        if part != part.rstrip(' .'):
            raise ValueError(f'member component ends with dot or space: {name!r}')
        if _DEVICE.match(part):
            raise ValueError(f'reserved device name: {name!r}')
        if any(char in _RESERVED or ord(char) < 32 for char in part):
            raise ValueError(f'reserved character in member: {name!r}')
    if any(parts[-1].lower().endswith(suffix) for suffix in _FORBIDDEN):
        raise ValueError(f'forbidden member type: {name!r}')

def _index(archive, limits):
    infos = archive.infolist()
    if not infos or len(infos) > limits.max_members:
        raise ValueError('container has an invalid member count')
    members = {}
    prefix_case = {}
    manifest = None
    compressed = uncompressed = 0
    for info in infos:
        name = info.filename
        _check_name(name, limits)
        if info.is_dir() or name.endswith('/') or info.external_attr & 0x10 or info.flag_bits & 0x1 or info.compress_type not in _COMPRESSION:
            raise ValueError(f'invalid member {name!r}')
        if _NUL in info.orig_filename or _BACKSLASH in info.orig_filename:
            raise ValueError(f'unsafe member name {info.orig_filename!r}')
        mode = info.external_attr >> 16
        if mode and stat.S_IFMT(mode) not in (0, stat.S_IFREG):
            raise ValueError(f'special member is not allowed: {name!r}')
        folded = name.casefold()
        if folded in members:
            raise ValueError(f'duplicate member path {name!r}')
        if folded.endswith('/' + _MANIFEST):
            raise ValueError(f'nested manifest is not allowed: {name!r}')
        parts = name.split('/')
        for position in range(1, len(parts)):
            prefix = '/'.join(parts[:position])
            key = prefix.casefold()
            previous = prefix_case.get(key)
            if previous is None:
                prefix_case[key] = prefix
            elif previous != prefix:
                raise ValueError(f'mixed-case directory prefix: {prefix!r}')
        members[folded] = name
        if info.file_size > limits.max_member_bytes or (info.file_size and not info.compress_size) or (info.compress_size and info.file_size / info.compress_size > limits.max_ratio):
            raise ValueError(f'invalid member size {name!r}')
        compressed += info.compress_size
        uncompressed += info.file_size
        if compressed > limits.max_total_compressed or uncompressed > limits.max_total_uncompressed:
            raise ValueError('container exceeds configured size limits')
        if name == _MANIFEST:
            manifest = info
    if manifest is None:
        raise ValueError('g2mod.json is missing from the container root')
    if manifest.file_size > limits.max_manifest_bytes:
        raise ValueError('manifest is too large')
    if set(prefix_case) & set(members):
        raise ValueError('file/directory ambiguity')
    return manifest, members

def _manifest(archive, info, limits):
    with archive.open(info, 'r') as stream:
        data = stream.read(limits.max_manifest_bytes + 1)
    if len(data) > limits.max_manifest_bytes or data.startswith(codecs.BOM_UTF8):
        raise ValueError('manifest must be bounded UTF-8 without BOM')
    try:
        raw = json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
    except UnicodeDecodeError as exc:
        raise ValueError('manifest is not valid UTF-8') from exc
    except json.JSONDecodeError as exc:
        raise ValueError('manifest is not valid JSON') from exc
    if not isinstance(raw, dict):
        raise ValueError('manifest must be a JSON object')
    unknown = set(raw) - _TOP_KEYS
    if unknown:
        raise ValueError(f'unknown manifest keys: {sorted(unknown)!r}')
    if type(raw.get('formatVersion')) is not int or raw['formatVersion'] != 1:
        raise ValueError('unsupported g2mod formatVersion')
    if any(raw.get(key) in (None, '') for key in ('id', 'name', 'version', 'target')):
        raise ValueError('manifest metadata is missing')
    return raw

def _declarations(raw):
    files = raw.get('files')
    if not isinstance(files, list) or not files:
        raise ValueError('manifest files must be a non-empty list')
    entries = {}
    for item in files:
        if not isinstance(item, dict) or set(item) - _FILE_KEYS:
            raise ValueError('invalid manifest file entry')
        name, size, digest = item.get('path'), item.get('size'), item.get('sha256')
        if not isinstance(name, str) or not name or type(size) is not int or size < 0 or not isinstance(digest, str) or not _SHA256.fullmatch(digest):
            raise ValueError('invalid manifest file entry')
        folded = name.casefold()
        if folded in entries:
            raise ValueError(f'duplicate manifest path {name!r}')
        entries[folded] = (name, size, digest)
    payloads = raw.get('payloads')
    if not isinstance(payloads, list) or not payloads:
        raise ValueError('manifest payloads must be a non-empty list')
    result = []
    seen = set()
    declaration_payload = False
    for item in payloads:
        if not isinstance(item, dict) or set(item) - _PAYLOAD_KEYS:
            raise ValueError('invalid manifest payload entry')
        name = item.get('path')
        kind = item.get('type')
        if kind == 'sdk-declarations':
            if name != _DECLARATIONS:
                raise ValueError('sdk-declarations needs exact payload/declarations.json path')
            declaration_payload = True
        elif kind != 'pak' or not isinstance(name, str) or not name.lower().endswith('.pak'):
            raise ValueError('payload must be a pak member or sdk-declarations')
        folded = name.casefold()
        if folded in seen or folded not in entries or entries[folded][0] != name:
            raise ValueError(f'invalid or duplicate payload {name!r}')
        seen.add(folded)
        result.append(name)
    if declaration_payload:
        if len(payloads) != 1 or set(entries) != {_DECLARATIONS}:
            raise ValueError('sdk-declarations cannot mix other payloads or members')
        extensions = raw.get('extensions')
        if not isinstance(extensions, dict):
            raise ValueError('sdk-declarations requires manifest extensions.g2sdk')
        _sdk_declaration(extensions.get('g2sdk'))
    return entries, tuple(result)


def _sdk_declaration(value):
    if (not isinstance(value, dict) or set(value) != {'schema', 'registrations'}
            or value.get('schema') != _SDK_SCHEMA
            or not isinstance(value.get('registrations'), list) or not value['registrations']):
        raise ValueError('invalid SDK declaration schema or registrations')
    return value


def _verify_declaration_payload(archive, raw, limits):
    if not any(item['type'] == 'sdk-declarations' for item in raw['payloads']):
        return
    with archive.open(_DECLARATIONS, 'r') as stream:
        data = stream.read(limits.max_manifest_bytes + 1)
    if len(data) > limits.max_manifest_bytes or data.startswith(codecs.BOM_UTF8):
        raise ValueError('SDK declarations must be bounded UTF-8 without BOM')
    try:
        value = json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError('SDK declarations must be strict UTF-8 JSON') from exc
    _sdk_declaration(value)
    # Canonical serialization also distinguishes bools from integer values.
    if json.dumps(value, sort_keys=True, ensure_ascii=False) != json.dumps(raw['extensions']['g2sdk'], sort_keys=True, ensure_ascii=False):
        raise ValueError('SDK declaration payload does not match manifest extension')

def _verify(archive, entries, members):
    if set(entries) != set(members) - {_MANIFEST}:
        raise ValueError('manifest files do not cover container members exactly')
    digests = {}
    for folded, (name, size, digest) in entries.items():
        if members.get(folded) != name:
            raise ValueError(f'manifest path does not match member {name!r}')
        info = archive.getinfo(name)
        if info.file_size != size:
            raise ValueError(f'declared size does not match member {name!r}')
        hasher = hashlib.sha256()
        length = 0
        with archive.open(info, 'r') as stream:
            while chunk := stream.read(_CHUNK):
                length += len(chunk)
                hasher.update(chunk)
        if length != size or hasher.hexdigest() != digest:
            raise ValueError(f'member failed size/sha256 verification {name!r}')
        digests[name] = digest
    return digests

def _digest(handle, limit):
    hasher = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: handle.read(_CHUNK), b''):
        size += len(chunk)
        if size > limit:
            raise ValueError('container exceeds configured size limits')
        hasher.update(chunk)
    return hasher.hexdigest(), size

def inspect_container(path, *, limits=ContainerLimits()):
    target = Path(path)
    if target.suffix.lower() != '.g2mod':
        raise ValueError('container path must end with .g2mod')
    try:
        with target.open('rb') as handle:
            digest, size = _digest(handle, limits.max_total_compressed)
            handle.seek(0)
            with zipfile.ZipFile(handle) as archive:
                manifest_info, members = _index(archive, limits)
                raw = _manifest(archive, manifest_info, limits)
                entries, payloads = _declarations(raw)
                digests = _verify(archive, entries, members)
                _verify_declaration_payload(archive, raw, limits)
            handle.seek(0)
            final_digest, final_size = _digest(handle, limits.max_total_compressed)
    except (OSError, UnicodeError, RuntimeError, zlib.error, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise ValueError(f'cannot inspect container {str(target)!r}: {exc}') from exc
    if (final_digest, final_size) != (digest, size):
        raise ValueError('container changed while being inspected')
    descriptor = load_descriptor({**{key: raw[key] for key in _METADATA if key in raw}, 'descriptorVersion': 1, 'artifact': {'sha256': digest, 'size': size}})
    return ContainerInspection(descriptor, payloads, MappingProxyType(digests))
