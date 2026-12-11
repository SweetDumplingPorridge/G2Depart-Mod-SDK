"""Build-time Weapon/Attachment Extension SDK (R7).

This module is deliberately build-time only.  It reads the original cooked
asset JSON that the project already extracted under ``research/PTRD/json`` and
produces *one* merged delta per original asset.  It never writes a Pak, never
touches the installed game, and never claims a published-game result.

The extension contract is documented in
``docs/R7-AgentD-WeaponExtension-SDK与动态UI.md``.  A Mod directory exposes
``mod.py`` with:

* ``MOD_ID``
* ``register(registry)`` using ``frameworks.weapon_framework`` primitives plus
  the new ``register_asset_operation`` / ``register_ui_extension`` methods
* ``descriptor(...)`` returning a ``sdk.platform_sdk`` descriptor v1 object
* ``operations(...)`` or an ``asset_delta.json`` file

Independently authored Mods therefore declare deltas; the central merger owns
the single patched copy of every original asset.
"""
from __future__ import annotations

import copy
import functools
import hashlib
import importlib.util
import json
import math
import re
import sys
from dataclasses import asdict, dataclass, field as _dc_field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from frameworks.weapon_framework import (
    ASSET_OPERATIONS,
    EXTENSION_STATUSES,
    MERGE_SEMANTICS,
    AssetOperation,
    Attachment,
    Change,
    Origin,
    UIExtension,
    Weapon,
    WeaponError,
    WeaponRegistry,
)
from sdk import platform_sdk
from sdk.platform_sdk import Profile, canonical_json, sha256_text, validate_mod_id

SDK_VERSION = "weapon-extension-sdk-v1"
UI_PLAN_VERSION = 1
LOCK_VERSION = 1

STATUS_OFFLINE_PLAN = "OFFLINE_PLAN"
STATUS_COOKED_STATIC_PASS = "COOKED_STATIC_PASS"
STATUS_PUBLISHED_GAME_PASS = "PUBLISHED_GAME_PASS"
STATUS_BLOCKED = "BLOCKED"

CONTENT_PREFIX = "G2_depart/Content/"
TABLE_DIR = "player_character_BP/00_char_bp/weapon_table/"
TABLE_SUB = TABLE_DIR + "table/"
UI_DIR = "TD_Dynamic_Crosshair/UI_ECO_sys/"


@dataclass(frozen=True)
class AssetSpec:
    key: str
    path: str
    file: str
    kind: str


ASSET_INDEX: dict[str, AssetSpec] = {
    "gun_enum": AssetSpec(
        "gun_enum", CONTENT_PREFIX + "WeaponFactory/Z_GunType_Enum/00_gun_type.uasset",
        "00_gun_type.json", "enum"),
    "gun_data": AssetSpec(
        "gun_data", CONTENT_PREFIX + TABLE_SUB + "Table_gun_data.uasset",
        "Table_gun_data.json", "datatable"),
    "gun_select": AssetSpec(
        "gun_select", CONTENT_PREFIX + TABLE_SUB + "Table_gun_select_table.uasset",
        "Table_gun_select_table.json", "datatable"),
    "gun_info": AssetSpec(
        "gun_info", CONTENT_PREFIX + TABLE_SUB + "Table_gun_info_table.uasset",
        "Table_gun_info_table.json", "datatable"),
    "hand_location": AssetSpec(
        "hand_location", CONTENT_PREFIX + TABLE_DIR + "Table_weapon_hand_R_location.uasset",
        "Table_weapon_hand_R_location.json", "datatable"),
    "actor_scale": AssetSpec(
        "actor_scale", CONTENT_PREFIX + TABLE_DIR + "Table_weapon_actor_3D_Scale.uasset",
        "Table_weapon_actor_3D_Scale.json", "datatable"),
    "bullet_make": AssetSpec(
        "bullet_make", CONTENT_PREFIX + "player_character_BP/00_char_bp/Damage_type/tabel_bullet_make.uasset",
        "tabel_bullet_make.json", "datatable"),
    "attach_grip": AssetSpec(
        "attach_grip", CONTENT_PREFIX + TABLE_DIR + "Table_attach_grip_location_DEF.uasset",
        "Table_attach_grip_location_DEF.json", "datatable"),
    "attach_data": AssetSpec(
        "attach_data", CONTENT_PREFIX + TABLE_SUB + "Table_attach_data.uasset",
        "Table_attach_data.json", "datatable"),
    "attach_select": AssetSpec(
        "attach_select", CONTENT_PREFIX + TABLE_DIR + "Table_attach_select_data.uasset",
        "Table_attach_select_data.json", "datatable"),
    "ui_weapon_select": AssetSpec(
        "ui_weapon_select", CONTENT_PREFIX + UI_DIR + "weapon_select/UI_main_weapon_select.uasset",
        "UI_main_weapon_select.json", "blueprint"),
    "ui_change_gun_child": AssetSpec(
        "ui_change_gun_child", CONTENT_PREFIX + UI_DIR + "weapon_select/UI_weapon_change_gun_child_1.uasset",
        "UI_weapon_change_gun_child_1.json", "blueprint"),
    "ui_weapon_box": AssetSpec(
        "ui_weapon_box", CONTENT_PREFIX + UI_DIR + "weapon_box/UI_main_weapon_box.uasset",
        "UI_main_weapon_box.json", "blueprint"),
    "ui_box_gun_child": AssetSpec(
        "ui_box_gun_child", CONTENT_PREFIX + UI_DIR + "weapon_box/UI_weapon_box_gun_child_1.uasset",
        "UI_weapon_box_gun_child_1.json", "blueprint"),
    "ui_box_child_gun_slot": AssetSpec(
        "ui_box_child_gun_slot", CONTENT_PREFIX + UI_DIR + "weapon_box/UI_weapon_box_child_gun_slot.uasset",
        "UI_weapon_box_child_gun_slot.json", "blueprint"),
    "ui_weapon_child_gun_slot": AssetSpec(
        "ui_weapon_child_gun_slot", CONTENT_PREFIX + UI_DIR + "weapon_select/UI_weapon_child_gun_slot.uasset",
        "UI_weapon_child_gun_slot.json", "blueprint"),
}

ASSET_ALIASES: dict[str, str] = {}
for _key, _spec in ASSET_INDEX.items():
    for _alias in (_key, _spec.file, Path(_spec.file).stem, _spec.path):
        ASSET_ALIASES[_alias.casefold()] = _key
ASSET_ALIASES.update({
    "enum": "gun_enum",
    "00_gun_type": "gun_enum",
    "guntType".casefold(): "gun_enum",
    "table_gun_data": "gun_data",
    "gundata": "gun_data",
    "table_gun_select_table": "gun_select",
    "gunselect": "gun_select",
    "table_gun_info_table": "gun_info",
    "guninfo": "gun_info",
    "table_weapon_hand_r_location": "hand_location",
    "handlocation": "hand_location",
    "table_weapon_actor_3d_scale": "actor_scale",
    "actorscale": "actor_scale",
    "tabel_bullet_make": "bullet_make",
    "bulletmake": "bullet_make",
    "table_attach_grip_location_def": "attach_grip",
    "attachgrip": "attach_grip",
    "table_attach_data": "attach_data",
    "attachdata": "attach_data",
    "table_attach_select_data": "attach_select",
    "attachselect": "attach_select",
    "ui_main_weapon_select": "ui_weapon_select",
    "uimainweaponselect": "ui_weapon_select",
    "ui_weapon_change_gun_child_1": "ui_change_gun_child",
    "uichangegunchild": "ui_change_gun_child",
    "ui_main_weapon_box": "ui_weapon_box",
    "uimainweaponbox": "ui_weapon_box",
    "ui_weapon_box_gun_child_1": "ui_box_gun_child",
    "uiboxgunchild": "ui_box_gun_child",
    "ui_weapon_box_child_gun_slot": "ui_box_child_gun_slot",
    "uiboxchildgunslot": "ui_box_child_gun_slot",
    "ui_weapon_child_gun_slot": "ui_weapon_child_gun_slot",
    "uiweaponchildgunslot": "ui_weapon_child_gun_slot",
})

# IDs the central UI owns because PTRD and the original game already prove
# their meaning.  A later Mod may not silently reuse them.
RESERVED = {
    "mod": "g2.ptrd41",
    "gun_type": 13,
    "data_row": 10,
    "select_row": 11,
    "forward_case": 10,
    "inverse_case": 0,
    "widget_row": 7,
    "live_case": 12,
    "attach_row": 108,
    "attach_select_rows": tuple(range(73, 81)),
}

PTRS_KIT_ENABLED = False  # do not enable the crashing r28 semi-auto kit

UI_OWNED_ASSETS = frozenset({"gun_enum", "gun_select", "attach_select"})

_OP_ALIASES = {
    "insertrow": "insert-row",
    "insert-row": "insert-row",
    "insert": "insert-row",
    "insert_row": "insert-row",
    "append-row": "insert-row",
    "appendrow": "insert-row",
    "addtablerow": "clone-row",
    "add-table-row": "clone-row",
    "add_table_row": "clone-row",
    "clonerow": "clone-row",
    "clone-row": "clone-row",
    "clone_row": "clone-row",
    "clone": "clone-row",
    "setfield": "set-field",
    "set-field": "set-field",
    "set_field": "set-field",
    "set": "set-field",
    "addfield": "add-field",
    "add-field": "add-field",
    "add_field": "add-field",
    "add": "add-field",
    "multiplyfield": "multiply-field",
    "multiply-field": "multiply-field",
    "multiply_field": "multiply-field",
    "multiply": "multiply-field",
    "appendarray": "append-array",
    "append-array": "append-array",
    "append_attach_number_array": "append-array",
    "append-attach-number-array": "append-array",
    "appendattachnumberarray": "append-array",
    "enuminsert": "enum-insert",
    "enum-insert": "enum-insert",
    "enum_insert": "enum-insert",
    "replaceasset": "replace-asset",
    "replace-asset": "replace-asset",
    "replace": "replace-asset",
    "replacerowfromdonor": "replace-row",
    "replace_row_from_donor": "replace-row",
    "setvector3": "set-vector3",
    "set_vector3": "set-vector3",
    "addgriprow": "add-grip-row",
    "add_grip_row": "add-grip-row",
    "addcookedasset": "add-cooked-asset",
    "add_cooked_asset": "add-cooked-asset",
}

_UNSUPPORTED_OPS = {"replace-row", "set-vector3", "add-grip-row", "add-cooked-asset"}


