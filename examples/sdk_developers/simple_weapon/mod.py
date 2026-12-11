"""Registry-only SDK demo: NOT a playable weapon.

This module deliberately stops at the registration layer:

* it registers a stable ``Weapon`` identity and a ``UIExtension`` intent;
* it declares a real ``descriptorVersion: 1`` mapping;
* it registers **no** ``AssetOperation``, no mesh, no animation, no
  blueprint dispatch and no GUI asset.

The loader therefore reports ``PARTIAL``.  The central allocator may still
assign provisional UI ids while planning, but nothing here is a playable
weapon and no number produced by a dry run may be copied into a real Mod.

See docs/sdk-developers/09-sample-mod-walkthrough.md for the line-by-line
explanation and the honest limitations.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

MOD_ID = "sdk.demo.simple_weapon"


def _artifact_sha256() -> str:
    # Demo identity only: the SHA-256 of this file.
    # A release descriptor must point at the final distribution artifact.
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def descriptor() -> dict:
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Simple Weapon (registry-only demo)",
        "version": "0.1.0",
        "build": "demo-1",
        "description": (
            "Registry-only demonstration of the weapon extension contract. "
            "It has no cooked assets and is not playable."
        ),
        "authors": ["SDK documentation example"],
        "license": "MIT",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": _artifact_sha256()},
        "requiredFeatures": ["offline-descriptor.v1", "registrations"],
    }


def register(registry) -> None:
    """Register identity + UI intent only.

    ``Origin`` is registered by the loader, not here.
    No ``gun_type`` / ``data_row`` / ``select_row`` is hardcoded: the central
    allocator owns those numbers.  Because this demo has no asset operation,
    the loader will classify it as ``PARTIAL``.
    """
    from frameworks.weapon_framework import UIExtension, Weapon

    weapon_id = MOD_ID + ".weapon"

    registry.register_weapon(
        Weapon(
            id=weapon_id,
            owner=MOD_ID,
            properties={
                "display_cn": "示例武器（仅注册）",
                "display_en": "Simple Weapon (registry only)",
                "status": "OFFLINE_PLAN",
                "slots": [],
            },
            category="pistol",
            tags=("pistol", "demo"),
        )
    )

    registry.register_ui_extension(
        UIExtension(
            mod=MOD_ID,
            kind="weapon",
            registration_id="ui.weapon." + MOD_ID,
            weapon_id=weapon_id,
            display_cn="示例武器（仅注册）",
            display_en="Simple Weapon (registry only)",
            priority=100,
            status="OFFLINE_PLAN",
            detail={"note": "registry-only demo; not playable; no cooked assets"},
        )
    )

    registry.register_behavior(
        MOD_ID,
        weapon_id,
        MOD_ID + ".runtime_playability",
        adapter="NOT_IMPLEMENTED",
        status="blocked",
    )