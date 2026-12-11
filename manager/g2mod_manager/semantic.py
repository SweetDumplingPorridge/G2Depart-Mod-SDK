"""Controlled three-way merge for the one verified cooked DataTable.

Scope is deliberately narrow:

* only ``Table_gun_data`` is parsed;
* every provider must carry a ``.uasset`` head byte-identical to the baseline;
* the row set, property order and property types must match the baseline;
* only an explicit allowlist of verified scalar fields may differ:
    row ``"1"`` -> ``shooting_mode_auto?`` (Mod C)
    row ``"8"`` -> damage / range / spread (Mod A/B camera winner)
* any other value/metadata change, any unsupported type, or any two providers
  changing the same row with different content is a hard error.

The merged ``.uexp`` is produced by UAssetGUI fromjson and then re-read with
tojson; only a verified roundtrip is accepted.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .merge import GroupRef, MergeError
from .pak import Repak
from .uassetgui import UAssetGui

TARGET_TABLE_GROUP = (
    "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"
)
TABLE_HEAD = TARGET_TABLE_GROUP + ".uasset"
TABLE_EXP = TARGET_TABLE_GROUP + ".uexp"

AUTO_FIELD = "shooting_mode_auto?_23_6C6313F744473A18F2C669A0F50F6DA6"
DAMAGE_FIELD = "gun_damage_9_BDAB6E634FF077C49F7977895B6ABE01"
RANGE_FIELD = "shooting_range_17_AF99360C4CD58C7DBCDF1E9B68B18D2E"
SPREAD_FIELD = "shooting_spread_13_1CC6CA1D44AF077407A81E98A8E572B0"

# Field -> property type tag.  Extending this scope requires new evidence.
VERIFIED_SCOPE: dict[str, dict[str, str]] = {
    "1": {AUTO_FIELD: "bool"},
    "8": {DAMAGE_FIELD: "float", RANGE_FIELD: "float", SPREAD_FIELD: "float"},
}

SCALAR_TYPE_TAGS = {
    "UAssetAPI.PropertyTypes.Objects.BoolPropertyData, UAssetAPI": "bool",
    "UAssetAPI.PropertyTypes.Objects.FloatPropertyData, UAssetAPI": "float",
    "UAssetAPI.PropertyTypes.Objects.IntPropertyData, UAssetAPI": "int",
}


class SemanticError(MergeError):
    pass


@dataclass(frozen=True)
class FieldChange:
    row: str
    field: str
    kind: str
    base_value: object
    value: object
    source: str

    def key(self) -> tuple[str, str]:
        return (self.row, self.field)

    def as_dict(self, origin_uexp_sha: str | None = None) -> dict:
        data = {
            "row": self.row,
            "field": self.field,
            "propertyType": self.kind,
            "baseValue": self.base_value,
            "value": self.value,
            "source": self.source,
        }
        if origin_uexp_sha is not None:
            data["originUexpSha256"] = origin_uexp_sha
        return data


@dataclass(frozen=True)
class ProviderInfo:
    label: str
    uasset_sha256: str
    uexp_sha256: str
    group_content_sha256: str
    changes: dict[str, dict[str, FieldChange]]


@dataclass
class TableMerge:
    group_key: str
    base_uasset_sha256: str
    base_uexp_sha256: str
    base_json_sha256: str
    merged_uasset: bytes
    merged_uexp: bytes
    fields: tuple[FieldChange, ...]
    providers: dict[str, ProviderInfo]
    readback: dict[str, dict[str, object]]
    conflicts: tuple[dict, ...] = field(default_factory=tuple)
    resolved_conflicts: tuple[dict, ...] = field(default_factory=tuple)
    passthrough_single_provider: bool = False

    def member_hashes(self) -> dict[str, str]:
        return {
            TABLE_HEAD: sha256_bytes(self.merged_uasset),
            TABLE_EXP: sha256_bytes(self.merged_uexp),
        }

    def as_report(self) -> dict:
        return {
            "assetGroup": self.group_key,
            "mode": "datatable-row-field-3way",
            "scope": {
                row: sorted(fields) for row, fields in sorted(VERIFIED_SCOPE.items())
            },
            "base": {
                "uassetSha256": self.base_uasset_sha256,
                "uexpSha256": self.base_uexp_sha256,
                "jsonSha256": self.base_json_sha256,
            },
            "merged": {
                "uassetSha256": sha256_bytes(self.merged_uasset),
                "uexpSha256": sha256_bytes(self.merged_uexp),
            },
            "providers": {
                label: {
                    "uassetSha256": info.uasset_sha256,
                    "uexpSha256": info.uexp_sha256,
                    "groupContentSha256": info.group_content_sha256,
                    "changes": [
                        change.as_dict(info.uexp_sha256)
                        for row in sorted(info.changes)
                        for change in info.changes[row].values()
                    ],
                }
                for label, info in sorted(self.providers.items())
            },
            "fields": [
                change.as_dict(
                    self.providers[change.source].uexp_sha256
                    if change.source in self.providers
                    else None
                )
                for change in self.fields
            ],
            "rowsTouched": sorted({change.row for change in self.fields}),
            "readback": self.readback,
            "verification": {
                "providerHeadsMatchBaseline": True,
                "structuralSignatureMatchesBase": True,
                "untouchedFieldsEqualBase": True,
                "uassetHeadUnchanged": hashlib.sha256(self.merged_uasset).hexdigest()
                == self.base_uasset_sha256,
                "readbackMatchesTarget": True,
                "rowLevelConflicts": list(self.conflicts),
                "resolvedRowConflicts": list(self.resolved_conflicts),
                "singleProviderPassthrough": self.passthrough_single_provider,
            },
        }


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_asset(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def rows_of(asset: dict) -> dict[str, dict]:
    exports = asset.get("Exports")
    if not isinstance(exports, list) or len(exports) != 1:
        raise SemanticError("expected exactly one DataTable export")
    table = exports[0].get("Table")
    if not isinstance(table, dict) or not isinstance(table.get("Data"), list):
        raise SemanticError("asset is not a cooked DataTable")
    rows: dict[str, dict] = {}
    for row in table["Data"]:
        name = row.get("Name")
        if not isinstance(name, str) or name in rows:
            raise SemanticError(f"duplicate/invalid row name: {name!r}")
        rows[name] = row
    return rows


def properties_of(row: dict) -> dict[str, dict]:
    props: dict[str, dict] = {}
    for prop in row.get("Value", []):
        name = prop.get("Name")
        if not isinstance(name, str) or name in props:
            raise SemanticError(f"duplicate/invalid property in row {row.get('Name')!r}")
        props[name] = prop
    return props


def structure_signature(asset: dict) -> list:
    signature = []
    for row_name, row in rows_of(asset).items():
        props = []
        for prop_name, prop in properties_of(row).items():
            props.append((
                prop_name,
                prop.get("$type"),
                prop.get("ArrayIndex", 0),
                prop.get("PropertyGuid"),
            ))
        signature.append((row_name, tuple(props)))
    return signature


def scalar_value(prop: dict) -> tuple[str, object]:
    kind = SCALAR_TYPE_TAGS.get(prop.get("$type"))
    if kind is None:
        raise SemanticError(f"property {prop.get('Name')!r} has unsupported type {prop.get('$type')!r}")
    if prop.get("ArrayIndex", 0) != 0:
        raise SemanticError(f"property {prop.get('Name')!r} is an array element")
    value = prop.get("Value")
    if kind == "bool":
        if not isinstance(value, bool):
            raise SemanticError(f"property {prop.get('Name')!r} is not a bool")
        return kind, value
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SemanticError(f"property {prop.get('Name')!r} is not an int")
        return kind, value
    if isinstance(value, str):
        if value in ("+0", "-0", "0"):
            return kind, 0.0
        raise SemanticError(f"property {prop.get('Name')!r} has unexpected float string {value!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SemanticError(f"property {prop.get('Name')!r} is not a float")
    return kind, float(value)


def same_value(kind: str, left: object, right: object) -> bool:
    if kind == "float":
        return abs(float(left) - float(right)) <= 1e-9
    return left == right


def _without_value(prop: dict) -> dict:
    clone = copy.deepcopy(prop)
    clone.pop("Value", None)
    return clone


def diff_provider(base_asset: dict, provider_asset: dict, label: str) -> dict[str, dict[str, FieldChange]]:
    if structure_signature(base_asset) != structure_signature(provider_asset):
        raise SemanticError(
            f"provider {label}: row/property structure differs from baseline; not separable"
        )
    base_rows = rows_of(base_asset)
    provider_rows = rows_of(provider_asset)
    changes: dict[str, dict[str, FieldChange]] = {}
    for row_name in base_rows:
        base_props = properties_of(base_rows[row_name])
        provider_props = properties_of(provider_rows[row_name])
        allowed = VERIFIED_SCOPE.get(row_name, {})
        for prop_name, base_prop in base_props.items():
            provider_prop = provider_props[prop_name]
            if prop_name not in allowed:
                if provider_prop != base_prop:
                    raise SemanticError(
                        f"provider {label}: unverified field {row_name}/{prop_name} changed; refusing"
                    )
                continue
            if _without_value(provider_prop) != _without_value(base_prop):
                raise SemanticError(
                    f"provider {label}: metadata of {row_name}/{prop_name} changed; refusing"
                )
            base_kind, base_value = scalar_value(base_prop)
            provider_kind, provider_value = scalar_value(provider_prop)
            if base_kind != provider_kind or base_kind != allowed[prop_name]:
                raise SemanticError(
                    f"provider {label}: type of {row_name}/{prop_name} is not the verified {allowed[prop_name]}"
                )
            if not same_value(base_kind, base_value, provider_value):
                changes.setdefault(row_name, {})[prop_name] = FieldChange(
                    row=row_name,
                    field=prop_name,
                    kind=base_kind,
                    base_value=base_value,
                    value=provider_value,
                    source=label,
                )
    return changes


def merge_changes(
    changes_by_label: dict[str, dict[str, dict[str, FieldChange]]],
    *,
    camera_owner: str | None = None,
    resolved: list[dict] | None = None,
) -> tuple[list[FieldChange], list[dict]]:
    row_sources: dict[str, list[str]] = {}
    for label, row_changes in changes_by_label.items():
        for row_name in row_changes:
            row_sources.setdefault(row_name, []).append(label)

    merged: list[FieldChange] = []
    conflicts: list[dict] = []
    for row_name in sorted(row_sources):
        labels = sorted(row_sources[row_name])
        if len(labels) == 1:
            merged.extend(changes_by_label[labels[0]][row_name].values())
            continue
        maps = {label: changes_by_label[label][row_name] for label in labels}
        canonical = {
            label: sorted(
                (field_name, change.kind, change.value)
                for field_name, change in fields.items()
            )
            for label, fields in maps.items()
        }
        first = canonical[labels[0]]
        if all(canonical[label] == first for label in labels[1:]):
            # Identical row changes from several mods: apply once.
            for change in maps[labels[0]].values():
                merged.append(change)
            continue
        # Only the known camera row may use the explicit A/B winner.
        # A conflict on the pistol row or any other row always blocks.
        if row_name == "8" and camera_owner in labels:
            # A camera loser must not still change another DataTable row.
            for losing_label in labels:
                if losing_label != camera_owner and any(
                    other_row != "8" for other_row in changes_by_label[losing_label]
                ):
                    raise SemanticError(
                        f"camera loser {losing_label} also changes other rows; cannot fully disable it"
                    )
            merged.extend(maps[camera_owner].values())
            if resolved is not None:
                resolved.append({
                    "row": row_name,
                    "winner": camera_owner,
                    "losers": [label for label in labels if label != camera_owner],
                    "providers": labels,
                    "reason": "explicit camera row winner; pistol row changes remain independent",
                })
            continue
        conflicts.append({
            "row": row_name,
            "providers": labels,
            "fields": {
                field_name: {
                    label: next(
                        (
                            change.value
                            for change in maps[label].values()
                            if change.field == field_name
                        ),
                        None,
                    )
                    for label in labels
                }
                for field_name in sorted({
                    change.field for fields in maps.values() for change in fields.values()
                })
            },
        })
    merged.sort(key=lambda change: (change.row, change.field))
    return merged, conflicts


def _resolve_base_assets(base_data_table: Path) -> tuple[Path, Path]:
    path = base_data_table.resolve()
    if path.is_dir():
        heads = sorted(path.glob("*.uasset"))
        if len(heads) != 1:
            raise SemanticError(
                f"--base-data-table directory must contain exactly one .uasset, found {len(heads)}"
            )
        uasset = heads[0]
    elif path.is_file() and path.suffix.lower() == ".uasset":
        uasset = path
    else:
        raise SemanticError(
            "--base-data-table must be the original Table_gun_data.uasset or a directory containing it"
        )
    uexp = uasset.with_suffix(".uexp")
    if not uexp.is_file():
        raise SemanticError(f"baseline .uexp missing next to {uasset}")
    return uasset, uexp


def _materialise_provider(
    repak: Repak,
    uassetgui: UAssetGui,
    ref: GroupRef,
    base_head_sha: str,
    work_dir: Path,
) -> tuple[Path, Path, dict]:
    if ref.group.key != TARGET_TABLE_GROUP:
        raise SemanticError(f"unexpected group for semantic merge: {ref.group.key!r}")
    member_paths = {path for path, _ in ref.group.members}
    if member_paths != {TABLE_HEAD, TABLE_EXP}:
        raise SemanticError(
            f"provider {ref.label}: table group members are not exactly .uasset/.uexp: {sorted(member_paths)}"
        )
    uasset_bytes = repak.get(ref.pak, TABLE_HEAD)
    uexp_bytes = repak.get(ref.pak, TABLE_EXP)
    if sha256_bytes(uasset_bytes) != base_head_sha:
        raise SemanticError(
            f"provider {ref.label}: .uasset head differs from baseline; same baseline is required"
        )
    provider_dir = work_dir / f"provider_{ref.label}"
    if provider_dir.exists():
        shutil.rmtree(provider_dir)
    provider_dir.mkdir(parents=True)
    uasset = provider_dir / "Table_gun_data.uasset"
    uexp = provider_dir / "Table_gun_data.uexp"
    uasset.write_bytes(uasset_bytes)
    uexp.write_bytes(uexp_bytes)
    return uasset, uexp, {"uasset": uasset_bytes, "uexp": uexp_bytes}


def merge_table_group(
    repak: Repak,
    uassetgui: UAssetGui,
    providers: list[GroupRef],
    base_data_table: Path,
    work_dir: Path,
    *,
    camera_owner: str | None = None,
) -> TableMerge:
    if not providers:
        raise SemanticError("semantic merge needs at least one table provider")
    base_uasset_path, base_uexp_path = _resolve_base_assets(base_data_table)
    base_uasset = base_uasset_path.read_bytes()
    base_uexp = base_uexp_path.read_bytes()
    base_head_sha = sha256_bytes(base_uasset)
    if base_head_sha != "49ebef313783d3ed82747aa3d15eda4a54c08bb6add7901a8ddbaa56447d69d5":
        raise SemanticError("unrecognized Table_gun_data.uasset baseline: only the verified v1.0.52 asset is supported")
    if sha256_bytes(base_uexp) != "2bec8ad4a5b9f1027386bd8f9682859bba18b313d53ca72919fcd3a5edc06508":
        raise SemanticError("unrecognized Table_gun_data.uexp baseline: version or file differs")

    work_dir.mkdir(parents=True, exist_ok=True)
    baseline_dir = work_dir / "baseline"
    if baseline_dir.exists():
        shutil.rmtree(baseline_dir)
    baseline_dir.mkdir(parents=True)
    baseline_uasset = baseline_dir / "Table_gun_data.uasset"
    baseline_uexp = baseline_dir / "Table_gun_data.uexp"
    baseline_uasset.write_bytes(base_uasset)
    baseline_uexp.write_bytes(base_uexp)
    baseline_json = baseline_dir / "Table_gun_data.json"
    uassetgui.to_json(baseline_uasset, baseline_json)
    base_asset = load_asset(baseline_json)
    base_signature = structure_signature(base_asset)

    provider_infos: dict[str, ProviderInfo] = {}
    changes_by_label: dict[str, dict[str, dict[str, FieldChange]]] = {}
    provider_jsons: dict[str, Path] = {}
    for ref in sorted(providers, key=lambda item: item.label):
        uasset, uexp, raw = _materialise_provider(repak, uassetgui, ref, base_head_sha, work_dir)
        provider_json = uasset.parent / "Table_gun_data.json"
        uassetgui.to_json(uasset, provider_json)
        provider_asset = load_asset(provider_json)
        if structure_signature(provider_asset) != base_signature:
            raise SemanticError(
                f"provider {ref.label}: structural signature differs from baseline; not separable"
            )
        provider_jsons[ref.label] = provider_json
        changes = diff_provider(base_asset, provider_asset, ref.label)
        changes_by_label[ref.label] = changes
        provider_infos[ref.label] = ProviderInfo(
            label=ref.label,
            uasset_sha256=sha256_bytes(raw["uasset"]),
            uexp_sha256=sha256_bytes(raw["uexp"]),
            group_content_sha256=ref.group.content_hash(),
            changes=changes,
        )

    resolved_conflicts: list[dict] = []
    merged_fields, conflicts = merge_changes(
        changes_by_label, camera_owner=camera_owner, resolved=resolved_conflicts
    )
    if conflicts:
        raise SemanticError(
            "row-level conflict; refusing semantic merge: "
            + json.dumps(conflicts, ensure_ascii=False, sort_keys=True)
        )
    if not merged_fields:
        merged_fields = []

    merged_asset = copy.deepcopy(base_asset)
    merged_rows = rows_of(merged_asset)
    for change in merged_fields:
        props = properties_of(merged_rows[change.row])
        prop = props[change.field]
        if change.kind == "float":
            prop["Value"] = float(change.value)
        elif change.kind == "int":
            prop["Value"] = int(change.value)
        else:
            prop["Value"] = bool(change.value)
    merged_json = work_dir / "merged" / "Table_gun_data.json"
    merged_json.parent.mkdir(parents=True, exist_ok=True)
    merged_json.write_text(json.dumps(merged_asset, ensure_ascii=False), encoding="utf-8")

    merged_dir = work_dir / "merged_asset"
    if merged_dir.exists():
        shutil.rmtree(merged_dir)
    merged_dir.mkdir(parents=True)
    merged_uasset_path = merged_dir / "Table_gun_data.uasset"
    merged_uexp_path = merged_dir / "Table_gun_data.uexp"
    merged_uasset_path.write_bytes(base_uasset)
    merged_uexp_path.write_bytes(base_uexp)
    uassetgui.from_json(merged_json, merged_uasset_path)

    if _sha256_file(merged_uasset_path) != base_head_sha:
        raise SemanticError("merged .uasset head changed; refusing")

    readback_json = merged_dir / "Table_gun_data.readback.json"
    uassetgui.to_json(merged_uasset_path, readback_json)
    readback_asset = load_asset(readback_json)
    if structure_signature(readback_asset) != base_signature:
        raise SemanticError("merged readback structure differs from baseline")
    _verify_readback(base_asset, readback_asset, merged_fields)

    passthrough = False
    if len(providers) == 1:
        only = providers[0]
        only_info = provider_infos[only.label]
        if only_info.uexp_sha256 == _sha256_file(merged_uexp_path):
            passthrough = True
        else:
            merged_uasset_path.write_bytes(
                repak.get(only.pak, TABLE_HEAD)
            )
            merged_uexp_path.write_bytes(
                repak.get(only.pak, TABLE_EXP)
            )
            passthrough = True

    readback_values: dict[str, dict[str, object]] = {}
    for change in merged_fields:
        readback_values.setdefault(change.row, {})[change.field] = _readback_value(
            readback_asset, change
        )

    return TableMerge(
        group_key=TARGET_TABLE_GROUP,
        base_uasset_sha256=base_head_sha,
        base_uexp_sha256=sha256_bytes(base_uexp),
        base_json_sha256=_sha256_file(baseline_json),
        merged_uasset=merged_uasset_path.read_bytes(),
        merged_uexp=merged_uexp_path.read_bytes(),
        fields=tuple(merged_fields),
        providers=provider_infos,
        readback=readback_values,
        conflicts=tuple(conflicts),
        resolved_conflicts=tuple(resolved_conflicts),
        passthrough_single_provider=passthrough,
    )


def _value_for(asset: dict, row_name: str, field_name: str) -> tuple[str, object]:
    prop = properties_of(rows_of(asset)[row_name])[field_name]
    return scalar_value(prop)


def _readback_value(asset: dict, change: FieldChange):
    kind, value = _value_for(asset, change.row, change.field)
    if kind != change.kind or not same_value(kind, value, change.value):
        raise SemanticError(
            f"readback mismatch at {change.row}/{change.field}: {value!r} != {change.value!r}"
        )
    return value


def _verify_readback(base_asset: dict, readback_asset: dict, fields: list[FieldChange]) -> None:
    expected = copy.deepcopy(readback_asset)
    expected_rows = rows_of(expected)
    base_rows = rows_of(base_asset)
    for change in fields:
        base_prop = properties_of(base_rows[change.row])[change.field]
        properties_of(expected_rows[change.row])[change.field]["Value"] = copy.deepcopy(
            base_prop.get("Value")
        )
    if expected != base_asset:
        raise SemanticError("merged readback changed fields outside the verified scope")


def property_value(asset: dict, row_name: str, field_name: str):
    return _value_for(asset, row_name, field_name)[1]


def provider_changes_summary(changes: dict[str, dict[str, FieldChange]]) -> list[dict]:
    return [
        change.as_dict()
        for row in sorted(changes)
        for change in changes[row].values()
    ]
