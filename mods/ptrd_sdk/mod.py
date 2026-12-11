"""g2.ptrd41 — PTRD-41 primary weapon as an SDK weapon-extension Mod.

Migration of the already-built standalone PTRD-41 prototype (pak lineage
r4-r29) into the offline platform SDK.  This module is *declarative only*:

* ``register(registry)`` feeds ``frameworks.weapon_framework.WeaponRegistry``;
* ``make_descriptor()`` returns a ``sdk.platform_sdk`` descriptorVersion-1 dict;
* ``operations()`` / ``build_delta_document()`` describe every cooked asset
  the mod contributes, as a mergeable JSON delta (see ``asset_delta.json``).

Runtime honesty contract (R7):

* The standalone pak path (r4-r29) has real isolated-game evidence; the
  centralized-SDK merged path has NONE.  ``RUNTIME_STATUS`` stays "blocked"
  until a merged build is deployed and tested by a human.  Nothing in this
  module claims runtime registration or runtime behaviour for the SDK path.
* The r28 PTRS-41 kit build crashed the isolated game and stays disabled
  (``PTRS_KIT_ENABLED = False``); it must never re-enter the delta.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MOD_ID = "g2.ptrd41"
MOD_NAME = "PTRD-41 反坦克步枪"
MOD_VERSION = "1.0.0"
MOD_BUILD = "r29"

RUNTIME_STATUS = "blocked"
RUNTIME_STATUS_REASON = (
    "centralized-SDK merged path never deployed to the isolated game; "
    "standalone pak evidence (r4-r29) does not transfer to the merged path"
)

# --- selected build revision ------------------------------------------------
# r29 is the most recent supported non-crashing build:
#   r27 run  logs/ptrd-menu-20261120-010816.log (menu map, clean)
#   r28 run  CRASHED (PTRS kit, see scripts/build_ptrd_mod.py:21-26)
#   r29 runs logs/ptrd-menu-20261120-011855.log, logs/ptrd-menu-20261120-013319.log
SOURCE_PAK = ROOT / "dist" / "PTRD41" / "G2_PTRD41_r29_P.pak"
SOURCE_PAK_MANIFEST = ROOT / "dist" / "PTRD41" / "G2_PTRD41_r29_P.manifest.json"
SOURCE_PAK_SHA256 = "882557cb493999272bbd300768dad8be391dd7d0424af87b2c5e40d425e2a7bc"
SOURCE_PAK_FILE_COUNT = 89

REVISION_AUDIT = {
    "selected": "r29",
    "r27": "supported non-crashing; superseded by r29",
    "r28": "REJECTED: PTRS kit build crashed isolated game (silent exit, no minidump)",
    "r29": "selected: kit disabled again, two clean isolated-game runs 2026-11-20",
    "needsLiveTest": "the SDK merged path built from this delta",
}

# --- r28 PTRS-41 kit guard (never re-enable inside R7) ----------------------
PTRS_KIT_ENABLED = False
PTRS_KIT_ATTACHMENT_ID = 108
PTRS_KIT_SLOT = "attach_slot_05_mag"
PTRS_KIT_GUARD = {
    "enabled": False,
    "attachmentRowId": PTRS_KIT_ATTACHMENT_ID,
    "slot": PTRS_KIT_SLOT,
    "reason": "r28 enabling the kit with a None attachment mesh crashed the "
              "isolated game; re-enable only with a split test and a real mesh class",
    "source": "scripts/build_ptrd_mod.py PTRS_KIT_ENABLED",
}

# --- weapon identity --------------------------------------------------------
PTRD_ACTOR = "/Game/MCPGenerated/PTRD41/BP_PTRD41.BP_PTRD41_C"
PTRD_WEAPON_ID = "g2.ptrd41.weapon.ptrd41"

# Final absolute values of Table_gun_data row 10 (donor row 6, sniper).
# Sources: build/ptrd-data/ptrd_rows.json (overrides), scripts/build_ptrd_mod.py
# patch_gun_data(), build/ptrd-data/baseline_weapons.json row 6.
WEAPON_PROPERTIES = {
    "dataTableRow": "10",
    "gunTypeEnum": "00_gun_type::NewEnumerator13",
    "damage": 4500.0,
    "automatic": False,
    "shootingDelaySeconds": 1.0,
    "reloadTimeSeconds": 3.1,
    "ammoMax": 1,
    "ammoCurrent": 0,
    "ammoPack": 195,
    "rangeCm": 15000.0,
    "weaponClassPath": PTRD_ACTOR,
    "slots": [],
    "display_cn": "PTRD-41",
    "display_en": "PTRD-41",
    "status": "COOKED_STATIC_PASS",
}

# Behaviour statuses use frameworks.weapon_framework verification levels.
# "runtime-verified" here means: observed in the real isolated game under the
# STANDALONE pak path with logs and/or user hand tests.  It is provenance for
# the content, not a claim about the SDK merged path (see RUNTIME_STATUS).
BEHAVIORS = (
    ("g2.ptrd41.menu_entry", "PTRD_UI_PATCH", "runtime-verified"),
    ("g2.ptrd41.player_single_fire", "PTRD_STANDALONE_PAK_LINEAGE", "runtime-verified"),
    ("g2.ptrd41.player_reload", "PTRD_STANDALONE_PAK_LINEAGE", "runtime-verified"),
    ("g2.ptrd41.teammate_reload_and_fire", "PTRD_STANDALONE_PAK_LINEAGE", "runtime-verified"),
    ("g2.ptrd41.penetration_dedup", "PTRD_STANDALONE_PAK_LINEAGE", "static-verified"),
    ("g2.ptrd41.damage_decay_150m", "PTRD_STANDALONE_PAK_LINEAGE", "static-verified"),
    ("g2.ptrd41.ptrs_kit_semi_auto", "PTRS_KIT", "blocked"),
)

BEHAVIOR_EVIDENCE = {
    "g2.ptrd41.menu_entry": {
        "claim": "weapon selectable and appliable in weapon_box / weapon_select",
        "evidence": [
            "r4 user hand test (docs/PTRD41-移交.md 版本表)",
            "logs/ptrd-menu-20261118-125944.log (r7)",
            "logs/ptrd-menu-20261120-011855.log, logs/ptrd-menu-20261120-013319.log (r29)",
        ],
    },
    "g2.ptrd41.player_single_fire": {
        "claim": "player holds, aims and fires PTRD-41 single shots",
        "evidence": ["docs/PTRD41-移交.md r15-r26 user hand-test progression"],
    },
    "g2.ptrd41.player_reload": {
        "claim": "R-key reload settles correctly for the player",
        "evidence": ["docs/PTRD41-移交.md r15: 用户已手测确认换弹正常"],
    },
    "g2.ptrd41.teammate_reload_and_fire": {
        "claim": "AI teammate reloads to completion then resumes firing",
        "evidence": ["docs/PTRD41-移交.md r25: 第二十五版实测确认队友能换弹后续射"],
    },
    "g2.ptrd41.penetration_dedup": {
        "claim": "single ballistic trace pierces hurt-able actors, deduped per Actor",
        "evidence": ["r17 static tests + menu logs only; no user damage report"],
    },
    "g2.ptrd41.damage_decay_150m": {
        "claim": "damage decays starting at 150 m",
        "evidence": ["static build data only; no in-game damage measurement"],
    },
    "g2.ptrd41.ptrs_kit_semi_auto": {
        "claim": "PTRS-41 conversion kit switches to 6-round semi-auto",
        "evidence": ["r28 crashed the isolated game; kit disabled by guard"],
    },
}

MODEL_ATTRIBUTION = {
    "author": "a.lex.dd200309",
    "license": "CC BY 4.0",
    "record": "assets/source/PTRD41/attribution.json",
    "sourceArchive": "downloads/ptrd-41.zip",
}

# --- cooked-asset operation surface -----------------------------------------
# Built from dist/PTRD41/G2_PTRD41_r29_P.manifest.json (89 members) plus the
# per-asset patch targets recorded in build/ptrd-runtime/manifest.json and
# build/ptrd-ui/json/*.readback.json.  Literal targets below are cross-checked
# against build/ptrd-runtime/manifest.json by tests/r7_ptrd.

DATA_TRANSFORM = {"script": "scripts/build_ptrd_mod.py", "entry": "build_ptrd_mod.py (UAssetGUI JSON transforms via scripts/ptrd_cooked_data.py)"}
UI_TRANSFORM = {"script": "scripts/ptrd_ui_patch.py", "entry": "ptrd_ui_patch.py"}
RUNTIME_TRANSFORM = {"script": "scripts/ptrd_runtime_patch.py", "entry": "ptrd_runtime_patch.py"}
COPY_TRANSFORM = {"script": None, "entry": "byte-exact copy from the source pak (add op)"}

MODIFIED_ASSET_TARGETS = {
    "G2_depart/Content/WeaponFactory/Z_GunType_Enum/00_gun_type": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": [
            "00_gun_type enumerator append: NewEnumerator13 (PTRD-41)",
        ],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": [
            "row 10 append (donor row 6)",
            "row 10.gun_type = 00_gun_type::NewEnumerator13",
            "row 10.gun_damage = 4500.0",
            "row 10.ammo_max = 1, ammo_current = 0, ammo_pack = 195",
            "row 10.shooting_delay = 1.0",
            "row 10.reload_time = reload_time_on_hook = 3.1",
            "row 10.shooting_mode_auto? = False",
            "row 10.shooting_range = 15000.0",
            "row 10.shooting_recoil_up *= 4.0 (donor row 6)",
            "row 10.shooting_recoil_left/right *= 6.0 (donor row 6)",
            "row 10.gun_name/gun_text = PTRD-41 strings",
            "row 10.weapon_class_path = " + PTRD_ACTOR,
            "row 10.gun_image = /Game/MCPGenerated/PTRD41/T_PTRD41_Icon_v2",
            "row 10.attach_slot_* = 0 (magazine-kit slot stays zeroed per the r28 crash guard)",
        ],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_select_table": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["row 10 append (selector table entry)"],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_info_table": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["row 10 append (info table)", "ammo production table row 10 (r11)"],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_weapon_hand_R_location": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["row 10 right-hand grip IK location (r11/r13)"],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_weapon_actor_3D_Scale": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["row 10 actor 3D scale 0.53 (r21 body scale 1.25x via BP patch)"],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_attach_grip_location_DEF": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["left-hand support grip row for PTRD (r24/r25)"],
    },
    "G2_depart/Content/player_character_BP/00_char_bp/Damage_type/tabel_bullet_make": {
        "kind": "modify",
        "transform": DATA_TRANSFORM,
        "targets": ["row 10 ammo production: default armor-piercing branch"],
    },
    "G2_depart/Content/MCPGenerated/PTRD41/BP_PTRD41": {
        "kind": "add",
        "transform": DATA_TRANSFORM,
        "targets": [
            "new weapon Actor blueprint (generated by build_ptrd_mod.py / ptrd_cooked_data.py)",
            "body scale 1.25 anchored on right-hand grip, muzzle/sight adjusted (r21)",
            "body local yaw -90 deg (r10), grip drop 12.6 cm (r22)",
        ],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_select/UI_main_weapon_select": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["selector option 11 -> enum 13 mapping"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_select/UI_weapon_change_gun_child_1": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["weapon change child option patch"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_main_weapon_box": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": [
            "Apply ECO Bullet branch x1",
            "get_weapon_attach_map_by_slot_number_and_weapon branch x6",
            "duplicate PTRD selection guard (r9)",
        ],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_weapon_box_gun_child_1": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["main weapon slot options (player UI_weapon_slot_2, teammate UI_weapon_slot_5)"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_weapon_box_child_gun_slot": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["gun slot child option patch"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/ammo_box/UI_main_ammo_box": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": [
            "Apply ECO Bullet branch x1",
            "load_gun_name/type/image_1-3 branch",
            "update_combo_box_option_child_BP_all branch",
        ],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/cross_UI_weapon_show/UI_crosshair_weapon_show": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["ExecuteUbergraph crosshair branch for weapon row 10"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_main_screen/W_Crosshair": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["ExecuteUbergraph crosshair branch for weapon row 10"],
    },
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_main_screen/W_UI_main_right": {
        "kind": "modify",
        "transform": UI_TRANSFORM,
        "targets": ["ExecuteUbergraph right-panel reserve-ammo branch for row 10 (r12)"],
    },
    "G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child": {
        "kind": "modify",
        "transform": RUNTIME_TRANSFORM,
        "targets": [
            "WP_update_weapon_IK_name x5",
            "Apply_ECO_Bullet x1",
            "ExecuteUbergraph_Player_BP_Child x4",
            "default_armor_piercing x1",
            "posture_spread x1",
            "set_shooting_range x1",
            "reload_ammo x2",
            "reload_input x1",
            "penetration x1",
            "shooting_trace_event x1",
            "ammo_pack_hud x1",
        ],
    },
    "G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_AI_friend": {
        "kind": "modify",
        "transform": RUNTIME_TRANSFORM,
        "targets": [
            "WP_update_weapon_IK_name x5",
            "ExecuteUbergraph_Player_BP_AI_friend x4",
            "default_armor_piercing x1",
            "posture_spread x1",
            "set_shooting_range x1",
            "full_reload x4",
            "reload_ammo x3",
            "close_fire x1",
            "reload_hand x4",
            "penetration x1",
            "close_origin x1",
            "shooting_trace_event x1",
            "reload_completion x1",
            "combat_priority x2",
            "shoot_cadence x4",
            "sense_attack x1",
        ],
    },
    "G2_depart/Content/WeaponFactory/00_Blueprints_main/MP_bp_Weapon_main": {
        "kind": "modify",
        "transform": RUNTIME_TRANSFORM,
        "targets": [
            "set_attach_child_actor x2",
            "set_attach_child_actor_NPC x2",
        ],
    },
}

# Same-file overlaps with the A+C release-probe weapon patches.  Row-level ops
# are disjoint (A/B patch row 8 fields, C patches row 1 auto, PTRD appends
# row 10) but the cooked .uasset/.uexp merge is binary and needs the group
# merger transform; it must never be assumed to merge itself.
OVERLAPS = (
    {
        "path": "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data.uasset",
        "with": ["camera A/B row 8 damage+range patches", "pistol C row 1 auto patch"],
        "rowLevel": "disjoint",
        "binaryMerge": "requires group merger; not self-merging",
    },
    {
        "path": "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data.uexp",
        "with": ["camera A/B row 8 damage+range patches", "pistol C row 1 auto patch"],
        "rowLevel": "disjoint",
        "binaryMerge": "requires group merger; not self-merging",
    },
)

NEW_CONTENT_PREFIX = "G2_depart/Content/MCPGenerated/PTRD41/"


def _load_source_manifest() -> dict:
    return json.loads(SOURCE_PAK_MANIFEST.read_text(encoding="utf-8"))


def pak_size() -> int:
    return os.path.getsize(SOURCE_PAK)


# --- frameworks.weapon_framework registration --------------------------------


def register(registry):
    """Register g2.ptrd41 into a frameworks.weapon_framework (v0.2) registry.

    Layers registered here:

    * ``Origin`` — provenance of the already-built r29 artifact;
    * ``Weapon`` — stable weapon id + final data-row properties;
    * ``AssetOperation`` — fail-closed declarative deltas (enum insert, row
      clones/inserts, field sets/multiplies, exclusive binary BP patches);
    * ``UIExtension`` — the weapon_box/weapon_select picker entry;
    * behaviours — verification statuses from the standalone pak lineage.

    The PTRS-41 kit is intentionally NOT registered (r28 crash guard).  The
    registry is expected to be empty of ``g2.ptrd41`` ids; duplicates raise
    WeaponError, which callers/tests rely on for overlap detection.
    """
    from frameworks.weapon_framework import (
        AssetOperation,
        Origin,
        UIExtension,
        Weapon,
    )

    registry.register_origin(Origin(
        mod=MOD_ID,
        version=MOD_VERSION,
        build=MOD_BUILD,
        artifact_sha256=SOURCE_PAK_SHA256,
        module_path="mods/ptrd_sdk/mod.py",
    ))

    registry.register_weapon(Weapon(
        id=PTRD_WEAPON_ID,
        owner=MOD_ID,
        properties=dict(WEAPON_PROPERTIES),
        category="rifle",
        tags=("rifle", "primary", "anti-tank", "single-shot", "ptrd41"),
    ))

    for op in asset_operations():
        registry.register_asset_operation(op)

    registry.register_ui_extension(UIExtension(
        mod=MOD_ID,
        kind="weapon",
        registration_id="g2.ptrd41.ui.weapon_entry",
        weapon_id=PTRD_WEAPON_ID,
        display_cn="PTRD-41",
        display_en="PTRD-41",
        data_row=10,
        priority=10,
        status="COOKED_STATIC_PASS",
        detail={
            "gunTypeEnumerator": "00_gun_type::NewEnumerator13",
            "selectOptionNumber": 11,
            "assets": ["UI_main_weapon_box", "UI_main_weapon_select",
                       "UI_weapon_box_gun_child_1", "UI_weapon_box_child_gun_slot",
                       "UI_weapon_change_gun_child_1", "UI_main_ammo_box",
                       "UI_crosshair_weapon_show", "W_Crosshair", "W_UI_main_right"],
        },
    ))

    for behavior_id, adapter, status in BEHAVIORS:
        registry.register_behavior(
            MOD_ID, PTRD_WEAPON_ID, behavior_id, adapter=adapter, status=status
        )
    # No register_change entries: PTRD is a new weapon; the vanilla row-8/row-1
    # fields of the A/C mods are untouched by this mod's descriptor patches.
    return registry


_ROW10_SOURCE_SHA = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data.uexp"
_ENUM_SOURCE_SHA = "G2_depart/Content/WeaponFactory/Z_GunType_Enum/00_gun_type.uexp"


def asset_operations() -> list:
    """Fail-closed declarative AssetOperations mirroring the r29 byte delta.

    ``source_sha256`` values are the real patched-asset digests from the r29
    pak manifest (lazy-loaded once).  Row-level ops are disjoint from the
    A/C row 8 / row 1 field patches; the binary BP patches are declared
    exclusive so any future same-asset mod fails closed instead of
    "last Pak wins".
    """
    from frameworks.weapon_framework import AssetOperation

    sha = _member_shas()

    def op(asset, op_kind, *, row=None, field=None, value=None, merge="exclusive",
           precondition=None, detail=None, source_sha=None, status="COOKED_STATIC_PASS"):
        return AssetOperation(
            mod=MOD_ID,
            asset=asset,
            op=op_kind,
            row=row,
            field=field,
            value=value,
            merge=merge,
            precondition=precondition or {},
            detail=detail or {},
            source_sha256=source_sha,
            status=status,
        )

    ops = [
        op("00_gun_type", "enum-insert",
           value={"member": "NewEnumerator13", "displayName": "PTRD-41"},
           detail={"note": "UI allocation must avoid NewEnumerator13"},
           source_sha=sha.get(_ENUM_SOURCE_SHA)),
        op("Table_gun_data", "clone-row", row="10",
           value={"from": "6", "overrides": {}},
           detail={"note": "donor row 6 (sniper); final overrides as set-field ops below"},
           source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="gun_type",
           value="00_gun_type::NewEnumerator13", source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="gun_damage",
           value=4500.0, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="ammo_max",
           value=1, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="ammo_current",
           value=0, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="ammo_pack",
           value=195, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="shooting_delay",
           value=1.0, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="reload_time",
           value=3.1, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="reload_time_on_hook",
           value=3.1, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="shooting_mode_auto?",
           value=False, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="shooting_range",
           value=15000.0, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="gun_name",
           value={"namespace": "G2Mods.PTRD41", "key": "Name", "text": "PTRD-41"},
           source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "set-field", row="10", field="weapon_class_path",
           value=PTRD_ACTOR, source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "multiply-field", row="10", field="shooting_recoil_up",
           value=4.0, merge="multiply",
           detail={"baseline": "donor row 6 sniper value"},
           source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "multiply-field", row="10", field="shooting_recoil_left",
           value=6.0, merge="multiply",
           detail={"baseline": "donor row 6 sniper value"},
           source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_data", "multiply-field", row="10", field="shooting_recoil_right",
           value=6.0, merge="multiply",
           detail={"baseline": "donor row 6 sniper value"},
           source_sha=sha.get(_ROW10_SOURCE_SHA)),
        op("Table_gun_select_table", "insert-row", row="10",
           detail={"note": "selector table entry for row 10"},
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_select_table.uexp")),
        op("Table_gun_info_table", "insert-row", row="10",
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_info_table.uexp")),
        op("tabel_bullet_make", "insert-row", row="10",
           detail={"defaultAmmo": "armor-piercing"},
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/Damage_type/tabel_bullet_make.uexp")),
        op("Table_weapon_hand_R_location", "insert-row", row="10",
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_weapon_hand_R_location.uexp")),
        op("Table_weapon_actor_3D_Scale", "insert-row", row="10",
           detail={"actorScale": 0.53},
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_weapon_actor_3D_Scale.uexp")),
        op("Table_attach_grip_location_DEF", "insert-row", row="PTRD-left-hand-support",
           detail={"note": "r24/r25 left-hand support grip row"},
           source_sha=sha.get("G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_attach_grip_location_DEF.uexp")),
    ]

    # Binary blueprint patches: exclusive at asset level (fail-closed if any
    # other mod later needs the same cooked asset).
    for base, detail in _BINARY_PATCH_ASSETS.items():
        for suffix in ("uasset", "uexp"):
            path = f"{base}.{suffix}"
            ops.append(op(path, "replace-asset",
                          precondition={"absent": True},
                          detail={"patchTargets": detail, "transform": _binary_transform_for(base)},
                          source_sha=sha.get(path)))

    # New weapon actor package: only valid while the package does not exist.
    for suffix in ("uasset", "uexp"):
        path = f"G2_depart/Content/MCPGenerated/PTRD41/BP_PTRD41.{suffix}"
        ops.append(op(path, "replace-asset",
                      precondition={"absent": True},
                      detail={"note": "new content, byte-exact from r29 pak"},
                      source_sha=sha.get(path)))
    return ops


_BINARY_PATCH_ASSETS = {
    "G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_Child": [
        "WP_update_weapon_IK_name x5", "Apply_ECO_Bullet x1",
        "ExecuteUbergraph_Player_BP_Child x4", "default_armor_piercing x1",
        "posture_spread x1", "set_shooting_range x1", "reload_ammo x2",
        "reload_input x1", "penetration x1", "shooting_trace_event x1",
        "ammo_pack_hud x1",
    ],
    "G2_depart/Content/player_character_BP/01_aya/bp/Player_BP_AI_friend": [
        "WP_update_weapon_IK_name x5", "ExecuteUbergraph_Player_BP_AI_friend x4",
        "default_armor_piercing x1", "posture_spread x1", "set_shooting_range x1",
        "full_reload x4", "reload_ammo x3", "close_fire x1", "reload_hand x4",
        "penetration x1", "close_origin x1", "shooting_trace_event x1",
        "reload_completion x1", "combat_priority x2", "shoot_cadence x4",
        "sense_attack x1",
    ],
    "G2_depart/Content/WeaponFactory/00_Blueprints_main/MP_bp_Weapon_main": [
        "set_attach_child_actor x2", "set_attach_child_actor_NPC x2",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_main_weapon_box": [
        "Apply ECO Bullet x1", "get_weapon_attach_map_by_slot_number_and_weapon x6",
        "duplicate PTRD selection guard (r9)",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_weapon_box_gun_child_1": [
        "main weapon slot options (player UI_weapon_slot_2, teammate UI_weapon_slot_5)",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box/UI_weapon_box_child_gun_slot": [
        "gun slot child option patch",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_select/UI_main_weapon_select": [
        "selector option 11 -> enum 13 mapping",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/weapon_select/UI_weapon_change_gun_child_1": [
        "weapon change child option patch",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/ammo_box/UI_main_ammo_box": [
        "Apply ECO Bullet x1", "load_gun_name/type/image_1-3 branch",
        "update_combo_box_option_child_BP_all branch",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_ECO_sys/cross_UI_weapon_show/UI_crosshair_weapon_show": [
        "ExecuteUbergraph crosshair branch for weapon row 10",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_main_screen/W_Crosshair": [
        "ExecuteUbergraph crosshair branch for weapon row 10",
    ],
    "G2_depart/Content/TD_Dynamic_Crosshair/UI_main_screen/W_UI_main_right": [
        "ExecuteUbergraph right-panel reserve-ammo branch for row 10 (r12)",
    ],
}


def _binary_transform_for(base: str) -> dict:
    if "/TD_Dynamic_Crosshair/" in base:
        return dict(UI_TRANSFORM)
    if base.endswith("MP_bp_Weapon_main") or "/01_aya/" in base:
        return dict(RUNTIME_TRANSFORM)
    return dict(DATA_TRANSFORM)


_MEMBER_SHA_CACHE: dict[str, str] | None = None


def _member_shas() -> dict[str, str]:
    global _MEMBER_SHA_CACHE
    if _MEMBER_SHA_CACHE is None:
        manifest = _load_source_manifest()
        _MEMBER_SHA_CACHE = {a["path"]: a["sha256"] for a in manifest["assets"]}
    return _MEMBER_SHA_CACHE


# --- sdk.platform_sdk descriptor ---------------------------------------------


def _registrations() -> list[dict]:
    return [
        {"id": "g2.ptrd41.weapon.actor", "kind": "weapon",
         "detail": {"blueprint": PTRD_ACTOR, "dataTableRow": "10"}},
        {"id": "g2.ptrd41.weapon.enum_entry", "kind": "weapon-enum",
         "detail": {"enum": "00_gun_type", "enumerator": "NewEnumerator13"}},
        {"id": "g2.ptrd41.weapon.data_row", "kind": "weapon-data",
         "detail": {"table": "Table_gun_data", "row": "10", "donorRow": "6"}},
        {"id": "g2.ptrd41.weapon.select_row", "kind": "weapon-data",
         "detail": {"table": "Table_gun_select_table", "row": "10"}},
        {"id": "g2.ptrd41.weapon.info_row", "kind": "weapon-data",
         "detail": {"table": "Table_gun_info_table", "row": "10"}},
        {"id": "g2.ptrd41.weapon.hand_location_row", "kind": "weapon-data",
         "detail": {"table": "Table_weapon_hand_R_location", "row": "10"}},
        {"id": "g2.ptrd41.weapon.scale_row", "kind": "weapon-data",
         "detail": {"table": "Table_weapon_actor_3D_Scale", "row": "10"}},
        {"id": "g2.ptrd41.weapon.grip_row", "kind": "weapon-data",
         "detail": {"table": "Table_attach_grip_location_DEF", "row": "left-hand support"}},
        {"id": "g2.ptrd41.weapon.bullet_make_row", "kind": "weapon-data",
         "detail": {"table": "tabel_bullet_make", "row": "10", "defaultAmmo": "armor-piercing"}},
        {"id": "g2.ptrd41.ui.weapon_box_entry", "kind": "ui",
         "detail": {"asset": "UI_main_weapon_box"}},
        {"id": "g2.ptrd41.ui.weapon_select_entry", "kind": "ui",
         "detail": {"asset": "UI_main_weapon_select"}},
        {"id": "g2.ptrd41.ui.ammo_box_entry", "kind": "ui",
         "detail": {"asset": "UI_main_ammo_box"}},
        {"id": "g2.ptrd41.ui.crosshair_entry", "kind": "ui",
         "detail": {"assets": ["UI_crosshair_weapon_show", "W_Crosshair", "W_UI_main_right"]}},
        {"id": "g2.ptrd41.character.aya_player_patch", "kind": "blueprint-patch",
         "detail": {"asset": "Player_BP_Child"}},
        {"id": "g2.ptrd41.character.aya_ai_patch", "kind": "blueprint-patch",
         "detail": {"asset": "Player_BP_AI_friend"}},
        {"id": "g2.ptrd41.weapon.factory_attach_patch", "kind": "blueprint-patch",
         "detail": {"asset": "MP_bp_Weapon_main"}},
        {"id": "g2.ptrd41.content.model_pack", "kind": "content",
         "detail": {
             "package": "/Game/MCPGenerated/PTRD41/",
             "members": ["BP_PTRD41", "SK_PTRD41_v2", "SK_PTRD41_v2_Skeleton",
                         "T_PTRD41_Icon_v2", "M_PTRD_DarkIron", "M_PTRD_FrozenMetal",
                         "M_PTRD_Leather", "M_PTRD_Wood", "T_PTRD_* (11 textures)"],
             "attribution": MODEL_ATTRIBUTION,
         }},
    ]


def _descriptor_patches() -> list[dict]:
    """Descriptor-level patches mirror the absolute values of data row 10."""
    row10 = [
        ("table.Table_gun_data.row.10.gun_damage", 4500.0),
        ("table.Table_gun_data.row.10.reload_time", 3.1),
        ("table.Table_gun_data.row.10.ammo_max", 1),
        ("table.Table_gun_data.row.10.ammo_current", 0),
        ("table.Table_gun_data.row.10.ammo_pack", 195),
        ("table.Table_gun_data.row.10.shooting_delay", 1.0),
        ("table.Table_gun_data.row.10.shooting_range", 15000.0),
    ]
    patches = [{"target": t, "op": "set", "value": v} for t, v in row10]
    patches.append({
        "target": "table.Table_gun_data.row.10.gun_type",
        "op": "set",
        "value": "00_gun_type::NewEnumerator13",
    })
    patches.append({
        "target": "table.Table_gun_data.row.10.shooting_mode_auto",
        "op": "set",
        "value": False,
    })
    patches.append({
        "target": "table.Table_gun_data.row.10.weapon_class_path",
        "op": "set",
        "value": PTRD_ACTOR,
    })
    patches.append({
        "target": "enum.00_gun_type.entry.NewEnumerator13",
        "op": "replace",
        "value": {"enumerator": "NewEnumerator13", "displayName": "PTRD-41"},
    })
    return patches


def make_descriptor() -> dict:
    """descriptorVersion-1 dict accepted by sdk.platform_sdk.validate_descriptor.

    artifact.sha256 is the real r29 pak SHA; this descriptor describes the
    already-built artifact, it does not fabricate one.
    """
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": MOD_NAME,
        "version": MOD_VERSION,
        "build": MOD_BUILD,
        "description": (
            "PTRD-41 single-shot anti-tank rifle as a new primary weapon "
            "(Table_gun_data row 10). Migrated from the standalone pak lineage "
            "r4-r29. Centralized-SDK merged path is NOT runtime tested; the "
            "PTRS-41 kit stays disabled (r28 crash)."
        ),
        "authors": ["a.lex.dd200309 (model, CC BY 4.0)", "G2Depart Mod Project"],
        "license": "CC BY 4.0",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {
            "sha256": SOURCE_PAK_SHA256,
            "size": pak_size(),
        },
        "registrations": _registrations(),
        "patches": _descriptor_patches(),
        "requiredFeatures": ["offline-descriptor.v1", "registrations", "patches"],
        "extensions": {
            "g2.ptrd41": {
                "selectedRevision": "r29",
                "revisionAudit": REVISION_AUDIT,
                "sourcePak": "dist/PTRD41/G2_PTRD41_r29_P.pak",
                "sourcePakFileCount": SOURCE_PAK_FILE_COUNT,
                "kitGuard": PTRS_KIT_GUARD,
                "deltaFile": "mods/ptrd_sdk/asset_delta.json",
                "reservedUiIds": {
                    "gunTypeEnumerator": "NewEnumerator13",
                    "selectOptionNumber": 11,
                    "dataTableRow": "10",
                },
                "runtimeClaims": {
                    "runtimeStatus": RUNTIME_STATUS,
                    "runtimeStatusReason": RUNTIME_STATUS_REASON,
                    "standalonePakEvidence": "docs/PTRD41-移交.md r4-r29 版本表",
                },
                "behaviorEvidence": BEHAVIOR_EVIDENCE,
                "overlaps": [dict(o) for o in OVERLAPS],
            },
        },
    }


# Shared R7 ABI: mod.py must expose descriptor(...); make_descriptor() is the
# implementation. Keep both names callable.
descriptor = make_descriptor


# --- mergeable asset delta ----------------------------------------------------


def operations(manifest: dict | None = None) -> list[dict]:
    """One operation per cooked pak member: 'add' (new content) or 'modify'.

    Every r29 pak member appears exactly once.  'modify' ops carry the patch
    targets (row / FName / blueprint export function level) and the build-time
    transform that produced the bytes; they are NOT full replacements of the
    original base-game assets.  'add' ops are byte-exact copies of new
    MCPGenerated content.
    """
    if manifest is None:
        manifest = _load_source_manifest()
    sha_by_path = {asset["path"]: asset["sha256"] for asset in manifest["assets"]}

    ops: list[dict] = []
    for base, spec in sorted(MODIFIED_ASSET_TARGETS.items()):
        for suffix in ("uasset", "uexp"):
            path = f"{base}.{suffix}"
            ops.append({
                "op": spec["kind"],
                "path": path,
                "sha256": sha_by_path[path],
                "targets": list(spec["targets"]),
                "transform": dict(spec["transform"]),
            })

    covered = {op["path"] for op in ops}
    for path in sorted(sha_by_path):
        if path.startswith(NEW_CONTENT_PREFIX) and path not in covered:
            ops.append({
                "op": "add",
                "path": path,
                "sha256": sha_by_path[path],
                "targets": ["new content (byte-exact from source pak)"],
                "transform": dict(COPY_TRANSFORM),
            })
    return ops


def build_delta_document(manifest: dict | None = None) -> dict:
    """Deterministic mergeable delta document (mods/ptrd_sdk/asset_delta.json)."""
    if manifest is None:
        manifest = _load_source_manifest()
    return {
        "schema": "g2.asset-delta-v1",
        "modId": MOD_ID,
        "selectedRevision": "r29",
        "revisionAudit": REVISION_AUDIT,
        "sourcePak": "dist/PTRD41/G2_PTRD41_r29_P.pak",
        "sourcePakSha256": SOURCE_PAK_SHA256,
        "sourcePakFileCount": manifest["file_count"],
        "kitGuard": PTRS_KIT_GUARD,
        "operations": operations(manifest),
        "overlaps": [dict(o) for o in OVERLAPS],
        "runtimeClaims": {
            "runtimeStatus": RUNTIME_STATUS,
            "runtimeStatusReason": RUNTIME_STATUS_REASON,
        },
        "attribution": MODEL_ATTRIBUTION,
    }


def load_delta_document() -> dict:
    return json.loads((Path(__file__).resolve().parent / "asset_delta.json").read_text(encoding="utf-8"))


def iter_merge_operations(delta: dict | None = None):
    """Deterministic JSON operation stream for a future group merger.

    Yields ('add', path, sha256) or ('modify', path, sha256, targets, transform)
    tuples in sorted-path order.  Binary merge sequencing is the merger's job;
    overlaps in Table_gun_data must be resolved through the declared overlap
    list, never silently.
    """
    if delta is None:
        delta = load_delta_document()
    for op in sorted(delta["operations"], key=lambda o: o["path"]):
        if op["op"] == "add":
            yield ("add", op["path"], op["sha256"])
        else:
            yield ("modify", op["path"], op["sha256"], tuple(op["targets"]), dict(op["transform"]))


def _load_framework():
    spec = importlib.util.spec_from_file_location(
        "r7_ptrd_framework_check", ROOT / "frameworks" / "weapon_framework.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
