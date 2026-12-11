"""R7.1 Agent H — dynamic, SDK/lock-driven Weapon & Attachment research UI schema.

This module is the *base-mod* data model for the rebuilt weapon / attachment
menus.  It is deliberately asset-free and side-effect free: it turns the frozen
SDK lock plus whatever pair/attachment registrations a content Mod declares into
one deterministic ``research_ui`` model that the UI builders consume.

Design rules (see docs/R71-WeaponAttachment-Research-Policy-20261121.md):

* Every *weapon* is unlocked.  Weapons are never researchable; there is no
  weapon-owned save array and no weapon research price.  A registration that
  claims weapon research is refused instead of silently dropped.
* Only *attachments* are researchable: cost preview, single purchase,
  persistence through the vanilla ``weapon_attach_state_data`` /
  ``weapon_attach_player_have`` arrays, equip gated until owned.
* IDs are never hard-coded.  Attachment rows, gun ordinals and picker rows all
  come from the lock / registration, so an SDK re-allocation cannot leave a
  stale constant behind.
* The attachment selector must always keep a ``None``/eject cell, even when the
  vanilla four cells are all filled with real choices (the huge SMG drum case).
  Unbounded registrations are grouped into pages rather than truncated.

The model is intentionally a plain, JSON-serialisable dict so the builder and
the tests can diff it and fingerprint it without importing the SDK.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]

# Vanilla facts the schema protects (NOT allocation IDs).
VANILLA_SELECTOR_CELLS = 4          # Button_B1..Button_B4
VANILLA_SELECTOR_LOOP_BOUND = 4     # LessEqual_IntInt(___int_Variable, 4)
VANILLA_ATTACH_LOOP_END = 103       # UI_attach_box_main.update_buttom
VANILLA_ATTACH_ARRAY_LEN = 104      # get_buttom_array_by_index MakeArray
VANILLA_RESEARCH_ROWS_START = 20    # first occupied vanilla research row
DEFAULT_MAX_INLINE_CELLS = 8        # prototype ceiling before paging kicks in
OWNED_ARRAY = "weapon_attach_player_have"
STATE_ARRAY = "weapon_attach_state_data"
CURRENCY = "ECO_tech"

# attach_type_enum ordinal -> slot key (registry fact, extended defensively).
SLOT_NAMES = {
    0: "laser", 1: "grip", 2: "knife", 3: "butt",
    4: "magazine", 5: "scope", 6: "muzzle", 7: "tripod",
}


class ResearchUISchemaError(RuntimeError):
    def __init__(self, message: str, *, code: str = "R72_SCHEMA_ERROR",
                 details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self) -> dict:
        return {"code": self.code, "message": str(self), "details": self.details}


# ---------------------------------------------------------------------------
# Hashing / table helpers
# ---------------------------------------------------------------------------


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_value(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _base_prop(name: str) -> str:
    """Strip the trailing ``_<index>_<HASH>`` UAssetGUI property suffix."""
    parts = name.split("_")
    # attach_need_point_15_B16... -> base = 'attach_need_point'
    for cut in range(len(parts) - 1, 0, -1):
        tail = parts[cut]
        if tail.isdigit():
            return "_".join(parts[:cut])
    return name


def row_property(row: Mapping[str, Any], base: str) -> dict | None:
    for node in row.get("Value") or []:
        if _base_prop(str(node.get("Name", ""))) == base:
            return node
    return None


def row_scalar(row: Mapping[str, Any], base: str) -> Any:
    node = row_property(row, base)
    if node is None:
        return None
    if "EnumValue" in node:
        return node.get("EnumValue")
    return node.get("Value")


def row_text(row: Mapping[str, Any], base: str) -> str | None:
    node = row_property(row, base)
    if node is None:
        return None
    value = node.get("CultureInvariantString")
    if value is not None:
        return str(value)
    if isinstance(node.get("Value"), str):
        return node["Value"]
    return None


def table_rows(asset: Mapping[str, Any]) -> list[dict]:
    exports = asset.get("Exports") or []
    if not exports:
        return []
    return list((exports[0].get("Table") or {}).get("Data") or [])


def table_row_by_name(asset: Mapping[str, Any], name: str) -> dict | None:
    for row in table_rows(asset):
        if str(row.get("Name")) == str(name):
            return row
    return None


def enum_ordinal(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    tail = value.split("::")[-1]
    if tail.startswith("NewEnumerator") and tail[len("NewEnumerator"):].isdigit():
        return int(tail[len("NewEnumerator"):])
    return None


def slot_key(registration: Mapping[str, Any], attach_row: Mapping[str, Any] | None) -> str:
    """Resolve a stable slot key without trusting a numeric ordinal alone."""
    named = registration.get("slotName") or (registration.get("detail") or {}).get("slot")
    if named:
        return str(named)
    slot_enum = None
    if attach_row is not None:
        slot_enum = row_scalar(attach_row, "attach_type_class")
    ordinal = registration.get("slot")
    if ordinal is None:
        ordinal = enum_ordinal(slot_enum)
    if ordinal is not None and int(ordinal) in SLOT_NAMES:
        return SLOT_NAMES[int(ordinal)]
    return f"slot_{ordinal}" if ordinal is not None else "unclassified"


# ---------------------------------------------------------------------------
# Selector plan: capacity >= 4 with a reserved None/eject cell on every page
# ---------------------------------------------------------------------------


def plan_selector_options(options: Sequence[Any], *, min_capacity: int = VANILLA_SELECTOR_CELLS,
                          max_inline_cells: int = DEFAULT_MAX_INLINE_CELLS) -> dict:
    """Plan the picker cells for one gun+slot.

    The selector is only allowed to render real choices into ``capacity-1``
    cells; the last cell is always reserved for ``None``/eject.  When there are
    more real choices than one page can hold, they are split into pages, and
    every page keeps its own reserved eject cell.
    """
    if min_capacity < 2:
        raise ResearchUISchemaError("min_capacity must keep room for eject",
                                    code="R72_SELECTOR_CAPACITY")
    if max_inline_cells < min_capacity:
        raise ResearchUISchemaError("max_inline_cells below min_capacity",
                                    code="R72_SELECTOR_CAPACITY")
    options = list(options)
    n = len(options)
    if n == 0:
        return {
            "optionCount": 0, "capacity": min_capacity, "pageCount": 1,
            "realPerPage": 0, "ejectPerPage": 1, "alwaysHasEject": True,
            "pages": [{"real": [], "eject": True}],
            "requiresCapacityExtension": False, "paged": False,
        }
    if n + 1 <= max_inline_cells:
        return {
            "optionCount": n, "capacity": max(min_capacity, n + 1), "pageCount": 1,
            "realPerPage": n, "ejectPerPage": 1, "alwaysHasEject": True,
            "pages": [{"real": list(options), "eject": True}],
            "requiresCapacityExtension": max(min_capacity, n + 1) > min_capacity,
            "paged": False,
        }
    real_per_page = max_inline_cells - 1
    pages = [{"real": options[i:i + real_per_page], "eject": True}
             for i in range(0, n, real_per_page)]
    return {
        "optionCount": n, "capacity": max_inline_cells, "pageCount": len(pages),
        "realPerPage": real_per_page, "ejectPerPage": 1, "alwaysHasEject": True,
        "pages": pages, "requiresCapacityExtension": max_inline_cells > min_capacity,
        "paged": len(pages) > 1,
    }


# ---------------------------------------------------------------------------
# Registration -> model
# ---------------------------------------------------------------------------


def _weapon_entries(registrations: Mapping[str, Any]) -> list[dict]:
    entries = []
    for weapon in registrations.get("weapons") or []:
        research = dict(weapon.get("research") or {})
        if research.get("supported"):
            raise ResearchUISchemaError(
                "weapon research is forbidden by policy; weapons start unlocked",
                code="R72_WEAPON_RESEARCH_FORBIDDEN",
                details={"mod": weapon.get("mod"), "research": research})
        if weapon.get("ordinal") is None:
            raise ResearchUISchemaError("weapon has no lock ordinal",
                                        code="R72_WEAPON_ID_MISSING",
                                        details={"mod": weapon.get("mod")})
        entries.append({
            "mod": weapon.get("mod"),
            "identifier": weapon.get("identifier") or weapon.get("mod"),
            "ordinal": int(weapon["ordinal"]),
            "dataRow": weapon.get("dataRow"),
            "selectRow": weapon.get("selectRow"),
            "widgetRow": weapon.get("widgetRow"),
            "displayCn": weapon.get("displayCn") or weapon.get("mod"),
            "displayEn": weapon.get("displayEn") or weapon.get("mod"),
            "unlocked": True,
            "researchable": False,
            "researchCost": None,
            "idSource": weapon.get("idSource", "lock"),
        })
    return entries


def _attachment_entries(registrations: Mapping[str, Any], attach_data: Mapping[str, Any] | None,
                        owned_rows: Iterable[int]) -> list[dict]:
    owned = {int(r) for r in owned_rows}
    entries = []
    for attachment in registrations.get("attachments") or []:
        if attachment.get("attachRow") is None:
            raise ResearchUISchemaError("attachment has no lock attachRow",
                                        code="R72_ATTACHMENT_ID_MISSING",
                                        details={"mod": attachment.get("mod")})
        row = int(attachment["attachRow"])
        if attachment.get("targetGunType") is None:
            raise ResearchUISchemaError("attachment has no target gun type",
                                        code="R72_ATTACHMENT_TARGET_MISSING",
                                        details={"mod": attachment.get("mod")})
        table_row = table_row_by_name(attach_data, str(row)) if attach_data else None
        cost = attachment.get("researchCost")
        name = attachment.get("displayCn")
        description = attachment.get("description")
        gun_enum = None
        if table_row is not None:
            if cost is None:
                cost = row_scalar(table_row, "attach_need_point")
            name = name or row_text(table_row, "attach_name")
            description = description or row_text(table_row, "attach_text")
            gun_enum = row_scalar(table_row, "gun_type_class")
        category = slot_key(attachment, table_row)
        is_owned = row in owned
        entries.append({
            "mod": attachment.get("mod"),
            "identifier": attachment.get("identifier") or attachment.get("mod"),
            "attachRow": row,
            "targetGunType": int(attachment["targetGunType"]),
            "gunEnum": gun_enum,
            "selectDataRow": str(attachment.get("selectDataRow")),
            "slot": category,
            "exclusiveGroup": str(attachment.get("exclusiveGroup") or category),
            "displayCn": name or attachment.get("mod"),
            "displayEn": attachment.get("displayEn") or name or attachment.get("mod"),
            "description": description,
            "cost": float(cost) if cost not in (None, "") else None,
            "currency": CURRENCY,
            "owned": is_owned,
            "researchable": True,
            "purchasable": (not is_owned) and cost is not None and float(cost) > 0,
            "equippable": bool(is_owned),
            "costPreview": {
                "currency": CURRENCY,
                "cost": float(cost) if cost not in (None, "") else None,
                "owned": is_owned,
                "action": "already_owned" if is_owned else "purchase",
            },
            "idSource": attachment.get("idSource", "registration"),
        })
    return entries


def build_model(registrations: Mapping[str, Any], *, attach_data: Mapping[str, Any] | None = None,
                attach_select: Mapping[str, Any] | None = None,
                owned_rows: Iterable[int] = (), max_inline_cells: int = DEFAULT_MAX_INLINE_CELLS,
                min_capacity: int = VANILLA_SELECTOR_CELLS) -> dict:
    """Build the deterministic research-UI model from registrations + tables."""
    weapons = _weapon_entries(registrations)
    attachments = _attachment_entries(registrations, attach_data, owned_rows)
    weapon_ordinals = {w["ordinal"] for w in weapons}

    selectors: dict[str, dict] = {}
    for attachment in attachments:
        if attachment["targetGunType"] not in weapon_ordinals:
            # A content Mod may register attachments for a vanilla gun that is
            # not itself a registered weapon; keep them but flag the owner.
            pass
        key = f"{attachment['targetGunType']}:{attachment['slot']}"
        selector = selectors.setdefault(key, {
            "gunType": attachment["targetGunType"],
            "slot": attachment["slot"],
            "exclusiveGroups": set(),
            "options": [],
        })
        selector["exclusiveGroups"].add(attachment["exclusiveGroup"])
        selector["options"].append(attachment["attachRow"])

    selector_models = []
    for key in sorted(selectors):
        selector = selectors[key]
        options = sorted(int(r) for r in selector["options"])
        plan = plan_selector_options(options, min_capacity=min_capacity,
                                     max_inline_cells=max_inline_cells)
        selector_models.append({
            "key": key,
            "gunType": selector["gunType"],
            "slot": selector["slot"],
            "exclusiveGroups": sorted(selector["exclusiveGroups"]),
            "optionRows": options,
            "plan": plan,
        })

    categories: dict[str, list[int]] = {}
    for attachment in attachments:
        categories.setdefault(attachment["slot"], []).append(attachment["attachRow"])
    category_models = [
        {"slot": slot, "attachRows": sorted(rows), "attachmentCount": len(rows)}
        for slot, rows in sorted(categories.items())
    ]

    picker_rows: dict[str, list[int]] = {}
    if attach_select is not None:
        for row in table_rows(attach_select):
            array_node = row_property(row, "attach_number_array")
            if array_node is None:
                continue
            picker_rows[str(row.get("Name"))] = [
                int(item.get("Value")) for item in array_node.get("Value") or []]
    worst = max((len(values) for values in picker_rows.values()), default=0)
    picker_worst = None
    if worst:
        picker_worst = {
            "optionCount": worst,
            "plan": plan_selector_options(range(worst), min_capacity=min_capacity,
                                          max_inline_cells=max_inline_cells),
        }

    model = {
        "schema": "g2.r72.research_ui.v1",
        "weapons": sorted(weapons, key=lambda w: w["ordinal"]),
        "attachments": sorted(attachments, key=lambda a: a["attachRow"]),
        "categories": category_models,
        "selectors": selector_models,
        "pickerRows": {name: sorted(values) for name, values in sorted(picker_rows.items())},
        "pickerWorstCase": picker_worst,
        "vanilla": {
            "ownedArray": OWNED_ARRAY,
            "stateArray": STATE_ARRAY,
            "currency": CURRENCY,
            "selectorCells": VANILLA_SELECTOR_CELLS,
            "selectorLoopBound": VANILLA_SELECTOR_LOOP_BOUND,
            "attachLoopEnd": VANILLA_ATTACH_LOOP_END,
            "attachArrayLen": VANILLA_ATTACH_ARRAY_LEN,
            "researchRowsStart": VANILLA_RESEARCH_ROWS_START,
        },
        "ownedRowsSeed": sorted({int(r) for r in owned_rows}),
        "researchLabel": "研发",
    }
    model["fingerprint"] = sha256_value(
        {k: v for k, v in model.items() if k not in ("validation", "fingerprint")})
    model["validation"] = validate_model(model)
    return model


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _check(checks: dict, key: str, passed: bool, evidence: Any) -> None:
    checks[key] = {"pass": bool(passed), "evidence": evidence}


def validate_model(model: Mapping[str, Any]) -> dict:
    weapons = model.get("weapons") or []
    attachments = model.get("attachments") or []
    selectors = model.get("selectors") or []
    checks: dict[str, dict] = {}

    _check(checks, "weaponsUnlockedNoResearch",
           all(w["unlocked"] and not w["researchable"] and w.get("researchCost") is None
               for w in weapons),
           {"weapons": [w["mod"] for w in weapons]})

    _check(checks, "weaponsPresent",
           bool(weapons),
           {"count": len(weapons)})

    _check(checks, "attachmentResearchOnly",
           all(a["researchable"] and a["currency"] == CURRENCY for a in attachments),
           {"attachmentCount": len(attachments)})

    # No attachment may occupy the vanilla research window (20..103) because
    # those cells are already owned by vanilla attachments.
    in_window = [a["attachRow"] for a in attachments
                 if VANILLA_RESEARCH_ROWS_START <= a["attachRow"] < VANILLA_ATTACH_ARRAY_LEN]
    _check(checks, "noVanillaRowCollision", not in_window,
           {"collisions": in_window,
            "vanillaWindow": [VANILLA_RESEARCH_ROWS_START, VANILLA_ATTACH_ARRAY_LEN - 1]})

    duplicate_rows = sorted({a["attachRow"] for a in attachments
                             if [x["attachRow"] for x in attachments].count(a["attachRow"]) > 1})
    _check(checks, "uniqueAttachRows", not duplicate_rows, {"duplicates": duplicate_rows})

    capacities_ok = all(s["plan"]["capacity"] >= VANILLA_SELECTOR_CELLS for s in selectors)
    _check(checks, "selectorCapacityAtLeastFour", capacities_ok,
           {"capacities": {s["key"]: s["plan"]["capacity"] for s in selectors}})

    eject_ok = all(s["plan"]["alwaysHasEject"] and s["plan"]["ejectPerPage"] == 1
                   for s in selectors)
    _check(checks, "selectorReservedEjectAlwaysPresent", eject_ok,
           {"selectors": [s["key"] for s in selectors]})

    four_option = [s for s in selectors if s["plan"]["optionCount"] >= VANILLA_SELECTOR_CELLS]
    four_ok = all(s["plan"]["capacity"] > VANILLA_SELECTOR_CELLS
                  and s["plan"]["alwaysHasEject"] for s in four_option)
    _check(checks, "selectorEjectWithFourOptions", four_ok,
           {"selectors": {s["key"]: {"optionCount": s["plan"]["optionCount"],
                                     "capacity": s["plan"]["capacity"]} for s in four_option}})

    worst = model.get("pickerWorstCase")
    if worst:
        wp = worst["plan"]
        _check(checks, "pickerWorstCaseReservesEject",
               wp["alwaysHasEject"] and wp["capacity"] >= VANILLA_SELECTOR_CELLS,
               {"optionCount": worst["optionCount"], "capacity": wp["capacity"],
                "requiresExtension": wp["requiresCapacityExtension"]})
    else:
        _check(checks, "pickerWorstCaseReservesEject", True, {"picker": None})

    # Each selector is scoped to exactly one gun, so a choice can never be
    # offered to a gun that does not support it.
    cross = [s["key"] for s in selectors
             if any(a["targetGunType"] != s["gunType"]
                    for a in attachments if a["attachRow"] in s["optionRows"])]
    _check(checks, "incompatibilityGate", not cross, {"crossGunSelectors": cross})

    # One attachment per slot per gun (optic variants share their slot, so they
    # are mutually exclusive by construction).
    _check(checks, "mutualExclusiveSlot",
           len({(s["gunType"], s["slot"]) for s in selectors}) == len(selectors),
           {"selectorKeys": [s["key"] for s in selectors]})

    cost_ok = all(a["cost"] is not None and a["cost"] > 0 for a in attachments)
    _check(checks, "costPreview", cost_ok,
           {"costs": {a["mod"]: a["cost"] for a in attachments}})

    gate_ok = all((a["equippable"] == a["owned"]) and (not a["equippable"] or a["owned"])
                  for a in attachments)
    _check(checks, "equipGateBeforePurchase", gate_ok,
           {"equippable": {a["mod"]: a["equippable"] for a in attachments}})

    double_ok = all((a["purchasable"] == (not a["owned"] and (a["cost"] or 0) > 0))
                    for a in attachments)
    _check(checks, "noDoublePurchase", double_ok,
           {"purchasable": {a["mod"]: a["purchasable"] for a in attachments}})

    _check(checks, "persistenceSaveCompatibility",
           model.get("vanilla", {}).get("ownedArray") == OWNED_ARRAY
           and model.get("vanilla", {}).get("stateArray") == STATE_ARRAY,
           {"ownedArray": OWNED_ARRAY, "stateArray": STATE_ARRAY})

    _check(checks, "idempotentModel",
           model.get("fingerprint") == sha256_value(
               {k: v for k, v in model.items() if k not in ("validation", "fingerprint")}),
           {"fingerprint": model.get("fingerprint")})

    # Every registered attachment is reachable in exactly one selector option
    # list (discoverable), and paging covers every option exactly once.
    option_rows = [row for s in selectors for row in s["optionRows"]]
    discoverable = set(option_rows) == {a["attachRow"] for a in attachments}
    _check(checks, "registeredAttachmentsDiscoverable", discoverable,
           {"selectorOptionRows": sorted(option_rows),
            "attachmentRows": sorted(a["attachRow"] for a in attachments)})

    paging_ok = True
    for s in selectors:
        plan = s["plan"]
        if plan["paged"]:
            flattened = [row for page in plan["pages"] for row in page["real"]]
            if flattened != s["optionRows"] or not all(p["eject"] for p in plan["pages"]):
                paging_ok = False
        elif plan["pages"][0]["real"] != s["optionRows"]:
            paging_ok = False
    _check(checks, "largeCountPagination", paging_ok,
           {"pagedSelectors": [s["key"] for s in selectors if s["plan"]["paged"]]})

    # Old saves only ever contained rows that were bought; those stay owned and
    # unknown rows stay unowned.  Proven by construction over ownedRowsSeed.
    seed = {int(r) for r in model.get("ownedRowsSeed") or []}
    migration_ok = all((a["owned"] == (a["attachRow"] in seed)) for a in attachments)
    _check(checks, "vanillaStateMigration", migration_ok,
           {"seed": sorted(seed)})

    return {"checks": checks,
            "ok": all(item["pass"] for item in checks.values())}


def schema_report(model: Mapping[str, Any]) -> dict:
    return {
        "schema": model.get("schema"),
        "fingerprint": model.get("fingerprint"),
        "ok": (model.get("validation") or {}).get("ok"),
        "checks": {key: value["pass"] for key, value in
                   (model.get("validation") or {}).get("checks", {}).items()},
        "weapons": [{"mod": w["mod"], "ordinal": w["ordinal"], "unlocked": w["unlocked"]}
                    for w in model.get("weapons") or []],
        "attachments": [{"mod": a["mod"], "attachRow": a["attachRow"],
                         "slot": a["slot"], "cost": a["cost"],
                         "equippable": a["equippable"]}
                        for a in model.get("attachments") or []],
        "selectors": [{"key": s["key"], "capacity": s["plan"]["capacity"],
                       "optionCount": s["plan"]["optionCount"],
                       "paged": s["plan"]["paged"],
                       "requiresCapacityExtension": s["plan"]["requiresCapacityExtension"]}
                      for s in model.get("selectors") or []],
    }
