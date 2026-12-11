"""Native save-slot model and file operations for the infrastructure mod.

The model describes UI actions and stock slot operands. Backup and recycle are
explicit operations while no campaign is using the selected slot.
"""

from __future__ import annotations

import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from frameworks.native_save_pair import NativeSavePairError, decode_native_save_pair, encode_native_save_pair
from frameworks.save_framework import MAX_SLOT_BYTES


_BANK_NAME = re.compile(r'GG_save_([DS])_([0-9]+)\.sav', re.ASCII | re.IGNORECASE)
_MAX_SLOT_ID = (1 << 31) - 1  # Native Blueprint Slot_ID is an int32.
_REPARSE_POINT = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)


class NativeSaveMenuError(ValueError):
    """The native save directory cannot be safely inspected."""


@dataclass(frozen=True)
class NativeSaveRoute:
    """Operands used by the stock native D/S load and save functions."""

    gameplay_slot_id: int
    user_index: int = 0

    @property
    def dynamic_slot_name(self) -> str:
        return f'GG_save_D_{self.gameplay_slot_id}'

    @property
    def static_slot_name(self) -> str:
        return f'GG_save_S_{self.gameplay_slot_id}'


@dataclass(frozen=True)
class NativeSaveMenuRow:
    slot_id: int
    status: str
    actions: tuple[str, ...]
    route: NativeSaveRoute | None


@dataclass(frozen=True)
class NativeSaveBackup:
    slot_id: int
    path: Path
    sha256: str


@dataclass(frozen=True)
class NativeSaveRecycle:
    status: str
    recycled: tuple[str, ...]
    unconfirmed: tuple[str, ...]
    error: str | None


def _is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & _REPARSE_POINT)


def _local_directory(root: Path | str) -> Path:
    path = Path(root)
    if not path.is_absolute() or str(path).startswith(('\\\\', '//')) or '..' in path.parts:
        raise NativeSaveMenuError('provide an absolute local save directory')
    for directory in (*reversed(path.parents), path):
        try:
            info = directory.lstat()
        except OSError as error:
            raise NativeSaveMenuError(f'cannot inspect save directory: {directory}') from error
        if _is_link(info):
            raise NativeSaveMenuError(f'save directory traverses a reparse point: {directory}')
        if not stat.S_ISDIR(info.st_mode):
            raise NativeSaveMenuError(f'save path component is not a directory: {directory}')
    return path


def _has_native_header(path: Path) -> bool:
    try:
        original = path.lstat()
        if _is_link(original) or not stat.S_ISREG(original.st_mode):
            return False
        with path.open('rb') as bank:
            opened = os.fstat(bank.fileno())
            if (opened.st_dev, opened.st_ino) != (original.st_dev, original.st_ino):
                return False
            return bank.read(4) == b'GVAS'
    except OSError:
        return False


def inspect_native_save_menu(root: Path | str) -> tuple[NativeSaveMenuRow, ...]:
    """Return numbered rows in slot order followed by one available new slot.

    A partial pair, wrong-case or padded alias, unreadable bank, or non-GVAS
    file keeps its slot reserved with all actions disabled. Other save names
    such as NGBU, AI, BK, and ACHI are not numbered campaign banks.
    """
    path = _local_directory(root)
    banks: dict[int, dict[str, bool]] = {}
    try:
        for member in path.iterdir():
            match = _BANK_NAME.fullmatch(member.name)
            if match is None:
                continue
            kind = match.group(1).upper()
            slot = int(match.group(2))
            if slot > _MAX_SLOT_ID:
                continue
            pair = banks.setdefault(slot, {})
            canonical = f'GG_save_{kind}_{slot}.sav'
            pair[kind] = (kind not in pair and member.name == canonical and _has_native_header(member))
    except OSError as error:
        raise NativeSaveMenuError(f'cannot enumerate save directory: {path}') from error

    rows = []
    next_free = 0
    for slot, pair in sorted(banks.items()):
        if next_free == slot:
            next_free += 1
        if not all(pair.values()):
            rows.append(NativeSaveMenuRow(slot, 'unavailable', (), None))
        elif len(pair) == 1:
            rows.append(NativeSaveMenuRow(slot, 'partial', (), None))
        else:
            actions = ('continue', 'recycle', 'backup')
            rows.append(NativeSaveMenuRow(slot, 'occupied', actions, NativeSaveRoute(slot)))
    if next_free > _MAX_SLOT_ID:
        raise NativeSaveMenuError('no unused native slot ID remains')
    rows.append(NativeSaveMenuRow(next_free, 'empty', ('new_game',), NativeSaveRoute(next_free)))
    return tuple(rows)


