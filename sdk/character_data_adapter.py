"""Compile canonical character records into cooked enum and mesh-table edits."""

import math
import re
from collections.abc import Mapping
from copy import deepcopy

from . import weapon_id_allocator
from .content_lock import ContentID
from .content_registry import REGISTRY_SCHEMA
from .character_runtime_profile import PROFILE_KEYS, character_profile_options
from .weapon_extension_sdk import _sync_namemap

CHARACTER_KIND = "character"
FIELDS = ("body", "hair1", "hair2", "groom1", "groom2")
MESH_FIELDS = (
    ("body_path", "body"),
    ("hair_01_SK_path", "hair1"),
    ("hair_02_SK_path", "hair2"),
    ("hair_01_groom_path", "groom1"),
    ("hair_02_groom_path", "groom2"),
)
PENDING_ROUTES = ("selector_ui", "ability_cards", "animation_dispatch", "player_dispatch", "ai_dispatch", "save")
PATH_RE = re.compile(r"/Game/(?:[A-Za-z0-9_]+/)+[A-Za-z0-9_]+\.[A-Za-z0-9_]+")
NUMBERED = re.compile(r"(.*?)(\d+)")
ENUM_KEYS = {"$type", "Item1", "Item2"}
RUNTIME_KEYS = {"backpackCapacity", "skillSpecialties", *PROFILE_KEYS}
SPECIALTY_STATS = {"STR", "DEX", "VIT", "AGI", "INT", "POW"}


class CharacterDataError(ValueError):
    pass


def _require(condition, message):
    if not condition:
        raise CharacterDataError(message)


def _check_schema(registry):
    _require(isinstance(registry, Mapping) and isinstance(registry.get("contents"), Mapping), "registry must expose contents")
    _require(registry.get("schema") == REGISTRY_SCHEMA, "registry schema mismatch")


def character_runtime_options(cid, detail):
    result = {}
    if "backpackCapacity" in detail:
        capacity = detail["backpackCapacity"]
        _require(type(capacity) is int and 1 <= capacity <= 999,
                 f"{cid}: backpackCapacity must be an integer from 1 to 999")
        result["backpackCapacity"] = capacity
    if "skillSpecialties" in detail:
        pair = detail["skillSpecialties"]
        _require(isinstance(pair, (list, tuple)) and len(pair) == 2
                 and all(isinstance(stat, str) and stat in SPECIALTY_STATS for stat in pair)
                 and pair[0] != pair[1], f"{cid}: skillSpecialties must contain two distinct attribute codes")
        result["skillSpecialties"] = list(pair)
    try:
        result.update(character_profile_options(cid, detail))
    except ValueError as exc:
        raise CharacterDataError(str(exc)) from exc
    return result


def primary_hair_transform(transform):
    keys = {"translation", "rotation", "scale"}
    _require(isinstance(transform, Mapping) and set(transform) == keys,
             "hair1Transform requires translation, rotation (pitch/yaw/roll), and scale")
    for key, values in transform.items():
        _require(isinstance(values, (list, tuple)) and len(values) == 3
                 and all(type(value) in (int, float) and abs(value) <= 1e7 and math.isfinite(value)
                         for value in values)
                 and (key != "scale" or all(value > 0 for value in values)),
                 f"hair1Transform: invalid {key}")
    return {key: tuple(transform[key]) for key in keys}


def _detail(cid, record, mod_id, owned):
    detail = record.get("detail")
    _require(isinstance(detail, Mapping) and set(detail) - RUNTIME_KEYS == {"displayName", "meshVariants"},
             f"{cid}: invalid detail")
    label = detail["displayName"]
    _require(isinstance(label, str) and label.strip(), f"{cid}: invalid displayName")
    variants = detail["meshVariants"]
    _require(isinstance(variants, list) and len(variants) == 3, f"{cid}: meshVariants must be exactly three")
    cleaned = []
    for index, variant in enumerate(variants):
        _require(isinstance(variant, Mapping) and not set(variant) - {*FIELDS, "hair1Transform"}
                 and "body" in variant, f"{cid}: invalid variant {index}")
        values = {}
        for field in FIELDS:
            raw = variant.get(field)
            if field != "body" and raw is None:
                values[field] = None
                continue
            _require(isinstance(raw, str) and PATH_RE.fullmatch(raw) is not None and raw in owned, f"{cid}: {field} must be an owned concrete path")
            values[field] = raw
        if "hair1Transform" in variant:
            _require(values["hair1"] is not None, f"{cid}: hair1Transform requires hair1")
            values["hair1Transform"] = primary_hair_transform(variant["hair1Transform"])
        cleaned.append(values)
    return label, cleaned, character_runtime_options(cid, detail)


