"""R7 Agent C — "超超超大弹鼓冲锋枪" SMG magazine attachment Mod.

Offline declarative mod module.  It never opens the game, a Pak, a save or
the Unreal editor; it produces three things required by the R7 common SDK
contract:

* ``register(registry)``      — registers the attachment plus capacity /
  reload deltas on the vanilla SMG weapon into a
  ``frameworks.weapon_framework.WeaponRegistry``.
* ``descriptor(...)``         — a ``sdk.platform_sdk`` descriptorVersion 1
  mapping with a real SHA-256 artifact identity.
* ``operations(...)`` / ``asset_delta.json`` — a deterministic, mergeable,
  fail-closed JSON operation stream against *original* cooked assets
  (row additions and array appends only; no full-asset overwrite).

Donor evidence (all verified against ``research/PTRD/json`` snapshots):

* ``Table_attach_data`` row ``47`` "冲锋枪弹匣-扩容" is the vanilla SMG drum
  (extended) magazine: gun_type ``00_gun_type::NewEnumerator4`` (SMG),
  attach_type_class ``MP_weapon_attach_type_Enum::NewEnumerator4`` (mag),
  cost 1250, gains ``mag_max_gain`` +35.0 and
  ``reloading_timer_weapon_gain%`` -0.30, mesh class
  ``MPS_bp_SMG_Mag1.MPS_bp_SMG_Mag1_C`` (a real class present in the base
  Pak, unlike the null-mesh PTRS kit which is disabled and must stay so).
* The new attachment reuses the donor's mag family (``set_specal_mag``
  ``08_specal_mag_type::NewEnumerator1``) and multiplies every donor effect
  by 4: capacity +140, reload timer -1.20, unlock cost 5000, model linear
  scale 4.0 via a *new* cooked BP actor (a renamed copy of the donor BP with
  ``RelativeScale3D`` scaled 4x on all axes).

The vanilla drum (row 47), the donor BP and every other row are preserved
byte-for-byte; this mod only adds new rows and appends one picker entry.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping

MOD_ID = "g2.huge_smg_drum"
MOD_NAME = "超超超大弹鼓冲锋枪"
MOD_VERSION = "1.0.0"

ATTACHMENT_ID = "g2.huge_smg_drum.super_drum"
ATTACH_ROW_ID = 130          # new Table_attach_data row / attach id
DONOR_ROW_ID = 47            # vanilla SMG drum (冲锋枪弹匣-扩容)
DONOR_KIT_ROW_ID = 108       # reserved by the (disabled) PTRS kit — must not collide
PICKER_ROW_ID = "29"         # Table_attach_select_data SMG mag-slot row
GRIP_DONOR_ROW_ID = "7"      # SMG mag standard DEF row, same gun+slot family
GRIP_ROW_ID = "130"          # new Table_attach_grip_location_DEF row

# Enum values verified from the donor row.
GUN_TYPE_SMG = "00_gun_type::NewEnumerator4"
ATTACH_TYPE_MAG = "MP_weapon_attach_type_Enum::NewEnumerator4"
SPECAL_MAG_DRUM = "08_specal_mag_type::NewEnumerator1"
GAIN_MAG_MAX = "MP_weapon_attach_gain_Enum::NewEnumerator24"          # additive rounds
GAIN_RELOAD_TIMER = "MP_weapon_attach_gain_Enum::NewEnumerator25"     # % semantics, unverified at runtime

# Vanilla SMG weapon facts (Table_gun_data row "4").
VANILLA_SMG_WEAPON_ID = "game.smg_light"
VANILLA_SMG = {
    "ammoMax": 35,
    "ammoPack": 637,
    "damage": 325.0,
    "rangeCm": 1800.0,
    "reloadTime": 3.0,
    "reloadTimeOnHook": 3.5,
    "shootingDelay": 0.10000000149011612,
    "automatic": True,
    "spread": 1.340000033378601,
    "recoilUp": -10.5,
    "recoilLeft": -3.799999952316284,
    "recoilRight": 3.799999952316284,
    "classPath": "/Game/WeaponFactory/00_Blueprints_main/Z_GUN_child/MP_bp_SMG_child.MP_bp_SMG_child_C",
}

# Donor magnitudes and the x4 mod outputs.
DONOR_CAPACITY_GAIN = 35.0
DONOR_RELOAD_NEGATIVE = -0.3
DONOR_COST = 1250.0
SCALE_FACTOR = 4.0

CAPACITY_GAIN = DONOR_CAPACITY_GAIN * SCALE_FACTOR        # +140.0 rounds
RELOAD_NEGATIVE = DONOR_RELOAD_NEGATIVE * SCALE_FACTOR    # -1.20 (magnitude x4, sign preserved)
COST = DONOR_COST * SCALE_FACTOR                          # 5000 unlock/upgrade points

ATTACH_NAME = "冲锋枪弹鼓-超超超大"
ATTACH_TEXT = "弹容量增加140发，换弹速度降低120%；外观为放大4倍的超大弹鼓"

DONOR_BP_PACKAGE = "/Game/WeaponFactory/02_Blueprints_MAG/child_BP/MPS_bp_SMG_Mag1"
DONOR_BP_CLASS = DONOR_BP_PACKAGE + ".MPS_bp_SMG_Mag1_C"
NEW_BP_PACKAGE = "/Game/MCPGenerated/SMGSuperDrum/BP_SMG_Drum_Super4X"
NEW_BP_CLASS = NEW_BP_PACKAGE + ".BP_SMG_Drum_Super4X_C"

ASSET_PATHS = {
    "Table_attach_data": "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_attach_data.uasset",
    "Table_attach_select_data": "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_attach_select_data.uasset",
    "Table_attach_grip_location_DEF": "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/Table_attach_grip_location_DEF.uasset",
    "donor_bp": "G2_depart/Content/WeaponFactory/02_Blueprints_MAG/child_BP/MPS_bp_SMG_Mag1.uasset",
    "new_bp": "G2_depart/Content/MCPGenerated/SMGSuperDrum/BP_SMG_Drum_Super4X.uasset",
}

RESEARCH_JSON_DIR = Path(__file__).resolve().parents[2] / "research/PTRD/json"
DELTA_VERSION = 1


class FailClosedError(RuntimeError):
    """Raised when a precondition on the original game data fails."""

    def __init__(self, code: str, message: str, details: dict | None = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.details = dict(details or {})


def load_research_json(name: str) -> dict:
    path = RESEARCH_JSON_DIR / (name + ".json")
    if not path.is_file():
        raise FailClosedError("source_missing", f"baseline snapshot missing: {path}", {"path": str(path)})
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _close(left: Any, right: float, tol: float = 1e-6) -> bool:
    """Float32-exact game values compared with tolerance (e.g. -0.3 stores as -0.30000001192...)."""
    return isinstance(left, (int, float)) and abs(float(left) - right) <= tol


def _table_rows(name: str) -> list[dict]:
    return load_research_json(name)["Exports"][0]["Table"]["Data"]


def _prop(row: dict, prefix: str) -> dict | None:
    """Return the first property whose Name starts with the semantic prefix."""
    for prop in row["Value"]:
        if prop["Name"].split("_", 1)[0] == prefix or prop["Name"].startswith(prefix + "_"):
            return prop
    return None


def _prop_value(row: dict, prefix: str) -> Any:
    prop = _prop(row, prefix)
    if prop is None:
        return None
    if "EnumValue" in prop:
        return prop["EnumValue"]
    return prop.get("Value")


def _mesh_class(row: dict) -> str | None:
    """Extract the attach actor class AssetName from the SoftClassPath property."""
    prop = _prop(row, "attach_actor_class_path")
    if prop is None:
        return None
    stack = [prop.get("Value")]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            asset_path = node.get("AssetPath")
            if isinstance(asset_path, dict) and "AssetName" in asset_path:
                return asset_path["AssetName"]
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return None


def donor_attach_row(rows: list[dict] | None = None) -> dict:
    rows = _table_rows("Table_attach_data") if rows is None else rows
    for row in rows:
        if row["Name"] == str(DONOR_ROW_ID):
            return row
    raise FailClosedError(
        "donor_missing",
        f"donor attach row {DONOR_ROW_ID} not found in Table_attach_data",
        {"donorRow": DONOR_ROW_ID},
    )


def _row_names(rows: list[dict]) -> set[str]:
    return {row["Name"] for row in rows}


def _picker_arrays() -> dict[str, list[int]]:
    arrays: dict[str, list[int]] = {}
    for row in _table_rows("Table_attach_select_data"):
        prop = _prop(row, "attach_number_array")
        if prop is None:
            continue
        values = []
        for item in prop.get("Value") or []:
            if isinstance(item, list):
                values.append(item[0].get("Value"))
            elif isinstance(item, dict):
                values.append(item.get("Value"))
        arrays[row["Name"]] = values
    return arrays


def _grip_scale(row: dict) -> dict:
    prop = _prop(row, "grip_transform")
    for child in prop["Value"]:
        if child["Name"] == "Scale3D":
            vector = child["Value"][0]["Value"]
            return {axis: float(vector[axis]) for axis in ("X", "Y", "Z")}
    return {"X": 1.0, "Y": 1.0, "Z": 1.0}


def check_preconditions() -> dict[str, Any]:
    """Fail-closed verification of every assumption the delta relies on."""
    problems: list[dict] = []
    rows = _table_rows("Table_attach_data")
    names = _row_names(rows)

    donor = donor_attach_row(rows)
    gun_type = _prop_value(donor, "gun_type_class")
    attach_type_class = _prop_value(donor, "attach_type_class")
    specal_mag = _prop_value(donor, "set_specal_mag")
    cost = _prop_value(donor, "attach_need_point")
    mesh = _mesh_class(donor)
    gains = {}
    for pair in (_prop_value(donor, "attach_gain_typevalue") or []):
        key = pair[0].get("EnumValue", "").split("::")[-1]
        gains[key] = pair[1].get("Value")

    if gun_type != GUN_TYPE_SMG:
        problems.append({"code": "donor_gun_type_changed", "expected": GUN_TYPE_SMG, "actual": gun_type})
    if attach_type_class != ATTACH_TYPE_MAG:
        problems.append({"code": "donor_attach_type_changed", "expected": ATTACH_TYPE_MAG, "actual": attach_type_class})
    if specal_mag != SPECAL_MAG_DRUM:
        problems.append({"code": "donor_specal_mag_changed", "expected": SPECAL_MAG_DRUM, "actual": specal_mag})
    if not _close(cost, DONOR_COST):
        problems.append({"code": "donor_cost_changed", "expected": DONOR_COST, "actual": cost})
    if not _close(gains.get("NewEnumerator24"), DONOR_CAPACITY_GAIN):
        problems.append({"code": "donor_capacity_gain_changed", "expected": DONOR_CAPACITY_GAIN, "actual": gains.get("NewEnumerator24")})
    if not _close(gains.get("NewEnumerator25"), DONOR_RELOAD_NEGATIVE):
        problems.append({"code": "donor_reload_gain_changed", "expected": DONOR_RELOAD_NEGATIVE, "actual": gains.get("NewEnumerator25")})
    # The r28 crash came from a null mesh; refuse to proceed on any null mesh donor.
    if not mesh or mesh == "None" or not mesh.endswith("_C"):
        problems.append({"code": "donor_mesh_null_or_invalid", "actual": mesh})

    donor_gains = {p[0].get("EnumValue"): p[1].get("Value") for p in (_prop_value(donor, "attach_gain_typevalue") or [])}
    if set(donor_gains) != {GAIN_MAG_MAX, GAIN_RELOAD_TIMER}:
        problems.append({"code": "donor_gain_keys_changed", "actual": sorted(donor_gains)})

    # ID collision checks.
    if str(ATTACH_ROW_ID) in names:
        problems.append({"code": "attach_id_collision", "row": ATTACH_ROW_ID})
    if ATTACH_ROW_ID == DONOR_KIT_ROW_ID:
        problems.append({"code": "ptrd_kit_id_collision", "row": ATTACH_ROW_ID})
    picker = _picker_arrays()
    for row_name, values in picker.items():
        if ATTACH_ROW_ID in values:
            problems.append({"code": "picker_id_collision", "row": row_name, "value": ATTACH_ROW_ID})
    if PICKER_ROW_ID not in picker:
        problems.append({"code": "picker_row_missing", "row": PICKER_ROW_ID})
    elif DONOR_ROW_ID not in picker[PICKER_ROW_ID]:
        problems.append({"code": "picker_donor_missing", "row": PICKER_ROW_ID, "expected": DONOR_ROW_ID})

    # Grip donor must exist and be identity-scaled before we scale it 4x.
    grip_rows = _table_rows("Table_attach_grip_location_DEF")
    grip_donor = next((r for r in grip_rows if r["Name"] == GRIP_DONOR_ROW_ID), None)
    if grip_donor is None:
        problems.append({"code": "grip_donor_missing", "row": GRIP_DONOR_ROW_ID})
    elif str(GRIP_ROW_ID) in {r["Name"] for r in grip_rows}:
        problems.append({"code": "grip_id_collision", "row": GRIP_ROW_ID})
    else:
        scale = _grip_scale(grip_donor)
        if any(abs(v - 1.0) > 1e-6 for v in scale.values()):
            problems.append({"code": "grip_donor_scale_not_identity", "actual": scale})

    if problems:
        raise FailClosedError(
            "precondition_failed",
            f"{len(problems)} precondition(s) failed on the original game data",
            {"problems": problems},
        )
    return {
        "donorRow": DONOR_ROW_ID,
        "donorMeshClass": mesh,
        "donorGains": gains,
        "donorCost": cost,
        "pickerRow": PICKER_ROW_ID,
        "pickerValues": picker[PICKER_ROW_ID],
        "gripDonorScale": _grip_scale(grip_donor),
    }


def _source_hashes() -> dict[str, str]:
    hashes = {}
    for name in ("Table_attach_data", "Table_attach_select_data", "Table_attach_grip_location_DEF", "Table_gun_data"):
        hashes[name] = hashlib.sha256((RESEARCH_JSON_DIR / (name + ".json")).read_bytes()).hexdigest()
    return hashes


def attach_row_spec() -> dict[str, Any]:
    """Semantic field spec for the new Table_attach_data row (overrides over the copied donor row)."""
    return {
        "rowName": str(ATTACH_ROW_ID),
        "attach_type": ATTACH_ROW_ID,
        "attach_type_class": ATTACH_TYPE_MAG,
        "gun_type_class": GUN_TYPE_SMG,
        "attach_name": ATTACH_NAME,
        "attach_text": ATTACH_TEXT,
        "attach_need_point": COST,
        "attach_only_script": False,
        "attach_have_script": False,
        "attach_gain_typevalue": [
            [GAIN_MAG_MAX, CAPACITY_GAIN],
            [GAIN_RELOAD_TIMER, RELOAD_NEGATIVE],
        ],
        "attach_actor_class_path": NEW_BP_CLASS,
        "set_specal_mag": SPECAL_MAG_DRUM,
    }


def operations() -> dict[str, Any]:
    """Deterministic, mergeable delta document over original cooked assets.

    Every operation is an *addition* (new row / array append / new asset);
    no original row or asset is replaced.  Preconditions fail closed.
    """
    evidence = check_preconditions()
    delta = {
        "deltaVersion": DELTA_VERSION,
        "modId": MOD_ID,
        "modName": MOD_NAME,
        "sourceHashes": _source_hashes(),
        "preconditionEvidence": evidence,
        "donor": {
            "attachRow": DONOR_ROW_ID,
            "attachName": "冲锋枪弹匣-扩容",
            "meshClass": DONOR_BP_CLASS,
            "capacityGain": DONOR_CAPACITY_GAIN,
            "reloadGain": DONOR_RELOAD_NEGATIVE,
            "cost": DONOR_COST,
            "scale": 1.0,
        },
        "scaling": {
            "capacityGain": CAPACITY_GAIN,
            "reloadGain": RELOAD_NEGATIVE,
            "cost": COST,
            "modelLinearScale": SCALE_FACTOR,
        },
        "operations": [
            {
                "op": "add_table_row",
                "asset": "Table_attach_data",
                "contentPath": ASSET_PATHS["Table_attach_data"],
                "rowName": str(ATTACH_ROW_ID),
                "ifAbsent": True,
                "copyFromRow": str(DONOR_ROW_ID),
                "value": attach_row_spec(),
            },
            {
                "op": "append_attach_number_array",
                "asset": "Table_attach_select_data",
                "contentPath": ASSET_PATHS["Table_attach_select_data"],
                "rowName": PICKER_ROW_ID,
                "value": ATTACH_ROW_ID,
                "ifAbsent": True,
            },
            {
                "op": "add_grip_row",
                "asset": "Table_attach_grip_location_DEF",
                "contentPath": ASSET_PATHS["Table_attach_grip_location_DEF"],
                "rowName": GRIP_ROW_ID,
                "ifAbsent": True,
                "copyFromRow": GRIP_DONOR_ROW_ID,
                "scale3DMultiplier": SCALE_FACTOR,
                "note": "runtime row-indexing semantics of this table beyond rows 1-9 are unverified; the authoritative 4x scale lives in the new BP actor",
            },
            {
                "op": "add_cooked_asset",
                "sourceContentPath": ASSET_PATHS["donor_bp"],
                "destinationContentPath": ASSET_PATHS["new_bp"],
                "newClass": NEW_BP_CLASS,
                "transform": {"meshComponentRelativeScale3DMultiplier": SCALE_FACTOR},
                "note": "renamed copy of the donor BP; donor asset untouched",
            },
        ],
    }
    return delta


def delta_bytes() -> bytes:
    return json.dumps(operations(), ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")


def delta_sha256() -> str:
    return hashlib.sha256(delta_bytes()).hexdigest()


def write_asset_delta(path: str | Path | None = None) -> Path:
    path = Path(path) if path is not None else Path(__file__).with_name("asset_delta.json")
    path.write_bytes(delta_bytes())
    return path


# ---------------------------------------------------------------------------
# frameworks.weapon_framework integration
# ---------------------------------------------------------------------------


def register(registry: Any) -> dict[str, Any]:
    """Register this mod into a ``WeaponRegistry`` (duck-typed).

    Registers the vanilla SMG as a vanilla-owned reference weapon (fields
    verified against ``Table_gun_data`` row 4), the new attachment, the
    capacity/reload deltas and the runtime behaviors whose verification is
    still blocked.  Fail-closed: preconditions run first.
    """
    check_preconditions()
    from frameworks.weapon_framework import Attachment, Change, Weapon

    registry.register_weapon(
        Weapon(
            VANILLA_SMG_WEAPON_ID,
            "game.vanilla",
            {
                "ammoMax": VANILLA_SMG["ammoMax"],
                "ammoPack": VANILLA_SMG["ammoPack"],
                "damage": VANILLA_SMG["damage"],
                "rangeCm": VANILLA_SMG["rangeCm"],
                "reloadTime": VANILLA_SMG["reloadTime"],
                "reloadTimeOnHook": VANILLA_SMG["reloadTimeOnHook"],
                "shootingDelay": VANILLA_SMG["shootingDelay"],
                "automatic": VANILLA_SMG["automatic"],
                "spread": VANILLA_SMG["spread"],
                "recoilUp": VANILLA_SMG["recoilUp"],
                "recoilLeft": VANILLA_SMG["recoilLeft"],
                "recoilRight": VANILLA_SMG["recoilRight"],
                "slots": ("magazine", "sight", "grip", "butt", "muzzle", "laser", "knife"),
            },
            category="smg",
            tags=("smg",),
        )
    )
    registry.register_attachment(
        Attachment(
            ATTACHMENT_ID,
            MOD_ID,
            "magazine",
            supports=("smg",),
            excludes=(),
            properties={
                "attachRow": ATTACH_ROW_ID,
                "donorRow": DONOR_ROW_ID,
                "displayName": ATTACH_NAME,
                "description": ATTACH_TEXT,
                "cost": COST,
                "magAddRounds": CAPACITY_GAIN,
                "reloadTimerGain": RELOAD_NEGATIVE,
                "modelLinearScale": SCALE_FACTOR,
                "actorClass": NEW_BP_CLASS,
                "specalMag": SPECAL_MAG_DRUM,
            },
        )
    )
    registry.register_change(
        Change(MOD_ID, VANILLA_SMG_WEAPON_ID, "ammoMax", "Add", CAPACITY_GAIN,
               conflict_group=MOD_ID + ".magazine-capacity")
    )
    # The gain's runtime semantics (additive % vs absolute seconds) are not
    # verifiable offline; the framework records it as blocked because the
    # field has no verified baseline.  Never pretend it is resolved.
    registry.register_change(
        Change(MOD_ID, VANILLA_SMG_WEAPON_ID, "reloadTimerGain", "Add", RELOAD_NEGATIVE,
               conflict_group=MOD_ID + ".reload-timer")
    )
    registry.register_behavior(
        MOD_ID, VANILLA_SMG_WEAPON_ID, MOD_ID + ".attach_actor_4x_spawn",
        adapter="COOKED_BP_ACTOR_DELTA", status="blocked",
    )
    registry.register_behavior(
        MOD_ID, VANILLA_SMG_WEAPON_ID, MOD_ID + ".picker_ui_registration",
        adapter="TABLE_ATTACH_SELECT_DELTA", status="hypothesis",
    )
    return {
        "mod": MOD_ID,
        "attachment": ATTACHMENT_ID,
        "weapon": VANILLA_SMG_WEAPON_ID,
        "changes": 2,
        "behaviors": 2,
    }


# ---------------------------------------------------------------------------
# sdk.platform_sdk descriptor v1
# ---------------------------------------------------------------------------


def descriptor() -> dict[str, Any]:
    """platform_sdk descriptorVersion 1 mapping for this mod."""
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": MOD_NAME,
        "version": MOD_VERSION,
        "description": "新增 SMG 弹鼓配件：弹容量 +140（原版弹鼓 +35 的 4 倍），负面效果同幅 4 倍，模型线性 4 倍。",
        "authors": ["R7 Agent C"],
        "license": "MIT",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {
            "sha256": delta_sha256(),
        },
        "registrations": [
            {
                "id": ATTACHMENT_ID,
                "kind": "weapon-attachment",
                "detail": {
                    "weapon": VANILLA_SMG_WEAPON_ID,
                    "slot": "magazine",
                    "supports": ["smg"],
                    "attachRow": ATTACH_ROW_ID,
                    "donorRow": DONOR_ROW_ID,
                    "cost": COST,
                    "gains": {
                        GAIN_MAG_MAX: CAPACITY_GAIN,
                        GAIN_RELOAD_TIMER: RELOAD_NEGATIVE,
                    },
                    "modelLinearScale": SCALE_FACTOR,
                    "actorClass": NEW_BP_CLASS,
                },
            }
        ],
        "patches": [
            {"target": VANILLA_SMG_WEAPON_ID + ".ammoMax", "op": "add", "value": CAPACITY_GAIN},
            {"target": VANILLA_SMG_WEAPON_ID + ".reloadTimerGain", "op": "add", "value": RELOAD_NEGATIVE},
        ],
        "requiredFeatures": ["offline-descriptor.v1", "registrations", "patches"],
        "extensions": {
            "assetDelta": {
                "path": "asset_delta.json",
                "sha256": delta_sha256(),
                "operations": len(operations()["operations"]),
            }
        },
    }