def _file_signature(info: os.stat_result) -> tuple[int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _read_native_bank(path: Path) -> bytes:
    try:
        before = path.lstat()
        if _is_link(before) or not stat.S_ISREG(before.st_mode) or not 4 <= before.st_size <= MAX_SLOT_BYTES:
            raise NativeSaveMenuError(f'invalid native bank: {path.name}')
        with path.open('rb') as source:
            opened = os.fstat(source.fileno())
            if _file_signature(opened) != _file_signature(before):
                raise NativeSaveMenuError(f'native bank changed: {path.name}')
            data = source.read(MAX_SLOT_BYTES + 1)
            after = path.lstat()
            if (not data.startswith(b'GVAS') or len(data) != before.st_size
                    or _file_signature(after) != _file_signature(before)):
                raise NativeSaveMenuError(f'native bank changed or invalid: {path.name}')
    except OSError as error:
        raise NativeSaveMenuError(f'cannot read native bank: {path.name}') from error
    return data


def _selected_pair(root: Path | str, slot_id: int):
    if type(slot_id) is not int or not 0 <= slot_id <= _MAX_SLOT_ID:
        raise NativeSaveMenuError('invalid native slot ID')
    source = _local_directory(root)
    selected = next((row for row in inspect_native_save_menu(source) if row.slot_id == slot_id), None)
    if selected is None or selected.status != 'occupied':
        raise NativeSaveMenuError(f'native slot {slot_id} is not a complete numbered pair')
    names = (selected.route.dynamic_slot_name, selected.route.static_slot_name)
    return source, tuple(source / (name + '.sav') for name in names)


def backup_native_save_slot(root: Path | str, slot_id: int, destination: Path | str) -> NativeSaveBackup:
    """Snapshot exactly one D/S pair without overwriting an archive."""
    source, paths = _selected_pair(root, slot_id)
    archive = Path(destination)
    parent = _local_directory(archive.parent)
    if source in (*parent.parents, parent) or 'savegames' in {part.casefold() for part in parent.parts}:
        raise NativeSaveMenuError('place the backup outside the native save directory')
    try:
        before = tuple(_file_signature(path.lstat()) for path in paths)
        banks = tuple(_read_native_bank(path) for path in paths)
        after = tuple(_file_signature(path.lstat()) for path in paths)
    except OSError as error:
        raise NativeSaveMenuError('cannot read both banks for backup') from error
    if before != after:
        raise NativeSaveMenuError('native save pair changed during backup')
    try:
        packed = encode_native_save_pair(*banks)
    except NativeSavePairError as error:
        raise NativeSaveMenuError(f'cannot encode native pair: {error}') from error
    digest = sha256(packed).hexdigest()
    try:
        with archive.open('xb') as target:
            target.write(packed)
            target.flush()
            os.fsync(target.fileno())
        with archive.open('rb') as check:
            recovered = check.read(MAX_SLOT_BYTES + 1)
    except FileExistsError as error:
        raise NativeSaveMenuError(f'backup already exists: {archive}') from error
    except OSError as error:
        raise NativeSaveMenuError(f'backup write or verification failed: {archive}') from error
    if sha256(recovered).hexdigest() != digest or tuple(decode_native_save_pair(recovered).values()) != banks:
        raise NativeSaveMenuError(f'backup verification failed: {archive}')
    return NativeSaveBackup(slot_id, archive, digest)


def _windows_recycle(path: Path) -> None:
    """Request the Windows 8+ Shell recycle operation for one local file."""
    if os.name != 'nt':
        raise OSError('Windows Recycle Bin is unavailable')

    import ctypes as c
    import sys
    from ctypes import wintypes as w
    from uuid import UUID

    if sys.getwindowsversion()[:2] < (6, 2):
        raise OSError('Windows Recycle Bin requires Windows 8 or newer')

    class Guid(c.Structure):
        _fields_ = [('data', c.c_uint32), ('part2', c.c_uint16), ('part3', c.c_uint16), ('tail', c.c_ubyte * 8)]

    def guid(value):
        return Guid.from_buffer_copy(UUID(value).bytes_le)

    def checked(result, operation):
        if result < 0:
            raise OSError(f'{operation} failed: 0x{result & 0xffffffff:08X}')

    def invoke(interface, index, result_type, types=(), args=()):
        table = c.cast(interface, c.POINTER(c.POINTER(c.c_void_p))).contents
        method = c.WINFUNCTYPE(result_type, c.c_void_p, *types)(table[index])
        return method(interface, *args)

    ole = c.WinDLL('ole32')
    shell = c.WinDLL('shell32')
    kernel = c.WinDLL('kernel32')
    kernel.GetDriveTypeW.argtypes = [w.LPCWSTR]
    if kernel.GetDriveTypeW(path.anchor) != 3:  # DRIVE_FIXED
        raise OSError('use a fixed local drive for Windows Recycle Bin')
    ole.CoInitializeEx.argtypes = [c.c_void_p, w.DWORD]
    ole.CoCreateInstance.argtypes = [c.POINTER(Guid), c.c_void_p, w.DWORD, c.POINTER(Guid), c.POINTER(c.c_void_p)]
    shell.SHCreateItemFromParsingName.argtypes = [w.LPCWSTR, c.c_void_p, c.POINTER(Guid), c.POINTER(c.c_void_p)]
    checked(ole.CoInitializeEx(None, 2), 'COM initialization')
    operation, item = c.c_void_p(), c.c_void_p()
    try:
        clsid = guid('3ad05575-8857-4850-9277-11b85bdb8e09')
        operation_id = guid('947aab5f-0a5c-4c13-b4d6-4bf7836fc9f8')
        item_id = guid('43826d1e-e718-42ee-bc55-a1e261c37bfe')
        checked(ole.CoCreateInstance(c.byref(clsid), None, 1, c.byref(operation_id), c.byref(operation)), 'IFileOperation')
        checked(shell.SHCreateItemFromParsingName(str(path), None, c.byref(item_id), c.byref(item)), 'IShellItem')
        # FOFX_RECYCLEONDELETE, FOFX_EARLYFAILURE, FOF_NOERRORUI, FOF_SILENT.
        flags = 0x00080000 | 0x00100000 | 0x0400 | 0x0004
        checked(invoke(operation, 5, c.c_long, (w.DWORD,), (flags,)), 'SetOperationFlags')
        checked(invoke(operation, 18, c.c_long, (c.c_void_p, c.c_void_p), (item, None)), 'DeleteItem')
        checked(invoke(operation, 21, c.c_long), 'PerformOperations')
        aborted = w.BOOL()
        checked(invoke(operation, 22, c.c_long, (c.POINTER(w.BOOL),), (c.byref(aborted),)), 'GetAnyOperationsAborted')
        if aborted.value:
            raise OSError('Windows aborted the Recycle Bin operation')
    finally:
        if item:
            invoke(item, 2, w.ULONG)  # IUnknown::Release
        if operation:
            invoke(operation, 2, w.ULONG)
        ole.CoUninitialize()


def recycle_native_save_slot(root: Path | str, slot_id: int, *,
                             recycle: Callable[[Path], None] = _windows_recycle) -> NativeSaveRecycle:
    """Send the selected D/S banks to Windows Recycle Bin without writing copies."""
    _, paths = _selected_pair(root, slot_id)
    banks = tuple(_read_native_bank(path) for path in paths)
    completed = []
    error = None
    try:
        for path, expected in zip(paths, banks):
            if _read_native_bank(path) != expected:
                raise NativeSaveMenuError(f'native bank changed before recycling: {path.name}')
    except NativeSaveMenuError as failure:
        return NativeSaveRecycle('failed', (), tuple(path.name for path in paths), str(failure))
    for path, expected in zip(paths, banks):
        try:
            if _read_native_bank(path) != expected:
                raise NativeSaveMenuError(f'native bank changed before recycling: {path.name}')
            recycle(path)
            if os.path.lexists(path):
                raise NativeSaveMenuError(f'Windows did not move {path.name}')
        except (OSError, NativeSaveMenuError) as failure:
            error = str(failure)
            break
        completed.append(path.name)
    unresolved = tuple(path.name for path in paths[len(completed):])
    status = ('partial' if completed else 'failed') if unresolved else 'complete'
    return NativeSaveRecycle(status, tuple(completed), unresolved, error)