class ExtensionError(RuntimeError):
    def __init__(self, message: str, *, code: str = "EXTENSION_ERROR", details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": self.details}


class ModuleContractError(ExtensionError):
    pass


class AssetBaselineError(ExtensionError):
    pass


class AssetMergeError(ExtensionError):
    pass


class UIAllocationError(ExtensionError):
    pass


class LockVerifyError(ExtensionError):
    pass


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------


def _sha256_json(value: Any) -> str:
    return sha256_text(canonical_json(value))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _type_name(value: Any) -> str:
    return str(value.get("$type", "")).split(",")[0].split(".")[-1]


def _nodes(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _nodes(child)
    elif isinstance(value, list):
        for child in value:
            yield from _nodes(child)


def _all_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _all_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from _all_strings(child)


def _export(asset: Mapping[str, Any], index: int = 0) -> dict:
    exports = asset.get("Exports")
    if not isinstance(exports, list) or len(exports) <= index:
        raise AssetMergeError("Asset has no export at index %d" % index, code="INVALID_ASSET_STRUCTURE")
    export = exports[index]
    if not isinstance(export, dict):
        raise AssetMergeError("Export is not an object", code="INVALID_ASSET_STRUCTURE")
    return export


def _table_rows(asset: Mapping[str, Any]) -> list:
    export = _export(asset)
    table = export.get("Table")
    if not isinstance(table, dict) or not isinstance(table.get("Data"), list):
        raise AssetMergeError("Asset is not a DataTable", code="INVALID_ASSET_STRUCTURE")
    return table["Data"]


def _row_by_name(asset: Mapping[str, Any], name: str) -> dict:
    for row in _table_rows(asset):
        if str(row.get("Name")) == str(name):
            return row
    raise AssetMergeError(f"Missing source row {name!r}", code="SOURCE_ROW_MISSING")


def _logical_prop(row: Mapping[str, Any], logical: str) -> dict:
    if not logical:
        raise AssetMergeError("Property name is required", code="INVALID_OPERATION")
    props = row.get("Value")
    if not isinstance(props, list):
        raise AssetMergeError("Row has no Value property list", code="INVALID_ASSET_STRUCTURE")
    exact = [prop for prop in props if prop.get("Name") == logical]
    if len(exact) == 1:
        return exact[0]
    pattern = re.compile(r"^" + re.escape(logical) + r"_\d+_")
    matches = [prop for prop in props if pattern.match(str(prop.get("Name", "")))]
    if len(matches) == 1:
        return matches[0]
    if not matches and logical.endswith("?"):
        matches = [prop for prop in props if str(prop.get("Name", "")).startswith(logical)]
        if len(matches) == 1:
            return matches[0]
    raise AssetMergeError(
        f"Property {logical!r} matched {len(matches)} fields", code="SOURCE_FIELD_MISSING",
        details={"row": row.get("Name"), "field": logical},
    )


def _prop_value(prop: Mapping[str, Any]) -> Any:
    if prop.get("EnumValue") is not None:
        return prop["EnumValue"]
    return prop.get("Value")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _set_text(prop: dict, text: str, key: str, namespace: str = "G2Mods.R7") -> None:
    prop["CultureInvariantString"] = text
    prop["Namespace"] = namespace
    prop["Value"] = key


def _set_soft_path(prop: dict, path: str) -> None:
    found = False

    def visit(node):
        nonlocal found
        if isinstance(node, dict):
            if "AssetName" in node and isinstance(node["AssetName"], str):
                node["AssetName"] = path
                found = True
            for child in node.values():
                visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(prop.get("Value"))
    if not found:
        raise AssetMergeError("Soft path template is missing", code="SOURCE_FIELD_STRUCTURE",
                              details={"field": prop.get("Name")})


def _set_gain_array(prop: dict, gains: Any) -> None:
    pairs = prop.get("Value")
    if not isinstance(pairs, list) or not pairs or not isinstance(pairs[0], list) or len(pairs[0]) != 2:
        raise AssetMergeError("Gain array template is missing", code="SOURCE_FIELD_STRUCTURE",
                              details={"field": prop.get("Name")})
    template = pairs[0]
    result = []
    for item in gains:
        if isinstance(item, dict):
            enum_name = item.get("enum") or item.get("gain")
            amount = item.get("value")
        else:
            enum_name, amount = item[0], item[1]
        key = copy.deepcopy(template[0])
        number = copy.deepcopy(template[1])
        key["EnumValue"] = enum_name
        number["Value"] = float(amount)
        result.append([key, number])
    prop["Value"] = result


def _set_prop(prop: dict, value: Any) -> None:
    name = str(prop.get("Name", ""))
    if isinstance(value, dict) and "enum" in value:
        prop["EnumValue"] = value["enum"]
        return
    if isinstance(value, dict) and "text" in value:
        _set_text(prop, str(value["text"]), str(value.get("key", value["text"])),
                  namespace=str(value.get("namespace", "G2Mods.R7")))
        return
    if isinstance(value, dict) and "replace" in value:
        prop.clear()
        prop.update(copy.deepcopy(value["replace"]))
        return
    if name.startswith("attach_actor_class_path") or name.startswith("weapon_class_path"):
        if isinstance(value, str):
            _set_soft_path(prop, value)
            return
    if name.startswith("attach_gain_typevalue") and isinstance(value, list):
        _set_gain_array(prop, value)
        return
    if "EnumValue" in prop or ("EnumType" in prop and prop.get("EnumType") is not None):
        prop["EnumValue"] = value
        return
    if "CultureInvariantString" in prop:
        _set_text(prop, str(value), str(value))
        return
    prop["Value"] = value


def _enum_short(name: str) -> str:
    return name.split("::")[-1]


def _enum_number(name: str) -> int | None:
    match = re.search(r"NewEnumerator(\d+)$", name)
    if match:
        return int(match.group(1))
    return None


def _sync_namemap(asset: dict) -> None:
    namemap = asset.get("NameMap")
    if not isinstance(namemap, list):
        return
    existing = set(namemap)
    new = sorted({value for value in _all_strings(asset)
                  if isinstance(value, str) and value and len(value) < 1024 and value not in existing})
    namemap.extend(new)


def _validate_asset_structure(spec: AssetSpec, asset: Any) -> None:
    if not isinstance(asset, dict):
        raise AssetMergeError("Asset root is not an object", code="INVALID_ASSET_STRUCTURE",
                              details={"asset": spec.key})
    exports = asset.get("Exports")
    if not isinstance(exports, list) or not exports:
        raise AssetMergeError("Asset has no Exports", code="INVALID_ASSET_STRUCTURE",
                              details={"asset": spec.key})
    if spec.kind == "enum":
        enum = _export(asset).get("Enum")
        if not isinstance(enum, dict) or not isinstance(enum.get("Names"), list):
            raise AssetMergeError("Enum export has no Names", code="INVALID_ASSET_STRUCTURE",
                                  details={"asset": spec.key})
        seen_names: set[str] = set()
        seen_values: set[int] = set()
        for item in enum["Names"]:
            if not isinstance(item, dict) or "Item1" not in item or not isinstance(item.get("Item2"), int):
                raise AssetMergeError("Invalid enum member", code="INVALID_ASSET_STRUCTURE",
                                      details={"asset": spec.key, "member": item})
            if item["Item1"] in seen_names or item["Item2"] in seen_values:
                raise AssetMergeError("Duplicate enum member", code="INVALID_ASSET_STRUCTURE",
                                      details={"asset": spec.key, "member": item})
            seen_names.add(item["Item1"])
            seen_values.add(item["Item2"])
    elif spec.kind == "datatable":
        rows = _table_rows(asset)
        seen_rows: set[str] = set()
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("Name"), str) or not isinstance(row.get("Value"), list):
                raise AssetMergeError("Invalid DataTable row", code="INVALID_ASSET_STRUCTURE",
                                      details={"asset": spec.key})
            if row["Name"] in seen_rows:
                raise AssetMergeError("Duplicate DataTable row " + row["Name"], code="INVALID_ASSET_STRUCTURE",
                                      details={"asset": spec.key})
            seen_rows.add(row["Name"])
    elif spec.kind == "blueprint":
        for key in ("Imports", "NameMap", "DependsMap"):
            if not isinstance(asset.get(key), list):
                raise AssetMergeError(f"Blueprint asset has no {key}", code="INVALID_ASSET_STRUCTURE",
                                      details={"asset": spec.key})


# ---------------------------------------------------------------------------
# Original asset provider
# ---------------------------------------------------------------------------


class OriginalAssets:
    """Read-only access to the extracted original cooked assets."""

    def __init__(self, original_dir: str | Path, index: Mapping[str, AssetSpec] | None = None):
        self.dir = Path(original_dir)
        self.index = dict(index or ASSET_INDEX)
        self._sha_cache: dict[str, str] = {}
        self._json_cache: dict[str, dict] = {}
        if not self.dir.is_dir():
            raise AssetBaselineError(f"Original asset directory does not exist: {self.dir}",
                                     code="SOURCE_DIR_MISSING")

    def key(self, asset: str) -> str:
        if asset in self.index:
            return asset
        folded = str(asset).casefold()
        if folded in ASSET_ALIASES:
            return ASSET_ALIASES[folded]
        for key, spec in self.index.items():
            if str(asset) == spec.path or str(asset).replace("\\", "/").endswith("/" + spec.path):
                return key
            if Path(str(asset)).name.casefold() == Path(spec.path).name.casefold():
                return key
        raise AssetBaselineError(f"Unknown asset {asset!r}", code="SOURCE_UNKNOWN", details={"asset": asset})

    def spec(self, asset: str) -> AssetSpec:
        return self.index[self.key(asset)]

    def path(self, asset: str) -> Path:
        spec = self.spec(asset)
        return self.dir / spec.file

    def exists(self, asset: str) -> bool:
        try:
            return self.path(asset).is_file()
        except AssetBaselineError:
            return False

    def sha256(self, asset: str) -> str:
        key = self.key(asset)
        if key not in self._sha_cache:
            path = self.dir / self.index[key].file
            if not path.is_file():
                raise AssetBaselineError(f"Missing original asset {key}", code="SOURCE_MISSING",
                                         details={"asset": key, "file": str(path)})
            self._sha_cache[key] = _sha256_bytes(path.read_bytes())
        return self._sha_cache[key]

    def raw_json(self, asset: str, *, validate: bool = True) -> dict:
        key = self.key(asset)
        if key not in self._json_cache:
            path = self.dir / self.index[key].file
            if not path.is_file():
                raise AssetBaselineError(f"Missing original asset {key}", code="SOURCE_MISSING",
                                         details={"asset": key, "file": str(path)})
            try:
                value = json.loads(path.read_text(encoding="utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise AssetBaselineError(f"Invalid original JSON for {key}: {error}", code="SOURCE_INVALID_JSON",
                                         details={"asset": key}) from error
            if validate:
                _validate_asset_structure(self.index[key], value)
            self._json_cache[key] = value
        return self._json_cache[key]

    def read_json(self, asset: str, *, validate: bool = True) -> dict:
        return copy.deepcopy(self.raw_json(asset, validate=validate))

    def baselines(self) -> dict[str, dict]:
        result = {}
        for key, spec in sorted(self.index.items()):
            if not (self.dir / spec.file).is_file():
                continue
            result[key] = {"asset": key, "path": spec.path, "file": spec.file, "sha256": self.sha256(key)}
        return result

    def sha_resolver(self, asset: str) -> str:
        return self.sha256(asset)


# ---------------------------------------------------------------------------
# Module loading
# ---------------------------------------------------------------------------


@dataclass
class ModuleLoad:
    path: str
    mod_id: str | None
    status: str
    registry: WeaponRegistry | None
    descriptor: platform_sdk.ModDescriptor | None
    descriptor_raw: dict | None
    descriptor_source: str
    operations: list[dict]
    ui_extensions: list[UIExtension]
    error: str | None
    error_code: str | None
    module_sha256: str
    warnings: list[str] = _dc_field(default_factory=list)
    operation_blockers: list[dict] = _dc_field(default_factory=list)
    disabled: bool = False

    def provenance(self) -> dict:
        if self.descriptor is None:
            return {"modId": self.mod_id, "modulePath": self.path, "artifactSha256": self.module_sha256,
                    "descriptorSource": self.descriptor_source}
        return {
            "modId": self.descriptor.mod_id,
            "version": self.descriptor.version.text,
            "build": self.descriptor.build,
            "artifactSha256": self.descriptor.artifact_sha256,
            "descriptorSha256": self.descriptor.descriptor_sha256(),
            "modulePath": self.path,
            "descriptorSource": self.descriptor_source,
        }


def discover_mod_paths(roots: Iterable[str | Path]) -> list[Path]:
    found: list[Path] = []
    for root in roots:
        path = Path(root)
        if path.is_file() and path.name == "mod.py":
            found.append(path)
        elif path.is_dir():
            for candidate in path.rglob("mod.py"):
                parts = {part.casefold() for part in candidate.parts}
                if "__pycache__" in parts or ".git" in parts or "trash" in parts:
                    continue
                found.append(candidate)
    unique: dict[str, Path] = {}
    for item in found:
        unique[str(item.resolve()).casefold()] = item.resolve()
    return [unique[key] for key in sorted(unique)]


def _call_optional(module: Any, names: Sequence[str], registry: WeaponRegistry) -> Any:
    for name in names:
        function = getattr(module, name, None)
        if callable(function):
            try:
                return function()
            except TypeError:
                return function(registry)
            except Exception as error:  # noqa: BLE001 - surfaced as contract error
                raise ModuleContractError(f"{name}() failed: {error}", code="MODULE_CALL_FAILED",
                                          details={"callable": name}) from error
    return None


def _synthetic_descriptor(mod_id: str, module_sha: str) -> dict:
    return {
        "descriptorVersion": 1,
        "id": mod_id,
        "name": mod_id,
        "version": "0.0.0",
        "build": "synthetic",
        "target": {"gameId": "g2depart", "gameVersion": ">=1.0.52 <1.0.53",
                   "engineVersion": "4.27", "pakVersion": "V11"},
        "artifact": {"sha256": module_sha},
        "registrations": [],
    }


def _normalise_operation(
    raw: Mapping[str, Any],
    mod_id: str,
    provider: OriginalAssets,
    warnings: list[str],
) -> AssetOperation:
    if not isinstance(raw, Mapping):
        raise ModuleContractError("Operation is not an object", code="OPERATION_INVALID")
    op_raw = raw.get("op") or raw.get("operation") or raw.get("kind") or raw.get("action")
    if not isinstance(op_raw, str):
        raise ModuleContractError("Operation has no op", code="OPERATION_MISSING_OP")
    folded = op_raw.replace("_", "-").casefold()
    if folded in ASSET_OPERATIONS:
        op = folded
    else:
        op = _OP_ALIASES.get(folded, _OP_ALIASES.get(folded.replace("-", ""), folded))
    if op in _UNSUPPORTED_OPS or op not in ASSET_OPERATIONS:
        raise ModuleContractError(
            f"Operation {op_raw!r} is not representable as a mergeable row/field delta",
            code="OPERATION_UNSUPPORTED", details={"mod": mod_id, "op": op_raw},
        )
    asset_raw = (raw.get("asset") or raw.get("asset_path") or raw.get("assetPath")
                 or raw.get("contentPath") or raw.get("table") or raw.get("targetAsset")
                 or raw.get("target"))
    if not isinstance(asset_raw, str) or not asset_raw:
        raise ModuleContractError("Operation has no asset/table", code="OPERATION_MISSING_ASSET",
                                  details={"operation": dict(raw)})
    asset_key = provider.key(asset_raw)
    row = raw.get("row", raw.get("rowName", raw.get("name")))
    if row is not None:
        row = str(row)
    field_name = raw.get("field", raw.get("column", raw.get("property", raw.get("fieldName"))))
    if field_name is not None:
        field_name = str(field_name)
    value = raw.get("value")
    if value is None and "payload" in raw:
        value = raw["payload"]
    if value is None and "set" in raw:
        value = raw["set"]
    if value is None and "to" in raw and op != "clone-row":
        value = raw["to"]
    donor = (raw.get("from") or raw.get("donor") or raw.get("sourceRow")
             or raw.get("donorRow") or raw.get("copyFromRow"))
    if op == "insert-row" and donor is not None:
        op = "clone-row"
    if op == "clone-row":
        if donor is None and isinstance(raw.get("value"), Mapping):
            donor = raw["value"].get("from")
        if donor is None:
            raise ModuleContractError("clone-row requires a donor row", code="OPERATION_MISSING_DONOR",
                                      details={"mod": mod_id, "asset": asset_key})
        overrides = raw.get("overrides")
        if overrides is None and isinstance(raw.get("value"), Mapping):
            overrides = raw["value"].get("overrides")
        if overrides is None:
            overrides = raw.get("set") if isinstance(raw.get("set"), Mapping) else None
        if overrides is None and isinstance(raw.get("value"), Mapping):
            # Some peers pass the field-override map itself as `value`.
            candidate = raw["value"]
            if not ({"from", "overrides", "enumReplaces"} & set(candidate)):
                overrides = dict(candidate)
        enum_replaces = raw.get("enumReplaces", raw.get("replaceEnums"))
        if enum_replaces is None and isinstance(raw.get("value"), Mapping):
            enum_replaces = raw["value"].get("enumReplaces") or raw["value"].get("replaceEnums")
        value = {
            "from": str(donor),
            "overrides": dict(overrides or {}),
            "enumReplaces": dict(enum_replaces or {}),
            "after": raw.get("after"),
        }
    if op == "append-array":
        if field_name is None:
            field_name = str(raw.get("targetField") or "attach_number_array")
        if value is None and "item" in raw:
            value = raw["item"]
        if value is None and "items" in raw:
            value = raw["items"]
    if op == "enum-insert" and isinstance(value, Mapping):
        value = dict(value)
        if "value" not in value:
            inferred = _enum_number(str(value.get("member", "")))
            if inferred is not None:
                value["value"] = inferred
    merge = raw.get("merge") or raw.get("semantics")
    if merge is None:
        merge = {"add-field": "add", "multiply-field": "multiply",
                 "append-array": "append"}.get(op, "exclusive")
    merge = str(merge).casefold()
    if merge not in MERGE_SEMANTICS:
        raise ModuleContractError(f"Unknown merge semantics {merge!r}", code="OPERATION_INVALID_MERGE")
    precondition = dict(raw.get("precondition") or raw.get("preconditions") or {})
    if raw.get("ifAbsent") and op in ("insert-row", "clone-row"):
        precondition.setdefault("rowAbsent", True)
    source_sha = (raw.get("sourceSha256") or raw.get("source_sha256")
                  or raw.get("sourceSha") or raw.get("sourceAssetSha256"))
    if source_sha is None:
        source_sha = provider.sha256(asset_key)
        warnings.append(f"{mod_id}: operation on {asset_key} did not declare sourceSha256; baseline filled centrally")
    if not isinstance(source_sha, str) or re.fullmatch(r"[0-9a-f]{64}", source_sha) is None:
        raise ModuleContractError("Operation sourceSha256 is invalid", code="OPERATION_INVALID_SHA",
                                  details={"mod": mod_id, "asset": asset_key})
    status = str(raw.get("status", STATUS_OFFLINE_PLAN))
    if status not in EXTENSION_STATUSES:
        raise ModuleContractError(f"Unknown operation status {status!r}", code="OPERATION_INVALID_STATUS")
    detail: dict[str, Any] = {}
    for key in ("after", "before", "note", "reason", "operationId", "provenance"):
        if key in raw:
            detail[key] = raw[key]
    if raw.get("after"):
        detail["after"] = raw["after"]
    return AssetOperation(
        mod=mod_id,
        asset=asset_key,
        op=op,
        row=row,
        field=field_name,
        value=value,
        source_sha256=source_sha,
        merge=merge,
        precondition=precondition,
        origin=str(raw.get("origin", "module")),
        status=status,
        detail=detail,
    )


def _validate_mergeable_operations(provider: OriginalAssets,
                                   operations: Sequence[AssetOperation]) -> list[dict]:
    blockers: list[dict] = []
    for operation in operations:
        try:
            baseline = provider.sha256(operation.asset)
        except AssetBaselineError as error:
            blockers.append({"mod": operation.mod, "code": error.code, "message": str(error),
                             "details": error.details, "asset": operation.asset})
            continue
        if operation.op == "replace-asset":
            blockers.append({"mod": operation.mod, "code": "FULL_REPLACE_UNSUPPORTED",
                             "asset": operation.asset,
                             "message": "full replacement of an original cooked asset is not a "
                                        "mergeable row/field delta"})
            continue
        if operation.asset == "attach_data" and str(operation.row) == str(RESERVED["attach_row"]):
            blockers.append({"mod": operation.mod, "code": "PTRS_KIT_RESERVED",
                             "asset": operation.asset, "row": operation.row,
                             "message": "row 108 is reserved by the disabled PTRS kit (r28 crash)"})
        if operation.source_sha256 != baseline:
            blockers.append({"mod": operation.mod, "code": "STALE_SOURCE_SHA", "asset": operation.asset,
                             "declared": operation.source_sha256, "baseline": baseline,
                             "message": "sourceSha256 is not the original asset baseline"})
        if operation.op == "insert-row":
            value = operation.value
            if not isinstance(value, Mapping) or not isinstance(value.get("Value"), list):
                blockers.append({"mod": operation.mod, "code": "INSERT_PAYLOAD_MISSING",
                                 "asset": operation.asset, "row": operation.row,
                                 "message": "insert-row needs a full row payload; use clone-row for donor copies"})
        if operation.op == "enum-insert":
            value = operation.value
            if not isinstance(value, Mapping) or "member" not in value or "value" not in value:
                blockers.append({"mod": operation.mod, "code": "ENUM_PAYLOAD_MISSING",
                                 "asset": operation.asset,
                                 "message": "enum-insert needs member and integer value"})
    return blockers


def _operations_from_value(value: Any, mod_id: str, provider: OriginalAssets,
                           warnings: list[str],
                           blockers: list[dict] | None = None) -> list[AssetOperation]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        for key in ("operations", "deltas", "ops", "patch"):
            if key in value:
                value = value[key]
                break
        else:
            value = [value]
    if not isinstance(value, list):
        raise ModuleContractError("operations() must return a list or an object with operations",
                                  code="OPERATIONS_INVALID")
    result: list[AssetOperation] = []
    for item in value:
        try:
            result.append(_operations_from_item(item, mod_id, provider, warnings))
        except ModuleContractError as error:
            if blockers is not None and error.code in ("OPERATION_UNSUPPORTED", "OPERATION_MISSING_DONOR"):
                blockers.append({"mod": mod_id, "code": error.code, "message": str(error),
                                 "details": error.details})
                continue
            raise
    return result


def _operations_from_item(item: Any, mod_id: str, provider: OriginalAssets,
                          warnings: list[str]) -> AssetOperation:
    if isinstance(item, AssetOperation):
        if item.mod != mod_id:
            raise ModuleContractError(
                "operations() returned an operation owned by another Mod",
                code="OPERATIONS_FOREIGN_OWNER",
                details={"expected": mod_id, "actual": item.mod},
            )
        asset_key = provider.key(item.asset)
        source = item.source_sha256 or provider.sha256(asset_key)
        value = item.value
        if item.op == "enum-insert" and isinstance(value, Mapping) and "value" not in value:
            value = dict(value)
            inferred = _enum_number(str(value.get("member", "")))
            if inferred is not None:
                value["value"] = inferred
        return AssetOperation(
            mod=item.mod, asset=asset_key, op=item.op, row=item.row, field=item.field,
            value=value, source_sha256=source, merge=item.merge,
            precondition=dict(item.precondition), origin=item.origin, status=item.status,
            detail=dict(item.detail),
        )
    return _normalise_operation(item, mod_id, provider, warnings)


def load_module(path: str | Path, provider: OriginalAssets, *, allow_synthetic_descriptor: bool = True) -> ModuleLoad:
    module_path = Path(path).resolve()
    module_sha = _sha256_bytes(module_path.read_bytes())
    warnings: list[str] = []
    if not module_path.is_file():
        return ModuleLoad(str(module_path), None, "MISSING", None, None, None, "missing", [],
                          [], "module file not found", "MODULE_MISSING", module_sha, warnings)
    module_name = f"_r7mod_{module_sha[:10]}_{re.sub(r'[^A-Za-z0-9_]', '_', module_path.stem)}"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        return ModuleLoad(str(module_path), None, "INVALID", None, None, None, "import", [],
                          [], "cannot create import spec", "MODULE_IMPORT_FAILED", module_sha, warnings)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as error:  # noqa: BLE001 - surfaced as contract error
        return ModuleLoad(str(module_path), None, "INVALID", None, None, None, "import", [],
                          [], f"module import failed: {error}", "MODULE_IMPORT_FAILED", module_sha, warnings)

    raw_mod_id = getattr(module, "MOD_ID", None)
    if not isinstance(raw_mod_id, str):
        return ModuleLoad(str(module_path), None, "INVALID", None, None, None, "module", [],
                          [], "mod.py must export MOD_ID", "MODULE_MISSING_MOD_ID", module_sha, warnings)
    try:
        mod_id = validate_mod_id(raw_mod_id, field_name="MOD_ID")
    except platform_sdk.SdkError as error:
        return ModuleLoad(str(module_path), raw_mod_id, "INVALID", None, None, None, "module", [],
                          [], str(error), "MODULE_INVALID_MOD_ID", module_sha, warnings)

    registry = WeaponRegistry()
    registry.set_source_sha_resolver(provider.sha_resolver)
    register = getattr(module, "register", None)
    if not callable(register):
        warnings.append("module has no register(registry); relying on descriptor/operations only")
    else:
        try:
            register(registry)
        except (WeaponError, ExtensionError, ValueError) as error:
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, None, "module", [],
                              [], f"register(registry) failed: {error}", "MODULE_REGISTER_FAILED", module_sha, warnings)
        except Exception as error:  # noqa: BLE001
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, None, "module", [],
                              [], f"register(registry) raised: {error}", "MODULE_REGISTER_FAILED", module_sha, warnings)

    descriptor_raw = None
    descriptor = None
    descriptor_source = "none"
    try:
        candidate = _call_optional(module, ("descriptor", "make_descriptor", "get_descriptor"), registry)
    except ModuleContractError as error:
        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, None, "module", [],
                          [], str(error), error.code, module_sha, warnings)
    if candidate is None:
        candidate = getattr(module, "DESCRIPTOR", None)
        if candidate is not None:
            descriptor_source = "attribute"
        else:
            for filename in ("descriptor.json", "mod.json"):
                file_path = module_path.parent / filename
                if file_path.is_file():
                    try:
                        candidate = json.loads(file_path.read_text(encoding="utf-8"))
                        descriptor_source = filename
                    except json.JSONDecodeError as error:
                        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, None,
                                          descriptor_source, [], [], f"invalid {filename}: {error}",
                                          "MODULE_INVALID_DESCRIPTOR", module_sha, warnings)
                    break
    else:
        descriptor_source = "module"
    if isinstance(candidate, Mapping):
        descriptor_raw = dict(candidate)
        expected = descriptor_raw.get("id")
        if expected is not None and expected != mod_id:
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, descriptor_raw,
                              descriptor_source, [], [], f"descriptor id {expected!r} != MOD_ID {mod_id!r}",
                              "MODULE_DESCRIPTOR_ID_MISMATCH", module_sha, warnings)
        try:
            descriptor = platform_sdk.validate_descriptor(descriptor_raw)
        except platform_sdk.SdkError as error:
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, descriptor_raw,
                              descriptor_source, [], [], f"descriptor invalid: {error}",
                              "MODULE_INVALID_DESCRIPTOR", module_sha, warnings)
    elif allow_synthetic_descriptor:
        descriptor_raw = _synthetic_descriptor(mod_id, module_sha)
        descriptor = platform_sdk.validate_descriptor(descriptor_raw)
        descriptor_source = "synthetic"
        warnings.append("descriptor missing; a synthetic descriptor was used for offline planning only")
    else:
        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, None, None, "none", [],
                          [], "descriptor missing", "MODULE_MISSING_DESCRIPTOR", module_sha, warnings)

    if mod_id not in registry.origins:
        try:
            registry.register_origin(Origin(
                mod=mod_id,
                version=descriptor.version.text,
                build=descriptor.build,
                artifact_sha256=descriptor.artifact_sha256,
                descriptor_sha256=descriptor.descriptor_sha256(),
                module_path=str(module_path),
                descriptor_source=descriptor_source,
            ))
        except WeaponError as error:
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, descriptor, descriptor_raw,
                              descriptor_source, [], [], str(error), "MODULE_ORIGIN_FAILED", module_sha, warnings)

    operation_blockers: list[dict] = []
    if bool(getattr(module, "PTRS_KIT_ENABLED", False)):
        operation_blockers.append({
            "mod": mod_id, "code": "PTRS_KIT_ENABLED",
            "message": "PTRS-41 kit is permanently disabled after the r28 isolated-game crash",
        })
    has_registry_ops = bool(registry.asset_operations)
    operations_value = None
    if not has_registry_ops:
        try:
            operations_value = _call_optional(module, ("operations", "asset_operations", "deltas",
                                                       "get_operations"), registry)
        except ModuleContractError as error:
            return ModuleLoad(str(module_path), mod_id, "INVALID", registry, descriptor, descriptor_raw,
                              descriptor_source, [], [], str(error), error.code, module_sha, warnings)
        if operations_value is None:
            operations_value = getattr(module, "ASSET_DELTA", None) or getattr(module, "ASSET_DELTA_JSON", None)
        if operations_value is None:
            for filename in ("asset_delta.json", "operations.json"):
                file_path = module_path.parent / filename
                if file_path.is_file():
                    try:
                        operations_value = json.loads(file_path.read_text(encoding="utf-8"))
                    except json.JSONDecodeError as error:
                        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, descriptor, descriptor_raw,
                                          descriptor_source, [], [], f"invalid {filename}: {error}",
                                          "MODULE_INVALID_OPERATIONS", module_sha, warnings)
                    break
    try:
        if has_registry_ops:
            operations = []
            for item in registry.asset_operations:
                try:
                    operations.append(_operations_from_item(item, mod_id, provider, warnings))
                except (ModuleContractError, AssetBaselineError) as error:
                    operation_blockers.append({
                        "mod": mod_id, "code": getattr(error, "code", "OPERATION_INVALID"),
                        "message": str(error), "details": getattr(error, "details", {}),
                    })
            # A module may also expose a Pak-member manifest through operations();
            # it is documentation, not a row/field merge stream.  Never let it
            # replace the precise registry operations.
        else:
            operations = _operations_from_value(operations_value, mod_id, provider, warnings,
                                               blockers=operation_blockers)
            for operation in operations:
                registry.register_asset_operation(operation)
    except (WeaponError, ExtensionError) as error:
        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, descriptor, descriptor_raw,
                          descriptor_source, [], [],
                          f"operation contract failed: {error}", getattr(error, "code", "MODULE_INVALID_OPERATIONS"),
                          module_sha, warnings)
    operation_blockers.extend(_validate_mergeable_operations(provider, operations))

    try:
        ui_entries: list[UIExtension] = []
        seen: set[tuple[str, str]] = set()
        for entry in [*registry.ui_extensions, *registry.inferred_ui_extensions()]:
            identity = (entry.kind, entry.weapon_id or entry.attachment_id or "")
            if identity in seen:
                continue
            seen.add(identity)
            ui_entries.append(entry)
    except (WeaponError, ValueError) as error:
        return ModuleLoad(str(module_path), mod_id, "INVALID", registry, descriptor, descriptor_raw,
                          descriptor_source, [], [], f"UI registration failed: {error}",
                          "MODULE_INVALID_UI", module_sha, warnings)

    status = "OK"
    if operation_blockers:
        status = "BLOCKED"
    elif descriptor_source == "synthetic" or not callable(register) or (not has_registry_ops and operations_value is None):
        status = "PARTIAL"
    return ModuleLoad(
        path=str(module_path),
        mod_id=mod_id,
        status=status,
        registry=registry,
        descriptor=descriptor,
        descriptor_raw=descriptor_raw,
        descriptor_source=descriptor_source,
        operations=[asdict(operation) for operation in registry.asset_operations],
        ui_extensions=ui_entries,
        error=None,
        error_code=None,
        module_sha256=module_sha,
        warnings=warnings,
        operation_blockers=operation_blockers,
    )


