'''Packed native UE4 save-bank pair codec (SDK-M3).

Packs the two mandatory native banks (dynamic GG_save_D_<id>.sav and static
GG_save_S_<id>.sav) plus an optional paired AI snapshot into one opaque
payload that .save_framework.SaveRepository stores with its existing atomic
methods. Archive/UI staging evidence only, never native runtime proof.
'''

from __future__ import annotations

import json
import struct

from .save_framework import MAX_SLOT_BYTES, canonical_json, sha256_bytes

MAGIC = b'G2PAIR1'
SCHEMA = 'g2.native-save-pair.v1'
GVAS = b'GVAS'
MAX_MANIFEST_BYTES = 4096
HEX = frozenset('0123456789abcdef')
MANDATORY = ('dynamic', 'static')
ORDER = MANDATORY + ('ai_dynamic', 'ai_static')


class NativeSavePairError(ValueError):
    '''Malformed, inconsistent or oversized native save pair.'''


def _bank(data, name):
    if not isinstance(data, bytes):
        raise NativeSavePairError('%s must be bytes' % name)
    if not data.startswith(GVAS):
        raise NativeSavePairError('%s is not a GVAS native bank' % name)
    return data


def _pairs(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise NativeSavePairError('duplicate manifest key')
    return dict(pairs)


def _components(manifest):
    if not isinstance(manifest, dict) or set(manifest) != {'schema', 'components'}:
        raise NativeSavePairError('bad manifest shape')
    if manifest['schema'] != SCHEMA:
        raise NativeSavePairError('bad schema')
    items = manifest['components']
    if not isinstance(items, list):
        raise NativeSavePairError('components must be a list')
    names = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {'name', 'size', 'sha256'}:
            raise NativeSavePairError('bad component shape')
        name, size, digest = item['name'], item['size'], item['sha256']
        if not isinstance(name, str) or name not in ORDER:
            raise NativeSavePairError('unexpected component name')
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            raise NativeSavePairError('bad component size')
        if not isinstance(digest, str) or len(digest) != 64 or not set(digest) <= HEX:
            raise NativeSavePairError('bad component sha256')
        names.append(name)
    if tuple(names) not in (MANDATORY, ORDER):
        raise NativeSavePairError('unexpected component set or order')
    return items


def encode_native_save_pair(dynamic, static, *, ai_dynamic=None, ai_static=None):
    '''Pack native banks into one SaveRepository payload (bytes).'''
    banks = {'dynamic': _bank(dynamic, 'dynamic'), 'static': _bank(static, 'static')}
    if (ai_dynamic is None) != (ai_static is None):
        raise NativeSavePairError('AI banks must be paired together')
    if ai_dynamic is not None:
        banks['ai_dynamic'] = _bank(ai_dynamic, 'ai_dynamic')
        banks['ai_static'] = _bank(ai_static, 'ai_static')
    selected = [name for name in ORDER if name in banks]
    body_size = sum(len(banks[name]) for name in selected)
    header_size = len(MAGIC) + 4
    if header_size + body_size >= MAX_SLOT_BYTES:
        raise NativeSavePairError('payload exceeds MAX_SLOT_BYTES')
    components = [
        {'name': name, 'size': len(banks[name]), 'sha256': sha256_bytes(banks[name])}
        for name in selected
    ]
    manifest = canonical_json({'schema': SCHEMA, 'components': components}).encode('utf-8')
    if not manifest or len(manifest) >= MAX_MANIFEST_BYTES:
        raise NativeSavePairError('manifest size out of bounds')
    if header_size + len(manifest) + body_size > MAX_SLOT_BYTES:
        raise NativeSavePairError('payload exceeds MAX_SLOT_BYTES')
    return b''.join((MAGIC, struct.pack('<I', len(manifest)), manifest,
                     *(banks[name] for name in selected)))


def decode_native_save_pair(payload):
    '''Unpack a native bank pair, validating envelope, order and digests.'''
    if not isinstance(payload, bytes):
        raise NativeSavePairError('payload must be bytes')
    raw = payload
    if len(raw) > MAX_SLOT_BYTES:
        raise NativeSavePairError('payload exceeds MAX_SLOT_BYTES')
    if not raw.startswith(MAGIC):
        raise NativeSavePairError('bad magic')
    start = len(MAGIC) + 4
    if len(raw) < start:
        raise NativeSavePairError('truncated header')
    (length,) = struct.unpack('<I', raw[len(MAGIC):start])
    if not 0 < length < MAX_MANIFEST_BYTES:
        raise NativeSavePairError('bad manifest length')
    end = start + length
    if len(raw) < end:
        raise NativeSavePairError('truncated manifest')
    try:
        manifest = json.loads(raw[start:end].decode('utf-8'), object_pairs_hook=_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NativeSavePairError('manifest is not UTF-8 JSON') from exc
    components = _components(manifest)
    if sum(item['size'] for item in components) != len(raw) - end:
        raise NativeSavePairError('bank sizes do not match payload')
    banks = {}
    offset = end
    for item in components:
        chunk = raw[offset:offset + item['size']]
        offset += item['size']
        if sha256_bytes(chunk) != item['sha256']:
            raise NativeSavePairError('sha256 mismatch for %s' % item['name'])
        banks[item['name']] = _bank(chunk, item['name'])
    return banks