def _compile_enum(enum, characters, reserved_ceiling):
    out = deepcopy(enum)
    export = out["Exports"][0]
    names = export["Enum"]["Names"]
    _require(isinstance(names, list) and bool(names), "enum Names must be a non-empty list")
    numbered, sentinels, roots, prefixes = [], [], set(), set()
    for item in names:
        _require(isinstance(item, dict) and set(item) == ENUM_KEYS, "enum name item schema mismatch")
        full, ordinal = item.get("Item1"), item.get("Item2")
        _require(isinstance(full, str) and "::" in full and isinstance(ordinal, int) and not isinstance(ordinal, bool), "enum name values mismatch")
        root, short = full.rsplit("::", 1)
        roots.add(root)
        if short.upper().endswith("_MAX"):
            sentinels.append(item)
            continue
        match = NUMBERED.fullmatch(short)
        _require(match is not None and bool(match.group(1)), "enum member must have a numbered suffix")
        prefixes.add(match.group(1))
        numbered.append((ordinal, int(match.group(2)), item, short))
    _require(len(roots) == 1 and len(prefixes) == 1 and bool(numbered) and len(sentinels) == 1, "stock enum layout is not canonical")
    numbered.sort(key=lambda entry: entry[0])
    _require([entry[0] for entry in numbered] == list(range(len(numbered))), "stock enum ordinals must be contiguous")
    sentinel = sentinels[0]
    _require(sentinel["Item2"] == numbered[-1][0] + 1, "stock enum sentinel is inconsistent")
    max_value = sentinel["Item2"] + reserved_ceiling
    _require(max_value <= 255, "character enum has no room for MAX")
    root, prefix = roots.pop(), prefixes.pop()
    max_suffix = max(entry[1] for entry in numbered)
    template_item, template_short = deepcopy(numbered[-1][2]), numbered[-1][3]
    display = next(entry for entry in export["Data"] if entry.get("Name") == "DisplayNameMap")["Value"]
    _require(isinstance(display, list) and bool(display), "DisplayNameMap must be a non-empty list")
    for pair in display:
        _require(isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], Mapping) and isinstance(pair[0].get("Value"), str) and isinstance(pair[1], Mapping) and "CultureInvariantString" in pair[1], "DisplayNameMap pair schema mismatch")
    template_pair = deepcopy(next(pair for pair in display if pair[0]["Value"] == template_short))
    sentinel_ids = {id(pair) for pair in display if pair[0]["Value"].upper().endswith("_MAX")}
    bindings, additions, pairs = {}, [], []
    for character in characters:
        slot = character["slot"]
        ordinal = sentinel["Item2"] + slot - 1
        _require(ordinal < 255, "enum ordinal exceeds byte range")
        short = f"{prefix}{max_suffix + slot}"
        full = f"{root}::{short}"
        item = deepcopy(template_item)
        item["Item1"], item["Item2"] = full, ordinal
        additions.append(item)
        pair = deepcopy(template_pair)
        pair[0]["Value"], pair[1]["CultureInvariantString"] = short, character["label"]
        pair[1]["Namespace"] = "G2ModSDK"
        pair[1]["Value"] = character["id"] + ".displayName"
        pairs.append(pair)
        bindings[character["id"]] = {"ordinal": ordinal, "member": full}
    sentinel["Item2"] = max_value
    names[:] = [item for item in names if item is not sentinel] + additions + [sentinel]
    display[:] = [pair for pair in display if id(pair) not in sentinel_ids] + pairs + [pair for pair in display if id(pair) in sentinel_ids]
    _sync_namemap(out)
    return out, bindings


