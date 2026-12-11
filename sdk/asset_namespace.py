"""Deterministic asset namespace for G2 SDK authoring.

Pure helper mapping a validated mod id to canonical Unreal and pak folders.
No I/O, no project paths, no engine ids: author init/validate and runtime share it.
"""

from __future__ import annotations

import base64

from sdk import platform_sdk


def _encode(mod_id: str) -> str:
    """Injective lower-case unpadded base32 of the ASCII id, prefixed m_."""
    raw = mod_id.encode("ascii")
    return "m_" + base64.b32encode(raw).decode("ascii").lower().rstrip("=")


def asset_namespace(mod_id: str) -> dict[str, str]:
    """Return the canonical asset locations for a mod id.

    ``platform_sdk.validate_mod_id`` normalises and validates the id and
    returns it unchanged, so the encoded directory stays injective for every
    accepted id. ``directory`` is the bare ``m_...`` segment; ``unrealRoot``
    and ``pakRoot`` derive from it with no trailing slash and match
    ``manager.g2mod_manager.owned_assets.owner_asset_folder``.
    """
    normalized = platform_sdk.validate_mod_id(mod_id)
    directory = _encode(normalized)
    return {
        "modId": normalized,
        "directory": directory,
        "unrealRoot": f"/Game/G2SDK/{directory}",
        "pakRoot": f"G2_depart/Content/G2SDK/{directory}",
    }
