"""Build the research dropdown catalog from the merged game tables and SDK lock."""
from __future__ import annotations

import math

from r72_research_ui_schema import ResearchUISchemaError, row_scalar, row_text, table_rows


# Tuple order is the requested visible sort order.
STYLES = {
    "available": ("lightGray", None),
    "insufficient": ("darkGray", None),
    "owned": ("yellow", None),
    "prerequisite": ("darkGray", "blackDiagonal"),
}


def build_catalog(gun_select, attach_select, attach_data, lock, *, prerequisites=None):
    """Use the same attachment ID for dropdown selection and native purchase."""
    prerequisites = prerequisites or {}
    sdk_by_member = {}
    weapon_ids = set()
    for claim_id, binding in lock["bindings"].items():
        weapon_id = binding.get("weaponId", claim_id)
        member = binding["member"]
        if member in sdk_by_member or weapon_id in weapon_ids:
            raise ResearchUISchemaError(f"duplicate SDK weapon identity {weapon_id} or {member}")
        weapon_ids.add(weapon_id)
        sdk_by_member[member] = (weapon_id, str(binding["selectRow"]))

    weapons_by_member = {}
    for row in table_rows(gun_select):
        member = row_scalar(row, "gun_type")
        sdk_binding = sdk_by_member.get(member)
        if not member or member in weapons_by_member:
            raise ResearchUISchemaError(f"missing or duplicate gun type in select row {row['Name']}")
        if sdk_binding and sdk_binding[1] != str(row["Name"]):
            raise ResearchUISchemaError(f"SDK select row drifted for {sdk_binding[0]}")
        label = row_text(row, "gun_name_CN")
        weapons_by_member[member] = {
            "id": sdk_binding[0] if sdk_binding else member,
            "member": member,
            "label": label,
            "labelEn": row_text(row, "gun_name_EN") or label,
            "attachments": {},
        }
    if missing := set(sdk_by_member) - set(weapons_by_member):
        raise ResearchUISchemaError(f"SDK gun types absent from selection table: {sorted(missing)}")

    attachment_by_row = {int(row["Name"]): row for row in table_rows(attach_data)}
    seen = set()
    for row in table_rows(attach_select):
        options = [int(option["Value"]) for option in row_scalar(row, "attach_number_array") or ()
                   if int(option["Value"]) > 0]
        if not options:
            continue
        member = row_scalar(row, "weapon_type")
        if member not in weapons_by_member:
            raise ResearchUISchemaError(f"unregistered attachment target {member}")
        slot = row_scalar(row, "attach_type")
        weapon = weapons_by_member[member]
        for attach_id in options:
            data = attachment_by_row.get(attach_id)
            if not data or row_scalar(data, "attach_type") != attach_id:
                raise ResearchUISchemaError(f"attachment row {attach_id} has no native ownership ID")
            options_by_id = weapon["attachments"]
            if attach_id in options_by_id:
                if options_by_id[attach_id]["slot"] != slot:
                    raise ResearchUISchemaError(f"attachment {attach_id} appears in two slots for {member}")
                continue
            cost = float(row_scalar(data, "attach_need_point"))
            if not math.isfinite(cost) or cost < 0:
                raise ResearchUISchemaError(f"attachment row {attach_id} has invalid price")
            requirement = prerequisites.get(attach_id)
            if requirement is not None:
                for key in ("mission", "text"):
                    if not isinstance(requirement.get(key), str) or not requirement[key].strip():
                        raise ResearchUISchemaError(f"attachment row {attach_id} has incomplete prerequisite")
                requirement = {"mission": requirement["mission"], "text": requirement["text"],
                               **({"questIndex": requirement["questIndex"]} if "questIndex" in requirement else {})}
            options_by_id[attach_id] = {
                "row": attach_id, "unlockId": attach_id, "slot": slot, "cost": cost,
                "label": row_text(data, "attach_name"),
                "effect": row_text(data, "attach_text"),
                "prerequisite": requirement,
            }
            seen.add(attach_id)
    if missing := set(prerequisites) - seen:
        raise ResearchUISchemaError(f"prerequisites have no selectable attachment: {sorted(missing)}")
    return {weapon["id"]: {**weapon, "attachments": list(weapon["attachments"].values())}
            for member, weapon in weapons_by_member.items()
            if weapon["attachments"] or member in sdk_by_member}


def weapon_options(catalog, weapon_id, points, *, owned_rows=(), completed_missions=()):
    """Recompute on selection, currency, ownership or mission state changes."""
    owned = set(owned_rows)
    completed = set(completed_missions)
    options = []
    for attachment in catalog[weapon_id]["attachments"]:
        requirement = attachment["prerequisite"]
        reason = None
        if attachment["unlockId"] in owned:
            state = "owned"
        elif requirement and requirement["mission"] not in completed:
            state, reason = "prerequisite", requirement["text"]
        elif points < attachment["cost"]:
            state, reason = "insufficient", "目前研究点数不足"
        else:
            state = "available"
        color, pattern = STYLES[state]
        options.append({**attachment, "state": state, "reason": reason, "currentPoints": points,
                        "canResearch": state == "available", "color": color, "pattern": pattern})
    rank = {state: i for i, state in enumerate(STYLES)}
    return sorted(options, key=lambda item: rank[item["state"]])


def write_candidate_catalog(candidate, *, output=None, registrations=None):
    from r72_feedback_candidate import B, GUN_TABLE, K
    from r72_research_policy_sdk import LOCK_PATH

    output = output or candidate / "research-catalog"
    output.mkdir(parents=True, exist_ok=False)
    members = B.load(candidate / "manifest.json")["members"]
    sources = {
        "gun_select": B.path("Table_gun_select_table"),
        "attach_select": f"{GUN_TABLE}/Table_attach_select_data.uasset",
        "attach_data": f"{GUN_TABLE}/table/Table_attach_data.uasset",
    }
    readbacks = {}
    for key, relative in sources.items():
        source = candidate / "staging" / relative
        export = relative.removesuffix(".uasset") + ".uexp"
        for member in (relative, export):
            if B.sha(candidate / "staging" / member) != members[member]:
                raise ResearchUISchemaError(f"candidate source differs from manifest: {member}")
        readbacks[key] = K.gui_to_json(source, output / f"{key}-readback.json")
    lock = B.load(LOCK_PATH)
    prerequisites = None
    if registrations is not None:
        from r72_research_quest_gate import requirements_from_registrations

        prerequisites = requirements_from_registrations(registrations)
    catalog = build_catalog(**readbacks, lock=lock, prerequisites=prerequisites)
    B.dump({"lockFingerprint": lock["fingerprint"], "assets": sources, "weapons": catalog},
           output / "catalog.json")
    return catalog


if __name__ == "__main__":
    from argparse import ArgumentParser
    from pathlib import Path

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    catalog = write_candidate_catalog(args.candidate.resolve())
    print(f"{len(catalog)} weapons, {len({a['unlockId'] for w in catalog.values() for a in w['attachments']})} unlocks")
