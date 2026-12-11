"""Compatibility imports for the native save-infrastructure mod."""

from mods.save_infrastructure.backend import (
    NativeSaveBackup,
    NativeSaveMenuError,
    NativeSaveMenuRow,
    NativeSaveRecycle,
    NativeSaveRoute,
    backup_native_save_slot,
    inspect_native_save_menu,
    recycle_native_save_slot,
)

__all__ = [
    'NativeSaveBackup', 'NativeSaveMenuError', 'NativeSaveMenuRow', 'NativeSaveRecycle', 'NativeSaveRoute',
    'backup_native_save_slot', 'inspect_native_save_menu', 'recycle_native_save_slot',
]