def _fill_row(row, variant):
    wanted = {logical: variant[field] or "None" for logical, field in MESH_FIELDS}
    seen = set()
    for prop in row["Value"]:
        _require(isinstance(prop, Mapping) and isinstance(prop.get("Name"), str), "mesh property schema mismatch")
        logical = weapon_id_allocator.key(prop["Name"])
        if logical not in wanted:
            continue
        try:
            prop["Value"][0]["Value"]["AssetPath"]["AssetName"] = wanted[logical]
        except (IndexError, KeyError, TypeError):
            raise CharacterDataError("mesh property path mismatch")
        seen.add(logical)
    _require(seen == set(wanted), "stock mesh row is missing character fields")


def _compile_mesh(mesh_table, characters, bindings):
    out = deepcopy(mesh_table)
    rows = weapon_id_allocator.rows(out)
    _require(isinstance(rows, list) and bool(rows), "mesh table rows must be a non-empty list")
    stock = []
    for row in rows:
        _require(isinstance(row, dict) and isinstance(row.get("Name"), str) and isinstance(row.get("Value"), list), "mesh table row schema mismatch")
        _require(row["Name"].isdigit(), "mesh row Name must be numeric")
        stock.append((int(row["Name"]), row))
    stock.sort(key=lambda entry: entry[0])
    max_name, template = stock[-1][0], deepcopy(stock[-1][1])
    for character in characters:
        start = max_name + 3 * (character["slot"] - 1) + 1
        names = [str(start + index) for index in range(3)]
        for name, variant in zip(names, character["variants"]):
            row = deepcopy(template)
            row["Name"] = name
            _fill_row(row, variant)
            rows.append(row)
        bindings[character["id"]]["meshRows"] = names
    _sync_namemap(out)
    return out


def compile_character_data(registry, enum, mesh_table, owned_object_paths):
    """Return deep-copied enum/mesh-table edits, bindings, and pending routes."""
    _check_schema(registry)
    _require(isinstance(owned_object_paths, Mapping), "owned_object_paths must be a mapping")
    characters = []
    for cid, record in registry["contents"].items():
        _require(isinstance(record, Mapping), f"{cid}: invalid registry record")
        if record.get("kind") != CHARACTER_KIND:
            continue
        provenance = record.get("provenance")
        mod_id = provenance.get("modId") if isinstance(provenance, Mapping) else None
        _require(isinstance(mod_id, str) and bool(mod_id) and ContentID.parse(cid, owner=mod_id) is not None, f"{cid}: invalid provenance or content id")
        slot = record.get("slot")
        _require(isinstance(slot, int) and not isinstance(slot, bool) and slot >= 1, f"{cid}: invalid slot")
        owned = owned_object_paths.get(mod_id)
        _require(isinstance(owned, (set, frozenset)), f"{cid}: owned paths must be a set")
        label, variants, runtime = _detail(cid, record, mod_id, owned)
        characters.append({"id": cid, "slot": slot, "label": label, "variants": variants, "runtime": runtime})
    characters.sort(key=lambda character: (character["slot"], str(character["id"])))
    _require(len({character["slot"] for character in characters}) == len(characters), "character slots must be unique")
    reserved = (slot for index in ("slots", "tombstones")
                for cid, slot in registry["contentLock"][index].items()
                if ContentID.parse(cid).kind == CHARACTER_KIND)
    out_enum, bindings = _compile_enum(enum, characters, max(reserved, default=0))
    out_mesh = _compile_mesh(mesh_table, characters, bindings)
    return {
        "enum": out_enum,
        "meshTable": out_mesh,
        "bindings": bindings,
        "runtimeOptions": {bindings[c["id"]]["ordinal"]: c["runtime"] for c in characters if c["runtime"]},
        "primaryHair": {row: variant.get("hair1Transform", {
            "translation": (0, 0, 0), "rotation": (0, 0, 0), "scale": (1, 1, 1),
        }) for c in characters for row, variant in zip(bindings[c["id"]]["meshRows"], c["variants"])
                        if variant["hair1"] is not None},
        "pendingRoutes": [{"route": route, "status": "pending"} for route in PENDING_ROUTES],
    }
