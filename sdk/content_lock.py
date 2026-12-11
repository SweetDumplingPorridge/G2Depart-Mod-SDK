'''Pure, fail-closed content-slot locking for g2.content-lock.v1.

Slots are per kind, start at 1, and are bounded inclusively by limits.
Removed IDs keep their slot in tombstones for exact original-ID restoration.
'''

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from .platform_sdk import canonical_json, sha256_text, validate_mod_id

__all__ = ['ContentID', 'ContentLockError', 'KINDS', 'SCHEMA', 'WorldContentCompatibility',
           'allocate', 'compare_world_content']

SCHEMA = 'g2.content-lock.v1'
LEGACY_KINDS = frozenset({'character', 'weapon', 'attachment', 'talent', 'daily-quest'})
KINDS = LEGACY_KINDS | {'talent-tree', 'world-state'}
WORLD_STATE_LIMIT = (1 << 30) - 1
_LOCK_KEYS = frozenset({'schema', 'slots', 'tombstones', 'fingerprint'})
_NAME_RE = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')


class ContentLockError(ValueError):
    '''Malformed, inconsistent, or overflowing lock input.'''


def _check_mod_id(owner: object) -> str:
    if not isinstance(owner, str):
        raise ContentLockError('mod id must be a string')
    try:
        return validate_mod_id(owner)
    except ValueError as exc:
        raise ContentLockError('mod id is invalid') from exc


@dataclass(frozen=True)
class ContentID:
    mod_id: str
    kind: str
    name: str

    def __post_init__(self) -> None:
        _check_mod_id(self.mod_id)
        if not isinstance(self.kind, str) or self.kind not in KINDS:
            raise ContentLockError(f'unknown content kind: {self.kind!r}')
        if not isinstance(self.name, str) or _NAME_RE.fullmatch(self.name) is None:
            raise ContentLockError(f'invalid content name: {self.name!r}')

    @classmethod
    def parse(cls, text: str, owner: Optional[str] = None) -> ContentID:
        if not isinstance(text, str):
            raise ContentLockError('content id must be a string')
        mod_id, colon, rest = text.partition(':')
        kind, slash, name = rest.partition('/')
        if not colon or not slash:
            raise ContentLockError('content id must use modId:kind/name form')
        cid = cls(mod_id=mod_id, kind=kind, name=name)
        if str(cid) != text:
            raise ContentLockError('content id is not canonical')
        if owner is not None and cid.mod_id != _check_mod_id(owner):
            raise ContentLockError('wrong mod owner')
        return cid

    def __str__(self) -> str:
        return f'{self.mod_id}:{self.kind}/{self.name}'


def _positive_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ContentLockError(f'{label} must be a positive integer')
    return value


def _validate_limits(limits: Mapping[str, int]) -> Dict[str, int]:
    if not isinstance(limits, Mapping) or not LEGACY_KINDS <= limits.keys() <= KINDS:
        raise ContentLockError('limits must contain all original kinds and use known optional kinds')
    checked: Dict[str, int] = dict.fromkeys(KINDS - LEGACY_KINDS, 0)
    for kind in limits:
        value = limits[kind]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ContentLockError(f'limit for {kind!r} must be a positive integer')
        checked[kind] = value
    return checked


def _claim(seen: Dict[str, Set[int]], kind: str, slot: int) -> None:
    bucket = seen.setdefault(kind, set())
    if slot in bucket:
        raise ContentLockError(f'duplicate slot {slot} for kind {kind!r}')
    bucket.add(slot)


def _payload(slots: Mapping[str, int], tombstones: Mapping[str, int]) -> Dict[str, object]:
    return {
        'schema': SCHEMA,
        'slots': {key: slots[key] for key in sorted(slots)},
        'tombstones': {key: tombstones[key] for key in sorted(tombstones)},
    }


