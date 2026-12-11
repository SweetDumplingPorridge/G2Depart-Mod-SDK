"""UE4.27 save-menu IPC for the independent save infrastructure mod."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from hmac import compare_digest
import json
import math
import os
from pathlib import Path
import secrets
import stat
import struct
import sys
import tempfile
import time

from .backend import (
    MAX_SLOT_BYTES, NativeSaveMenuError, _file_signature, _is_link, _local_directory, _read_native_bank,
    backup_native_save_slot, inspect_native_save_menu, recycle_native_save_slot,
)


CLASS_PATH = '/Game/player_character_BP/00_char_bp/save/GG_save_S.GG_save_S_C'
DYNAMIC_CLASS_PATH = '/Game/player_character_BP/00_char_bp/save/GG_save_D.GG_save_D_C'
STATE_FILE = 'G2Infra_SaveMenuState.sav'
REQUEST_FILE = 'G2Infra_SaveMenuRequest.sav'
TOKEN_PREFIX = 'G2SaveInfra1_'
ACTION_BACKUP, ACTION_RECYCLE, ACTION_REFRESH, ACTION_CONTINUE = 1, 2, 3, 4
STATUS_EMPTY, STATUS_OCCUPIED, STATUS_DISABLED = 0, 1, 2
WORLD_PROFILE_FIELD = 'G2SDKWorldProfile'

_FIELDS = {
    'MP_map_arrive_array': ('ArrayProperty', 'StrProperty'),
    'MP_map_first_enter_array': ('ArrayProperty', 'StrProperty'),
    'GG_storage_index_array': ('ArrayProperty', 'IntProperty'),
    'LT_loot_specal_item_array': ('ArrayProperty', 'IntProperty'),
    'S_game_language': ('StrProperty', None),
    'born_map': ('StrProperty', None),
    'EQ_index': ('IntProperty', None),
    'QS_quest_stage': ('IntProperty', None),
}
# Original 01_character_type_Enum order and G2Depart 1.0.52 bank CDO defaults.
_CHARACTERS = ('AYA', 'MMJ', 'NUE', 'YUK', 'TEN', 'RES')
_LEVEL_FIELDS = {f'LV_current_{name}': ('IntProperty', None) for name in _CHARACTERS}
_POINT_DEFAULTS = {'ECO_money': 2000.0, 'ECO_tech': 1000.0, 'ECO_bullet': 500.0}
_PREVIEW_STATIC_FIELDS = {
    **dict.fromkeys(_POINT_DEFAULTS, ('FloatProperty', None)),
    'born_map': ('StrProperty', None),
    'MP_map_arrive_array': ('ArrayProperty', 'StrProperty'),
    'QS_quest_index_03_complete': ('ArrayProperty', 'IntProperty'),
    'character_current': ('ByteProperty', '01_character_type_Enum'),
}


class PacketError(ValueError):
    """A file does not match the expected native save-menu packet format."""


class _Reader:
    def __init__(self, data: bytes):
        self.data = memoryview(data)
        self.pos = 0

    def take(self, size: int):
        if size < 0 or size > self.remaining:
            raise PacketError('truncated GVAS record')
        start = self.pos
        self.pos += size
        return self.data[start:self.pos]

    @property
    def remaining(self):
        return len(self.data) - self.pos

    def int(self):
        return struct.unpack('<i', self.take(4))[0]

    def string(self):
        count = self.int()
        if count == 0:
            return ''
        wide = count < 0
        terminator = b'\0\0' if wide else b'\0'
        data = bytes(self.take(-count * 2 if wide else count))
        if not data.endswith(terminator):
            raise PacketError('unterminated FString')
        try:
            value = data[:-len(terminator)].decode('utf-16le' if wide else 'ascii')
        except UnicodeError as error:
            raise PacketError('invalid FString encoding') from error
        if '\0' in value:
            raise PacketError('embedded NUL in FString')
        return value


def _read_header(reader: _Reader, class_path=CLASS_PATH) -> None:
    if reader.take(4) != b'GVAS' or reader.int() != 2 or reader.int() != 522:
        raise PacketError('expected G2 Depart UE4.27 SaveGame header')
    major, minor, patch, _changelist = struct.unpack('<HHHI', reader.take(10))
    if (major, minor, patch) != (4, 27, 2):
        raise PacketError('expected UE4.27.2 engine version')
    reader.string()  # FEngineVersion branch
    if reader.int() != 3:
        raise PacketError('expected optimized custom versions')
    versions = reader.int()
    reader.take(versions * 20)  # FGuid and int32 version
    if reader.string() != class_path:
        raise PacketError('unexpected native save class')


def extract_header(data: bytes) -> bytes:
    """Copy only the version and class envelope from a stock static bank."""
    reader = _Reader(data)
    _read_header(reader)
    return data[:reader.pos]


def _write_string(value: str) -> bytes:
    if not isinstance(value, str) or '\0' in value:
        raise PacketError('invalid FString value')
    if value.isascii():
        data = value.encode('ascii') + b'\0'
        return struct.pack('<i', len(data)) + data
    data = value.encode('utf-16le') + b'\0\0'
    return struct.pack('<i', -(len(data) // 2)) + data


def _write_int(value: int) -> bytes:
    if type(value) is not int or not -(2**31) <= value < 2**31:
        raise PacketError('value is outside native IntProperty')
    return struct.pack('<i', value)


def encode_packet(header: bytes, fields: dict) -> bytes:
    if extract_header(header) != header or any(key not in _FIELDS for key in fields):
        raise PacketError('unexpected packet header or field')
    records = [header]
    for key, value in fields.items():
        kind, inner = _FIELDS[key]
        if kind == 'ArrayProperty':
            if not isinstance(value, (list, tuple)):
                raise PacketError('expected a native array')
            write = _write_string if inner == 'StrProperty' else _write_int
            payload = _write_int(len(value)) + b''.join(map(write, value))
        else:
            payload = _write_string(value) if kind == 'StrProperty' else _write_int(value)
        records.append(_write_string(key) + _write_string(kind) + struct.pack('<ii', len(payload), 0)
                       + (_write_string(inner) if inner else b'') + b'\0' + payload)
    records.append(_write_string('None') + b'\0' * 4)
    return b''.join(records)


def decode_packet(data: bytes) -> dict:
    """Decode known top-level properties and safely skip other stock fields."""
    return _decode_fields(data, CLASS_PATH, _FIELDS)


def _tagged_properties(reader: _Reader):
    """Read a UE4 property list up to its None terminator."""
    while (key := reader.string()) != 'None':
        kind = reader.string()
        size, index = reader.int(), reader.int()
        inner = None
        if kind == 'StructProperty':
            reader.string()
            reader.take(16)
        elif kind == 'BoolProperty':
            reader.take(1)
        elif kind in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty', 'MapProperty'):
            inner = reader.string()
            if kind == 'MapProperty':
                reader.string()
        has_guid = reader.take(1)[0]
        if has_guid not in (0, 1):
            raise PacketError('invalid FPropertyTag GUID flag')
        if has_guid:
            reader.take(16)
        yield key, kind, inner, index, reader.take(size)


def _decode_fields(data: bytes, class_path: str, schema: dict) -> dict:
    if len(data) > MAX_SLOT_BYTES:
        raise PacketError('native bank exceeds safe save size')
    reader = _Reader(data)
    _read_header(reader, class_path)
    canonical = {name.lower(): name for name in schema}
    fields = {}
    for key, kind, inner, index, payload in _tagged_properties(reader):
        # UE4 serializes FName with the casing registered by the first asset
        # that used that name. Logical property identity is case-insensitive.
        key = canonical.get(key.lower()) if key.isascii() else None
        if key is None:
            continue
        if key in fields or index != 0 or (kind, inner) != schema[key]:
            raise PacketError(f'invalid native property {key}')
        value = _Reader(payload)
        if kind == 'ArrayProperty':
            count = value.int()
            if count < 0 or count > value.remaining // 4:
                raise PacketError(f'invalid native array size for {key}')
            read = value.string if inner == 'StrProperty' else value.int
            fields[key] = [read() for _ in range(count)]
        elif kind == 'FloatProperty':
            fields[key] = struct.unpack('<f', value.take(4))[0]
        elif kind == 'ByteProperty':
            fields[key] = value.take(1)[0] if value.remaining == 1 else value.string()
        else:
            fields[key] = value.string() if kind == 'StrProperty' else value.int()
        if value.remaining:
            raise PacketError(f'oversized payload for {key}')
    if reader.take(4) != b'\0' * 4 or reader.remaining:
        raise PacketError('invalid SaveGame footer')
    return fields


def _slot_preview(dynamic: bytes, static: bytes, locations: dict[str, str]) -> str:
    levels = _decode_fields(dynamic, DYNAMIC_CLASS_PATH, _LEVEL_FIELDS)
    world = _decode_fields(static, CLASS_PATH, _PREVIEW_STATIC_FIELDS)
    character = world.get('character_current', 0)
    if isinstance(character, str):
        member = character.rsplit('::', 1)[-1]
        character = next((i for i in range(len(_CHARACTERS)) if member == f'NewEnumerator{i}'), -1)
    level = levels.get(f'LV_current_{_CHARACTERS[character]}', 1) if 0 <= character < len(_CHARACTERS) else None
    level_text = f'LV.{level}' if level is not None and level >= 1 else '等级未知'

    def points(field):
        balance = world.get(field, _POINT_DEFAULTS[field])
        return f'{balance:,.0f}' if math.isfinite(balance) else '—'

    def map_id(value):
        return value.strip().rsplit('/', 1)[-1].split('.', 1)[0]

    map_name = map_id(world.get('born_map', 'MP_055_site_139'))
    location = ' '.join(locations.get(map_name.casefold(), map_name).split())[:120] or '未知'
    visited = {map_id(name).casefold() for name in world.get('MP_map_arrive_array', [])} - {''}
    completed = set(world.get('QS_quest_index_03_complete', []))
    return (f'当前角色 {level_text}     当前位置 {location}\n'
            f'信用点 {points("ECO_money")}     科研点 {points("ECO_tech")}     子弹原料 {points("ECO_bullet")}\n'
            f'探索进度  已到访 {len(visited)} 个区域     已完成 {len(completed)} 项任务')


def load_preview_locations() -> dict[str, str]:
    try:
        return json.loads(Path(__file__).with_name('preview-locations.json').read_bytes())
    except FileNotFoundError:
        return {}


def _existing_packet(path: Path):
    try:
        before = path.lstat()
    except FileNotFoundError:
        return None
    if _is_link(before) or not stat.S_ISREG(before.st_mode) or before.st_size > MAX_SLOT_BYTES:
        raise PacketError(f'unsafe IPC file: {path.name}')
    with path.open('rb') as file:
        signature = _file_signature(before)
        if _file_signature(os.fstat(file.fileno())) != signature:
            raise PacketError(f'IPC file changed while opening: {path.name}')
        data = file.read(MAX_SLOT_BYTES + 1)
        if len(data) != before.st_size or _file_signature(os.fstat(file.fileno())) != signature:
            raise PacketError(f'IPC file changed while reading: {path.name}')
    return signature, data


def _assert_owned(fields: dict, path: Path) -> None:
    token = fields.get('S_game_language', '')
    suffix = token.removeprefix(TOKEN_PREFIX)
    if not token.startswith(TOKEN_PREFIX) or len(suffix) != 32 or any(c not in '0123456789abcdef' for c in suffix):
        raise PacketError(f'IPC filename already belongs to another file: {path.name}')


@dataclass(frozen=True)
class _ContinueGrant:
    slot: int
    signatures: tuple


class SaveMenuBroker:
    def __init__(self, save_dir: Path, backup_dir: Path, header: bytes, *, locations=None,
                 continue_check=None, profile_notice=None):
        self.root = _local_directory(save_dir)
        self.backups = _local_directory(backup_dir)
        if tuple(part.casefold() for part in self.root.parts[-2:]) != ('saved', 'savegames'):
            raise NativeSaveMenuError('provide the isolated Saved/SaveGames directory')
        if self.root in (*self.backups.parents, self.backups):
            raise NativeSaveMenuError('backup directory must be outside SaveGames')
        self.state_file = self.root / STATE_FILE
        self.request_file = self.root / REQUEST_FILE
        for channel in (self.state_file, self.request_file):
            existing = _existing_packet(channel)
            if existing is not None:
                _assert_owned(decode_packet(existing[1]), channel)
        self.header = header
        self.locations = locations if locations is not None else {}
        self.continue_check = continue_check
        self.profile_notice = profile_notice
        self._last_request = None
        self._pending_status = None
        self._publish('')

    def _signatures(self, row):
        result = []
        for path in self._bank_paths(row):
            info = path.lstat()
            if _is_link(info) or not stat.S_ISREG(info.st_mode):
                raise NativeSaveMenuError(f'invalid native bank: {path.name}')
            result.append(_file_signature(info))
        return tuple(result)

    def _bank_paths(self, row):
        return (self.root / (bank + '.sav') for bank in (row.route.dynamic_slot_name, row.route.static_slot_name))

    def _preview(self, row, signature):
        try:
            dynamic, static = map(_read_native_bank, self._bank_paths(row))
            if self._signatures(row) == signature:
                summary = _slot_preview(dynamic, static, self.locations)
                message = self._profile_message(dynamic, preview=True)
                return f'{message.partition("。")[0]}\n{summary}' if message else summary
        except (OSError, NativeSaveMenuError, PacketError):
            pass
        return '无法读取存档预览'

    def _publish(self, response: str | _ContinueGrant) -> None:
        rows = inspect_native_save_menu(self.root)
        labels = {'occupied': '存档', 'empty': '空槽', 'partial': '存档不完整', 'unavailable': '存档不可用'}
        statuses = {'occupied': STATUS_OCCUPIED, 'empty': STATUS_EMPTY}
        token = TOKEN_PREFIX + secrets.token_hex(16)
        signature = {row.slot_id: (row, self._signatures(row)) for row in rows if row.status == 'occupied'}
        reply = {}
        status = response
        if isinstance(response, _ContinueGrant):
            published = signature.get(response.slot)
            if published is not None and published[1] == response.signatures:
                reply = {'EQ_index': response.slot, 'QS_quest_stage': ACTION_CONTINUE}
            status = self.token if reply else '所选存档已变化，请刷新后重试'
        data = encode_packet(self.header, {
            'MP_map_arrive_array': [f'{labels[row.status]} {row.slot_id}' for row in rows],
            'MP_map_first_enter_array': [self._preview(*signature[row.slot_id]) if row.slot_id in signature
                                         else '' for row in rows],
            'GG_storage_index_array': [row.slot_id for row in rows],
            'LT_loot_specal_item_array': [statuses.get(row.status, STATUS_DISABLED) for row in rows],
            'S_game_language': token,
            'born_map': status,
            **reply,
        })
        existing = _existing_packet(self.state_file)
        if existing is not None:
            _assert_owned(decode_packet(existing[1]), self.state_file)
        pending = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.root, prefix='.g2infra-state-', delete=False) as stream:
                pending = Path(stream.name)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if existing is None:
                if os.name == 'nt':
                    os.rename(pending, self.state_file)  # Windows rename refuses an existing destination.
                else:
                    os.link(pending, self.state_file)
            else:
                if _file_signature(self.state_file.lstat()) != existing[0]:
                    raise PacketError('save-menu state was modified concurrently')
                os.replace(pending, self.state_file)
        finally:
            if pending is not None:
                pending.unlink(missing_ok=True)
        self.token, self._slots = token, signature

    def _profile_message(self, dynamic, *, preview=False):
        meta = _decode_fields(dynamic, DYNAMIC_CLASS_PATH, {WORLD_PROFILE_FIELD: ('StrProperty', None)})
        if WORLD_PROFILE_FIELD not in meta:
            return ''
        if self.continue_check is None:
            return '无法验证该世界需要的 Mod Profile'
        raw = meta[WORLD_PROFILE_FIELD]
        denial = self.continue_check(raw)
        if denial or not preview or self.profile_notice is None:
            return denial
        return self.profile_notice(raw)

    def _authorize_continue(self, slot, row, signatures):
        dynamic, static = map(_read_native_bank, self._bank_paths(row))
        _decode_fields(static, CLASS_PATH, {})
        reason = self._profile_message(dynamic)
        if reason:
            return reason
        if self._signatures(row) != signatures:
            return '所选存档已变化，请刷新后重试'
        return _ContinueGrant(slot, signatures)

    def _perform(self, action: int, slot: int) -> str | _ContinueGrant:
        if action == ACTION_REFRESH:
            return ''
        if action not in (ACTION_BACKUP, ACTION_RECYCLE, ACTION_CONTINUE):
            return '无效的存档操作'
        selected = self._slots.get(slot)
        if selected is None:
            return '所选存档不可用，请刷新列表'
        row, signature = selected
        try:
            if self._signatures(row) != signature:
                return '所选存档已变化，请刷新后重试'
            if action == ACTION_CONTINUE:
                return self._authorize_continue(slot, row, signature)
            if action == ACTION_BACKUP:
                now = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%fZ')
                archive = self.backups / f'slot-{slot}-{now}-{secrets.token_hex(4)}.g2pair'
                result = backup_native_save_slot(self.root, slot, archive)
                return f'已备份 {result.path.name}'
            result = recycle_native_save_slot(self.root, slot)
            if result.status == 'complete':
                return '已移到系统回收站'
            if result.status == 'partial':
                return f'仅部分文件移到回收站，需从回收站恢复。{result.error}'
            return f'无法移到回收站。{result.error}'
        except (OSError, NativeSaveMenuError, PacketError) as error:
            return f'存档操作失败，请刷新后重试。{error}'

    def step(self) -> bool:
        """Process at most one request. The same published token can be used once."""
        if self._pending_status is not None:
            self._publish(self._pending_status)
            self._pending_status = None
            return True
        try:
            request = _existing_packet(self.request_file)
            if request is None or request == self._last_request:
                return False
            fields = decode_packet(request[1])
            _assert_owned(fields, self.request_file)
        except (OSError, PacketError):
            return False  # the game may still be writing a request
        self._last_request = request
        if not compare_digest(fields['S_game_language'], self.token):
            return False
        # SaveGameToSlot omits GG_save_S fields equal to their class defaults.
        self._pending_status = self._perform(fields.get('QS_quest_stage', ACTION_BACKUP), fields.get('EQ_index', 0))
        return self.step()  # retrying the publication must not repeat the file operations


def _game_handle(pid: int):
    if sys.platform != 'win32':
        raise OSError('process lifetime monitoring requires Windows')
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE only
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return kernel, handle


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--save-dir', required=True, type=Path)
    parser.add_argument('--backup-dir', required=True, type=Path)
    parser.add_argument('--header-save', required=True, type=Path)
    parser.add_argument('--game-pid', type=int)
    args = parser.parse_args(argv)
    lifetime = _game_handle(args.game_pid) if args.game_pid is not None else None
    try:
        fixture = _existing_packet(args.header_save)
        if fixture is None:
            raise PacketError('static save header donor is missing')
        broker = SaveMenuBroker(args.save_dir, args.backup_dir, extract_header(fixture[1]),
                                locations=load_preview_locations())
        print('Save infrastructure broker ready', flush=True)
        while not lifetime or lifetime[0].WaitForSingleObject(lifetime[1], 0) == 0x102:
            try:
                broker.step()
            except PermissionError:
                pass  # Win32 readers can temporarily prevent packet replacement
            time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    finally:
        if lifetime:
            lifetime[0].CloseHandle(lifetime[1])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