# ---------------------------------------------------------------------------
# UI probe (actual original bytecode/table shapes)
# ---------------------------------------------------------------------------


def _find_function(asset: Mapping[str, Any], name: str) -> dict:
    for export in asset.get("Exports", []):
        if export.get("ObjectName") == name and _type_name(export) == "FunctionExport":
            return export
    raise AssetMergeError(f"Missing function {name!r}", code="UI_FUNCTION_MISSING", details={"function": name})


def _variable_name(expression: Mapping[str, Any]) -> str | None:
    try:
        return expression["Variable"]["New"]["Path"][0]
    except (KeyError, TypeError, IndexError):
        return None


def evaluate_mapping(function: Mapping[str, Any], argument: int) -> Any:
    parameters = function.get("LoadedProperties") or []
    input_name = next((prop["Name"] for prop in parameters
                       if "CPF_Parm" in str(prop.get("PropertyFlags", ""))
                       and "CPF_OutParm" not in str(prop.get("PropertyFlags", ""))), "weapon_current")
    output_name = next((prop["Name"] for prop in parameters
                        if "CPF_OutParm" in str(prop.get("PropertyFlags", ""))), None)
    values = {input_name: argument}

    def evaluate(expression: Mapping[str, Any]) -> Any:
        kind = _type_name(expression)
        if kind in ("EX_IntConst", "EX_ByteConst"):
            return expression.get("Value")
        if kind == "EX_IntZero":
            return 0
        if kind == "EX_IntOne":
            return 1
        if kind in ("EX_LocalVariable", "EX_LocalOutVariable", "EX_InstanceVariable"):
            return values.get(_variable_name(expression), 0)
        if kind == "EX_SwitchValue":
            index = evaluate(expression["IndexTerm"])
            term = next((case["CaseTerm"] for case in expression["Cases"]
                         if evaluate(case["CaseIndexValueTerm"]) == index), expression["DefaultTerm"])
            return evaluate(term)
        if kind == "EX_Return":
            return evaluate(expression.get("ReturnExpression") or {})
        raise AssetMergeError(f"Unsupported mapping opcode {kind}", code="UI_OPCODE_UNSUPPORTED")

    for expression in function.get("ScriptBytecode") or []:
        if _type_name(expression) == "EX_Let":
            values[_variable_name(expression["Variable"])] = evaluate(expression["Expression"])
    return values.get(output_name, 0) if output_name else None


