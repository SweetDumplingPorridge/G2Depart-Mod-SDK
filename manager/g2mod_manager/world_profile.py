"""Snapshot the verified Mod identities and slots required by a saved world."""

from dataclasses import dataclass
import json
import re

from sdk.content_lock import KINDS, WORLD_STATE_LIMIT, ContentID, WorldContentCompatibility, allocate, compare_world_content
from sdk.platform_sdk import validate_mod_id


SCHEMA = 'g2.world-profile.v1'
PACKAGE_SCHEMA = 'g2.world-profile.v2'
SLOT_LIMITS = {**dict.fromkeys(KINDS, (1 << 31) - 1), 'world-state': WORLD_STATE_LIMIT}


def _validate(snapshot):
    base_fields = {'schema', 'gameVersion', 'mods', 'contentLock'}
    if not isinstance(snapshot, dict) or snapshot.get('schema') not in (SCHEMA, PACKAGE_SCHEMA):
        raise ValueError('unknown world profile schema')
    full = snapshot['schema'] == PACKAGE_SCHEMA
    if (set(snapshot) != (base_fields | {'packages'} if full else base_fields)
            or not isinstance(snapshot['gameVersion'], str) or not snapshot['gameVersion']
            or not isinstance(snapshot['mods'], list)):
        raise ValueError('invalid world profile')
    mods = [validate_mod_id(mod) for mod in snapshot['mods']]
    if mods != sorted(set(mods)):
        raise ValueError('world profile Mod IDs must be sorted and unique')
    if full:
        packages = snapshot['packages']
        if not isinstance(packages, list) or not all(_valid_package(row) for row in packages):
            raise ValueError('invalid world profile package identity')
        if sorted(row['id'] for row in packages) != mods:
            raise ValueError('world profile package identities do not match its Mod IDs')
    lock = snapshot['contentLock']
    if not isinstance(lock, dict) or not isinstance(lock.get('slots'), dict):
        raise ValueError('world profile requires a frozen content lock')
    slots = lock['slots']
    canonical = allocate(slots, SLOT_LIMITS, previous=lock)
    if {ContentID.parse(key).mod_id for key in slots} - set(mods):
        raise ValueError('world profile content has no corresponding installed Mod')
    return canonical


def _valid_package(row):
    return (isinstance(row, dict) and set(row) == {'id', 'version', 'artifactSha256'}
            and isinstance(row['id'], str) and isinstance(row['version'], str) and bool(row['version'])
            and isinstance(row['artifactSha256'], str)
            and re.fullmatch('[a-f0-9]{64}', row['artifactSha256']) is not None)


def world_profile_snapshot(activation):
    """Create a detached world snapshot from verify_isolated_activation output."""
    if activation.get('status') != 'VERIFIED':
        raise ValueError('world profile requires verified activation')
    profile = activation['profile']
    bound = activation.get('saveProfile')
    order = profile.get('resolvedOrder') if bound is None or bound['schema'] == PACKAGE_SCHEMA else None
    return build_world_profile(profile['gameVersion'], profile['selected'], activation.get('contentLock'), order=order)


def build_world_profile(game_version, selection, content_lock, *, order=None):
    """Freeze the world requirements of an already resolved build selection."""
    selection = tuple(selection)
    snapshot = {
        'schema': SCHEMA if order is None else PACKAGE_SCHEMA,
        'gameVersion': game_version,
        'mods': sorted(validate_mod_id(row['id']) for row in selection),
        'contentLock': content_lock,
    }
    if order is not None:
        selected = {row['id']: {key: row[key] for key in ('id', 'version', 'artifactSha256')} for row in selection}
        if len(order) != len(selected) or set(order) != selected.keys():
            raise ValueError('world profile load order does not match the selected Mods')
        snapshot['packages'] = [selected[mod] for mod in order]
    snapshot['contentLock'] = _validate(snapshot)
    return snapshot


@dataclass(frozen=True)
class WorldProfileCompatibility:
    game_version_matches: bool
    missing_mods: tuple[str, ...]
    content: WorldContentCompatibility
    added_mods: tuple[str, ...]
    changed_mods: tuple[str, ...]
    order_changed: bool

    @property
    def compatible(self):
        return self.game_version_matches and not self.missing_mods and self.content.compatible


def compare_world_profile(saved, active):
    """Report all missing packages and slot mismatches before a world is opened."""
    saved_lock, active_lock = _validate(saved), _validate(active)
    saved_ids, active_ids = set(saved['mods']), set(active['mods'])
    changed = ()
    reordered = False
    if 'packages' in saved and 'packages' in active:
        before = {row['id']: row for row in saved['packages']}
        after = {row['id']: row for row in active['packages']}
        common = before.keys() & after.keys()
        changed = tuple(mod for mod in sorted(common) if before[mod] != after[mod])
        reordered = [mod for mod in before if mod in common] != [mod for mod in after if mod in common]
    return WorldProfileCompatibility(
        game_version_matches=saved['gameVersion'] == active['gameVersion'],
        missing_mods=tuple(sorted(saved_ids - active_ids)),
        content=compare_world_content(saved_lock, active_lock, SLOT_LIMITS),
        added_mods=tuple(sorted(active_ids - saved_ids)), changed_mods=changed, order_changed=reordered,
    )


def saved_world_profile_denial(raw, active):
    """Return the title-menu message for a tagged save, or an empty string to allow it."""
    try:
        details = compare_world_profile(json.loads(raw), active)
    except ValueError:
        return '无法验证该世界需要的 Mod Profile'
    reasons = []
    if not details.game_version_matches:
        reasons.append('存档与当前游戏版本不匹配')
    if details.missing_mods:
        reasons.append('缺少 Mod：' + '、'.join(details.missing_mods))
    if details.content.missing:
        reasons.append('缺少内容：' + '、'.join(details.content.missing))
    if details.content.remapped:
        reasons.append('内容槽号已变化：' + '、'.join(entry[0] for entry in details.content.remapped))
    return '。'.join(reasons)


def saved_world_profile_notice(raw, active):
    """Compose the one-line notice for compatible Profile changes."""
    details = compare_world_profile(json.loads(raw), active)
    reasons = []
    if details.order_changed:
        reasons.append('加载顺序有变更')
    if details.changed_mods:
        reasons.append('版本或包哈希有变更：' + '、'.join(details.changed_mods))
    if details.added_mods:
        reasons.append('新增 Mod：' + '、'.join(details.added_mods))
    return '，'.join(reasons)
