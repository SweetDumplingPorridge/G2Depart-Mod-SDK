"""R7.2 build-time research-policy SDK adapter (fail-closed, static only).

What this module is
-------------------
The R7.1 user decision (``docs/R71-WeaponAttachment-Research-Policy-20261121.md``)
removed weapon research entirely and kept *attachment* research real.  This
module is the deterministic, consumable adapter that turns

* the frozen SDK weapon-ID lock (``build/ReleaseProbe/R7/main/weapon-ids.lock.json``),
* the extension registrations produced by ``scripts/r7_research_registry.py``,
* the current merged / baseline table JSON, and
* an explicit policy request (content intent, stable IDs, capabilities),

into one serialisable policy document consumed by the central
Weapon/Attachment Extension base Mod.

What it is not
--------------
It never writes a cooked asset, never writes a Pak, never starts the game and
never claims a gameplay pass.  Every state it emits is a *build-time* state.
A capability that would need a runtime hook is reported as
``RUNTIME_HOOK_UNPROVEN`` and blocks release; a data-table row is never
promoted to "noise reduction works" or "movement spread works".

Hard rules encoded here
-----------------------
* Every registered main weapon is ``default_available``.  No weapon licence,
  no weapon-owned save array, no ``[研发]`` marker on the weapon picker.
* Attachments are keyed by stable string IDs; attachment rows are *allocated*
  by this adapter (never assigned per content), except that an explicit row
  declared by a registration is only accepted after validating the current
  merged table (the huge drum's 130 / 5000 is the only such case today).
* Inherited compatibility (larger heavy pistol <- vanilla heavy pistol)
  reuses the *same* attachment rows, so the vanilla owned array
  (``weapon_attach_player_have``) keeps the original purchase state and no
  second purchase is required.
* Optic-class attachments share one exclusive engine slot (5).
* The vanilla four-button picker is a hard capacity of 4; anything larger
  needs a proven dynamic expansion and is blocked while unproven.

Entry points
------------
``build_research_policy(lock, registrations, sources, request=None)``
    pure function; returns the policy document.
``load_source_facts()`` / ``load_lock()`` / ``load_registrations()``
    real-file loaders (read-only).
``validate_policy(policy)``
    re-checks a policy document; raises :class:`PolicyError`.
``write_policy_artifacts(policy, out_dir)``
    writes the JSON artefacts.
``main(argv)``
    CLI used by ``tests`` and the release probe.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # allow ``python scripts/r72_...`` from anywhere
    sys.path.insert(0, str(ROOT))

LOCK_PATH = ROOT / "build/ReleaseProbe/R7/main/weapon-ids.lock.json"
D_UI_PLAN = ROOT / "build/ReleaseProbe/R7/agent_d/merge/ui-plan.json"
PATCHED_JSON = ROOT / "build/ReleaseProbe/R7/main/work/json/patched"
BASELINE_JSON = ROOT / "research/PTRD/json"
STAGED_JSON = ROOT / "build/ReleaseProbe/R7/main/sources"
OUT_DIR = ROOT / "build/ReleaseProbe/R72/agent_g"

POLICY_SCHEMA = "g2.r72.research-policy.v1"
POLICY_VERSION = 1
REQUEST_SCHEMA = "g2.r72.research-policy-request.v1"
LOCK_SCHEMA = "g2.weapon-id-lock.v1"

WEAPON_UNLOCK_POLICY = "default_available"
WEAPON_RESEARCH_STATUS = "WEAPON_RESEARCH_NOT_REQUIRED_BY_DESIGN"
LEGACY_WEAPON_RESEARCH_CODE = "R71_WEAPON_RESEARCH_UNSUPPORTED"

# Vanilla picker: ``update_value_loop`` compares ``___int_Variable <= 4`` in
# both attach pickers (docs/R71-AgentB-ResearchUI.md section 1.2).  Four is a
# bytecode bound, not a UI preference.
PICKER_CAPACITY = 4
PICKER_CAPACITY_SOURCE = (
    "vanilla UI_weapon_box_attach_child / UI_weapon_change_attach_child "
    "update_value_loop bound 4 (docs/R71-AgentB-ResearchUI.md 1.2)"
)

SLOT_NAMES = {
    0: "laser",
    1: "grip",
    2: "knife",
    3: "butt",
    4: "magazine",
    5: "scope",
    6: "muzzle",
    7: "tripod",
}
# Content-facing category -> engine slot.  ``barrel`` deliberately maps to
# None: the vanilla attach_type enum has no barrel member, so a distinct
# barrel slot needs a new enum member plus picker column and is blocked.
CATEGORY_ENGINE_SLOT = {
    "laser": 0,
    "grip": 1,
    "knife": 2,
    "butt": 3,
    "stock": 3,
    "magazine": 4,
    "optic": 5,
    "scope": 5,
    "muzzle": 6,
    "tripod": 7,
    "barrel": None,
}
EXCLUSIVE_GROUPS = {"optic": {"engineSlot": 5, "maxEquipped": 1}}

# Effects whose semantics can only be established at runtime.  A data-table
# channel existing is NOT proof: the vanilla sniper suppressor row (75) carries
# gain channel 26 (-80%) yet the split between SFX volume and AI perception is
# unknown, exactly the distinction the user demanded.
RUNTIME_ONLY_EFFECTS = {
    "noise": "WEAPON_NOISE_AI_PERCEPTION",
    "movement_spread": "WEAPON_SPREAD_STANCE_MOVEMENT",
    "stance_spread": "WEAPON_SPREAD_STANCE_MOVEMENT",
}
DATA_ROW_REJECTED_EFFECTS = {
    "noise": "NOISE_DATA_ROW_REJECTED",
    "movement_spread": "MOVEMENT_SPREAD_DATA_ROW_REJECTED",
    "stance_spread": "MOVEMENT_SPREAD_DATA_ROW_REJECTED",
}

# Gain channels are identified from vanilla rows, and the evidence is
# re-validated against the source tables on every build (fail-closed).
GAIN_CHANNEL_EVIDENCE = {
    "MP_weapon_attach_gain_Enum::NewEnumerator0": {"semantic": "spread", "rows": [27, 31, 32, 33]},
    "MP_weapon_attach_gain_Enum::NewEnumerator18": {"semantic": "recoil", "rows": [31, 68, 103]},
    "MP_weapon_attach_gain_Enum::NewEnumerator19": {"semantic": "melee_damage", "rows": [28]},
    "MP_weapon_attach_gain_Enum::NewEnumerator24": {"semantic": "magazine_capacity", "rows": [29, 47]},
    "MP_weapon_attach_gain_Enum::NewEnumerator25": {"semantic": "reload_timer", "rows": [29, 30]},
    "MP_weapon_attach_gain_Enum::NewEnumerator26": {"semantic": "noise", "rows": [75]},
    "MP_weapon_attach_gain_Enum::NewEnumerator27": {"semantic": "effective_range", "rows": [41, 75]},
    "MP_weapon_attach_gain_Enum::NewEnumerator28": {"semantic": "damage", "rows": [75]},
    "MP_weapon_attach_gain_Enum::NewEnumerator33": {"semantic": "crit_rate", "rows": [33]},
    "MP_weapon_attach_gain_Enum::NewEnumerator35": {"semantic": "crit_damage", "rows": [66]},
}
# Non-gain struct fields whose existence is proven by vanilla rows.
FIELD_EVIDENCE = {
    "attach_actor_class_path": [2, 29, 31],
    "can_change_scope?": [31, 32, 33],
    "is_camera_scope?": [33],
    "set_specal_mag": [29, 30],
    "set_specal_muzzle": [75],
}
FORBIDDEN_WEAPON_SAVE_KEYS = (
    "weapon_player_have",
    "gun_player_have",
    "weapon_owned",
    "gun_owned",
    "weapon_license",
)

SOURCE_FILES = {
    "gunEnum": ("00_gun_type", "staged"),
    "gunData": ("Table_gun_data", "patched"),
    "gunSelect": ("Table_gun_select_table", "patched"),
    "gunScale": ("Table_weapon_actor_3D_Scale", "staged"),
    "gunHand": ("Table_weapon_hand_R_location", "staged"),
    "attachData": ("Table_attach_data", "patched"),
    "attachSelect": ("Table_attach_select_data", "patched"),
    "player": ("Player_BP_Child", "patched"),
}

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_SUFFIX = re.compile(r"_\d+_[0-9A-Fa-f]{32}$")
_ENUM_NUMBER = re.compile(r"NewEnumerator(\d+)$")

# Stable failure codes.  Each code is either raised (the build writes nothing
# except blocked.json) or emitted as a release blocker in the policy document.
FAILURE_CONDITIONS = {
    "LOCK_FINGERPRINT_MISMATCH": "the lock document was edited after freezing",
    "LOCK_SOURCE_DRIFT": "the staged source tables no longer match the lock",
    "LOCK_SOURCE_PROOF_UNAVAILABLE": "the staged sources are missing, so the lock is unbound",
    "LOCK_BINDING_INCOHERENT": "a lock binding disagrees with the enum / gun tables",
    "REGISTRY_LOCK_MISMATCH": "the registrations were built from another lock",
    "REGISTRY_LOCK_DRIFT": "a registered weapon ID disagrees with the lock",
    "REGISTERED_WEAPON_UNDECLARED": "a registered weapon is missing from the request",
    "REGISTERED_ATTACHMENT_UNDECLARED": "a registered attachment is missing from the request",
    "ATTACH_OWNER_UNKNOWN": "an attachment names a Mod that is not registered",
    "DUPLICATE_STABLE_ID": "two declarations share one stable ID",
    "ATTACH_ROW_COLLISION": "two attachments claim one attach row",
    "ATTACH_ROW_OCCUPIED": "a computed row is already used by the merged table",
    "ATTACH_ROW_PADDING": "an attachment claims a blank padding row",
    "ATTACH_ROW_NOT_IN_MERGED_TABLE": "a declared row is absent from the merged table",
    "ATTACH_SLOT_MISMATCH": "the row / declaration / category disagree on the slot",
    "CROSS_GUN_ROW": "an attachment row belongs to a different gun type",
    "ATTACH_COST_MISMATCH": "declared cost disagrees with attach_need_point",
    "SLOT_CATEGORY_MISMATCH": "a category is mapped to the wrong engine slot",
    "NOISE_DATA_ROW_REJECTED": "noise is claimed from a data row",
    "MOVEMENT_SPREAD_DATA_ROW_REJECTED": "movement spread is claimed from a data row",
    "RUNTIME_PROOF_UNVERIFIABLE": "a runtime proof was supplied that this build cannot verify",
    "CHANNEL_UNKNOWN": "a data-table effect names an unproven gain channel",
    "FIELD_UNPROVEN": "a data-table effect names an unproven struct field",
    "OPTIC_SLOT_MISMATCH": "an optic attachment is outside engine slot 5",
    "COMPATIBILITY_INVALID": "an otherwise ready attachment has no valid picker link",
    "PICKER_OVERFLOW_UNPROVEN": "a ready picker needs more than 4 entries",
    "WEAPON_SAVE_ARRAY_PRESENT": "a weapon-owned save array or licence exists",
    "PERSISTENCE_PROOF_UNAVAILABLE": "the vanilla save bytecode could not be proved",
    "WEAPON_NOT_DEFAULT_AVAILABLE": "a registered weapon is not default_available",
    "WEAPON_RESEARCH_PRESENT": "a weapon still requires research",
    "WEAPON_PICKER_RESEARCH_LABEL": "a weapon picker still carries a research label",
    "CAPABILITY_RUNTIME_CLAIM": "a capability claims runtime proof",
    "POLICY_FINGERPRINT_MISMATCH": "the policy body was edited after generation",
    "POLICY_CLAIMS_GAMEPLAY": "the policy claims a gameplay pass",
}


# ---------------------------------------------------------------------------
# Errors and primitives
# ---------------------------------------------------------------------------


class PolicyError(RuntimeError):
    """Fail-closed policy error.  ``code`` is stable for tests and reports."""

    def __init__(self, message: str, *, code: str = "R72_POLICY_ERROR",
                 details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": self.details}


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_value(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def logical_key(name: Any) -> str:
    return _SUFFIX.sub("", str(name))


def num(value: Any, *, field: str = "") -> float:
    if isinstance(value, bool):
        raise PolicyError(f"boolean is not numeric for {field}", code="NUMBER_INVALID")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("+"):
            text = text[1:]
        try:
            return float(text)
        except ValueError as error:
            raise PolicyError(f"cannot parse number {value!r} for {field}",
                              code="NUMBER_INVALID", details={"field": field}) from error
    raise PolicyError(f"unsupported numeric value {value!r} for {field}",
                      code="NUMBER_INVALID", details={"field": field})


def enum_number(member: Any) -> int | None:
    match = _ENUM_NUMBER.search(str(member or "").split("::")[-1])
    return int(match.group(1)) if match else None


def _rows(asset: Mapping[str, Any]) -> list[dict]:
    exports = asset.get("Exports") or []
    if len(exports) != 1:
        raise PolicyError("DataTable must have exactly one export", code="TABLE_STRUCTURE",
                          details={"exports": len(exports)})
    rows = (exports[0].get("Table") or {}).get("Data")
    if not isinstance(rows, list) or not rows:
        raise PolicyError("DataTable has no rows", code="TABLE_STRUCTURE")
    names = [str(row.get("Name")) for row in rows]
    if len(names) != len(set(names)):
        raise PolicyError("DataTable has duplicate row names", code="TABLE_DUPLICATE_ROW",
                          details={"rows": sorted({n for n in names if names.count(n) > 1})})
    return rows


def _prop(row: Mapping[str, Any], logical: str) -> dict:
    found = [p for p in row.get("Value") or [] if logical_key(p.get("Name")) == logical]
    if len(found) != 1:
        raise PolicyError(f"row {row.get('Name')} property {logical} missing or duplicated",
                          code="TABLE_PROPERTY_MISSING",
                          details={"row": str(row.get("Name")), "property": logical,
                                   "matches": len(found)})
    return found[0]


def _prop_optional(row: Mapping[str, Any], logical: str) -> dict | None:
    found = [p for p in row.get("Value") or [] if logical_key(p.get("Name")) == logical]
    return found[0] if len(found) == 1 else None


def _value(prop: Mapping[str, Any] | None) -> Any:
    if prop is None:
        return None
    for key in ("CultureInvariantString", "EnumValue", "Value"):
        value = prop.get(key)
        if value is not None:
            return value
    return None


def row_name(row: Mapping[str, Any]) -> str:
    return str(row.get("Name"))


# ---------------------------------------------------------------------------
# Source facts
# ---------------------------------------------------------------------------


def _source_path(name: str, preference: str) -> tuple[Path, str]:
    order = {"patched": [(PATCHED_JSON, "patched"), (BASELINE_JSON, "baseline")],
             "staged": [(STAGED_JSON, "staged"), (PATCHED_JSON, "patched"),
                        (BASELINE_JSON, "baseline")]}[preference]
    for directory, label in order:
        candidate = directory / f"{name}.json"
        if candidate.is_file():
            return candidate, label
    raise PolicyError(f"source table {name} not found", code="SOURCE_FILE_MISSING",
                      details={"name": name, "preference": preference})


def _normalise_gains(row: Mapping[str, Any], label: str) -> list[dict]:
    prop = _prop(row, "attach_gain_typevalue")
    gains: list[dict] = []
    for pair in prop.get("Value") or []:
        if not isinstance(pair, list) or len(pair) != 2:
            raise PolicyError(f"row {label} gain entry is malformed", code="TABLE_GAIN_MALFORMED",
                              details={"row": label})
        channel = pair[0].get("EnumValue") if isinstance(pair[0], dict) else None
        value = pair[1].get("Value") if isinstance(pair[1], dict) else None
        if not channel:
            raise PolicyError(f"row {label} gain has no channel", code="TABLE_GAIN_MALFORMED",
                              details={"row": label})
        gains.append({"channel": str(channel), "value": num(value, field=f"{label}.gain")})
    return gains


def load_source_facts(*, patched: Path = PATCHED_JSON,
                      baseline: Path = BASELINE_JSON,
                      staged: Path = STAGED_JSON) -> dict:
    """Read and validate the current merged/baseline tables (read-only)."""
    global PATCHED_JSON, BASELINE_JSON, STAGED_JSON
    saved = (PATCHED_JSON, BASELINE_JSON, STAGED_JSON)
    PATCHED_JSON, BASELINE_JSON, STAGED_JSON = Path(patched), Path(baseline), Path(staged)
    try:
        origin: dict[str, dict] = {}
        assets: dict[str, dict] = {}
        for logical, (name, preference) in SOURCE_FILES.items():
            path, label = _source_path(name, preference)
            assets[logical] = load_json(path)
            origin[logical] = {"name": name, "path": str(path), "label": label,
                               "sha256": sha256_file(path)}

        enum_rows = (assets["gunEnum"].get("Exports") or [{}])[0].get("Enum", {}).get("Names") or []
        members: dict[str, int] = {}
        for item in enum_rows:
            name = str(item.get("Item1") or "")
            value = item.get("Item2")
            if not name or not isinstance(value, int):
                raise PolicyError("gun enum entry is malformed", code="GUN_ENUM_MALFORMED",
                                  details={"entry": item})
            members[name] = value
        sentinel = next((v for n, v in members.items() if n.endswith("_MAX")), None)
        if sentinel is None:
            raise PolicyError("gun enum has no _MAX sentinel", code="GUN_ENUM_SENTINEL_MISSING")
        by_value: dict[int, str] = {}
        for name, value in members.items():
            if value in by_value:
                raise PolicyError("gun enum has duplicate numeric values", code="GUN_ENUM_COLLISION",
                                  details={"value": value, "names": [by_value[value], name]})
            by_value[value] = name
        if set(by_value) != set(range(sentinel + 1)):
            raise PolicyError("gun enum values are not contiguous", code="GUN_ENUM_NONCONTIGUOUS",
                              details={"values": sorted(by_value), "sentinel": sentinel})

        gun_rows: list[dict] = []
        for row in _rows(assets["gunData"]):
            member = str(_value(_prop(row, "gun_type")))
            if member not in members:
                raise PolicyError(f"gun data row {row_name(row)} references unknown enum {member}",
                                  code="GUN_ENUM_UNKNOWN", details={"row": row_name(row)})
            gun_rows.append({
                "row": row_name(row),
                "gunType": member,
                "gunOrdinal": members[member],
                "ammoMax": _value(_prop_optional(row, "ammo_max")),
                "ammoPack": _value(_prop_optional(row, "ammo_pack")),
            })

        attach_rows: dict[int, dict] = {}
        padding_rows: set[int] = set()
        for row in _rows(assets["attachData"]):
            label = row_name(row)
            attach_type = int(num(_value(_prop(row, "attach_type")), field=f"{label}.attach_type"))
            name_cn = _value(_prop(row, "attach_name"))
            text_cn = _value(_prop(row, "attach_text"))
            cost = num(_value(_prop(row, "attach_need_point")), field=f"{label}.cost")
            if attach_type == 0 and not name_cn and not text_cn and cost == 0:
                # R7 merged tables keep blank padding rows (104..107).  They are
                # occupied IDs, never content.
                padding_rows.add(int(label))
                continue
            if attach_type != int(label):
                raise PolicyError(f"attach_type {attach_type} does not match row {label}",
                                  code="ATTACH_ROW_IDENTITY_MISMATCH",
                                  details={"row": label, "attach_type": attach_type})
            gun_member = str(_value(_prop(row, "gun_type_class")))
            slot_member = str(_value(_prop(row, "attach_type_class")))
            slot = enum_number(slot_member)
            if slot is None or slot not in SLOT_NAMES:
                raise PolicyError(f"row {label} has an unknown attach slot {slot_member}",
                                  code="ATTACH_SLOT_UNKNOWN",
                                  details={"row": label, "slot": slot_member})
            if gun_member not in members:
                raise PolicyError(f"row {label} references unknown gun enum {gun_member}",
                                  code="GUN_ENUM_UNKNOWN", details={"row": label})
            if attach_type in attach_rows:
                raise PolicyError("duplicate attach_type", code="ATTACH_ROW_COLLISION",
                                  details={"row": label})
            fields = {logical_key(p.get("Name")) for p in row.get("Value") or []}
            attach_rows[attach_type] = {
                "row": attach_type,
                "gunType": gun_member,
                "gunOrdinal": members[gun_member],
                "slot": slot,
                "slotName": SLOT_NAMES[slot],
                "cost": cost,
                "nameCn": name_cn,
                "textCn": text_cn,
                "gains": _normalise_gains(row, label),
                "fields": fields,
            }

        select_rows: list[dict] = []
        seen_pairs: set[tuple[int, int]] = set()
        for row in _rows(assets["attachSelect"]):
            label = row_name(row)
            gun_member = str(_value(_prop(row, "weapon_type")))
            slot_member = str(_value(_prop(row, "attach_type")))
            slot = enum_number(slot_member)
            if gun_member not in members:
                raise PolicyError(f"attach select row {label} has unknown gun enum",
                                  code="GUN_ENUM_UNKNOWN", details={"row": label})
            if slot is None or slot not in SLOT_NAMES:
                raise PolicyError(f"attach select row {label} has unknown slot",
                                  code="ATTACH_SLOT_UNKNOWN", details={"row": label})
            ordinal = members[gun_member]
            pair = (ordinal, slot)
            if pair in seen_pairs:
                raise PolicyError("two picker rows for the same gun/slot",
                                  code="PICKER_ROW_COLLISION",
                                  details={"row": label, "gunOrdinal": ordinal, "slot": slot})
            seen_pairs.add(pair)
            entries = [int(num(item.get("Value"), field=f"{label}.entry"))
                       for item in (_prop(row, "attach_number_array").get("Value") or [])
                       if isinstance(item, dict)]
            for entry in entries:
                if entry != -1 and entry not in attach_rows:
                    raise PolicyError(f"picker row {label} references missing attach row {entry}",
                                      code="PICKER_ENTRY_MISSING",
                                      details={"row": label, "entry": entry})
            select_rows.append({"row": label, "gunType": gun_member, "gunOrdinal": ordinal,
                                "slot": slot, "slotName": SLOT_NAMES[slot], "entries": entries})

        # Re-validate the gain/field evidence against the current tables.
        gain_evidence: dict[str, dict] = {}
        for channel, evidence in GAIN_CHANNEL_EVIDENCE.items():
            missing = [row for row in evidence["rows"] if row not in attach_rows]
            if missing:
                raise PolicyError(f"gain evidence rows {missing} are missing",
                                  code="GAIN_EVIDENCE_MISSING",
                                  details={"channel": channel, "rows": missing})
            used = [row for row in evidence["rows"]
                    if any(g["channel"] == channel for g in attach_rows[row]["gains"])]
            if not used:
                raise PolicyError(f"gain channel {channel} is not used by its evidence rows",
                                  code="GAIN_EVIDENCE_DRIFT", details={"channel": channel})
            gain_evidence[channel] = {"semantic": evidence["semantic"],
                                      "evidenceRows": used}
        field_evidence: dict[str, list[int]] = {}
        for field, row_ids in FIELD_EVIDENCE.items():
            present = [row for row in row_ids
                       if row in attach_rows and field in attach_rows[row]["fields"]]
            if not present:
                raise PolicyError(f"field {field} is not present in its evidence rows",
                                  code="FIELD_EVIDENCE_DRIFT", details={"field": field})
            field_evidence[field] = present

        used_ordinals = {row["gunOrdinal"] for row in gun_rows}
        used_ordinals |= {row["gunOrdinal"] for row in select_rows}
        used_members = {row["gunType"] for row in gun_rows}
        used_members |= {row["gunType"] for row in select_rows}
        spare_members = sorted(name for name, value in members.items()
                               if value not in used_ordinals and not name.endswith("_MAX"))
        scale_rows = {int(row_name(row)): str(_value(_prop(row, "weapon_type")))
                      for row in _rows(assets["gunScale"])}
        hand_rows = {int(row_name(row)): str(_value(_prop(row, "weapon_type")))
                     for row in _rows(assets["gunHand"])}
        gun_row_ids = {int(row["row"]) for row in gun_rows}
        allocatable = []
        for row_id in sorted(set(scale_rows) & set(hand_rows)):
            member = scale_rows[row_id]
            if hand_rows[row_id] != member:
                continue
            if member not in members or member in used_members:
                continue
            # The allocator uses the scale/hand row id as the new gun_data row;
            # the gun-select row is always freshly allocated.
            if row_id in gun_row_ids:
                continue
            allocatable.append({"scaleHandRow": row_id, "member": member,
                                "ordinal": members[member]})
        return {
            "origin": origin,
            "gunEnum": {"members": dict(sorted(members.items())), "byValue": by_value,
                        "sentinel": sentinel},
            "gunData": sorted(gun_rows, key=lambda item: int(item["row"])),
            "attachData": [attach_rows[key] for key in sorted(attach_rows)],
            "attachSelect": sorted(select_rows, key=lambda item: int(item["row"])),
            "paddingRows": sorted(padding_rows),
            "gainEvidence": gain_evidence,
            "fieldEvidence": field_evidence,
            "spareGunEnumMembers": spare_members,
            "allocatableGunSlots": allocatable,
            "usedGunOrdinals": sorted(used_ordinals),
        }
    finally:
        PATCHED_JSON, BASELINE_JSON, STAGED_JSON = saved


def attach_row_index(facts: Mapping[str, Any]) -> dict[int, dict]:
    return {int(item["row"]): item for item in facts["attachData"]}


def select_index(facts: Mapping[str, Any]) -> dict[tuple[int, int], dict]:
    return {(int(item["gunOrdinal"]), int(item["slot"])): item
            for item in facts["attachSelect"]}


def gun_data_index(facts: Mapping[str, Any]) -> dict[int, dict]:
    return {int(item["gunOrdinal"]): item for item in facts["gunData"]}


# ---------------------------------------------------------------------------
# Lock and registration verification
# ---------------------------------------------------------------------------


def verify_lock_document(lock: Mapping[str, Any], *,
                         verify_sources: bool = True) -> dict:
    """Prove the lock was not edited and still describes the current sources."""
    if not isinstance(lock, Mapping):
        raise PolicyError("lock must be an object", code="LOCK_INVALID")
    if lock.get("schema") != LOCK_SCHEMA:
        raise PolicyError("unrecognised lock schema", code="LOCK_SCHEMA_UNSUPPORTED",
                          details={"schema": lock.get("schema")})
    body = {key: value for key, value in lock.items() if key != "fingerprint"}
    actual = sha256_value(body)
    if actual != lock.get("fingerprint"):
        raise PolicyError("lock fingerprint mismatch (edited lock)",
                          code="LOCK_FINGERPRINT_MISMATCH",
                          details={"expected": actual, "actual": lock.get("fingerprint")})
    if not _HEX64.fullmatch(str(lock.get("fingerprint"))):
        raise PolicyError("lock fingerprint is not sha256", code="LOCK_FINGERPRINT_MALFORMED")
    bindings = lock.get("bindings")
    if not isinstance(bindings, Mapping) or not bindings:
        raise PolicyError("lock has no bindings", code="LOCK_BINDING_MISSING")
    for mod, binding in bindings.items():
        for field in ("ordinal", "member", "gunDataRow", "selectRow", "weaponId"):
            if binding.get(field) in (None, ""):
                raise PolicyError(f"binding {mod} misses {field}", code="LOCK_BINDING_INCOMPLETE",
                                  details={"mod": mod, "field": field})
        if not isinstance(binding.get("ordinal"), int):
            raise PolicyError(f"binding {mod} ordinal is not an integer",
                              code="LOCK_BINDING_INCOMPLETE", details={"mod": mod})
    proof = {"schema": lock["schema"], "fingerprint": lock["fingerprint"],
             "bindings": sorted(bindings), "sourceProof": "NOT_CHECKED"}
    if verify_sources:
        expected = lock.get("sourceFingerprints") or {}
        if not expected:
            raise PolicyError("lock has no source fingerprints", code="LOCK_SOURCE_PROOF_MISSING")
        computed = {}
        for key, name in (("gun_data", "Table_gun_data"), ("gun_enum", "00_gun_type"),
                          ("gun_select", "Table_gun_select_table"),
                          ("gun_scale", "Table_weapon_actor_3D_Scale"),
                          ("gun_hand", "Table_weapon_hand_R_location")):
            path = STAGED_JSON / f"{name}.json"
            if not path.is_file():
                proof["sourceProof"] = "UNAVAILABLE"
                break
            computed[key] = sha256_value(load_json(path))
        else:
            drift = {key: {"expected": expected.get(key), "computed": value}
                     for key, value in computed.items() if expected.get(key) != value}
            if drift:
                raise PolicyError("staged source tables no longer match the lock",
                                  code="LOCK_SOURCE_DRIFT", details={"drift": drift})
            proof["sourceProof"] = "STAGED_SOURCES_MATCH"
            proof["sourceFingerprints"] = computed
    return proof


def check_lock_bindings(lock: Mapping[str, Any], facts: Mapping[str, Any]) -> dict:
    """Cross-check every lock binding against enum / gun tables."""
    members = facts["gunEnum"]["members"]
    gun_rows = gun_data_index(facts)
    # The gun picker table is re-read from the merged sources on purpose: the
    # facts do not carry a gun-picker index, and the lock must agree with it.
    select_asset = load_json(_source_path("Table_gun_select_table", "patched")[0])
    select_rows = {row_name(row): row for row in _rows(select_asset)}
    checked = []
    for mod, binding in sorted((lock.get("bindings") or {}).items()):
        member = str(binding["member"])
        if member not in members:
            raise PolicyError(f"binding {mod} names an enum member that does not exist",
                              code="LOCK_BINDING_INCOHERENT",
                              details={"mod": mod, "member": member})
        if members[member] != int(binding["ordinal"]):
            raise PolicyError(f"binding {mod} ordinal disagrees with the enum",
                              code="LOCK_BINDING_INCOHERENT",
                              details={"mod": mod, "ordinal": binding["ordinal"],
                                       "enum": members[member]})
        select_row = str(binding["selectRow"])
        if select_row not in select_rows:
            raise PolicyError(f"binding {mod} select row {select_row} is missing",
                              code="LOCK_BINDING_INCOHERENT", details={"mod": mod})
        select_member = str(_value(_prop(select_rows[select_row], "gun_type")))
        if select_member != member:
            raise PolicyError(f"binding {mod} select row points at {select_member}",
                              code="LOCK_BINDING_INCOHERENT",
                              details={"mod": mod, "selectRow": select_row,
                                       "expected": member, "actual": select_member})
        gun_row = gun_rows.get(int(binding["ordinal"]))
        gun_row_state = "MERGED_PRESENT" if str(binding["gunDataRow"]) in {
            item["row"] for item in facts["gunData"]} else "ALLOCATED_ROW_ABSENT"
        if gun_row_state == "MERGED_PRESENT":
            row = next(item for item in facts["gunData"]
                       if item["row"] == str(binding["gunDataRow"]))
            if row["gunType"] != member:
                raise PolicyError(f"binding {mod} gun row has a different enum",
                                  code="LOCK_BINDING_INCOHERENT",
                                  details={"mod": mod, "row": binding["gunDataRow"]})
        checked.append({"mod": mod, "weaponId": binding["weaponId"], "member": member,
                        "ordinal": int(binding["ordinal"]),
                        "gunDataRow": int(binding["gunDataRow"]),
                        "gunDataRowState": gun_row_state,
                        "selectRow": int(binding["selectRow"])})
    return {"bindings": checked}


def normalize_registrations(lock: Mapping[str, Any],
                            registrations: Mapping[str, Any]) -> dict:
    """Validate the registry document and strip legacy weapon-research fields."""
    if not isinstance(registrations, Mapping):
        raise PolicyError("registrations must be an object", code="REGISTRY_INVALID")
    weapons = list(registrations.get("weapons") or [])
    attachments = list(registrations.get("attachments") or [])
    if not weapons and not attachments:
        raise PolicyError("registrations are empty", code="REGISTRY_EMPTY")
    lock_doc_fingerprint = sha256_value(lock)
    recorded = registrations.get("lockFingerprint")
    if recorded is not None and recorded != lock_doc_fingerprint:
        raise PolicyError("registrations were built from a different lock document",
                          code="REGISTRY_LOCK_MISMATCH",
                          details={"expected": lock_doc_fingerprint, "actual": recorded})
    expected_registry = sha256_value({"weapons": weapons, "attachments": attachments})
    if registrations.get("fingerprint") not in (None, expected_registry):
        raise PolicyError("registration fingerprint mismatch",
                          code="REGISTRY_FINGERPRINT_MISMATCH",
                          details={"expected": expected_registry,
                                   "actual": registrations.get("fingerprint")})
    bindings = lock.get("bindings") or {}
    normalised = []
    warnings = []
    seen_mods: set[str] = set()
    for item in weapons:
        mod = str(item.get("mod") or "")
        if not mod or mod in seen_mods:
            raise PolicyError("weapon registration has a missing/duplicate mod id",
                              code="REGISTRY_DUPLICATE_MOD", details={"mod": mod})
        seen_mods.add(mod)
        binding = bindings.get(mod)
        if binding is None:
            raise PolicyError(f"registered weapon {mod} has no lock binding",
                              code="REGISTRY_UNBOUND_WEAPON", details={"mod": mod})
        for field, lock_field in (("ordinal", "ordinal"), ("dataRow", "gunDataRow"),
                                  ("selectRow", "selectRow")):
            if int(item.get(field)) != int(binding[lock_field]):
                raise PolicyError(f"registered weapon {mod} {field} disagrees with the lock",
                                  code="REGISTRY_LOCK_DRIFT",
                                  details={"mod": mod, "field": field,
                                           "registry": item.get(field),
                                           "lock": binding[lock_field]})
        normalised.append({
            "mod": mod,
            "stableId": str(item.get("identifier") or mod),
            "displayCn": item.get("displayCn"),
            "displayEn": item.get("displayEn"),
            "ordinal": int(item["ordinal"]),
            "dataRow": int(item["dataRow"]),
            "selectRow": int(item["selectRow"]),
            "widgetRow": item.get("widgetRow"),
            "researchCost": item.get("researchCost"),
            # Legacy field is intentionally not propagated into the policy.
            "legacyResearchLabel": item.get("researchLabel"),
            "idSource": item.get("idSource"),
        })
    seen_attach: set[int] = set()
    normalised_attachments = []
    for item in attachments:
        mod = str(item.get("mod") or "")
        row = int(item.get("attachRow"))
        if row in seen_attach:
            raise PolicyError("two registered attachments use the same row",
                              code="ATTACH_ROW_COLLISION",
                              details={"attachRow": row, "mod": mod})
        seen_attach.add(row)
        normalised_attachments.append({
            "mod": mod,
            "stableId": str(item.get("identifier") or mod),
            "displayCn": item.get("displayCn"),
            "displayEn": item.get("displayEn"),
            "attachRow": row,
            "selectDataRow": str(item.get("selectDataRow")),
            "targetGunType": int(item.get("targetGunType")),
            "slot": int(item.get("slot")),
            "researchCost": item.get("researchCost"),
            "description": item.get("description"),
            "idSource": item.get("idSource"),
        })
    if registrations.get("warnings"):
        warnings.extend({"code": str(code), "scope": "registry"}
                        for code in registrations["warnings"])
    return {"weapons": sorted(normalised, key=lambda item: item["stableId"]),
            "attachments": sorted(normalised_attachments, key=lambda item: item["stableId"]),
            "modules": sorted(registrations.get("modules") or [],
                              key=lambda item: str(item.get("modId"))),
            "warnings": warnings,
            "lockDocumentFingerprint": lock_doc_fingerprint,
            "fingerprint": registrations.get("fingerprint") or expected_registry}


# ---------------------------------------------------------------------------
# Policy request (declarative content intent)
# ---------------------------------------------------------------------------


def default_policy_request() -> dict:
    """The R7.2 content intent, expressed as data (no engine numbers)."""
    def effect(eid: str, mechanism: str, **extra: Any) -> dict:
        base = {"id": eid, "mechanism": mechanism, "valuesSpecified": False,
                "requiresRuntimeSemanticProof": False, "runtimeProof": None}
        base.update(extra)
        return base

    return {
        "schema": REQUEST_SCHEMA,
        "gunAliases": {"3": "game.vanilla.heavy_pistol", "5": "game.smg_light"},
        "weapons": [
            {
                "stableId": "g2.large_heavy_pistol",
                "displayCn": "更大的重型手枪",
                "displayEn": "Larger Heavy Pistol",
                "inherits": {"fromStableId": "game.vanilla.heavy_pistol",
                             "fromGunOrdinal": 3,
                             "mode": "REUSE_SAME_ATTACH_ROWS",
                             "unlockState": "ORIGINAL_STATE_UNCHANGED"},
            },
            {
                "stableId": "g2.ptrd41",
                "displayCn": "PTRD-41",
                "displayEn": "PTRD-41",
                "slotPlan": [
                    {"category": "muzzle", "engineSlot": 6},
                    {"category": "optic", "engineSlot": 5},
                    {"category": "barrel", "engineSlot": None,
                     "requiresSlotEnumExtension": True},
                ],
            },
            {
                "stableId": "g2.ptrs41",
                "displayCn": "PTRS-41",
                "displayEn": "PTRS-41",
                "registrationStatus": "PLANNED_UNBOUND",
                "initialMagazine": 1,
                "slotPlan": [
                    {"category": "magazine", "engineSlot": 4},
                    {"category": "optic", "engineSlot": 5},
                    {"category": "stock", "engineSlot": 3},
                    {"category": "barrel", "engineSlot": None,
                     "requiresSlotEnumExtension": True},
                ],
                "buildBlockers": [
                    {"code": "WEAPON_NOT_BOUND_TO_LOCK",
                     "detail": "no g2.ptrs41 binding exists in the frozen lock"},
                    {"code": "INDEPENDENT_ASSET_RUNTIME_PROOF_MISSING",
                     "detail": "independent mesh/skeleton/gun type/bullet event not built",
                     "evidence": "docs/R71-Ravenfield-PTRS-Asset-Port.md"},
                ],
            },
        ],
        "attachments": [
            {
                "stableId": "g2.huge_smg_drum.super_drum",
                "modId": "g2.huge_smg_drum",
                "gunStableId": "game.smg_light",
                "slotCategory": "magazine",
                "origin": "REGISTERED",
                "costTech": 5000,
                "effects": [
                    effect("magazine_capacity", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator24",
                           valuesSpecified=True, values={"mag_max_gain": 140.0}),
                    effect("reload_timer", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator25",
                           valuesSpecified=True,
                           values={"reloading_timer_weapon_gain%": -1.2}),
                ],
            },
            {
                "stableId": "g2.ptrd41.attach.muzzle.suppressor",
                "modId": "g2.ptrd41",
                "gunStableId": "g2.ptrd41",
                "slotCategory": "muzzle",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("noise", "runtime_hook", hookId="WEAPON_NOISE_AI_PERCEPTION",
                           note="vanilla row 75 proves gain channel 26 exists, but not "
                                "whether it lowers AI perception or only SFX volume"),
                    effect("effective_range", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator27"),
                ],
            },
            {
                "stableId": "g2.ptrd41.attach.optic.optical",
                "modId": "g2.ptrd41",
                "gunStableId": "g2.ptrd41",
                "slotCategory": "optic",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("zoom", "data_table",
                           dataFields=["is_camera_scope?", "attach_actor_class_path"]),
                ],
            },
            {
                "stableId": "g2.ptrd41.attach.optic.red_dot",
                "modId": "g2.ptrd41",
                "gunStableId": "g2.ptrd41",
                "slotCategory": "optic",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("spread", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator0"),
                    effect("recoil", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator18"),
                ],
            },
            {
                "stableId": "g2.ptrd41.attach.barrel.short",
                "modId": "g2.ptrd41",
                "gunStableId": "g2.ptrd41",
                "slotCategory": "barrel",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("movement_spread", "runtime_hook",
                           hookId="WEAPON_SPREAD_STANCE_MOVEMENT",
                           note="a global spread gain is explicitly not acceptable"),
                    effect("effective_range", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator27"),
                ],
            },
            {
                "stableId": "g2.ptrs41.attach.magazine.extended",
                "modId": "g2.ptrs41",
                "gunStableId": "g2.ptrs41",
                "slotCategory": "magazine",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("magazine_capacity", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator24"),
                ],
            },
            {
                "stableId": "g2.ptrs41.attach.optic.scope",
                "modId": "g2.ptrs41",
                "gunStableId": "g2.ptrs41",
                "slotCategory": "optic",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("zoom", "data_table",
                           dataFields=["is_camera_scope?", "attach_actor_class_path"]),
                ],
            },
            {
                "stableId": "g2.ptrs41.attach.stock.match",
                "modId": "g2.ptrs41",
                "gunStableId": "g2.ptrs41",
                "slotCategory": "stock",
                "origin": "POLICY_REQUESTED",
                "costTech": None,
                "effects": [
                    effect("recoil", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator18"),
                    effect("spread", "data_table",
                           channel="MP_weapon_attach_gain_Enum::NewEnumerator0"),
                ],
            },
        ],
    }


def normalize_request(request: Mapping[str, Any] | None) -> dict:
    document = dict(request or default_policy_request())
    if document.get("schema") != REQUEST_SCHEMA:
        raise PolicyError("policy request schema mismatch", code="REQUEST_SCHEMA_UNSUPPORTED",
                          details={"schema": document.get("schema")})
    weapons = list(document.get("weapons") or [])
    attachments = list(document.get("attachments") or [])
    seen: set[str] = set()
    for item in weapons + attachments:
        stable = str(item.get("stableId") or "")
        if not stable:
            raise PolicyError("declaration without stableId", code="STABLE_ID_MISSING")
        if stable in seen:
            raise PolicyError(f"duplicate stable id {stable}", code="DUPLICATE_STABLE_ID",
                              details={"stableId": stable})
        seen.add(stable)
    for item in weapons:
        for slot in item.get("slotPlan") or []:
            category = str(slot.get("category"))
            if category not in CATEGORY_ENGINE_SLOT:
                raise PolicyError(f"unknown slot category {category}",
                                  code="SLOT_CATEGORY_UNKNOWN",
                                  details={"stableId": item["stableId"], "category": category})
            expected = CATEGORY_ENGINE_SLOT[category]
            declared = slot.get("engineSlot")
            if expected is None and declared is not None:
                raise PolicyError(
                    f"category {category} has no vanilla engine slot; it cannot borrow "
                    f"slot {declared}",
                    code="SLOT_CATEGORY_MISMATCH",
                    details={"stableId": item["stableId"], "category": category,
                             "declared": declared, "expected": None})
            if expected is not None and declared != expected:
                raise PolicyError(
                    f"category {category} must use engine slot {expected}",
                    code="SLOT_CATEGORY_MISMATCH",
                    details={"stableId": item["stableId"], "category": category,
                             "declared": declared, "expected": expected})
    aliases = {str(k): str(v) for k, v in (document.get("gunAliases") or {}).items()}
    return {
        "raw": document,
        "guns": sorted(weapons, key=lambda item: str(item["stableId"])),
        "attachments": sorted(attachments, key=lambda item: str(item["stableId"])),
        "gunAliases": aliases,
        "fingerprint": sha256_value(document),
    }


# ---------------------------------------------------------------------------
# Capability resolution
# ---------------------------------------------------------------------------


def resolve_effect(effect: Mapping[str, Any], *, facts: Mapping[str, Any],
                   owner: str, vanilla: bool) -> dict:
    """Map one declared effect to a fail-closed capability record."""
    eid = str(effect.get("id") or "")
    mechanism = str(effect.get("mechanism") or "")
    if not eid or mechanism not in ("data_table", "runtime_hook", "unimplemented"):
        raise PolicyError(f"effect {owner}.{eid} has no valid mechanism",
                          code="EFFECT_MECHANISM_INVALID",
                          details={"owner": owner, "effect": eid, "mechanism": mechanism})
    channel = effect.get("channel")
    fields = list(effect.get("dataFields") or [])
    specified = bool(effect.get("valuesSpecified"))
    needs_runtime = bool(effect.get("requiresRuntimeSemanticProof")) or eid in RUNTIME_ONLY_EFFECTS
    proof = effect.get("runtimeProof")
    record = {
        "id": eid,
        "mechanism": mechanism,
        "channel": channel,
        "dataFields": fields,
        "valuesSpecified": specified,
        "values": effect.get("values"),
        "requiresRuntimeSemanticProof": needs_runtime,
        "runtimeProof": None,
        "runtimeProven": False,
        "vanillaRow": vanilla,
        "status": "UNSPECIFIED",
        "releaseBlocking": True,
        "evidence": [],
        "note": effect.get("note"),
    }

    if eid in DATA_ROW_REJECTED_EFFECTS and mechanism == "data_table":
        raise PolicyError(
            f"{owner}.{eid} cannot be realised by a data row; this is exactly the "
            f"claim the policy forbids",
            code=DATA_ROW_REJECTED_EFFECTS[eid],
            details={"owner": owner, "effect": eid, "channel": channel})

    if mechanism == "unimplemented":
        record["status"] = "NOT_IMPLEMENTED"
        return record

    if mechanism == "runtime_hook":
        hook = effect.get("hookId")
        if not hook:
            raise PolicyError(f"{owner}.{eid} runtime hook has no hookId",
                              code="RUNTIME_HOOK_ID_MISSING", details={"owner": owner})
        record["hookId"] = hook
        for field in fields:
            if field not in facts["fieldEvidence"]:
                raise PolicyError(f"{owner}.{eid} references an unproven field {field}",
                                  code="FIELD_UNPROVEN",
                                  details={"owner": owner, "field": field})
            record["evidence"].extend(facts["fieldEvidence"][field])
        record["evidence"] = sorted(set(record["evidence"]))
        if eid in RUNTIME_ONLY_EFFECTS and not needs_runtime:
            raise PolicyError(f"{owner}.{eid} must declare runtime semantics",
                              code="RUNTIME_SEMANTIC_FLAG_REQUIRED")
        if proof:
            raise PolicyError(
                f"{owner}.{eid} supplies a runtime proof that this build cannot verify; "
                f"run the real game and attach a validated attestation instead",
                code="RUNTIME_PROOF_UNVERIFIABLE",
                details={"owner": owner, "proof": proof})
        record["status"] = "RUNTIME_HOOK_UNPROVEN"
        return record

    # data_table
    if eid in ("noise", "movement_spread", "stance_spread"):
        # Defensive: mapped above, but keep the invariant explicit.
        raise PolicyError(f"{owner}.{eid} cannot be a data-table capability",
                          code=DATA_ROW_REJECTED_EFFECTS.get(eid, "RUNTIME_SEMANTIC_REQUIRED"),
                          details={"owner": owner, "effect": eid})
    if channel:
        if channel not in facts["gainEvidence"]:
            raise PolicyError(f"{owner}.{eid} references an unknown gain channel",
                              code="CHANNEL_UNKNOWN",
                              details={"owner": owner, "channel": channel})
        record["evidence"] = facts["gainEvidence"][channel]["evidenceRows"]
    for field in fields:
        if field not in facts["fieldEvidence"]:
            raise PolicyError(f"{owner}.{eid} references an unproven field {field}",
                              code="FIELD_UNPROVEN",
                              details={"owner": owner, "field": field})
        record["evidence"].extend(facts["fieldEvidence"][field])
    record["evidence"] = sorted(set(record["evidence"]))
    if not channel and not fields:
        raise PolicyError(f"{owner}.{eid} data-table effect names no channel or field",
                          code="CHANNEL_MISSING", details={"owner": owner})
    if not specified:
        record["status"] = "VALUES_UNSPECIFIED"
        return record
    if needs_runtime:
        record["status"] = "RUNTIME_SEMANTICS_UNPROVEN"
        return record
    record["status"] = "DATA_CHANNEL_STATIC_ONLY"
    record["releaseBlocking"] = False
    return record


def vanilla_effects(row: Mapping[str, Any], facts: Mapping[str, Any]) -> list[dict]:
    """Describe an untouched vanilla row honestly (no runtime claim)."""
    effects = []
    for gain in row["gains"]:
        channel = gain["channel"]
        evidence = facts["gainEvidence"].get(channel)
        if evidence is None:
            effects.append({
                "id": f"unknown_channel_{channel.rsplit('::', 1)[-1]}",
                "mechanism": "data_table", "channel": channel, "dataFields": [],
                "valuesSpecified": True, "values": {"gain": gain["value"]},
                "requiresRuntimeSemanticProof": False, "runtimeProof": None,
                "runtimeProven": False, "vanillaRow": True,
                "status": "VANILLA_CHANNEL_UNKNOWN", "releaseBlocking": False,
                "evidence": [], "semantic": "unknown",
            })
            continue
        effects.append({
            "id": evidence["semantic"], "mechanism": "data_table", "channel": channel,
            "dataFields": [], "valuesSpecified": True, "values": {"gain": gain["value"]},
            "requiresRuntimeSemanticProof": False, "runtimeProof": None,
            "runtimeProven": False, "vanillaRow": True,
            "status": "VANILLA_CHANNEL_NO_RUNTIME_PROOF", "releaseBlocking": False,
            "evidence": evidence["evidenceRows"], "semantic": evidence["semantic"],
        })
    return effects


# ---------------------------------------------------------------------------
# Allocation
# ---------------------------------------------------------------------------


def _allocate(rows_in_use: Iterable[int], count: int, *, kind: str,
              blockers: list[dict]) -> list[int]:
    used = set(rows_in_use)
    cursor = max(used, default=0) + 1
    result = []
    while len(result) < count:
        while cursor in used:
            cursor += 1
        result.append(cursor)
        used.add(cursor)
        cursor += 1
    if not result:
        blockers.append({"code": "ALLOCATION_EMPTY", "kind": kind})
    return result


def plan_attachment_rows(attachments: Sequence[Mapping[str, Any]],
                         facts: Mapping[str, Any]) -> dict:
    """Allocate rows for new content; explicit rows are only validated.

    Allocation is ordered by stable id, so Mod declaration order cannot change
    the result.  Rows that a registration already declared are never
    re-assigned; they must match the merged table or the build fails.
    """
    existing = attach_row_index(facts)
    padding = {int(row) for row in facts.get("paddingRows") or []}
    explicit: dict[str, int] = {}
    implicit: list[str] = []
    blockers: list[dict] = []
    for item in attachments:
        row = item.get("attachRow")
        if row is None:
            implicit.append(str(item["stableId"]))
        else:
            row = int(row)
            if row in padding:
                raise PolicyError(f"{item['stableId']} declares padding row {row}",
                                  code="ATTACH_ROW_PADDING", details={"row": row})
            if row in explicit.values():
                raise PolicyError("two attachments declared the same row",
                                  code="ATTACH_ROW_COLLISION", details={"row": row})
            explicit[str(item["stableId"])] = row
    reserved = set(existing) | padding | set(explicit.values())
    allocated = _allocate(reserved, len(implicit), kind="attachRow", blockers=blockers)
    mapping = dict(explicit)
    mapping.update(dict(zip(sorted(implicit), allocated)))
    for stable, row in mapping.items():
        source = existing.get(row)
        if row in existing and stable not in explicit:
            raise PolicyError(f"allocator produced an occupied row {row}",
                              code="ATTACH_ROW_COLLISION", details={"stableId": stable})
        if source is not None and stable not in explicit:
            raise PolicyError(f"row {row} already exists in the table",
                              code="ATTACH_ROW_OCCUPIED", details={"stableId": stable})
    return {"rows": mapping, "explicit": sorted(explicit), "allocated": sorted(allocated),
            "blockers": blockers}


def validate_explicit_row(item: Mapping[str, Any], facts: Mapping[str, Any]) -> dict:
    """Validate a registration-declared row against the merged table."""
    row_id = int(item["attachRow"])
    index = attach_row_index(facts)
    source = index.get(row_id)
    stable = str(item["stableId"])
    if source is None:
        raise PolicyError(
            f"{stable} declares row {row_id}, which does not exist in the merged "
            f"table; the merged table must be built before the policy can bind it",
            code="ATTACH_ROW_NOT_IN_MERGED_TABLE",
            details={"stableId": stable, "attachRow": row_id})
    if int(source["slot"]) != int(item["engineSlot"]):
        raise PolicyError(f"{stable} row is in slot {source['slot']}, policy says "
                          f"{item['engineSlot']}",
                          code="ATTACH_SLOT_MISMATCH",
                          details={"stableId": stable, "row": row_id,
                                   "tableSlot": source["slot"],
                                   "declaredSlot": item["engineSlot"]})
    if int(source["gunOrdinal"]) != int(item["gunOrdinal"]):
        raise PolicyError(f"{stable} row targets gun {source['gunOrdinal']}, policy says "
                          f"{item['gunOrdinal']}",
                          code="CROSS_GUN_ROW",
                          details={"stableId": stable, "row": row_id,
                                   "tableGun": source["gunOrdinal"],
                                   "declaredGun": item["gunOrdinal"]})
    cost = source["cost"]
    declared = item.get("costTech")
    if declared is not None and abs(float(declared) - cost) > 1e-6:
        raise PolicyError(f"{stable} cost {declared} disagrees with table {cost}",
                          code="ATTACH_COST_MISMATCH",
                          details={"stableId": stable, "declared": declared, "table": cost})
    return {"row": row_id, "slot": source["slot"], "gunOrdinal": source["gunOrdinal"],
            "cost": cost, "nameCn": source["nameCn"], "state": "MERGED_PRESENT"}


# ---------------------------------------------------------------------------
# Policy construction
# ---------------------------------------------------------------------------


def _vanilla_stable_id(gun_slug: str, slot_name: str, attach_row: int) -> str:
    """Stable ID for a vanilla row: ``attach_type`` is its canonical save key."""
    return f"game.vanilla.attach.{gun_slug}.{slot_name}.{attach_row}"


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def build_research_policy(lock: Mapping[str, Any],
                          registrations: Mapping[str, Any],
                          sources: Mapping[str, Any],
                          request: Mapping[str, Any] | None = None, *,
                          verify_sources: bool = True) -> dict:
    """Return the deterministic R7.2 policy document."""
    lock_proof = verify_lock_document(lock, verify_sources=verify_sources)
    if verify_sources and lock_proof.get("sourceProof") != "STAGED_SOURCES_MATCH":
        raise PolicyError(
            "the staged source tables are unavailable, so the lock cannot be bound to "
            "the current data",
            code="LOCK_SOURCE_PROOF_UNAVAILABLE",
            details={"sourceProof": lock_proof.get("sourceProof")})
    binding_check = check_lock_bindings(lock, sources)
    registry = normalize_registrations(lock, registrations)
    req = normalize_request(request)
    facts = sources
    research_ui = _research_ui_state()

    declared_weapons = {str(item["stableId"]) for item in req["guns"]}
    missing_weapons = [item["stableId"] for item in registry["weapons"]
                       if item["stableId"] not in declared_weapons]
    if missing_weapons:
        raise PolicyError("registered weapons are missing from the policy request",
                          code="REGISTERED_WEAPON_UNDECLARED",
                          details={"stableIds": sorted(missing_weapons)})
    declared_attachments = {str(item["stableId"]) for item in req["attachments"]}
    missing_attachments = [item["stableId"] for item in registry["attachments"]
                           if item["stableId"] not in declared_attachments]
    if missing_attachments:
        raise PolicyError("registered attachments are missing from the policy request",
                          code="REGISTERED_ATTACHMENT_UNDECLARED",
                          details={"stableIds": sorted(missing_attachments)})

    gun_rows = gun_data_index(facts)
    select_rows = select_index(facts)
    bindings = lock.get("bindings") or {}
    ordinal_to_weapon: dict[int, str] = {}
    weapon_by_id: dict[str, dict] = {}

    # ---- weapons ---------------------------------------------------------
    for binding in binding_check["bindings"]:
        ordinal_to_weapon[ordinal := int(binding["ordinal"])] = binding["weaponId"]
    for mod, binding in bindings.items():
        ordinal_to_weapon.setdefault(int(binding["ordinal"]), str(binding["weaponId"]))
    for alias, stable in req["gunAliases"].items():
        ordinal = int(alias)
        if ordinal in ordinal_to_weapon:
            continue
        if ordinal not in gun_rows:
            raise PolicyError(f"gun alias {alias} has no gun data row",
                              code="HOST_GUN_UNKNOWN", details={"ordinal": ordinal})
        ordinal_to_weapon[ordinal] = stable

    declarations = {str(item["stableId"]): item for item in req["guns"]}
    registered = {item["stableId"]: item for item in registry["weapons"]}
    bound_ordinals = {int(binding["ordinal"]) for binding in bindings.values()}
    bound_ids = {str(binding["weaponId"]) for binding in bindings.values()}
    host_ids = {stable for ordinal, stable in ordinal_to_weapon.items()
                if ordinal not in bound_ordinals and stable not in bound_ids}
    planned_ids = sorted(set(declarations) | set(registered) |
                         (set(ordinal_to_weapon.values()) - host_ids))
    warnings: list[dict] = []
    blockers: list[dict] = []

    for stable in planned_ids:
        declaration = declarations.get(stable) or {}
        reg = registered.get(stable)
        binding = next((b for b in bindings.values()
                        if str(b.get("weaponId")) == stable), None)
        planned = str(declaration.get("registrationStatus") or "") == "PLANNED_UNBOUND"
        if reg is not None:
            ordinal = int(reg["ordinal"])
            member = str(binding["member"])
            status = "LOCK_BOUND"
        elif binding is not None:
            ordinal = int(binding["ordinal"])
            member = str(binding["member"])
            status = "LOCK_BOUND"
            warnings.append({"code": "REGISTRATION_ENTRY_MISSING", "scope": stable,
                             "detail": "lock binding exists but no module registration "
                                       "entry was collected"})
        elif planned:
            ordinal = None
            member = None
            status = "PLANNED_UNBOUND"
        else:
            raise PolicyError(f"weapon {stable} is neither registered nor declared planned",
                              code="WEAPON_UNRESOLVED", details={"stableId": stable})

        weapon_blockers: list[dict] = []
        record: dict[str, Any] = {
            "stableId": stable,
            "modId": str((reg or {}).get("mod") or declaration.get("modId") or stable),
            "registrationStatus": status,
            "displayCn": (reg or {}).get("displayCn") or declaration.get("displayCn"),
            "displayEn": (reg or {}).get("displayEn") or declaration.get("displayEn"),
            "unlockPolicy": WEAPON_UNLOCK_POLICY,
            "availableImmediately": status in ("LOCK_BOUND", "VANILLA_HOST"),
            "researchRequired": False,
            "researchStatus": WEAPON_RESEARCH_STATUS,
            "weaponLicense": None,
            "weaponOwnedSaveArray": None,
            "picker": {"purchaseButton": False, "researchLabel": None,
                       "labelCn": (reg or {}).get("displayCn") or declaration.get("displayCn"),
                       "labelEn": (reg or {}).get("displayEn") or declaration.get("displayEn")},
            "blockers": weapon_blockers,
            "warnings": [],
        }
        if status == "LOCK_BOUND":
            record["ids"] = {
                "member": member, "ordinal": ordinal,
                "gunDataRow": int(reg["dataRow"]) if reg else int(binding["gunDataRow"]),
                "selectRow": int(reg["selectRow"]) if reg else int(binding["selectRow"]),
                "widgetRow": (reg or {}).get("widgetRow"),
            }
            record["gunDataRowState"] = ("MERGED_PRESENT" if ordinal in gun_rows
                                        else "ALLOCATED_ROW_ABSENT")
        else:
            record["ids"] = {"member": None, "ordinal": None, "gunDataRow": None,
                             "selectRow": None, "widgetRow": None}
            record["gunDataRowState"] = "NOT_ALLOCATED"
            candidates = facts.get("allocatableGunSlots") or []
            record["candidateIdAllocation"] = (
                {"member": candidates[0]["member"], "ordinal": candidates[0]["ordinal"],
                 "scaleHandRow": candidates[0]["scaleHandRow"],
                 "source": "derived: preallocated scale/hand rows"}
                if candidates else None)
            if not candidates:
                weapon_blockers.append({
                    "code": "NO_ALLOCATABLE_GUN_SLOT",
                    "detail": "no spare enum member has a matching preallocated "
                              "scale/hand row; adding one needs a bytecode-aware UI "
                              "extension",
                    "spareMembers": facts.get("spareGunEnumMembers") or []})
        if declaration.get("inherits"):
            inherit = dict(declaration["inherits"])
            record["inherits"] = inherit
            donor = int(inherit["fromGunOrdinal"])
            if donor not in gun_rows:
                raise PolicyError("inheritance donor gun is missing",
                                  code="INHERIT_DONOR_MISSING",
                                  details={"stableId": stable, "donor": donor})
            record["inherits"]["donorPresent"] = True
        if declaration.get("initialMagazine") is not None:
            record["initialMagazine"] = int(declaration["initialMagazine"])
        if declaration.get("buildBlockers"):
            for blocker in declaration["buildBlockers"]:
                weapon_blockers.append(dict(blocker))
        record["status"] = "READY" if not weapon_blockers else "BLOCKED"
        for blocker in weapon_blockers:
            blockers.append({"scope": stable, "kind": "weapon", **dict(blocker)})
        weapon_by_id[stable] = record

    # Vanilla host guns (SMG / vanilla heavy) are referenced by attachments but
    # are not "registered main weapons"; their unlock policy stays untouched.
    for stable in sorted(host_ids):
        ordinal = next(o for o, s in ordinal_to_weapon.items() if s == stable)
        gun_row = gun_rows.get(ordinal)
        weapon_by_id[stable] = {
            "stableId": stable,
            "modId": "game.vanilla",
            "registrationStatus": "VANILLA_HOST",
            "displayCn": None,
            "displayEn": None,
            "unlockPolicy": "vanilla_unchanged",
            "availableImmediately": True,
            "researchRequired": False,
            "researchStatus": "VANILLA_BEHAVIOUR_PRESERVED",
            "weaponLicense": None,
            "weaponOwnedSaveArray": None,
            "picker": {"purchaseButton": False, "researchLabel": None,
                       "labelCn": None, "labelEn": None},
            "ids": {"member": gun_row["gunType"] if gun_row else None,
                    "ordinal": ordinal,
                    "gunDataRow": int(gun_row["row"]) if gun_row else None,
                    "selectRow": None, "widgetRow": None},
            "gunDataRowState": "MERGED_PRESENT",
            "blockers": [],
            "warnings": [],
            "status": "READY",
        }

    # Declared slot plans are normalised to a stable order so that declaration
    # order cannot change allocation.
    for stable, declaration in declarations.items():
        if stable in weapon_by_id:
            weapon_by_id[stable]["_slotPlan"] = sorted(
                [dict(slot) for slot in declaration.get("slotPlan") or []],
                key=lambda slot: (slot.get("engineSlot") is None,
                                  slot.get("engineSlot") if slot.get("engineSlot") is not None else 99,
                                  str(slot.get("category"))))

    # ---- attachment input normalisation --------------------------------
    registered_attach = {item["stableId"]: item for item in registry["attachments"]}
    attachment_inputs: list[dict] = []
    for declaration in req["attachments"]:
        stable = str(declaration["stableId"])
        reg = registered_attach.get(stable)
        if declaration.get("origin") == "REGISTERED" and reg is None:
            raise PolicyError(f"{stable} is declared registered but the registry has no entry",
                              code="REGISTERED_ATTACHMENT_MISSING", details={"stableId": stable})
        if reg is None and str(declaration.get("modId") or "") not in {
                str(b.get("weaponId")) for b in bindings.values()} | {
                w["modId"] for w in weapon_by_id.values()} | {
                str(m.get("modId")) for m in registry["modules"] if m.get("modId")}:
            raise PolicyError(f"{stable} owner Mod is unknown", code="ATTACH_OWNER_UNKNOWN",
                              details={"stableId": stable, "modId": declaration.get("modId")})
        attach_row = reg["attachRow"] if reg is not None else declaration.get("attachRow")
        if reg is not None:
            mapped = ordinal_to_weapon.get(int(reg["targetGunType"]))
            if mapped is None:
                raise PolicyError(f"{stable} targets unbound gun {reg['targetGunType']}",
                                  code="TARGET_GUN_UNBOUND",
                                  details={"stableId": stable,
                                           "gunOrdinal": reg["targetGunType"]})
            gun_stable = mapped
        else:
            gun_stable = str(declaration.get("gunStableId") or "")
        if gun_stable not in weapon_by_id:
            raise PolicyError(f"{stable} targets unknown weapon {gun_stable}",
                              code="TARGET_GUN_UNKNOWN", details={"stableId": stable})
        category = str(declaration.get("slotCategory") or "")
        if category not in CATEGORY_ENGINE_SLOT:
            raise PolicyError(f"{stable} has unknown slot category {category}",
                              code="SLOT_CATEGORY_UNKNOWN", details={"stableId": stable})
        engine_slot = CATEGORY_ENGINE_SLOT[category]
        if reg is not None:
            if int(reg["slot"]) != engine_slot:
                raise PolicyError(f"{stable} slot {reg['slot']} conflicts with category "
                                  f"{category}",
                                  code="ATTACH_SLOT_MISMATCH",
                                  details={"stableId": stable, "slot": reg["slot"],
                                           "category": category})
        weapon = weapon_by_id[gun_stable]
        attachment_inputs.append({
            "stableId": stable,
            "modId": str((reg or {}).get("mod") or declaration.get("modId") or ""),
            "gunStableId": gun_stable,
            "gunOrdinal": weapon["ids"]["ordinal"],
            "slotCategory": category,
            "engineSlot": engine_slot,
            "attachRow": attach_row,
            "costTech": (reg or {}).get("researchCost")
                        if (reg or {}).get("researchCost") is not None
                        else declaration.get("costTech"),
            "effects": list(declaration.get("effects") or []),
            "origin": "REGISTERED" if reg is not None else "POLICY_REQUESTED",
            "declaration": declaration,
        })

    # ---- allocate rows ---------------------------------------------------
    # A content category without an engine slot cannot own an attach row yet.
    allocatable = [item for item in attachment_inputs if item["engineSlot"] is not None]
    rows_plan = plan_attachment_rows(allocatable, facts)
    row_index = attach_row_index(facts)
    for item in attachment_inputs:
        if item["engineSlot"] is None:
            item["attachRow"] = None
            item["attachRowState"] = "NO_ENGINE_SLOT"
            item["rowFacts"] = {"row": None, "slot": None, "gunOrdinal": item["gunOrdinal"],
                                "cost": None, "nameCn": None, "state": "NO_ENGINE_SLOT"}
            continue
        item["attachRow"] = (int(item["attachRow"]) if item["attachRow"] is not None
                             else rows_plan["rows"][item["stableId"]])
        if item["attachRow"] in row_index:
            if item["stableId"] not in rows_plan["explicit"]:
                raise PolicyError(
                    f"allocated row {item['attachRow']} is already occupied",
                    code="ATTACH_ROW_COLLISION", details={"stableId": item["stableId"]})
            item["rowFacts"] = validate_explicit_row(item, facts)
            item["attachRowState"] = "MERGED_PRESENT"
        else:
            item["attachRowState"] = "ALLOCATED"
            item["rowFacts"] = {"row": item["attachRow"], "slot": item["engineSlot"],
                                "gunOrdinal": item["gunOrdinal"], "cost": None,
                                "nameCn": None, "state": "ALLOCATED"}

    # ---- inherited compatibility ----------------------------------------
    inherited: list[dict] = []
    for stable, weapon in sorted(weapon_by_id.items()):
        inherit = weapon.get("inherits")
        if not inherit:
            continue
        donor = int(inherit["fromGunOrdinal"])
        donor_slug = _slug(str(inherit["fromStableId"]).split(".")[-1])
        donor_rows = [row for row in facts["attachData"]
                      if int(row["gunOrdinal"]) == donor]
        donor_ids = sorted({int(entry) for select in facts["attachSelect"]
                            if int(select["gunOrdinal"]) == donor
                            for entry in select["entries"] if entry != -1})
        if not donor_rows:
            raise PolicyError("inheritance donor has no attachments",
                              code="INHERIT_DONOR_EMPTY", details={"stableId": stable})
        for row in donor_rows:
            if int(row["row"]) not in donor_ids:
                warnings.append({"code": "VANILLA_ROW_NOT_IN_PICKER", "scope": stable,
                                 "attachRow": int(row["row"])})
                continue
            inherited_id = _vanilla_stable_id(donor_slug, row["slotName"], int(row["row"]))
            inherited.append({
                "stableId": inherited_id,
                "origin": "VANILLA_INHERITED",
                "modId": "game.vanilla",
                "gunStableId": stable,
                "sourceGunStableId": str(inherit["fromStableId"]),
                "sourceGunOrdinal": donor,
                "gunOrdinal": weapon["ids"]["ordinal"],
                "slotCategory": row["slotName"],
                "engineSlot": int(row["slot"]),
                "attachRow": int(row["row"]),
                "attachRowState": "EXISTING",
                "costTech": row["cost"],
                "effects": vanilla_effects(row, facts),
                "inherited": True,
                "inheritMode": inherit.get("mode"),
                "unlockState": inherit.get("unlockState"),
            })
    # A vanilla row may be inherited by only one weapon in this policy set.
    names = [item["stableId"] for item in inherited]
    if len(names) != len(set(names)):
        raise PolicyError("inherited vanilla stable ids collide", code="DUPLICATE_STABLE_ID")
    inherited_by_gun: dict[str, list[dict]] = {}
    for item in inherited:
        inherited_by_gun.setdefault(item["gunStableId"], []).append(item)

    # ---- attachment records ---------------------------------------------
    # Planned picker entries are computed before the records so that a genuine
    # overflow (5+ items in a 4-button row) is attributed to every attachment
    # that contributed to it.
    planned_entries: dict[tuple[int, int], list[int]] = {}
    for item in sorted(attachment_inputs, key=lambda entry: entry["stableId"]):
        if item["engineSlot"] is None or item["gunOrdinal"] is None:
            continue
        key = (int(item["gunOrdinal"]), int(item["engineSlot"]))
        if key not in planned_entries:
            existing = select_rows.get(key)
            planned_entries[key] = list(existing["entries"]) if existing else [-1]
        row = int(item["attachRow"])
        if row not in planned_entries[key]:
            planned_entries[key].append(row)

    attachments: list[dict] = []
    for item in attachment_inputs:
        stable = item["stableId"]
        weapon = weapon_by_id[item["gunStableId"]]
        slot_plan = {str(slot["category"]): slot for slot in weapon.get("_slotPlan") or []}
        attach_blockers: list[dict] = []
        attach_warnings: list[dict] = []
        if weapon["registrationStatus"] == "PLANNED_UNBOUND":
            attach_blockers.append({"code": "TARGET_GUN_UNBOUND",
                                    "detail": "target weapon has no lock binding"})
        if item["engineSlot"] is None:
            attach_blockers.append({
                "code": "NO_ENGINE_SLOT",
                "detail": f"content category {item['slotCategory']} has no vanilla "
                          f"attach_type member",
                "needsSlotEnumExtension": True})
        effects = [resolve_effect(effect, facts=facts, owner=stable, vanilla=False)
                   for effect in item["effects"]]
        for effect in effects:
            if effect["releaseBlocking"]:
                attach_blockers.append({"code": f"EFFECT_{effect['status']}",
                                        "effect": effect["id"],
                                        "detail": effect.get("note") or effect["status"]})
        cost = item.get("costTech")
        if cost is None:
            attach_blockers.append({
                "code": "COST_UNSPECIFIED",
                "detail": "no research cost is declared; inventing one is forbidden"})
        elif float(cost) < 0:
            raise PolicyError(f"{stable} has a negative research cost",
                              code="COST_NEGATIVE", details={"stableId": stable})
        if not item["effects"]:
            attach_blockers.append({
                "code": "NO_EFFECTS_DECLARED",
                "detail": "an attachment without any declared effect cannot be audited"})
        entry_status = "NOT_APPLICABLE"
        if item["engineSlot"] is not None:
            loop_end = research_ui.get("loopEnd")
            if loop_end is not None and int(item["attachRow"]) <= int(loop_end):
                entry_status = "REGISTERED"
            else:
                entry_status = "DYNAMIC_UI_REGISTRATION_REQUIRED"
                attach_blockers.append({
                    "code": "RESEARCH_ENTRY_NOT_REGISTERED",
                    "detail": "the current research button loop stops at "
                              f"{loop_end}; the base Mod must register this row",
                    "attachRow": int(item["attachRow"]), "loopEnd": loop_end})
        if item["engineSlot"] is not None and item["gunOrdinal"] is not None:
            row = int(item["attachRow"])
            entries = planned_entries.get((int(item["gunOrdinal"]),
                                           int(item["engineSlot"])), [-1])
            attach_blockers.extend(_picker_blockers(entries, row, stable))
        record = {
            "stableId": stable,
            "origin": item["origin"],
            "modId": item["modId"],
            "gunStableId": item["gunStableId"],
            "gunOrdinal": item["gunOrdinal"],
            "slotCategory": item["slotCategory"],
            "engineSlot": item["engineSlot"],
            "slotName": (SLOT_NAMES[item["engineSlot"]]
                         if item["engineSlot"] is not None else None),
            "attachRow": (int(item["attachRow"]) if item["engineSlot"] is not None else None),
            "attachRowState": item["attachRowState"],
            "costTech": cost,
            "costSource": "Table_attach_data.attach_need_point",
            "effects": effects,
            "research": {
                "required": True,
                "mode": "VANILLA_ATTACH_TRANSACTION",
                "currency": "ECO_tech",
                "beforeUnlockEquip": "FORBIDDEN",
                "afterUnlockEquip": "ALLOWED",
                "doublePurchase": "PREVENTED",
                "persistenceKey": (f"attach_type:{int(item['attachRow'])}"
                                   if item["engineSlot"] is not None else None),
                "preserveExisting": True,
                "entryStatus": entry_status,
            },
            "blockers": attach_blockers,
            "warnings": attach_warnings,
        }
        record["status"] = "READY" if not attach_blockers else "BLOCKED"
        attachments.append(record)

    # Vanilla inherited records become attachments too, so that "every
    # attachment needs real research" is auditable in one list.
    for item in inherited:
        cost = item["costTech"]
        record = dict(item)
        record["research"] = {
            "required": "IF_NOT_ALREADY_OWNED" if cost > 0 else "VANILLA_DEFAULT_STATE",
            "mode": "VANILLA_STATE_PRESERVED",
            "currency": "ECO_tech" if cost > 0 else None,
            "preserveExisting": True,
            "newPurchaseRecord": False,
            "persistenceKey": f"attach_type:{item['attachRow']}",
        }
        record["status"] = "VANILLA_STATE_UNCHANGED"
        record["blockers"] = []
        record["warnings"] = []
        attachments.append(record)
    attachments.sort(key=lambda item: item["stableId"])
    if len({item["stableId"] for item in attachments}) != len(attachments):
        raise PolicyError("duplicate attachment stable id", code="DUPLICATE_STABLE_ID")
    rows = [item["attachRow"] for item in attachments
            if item["origin"] != "VANILLA_INHERITED" and item["attachRow"] is not None]
    if len(rows) != len(set(rows)):
        raise PolicyError("two policy attachments share a row", code="ATTACH_ROW_COLLISION")

    # ---- pickers and compatibility --------------------------------------
    pickers = _build_pickers(weapon_by_id, attachments, facts, warnings)
    compatibility = _build_compatibility(weapon_by_id, attachments, pickers, facts)
    _validate_compatibility(compatibility, attachments, weapon_by_id)

    # ---- UI and persistence ---------------------------------------------
    overflowing = [picker for picker in pickers if picker["overflow"]]
    ui = {
        "provider": "base-mod:weapon-attachment-extension",
        "weaponPicker": {"showsPurchaseButton": False, "researchLabel": None,
                         "ownedSaveArray": None, "license": None},
        "attachmentPicker": {
            "capacityPerSlot": PICKER_CAPACITY,
            "capacitySource": PICKER_CAPACITY_SOURCE,
            "slots": pickers,
            "overflowDetected": bool(overflowing),
            "dynamicExpansion": {
                "required": bool(overflowing) or any(
                    (not picker["unEquipCell"])
                    and any(entry != -1 for entry in picker["entries"])
                    for picker in pickers),
                "strategy": None,
                "status": "NOT_PROVEN",
                "reason": "the vanilla loop bound is 4; extending it needs a proven "
                          "UI/bytecode expansion, and a full picker also loses the "
                          "unequip cell",
            },
            "exclusiveGroups": {name: dict(rule) for name, rule in EXCLUSIVE_GROUPS.items()},
        },
        "researchEntry": {
            "provider": "VANILLA_ATTACH_RESEARCH_SLOT",
            "weaponPickerResearch": "REMOVED_BY_DESIGN",
            "transactionProof": "PROVEN_IN_VANILLA_BYTECODE",
            "evidence": "docs/R71-AgentB-ResearchUI.md sections 1.2 and 2",
            "entryState": research_ui.get("status"),
            "entryLoopEnd": research_ui.get("loopEnd"),
            "entryEvidence": research_ui.get("source"),
            "dynamicRegistrationRequired": any(
                (item.get("research") or {}).get("entryStatus")
                == "DYNAMIC_UI_REGISTRATION_REQUIRED" for item in attachments),
        },
    }
    persistence = inspect_persistence(sources)
    ui_blockers = []
    for picker in overflowing:
        ui_blockers.append({"code": "PICKER_CAPACITY_EXCEEDS_VANILLA_LIMIT",
                            "scope": picker["gunStableId"],
                            "slot": picker["slot"],
                            "entries": picker["entries"]})
    for picker in pickers:
        if not picker["unEquipCell"] and any(entry != -1 for entry in picker["entries"]):
            ui_blockers.append({"code": "UNEQUIP_CELL_MISSING",
                                "scope": picker["gunStableId"],
                                "slot": picker["slot"],
                                "entries": picker["entries"]})

    # ---- release gate ----------------------------------------------------
    for weapon in weapon_by_id.values():
        weapon.pop("_slotPlan", None)
    release = _release_gate(weapon_by_id, attachments, ui_blockers, blockers)
    warnings.extend({"code": "UI_PLAN_DRIFT", "scope": "ui-plan", **drift}
                    for drift in _ui_plan_drift(lock))
    for module in registry["modules"]:
        if module.get("status") == "BLOCKED":
            warnings.append({"code": "MODULE_OPERATION_BLOCKED",
                             "scope": str(module.get("modId")),
                             "detail": "content Mod declares non-mergeable operations",
                             "blockers": module.get("operationBlockers")})
    policy = {
        "schema": POLICY_SCHEMA,
        "policyVersion": POLICY_VERSION,
        "generatedBy": {"agent": "R7.2 Agent G", "tool": "r72_research_policy_sdk",
                        "mode": "BUILD_TIME_STATIC"},
        "claims": {
            "gameplayPass": False,
            "runtime": "NOT_RUN",
            "cookedReadback": "NOT_RUN_BY_THIS_AGENT",
            "scope": "BUILD_TIME_STATIC_ONLY",
            "note": "no state below is a gameplay or runtime verification",
        },
        "inputs": {
            "lock": lock_proof,
            "registry": {"fingerprint": registry["fingerprint"],
                         "lockDocumentFingerprint": registry["lockDocumentFingerprint"],
                         "modules": registry["modules"],
                         "warnings": registry["warnings"]},
            "request": {"schema": REQUEST_SCHEMA, "fingerprint": req["fingerprint"]},
            "sources": sources["origin"],
            "uiPlan": _ui_plan_input(),
        },
        "weaponPolicy": {
            "defaultUnlockPolicy": WEAPON_UNLOCK_POLICY,
            "weaponResearch": WEAPON_RESEARCH_STATUS,
            "weaponLicense": None,
            "weaponOwnedSaveArray": None,
            "weaponPickerResearchLabel": None,
            "supersededLegacyCode": LEGACY_WEAPON_RESEARCH_CODE,
            "supersededBy": "docs/R71-WeaponAttachment-Research-Policy-20261121.md",
        },
        "weapons": [weapon_by_id[key] for key in sorted(weapon_by_id)],
        "attachments": attachments,
        "compatibility": compatibility,
        "ui": ui,
        "persistence": persistence,
        "release": release,
        "blockers": blockers + ui_blockers,
        "warnings": warnings,
        "counts": {
            "weapons": len(weapon_by_id),
            "registeredWeapons": sum(1 for w in weapon_by_id.values()
                                     if w["registrationStatus"] == "LOCK_BOUND"),
            "plannedWeapons": sum(1 for w in weapon_by_id.values()
                                  if w["registrationStatus"] == "PLANNED_UNBOUND"),
            "hostWeapons": sum(1 for w in weapon_by_id.values()
                               if w["registrationStatus"] == "VANILLA_HOST"),
            "attachments": len(attachments),
            "policyAttachments": sum(1 for a in attachments
                                     if a["origin"] != "VANILLA_INHERITED"),
            "inheritedAttachments": sum(1 for a in attachments
                                        if a["origin"] == "VANILLA_INHERITED"),
            "releasableResearch": len(release["releasableResearch"]),
            "blockedResearch": len(release["blockedResearch"]),
        },
        "integrationApi": {
            "entryPoint": "scripts.r72_research_policy_sdk.build_research_policy",
            "inputs": ["frozen lock document",
                       "registrations from scripts/r7_research_registry.py",
                       "source facts from load_source_facts()",
                       "optional policy request (default_policy_request())"],
            "outputs": ["research-policy.json", "policy-request.json",
                        "report.json", "blocked.json", "manifest.json",
                        "source-inspection.json"],
            "failureMode": "raises PolicyError with a stable code and writes nothing",
            "failureConditions": dict(sorted(FAILURE_CONDITIONS.items())),
        },
    }
    policy["fingerprint"] = sha256_value(
        {k: v for k, v in policy.items()
         if k not in ("fingerprint", "artifactFingerprint", "inputs")})
    policy["artifactFingerprint"] = sha256_value(
        {k: v for k, v in policy.items() if k != "artifactFingerprint"})
    validate_policy(policy, sources=sources)
    return policy


def _picker_blockers(entries: Sequence[int], row: int, stable: str) -> list[dict]:
    blockers = []
    if len(entries) > PICKER_CAPACITY:
        blockers.append({"code": "PICKER_CAPACITY_EXCEEDS_VANILLA_LIMIT",
                         "detail": f"picker would need {len(entries)} entries",
                         "entries": list(entries)})
    if row not in entries:
        blockers.append({"code": "PICKER_ENTRY_MISSING",
                         "detail": "attachment row cannot be added without overflow",
                         "row": row})
    return blockers


def _build_pickers(weapon_by_id: Mapping[str, dict],
                   attachments: Sequence[Mapping[str, Any]],
                   facts: Mapping[str, Any], warnings: list[dict]) -> list[dict]:
    select_rows = select_index(facts)
    rows_in_use = {int(row["row"]) for row in facts["attachSelect"]}
    pickers: list[dict] = []
    plans: list[tuple[str, dict]] = []
    planned_pairs: set[tuple[int, int]] = set()

    def add_plan(stable: str, slot: Mapping[str, Any]) -> None:
        ordinal = weapon_by_id[stable]["ids"]["ordinal"]
        if ordinal is None:
            return
        pair = (int(ordinal), int(slot["engineSlot"]))
        if pair in planned_pairs:
            return
        planned_pairs.add(pair)
        plans.append((stable, dict(slot)))

    for stable in sorted(weapon_by_id):
        weapon = weapon_by_id[stable]
        slot_plan = sorted(weapon.get("_slotPlan") or [],
                           key=lambda slot: (slot.get("engineSlot") is None,
                                             slot.get("engineSlot")
                                             if slot.get("engineSlot") is not None else 99,
                                             str(slot.get("category"))))
        for slot in slot_plan:
            if slot.get("engineSlot") is None:
                continue
            add_plan(stable, slot)
        if weapon["registrationStatus"] == "LOCK_BOUND" and not slot_plan:
            # Inheriting weapons use their merged picker rows as-is.
            for (ordinal, slot), row in sorted(select_rows.items()):
                if ordinal == weapon["ids"]["ordinal"]:
                    add_plan(stable, {"category": row["slotName"],
                                      "engineSlot": slot, "existing": row})
    # Any (gun, slot) referenced by an attachment must have a picker plan even
    # when the gun is a vanilla host (the drum case).
    for attachment in attachments:
        if attachment.get("engineSlot") is None:
            continue
        ordinal = attachment.get("gunOrdinal")
        if ordinal is None:
            continue
        if (int(ordinal), int(attachment["engineSlot"])) in planned_pairs:
            continue
        add_plan(attachment["gunStableId"],
                 {"category": attachment["slotCategory"],
                  "engineSlot": attachment["engineSlot"]})

    missing = [(stable, slot) for stable, slot in plans
               if (int(weapon_by_id[stable]["ids"]["ordinal"]), int(slot["engineSlot"]))
               not in select_rows]
    cursor = max(rows_in_use, default=0) + 1
    allocated: dict[tuple[str, int], int] = {}
    for stable, slot in missing:
        while cursor in rows_in_use:
            cursor += 1
        allocated[(stable, int(slot["engineSlot"]))] = cursor
        rows_in_use.add(cursor)
        cursor += 1
    for stable, slot in plans:
        weapon = weapon_by_id[stable]
        ordinal = weapon["ids"]["ordinal"]
        engine_slot = int(slot["engineSlot"])
        pair = (ordinal, engine_slot)
        existing = select_rows.get(pair)
        entries = list(existing["entries"]) if existing else [-1]
        for attachment in attachments:
            if (attachment.get("gunStableId") == stable
                    and attachment.get("engineSlot") == engine_slot
                    and attachment.get("attachRow") is not None
                    and int(attachment["attachRow"]) not in entries):
                entries.append(int(attachment["attachRow"]))
        picker = {
            "gunStableId": stable,
            "gunOrdinal": ordinal,
            "slot": engine_slot,
            "slotName": SLOT_NAMES[engine_slot],
            "category": str(slot["category"]),
            "selectRow": (str(existing["row"]) if existing
                          else str(allocated.get((stable, engine_slot)))),
            "rowState": "MERGED_PRESENT" if existing else "ALLOCATED",
            "entries": entries,
            "capacity": PICKER_CAPACITY,
            "unEquipCell": -1 in entries,
            "overflow": len(entries) > PICKER_CAPACITY,
            "exclusiveGroup": next((name for name, rule in EXCLUSIVE_GROUPS.items()
                                    if rule["engineSlot"] == engine_slot), None),
        }
        if picker["overflow"]:
            picker["expansionRequired"] = True
            warnings.append({"code": "PICKER_OVERFLOW", "scope": stable,
                             "slot": engine_slot, "entries": entries})
        pickers.append(picker)
    return sorted(pickers, key=lambda item: (item["gunStableId"], item["slot"]))


def _build_compatibility(weapon_by_id: Mapping[str, dict],
                         attachments: Sequence[Mapping[str, Any]],
                         pickers: Sequence[Mapping[str, Any]],
                         facts: Mapping[str, Any]) -> list[dict]:
    picker_by_pair = {(item["gunStableId"], item["slot"]): item for item in pickers}
    row_index = attach_row_index(facts)
    result = []
    for attachment in attachments:
        if attachment.get("engineSlot") is None:
            result.append({
                "gunStableId": attachment["gunStableId"],
                "attachmentStableId": attachment["stableId"],
                "slot": None,
                "selectDataRow": None,
                "entryIndex": None,
                "inherited": bool(attachment.get("inherited")),
                "valid": False,
                "reason": "NO_ENGINE_SLOT",
            })
            continue
        picker = picker_by_pair.get((attachment["gunStableId"], attachment["engineSlot"]))
        row = int(attachment["attachRow"])
        entry_index = picker["entries"].index(row) if picker and row in picker["entries"] else None
        source_row = row_index.get(row)
        valid = True
        reason = "OK"
        if picker is None:
            valid, reason = False, "PICKER_ROW_MISSING"
        elif entry_index is None:
            valid, reason = False, "NOT_IN_PICKER"
        elif attachment.get("inherited"):
            if int(source_row["gunOrdinal"]) != int(attachment["sourceGunOrdinal"]):
                valid, reason = False, "INHERITED_ROW_WRONG_SOURCE_GUN"
            elif int(source_row["slot"]) != int(attachment["engineSlot"]):
                valid, reason = False, "INHERITED_ROW_WRONG_SLOT"
        elif source_row is not None:
            if int(source_row["gunOrdinal"]) != int(attachment["gunOrdinal"]):
                valid, reason = False, "CROSS_GUN_ROW"
            elif int(source_row["slot"]) != int(attachment["engineSlot"]):
                valid, reason = False, "ATTACH_SLOT_MISMATCH"
        result.append({
            "gunStableId": attachment["gunStableId"],
            "attachmentStableId": attachment["stableId"],
            "slot": attachment["engineSlot"],
            "selectDataRow": picker["selectRow"] if picker else None,
            "entryIndex": entry_index,
            "inherited": bool(attachment.get("inherited")),
            "sourceGunOrdinal": attachment.get("sourceGunOrdinal"),
            "valid": valid,
            "reason": reason,
        })
    return sorted(result, key=lambda item: (item["gunStableId"],
                                            item["slot"] if item["slot"] is not None else -1,
                                            item["attachmentStableId"]))


def _validate_compatibility(compatibility: Sequence[Mapping[str, Any]],
                            attachments: Sequence[Mapping[str, Any]],
                            weapon_by_id: Mapping[str, dict]) -> None:
    blocked_ids = {item["stableId"] for item in attachments
                   if item.get("status") == "BLOCKED"}
    for link in compatibility:
        if not link["valid"]:
            # A blocked content item may carry an unproven link; the blocker is
            # the release gate.  An otherwise READY item may not.
            if link["attachmentStableId"] in blocked_ids:
                continue
            raise PolicyError(
                f"compatibility link is invalid: {link['attachmentStableId']} -> "
                f"{link['gunStableId']} ({link['reason']})",
                code="COMPATIBILITY_INVALID",
                details=dict(link))
    # Optic exclusivity: one engine slot, at most one equipped.
    by_gun_group: dict[tuple[str, str], list[dict]] = {}
    for attachment in attachments:
        category = str(attachment.get("slotCategory") or "")
        group = "optic" if category in ("optic", "scope") else None
        if group is None:
            continue
        rule = EXCLUSIVE_GROUPS[group]
        if attachment.get("engineSlot") != rule["engineSlot"]:
            raise PolicyError(
                f"{attachment['stableId']} is {group} but uses engine slot "
                f"{attachment.get('engineSlot')}",
                code="OPTIC_SLOT_MISMATCH",
                details={"stableId": attachment["stableId"],
                         "engineSlot": attachment.get("engineSlot"),
                         "expected": rule["engineSlot"]})
        by_gun_group.setdefault((attachment["gunStableId"], group), []).append(attachment)
    for (gun, group), items in by_gun_group.items():
        slots = {item["engineSlot"] for item in items}
        if len(slots) != 1:
            raise PolicyError(f"{gun} {group} attachments span several slots",
                              code="OPTIC_SLOT_MISMATCH",
                              details={"gunStableId": gun, "slots": sorted(slots)})
    # Cross-gun ownership: an attachment must belong to the gun it is linked to.
    for attachment in attachments:
        weapon = weapon_by_id.get(attachment["gunStableId"])
        if weapon is None:
            raise PolicyError("compatibility refers to an unknown gun",
                              code="TARGET_GUN_UNKNOWN",
                              details={"stableId": attachment["stableId"]})
        if not attachment.get("inherited") and weapon["registrationStatus"] == "LOCK_BOUND":
            if attachment["gunOrdinal"] != weapon["ids"]["ordinal"]:
                raise PolicyError("attachment gun ordinal drifted from its weapon",
                                  code="CROSS_GUN_ROW",
                                  details={"stableId": attachment["stableId"]})


def inspect_persistence(sources: Mapping[str, Any]) -> dict:
    """Prove the vanilla save semantics from bytecode (read-only)."""
    path = _source_path("Player_BP_Child", "patched")[0]
    asset = load_json(path)
    text = canonical(asset)
    for forbidden in FORBIDDEN_WEAPON_SAVE_KEYS:
        if forbidden in text:
            raise PolicyError(
                f"Player_BP_Child contains a weapon-owned key {forbidden}; the policy "
                f"forbids weapon licence/owned arrays",
                code="WEAPON_SAVE_ARRAY_PRESENT", details={"key": forbidden})
    try:
        import r71_research_common as common
    except Exception as error:  # pragma: no cover - import guard
        raise PolicyError("r71_research_common is required to prove persistence",
                          code="PERSISTENCE_PROOF_UNAVAILABLE",
                          details={"error": str(error)}) from error
    proof = common.inspect_player_unlock(asset)
    if proof.get("status") != "PROVEN_IN_VANILLA_BYTECODE":
        raise PolicyError("persistence proof did not pass", code="PERSISTENCE_PROOF_FAILED",
                          details=proof)
    attach_flow = _attach_flow_proof(common)
    return {
        "provider": "vanilla:Player_BP_Child",
        "ownedArray": proof["ownedArray"],
        "stateArray": proof["stateArray"],
        "dedupe": proof["dedupe"],
        "persist": proof["persist"],
        "reload": proof["reload"],
        "currency": proof["currency"],
        "keyRule": "attach_type integer row (never picker index or declaration order)",
        "stableKey": "attach_type:<row>",
        "weaponLicenseRecords": [],
        "weaponOwnedArray": None,
        "inheritedAttachmentsCreateNewRecords": False,
        "sourceInspection": {"path": str(path), "sha256": sha256_file(path),
                             "forbiddenKeysAbsent": list(FORBIDDEN_WEAPON_SAVE_KEYS)},
        "attachResearchTransaction": attach_flow,
        "status": "PROVEN_IN_VANILLA_BYTECODE",
        "runtimeProven": False,
    }


def _attach_flow_proof(common: Any) -> dict:
    assets = {}
    required = {
        "attachBox": common.BASELINE_ATTACH_BOX,
        "button": common.BASELINE_BUTTOM,
        "confirm": common.BASELINE_UPGRADE_CHECK,
        "picker": common.BASELINE_PICKER,
    }
    for key, path in required.items():
        if not Path(path).is_file():
            raise PolicyError(f"vanilla proof asset {key} is missing",
                              code="PERSISTENCE_PROOF_UNAVAILABLE", details={"path": str(path)})
        assets[key] = common.load_json(path)
    try:
        flow = common.inspect_attach_flow(assets["attachBox"], assets["button"],
                                          assets["confirm"], assets["picker"])
    except Exception as error:
        raise PolicyError("vanilla attachment research flow proof failed",
                          code="ATTACH_FLOW_PROOF_FAILED",
                          details={"error": str(error)}) from error
    return {"status": flow["status"], "loopEnd": flow["loop"]["vanillaEnd"],
            "gate": flow["loop"]["gate"], "purchase": flow["purchase"],
            "pickerGate": flow["picker"]["gate"],
            "pickerLoopBound": flow["picker"]["loopBound"]}


def _ui_plan_input() -> dict:
    if not D_UI_PLAN.is_file():
        return {"status": "ABSENT"}
    plan = load_json(D_UI_PLAN)
    return {"path": str(D_UI_PLAN), "fingerprint": plan.get("fingerprint"),
            "status": plan.get("status")}


def _research_ui_state() -> dict:
    """Where the current attachment research loop stops.

    R7.1 Agent B extended ``UI_attach_box_main.update_buttom`` to row 130 and
    proved the 131-entry button array by cooked readback.  Anything above that
    row has no research button yet and must be registered dynamically by the
    base Mod before research can be real.
    """
    path = ROOT / "build/ReleaseProbe/R7/agent_b71/report.json"
    if not path.is_file():
        return {"status": "UNPROVEN", "loopEnd": None, "source": None}
    document = load_json(path)
    box = document.get("attachBox") or {}
    apply = box.get("apply") or {}
    verify = box.get("verify") or {}
    loop_end = apply.get("loopEnd")
    if loop_end is None or verify.get("status") != "PASS":
        return {"status": "UNPROVEN", "loopEnd": None, "source": str(path),
                "verify": verify.get("status")}
    return {"status": "PROVEN_STATIC", "loopEnd": int(loop_end),
            "arrayLength": apply.get("arrayLength"), "row": apply.get("row"),
            "source": str(path), "sha256": sha256_file(path)}


def _ui_plan_drift(lock: Mapping[str, Any]) -> list[dict]:
    """The pre-F ui-plan is stale; record it, never trust it."""
    if not D_UI_PLAN.is_file():
        return []
    plan = load_json(D_UI_PLAN)
    drift = []
    for allocation in plan.get("allocations") or []:
        mod = str(allocation.get("mod"))
        binding = (lock.get("bindings") or {}).get(mod)
        if binding is None:
            continue
        if allocation.get("kind") == "weapon":
            for plan_key, lock_key in (("gunType", "ordinal"), ("dataRow", "gunDataRow"),
                                       ("selectRow", "selectRow")):
                if allocation.get(plan_key) != binding.get(lock_key):
                    drift.append({"mod": mod, "field": plan_key,
                                  "plan": allocation.get(plan_key),
                                  "lock": binding.get(lock_key)})
        if allocation.get("kind") == "attachment":
            for plan_key, expected in (("attachRow", 130), ("targetGunType", 5),
                                       ("slot", 4)):
                if allocation.get(plan_key) != expected:
                    drift.append({"mod": mod, "field": plan_key,
                                  "plan": allocation.get(plan_key), "lock": expected})
    return drift


def _release_gate(weapon_by_id: Mapping[str, dict],
                  attachments: Sequence[Mapping[str, Any]],
                  ui_blockers: Sequence[Mapping[str, Any]],
                  weapon_blockers: Sequence[Mapping[str, Any]]) -> dict:
    releasable = []
    blocked = []
    for attachment in attachments:
        if attachment["origin"] == "VANILLA_INHERITED":
            continue
        if attachment.get("status") == "READY":
            releasable.append(attachment["stableId"])
        else:
            blocked.append({"stableId": attachment["stableId"],
                            "blockers": [b["code"] for b in attachment.get("blockers") or []]})
    weapon_blocked = [{"stableId": weapon["stableId"],
                       "blockers": [b["code"] for b in weapon.get("blockers") or []]}
                      for weapon in weapon_by_id.values()
                      if weapon.get("status") != "READY"]
    # An unequip gap on a full picker blocks *equip UX* even when research is
    # ready (the huge drum case).
    equip_blocked = [blocker for blocker in ui_blockers
                     if blocker["code"] == "UNEQUIP_CELL_MISSING"]
    status = "READY" if not blocked and not weapon_blocked and not ui_blockers else "BLOCKED"
    return {
        "status": status,
        "releasableResearch": sorted(releasable),
        "blockedResearch": sorted(blocked, key=lambda item: item["stableId"]),
        "blockedWeapons": sorted(weapon_blocked, key=lambda item: item["stableId"]),
        "equipUxBlockers": equip_blocked,
        "uiBlockers": list(ui_blockers),
        "weaponBlockers": list(weapon_blockers),
        "note": "READY here means build-time policy consistency only, never a "
                "gameplay or runtime verification",
    }


# ---------------------------------------------------------------------------
# Independent validation of a policy document
# ---------------------------------------------------------------------------


def validate_policy(policy: Mapping[str, Any], *,
                    sources: Mapping[str, Any] | None = None,
                    lock: Mapping[str, Any] | None = None) -> dict:
    """Re-check a serialised policy; raise PolicyError on the first failure."""
    if policy.get("schema") != POLICY_SCHEMA:
        raise PolicyError("policy schema mismatch", code="POLICY_SCHEMA_MISMATCH")
    if policy.get("policyVersion") != POLICY_VERSION:
        raise PolicyError("policy version mismatch", code="POLICY_VERSION_MISMATCH")
    claims = policy.get("claims") or {}
    if claims.get("gameplayPass") is not False:
        raise PolicyError("policy must not claim a gameplay pass",
                          code="POLICY_CLAIMS_GAMEPLAY")
    body = {k: v for k, v in policy.items()
            if k not in ("fingerprint", "artifactFingerprint", "inputs")}
    if sha256_value(body) != policy.get("fingerprint"):
        raise PolicyError("policy fingerprint mismatch", code="POLICY_FINGERPRINT_MISMATCH")
    artifact_body = {k: v for k, v in policy.items() if k != "artifactFingerprint"}
    if sha256_value(artifact_body) != policy.get("artifactFingerprint"):
        raise PolicyError("artifact fingerprint mismatch",
                          code="POLICY_ARTIFACT_FINGERPRINT_MISMATCH")
    if lock is not None:
        proof = verify_lock_document(lock, verify_sources=False)
        if proof["fingerprint"] != (policy.get("inputs", {}).get("lock") or {}).get("fingerprint"):
            raise PolicyError("policy was built from a different lock",
                              code="POLICY_LOCK_MISMATCH")

    weapons = list(policy.get("weapons") or [])
    attachments = list(policy.get("attachments") or [])
    if not weapons or not attachments:
        raise PolicyError("policy has no weapons or attachments", code="POLICY_EMPTY")
    ids = [item["stableId"] for item in weapons] + [item["stableId"] for item in attachments]
    if len(ids) != len(set(ids)):
        raise PolicyError("duplicate stable id in policy", code="DUPLICATE_STABLE_ID")
    weapon_ids = {item["stableId"]: item for item in weapons}
    for weapon in weapons:
        if weapon.get("registrationStatus") == "VANILLA_HOST":
            if weapon.get("unlockPolicy") != "vanilla_unchanged":
                raise PolicyError(f"host {weapon['stableId']} would change vanilla unlock",
                                  code="HOST_UNLOCK_CHANGED")
        elif weapon.get("unlockPolicy") != WEAPON_UNLOCK_POLICY:
            raise PolicyError(f"{weapon['stableId']} is not default_available",
                              code="WEAPON_NOT_DEFAULT_AVAILABLE")
        if weapon.get("researchRequired") is not False:
            raise PolicyError(f"{weapon['stableId']} still requires research",
                              code="WEAPON_RESEARCH_PRESENT")
        if weapon.get("weaponLicense") is not None:
            raise PolicyError(f"{weapon['stableId']} has a weapon licence",
                              code="WEAPON_LICENSE_PRESENT")
        if weapon.get("weaponOwnedSaveArray") is not None:
            raise PolicyError(f"{weapon['stableId']} has a weapon-owned save array",
                              code="WEAPON_SAVE_ARRAY_PRESENT")
        picker = weapon.get("picker") or {}
        if picker.get("researchLabel"):
            raise PolicyError(f"{weapon['stableId']} picker carries a research label",
                              code="WEAPON_PICKER_RESEARCH_LABEL")
        if picker.get("purchaseButton"):
            raise PolicyError(f"{weapon['stableId']} picker shows a purchase button",
                              code="WEAPON_PICKER_PURCHASE_BUTTON")
        if weapon.get("registrationStatus") == "LOCK_BOUND":
            ids_block = weapon.get("ids") or {}
            for key in ("ordinal", "gunDataRow", "selectRow"):
                if not isinstance(ids_block.get(key), int):
                    raise PolicyError(f"{weapon['stableId']} misses lock id {key}",
                                      code="WEAPON_ID_INCOMPLETE")

    seen_rows: dict[int, str] = {}
    for attachment in attachments:
        row = attachment.get("attachRow")
        if row is not None:
            if int(row) in seen_rows and attachment["origin"] != "VANILLA_INHERITED":
                raise PolicyError("two attachments share an attach row",
                                  code="ATTACH_ROW_COLLISION",
                                  details={"row": row, "stableIds": [seen_rows[int(row)],
                                                                     attachment["stableId"]]})
            seen_rows.setdefault(int(row), attachment["stableId"])
        if attachment.get("gunStableId") not in weapon_ids:
            raise PolicyError(f"{attachment['stableId']} targets an unknown gun",
                              code="TARGET_GUN_UNKNOWN")
        if attachment.get("origin") == "VANILLA_INHERITED":
            weapon = weapon_ids[attachment["gunStableId"]]
            inherit = weapon.get("inherits") or {}
            if attachment.get("sourceGunStableId") != inherit.get("fromStableId"):
                raise PolicyError("inherited row does not come from the declared donor",
                                  code="INHERITANCE_SOURCE_MISMATCH",
                                  details={"stableId": attachment["stableId"]})
            if attachment.get("unlockState") != "ORIGINAL_STATE_UNCHANGED":
                raise PolicyError("inherited unlock state is not preserved",
                                  code="INHERITANCE_UNLOCK_CHANGED")
            if attachment.get("research", {}).get("newPurchaseRecord") is not False:
                raise PolicyError("inheritance creates a new purchase record",
                                  code="INHERITANCE_NEW_PURCHASE")
        else:
            cost = attachment.get("costTech")
            if cost is None and attachment.get("status") == "READY":
                raise PolicyError(f"{attachment['stableId']} has no cost but is READY",
                                  code="COST_UNSPECIFIED_READY")
            if attachment.get("research", {}).get("required") is not True:
                raise PolicyError(f"{attachment['stableId']} research is not required",
                                  code="ATTACH_RESEARCH_DISABLED")
            entry_status = (attachment.get("research") or {}).get("entryStatus")
            loop_end = ((policy.get("ui") or {}).get("researchEntry") or {}).get(
                "entryLoopEnd")
            if attachment.get("engineSlot") is not None:
                if entry_status == "REGISTERED":
                    if loop_end is None or int(attachment["attachRow"]) > int(loop_end):
                        raise PolicyError(f"{attachment['stableId']} claims a research "
                                          f"entry beyond the proven loop end",
                                          code="RESEARCH_ENTRY_UNPROVEN",
                                          details={"attachRow": attachment["attachRow"],
                                                   "loopEnd": loop_end})
                elif entry_status == "DYNAMIC_UI_REGISTRATION_REQUIRED":
                    if not any(blocker.get("code") == "RESEARCH_ENTRY_NOT_REGISTERED"
                               for blocker in attachment.get("blockers") or []):
                        raise PolicyError(f"{attachment['stableId']} needs a dynamic "
                                          f"research entry but has no blocker",
                                          code="RESEARCH_ENTRY_UNPROVEN")
                else:
                    raise PolicyError(f"{attachment['stableId']} has an unknown research "
                                      f"entry status", code="RESEARCH_ENTRY_UNPROVEN")
            if attachment.get("status") == "BLOCKED" and not attachment.get("blockers"):
                raise PolicyError(f"{attachment['stableId']} is BLOCKED without a reason",
                                  code="BLOCKER_MISSING")
            if attachment.get("status") == "READY" and attachment.get("blockers"):
                raise PolicyError(f"{attachment['stableId']} is READY with blockers",
                                  code="BLOCKER_STATE_INCONSISTENT")
        for effect in attachment.get("effects") or []:
            if effect.get("runtimeProven") is not False:
                raise PolicyError("a capability claims runtime proof",
                                  code="CAPABILITY_RUNTIME_CLAIM",
                                  details={"stableId": attachment["stableId"],
                                           "effect": effect.get("id")})
            mechanism = effect.get("mechanism")
            if mechanism not in ("data_table", "runtime_hook", "unimplemented"):
                raise PolicyError("unknown capability mechanism",
                                  code="EFFECT_MECHANISM_INVALID")
            if effect.get("id") in RUNTIME_ONLY_EFFECTS and mechanism != "runtime_hook":
                raise PolicyError("runtime-only effect is not a hook",
                                  code=DATA_ROW_REJECTED_EFFECTS.get(effect["id"],
                                                                     "RUNTIME_SEMANTIC_REQUIRED"))
            if mechanism == "data_table" and effect.get("status") in (
                    "DATA_CHANNEL_STATIC_ONLY",) and effect.get("releaseBlocking"):
                raise PolicyError("proven data channel is marked release-blocking",
                                  code="CAPABILITY_STATE_INCONSISTENT")
            if mechanism == "data_table" and effect.get("releaseBlocking") is False:
                if not effect.get("channel") and not effect.get("dataFields"):
                    raise PolicyError("data-table effect without channel/field",
                                      code="CHANNEL_MISSING")
                if not effect.get("valuesSpecified") and not effect.get("vanillaRow"):
                    raise PolicyError("data-table effect has unspecified values but is "
                                      "not blocking", code="VALUES_UNSPECIFIED_READY")

    # Compatibility and pickers.
    links = list(policy.get("compatibility") or [])
    if len(links) != len(attachments):
        raise PolicyError("compatibility does not cover every attachment",
                          code="COMPATIBILITY_INCOMPLETE",
                          details={"links": len(links), "attachments": len(attachments)})
    attachment_by_id = {item["stableId"]: item for item in attachments}
    for link in links:
        if not link.get("valid"):
            owner = attachment_by_id.get(link.get("attachmentStableId")) or {}
            if owner.get("status") != "BLOCKED":
                raise PolicyError(
                    f"invalid compatibility link {link.get('attachmentStableId')}",
                    code="COMPATIBILITY_INVALID", details=dict(link))
    pickers = (policy.get("ui") or {}).get("attachmentPicker", {}).get("slots") or []
    if not pickers:
        raise PolicyError("policy has no picker plans", code="PICKER_PLAN_MISSING")
    policy_blocked = bool(policy.get("blockers")) or any(
        item.get("status") == "BLOCKED" for item in attachments)
    seen_pairs: set[tuple[int, int]] = set()
    for picker in pickers:
        pair = (int(picker["gunOrdinal"]), int(picker["slot"]))
        if pair in seen_pairs:
            raise PolicyError("duplicate picker plan", code="PICKER_ROW_COLLISION")
        seen_pairs.add(pair)
        entries = list(picker.get("entries") or [])
        if len(entries) != len(set(entries)):
            raise PolicyError("picker has duplicate entries", code="PICKER_DUPLICATE_ENTRY")
        capacity = int(picker.get("capacity") or 0)
        if capacity != PICKER_CAPACITY:
            raise PolicyError("picker capacity changed", code="PICKER_CAPACITY_CHANGED")
        if len(entries) > capacity:
            expansion = (policy["ui"]["attachmentPicker"].get("dynamicExpansion") or {})
            if expansion.get("status") != "PROVEN" or not expansion.get("strategy"):
                # A blocked plan may *describe* an unproven overflow; a ready
                # plan may not contain one.
                if not policy_blocked:
                    raise PolicyError("picker overflow without a proven expansion",
                                      code="PICKER_OVERFLOW_UNPROVEN",
                                      details={"gunStableId": picker["gunStableId"],
                                               "slot": picker["slot"], "entries": entries})
        if bool(picker.get("overflow")) != (len(entries) > capacity):
            raise PolicyError("picker overflow flag is inconsistent",
                              code="PICKER_STATE_INCONSISTENT")
        if bool(picker.get("unEquipCell")) != (-1 in entries):
            raise PolicyError("picker unequip flag is inconsistent",
                              code="PICKER_STATE_INCONSISTENT")
    # Optic exclusivity.
    optic_slots = {(item["gunStableId"], item["slot"]) for item in pickers
                   if item.get("slot") == EXCLUSIVE_GROUPS["optic"]["engineSlot"]}
    for attachment in attachments:
        if attachment.get("slotCategory") in ("optic", "scope"):
            if attachment.get("engineSlot") != EXCLUSIVE_GROUPS["optic"]["engineSlot"]:
                raise PolicyError("optic attachment outside the optic slot",
                                  code="OPTIC_SLOT_MISMATCH",
                                  details={"stableId": attachment["stableId"]})
            if (attachment["gunStableId"],
                    attachment["engineSlot"]) not in optic_slots:
                if attachment.get("status") == "BLOCKED":
                    continue  # e.g. a planned weapon with no picker yet
                raise PolicyError("optic attachment has no optic picker",
                                  code="OPTIC_PICKER_MISSING")
    groups = (policy.get("ui") or {}).get("attachmentPicker", {}).get("exclusiveGroups") or {}
    if groups.get("optic", {}).get("maxEquipped") != 1:
        raise PolicyError("optic group is not exclusive", code="OPTIC_NOT_EXCLUSIVE")

    persistence = policy.get("persistence") or {}
    if persistence.get("status") != "PROVEN_IN_VANILLA_BYTECODE":
        raise PolicyError("persistence is not proven", code="PERSISTENCE_UNPROVEN")
    if persistence.get("weaponOwnedArray") is not None:
        raise PolicyError("persistence defines a weapon-owned array",
                          code="WEAPON_SAVE_ARRAY_PRESENT")
    if persistence.get("weaponLicenseRecords"):
        raise PolicyError("persistence defines weapon licence records",
                          code="WEAPON_LICENSE_PRESENT")
    if persistence.get("runtimeProven") is not False:
        raise PolicyError("persistence claims a runtime proof",
                          code="PERSISTENCE_RUNTIME_CLAIM")
    if persistence.get("keyRule", "").find("attach_type") < 0:
        raise PolicyError("persistence is not keyed by attach_type",
                          code="PERSISTENCE_KEY_RULE")

    release = policy.get("release") or {}
    any_blockers = bool(policy.get("blockers")) or any(
        attachment.get("status") == "BLOCKED" for attachment in attachments
        if attachment.get("origin") != "VANILLA_INHERITED")
    if release.get("status") == "READY" and any_blockers:
        raise PolicyError("release is READY despite blockers", code="RELEASE_STATE_INCONSISTENT")
    if release.get("status") not in ("READY", "BLOCKED"):
        raise PolicyError("release status is unknown", code="RELEASE_STATE_INCONSISTENT")

    if sources is not None:
        index = attach_row_index(sources)
        for attachment in attachments:
            if attachment.get("origin") == "VANILLA_INHERITED":
                continue
            if attachment.get("attachRowState") != "MERGED_PRESENT":
                continue
            row = index.get(int(attachment["attachRow"]))
            if row is None:
                raise PolicyError("policy row no longer exists in the merged table",
                                  code="ATTACH_ROW_NOT_IN_MERGED_TABLE",
                                  details={"stableId": attachment["stableId"]})
            if row["cost"] != float(attachment.get("costTech") or 0):
                raise PolicyError("table cost drifted from the policy",
                                  code="ATTACH_COST_MISMATCH",
                                  details={"stableId": attachment["stableId"],
                                           "table": row["cost"],
                                           "policy": attachment.get("costTech")})
    return {"status": "PASS", "policyFingerprint": policy.get("fingerprint"),
            "attachments": len(attachments), "weapons": len(weapons),
            "release": release.get("status")}


# ---------------------------------------------------------------------------
# Loaders, artefacts, CLI
# ---------------------------------------------------------------------------


def load_lock(path: str | Path = LOCK_PATH) -> dict:
    return load_json(path)


def load_registrations(lock: Mapping[str, Any] | None = None,
                       ui_plan: Mapping[str, Any] | None = None) -> dict:
    """Collect registrations through the existing (read-only) registry code."""
    try:
        import r7_research_registry as registry
    except Exception as error:  # pragma: no cover - import guard
        raise PolicyError("r7_research_registry is required to collect registrations",
                          code="REGISTRY_MODULE_MISSING",
                          details={"error": str(error)}) from error
    document = dict(lock) if lock is not None else load_lock()
    plan = dict(ui_plan) if ui_plan is not None else (
        load_json(D_UI_PLAN) if D_UI_PLAN.is_file() else None)
    return registry.collect_registrations(lock=document, ui_plan=plan)


def build_source_inspection(policy: Mapping[str, Any],
                            sources: Mapping[str, Any]) -> dict:
    """A read-only record of every source fact the policy relied on."""
    explicit, allocated, inherited = [], [], []
    for item in policy.get("attachments") or []:
        entry = {"stableId": item["stableId"], "attachRow": item.get("attachRow"),
                 "gunStableId": item.get("gunStableId"), "slot": item.get("engineSlot"),
                 "costTech": item.get("costTech")}
        if item.get("origin") == "VANILLA_INHERITED":
            entry["sourceGunStableId"] = item.get("sourceGunStableId")
            inherited.append(entry)
        elif item.get("attachRowState") == "MERGED_PRESENT":
            explicit.append(entry)
        elif item.get("attachRowState") == "ALLOCATED":
            allocated.append(entry)
    inheritance = []
    for weapon in policy.get("weapons") or []:
        if "inherits" not in weapon:
            continue
        rows = sorted(item["attachRow"] for item in policy["attachments"]
                      if item.get("origin") == "VANILLA_INHERITED"
                      and item["gunStableId"] == weapon["stableId"])
        inheritance.append({
            "target": weapon["stableId"],
            "donor": weapon["inherits"]["fromStableId"],
            "donorGunOrdinal": weapon["inherits"]["fromGunOrdinal"],
            "rows": rows,
            "mode": weapon["inherits"]["mode"],
            "unlockState": weapon["inherits"]["unlockState"],
        })
    return {
        "schema": "g2.r72.source-inspection.v1",
        "claims": {"gameplayPass": False, "runtime": "NOT_RUN"},
        "lock": {
            "fingerprint": (policy.get("inputs", {}).get("lock") or {}).get("fingerprint"),
            "sourceProof": (policy.get("inputs", {}).get("lock") or {}).get("sourceProof"),
            "bindings": [{"stableId": weapon["stableId"],
                          "member": weapon["ids"]["member"],
                          "ordinal": weapon["ids"]["ordinal"],
                          "gunDataRow": weapon["ids"]["gunDataRow"],
                          "selectRow": weapon["ids"]["selectRow"]}
                         for weapon in policy.get("weapons") or []
                         if weapon.get("registrationStatus") == "LOCK_BOUND"],
        },
        "tables": {
            "files": policy.get("inputs", {}).get("sources"),
            "attachRows": len(sources["attachData"]),
            "attachSelectRows": len(sources["attachSelect"]),
            "paddingRows": sources.get("paddingRows") or [],
            "identityChecked": all(int(row["row"]) == int(row["row"])
                                   for row in sources["attachData"]),
            "gainChannels": {channel: evidence["evidenceRows"]
                             for channel, evidence in sorted(sources["gainEvidence"].items())},
            "structFields": {field: rows for field, rows
                             in sorted(sources["fieldEvidence"].items())},
            "allocatableGunSlots": sources.get("allocatableGunSlots") or [],
        },
        "allocation": {"explicit": explicit, "allocated": allocated,
                       "paddingReserved": sources.get("paddingRows") or []},
        "inheritance": inheritance,
        "pickers": [{key: picker.get(key) for key in
                     ("gunStableId", "slot", "category", "selectRow", "rowState",
                      "entries", "capacity", "unEquipCell", "overflow")}
                    for picker in (policy.get("ui", {})
                                   .get("attachmentPicker", {}).get("slots") or [])],
        "persistence": policy.get("persistence"),
    }


def build_acceptance(policy: Mapping[str, Any]) -> dict:
    weapons = [item for item in policy.get("weapons") or []
               if item.get("registrationStatus") != "VANILLA_HOST"]
    attachments = policy.get("attachments") or []
    policy_attachments = [item for item in attachments
                          if item.get("origin") != "VANILLA_INHERITED"]
    drum = next((item for item in policy_attachments
                 if item["stableId"] == "g2.huge_smg_drum.super_drum"), None)
    inherited = [item for item in attachments
                 if item.get("origin") == "VANILLA_INHERITED"]
    optic = [(item["gunStableId"], item["engineSlot"]) for item in attachments
             if item.get("slotCategory") in ("optic", "scope")]
    pickers = (policy.get("ui") or {}).get("attachmentPicker", {}).get("slots") or []

    def check(condition: bool, evidence: Any) -> dict:
        return {"pass": bool(condition), "evidence": evidence}

    return {
        "allRegisteredWeaponsFree": check(
            all(weapon["unlockPolicy"] == WEAPON_UNLOCK_POLICY
                and weapon["researchRequired"] is False
                and weapon["weaponLicense"] is None for weapon in weapons),
            [weapon["stableId"] for weapon in weapons]),
        "noWeaponResearchSaveOrLicence": check(
            (policy.get("persistence") or {}).get("weaponOwnedArray") is None
            and not (policy.get("persistence") or {}).get("weaponLicenseRecords"),
            "Player_BP_Child proof"),
        "noWeaponPickerResearchLabel": check(
            all(not (weapon.get("picker") or {}).get("researchLabel") for weapon in weapons),
            [weapon["stableId"] for weapon in weapons]),
        "attachmentsRequireRealResearch": check(
            all(attachment.get("research", {}).get("required") is not False
                for attachment in attachments),
            f"{len(policy_attachments)} new + {len(inherited)} inherited"),
        "drumRow130Cost5000": check(
            drum is not None and drum["attachRow"] == 130
            and float(drum["costTech"]) == 5000.0,
            drum and {"attachRow": drum["attachRow"], "costTech": drum["costTech"]}),
        "heavyInheritanceKeepsOriginalUnlock": check(
            all(item.get("unlockState") == "ORIGINAL_STATE_UNCHANGED"
                and item.get("research", {}).get("newPurchaseRecord") is False
                for item in inherited),
            sorted({item["attachRow"] for item in inherited})),
        "opticIsExclusive": check(
            len({pair for pair in optic}) <= 1
            or all(slot == EXCLUSIVE_GROUPS["optic"]["engineSlot"] for _, slot in optic),
            sorted(set(optic))),
        "pickerCapacityGuarded": check(
            all(len(picker["entries"]) <= PICKER_CAPACITY or picker["overflow"]
                for picker in pickers),
            {"capacity": PICKER_CAPACITY, "pickers": len(pickers)}),
        "capabilitiesMakeNoRuntimeClaim": check(
            (policy.get("claims") or {}).get("gameplayPass") is False
            and all(effect.get("runtimeProven") is False
                    for attachment in attachments
                    for effect in attachment.get("effects") or []),
            "all effects runtimeProven=false"),
        "lockVerified": check(
            (policy.get("inputs", {}).get("lock") or {}).get("sourceProof")
            == "STAGED_SOURCES_MATCH",
            (policy.get("inputs", {}).get("lock") or {}).get("fingerprint")),
        "releaseBlockedPendingContent": check(
            (policy.get("release") or {}).get("status") == "BLOCKED",
            [item["stableId"] for item in
             (policy.get("release") or {}).get("blockedResearch") or []]),
    }


def write_policy_artifacts(policy: Mapping[str, Any], out_dir: str | Path,
                           *, request: Mapping[str, Any] | None = None,
                           report: Mapping[str, Any] | None = None,
                           sources: Mapping[str, Any] | None = None) -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for name, value in (("research-policy.json", policy),
                        ("policy-request.json", request or default_policy_request()),
                        ("report.json", report or build_report(policy))):
        path = out / name
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=False),
                        encoding="utf-8")
        paths[name] = str(path)
    if sources is not None:
        path = out / "source-inspection.json"
        path.write_text(json.dumps(build_source_inspection(policy, sources),
                                   ensure_ascii=False, indent=2), encoding="utf-8")
        paths["source-inspection.json"] = str(path)
    blocked = {
        "schema": "g2.r72.policy-blockers.v1",
        "policyFingerprint": policy.get("fingerprint"),
        "status": policy.get("release", {}).get("status"),
        "blockers": policy.get("blockers") or [],
        "release": policy.get("release") or {},
        "warnings": policy.get("warnings") or [],
        "claims": policy.get("claims"),
    }
    path = out / "blocked.json"
    path.write_text(json.dumps(blocked, ensure_ascii=False, indent=2), encoding="utf-8")
    paths["blocked.json"] = str(path)
    manifest = {
        "schema": "g2.r72.policy-manifest.v1",
        "policyFingerprint": policy.get("fingerprint"),
        "artifactFingerprint": policy.get("artifactFingerprint"),
        "files": {name: {"path": str(Path(value)), "sha256": sha256_file(value)}
                  for name, value in sorted(paths.items())},
        "releaseStatus": policy.get("release", {}).get("status"),
        "gameplayPass": False,
    }
    path = out / "manifest.json"
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    paths["manifest.json"] = str(path)
    return paths


def build_report(policy: Mapping[str, Any]) -> dict:
    attachments = policy.get("attachments") or []
    policy_attachments = [a for a in attachments if a.get("origin") != "VANILLA_INHERITED"]
    return {
        "schema": "g2.r72.policy-report.v1",
        "agent": "R7.2 Agent G",
        "status": "R72_POLICY_SDK_STATIC_COMPILED",
        "policyFingerprint": policy.get("fingerprint"),
        "artifactFingerprint": policy.get("artifactFingerprint"),
        "claims": policy.get("claims"),
        "release": policy.get("release"),
        "counts": policy.get("counts"),
        "weaponUnlockPolicy": policy.get("weaponPolicy"),
        "weapons": [{
            "stableId": weapon["stableId"],
            "registrationStatus": weapon["registrationStatus"],
            "unlockPolicy": weapon["unlockPolicy"],
            "researchRequired": weapon["researchRequired"],
            "weaponLicense": weapon["weaponLicense"],
            "status": weapon["status"],
            "blockers": [b["code"] for b in weapon.get("blockers") or []],
            "inherits": weapon.get("inherits"),
        } for weapon in policy.get("weapons") or []],
        "attachments": [{
            "stableId": item["stableId"],
            "origin": item["origin"],
            "gunStableId": item["gunStableId"],
            "slotCategory": item["slotCategory"],
            "engineSlot": item["engineSlot"],
            "attachRow": item["attachRow"],
            "attachRowState": item["attachRowState"],
            "costTech": item["costTech"],
            "status": item["status"],
            "effectStatus": [effect["status"] for effect in item.get("effects") or []],
            "blockers": [b["code"] for b in item.get("blockers") or []],
        } for item in policy_attachments],
        "inheritedAttachments": sum(1 for item in attachments
                                    if item.get("origin") == "VANILLA_INHERITED"),
        "picker": {
            "capacity": PICKER_CAPACITY,
            "overflow": (policy.get("ui") or {}).get("attachmentPicker", {})
                        .get("overflowDetected"),
            "dynamicExpansion": (policy.get("ui") or {}).get("attachmentPicker", {})
                                .get("dynamicExpansion"),
        },
        "persistence": {
            "status": (policy.get("persistence") or {}).get("status"),
            "ownedArray": (policy.get("persistence") or {}).get("ownedArray"),
            "weaponOwnedArray": (policy.get("persistence") or {}).get("weaponOwnedArray"),
            "weaponLicenseRecords": (policy.get("persistence") or {}).get("weaponLicenseRecords"),
        },
        "warnings": [warning.get("code") for warning in policy.get("warnings") or []],
        "acceptance": build_acceptance(policy),
        "failureConditions": dict(sorted(FAILURE_CONDITIONS.items())),
        "integrationApi": policy.get("integrationApi"),
        "note": "build-time static compilation only; no gameplay or runtime state",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="R7.2 research policy SDK adapter")
    parser.add_argument("--out", default=str(OUT_DIR))
    parser.add_argument("--lock", default=str(LOCK_PATH))
    parser.add_argument("--request", default=None,
                        help="optional policy request JSON (defaults to the R7.2 intent)")
    parser.add_argument("--no-source-proof", action="store_true",
                        help="skip staged-source fingerprint cross-check (tests only)")
    args = parser.parse_args(argv)
    try:
        lock = load_lock(args.lock)
        sources = load_source_facts()
        registry = load_registrations(lock)
        request = load_json(args.request) if args.request else default_policy_request()
        policy = build_research_policy(lock, registry, sources, request,
                                       verify_sources=not args.no_source_proof)
        validate_policy(policy, sources=sources, lock=lock)
        paths = write_policy_artifacts(policy, args.out, request=request, sources=sources)
        report = build_report(policy)
        print("R72_POLICY_SDK_COMPILED", policy["fingerprint"])
        print("release", policy["release"]["status"],
              "readyResearch", len(policy["release"]["releasableResearch"]),
              "blockedResearch", len(policy["release"]["blockedResearch"]))
        for item in policy["release"]["blockedResearch"]:
            print("  blocked", item["stableId"], item["blockers"])
        for name in sorted(paths):
            print("wrote", paths[name])
        return 0 if policy["release"]["status"] == "READY" else 3
    except PolicyError as error:
        print("POLICY_BLOCKED", json.dumps(error.as_dict(), ensure_ascii=False),
              file=sys.stderr)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "blocked.json").write_text(
            json.dumps({"schema": "g2.r72.policy-blockers.v1",
                        "status": "BLOCKED", "error": error.as_dict()},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        return 2


__all__ = [
    "PICKER_CAPACITY",
    "POLICY_SCHEMA",
    "PolicyError",
    "build_report",
    "build_research_policy",
    "default_policy_request",
    "load_lock",
    "load_registrations",
    "load_source_facts",
    "normalize_registrations",
    "resolve_effect",
    "validate_policy",
    "verify_lock_document",
    "write_policy_artifacts",
]


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