def _switch_cases(function: Mapping[str, Any], *, evaluate_results: bool = True) -> list[dict]:
    result = []
    for switch in (node for node in _nodes(function.get("ScriptBytecode") or [])
                   if _type_name(node) == "EX_SwitchValue"):
        cases = []
        for case in switch.get("Cases", []):
            index = case.get("CaseIndexValueTerm", {}).get("Value")
            if index is None:
                continue
            item = {"index": index}
            if evaluate_results:
                item["result"] = evaluate_mapping(function, index)
            cases.append(item)
        result.append({"indexTerm": _type_name(switch.get("IndexTerm") or {}),
                       "default": _type_name(switch.get("DefaultTerm") or {}),
                       "cases": sorted(cases, key=lambda item: item["index"])})
    return result


def _mapping_probe(provider: OriginalAssets, asset_key: str, function_name: str) -> dict:
    asset = provider.raw_json(asset_key)
    function = _find_function(asset, function_name)
    switches = _switch_cases(function)
    if len(switches) != 1:
        raise AssetMergeError(f"{asset_key}.{function_name} expected one switch, found {len(switches)}",
                              code="UI_PROBE_MISMATCH")
    cases = switches[0]["cases"]
    return {
        "asset": asset_key,
        "function": function_name,
        "cases": cases,
        "zeroCases": sorted(case["index"] for case in cases if case["result"] == 0),
        "bytecodeLength": len(function.get("ScriptBytecode") or []),
    }


def _enum_probe(provider: OriginalAssets) -> dict:
    asset = provider.raw_json("gun_enum")
    names = _export(asset).get("Enum", {}).get("Names", [])
    members = [{"name": item["Item1"], "value": item["Item2"]} for item in names]
    maximum = max(members, key=lambda item: item["value"])
    return {
        "members": members,
        "maxName": maximum["name"],
        "maxValue": maximum["value"],
        "realValues": sorted(item["value"] for item in members if item["value"] < maximum["value"]),
    }


def _enum_value(name: Any, by_short: Mapping[str, int]) -> int | None:
    if name is None:
        return None
    short = _enum_short(str(name))
    if short in by_short:
        return by_short[short]
    return _enum_number(str(name))


def _gun_rows_probe(provider: OriginalAssets, enum_by_short: Mapping[str, int]) -> list[dict]:
    rows = _table_rows(provider.raw_json("gun_data"))
    result = []
    for row in rows:
        try:
            gun_type = _prop_value(_logical_prop(row, "gun_type"))
        except AssetMergeError:
            gun_type = None
        result.append({"row": row["Name"], "gunType": _enum_value(gun_type, enum_by_short),
                       "gunTypeEnum": gun_type})
    return result


def _select_rows_probe(provider: OriginalAssets, enum_by_short: Mapping[str, int]) -> list[dict]:
    rows = _table_rows(provider.raw_json("gun_select"))
    result = []
    for row in rows:
        try:
            gun_type = _prop_value(_logical_prop(row, "gun_type"))
        except AssetMergeError:
            gun_type = None
        result.append({"row": row["Name"], "gunType": _enum_value(gun_type, enum_by_short),
                       "gunTypeEnum": gun_type})
    return result


def _attach_select_probe(provider: OriginalAssets, enum_by_short: Mapping[str, int]) -> list[dict]:
    rows = _table_rows(provider.raw_json("attach_select"))
    result = []
    for row in rows:
        try:
            weapon_type = _prop_value(_logical_prop(row, "weapon_type"))
            attach_type = _prop_value(_logical_prop(row, "attach_type"))
            array = _logical_prop(row, "attach_number_array").get("Value") or []
            numbers = [item.get("Value") for item in array if isinstance(item, dict)]
        except AssetMergeError:
            continue
        result.append({
            "row": row["Name"],
            "weaponType": _enum_value(weapon_type, enum_by_short),
            "weaponTypeEnum": weapon_type,
            "attachType": _enum_number(str(attach_type)) if attach_type else None,
            "attachTypeEnum": attach_type,
            "numbers": numbers,
        })
    return result


def _picker_probe(provider: OriginalAssets, asset_key: str) -> dict:
    asset = provider.raw_json(asset_key)
    exports = asset.get("Exports", [])
    names = {export.get("ObjectName") for export in exports}
    template = "CanvasPanel_B6"
    template_exists = template in names
    template_slot = None
    if template_exists:
        export = next(export for export in exports if export.get("ObjectName") == template)
        slot = next((prop.get("Value") for prop in export.get("Data", []) if prop.get("Name") == "Slot"), None)
        if slot:
            template_slot = exports[slot - 1].get("ObjectName")
    vertical = next((export for export in exports if export.get("ObjectName") == "VerticalBox_88"), None)
    slots = next((prop.get("Value") for prop in vertical.get("Data", []) if prop.get("Name") == "Slots"), []) if vertical else []
    class_export = next((export for export in exports if _type_name(export) == "ClassExport"), None)
    properties = {prop.get("Name") for prop in (class_export or {}).get("LoadedProperties", [])}
    binding_export = next((export for export in exports if export.get("ObjectName") == "ComponentDelegateBinding_0"), None)
    bindings = next((prop.get("Value") for prop in (binding_export or {}).get("Data", [])
                     if prop.get("Name") == "ComponentDelegateBindings"), [])
    handler_template = next((export.get("ObjectName") for export in exports
                             if "Button_B6" in str(export.get("ObjectName"))
                             and "OnButtonClicked" in str(export.get("ObjectName"))), None)
    return {
        "asset": asset_key,
        "template": template,
        "templateExists": template_exists,
        "templateSlot": template_slot,
        "buttonInfoExists": "Button_info_6" in names,
        "verticalBox": "VerticalBox_88" in names,
        "slotCount": len(slots),
        "classHasButtonB6": "Button_B6" in properties,
        "bindingCount": len(bindings),
        "handlerTemplate": handler_template,
        "exportCount": len(exports),
    }


def _live_slot_probe(provider: OriginalAssets) -> dict:
    asset = provider.raw_json("ui_box_child_gun_slot")
    function = _find_function(asset, "update_weapon_image/name")
    code = function.get("ScriptBytecode") or []
    result = {"asset": "ui_box_child_gun_slot", "function": "update_weapon_image/name",
              "available": False, "sniperCase": None, "spareCase": None, "bytecodeLength": len(code),
              "switches": _switch_cases(function, evaluate_results=False)}
    if len(code) > 26:
        try:
            sniper = code[13]["AssignmentExpression"]["Parameters"][1]
            spare = code[25]["AssignmentExpression"]["Parameters"][1]
            if _type_name(sniper) == "EX_ByteConst" and _type_name(spare) == "EX_ByteConst":
                result.update({"available": True, "sniperCase": sniper.get("Value"), "spareCase": spare.get("Value")})
        except (KeyError, IndexError, TypeError):
            pass
    return result


