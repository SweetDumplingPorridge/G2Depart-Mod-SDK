"""R7 Larger Heavy Pistol — declarative Weapon Extension mod.

MOD_ID: g2.large_heavy_pistol
Engine identity: 00_gun_type::NewEnumerator14 (ordinal 14),
Table_gun_data row 11, primary picker selection row 12, widget row 8.

This module is offline metadata only.  It never writes cook assets, Paks or
game state; the central R7 merger consumes asset_delta.json and the frozen
descriptor.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

MOD_ID = "g2.large_heavy_pistol"
MOD_VERSION = "1.0.0"
MOD_NAME = "更大的重型手枪 / Larger Heavy Pistol"
DELTA_PATH = Path(__file__).with_name("asset_delta.json")

DELTA_SCHEMA = "g2.mod.asset-delta.v1"

STABLE_IDS = {
    "weapon": MOD_ID,
    "gunType": "00_gun_type::NewEnumerator14",
    "gunTypeOrdinal": 14,
    "gunDataRow": 11,
    "selectionRow": 12,
    "scaleRow": 14,
}

STATUS = {
    "dataStatsDeltas": "DONE_COOKED",
    "modelScale": "DONE_COOKED",
    "primarySelection": "OFFLINE_ONLY",
    "attachmentCompatibility": "OFFLINE_ONLY",
    "infiniteReserve": "BLOCKED",
    "realGamePlay": "BLOCKED",
}


def _read_delta_bytes() -> bytes:
    try:
        return DELTA_PATH.read_bytes()
    except FileNotFoundError as error:
        raise RuntimeError(
            f"{DELTA_PATH.name} is missing; run scripts/r7_large_heavy_build.py"
        ) from error


def _raw_delta() -> dict:
    data = json.loads(_read_delta_bytes().decode("utf-8"))
    if data.get("schema") != DELTA_SCHEMA:
        raise RuntimeError(f"unsupported delta schema: {data.get('schema')!r}")
    if data.get("modId") != MOD_ID:
        raise RuntimeError(f"delta modId mismatch: {data.get('modId')!r}")
    if data.get("stableIds") != STABLE_IDS:
        raise RuntimeError("delta stable ids changed")
    return data


def _sdk_operations(data: dict) -> list[dict]:
    """Normalize to the central Weapon Extension operation vocabulary.

    UI-owned assets (gun_select/00_gun_type) are emitted by the central
    allocator, not by this Mod, to avoid duplicate row/enum inserts.
    """
    source_sha = {name: meta["sha256"] for name, meta in data["sources"].items()}
    result = []
    for op in data["operations"]:
        if op.get("ownedBy") == "central-ui":
            continue
        asset = op["asset"]
        base = {
            "asset": asset,
            "sourceSha256": source_sha[asset],
            "origin": "module",
            "provenance": op.get("provenance"),
        }
        if op["kind"] == "insert_row":
            result.append({
                **base,
                "op": "clone-row",
                "row": op["row"],
                "from": op["donorRow"],
                "overrides": op["set"],
                "precondition": {"rowAbsent": True},
            })
        elif op["kind"] == "insert_rows_from_donors":
            for item in op["rows"]:
                result.append({
                    **base,
                    "op": "clone-row",
                    "row": item["row"],
                    "from": item["donorRow"],
                    "overrides": op["set"],
                    "precondition": {"rowAbsent": True},
                })
        elif op["kind"] == "set_field":
            result.append({
                **base,
                "op": "set-field",
                "row": op["row"],
                "field": op["field"],
                "value": op["value"],
            })
        else:
            raise RuntimeError(f"unsupported external operation {op['kind']!r}")
    return result


def operations() -> dict:
    """Return the deterministic, mergeable SDK view of the asset delta."""
    data = _raw_delta()
    return {
        "schema": DELTA_SCHEMA,
        "modId": MOD_ID,
        "stableIds": copy.deepcopy(STABLE_IDS),
        "status": copy.deepcopy(STATUS),
        "operations": _sdk_operations(data),
        "uiPlan": copy.deepcopy(data["uiPlan"]),
        "runtime": copy.deepcopy(data["runtime"]),
    }


def raw_delta() -> dict:
    """Full build-time delta, including central-UI rows/enum insertion."""
    return copy.deepcopy(_raw_delta())


def descriptor() -> dict:
    """Offline descriptor v1 consumed by sdk.platform_sdk."""
    payload = _read_delta_bytes()
    delta_sha = hashlib.sha256(payload).hexdigest()
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": MOD_NAME,
        "version": MOD_VERSION,
        "build": "r7-agent-b",
        "description": (
            "新的可选中主武器：以原版重型手枪为蓝本，枪身线性放大 2 倍，"
            "伤害/射程/后坐力 2 倍、射击间隔 2 倍；保留原版重手枪与附件。"
            "无限备弹因原版备弹上限钳制 [1,10000] 且无数据字段而标记 BLOCKED。"
        ),
        "authors": ["R7 Agent B"],
        "license": "internal-test",
        "target": {
            "gameId": "g2depart",
            "gameVersion": "==1.0.52",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": delta_sha, "size": len(payload)},
        "dependencies": [],
        "incompatibilities": [],
        "loadAfter": [],
        "loadBefore": [],
        "registrations": [
            {
                "id": "g2.large_heavy_pistol.weapon",
                "kind": "weapon",
                "detail": {
                    "stableIds": STABLE_IDS,
                    "deltaSchema": DELTA_SCHEMA,
                    "status": STATUS,
                },
            },
            {
                "id": "g2.large_heavy_pistol.asset_delta",
                "kind": "asset-delta",
                "detail": {
                    "path": "mods/large_heavy_pistol/asset_delta.json",
                    "sha256": delta_sha,
                    "size": len(payload),
                },
            },
        ],
        "patches": [],
        "exclusiveGroups": [],
        "requiredFeatures": ["offline-descriptor.v1", "registrations"],
        "extensions": {
            "weaponExtension": {
                "modId": MOD_ID,
                "assetDelta": {
                    "schema": DELTA_SCHEMA,
                    "sha256": delta_sha,
                    "size": len(payload),
                },
                "status": STATUS,
                "blockers": {
                    "infiniteReserve": "no per-weapon infinite reserve field; "
                                       "reserve max is clamped to 10000",
                },
            }
        },
    }


def register(registry):
    """Register the weapon and its verification statuses in WeaponRegistry."""
    from frameworks.weapon_framework import Weapon  # local import keeps mod loading light

    props = {
        "damage": 1400.0,
        "rangeCm": 4400.0,
        "shootingIntervalSeconds": 0.800000011920929,
        "recoilUp": -30.0,
        "recoilLeft": -6.0,
        "recoilRight": 6.0,
        "reloadSeconds": 2.5,
        "magazine": 7,
        "reserveAmmoTable": 364,
        "reserveAmmoInfinite": False,
        "slots": [
            "laser", "grip", "knife", "butt",
            "magazine", "scope", "muzzle", "tripod",
        ],
        "modelScale": 1.399999976158142,
        "gun_type": STABLE_IDS["gunTypeOrdinal"],
        "gunType": STABLE_IDS["gunType"],
        "gunTypeOrdinal": STABLE_IDS["gunTypeOrdinal"],
        "data_row": STABLE_IDS["gunDataRow"],
        "gunDataRow": STABLE_IDS["gunDataRow"],
        "select_row": STABLE_IDS["selectionRow"],
        "selectionRow": STABLE_IDS["selectionRow"],
        "scaleRow": STABLE_IDS["scaleRow"],
        "display_cn": "更大的重型手枪",
        "display_en": "Larger Heavy Pistol",
        "status": "OFFLINE_PLAN",
        "ui_priority": 20,
        "classPath": (
            "/Game/WeaponFactory/00_Blueprints_main/Z_GUN_child/"
            "MP_bp_pistal_heavy_child.MP_bp_pistal_heavy_child_C"
        ),
        "attachmentDonorRows": [2, 27, 28, 29, 30, 31, 32, 33, 101],
    }
    registry.register_weapon(
        Weapon(
            id=MOD_ID,
            owner=MOD_ID,
            properties=props,
            category="pistol",
            tags=("pistol", "heavy", "primary"),
        )
    )
    if hasattr(registry, "register_ui_extension"):
        from frameworks.weapon_framework import UIExtension

        registry.register_ui_extension(
            UIExtension(
                mod=MOD_ID,
                kind="weapon",
                registration_id="ui.weapon." + MOD_ID,
                weapon_id=MOD_ID,
                display_cn="更大的重型手枪",
                display_en="Larger Heavy Pistol",
                gun_type=STABLE_IDS["gunTypeOrdinal"],
                data_row=STABLE_IDS["gunDataRow"],
                select_row=STABLE_IDS["selectionRow"],
                priority=20,
                status="OFFLINE_PLAN",
                detail={"widget_row": 8, "category": "pistol"},
            )
        )
    registry.register_behavior(
        MOD_ID, MOD_ID, "g2.large_heavy_pistol.model_scale",
        adapter="Table_weapon_actor_3D_Scale+SetActorScale3D",
        status="static-verified",
    )
    registry.register_behavior(
        MOD_ID, MOD_ID, "g2.large_heavy_pistol.primary_picker",
        adapter="R7_CENTRAL_UI_ADAPTER",
        status="static-verified",
    )
    registry.register_behavior(
        MOD_ID, MOD_ID, "g2.large_heavy_pistol.attachment_slots",
        adapter="Table_attach_select_data+attach_map_alias",
        status="static-verified",
    )
    registry.register_behavior(
        MOD_ID, MOD_ID, "g2.large_heavy_pistol.infinite_reserve",
        adapter="GAMEPLAY_AMMO_RESERVE_HOOK_UNVERIFIED",
        status="blocked",
    )
    return registry
