"""Read native quest and achievement facts for offline unlock verification."""
from pathlib import Path

from mods.save_infrastructure.backend import MAX_SLOT_BYTES, _read_native_bank
from mods.save_infrastructure.broker import (
    CLASS_PATH, PacketError, _Reader, _decode_fields, _read_header, _tagged_properties,
)


QUESTS = 'QS_quest_index_03_complete'
ACHIEVEMENTS = 'SS_achi_complete'
ACHIEVEMENT_ID = 'achi_index_4_EB75461B49E5D7D1B2A081A3FD3810E6'
ACHIEVEMENT_STRUCT = 'STR_achi_save_data'


def _achievement_indices(payload):
    array = _Reader(payload)
    count = array.int()
    if count < 0 or count > array.remaining // 4:
        raise PacketError('invalid native achievement count')
    # UE4.27 serializes a tagged inner struct descriptor before the array values.
    name, kind = array.string(), array.string()
    size, index, struct_name = array.int(), array.int(), array.string()
    array.take(16)  # struct GUID
    if (name.casefold(), kind, index, struct_name) != (
        ACHIEVEMENTS.casefold(), 'StructProperty', 0, ACHIEVEMENT_STRUCT,
    ):
        raise PacketError('unexpected native achievement struct')
    guid = array.take(1)[0]
    if guid not in (0, 1):
        raise PacketError('invalid native achievement GUID flag')
    if guid:
        array.take(16)
    items = _Reader(array.take(size))
    if array.remaining:
        raise PacketError('trailing native achievement array data')
    indices = set()
    for _ in range(count):
        ident = None
        for key, kind, inner, index, raw in _tagged_properties(items):
            if key.casefold() != ACHIEVEMENT_ID.casefold():
                continue
            if ident is not None or (kind, inner, index, len(raw)) != ('IntProperty', None, 0, 4):
                raise PacketError('invalid native achievement index property')
            ident = _Reader(raw).int()
        if ident is None or ident < 0:
            raise PacketError('missing or invalid achievement index')
        indices.add(ident)
    if items.remaining:
        raise PacketError('trailing native achievement struct data')
    return frozenset(indices)


def _decode_achievements(data):
    if len(data) > MAX_SLOT_BYTES:
        raise PacketError('native bank exceeds safe save size')
    reader = _Reader(data)
    _read_header(reader, CLASS_PATH)
    result = None
    for key, kind, inner, index, payload in _tagged_properties(reader):
        if key.casefold() != ACHIEVEMENTS.casefold():
            continue
        if result is not None or (kind, inner, index) != ('ArrayProperty', 'StructProperty', 0):
            raise PacketError('invalid native achievement list')
        result = _achievement_indices(payload)
    if reader.take(4) != b'\0' * 4 or reader.remaining:
        raise PacketError('invalid SaveGame footer')
    return result


def native_unlock_probe(world_save: Path, achievement_save: Path | None = None,
                        *, daily_ids=None, custom=None, current_map=None):
    """Create a read-only resolver. Optional custom provider receives a condition ID."""
    world = _decode_fields(_read_native_bank(world_save), CLASS_PATH,
                           {QUESTS: ('ArrayProperty', 'IntProperty')})
    quests = frozenset(world[QUESTS]) if QUESTS in world else None
    achievements = (_decode_achievements(_read_native_bank(achievement_save))
                    if achievement_save is not None else None)
    ids = dict(daily_ids or {})

    def resolve(condition):
        kind = condition['type']
        if kind in ('story-milestone', 'quest-complete'):
            quest = condition['quest']
            if isinstance(quest, str):
                quest = ids.get(quest)
            return None if quests is None or quest is None else quest in quests
        if kind == 'achievement-unlocked':
            return None if achievements is None else condition['index'] in achievements
        if kind == 'map-is':
            return None if current_map is None else current_map == condition['name']
        if kind == 'custom':
            return custom(condition['id']) if custom is not None else None
        raise ValueError(f'unsupported unlock probe condition {kind}')

    return resolve