def _attachment_ui_probe(provider: OriginalAssets, enum_by_short: Mapping[str, int]) -> dict:
    max_cases = {}
    for asset_key, function_name in (
        ("ui_box_child_gun_slot", "get_attach_enable_info_all_slot"),
        ("ui_weapon_child_gun_slot", "get_attach_enable_info_all_slot"),
        ("ui_main_weapon_box", "get_weapon_attach_map_by_slot_number_and_weapon"),
        ("ui_weapon_select", "get_weapon_attach_map_by_slot_number_and_weapon"),
    ):
        try:
            asset = provider.raw_json(asset_key)
            function = _find_function(asset, function_name)
            cases = []
            for switch in _switch_cases(function, evaluate_results=False):
                cases.extend(case["index"] for case in switch["cases"] if isinstance(case["index"], int))
            max_cases[asset_key + "." + function_name] = max(cases) if cases else None
        except AssetMergeError:
            max_cases[asset_key + "." + function_name] = None
    attach_rows = _attach_select_probe(provider, enum_by_short)
    reachable = sorted({row["weaponType"] for row in attach_rows if row.get("weaponType") is not None})
    return {
        "maxGunTypeCases": max_cases,
        "selectDataGunTypes": reachable,
        "newGunAttachmentUIReachableAbove": max((value for value in max_cases.values() if value is not None), default=None),
        "selectChildHasGunTypeSwitch": False,
    }


def _probe_cache_key(provider: OriginalAssets) -> tuple:
    key = []
    for spec in provider.index.values():
        path = provider.dir / spec.file
        try:
            stat = path.stat()
            key.append((spec.key, stat.st_size, stat.st_mtime_ns))
        except OSError:
            key.append((spec.key, None, None))
    return (str(provider.dir.resolve()).casefold(), tuple(key))


_PROBE_CACHE: dict[tuple, dict] = {}


def probe_ui(provider: OriginalAssets) -> dict:
    cache_key = _probe_cache_key(provider)
    if cache_key in _PROBE_CACHE:
        return copy.deepcopy(_PROBE_CACHE[cache_key])
    enum = _enum_probe(provider)
    enum_by_short = {_enum_short(item["name"]): item["value"] for item in enum["members"]}
    gun_rows = _gun_rows_probe(provider, enum_by_short)
    select_rows = _select_rows_probe(provider, enum_by_short)
    mappings = {
        "forward_number": _mapping_probe(provider, "ui_weapon_select", "get_weapon_number_by_gun_type"),
        "forward_number_box": _mapping_probe(provider, "ui_weapon_box", "get_weapon_number_by_gun_type"),
        "forward_loco": _mapping_probe(provider, "ui_change_gun_child", "get_weapon_LOCO_number_by_gun_type"),
        "forward_loco_box": _mapping_probe(provider, "ui_box_gun_child", "get_weapon_LOCO_number_by_gun_type"),
        "inverse_loco": _mapping_probe(provider, "ui_change_gun_child", "get_gun_type_by_weapon_LOCO_number"),
        "inverse_loco_box": _mapping_probe(provider, "ui_box_gun_child", "get_gun_type_by_weapon_LOCO_number"),
    }
    # Spare cases: forward cases 10/11/12 map to zero; inverse cases 0/1 map to
    # zero.  Case 0 of the forward number switch is gun type 0, not a spare.
    forward_spare = sorted(set(mappings["forward_number"]["zeroCases"]) &
                           set(mappings["forward_loco"]["zeroCases"]) - {0})
    inverse_spare = sorted(set(mappings["inverse_loco"]["zeroCases"]) &
                           set(mappings["inverse_loco_box"]["zeroCases"]))
    live = _live_slot_probe(provider)
    pickers = {key: _picker_probe(provider, key) for key in ("ui_change_gun_child", "ui_box_gun_child")}
    attachment = _attachment_ui_probe(provider, enum_by_short)
    probe = {
        "probeVersion": 1,
        "enum": enum,
        "gunDataRows": gun_rows,
        "selectRows": select_rows,
        "attachSelectRows": _attach_select_probe(provider, enum_by_short),
        "mappings": mappings,
        "spareForwardCases": forward_spare,
        "spareInverseCases": inverse_spare,
        "liveSlot": live,
        "pickers": pickers,
        "attachmentUI": attachment,
        "reserved": RESERVED,
    }
    body = dict(probe)
    probe["fingerprint"] = _sha256_json(body)
    _PROBE_CACHE[cache_key] = copy.deepcopy(probe)
    return probe


# ---------------------------------------------------------------------------
# UI allocation
# ---------------------------------------------------------------------------


def _entry_identifier(entry: UIExtension) -> str:
    return entry.weapon_id or entry.attachment_id or entry.registration_id


def _is_ptrd(entry: UIExtension) -> bool:
    return entry.mod == RESERVED["mod"] or entry.weapon_id == RESERVED["mod"]


def _allocate_weapon(
    entry: UIExtension,
    probe: Mapping[str, Any],
    pools: dict[str, list],
    next_ids: dict[str, int],
    used: dict[str, set],
    blockers: list[dict],
) -> dict:
    ptrd = _is_ptrd(entry)
    allocation: dict[str, Any] = {
        "mod": entry.mod,
        "kind": "weapon",
        "identifier": _entry_identifier(entry),
        "displayCn": entry.display_cn,
        "displayEn": entry.display_en,
        "ptrd": ptrd,
        "liveHud": STATUS_BLOCKED,
        "status": STATUS_OFFLINE_PLAN,
        "declaredStatus": entry.status,
    }
    if entry.status == STATUS_BLOCKED:
        blockers.append({"code": "UI_ENTRY_BLOCKED", "mod": entry.mod,
                         "identifier": allocation["identifier"]})
    if ptrd:
        wanted = {
            "gunType": (entry.gun_type, RESERVED["gun_type"]),
            "dataRow": (entry.data_row, RESERVED["data_row"]),
            "selectRow": (entry.select_row, RESERVED["select_row"]),
            "forwardCase": (None, RESERVED["forward_case"]),
            "inverseCase": (None, RESERVED["inverse_case"]),
            "widgetRow": (None, RESERVED["widget_row"]),
        }
        for field_name, (declared, expected) in wanted.items():
            if declared is not None and declared != expected:
                blockers.append({"code": "RESERVED_UI_ID_MISMATCH", "mod": entry.mod,
                                 "identifier": allocation["identifier"], "field": field_name,
                                 "expected": expected, "declared": declared})
            allocation[field_name] = expected
            used.setdefault(field_name, set()).add(expected)
        for pool_name, value in (("forward", RESERVED["forward_case"]),
                                 ("inverse", RESERVED["inverse_case"])):
            if value in pools[pool_name]:
                pools[pool_name].remove(value)
            else:
                blockers.append({"code": "RESERVED_CASE_NOT_SPARE", "mod": entry.mod,
                                 "pool": pool_name, "case": value, "spare": list(pools[pool_name])})
        if probe["liveSlot"].get("available") and probe["liveSlot"].get("spareCase") == RESERVED["live_case"]:
            allocation["liveCase"] = RESERVED["live_case"]
            allocation["liveHud"] = STATUS_OFFLINE_PLAN
            if RESERVED["live_case"] in pools["live"]:
                pools["live"].remove(RESERVED["live_case"])
        else:
            blockers.append({"code": "LIVE_HUD_PATTERN_MISMATCH", "mod": entry.mod,
                             "identifier": allocation["identifier"],
                             "spareCase": probe["liveSlot"].get("spareCase")})
        return allocation

    gun_type = entry.gun_type
    if gun_type is not None:
        if gun_type == RESERVED["gun_type"] or gun_type in used.get("gunType", set()):
            blockers.append({"code": "UI_ID_CONFLICT", "mod": entry.mod, "field": "gunType", "value": gun_type})
        elif gun_type < probe["enum"]["maxValue"]:
            blockers.append({"code": "ORIGINAL_UI_ID", "mod": entry.mod, "field": "gunType", "value": gun_type})
    else:
        while next_ids["gunType"] in used.get("gunType", set()):
            next_ids["gunType"] += 1
        gun_type = next_ids["gunType"]
        next_ids["gunType"] += 1
    allocation["gunType"] = gun_type

    for field_name, next_name, reserved_value, floor in (
        ("dataRow", "dataRow", RESERVED["data_row"], RESERVED["data_row"] + 1),
        ("selectRow", "selectRow", RESERVED["select_row"], RESERVED["select_row"] + 1),
    ):
        declared = getattr(entry, "data_row" if field_name == "dataRow" else "select_row")
        if declared is None:
            while next_ids[next_name] in used.get(field_name, set()):
                next_ids[next_name] += 1
            value = next_ids[next_name]
            next_ids[next_name] += 1
        else:
            value = declared
            if value == reserved_value or value in used.get(field_name, set()):
                blockers.append({"code": "UI_ID_CONFLICT", "mod": entry.mod,
                                 "field": field_name, "value": value})
            if value < floor:
                blockers.append({"code": "ORIGINAL_UI_ID", "mod": entry.mod,
                                 "field": field_name, "value": value})
        allocation[field_name] = value

    for field_name, pool_name in (("forwardCase", "forward"), ("inverseCase", "inverse")):
        if pools[pool_name]:
            allocation[field_name] = pools[pool_name].pop(0)
        else:
            allocation[field_name] = None
            blockers.append({
                "code": "UI_SWITCH_CAPACITY_EXHAUSTED",
                "mod": entry.mod,
                "identifier": allocation["identifier"],
                "pool": pool_name,
                "spare": list(probe["spareForwardCases"] if pool_name == "forward"
                              else probe["spareInverseCases"]),
                "note": "original bytecode has no spare enum case left; adding cases requires recomputing "
                        "Kismet code offsets and is not attempted",
            })

    widget_row = entry.detail.get("widget_row") if isinstance(entry.detail, dict) else None
    if widget_row is None:
        while next_ids["widgetRow"] in used.get("widgetRow", set()) or next_ids["widgetRow"] == RESERVED["widget_row"]:
            next_ids["widgetRow"] += 1
        widget_row = next_ids["widgetRow"]
        next_ids["widgetRow"] += 1
    if widget_row in used.get("widgetRow", set()) or widget_row == RESERVED["widget_row"]:
        blockers.append({"code": "UI_ID_CONFLICT", "mod": entry.mod,
                         "field": "widgetRow", "value": widget_row})
    allocation["widgetRow"] = widget_row

    if pools["live"]:
        allocation["liveCase"] = pools["live"].pop(0)
        allocation["liveHud"] = STATUS_OFFLINE_PLAN
    else:
        allocation["liveCase"] = STATUS_BLOCKED
        allocation["liveHud"] = STATUS_BLOCKED

    for field_name in ("gunType", "dataRow", "selectRow", "widgetRow"):
        value = allocation.get(field_name)
        if isinstance(value, int):
            used.setdefault(field_name, set()).add(value)
    return allocation


def _allocate_attachment(
    entry: UIExtension,
    probe: Mapping[str, Any],
    used: dict[str, set],
    next_ids: dict[str, int],
    blockers: list[dict],
) -> dict:
    allocation: dict[str, Any] = {
        "mod": entry.mod,
        "kind": "attachment",
        "identifier": _entry_identifier(entry),
        "displayCn": entry.display_cn,
        "displayEn": entry.display_en,
        "status": STATUS_OFFLINE_PLAN,
        "declaredStatus": entry.status,
    }
    if entry.status == STATUS_BLOCKED:
        blockers.append({"code": "UI_ENTRY_BLOCKED", "mod": entry.mod,
                         "identifier": allocation["identifier"]})
    target_gun_type = entry.target_gun_type
    if target_gun_type is None:
        blockers.append({"code": "TARGET_GUN_TYPE_UNKNOWN", "mod": entry.mod,
                         "identifier": allocation["identifier"]})
    else:
        allocation["targetGunType"] = target_gun_type
        attached = probe["attachmentUI"]["selectDataGunTypes"]
        max_case = probe["attachmentUI"]["newGunAttachmentUIReachableAbove"]
        if target_gun_type not in attached:
            blockers.append({"code": "ATTACHMENT_TARGET_GUN_NOT_IN_TABLE", "mod": entry.mod,
                             "identifier": allocation["identifier"], "targetGunType": target_gun_type,
                             "known": attached})
        if max_case is not None and target_gun_type > max_case:
            blockers.append({"code": "ATTACHMENT_UI_CHAIN_MISSING", "mod": entry.mod,
                             "identifier": allocation["identifier"], "targetGunType": target_gun_type,
                             "maxCase": max_case,
                             "note": "original attachment widgets dispatch only up to this gun type"})
    slot = entry.slot
    if slot is None:
        blockers.append({"code": "ATTACHMENT_SLOT_UNKNOWN", "mod": entry.mod,
                         "identifier": allocation["identifier"]})
    else:
        allocation["slot"] = slot
    row = next((item for item in probe["attachSelectRows"]
                if item.get("weaponType") == target_gun_type and item.get("attachType") == slot), None)
    if row is None and target_gun_type is not None and slot is not None:
        blockers.append({"code": "ATTACHMENT_SLOT_ROW_MISSING", "mod": entry.mod,
                         "identifier": allocation["identifier"], "targetGunType": target_gun_type, "slot": slot})
    elif row is not None:
        allocation["selectDataRow"] = row["row"]
        allocation["targetGunTypeEnum"] = row.get("weaponTypeEnum")
        allocation["slotEnum"] = row.get("attachTypeEnum")

    attach_row = entry.attach_row
    if attach_row is None:
        while next_ids["attachRow"] in used.get("attachRow", set()):
            next_ids["attachRow"] += 1
        attach_row = next_ids["attachRow"]
        next_ids["attachRow"] += 1
    if attach_row == RESERVED["attach_row"] or attach_row in used.get("attachRow", set()):
        blockers.append({"code": "UI_ID_CONFLICT", "mod": entry.mod, "field": "attachRow", "value": attach_row})
    allocation["attachRow"] = attach_row
    used.setdefault("attachRow", set()).add(attach_row)
    allocation["researchCostDeclared"] = bool(isinstance(entry.detail, dict) and entry.detail.get("research_cost"))
    return allocation


