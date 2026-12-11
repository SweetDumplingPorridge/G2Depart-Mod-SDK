"""Build the deterministic Larger Heavy Pistol asset delta and staged readback.

Outputs (owned by R7 Agent B):
  mods/large_heavy_pistol/asset_delta.json
  build/ReleaseProbe/R7/agent_b/patched-json/*.json
  build/ReleaseProbe/R7/agent_b/cooked-static/**/*.uasset
  build/ReleaseProbe/R7/agent_b/build-report.json
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import r7_large_heavy_common as C  # noqa: E402
import r7_large_heavy_inspect as I  # noqa: E402
import r7_large_heavy_ui_plan as U  # noqa: E402

OUT_DIR = C.ROOT / "build/ReleaseProbe/R7/agent_b"
PATCHED_JSON_DIR = OUT_DIR / "patched-json"
COOKED_DIR = OUT_DIR / "cooked-static"
REPORT_PATH = OUT_DIR / "build-report.json"
UASSET_GUI = C.ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"

INFO_NAME_KEY = "LHP_InfoName"
INFO_TEXT_KEY = "LHP_InfoText"


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from all_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from all_strings(child)


def apply_typed_value(row: dict, name: str, value) -> None:
    if isinstance(value, dict):
        if "enum" in value:
            C.set_enum(row, name, value["enum"])
            return
        if "text" in value:
            C.set_text(row, name, value["text"], value["key"])
            return
        raise C.LargeHeavyError(f"unsupported value descriptor for {name!r}: {value!r}")
    C.set_number(row, name, value)


def find_row(rows: list[dict], name: str) -> dict | None:
    matches = [row for row in rows if row.get("Name") == name]
    return matches[0] if len(matches) == 1 else None


def _scaled_scale_value(donor_row: dict, factor: float) -> list:
    prop = copy.deepcopy(C.find_property(donor_row, "weapon_Scale"))
    for node in C.walk(prop):
        if isinstance(node, dict) and {"X", "Y", "Z"} <= set(node):
            node["X"] = C.f32(float(node["X"]) * factor)
            node["Y"] = C.f32(float(node["Y"]) * factor)
            node["Z"] = C.f32(float(node["Z"]) * factor)
            break
    return prop["Value"]


def check_preconditions(assets: dict, delta: dict) -> None:
    for asset_name, expected in delta["sources"].items():
        path = C.DEFAULT_JSON_DIR / expected["json"]
        C.require(path.is_file(), f"missing source {path}")
        actual = C.sha256_file(path)
        C.require(actual == expected["sha256"],
                  f"{asset_name}: source SHA changed ({actual} != {expected['sha256']})")

    for precondition in delta["preconditions"]:
        kind = precondition["kind"]
        asset_name = precondition["asset"]
        if kind in ("enum_member_absent", "enum_value"):
            ordinals = C.enum_ordinals(assets[asset_name])
            if kind == "enum_member_absent":
                C.require(precondition["member"] not in ordinals,
                          f"{asset_name}: enum member {precondition['member']} is present")
            else:
                actual = ordinals.get(precondition["member"])
                C.require(actual == precondition["equals"],
                          f"{asset_name}: enum {precondition['member']} is {actual!r}, "
                          f"expected {precondition['equals']!r}")
            continue
        rows = C.table_rows(assets[asset_name])
        if kind == "row_count":
            C.require(len(rows) == precondition["count"],
                      f"{asset_name}: expected {precondition['count']} rows, found {len(rows)}")
        elif kind == "row_absent":
            C.require(find_row(rows, precondition["row"]) is None,
                      f"{asset_name}: row {precondition['row']} is already present")
        elif kind == "row_present":
            C.require(find_row(rows, precondition["row"]) is not None,
                      f"{asset_name}: required row {precondition['row']} is missing")
        elif kind == "field_value":
            row = find_row(rows, precondition["row"])
            C.require(row is not None, f"{asset_name}: missing row {precondition['row']}")
            actual = C.row_value(row, precondition["field"])
            expected = precondition["equals"]
            if isinstance(expected, float):
                C.require(abs(float(actual) - expected) < 1e-6,
                          f"{asset_name}.{precondition['row']}.{precondition['field']}: "
                          f"{actual!r} != {expected!r}")
            else:
                C.require(actual == expected,
                          f"{asset_name}.{precondition['row']}.{precondition['field']}: "
                          f"{actual!r} != {expected!r}")
        elif kind == "protected_id":
            for row in rows:
                C.require(row.get("Name") != precondition["row"],
                          f"{asset_name}: protected row {precondition['row']} present")
        else:
            raise C.LargeHeavyError(f"unknown precondition {kind!r}")


def apply_enum_insert(asset: dict, op: dict) -> None:
    export = asset["Exports"][0]
    names = export["Enum"]["Names"]
    member = op["member"]
    value = int(op["value"])
    C.require(all(item["Item1"].split("::")[-1] != member for item in names),
              f"enum member {member} already exists")
    maximum = max(names, key=lambda item: item["Item2"])
    C.require(value >= maximum["Item2"],
              f"enum value {value} is below sentinel {maximum['Item2']}")
    C.require(all(item["Item2"] != value for item in names if item is not maximum),
              f"enum value {value} is already used")
    insert = copy.deepcopy(maximum)
    insert["Item1"] = "00_gun_type::" + member
    insert["Item2"] = value
    maximum["Item2"] = value + 1
    names.insert(names.index(maximum), insert)
    display = next(prop for prop in export.get("Data", [])
                   if prop.get("Name") == "DisplayNameMap")
    label = copy.deepcopy(display["Value"][-1])
    label[0]["Value"] = member
    label[1]["CultureInvariantString"] = op["displayCN"]
    label[1]["Namespace"] = C.MOD_TEXT_NAMESPACE
    label[1]["Value"] = C.ENUM_TEXT_KEY
    display["Value"].append(label)


def apply_delta(assets: dict, delta: dict) -> dict:
    """Apply the ops to in-memory UAssetAPI JSON.  Returns the same dict."""
    check_preconditions(assets, delta)
    for op in delta["operations"]:
        asset = assets[op["asset"]]
        kind = op["kind"]
        if kind == "enum_insert":
            apply_enum_insert(asset, op)
            continue
        rows = C.table_rows(asset)
        if kind == "insert_row":
            C.require(find_row(rows, op["row"]) is None,
                      f"{op['asset']}: row {op['row']} already exists")
            donor = find_row(rows, op["donorRow"])
            C.require(donor is not None, f"{op['asset']}: donor row {op['donorRow']} missing")
            row = C.clone_row(donor, str(op["row"]))
            for name, value in op["set"].items():
                apply_typed_value(row, name, value)
            rows.append(row)
        elif kind == "set_field":
            row = find_row(rows, op["row"])
            C.require(row is not None, f"{op['asset']}: row {op['row']} missing")
            prop = C.find_property(row, op["field"])
            prop["Value"] = copy.deepcopy(op["value"])
        elif kind == "insert_rows_from_donors":
            for item in op["rows"]:
                C.require(find_row(rows, item["row"]) is None,
                          f"{op['asset']}: row {item['row']} already exists")
                donor = find_row(rows, item["donorRow"])
                C.require(donor is not None,
                          f"{op['asset']}: donor row {item['donorRow']} missing")
                row = C.clone_row(donor, str(item["row"]))
                for name, value in op["set"].items():
                    apply_typed_value(row, name, value)
                rows.append(row)
        else:
            raise C.LargeHeavyError(f"unknown data operation {kind!r}")
    return assets


def verify_expected(assets: dict, delta: dict) -> None:
    for expected in delta["expectedAfter"]:
        rows = C.table_rows(assets[expected["asset"]])
        row = find_row(rows, expected["row"])
        C.require(row is not None, f"{expected['asset']}: row {expected['row']} missing")
        for name, value in expected["fields"].items():
            actual = C.class_path(row) if name == "weapon_class_path" else C.row_value(row, name)
            if isinstance(value, float):
                C.require(abs(float(actual) - value) < 1e-6,
                          f"{expected['asset']}.{expected['row']}.{name}: "
                          f"{actual!r} != {value!r}")
            else:
                C.require(actual == value,
                          f"{expected['asset']}.{expected['row']}.{name}: "
                          f"{actual!r} != {value!r}")

    enum_expected = delta.get("expectedEnum")
    if enum_expected:
        export = assets["00_gun_type"]["Exports"][0]
        ordinals = C.enum_ordinals(assets["00_gun_type"])
        C.require(ordinals.get(enum_expected["member"]) == enum_expected["ordinal"],
                  "new enum member ordinal mismatch")
        C.require(ordinals["00_gun_type::00_gun_MAX"] == enum_expected["maxOrdinal"],
                  "enum sentinel was not advanced")
        labels = {}
        for prop in export.get("Data") or []:
            if prop.get("Name") != "DisplayNameMap":
                continue
            for key, text in prop.get("Value") or []:
                labels[key.get("Value")] = text.get("CultureInvariantString")
        C.require(labels.get(C.TARGET_GUN_TYPE_MEMBER) == enum_expected["displayCN"],
                  "new enum display label mismatch")

    scale_expected = delta.get("expectedScale")
    if scale_expected:
        row = find_row(C.table_rows(assets["Table_weapon_actor_3D_Scale"]),
                       scale_expected["row"])
        C.require(row is not None, "scale row missing")
        vector = C.vector_of(row, scale_expected["field"])
        for axis, value in zip("XYZ", scale_expected["vector"]):
            C.require(abs(float(vector[axis]) - value) < 1e-6,
                      f"scale {axis} mismatch: {vector[axis]!r} != {value!r}")

    hand_expected = delta.get("expectedHand")
    if hand_expected:
        row = find_row(C.table_rows(assets["Table_weapon_hand_R_location"]),
                       hand_expected["row"])
        donor = find_row(C.table_rows(assets["Table_weapon_hand_R_location"]),
                         hand_expected["donorRow"])
        C.require(row is not None and donor is not None, "hand row/donor missing")
        for field in ("weapon_location", "weapon_location_aim"):
            for axis in "XYZ":
                C.require(float(C.vector_of(row, field)[axis])
                          == float(C.vector_of(donor, field)[axis]),
                          f"hand {field}.{axis} mismatch")


def verify_originals_preserved(assets: dict, baseline: dict, delta: dict) -> None:
    targets = set()
    for op in delta["operations"]:
        if op["kind"] in ("insert_row", "set_field"):
            targets.add((op["asset"], str(op["row"])))
        elif op["kind"] == "insert_rows_from_donors":
            targets.update((op["asset"], str(item["row"])) for item in op["rows"])
    for asset_name in C.ASSETS:
        if asset_name not in baseline or asset_name == "00_gun_type":
            continue
        before = {row["Name"]: row for row in C.table_rows(baseline[asset_name])}
        after = {row["Name"]: row for row in C.table_rows(assets[asset_name])}
        for name, row in before.items():
            if (asset_name, name) in targets:
                continue
            C.require(after.get(name) == row,
                      f"{asset_name}: original row {name} changed")


def build_delta(json_dir: Path | None = None) -> dict:
    json_dir = json_dir or C.DEFAULT_JSON_DIR
    facts = I.collect_facts(json_dir)
    ui_plan = U.build_plan(json_dir)

    donor = facts["heavyPistol"]
    scale_donor = [C.f32(v * C.SCALE_FACTOR) for v in facts["modelScale"]["donorVector"]]
    scale_rows_for_value = C.table_rows(C.load_asset(json_dir, "Table_weapon_actor_3D_Scale"))
    scale_donor_row = next(
        row for row in scale_rows_for_value
        if C.row_value(row, "weapon_type") == C.DONOR_GUN_TYPE
    )
    scale_value = _scaled_scale_value(scale_donor_row, C.SCALE_FACTOR)
    damage = C.f32(donor["damage"] * C.DAMAGE_FACTOR)
    delay = C.f32(donor["shooting_delay_s"] * C.SHOOTING_INTERVAL_FACTOR)
    range_cm = C.f32(donor["shooting_range_cm"] * C.RANGE_FACTOR)
    recoil_up = C.f32(donor["recoil_up"] * C.RECOIL_FACTOR)
    recoil_left = C.f32(donor["recoil_left"] * C.RECOIL_FACTOR)
    recoil_right = C.f32(donor["recoil_right"] * C.RECOIL_FACTOR)

    source_meta = {}
    for name, meta in C.ASSETS.items():
        path = json_dir / meta["json"]
        asset = C.load_asset(json_dir, name)
        if name == "00_gun_type":
            row_count = len(asset["Exports"][0]["Enum"]["Names"])
        else:
            row_count = len(C.table_rows(asset))
        source_meta[name] = {
            "json": meta["json"],
            "content": meta["content"],
            "sha256": C.sha256_file(path),
            "rowCount": row_count,
        }

    preconditions = [
        {"kind": "row_count", "asset": "Table_gun_data", "count": 9},
        {"kind": "row_absent", "asset": "Table_gun_data", "row": C.TARGET_ROW},
        {"kind": "row_absent", "asset": "Table_gun_data", "row": C.PROTECTED_PTRD_ROW},
        {"kind": "row_present", "asset": "Table_gun_data", "row": C.DONOR_ROW},
        {"kind": "field_value", "asset": "Table_gun_data", "row": C.DONOR_ROW,
         "field": "gun_type", "equals": C.DONOR_GUN_TYPE},
        {"kind": "field_value", "asset": "Table_gun_data", "row": C.DONOR_ROW,
         "field": "gun_type_number", "equals": 2},
        {"kind": "field_value", "asset": "Table_gun_data", "row": C.DONOR_ROW,
         "field": "gun_damage", "equals": donor["damage"]},
        {"kind": "field_value", "asset": "Table_gun_data", "row": C.DONOR_ROW,
         "field": "ammo_pack", "equals": donor["reserve_ammo"]},
        {"kind": "row_absent", "asset": "Table_gun_select_table", "row": C.TARGET_SELECT_ROW},
        {"kind": "row_absent", "asset": "Table_gun_select_table",
         "row": C.PROTECTED_PTRD_SELECT_ROW},
        {"kind": "row_absent", "asset": "Table_weapon_actor_3D_Scale",
         "row": C.TARGET_SCALE_ROW},
        {"kind": "row_absent", "asset": "Table_weapon_hand_R_location",
         "row": C.TARGET_HAND_ROW},
        {"kind": "row_absent", "asset": "tabel_bullet_make", "row": C.TARGET_BULLET_ROW},
        {"kind": "row_absent", "asset": "Table_attach_select_data",
         "row": C.TARGET_ATTACH_SELECT_ROWS[0]},
        {"kind": "enum_member_absent", "asset": "00_gun_type",
         "member": C.TARGET_GUN_TYPE_MEMBER},
        {"kind": "enum_value", "asset": "00_gun_type",
         "member": "00_gun_type::00_gun_MAX", "equals": 13},
        {"kind": "protected_id", "asset": "Table_attach_data",
         "row": str(C.PROTECTED_PTRS_KIT_ATTACH)},
    ]

    gun_set = {
        "gun_type": {"enum": C.TARGET_GUN_TYPE},
        "gun_type_number": C.TARGET_GUN_TYPE_NUMBER,
        "gun_damage": damage,
        "shooting_delay": delay,
        "shooting_range": range_cm,
        "shooting_recoil_up": recoil_up,
        "shooting_recoil_left": recoil_left,
        "shooting_recoil_right": recoil_right,
        "gun_name": {"text": C.GUN_NAME_CN, "key": C.GUN_NAME_TEXT_KEY},
        "gun_text": {"text": C.GUN_DESCRIPTION, "key": C.GUN_DESCRIPTION_TEXT_KEY},
    }

    operations = [
        {
            "seq": 1,
            "kind": "insert_row",
            "asset": "Table_gun_data",
            "row": C.TARGET_ROW,
            "donorRow": C.DONOR_ROW,
            "set": gun_set,
            "preserve": [
                "ammo_pack", "ammo_max", "ammo_current", "reload_time",
                "reload_time_on_hook", "shooting_spread", "state_rate",
                "state_crouch_rate", "shooting_mode_auto?", "weapon_class_path",
                "weapon_main_actor__Anim_data", "gun_image", "sound_*",
                "attach_slot_*",
            ],
            "provenance": {
                "donor": f"Table_gun_data::{C.DONOR_ROW}",
                "donorGunType": C.DONOR_GUN_TYPE,
                "reason": "clone vanilla heavy pistol; only requested stats/presentation change",
            },
        },
        {
            "seq": 2,
            "kind": "insert_row",
            "asset": "Table_gun_info_table",
            "row": C.TARGET_ROW,
            "donorRow": C.DONOR_ROW,
            "set": {
                "gun_type": {"enum": C.TARGET_GUN_TYPE},
                "gun_name": {"text": C.GUN_NAME_CN, "key": INFO_NAME_KEY},
                "gun_text": {"text": C.GUN_DESCRIPTION, "key": INFO_TEXT_KEY},
            },
            "provenance": {
                "donor": f"Table_gun_info_table::{C.DONOR_ROW}",
                "reason": "matching info row for the new gun type",
            },
        },
        {
            "seq": 3,
            "kind": "insert_row",
            "asset": "Table_gun_select_table",
            "row": C.TARGET_SELECT_ROW,
            "donorRow": C.DONOR_SELECT_ROW,
            "set": {
                "gun_type": {"enum": C.TARGET_GUN_TYPE},
                "gun_name_CN": {"text": C.GUN_NAME_CN, "key": C.SELECT_CN_TEXT_KEY},
                "gun_name_EN": {"text": C.GUN_NAME_EN, "key": C.SELECT_EN_TEXT_KEY},
            },
            "provenance": {
                "donor": f"Table_gun_select_table::{C.DONOR_SELECT_ROW}",
                "reason": "primary-picker option; the central UI stage owns this row",
            },
            "ownedBy": "central-ui",
        },
        {
            "seq": 4,
            "kind": "insert_row",
            "asset": "Table_weapon_actor_3D_Scale",
            "row": C.TARGET_SCALE_ROW,
            "donorRow": facts["modelScale"]["donorRow"],
            "set": {"weapon_type": {"enum": C.TARGET_GUN_TYPE}},
            "provenance": {
                "donor": f"Table_weapon_actor_3D_Scale::{facts['modelScale']['donorRow']}",
                "reason": "new scale row for the new gun type",
            },
        },
        {
            "seq": 5,
            "kind": "set_field",
            "asset": "Table_weapon_actor_3D_Scale",
            "row": C.TARGET_SCALE_ROW,
            "field": "weapon_Scale",
            "value": scale_value,
            "provenance": {
                "donor": f"Table_weapon_actor_3D_Scale::{facts['modelScale']['donorRow']}",
                "reason": "2x linear actor scale consumed by WP_get_weapon_actor_scale",
            },
        },
        {
            "seq": 6,
            "kind": "insert_row",
            "asset": "Table_weapon_hand_R_location",
            "row": C.TARGET_HAND_ROW,
            "donorRow": facts["handLocationDonor"]["row"],
            "set": {"weapon_type": {"enum": C.TARGET_GUN_TYPE}},
            "provenance": {
                "donor": f"Table_weapon_hand_R_location::{facts['handLocationDonor']['row']}",
                "reason": "reuse vanilla heavy pistol right-hand/aim placement",
            },
        },
        {
            "seq": 7,
            "kind": "insert_row",
            "asset": "tabel_bullet_make",
            "row": C.TARGET_BULLET_ROW,
            "donorRow": facts["bulletMakeDonorRow"],
            "set": {"gun_type": {"enum": C.TARGET_GUN_TYPE}},
            "provenance": {
                "donor": f"tabel_bullet_make::{facts['bulletMakeDonorRow']}",
                "reason": "preserve vanilla heavy pistol bullet crafting rates",
            },
        },
        {
            "seq": 8,
            "kind": "insert_rows_from_donors",
            "asset": "Table_attach_select_data",
            "rows": [
                {"row": target, "donorRow": donor_row}
                for target, donor_row in zip(
                    C.TARGET_ATTACH_SELECT_ROWS,
                    [entry["row"] for entry in facts["attachment"]["selectRows"]],
                )
            ],
            "set": {"weapon_type": {"enum": C.TARGET_GUN_TYPE}},
            "provenance": {
                "donor": "Table_attach_select_data::9-16",
                "reason": "same eight attachment slots and vanilla attachment ids as the heavy pistol",
            },
        },
        {
            "seq": 9,
            "kind": "enum_insert",
            "asset": "00_gun_type",
            "member": C.TARGET_GUN_TYPE_MEMBER,
            "value": C.TARGET_GUN_TYPE_ORDINAL,
            "displayCN": C.GUN_NAME_CN,
            "displayEN": C.GUN_NAME_EN,
            "provenance": {
                "donor": "00_gun_type::00_gun_MAX sentinel",
                "reason": "new enum member 14; the central UI stage inserts it",
            },
            "ownedBy": "central-ui",
        },
    ]

    expected_after = [
        {
            "asset": "Table_gun_data",
            "row": C.TARGET_ROW,
            "fields": {
                "gun_type": C.TARGET_GUN_TYPE,
                "gun_type_number": C.TARGET_GUN_TYPE_NUMBER,
                "gun_damage": damage,
                "shooting_delay": delay,
                "shooting_range": range_cm,
                "shooting_recoil_up": recoil_up,
                "shooting_recoil_left": recoil_left,
                "shooting_recoil_right": recoil_right,
                "reload_time": donor["reload_s"],
                "ammo_max": donor["magazine"],
                "ammo_pack": donor["reserve_ammo"],
                "shooting_mode_auto?": donor["automatic"],
                "weapon_class_path": donor["class_path"],
            },
        },
        {
            "asset": "Table_gun_info_table",
            "row": C.TARGET_ROW,
            "fields": {"gun_type": C.TARGET_GUN_TYPE},
        },
        {
            "asset": "Table_gun_select_table",
            "row": C.TARGET_SELECT_ROW,
            "fields": {"gun_type": C.TARGET_GUN_TYPE},
        },
        {
            "asset": "Table_weapon_actor_3D_Scale",
            "row": C.TARGET_SCALE_ROW,
            "fields": {"weapon_type": C.TARGET_GUN_TYPE},
        },
        {
            "asset": "Table_weapon_hand_R_location",
            "row": C.TARGET_HAND_ROW,
            "fields": {"weapon_type": C.TARGET_GUN_TYPE},
        },
        {
            "asset": "tabel_bullet_make",
            "row": C.TARGET_BULLET_ROW,
            "fields": {"gun_type": C.TARGET_GUN_TYPE},
        },
    ] + [
        {
            "asset": "Table_attach_select_data",
            "row": target,
            "fields": {"weapon_type": C.TARGET_GUN_TYPE},
        }
        for target in C.TARGET_ATTACH_SELECT_ROWS
    ]

    delta = {
        "schema": C.DELTA_SCHEMA,
        "modId": C.MOD_ID,
        "version": C.MOD_VERSION,
        "weaponId": C.MOD_ID,
        "name": C.MOD_NAME,
        "stableIds": {
            "weapon": C.MOD_ID,
            "gunType": C.TARGET_GUN_TYPE,
            "gunTypeOrdinal": C.TARGET_GUN_TYPE_ORDINAL,
            "gunDataRow": C.TARGET_GUN_TYPE_NUMBER,
            "selectionRow": int(C.TARGET_SELECT_ROW),
            "scaleRow": int(C.TARGET_SCALE_ROW),
        },
        "protectedIds": {
            "ptrdGunType": C.PROTECTED_PTRD_GUN_TYPE,
            "ptrdGunDataRow": int(C.PROTECTED_PTRD_ROW),
            "ptrdSelectionRow": int(C.PROTECTED_PTRD_SELECT_ROW),
            "ptrsKitAttach": C.PROTECTED_PTRS_KIT_ATTACH,
        },
        "sources": source_meta,
        "preconditions": preconditions,
        "operations": operations,
        "expectedAfter": expected_after,
        "expectedEnum": {
            "member": C.TARGET_GUN_TYPE,
            "ordinal": C.TARGET_GUN_TYPE_ORDINAL,
            "maxOrdinal": C.TARGET_GUN_TYPE_ORDINAL + 1,
            "displayCN": C.GUN_NAME_CN,
        },
        "expectedScale": {
            "row": C.TARGET_SCALE_ROW,
            "field": "weapon_Scale",
            "vector": scale_donor,
        },
        "expectedHand": {
            "row": C.TARGET_HAND_ROW,
            "donorRow": facts["handLocationDonor"]["row"],
        },
        "uiPlan": ui_plan,
        "runtime": {
            "infiniteReserve": {
                "requested": True,
                "implemented": False,
                "status": "BLOCKED",
                "dataValueWritten": donor["reserve_ammo"],
                "notInfinite": True,
                "evidence": facts["ammoEvidence"],
                "adapterPlan": {
                    "target": "Player_BP_Child reserve settlement path",
                    "required": (
                        "For gun type NewEnumerator14, prevent ammo_pack_current "
                        "decrement and keep the reserve at ammo_pack_max after "
                        "reload/supply, or add an authoritative per-weapon "
                        "infinite-reserve flag. Both are shared-Blueprint runtime "
                        "changes that require an isolated game test."
                    ),
                    "reasonBlocked": (
                        "apply_ammo_pack_max clamps table reserve to [1,10000]; "
                        "no Table_gun_data field encodes infinity. A finite value "
                        "is not accepted as infinite."
                    ),
                },
            },
            "modelScale": {
                "requested": True,
                "implemented": True,
                "status": "DONE_COOKED",
                "factor": C.SCALE_FACTOR,
                "table": "Table_weapon_actor_3D_Scale",
                "row": int(C.TARGET_SCALE_ROW),
                "value": scale_donor,
                "evidence": "WP_get_weapon_actor_scale result passed to SetActorScale3D",
                "runtimeVerified": False,
            },
            "primarySelection": {
                "requested": True,
                "implemented": True,
                "status": "OFFLINE_ONLY",
                "selectionRow": int(C.TARGET_SELECT_ROW),
                "uiOperations": len(ui_plan["operations"]),
                "reason": (
                    "picker mapping/alias JSON is verified offline; the central "
                    "R7 UI allocator inserts enum 14, selection row 12 and widget row 8"
                ),
            },
            "attachmentCompatibility": {
                "requested": True,
                "implemented": True,
                "status": "OFFLINE_ONLY",
                "vanillaAttachDataRows": [entry["row"] for entry in facts["attachment"]["dataRows"]],
                "clonedSelectRows": list(C.TARGET_ATTACH_SELECT_ROWS),
                "reason": (
                    "same slot values and vanilla attachment ids are preserved; "
                    "the attach picker/runtime path is covered by UI aliases but "
                    "not tested in the published game"
                ),
            },
        },
        "status": {
            "dataStatsDeltas": "DONE_COOKED",
            "modelScale": "DONE_COOKED",
            "primarySelection": "OFFLINE_ONLY",
            "attachmentCompatibility": "OFFLINE_ONLY",
            "infiniteReserve": "BLOCKED",
            "realGamePlay": "BLOCKED",
        },
        "verification": {
            "baselineFacts": "build/ReleaseProbe/R7/agent_b/baseline-facts.json",
            "uiPlan": "build/ReleaseProbe/R7/agent_b/ui-plan.json",
            "cookedStatic": "build/ReleaseProbe/R7/agent_b/cooked-static",
        },
    }
    return delta


def write_patched_json(jjson_dir: Path, delta: dict) -> dict:
    assets = {name: C.load_asset(jjson_dir, name) for name in C.ASSETS}
    baseline = {name: C.load_asset(jjson_dir, name) for name in C.ASSETS}
    apply_delta(assets, delta)
    verify_expected(assets, delta)
    verify_originals_preserved(assets, baseline, delta)
    PATCHED_JSON_DIR.mkdir(parents=True, exist_ok=True)
    changed = sorted({op["asset"] for op in delta["operations"]})
    paths = {}
    for name in changed:
        asset = assets[name]
        path = PATCHED_JSON_DIR / f"{name}.json"
        path.write_text(json.dumps(asset, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8", newline="\n")
        paths[name] = path
    return paths


def add_new_names(original: dict, patched: dict) -> None:
    new_strings = set(all_strings(patched)) - set(all_strings(original))
    for value in sorted(new_strings):
        if value and len(value) < 1024 and value not in patched["NameMap"]:
            patched["NameMap"].append(value)


def read_reserialize(gui: Path, source_json: Path, destination: Path,
                     readback: Path) -> dict:
    result = subprocess.run([str(gui), "fromjson", str(source_json), str(destination)],
                            capture_output=True, text=True, timeout=180)
    C.require(result.returncode == 0 and destination.is_file(),
              f"UAssetGUI fromjson failed for {source_json.name}: "
              f"{result.stdout[-500:]} {result.stderr[-500:]}")
    result = subprocess.run([str(gui), "tojson", str(destination), str(readback),
                             "VER_UE4_27"], capture_output=True, text=True, timeout=180)
    C.require(result.returncode == 0 and readback.is_file(),
              f"UAssetGUI tojson failed for {destination.name}: "
              f"{result.stdout[-500:]} {result.stderr[-500:]}")
    return json.loads(readback.read_text(encoding="utf-8-sig"))


def verify_readback(expected: dict, actual: dict) -> None:
    C.require(actual.get("Imports") == expected.get("Imports"),
              "imports differ after conversion")
    C.require(len(actual.get("Exports") or []) == len(expected.get("Exports") or []),
              "export count differs after conversion")
    for wanted, got in zip(expected["Exports"], actual["Exports"]):
        for field in ("ObjectName", "OuterIndex", "ClassIndex", "SuperIndex",
                      "TemplateIndex", "Data", "Table", "Enum", "ScriptBytecode",
                      "LoadedProperties", "FuncMap", "Children"):
            C.require(got.get(field) == wanted.get(field),
                      f"{wanted.get('ObjectName')}: {field} differs after readback")


def build_cooked_static(json_dir: Path, delta: dict, patched_paths: dict) -> list[dict]:
    results = []
    for name, patched_path in sorted(patched_paths.items()):
        original = C.load_asset(json_dir, name)
        patched = json.loads(patched_path.read_text(encoding="utf-8"))
        add_new_names(original, patched)
        patched_path.write_text(json.dumps(patched, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8", newline="\n")
        rel = Path("G2_depart/Content") / C.ASSETS[name]["content"] / f"{name}.uasset"
        destination = COOKED_DIR / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        readback_path = PATCHED_JSON_DIR / f"{name}.readback.json"
        actual = read_reserialize(UASSET_GUI, patched_path, destination, readback_path)
        verify_readback(patched, actual)
        results.append({
            "asset": name,
            "uasset": str(destination.relative_to(C.ROOT)),
            "uassetSha256": C.sha256_file(destination),
            "uassetSize": destination.stat().st_size,
            "readback": str(readback_path.relative_to(C.ROOT)),
            "readbackSha256": C.sha256_file(readback_path),
            "verified": True,
        })
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json-dir", type=Path, default=C.DEFAULT_JSON_DIR)
    parser.add_argument("--skip-cooked", action="store_true",
                        help="only generate JSON delta and patched JSON")
    parser.add_argument("--check", action="store_true",
                        help="verify the committed delta is current")
    args = parser.parse_args(argv)

    delta = build_delta(args.json_dir)
    encoded = json.dumps(delta, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        current = C.DELTA_PATH.read_text(encoding="utf-8")
        if current != encoded:
            print("asset_delta.json is stale; run scripts/r7_large_heavy_build.py",
                  file=sys.stderr)
            return 1
        print(f"{C.DELTA_PATH}: up to date")
        return 0

    C.DELTA_PATH.parent.mkdir(parents=True, exist_ok=True)
    C.DELTA_PATH.write_text(encoded, encoding="utf-8", newline="\n")
    patched_paths = write_patched_json(args.json_dir, delta)
    cooked = [] if args.skip_cooked else build_cooked_static(args.json_dir, delta, patched_paths)

    plan = delta["uiPlan"]
    U.apply_plan(json_dir=args.json_dir, plan=plan)

    report = {
        "schema": "g2.r7.large-heavy-pistol.build-report.v1",
        "ok": True,
        "deltaPath": str(C.DELTA_PATH.relative_to(C.ROOT)),
        "deltaSha256": C.sha256_file(C.DELTA_PATH),
        "deltaSize": C.DELTA_PATH.stat().st_size,
        "patchedJson": [str(p.relative_to(C.ROOT)) for p in sorted(patched_paths.values())],
        "cookedStatic": cooked,
        "uiPlanOperations": len(plan["operations"]),
        "uiPlanExpectations": len(plan["expectations"]),
        "status": delta["status"],
        "blockers": {
            "infiniteReserve": delta["runtime"]["infiniteReserve"]["adapterPlan"]["reasonBlocked"],
            "realGamePlay": "no Pak deployment, game launch or runtime test in this agent",
        },
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8", newline="\n")
    print(f"wrote {C.DELTA_PATH} ({report['deltaSize']} bytes, "
          f"sha256 {report['deltaSha256'][:16]}...)")
    print(f"patched JSON: {len(patched_paths)}; staged cooked assets: {len(cooked)}")
    for item in cooked:
        print(f"  {item['asset']}: {item['uassetSize']} bytes, sha256 "
              f"{item['uassetSha256'][:16]}...")
    print(f"ui plan: {len(plan['operations'])} ops verified offline")
    print(f"wrote {REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