def _validate_previous(previous: Mapping[str, object], limits: Mapping[str, int]) -> Tuple[Dict[str, int], Dict[str, int]]:
    if not isinstance(previous, Mapping) or set(previous) != _LOCK_KEYS:
        raise ContentLockError('previous lock has an invalid shape')
    if previous.get('schema') != SCHEMA:
        raise ContentLockError('previous lock schema is not supported')
    fingerprint = previous.get('fingerprint')
    if not isinstance(fingerprint, str) or not fingerprint:
        raise ContentLockError('previous lock fingerprint is invalid')
    raw_slots = previous.get('slots')
    raw_tombstones = previous.get('tombstones')
    if not isinstance(raw_slots, Mapping) or not isinstance(raw_tombstones, Mapping):
        raise ContentLockError('previous lock slots and tombstones must be mappings')
    slots: Dict[str, int] = {}
    tombstones: Dict[str, int] = {}
    numeric: Dict[str, Set[int]] = {}
    for raw, value in raw_slots.items():
        cid = ContentID.parse(raw)
        slot = _positive_int(value, 'slot')
        _claim(numeric, cid.kind, slot)
        if slot > limits[cid.kind]:
            raise ContentLockError(f'slot {slot} overflows the limit for kind {cid.kind!r}')
        slots[str(cid)] = slot
    for raw, value in raw_tombstones.items():
        cid = ContentID.parse(raw)
        slot = _positive_int(value, 'tombstone slot')
        _claim(numeric, cid.kind, slot)
        if slot > limits[cid.kind]:
            raise ContentLockError(f'tombstone {slot} overflows the limit for kind {cid.kind!r}')
        tombstones[str(cid)] = slot
    if set(slots) & set(tombstones):
        raise ContentLockError('previous lock slots and tombstones overlap')
    if fingerprint != sha256_text(canonical_json(_payload(slots, tombstones))):
        raise ContentLockError('previous lock fingerprint does not match')
    return slots, tombstones


@dataclass(frozen=True)
class WorldContentCompatibility:
    missing: Tuple[str, ...]
    remapped: Tuple[Tuple[str, int, int], ...]

    @property
    def compatible(self) -> bool:
        return not (self.missing or self.remapped)


def compare_world_content(saved: Mapping[str, object], active: Mapping[str, object],
                          limits: Mapping[str, int]) -> WorldContentCompatibility:
    '''Check that active content can interpret every slot used by a saved world.'''
    checked = _validate_limits(limits)
    required, _ = _validate_previous(saved, checked)
    installed, _ = _validate_previous(active, checked)
    missing = tuple(sorted(required.keys() - installed.keys()))
    remapped = tuple((key, required[key], installed[key])
                     for key in sorted(required.keys() & installed.keys())
                     if required[key] != installed[key])
    return WorldContentCompatibility(missing, remapped)


def allocate(ids: Iterable[str], limits: Mapping[str, int], previous: Optional[Mapping[str, object]] = None) -> Dict[str, object]:
    checked = _validate_limits(limits)
    if isinstance(ids, (str, bytes, bytearray)):
        raise ContentLockError('ids must be an iterable of strings')
    try:
        iterator = iter(ids)
    except TypeError as exc:
        raise ContentLockError('ids must be iterable') from exc
    current: List[ContentID] = []
    keys: Set[str] = set()
    for raw in iterator:
        cid = ContentID.parse(raw)
        key = str(cid)
        if key in keys:
            raise ContentLockError(f'duplicate content id: {key}')
        keys.add(key)
        current.append(cid)
    current.sort(key=str)
    prev_slots, prev_tombs = ({}, {}) if previous is None else _validate_previous(previous, checked)
    reserved: Dict[str, Set[int]] = {}
    for key, slot in prev_slots.items():
        _claim(reserved, ContentID.parse(key).kind, slot)
    for key, slot in prev_tombs.items():
        _claim(reserved, ContentID.parse(key).kind, slot)
    slots: Dict[str, int] = {}
    for cid in current:
        key = str(cid)
        if key in prev_slots:
            slot = prev_slots[key]
        elif key in prev_tombs:
            slot = prev_tombs[key]
        else:
            used = reserved.setdefault(cid.kind, set())
            limit = checked[cid.kind]
            slot = 1
            while slot in used:
                slot += 1
            if slot > limit:
                raise ContentLockError(f'no free slot for content kind {cid.kind!r}')
            used.add(slot)
        slots[key] = slot
    tombstones: Dict[str, int] = {}
    for key, slot in prev_tombs.items():
        if key not in keys:
            tombstones[key] = slot
    for key, slot in prev_slots.items():
        if key not in keys:
            tombstones[key] = slot
    payload = _payload(slots, tombstones)
    document = dict(payload)
    document['fingerprint'] = sha256_text(canonical_json(payload))
    return document