def _enrich_attachment_entries(
    entries: Sequence[UIExtension],
    provider: OriginalAssets,
    probe: Mapping[str, Any],
) -> list[UIExtension]:
    """Infer target gun/slot from the declared donor row when a peer omits them."""
    enum_by_short = {_enum_short(item["name"]): item["value"] for item in probe["enum"]["members"]}
    rows = {str(row.get("Name")): row for row in _table_rows(provider.raw_json("attach_data"))}
    result = []
    for entry in entries:
        if entry.kind != "attachment" or (entry.target_gun_type is not None and entry.slot is not None):
            result.append(entry)
            continue
        props = entry.detail.get("attachmentProperties", {}) if isinstance(entry.detail, dict) else {}
        donor = props.get("donorRow", props.get("attachRow", entry.attach_row))
        row = rows.get(str(donor)) if donor is not None else None
        if row is None:
            result.append(entry)
            continue
        try:
            gun_type_raw = _prop_value(_logical_prop(row, "gun_type_class"))
            attach_type_raw = _prop_value(_logical_prop(row, "attach_type_class"))
        except AssetMergeError:
            result.append(entry)
            continue
        target = entry.target_gun_type if entry.target_gun_type is not None else _enum_value(gun_type_raw, enum_by_short)
        slot = entry.slot if entry.slot is not None else _enum_number(str(attach_type_raw))
        attach_row = entry.attach_row
        if attach_row is None and props.get("attachRow") is not None:
            attach_row = int(props["attachRow"])
        result.append(UIExtension(
            mod=entry.mod, kind=entry.kind, registration_id=entry.registration_id,
            weapon_id=entry.weapon_id, attachment_id=entry.attachment_id,
            display_cn=entry.display_cn, display_en=entry.display_en,
            gun_type=entry.gun_type, data_row=entry.data_row, select_row=entry.select_row,
            slot=slot, target_gun_type=target, attach_row=attach_row,
            priority=entry.priority, status=entry.status,
            detail={**entry.detail, "inferredFromDonorRow": str(donor),
                    "donorGunType": gun_type_raw, "donorAttachType": attach_type_raw},
        ))
    return result


def _ui_patches(allocations: list[dict], probe: Mapping[str, Any]) -> list[dict]:
    patches: list[dict] = []
    for allocation in allocations:
        if allocation["kind"] != "weapon" or allocation.get("gunType") is None:
            continue
        gun_type = allocation["gunType"]
        data_row = allocation.get("dataRow")
        select_row = allocation.get("selectRow")
        forward = allocation.get("forwardCase")
        inverse = allocation.get("inverseCase")
        if forward is not None:
            for asset in ("ui_weapon_select", "ui_weapon_box"):
                patches.append({"patch": "switch-case", "asset": asset, "function": "get_weapon_number_by_gun_type",
                                "oldCase": forward, "newCase": gun_type, "result": data_row,
                                "mod": allocation["mod"], "target": allocation["identifier"]})
            for asset in ("ui_change_gun_child", "ui_box_gun_child"):
                patches.append({"patch": "switch-case", "asset": asset,
                                "function": "get_weapon_LOCO_number_by_gun_type",
                                "oldCase": forward, "newCase": gun_type, "result": select_row,
                                "mod": allocation["mod"], "target": allocation["identifier"]})
        if inverse is not None:
            for asset in ("ui_change_gun_child", "ui_box_gun_child"):
                patches.append({"patch": "switch-case", "asset": asset,
                                "function": "get_gun_type_by_weapon_LOCO_number",
                                "oldCase": inverse, "newCase": select_row, "result": gun_type,
                                "mod": allocation["mod"], "target": allocation["identifier"]})
        widget_row = allocation.get("widgetRow")
        if widget_row is not None:
            for asset in ("ui_change_gun_child", "ui_box_gun_child"):
                patches.append({
                    "patch": "clone-widget",
                    "asset": asset,
                    "template": "CanvasPanel_B6",
                    "row": widget_row,
                    "selectRow": select_row,
                    "displayCn": allocation.get("displayCn") or allocation["identifier"],
                    "displayEn": allocation.get("displayEn") or allocation["identifier"],
                    # UAssetAPI treats a trailing "_<number>" as an FName number suffix;
                    # keep the handler base name free of that pattern.
                    "handler": f"R7_OnPrimaryWeaponClicked{widget_row}",
                    "mod": allocation["mod"],
                    "target": allocation["identifier"],
                })
        live_case = allocation.get("liveCase")
        if live_case is not None and live_case != STATUS_BLOCKED:
            patches.append({
                "patch": "live-slot-case",
                "asset": "ui_box_child_gun_slot",
                "function": "update_weapon_image/name",
                "oldCase": live_case,
                "newCase": gun_type,
                "result": data_row,
                "categoryDonor": probe["liveSlot"].get("sniperCase"),  # type: ignore[union-attr]
                "mod": allocation["mod"],
                "target": allocation["identifier"],
            })
        if allocation.get("liveHud") == STATUS_BLOCKED:
            patches.append({"patch": "live-slot-unavailable", "asset": "ui_box_child_gun_slot",
                            "mod": allocation["mod"], "target": allocation["identifier"],
                            "note": "no spare live-HUD case; selection picker remains planned"})
    return sorted(patches, key=lambda item: (item["patch"], item["asset"], item.get("newCase", -1),
                                             item.get("target", ""), item.get("function", "")))


def _allocator_data_operations(allocations: list[dict]) -> list[AssetOperation]:
    operations: list[AssetOperation] = []
    for allocation in allocations:
        if allocation["kind"] == "weapon" and allocation.get("gunType") is not None:
            gun_type = allocation["gunType"]
            member = f"NewEnumerator{gun_type}"
            operations.append(AssetOperation(
                mod=allocation["mod"],
                asset="gun_enum",
                op="enum-insert",
                value={"member": member, "value": gun_type,
                       "display_cn": allocation.get("displayCn") or allocation["identifier"],
                       "display_en": allocation.get("displayEn") or allocation["identifier"]},
                source_sha256=None,
                merge="exclusive",
                origin="ui-allocator",
                status=STATUS_OFFLINE_PLAN,
            ))
            operations.append(AssetOperation(
                mod=allocation["mod"],
                asset="gun_select",
                op="clone-row",
                row=str(allocation["selectRow"]),
                value={
                    "from": allocation.get("selectDonor", "5"),
                    "overrides": {
                        "gun_type": {"enum": "00_gun_type::" + member},
                        "gun_name_CN": {"text": allocation.get("displayCn") or allocation["identifier"]},
                        "gun_name_EN": {"text": allocation.get("displayEn") or allocation["identifier"]},
                    },
                    "enumReplaces": {},
                },
                merge="exclusive",
                origin="ui-allocator",
                detail={"after": "10"},
                status=STATUS_OFFLINE_PLAN,
            ))
        elif allocation["kind"] == "attachment" and allocation.get("selectDataRow"):
            operations.append(AssetOperation(
                mod=allocation["mod"],
                asset="attach_select",
                op="append-array",
                row=str(allocation["selectDataRow"]),
                field="attach_number_array",
                value=allocation["attachRow"],
                merge="append",
                origin="ui-allocator",
                status=STATUS_OFFLINE_PLAN,
            ))
    return operations


def plan_ui(
    entries: Sequence[UIExtension],
    probe: Mapping[str, Any],
    *,
    allow_blocked: bool = False,
) -> dict:
    blockers: list[dict] = []
    used: dict[str, set] = {name: set() for name in
                            ("gunType", "dataRow", "selectRow", "widgetRow", "attachRow")}
    ptrd_present = any(_is_ptrd(entry) and entry.kind == "weapon" for entry in entries)
    pools = {
        "forward": (list(probe["spareForwardCases"]) if ptrd_present
                    else [case for case in probe["spareForwardCases"] if case != RESERVED["forward_case"]]),
        "inverse": (list(probe["spareInverseCases"]) if ptrd_present
                    else [case for case in probe["spareInverseCases"] if case != RESERVED["inverse_case"]]),
        "live": ([case for case in [probe["liveSlot"].get("spareCase")] if isinstance(case, int)]
                 if not ptrd_present else []),
    }
    if RESERVED["forward_case"] not in probe["spareForwardCases"]:
        blockers.append({"code": "RESERVED_FORWARD_CASE_MISSING", "mod": RESERVED["mod"],
                         "case": RESERVED["forward_case"], "spare": probe["spareForwardCases"]})
    if RESERVED["inverse_case"] not in probe["spareInverseCases"]:
        blockers.append({"code": "RESERVED_INVERSE_CASE_MISSING", "mod": RESERVED["mod"],
                         "case": RESERVED["inverse_case"], "spare": probe["spareInverseCases"]})
    data_rows = [int(row["row"]) for row in probe["gunDataRows"] if str(row["row"]).isdigit()]
    select_rows = [int(row["row"]) for row in probe["selectRows"] if str(row["row"]).isdigit()]
    next_ids = {
        "gunType": max(RESERVED["gun_type"] + 1, int(probe["enum"]["maxValue"]) + 1),
        "dataRow": max(RESERVED["data_row"] + 1, (max(data_rows) if data_rows else 0) + 1),
        "selectRow": max(RESERVED["select_row"] + 1, (max(select_rows) if select_rows else 0) + 1),
        "widgetRow": RESERVED["widget_row"] + 1,
        "attachRow": RESERVED["attach_row"] + 1,
    }
    ordered = sorted(entries, key=lambda entry: (0 if _is_ptrd(entry) else 1, entry.kind != "weapon",
                                                 entry.priority, _entry_identifier(entry), entry.mod))
    allocations: list[dict] = []
    for entry in ordered:
        if entry.kind == "weapon":
            allocations.append(_allocate_weapon(entry, probe, pools, next_ids, used, blockers))
        else:
            allocations.append(_allocate_attachment(entry, probe, used, next_ids, blockers))
    patches = _ui_patches(allocations, probe)
    operations = _allocator_data_operations(allocations)
    blockers_sorted = sorted(blockers, key=lambda item: (item.get("code", ""), item.get("mod", ""),
                                                         item.get("identifier", ""), str(item.get("field", ""))))
    status = STATUS_BLOCKED if blockers_sorted else STATUS_OFFLINE_PLAN
    plan = {
        "uiPlanVersion": UI_PLAN_VERSION,
        "probeFingerprint": probe.get("fingerprint"),
        "reserved": dict(RESERVED),
        "allocations": allocations,
        "patches": patches,
        "dataOperations": [asdict(operation) for operation in operations],
        "blockers": blockers_sorted,
        "status": status,
        "statuses": {STATUS_OFFLINE_PLAN: status == STATUS_OFFLINE_PLAN,
                     STATUS_COOKED_STATIC_PASS: False,
                     STATUS_PUBLISHED_GAME_PASS: False},
        "capacity": {
            "newWeaponsAllowed": len(probe["spareInverseCases"]) - 1,
            "spareForwardCases": list(probe["spareForwardCases"]),
            "spareInverseCases": list(probe["spareInverseCases"]),
            "liveHudSpareCases": [] if ptrd_present else [probe["liveSlot"].get("spareCase")],
        },
    }
    body = dict(plan)
    plan["fingerprint"] = _sha256_json(body)
    if blockers_sorted and not allow_blocked:
        raise UIAllocationError(
            "UI allocation failed closed: " + ", ".join(sorted({item["code"] for item in blockers_sorted})),
            code="UI_ALLOCATION_BLOCKED",
            details={"blockers": blockers_sorted, "plan": plan},
        )
    return plan


# ---------------------------------------------------------------------------
# Asset merge
# ---------------------------------------------------------------------------


def _apply_enum_insert(asset: dict, operation: AssetOperation) -> None:
    value = operation.value
    if not isinstance(value, Mapping) or "member" not in value or "value" not in value:
        raise AssetMergeError("enum-insert requires {member, value}", code="INVALID_OPERATION")
    member = str(value["member"])
    number = value["value"]
    if isinstance(number, bool) or not isinstance(number, int) or number < 0:
        raise AssetMergeError("enum-insert value must be a non-negative integer", code="INVALID_OPERATION")
    export = _export(asset)
    enum = export.get("Enum")
    names = enum["Names"]
    max_index = max(range(len(names)), key=lambda index: names[index]["Item2"])
    maximum = names[max_index]
    if any(item["Item1"] == member or item["Item1"].split("::")[-1] == member for item in names):
        raise AssetMergeError("Duplicate enum member " + member, code="DUPLICATE_ENUM_MEMBER")
    if number < maximum["Item2"]:
        raise AssetMergeError("Enum value %d is below the current sentinel %d" % (number, maximum["Item2"]),
                              code="ENUM_VALUE_OUT_OF_ORDER")
    if any(item["Item2"] == number for item in names if item is not maximum):
        raise AssetMergeError("Enum value already used: %d" % number, code="DUPLICATE_ENUM_VALUE")
    insert = copy.deepcopy(maximum)
    insert["Item1"] = "00_gun_type::" + member
    insert["Item2"] = number
    maximum["Item2"] = number + 1
    names.insert(max_index, insert)
    display = next((prop for prop in export.get("Data", []) if prop.get("Name") == "DisplayNameMap"), None)
    if display and isinstance(display.get("Value"), list) and display["Value"]:
        label = copy.deepcopy(display["Value"][-1])
        label[0]["Value"] = member
        _set_text(label[1], str(value.get("display_cn") or member), "Enum",
                  namespace="G2Mods." + operation.mod)
        display["Value"].append(label)


def _apply_clone_row(asset: dict, operation: AssetOperation) -> None:
    if not operation.row:
        raise AssetMergeError("clone-row requires a target row", code="INVALID_OPERATION")
    rows = _table_rows(asset)
    target = str(operation.row)
    if any(str(row.get("Name")) == target for row in rows):
        raise AssetMergeError("Row already exists: " + target, code="DUPLICATE_ROW_INSERT")
    value = operation.value
    donor_name = str(value.get("from"))
    donor = _row_by_name(asset, donor_name)
    clone = copy.deepcopy(donor)
    clone["Name"] = target
    for enum_name, replacement in (value.get("enumReplaces") or {}).items():
        def replace(node):
            if isinstance(node, dict):
                return {key: replace(child) for key, child in node.items()}
            if isinstance(node, list):
                return [replace(child) for child in node]
            if node == enum_name:
                return replacement
            return node
        clone = replace(clone)
    for logical, override in (value.get("overrides") or {}).items():
        if str(logical).casefold() in ("rowname", "name", "row"):
            continue
        prop = _logical_prop(clone, logical)
        _set_prop(prop, override)
    after = (operation.detail or {}).get("after") or (value.get("after") if isinstance(value, dict) else None)
    _insert_row(rows, clone, after)


def _insert_row(rows: list, row: dict, after: Any = None) -> None:
    if after is not None:
        for index, existing in enumerate(rows):
            if str(existing.get("Name")) == str(after):
                rows.insert(index + 1, row)
                return
        raise AssetMergeError("Insert anchor row missing: %s" % after, code="SOURCE_ROW_MISSING")
    rows.append(row)


def _apply_insert_row(asset: dict, operation: AssetOperation) -> None:
    rows = _table_rows(asset)
    target = str(operation.row)
    if any(str(row.get("Name")) == target for row in rows):
        raise AssetMergeError("Row already exists: " + target, code="DUPLICATE_ROW_INSERT")
    value = operation.value
    if not isinstance(value, Mapping) or "Value" not in value or not isinstance(value.get("Value"), list):
        raise AssetMergeError("insert-row requires a full row object with Name/Value", code="INVALID_OPERATION")
    row = copy.deepcopy(dict(value))
    row["Name"] = target
    after = (operation.detail or {}).get("after")
    _insert_row(rows, row, after)


def _check_preconditions(asset: dict, operation: AssetOperation) -> None:
    pre = operation.precondition or {}
    rows = _table_rows(asset)
    row = None
    if operation.row:
        row = next((item for item in rows if str(item.get("Name")) == str(operation.row)), None)
    if pre.get("rowAbsent") and row is not None:
        raise AssetMergeError("Precondition failed: row exists", code="PRECONDITION_FAILED",
                              details={"asset": operation.asset, "row": operation.row})
    if pre.get("rowPresent") and row is None:
        raise AssetMergeError("Precondition failed: row missing", code="PRECONDITION_FAILED",
                              details={"asset": operation.asset, "row": operation.row})
    prop = None
    if row is not None and operation.field:
        try:
            prop = _logical_prop(row, operation.field)
        except AssetMergeError:
            prop = None
    if pre.get("absent") and prop is not None:
        raise AssetMergeError("Precondition failed: field exists", code="PRECONDITION_FAILED",
                              details={"asset": operation.asset, "row": operation.row, "field": operation.field})
    if "equals" in pre:
        if prop is None or _prop_value(prop) != pre["equals"]:
            raise AssetMergeError("Precondition failed: field value differs", code="PRECONDITION_FAILED",
                                  details={"asset": operation.asset, "row": operation.row,
                                           "field": operation.field, "expected": pre["equals"]})
    if "notEquals" in pre:
        if prop is not None and _prop_value(prop) == pre["notEquals"]:
            raise AssetMergeError("Precondition failed: field equals forbidden value", code="PRECONDITION_FAILED",
                                  details={"asset": operation.asset, "row": operation.row,
                                           "field": operation.field, "forbidden": pre["notEquals"]})


def _merge_field_group(asset: dict, asset_key: str, row_name: str, field_name: str,
                       operations: list[AssetOperation]) -> None:
    rows = _table_rows(asset)
    row = next((item for item in rows if str(item.get("Name")) == str(row_name)), None)
    if row is None:
        raise AssetMergeError("Missing target row " + str(row_name), code="SOURCE_ROW_MISSING",
                              details={"asset": asset_key, "row": row_name})
    prop = _logical_prop(row, field_name)
    original = _prop_value(prop)
    modes = {operation.merge for operation in operations}
    ordered = sorted(operations, key=lambda op: (op.mod, canonical_json(op.value)))
    if "append" in modes:
        if modes != {"append"}:
            raise AssetMergeError("Cannot mix append with other field semantics", code="FIELD_MERGE_CONFLICT",
                                  details={"asset": asset_key, "row": row_name, "field": field_name})
        current = prop.get("Value")
        if not isinstance(current, list):
            raise AssetMergeError("append-array target is not an array", code="FIELD_MERGE_CONFLICT",
                                  details={"asset": asset_key, "row": row_name, "field": field_name})

        def raw_value(item):
            return item.get("Value") if isinstance(item, dict) and "Value" in item else item

        existing = {canonical_json(raw_value(item)) for item in current}
        template = current[-1] if current and isinstance(current[-1], dict) else None
        for operation in ordered:
            items = operation.value if isinstance(operation.value, list) else [operation.value]
            for item in items:
                marker = canonical_json(item)
                if marker in existing:
                    raise AssetMergeError("Duplicate array item", code="DUPLICATE_ARRAY_ITEM",
                                          details={"asset": asset_key, "row": row_name,
                                                   "field": field_name, "item": item})
                existing.add(marker)
                if template is not None:
                    element = copy.deepcopy(template)
                    element["Value"] = item
                    if "Name" in element:
                        element["Name"] = str(len(current))
                    if "ArrayIndex" in element:
                        element["ArrayIndex"] = 0
                    current.append(element)
                else:
                    current.append(copy.deepcopy(item))
        return
    if "exclusive" in modes:
        if modes - {"exclusive", "identical"}:
            raise AssetMergeError("Absolute set cannot mix with additive/multiplicative operations",
                                  code="FIELD_MERGE_CONFLICT",
                                  details={"asset": asset_key, "row": row_name, "field": field_name,
                                           "contributors": [op.mod for op in ordered]})
        values = {canonical_json(operation.value) for operation in operations if operation.merge in ("exclusive", "identical")}
        if len(values) != 1:
            raise AssetMergeError("Same-field absolute conflict", code="FIELD_CONFLICT",
                                  details={"asset": asset_key, "row": row_name, "field": field_name,
                                           "contributors": [op.mod for op in ordered],
                                           "values": [op.value for op in ordered]})
        _set_prop(prop, ordered[0].value)
        return
    adds = [op for op in ordered if op.merge == "add"]
    multiplies = [op for op in ordered if op.merge == "multiply"]
    if not _is_number(original):
        raise AssetMergeError("Relative merge on non-numeric field", code="FIELD_MERGE_CONFLICT",
                              details={"asset": asset_key, "row": row_name, "field": field_name})
    result = original
    for operation in adds:
        if not _is_number(operation.value):
            raise AssetMergeError("Add value is not numeric", code="FIELD_MERGE_CONFLICT")
        result = result + operation.value
    for operation in multiplies:
        if not _is_number(operation.value):
            raise AssetMergeError("Multiply value is not numeric", code="FIELD_MERGE_CONFLICT")
        result = result * operation.value
    if not math.isfinite(result):
        raise AssetMergeError("Relative merge produced a non-finite value", code="FIELD_MERGE_CONFLICT")
    prop["Value"] = result


def merge_asset_operations(
    provider: OriginalAssets,
    operations: Sequence[AssetOperation],
    *,
    allowed_assets: set[str] | None = None,
) -> list[MergedAsset]:
    deduped: dict[tuple, AssetOperation] = {}
    for operation in operations:
        if operation.op == "enum-insert" and isinstance(operation.value, Mapping):
            value_key = (operation.value.get("member"), operation.value.get("value"))
        else:
            value_key = canonical_json(operation.value)
        identity = (operation.mod, operation.asset, operation.op, operation.row,
                    operation.field, value_key, operation.merge)
        deduped.setdefault(identity, operation)
    operations = sorted(deduped.values(), key=lambda op: (
        op.asset, op.row or "", op.field or "", op.op, op.mod,
        canonical_json(op.value),
    ))
    grouped: dict[str, list[AssetOperation]] = {}
    for operation in operations:
        try:
            key = provider.key(operation.asset)
        except AssetBaselineError as error:
            raise AssetBaselineError(str(error), code=error.code, details=error.details) from error
        grouped.setdefault(key, []).append(operation)
    results: list[MergedAsset] = []
    for key in sorted(grouped):
        if allowed_assets is not None and key not in allowed_assets:
            raise AssetMergeError("Asset is not writable in this stage: " + key, code="ASSET_NOT_ALLOWED")
        spec = provider.index[key]
        baseline = provider.sha256(key)
        for operation in grouped[key]:
            if operation.source_sha256 is None:
                raise AssetBaselineError("Operation has no source SHA", code="SOURCE_SHA_MISSING",
                                         details={"asset": key, "mod": operation.mod})
            if operation.source_sha256 != baseline:
                raise AssetBaselineError(
                    "Stale original-asset SHA", code="STALE_SOURCE_SHA",
                    details={"asset": key, "mod": operation.mod, "expected": baseline,
                             "declared": operation.source_sha256},
                )
            if operation.op == "replace-asset":
                raise AssetMergeError(
                    "Full replacement of an original asset is forbidden; use row/field operations",
                    code="FULL_REPLACE_FORBIDDEN", details={"asset": key, "mod": operation.mod},
                )
        asset = provider.read_json(key)
        original_row_count = len(_table_rows(asset)) if spec.kind == "datatable" else 0
        original_export_count = len(asset.get("Exports", []))
        records: list[dict] = []

        # Group operations by semantic target before mutating.
        enum_ops = [op for op in grouped[key] if op.op == "enum-insert"]
        insert_ops = [op for op in grouped[key] if op.op in ("insert-row", "clone-row")]
        field_groups: dict[tuple[str, str], list[AssetOperation]] = {}
        for operation in grouped[key]:
            if operation.op in ("set-field", "add-field", "multiply-field", "append-array"):
                if not operation.row or not operation.field:
                    raise AssetMergeError("Field operation is missing row/field", code="INVALID_OPERATION",
                                          details={"mod": operation.mod})
                field_groups.setdefault((operation.row, operation.field), []).append(operation)

        for operation in sorted(enum_ops, key=lambda op: int((op.value or {}).get("value", -1))):
            _apply_enum_insert(asset, operation)
            records.append({"op": operation.op, "mod": operation.mod, "member": operation.value.get("member"),
                            "value": operation.value.get("value")})
        insert_seen: dict[str, AssetOperation] = {}
        for operation in sorted(insert_ops, key=lambda op: (str((op.detail or {}).get("after", "")),
                                                            str(op.row), op.mod)):
            target = str(operation.row)
            if target in insert_seen:
                other = insert_seen[target]
                raise AssetMergeError("Duplicate row insert", code="DUPLICATE_ROW_INSERT",
                                      details={"asset": key, "row": target,
                                               "contributors": sorted({other.mod, operation.mod})})
            insert_seen[target] = operation
            _check_preconditions(asset, operation)
            if operation.op == "clone-row":
                _apply_clone_row(asset, operation)
            else:
                _apply_insert_row(asset, operation)
            records.append({"op": operation.op, "mod": operation.mod, "row": target,
                            "from": (operation.value or {}).get("from")})
        for (row_name, field_name), group in sorted(field_groups.items(),
                                                    key=lambda item: (item[0][0], item[0][1])):
            for operation in group:
                _check_preconditions(asset, operation)
            _merge_field_group(asset, key, row_name, field_name, group)
            records.append({"op": "merge-fields", "row": row_name, "field": field_name,
                            "mods": sorted({op.mod for op in group}),
                            "semantics": sorted({op.merge for op in group})})
        _validate_asset_structure(spec, asset)
        _sync_namemap(asset)
        output_sha = _sha256_json(asset)
        results.append(MergedAsset(
            key=key,
            path=spec.path,
            source_sha256=baseline,
            output_sha256=output_sha,
            operations=records,
            contributors=sorted({operation.mod for operation in grouped[key]}),
            original_rows=original_row_count,
            output_rows=len(_table_rows(asset)) if spec.kind == "datatable" else 0,
            original_exports=original_export_count,
            output_exports=len(asset.get("Exports", [])),
            json=asset,
        ))
    return results


# ---------------------------------------------------------------------------
# Lock and plan
# ---------------------------------------------------------------------------


@dataclass
class MergedAsset:
    key: str
    path: str
    source_sha256: str
    output_sha256: str
    operations: list[dict]
    contributors: list[str]
    original_rows: int
    output_rows: int
    original_exports: int
    output_exports: int
    json: dict


@dataclass
class ExtensionPlan:
    modules: list[ModuleLoad]
    profile: platform_sdk.ResolutionPlan
    merged_assets: list[MergedAsset]
    ui_plan: dict
    lock: dict
    warnings: list[str]
    blockers: list[dict]
    statuses: dict[str, str]

    def report(self) -> dict:
        return {
            "sdkVersion": SDK_VERSION,
            "statuses": dict(self.statuses),
            "modules": [{
                "modId": load.mod_id, "path": load.path, "status": load.status,
                "descriptorSource": load.descriptor_source,
                "error": load.error, "errorCode": load.error_code,
                "warnings": load.warnings, "operationBlockers": load.operation_blockers,
                "disabled": load.disabled, "provenance": load.provenance(),
            } for load in self.modules],
            "profile": {
                "order": list(self.profile.order),
                "fingerprint": self.profile.fingerprint,
                "registrations": list(self.profile.registrations),
                "warnings": list(self.profile.warnings),
            },
            "mergedAssets": [{
                "key": asset.key, "path": asset.path,
                "sourceSha256": asset.source_sha256, "outputSha256": asset.output_sha256,
                "originalRows": asset.original_rows, "outputRows": asset.output_rows,
                "originalExports": asset.original_exports, "outputExports": asset.output_exports,
                "contributors": asset.contributors, "operations": asset.operations,
            } for asset in self.merged_assets],
            "uiPlan": self.ui_plan,
            "lock": self.lock,
            "warnings": self.warnings,
            "blockers": self.blockers,
        }


def build_lock(
    modules: Sequence[ModuleLoad],
    profile: platform_sdk.ResolutionPlan,
    provider: OriginalAssets,
    merged: Sequence[MergedAsset],
    ui_plan: Mapping[str, Any],
    *,
    statuses: Mapping[str, str],
    blockers: Sequence[Mapping[str, Any]],
    warnings: Sequence[str],
) -> dict:
    body = {
        "lockVersion": LOCK_VERSION,
        "sdkVersion": SDK_VERSION,
        "profileId": profile.profile_id,
        "gameId": profile.game_id,
        "gameVersion": profile.game_version,
        "profileLockFingerprint": profile.fingerprint,
        "resolvedOrder": list(profile.order),
        "selected": [load.provenance() for load in modules],
        "originalBaselines": provider.baselines(),
        "mergedAssets": [{
            "key": asset.key,
            "path": asset.path,
            "sourceSha256": asset.source_sha256,
            "outputSha256": asset.output_sha256,
            "operationCount": len(asset.operations),
            "contributors": asset.contributors,
        } for asset in merged],
        "uiPlanFingerprint": ui_plan.get("fingerprint"),
        "reserved": dict(RESERVED),
        "statuses": dict(statuses),
        "blockers": [dict(item) for item in blockers],
        "warnings": list(warnings),
        "publishedGamePass": False,
        "fingerprintAlgorithm": "sha256-canonical-json-v1",
    }
    lock = dict(body)
    lock["fingerprint"] = _sha256_json(body)
    return lock


def verify_lock(lock: Mapping[str, Any]) -> bool:
    if not isinstance(lock, Mapping):
        raise LockVerifyError("lock must be an object", code="LOCK_INVALID")
    if lock.get("lockVersion") != LOCK_VERSION:
        raise LockVerifyError("unsupported lock version", code="LOCK_VERSION_UNSUPPORTED")
    actual = lock.get("fingerprint")
    body = dict(lock)
    body.pop("fingerprint", None)
    expected = _sha256_json(body)
    if actual != expected:
        raise LockVerifyError("lock fingerprint mismatch", code="LOCK_FINGERPRINT_MISMATCH",
                              details={"expected": expected, "actual": actual})
    return True


def build_extension_plan(
    mod_paths: Sequence[str | Path],
    original_dir: str | Path,
    *,
    profile: Profile | None = None,
    allow_synthetic_descriptors: bool = True,
    allow_partial_modules: bool = False,
    allow_blocked_ui: bool = False,
    require_partial: bool = False,
) -> ExtensionPlan:
    provider = OriginalAssets(original_dir)
    loads: list[ModuleLoad] = []
    for path in mod_paths:
        load = load_module(path, provider, allow_synthetic_descriptor=allow_synthetic_descriptors)
        loads.append(load)
    invalid = [load for load in loads if load.status == "INVALID"]
    if invalid:
        raise ModuleContractError(
            "invalid Mod implementation(s): " + ", ".join(str(load.mod_id or load.path) for load in invalid),
            code="MODULE_INVALID",
            details={"modules": [{"path": load.path, "modId": load.mod_id, "error": load.error,
                                  "code": load.error_code} for load in invalid]},
        )
    if not loads:
        raise ModuleContractError("no Mod modules were discovered", code="NO_MODULES")
    if require_partial:
        partial = [load for load in loads if load.status == "PARTIAL"]
        if partial:
            raise ModuleContractError(
                "partial Mod implementation(s) are not allowed in this stage",
                code="MODULE_PARTIAL", details={"modules": [load.mod_id for load in partial]},
            )
    descriptors = [load.descriptor for load in loads if load.descriptor is not None]
    if not descriptors:
        raise ModuleContractError("no valid descriptors", code="NO_DESCRIPTORS")
    active_profile = profile or Profile(profile_id="r7-default", game_version="1.0.52")
    plan = platform_sdk.resolve_profile(descriptors, active_profile)
    by_id = {load.mod_id: load for load in loads}
    blocked_loads = [load for load in loads if load.status == "BLOCKED"]
    if blocked_loads and not allow_partial_modules:
        raise ModuleContractError(
            "Mod implementation(s) are blocked by unmergeable operations: "
            + ", ".join(str(load.mod_id) for load in blocked_loads),
            code="MODULE_BLOCKED",
            details={"modules": [{"modId": load.mod_id, "blockers": load.operation_blockers}
                                 for load in blocked_loads]},
        )
    active_loads = [by_id[mod_id] for mod_id in plan.order
                    if mod_id in by_id and by_id[mod_id].status != "BLOCKED"]
    if not active_loads:
        raise ModuleContractError("no mergeable Mod modules remain after blocking",
                                  code="NO_ACTIVE_MODULES")
    disabled = sorted(set(by_id) - {load.mod_id for load in active_loads})
    for load in loads:
        load.disabled = bool(load.mod_id in disabled)

    operations: list[AssetOperation] = []
    ui_entries: list[UIExtension] = []
    seen_ui: set[tuple[str, str]] = set()
    warnings: list[str] = []
    module_blockers = [{"code": "MODULE_BLOCKED", "mod": load.mod_id,
                        "blockers": load.operation_blockers} for load in blocked_loads]
    for load in active_loads:
        if load.registry is None:
            continue
        for operation in load.registry.asset_operations:
            operations.append(operation)
        for entry in [*load.registry.ui_extensions, *load.registry.inferred_ui_extensions()]:
            identity = (entry.kind, entry.weapon_id or entry.attachment_id or "")
            if identity in seen_ui:
                entry_mod = next((candidate.mod for candidate in ui_entries
                                  if (candidate.kind, candidate.weapon_id or candidate.attachment_id or "") == identity))
                if entry_mod != entry.mod:
                    raise ModuleContractError(
                        "UI registration conflict: %s owned by %s and %s" % (identity[1], entry_mod, entry.mod),
                        code="UI_REGISTRATION_CONFLICT",
                    )
                continue
            seen_ui.add(identity)
            ui_entries.append(entry)
        warnings.extend(load.warnings)

    probe = probe_ui(provider)
    ui_entries = _enrich_attachment_entries(ui_entries, provider, probe)
    ui_plan = plan_ui(ui_entries, probe, allow_blocked=allow_blocked_ui)
    if ui_plan["status"] == STATUS_BLOCKED and not allow_blocked_ui:
        raise UIAllocationError("UI plan blocked", code="UI_ALLOCATION_BLOCKED",
                                details={"blockers": ui_plan["blockers"]})
    for raw in ui_plan["dataOperations"]:
        operations.append(AssetOperation(
            mod=raw["mod"], asset=raw["asset"], op=raw["op"], row=raw.get("row"),
            field=raw.get("field"), value=raw.get("value"), source_sha256=provider.sha256(raw["asset"]),
            merge=raw.get("merge", "exclusive"), precondition=raw.get("precondition") or {},
            origin="ui-allocator", status=raw.get("status", STATUS_OFFLINE_PLAN),
            detail=raw.get("detail") or {},
        ))
    merged = merge_asset_operations(provider, operations)
    blockers = [*module_blockers, *(ui_plan.get("blockers") or [])]
    statuses = {
        STATUS_OFFLINE_PLAN: ("partial" if blockers else "pass"),
        STATUS_COOKED_STATIC_PASS: "not-run",
        STATUS_PUBLISHED_GAME_PASS: "not-run",
    }
    lock = build_lock(active_loads, plan, provider, merged, ui_plan,
                      statuses=statuses, blockers=blockers, warnings=sorted(set(warnings)))
    return ExtensionPlan(
        modules=loads,
        profile=plan,
        merged_assets=merged,
        ui_plan=ui_plan,
        lock=lock,
        warnings=sorted(set(warnings)),
        blockers=blockers,
        statuses=statuses,
    )


def write_plan_artifacts(plan: ExtensionPlan, output_dir: str | Path) -> dict[str, str]:
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    report = plan.report()
    for name, value in (
        ("merge-plan.json", report),
        ("merge-lock.json", plan.lock),
        ("ui-plan.json", plan.ui_plan),
    ):
        path = out / name
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        paths[name] = str(path)
    assets_dir = out / "merged"
    assets_dir.mkdir(exist_ok=True)
    for asset in plan.merged_assets:
        path = assets_dir / (asset.key + ".json")
        path.write_text(json.dumps(asset.json, ensure_ascii=False, indent=2), encoding="utf-8")
        paths[f"merged/{asset.key}.json"] = str(path)
    return paths


__all__ = [
    "ASSET_ALIASES",
    "ASSET_INDEX",
    "AssetBaselineError",
    "AssetMergeError",
    "AssetOperation",
    "AssetSpec",
    "ExtensionError",
    "ExtensionPlan",
    "LockVerifyError",
    "MergedAsset",
    "ModuleContractError",
    "ModuleLoad",
    "OriginalAssets",
    "PTRS_KIT_ENABLED",
    "RESERVED",
    "SDK_VERSION",
    "STATUS_BLOCKED",
    "STATUS_COOKED_STATIC_PASS",
    "STATUS_OFFLINE_PLAN",
    "STATUS_PUBLISHED_GAME_PASS",
    "UIAllocationError",
    "UIExtension",
    "build_extension_plan",
    "build_lock",
    "discover_mod_paths",
    "load_module",
    "merge_asset_operations",
    "plan_ui",
    "probe_ui",
    "verify_lock",
    "write_plan_artifacts",
]
