"""P0.1 orchestrator: P0 atomic groups plus the one verified semantic DataTable.

Ordinary asset groups keep the P0 rule: identical duplicates are de-duplicated,
otherwise an explicit owner is required.  ``Table_gun_data`` may additionally
enter a controlled three-way merge, but only when the caller explicitly asks
for it and supplies the original baseline asset.  Any row-level conflict,
unsupported change or structural drift is a hard error -- no silent winner.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import semantic
from .groups import AssetGroup
from .merge import (
    BuildResult,
    GroupRef,
    InputPak,
    MergeError,
    MergePlan,
    build,
    index_inputs,
)
from .pak import PakInfo, Repak
from .uassetgui import UAssetGui


@dataclass
class P01Result:
    output: Path
    pak_sha256: str
    content_sha256: str
    members: dict[str, str]
    info: PakInfo
    owners_path: Path
    report_path: Path
    semantic_merges: list[dict]
    conflicts: list[dict]
    build: BuildResult


def _conflict_record(key: str, refs: list[GroupRef], owner: str) -> dict:
    winner = next(ref for ref in refs if ref.label == owner)
    return {
        "assetGroup": key,
        "providers": [ref.label for ref in refs],
        "providerHashes": {ref.label: ref.group.content_hash() for ref in refs},
        "winner": owner,
        "losers": [ref.label for ref in refs if ref.label != owner],
        "members": [
            {
                "path": path,
                "sha256": sha,
                "differsFrom": sorted(
                    ref.label
                    for ref in refs
                    if dict(ref.group.members).get(path) not in (None, sha)
                ),
            }
            for path, sha in winner.group.members
        ],
    }


def _validate_single_table(
    repak: Repak,
    uassetgui: UAssetGui,
    ref: GroupRef,
    base_data_table: Path,
    work_dir: Path,
) -> dict:
    merged = semantic.merge_table_group(repak, uassetgui, [ref], base_data_table, work_dir)
    if dict(ref.group.members) != merged.member_hashes():
        raise MergeError(
            f"single-provider semantic validation changed bytes for {ref.label}; refusing"
        )
    report = merged.as_report()
    report["mode"] = "datatable-validation-only"
    return report


def _record_effective(record: dict, effective: dict[str, dict], key: str) -> None:
    for change in record.get("fields", []):
        effective.setdefault(key, {}).setdefault(change["row"], {})[change["field"]] = {
            "value": change["value"],
            "source": change["source"],
        }


def merge_paks(
    repak: Repak,
    uassetgui: UAssetGui,
    inputs: list[InputPak],
    out_dir: Path,
    *,
    owner: str | None = None,
    base_data_table: Path | None = None,
    semantic_merge: bool = False,
    base_paths: set[str] | None = None,
    profile_id: str = "p01",
) -> P01Result:
    indexes = index_inputs(repak, inputs)
    labels = [item.label for item in inputs]
    if owner is not None and owner not in indexes:
        raise MergeError(f"owner {owner!r} is not one of {sorted(indexes)}")

    keys = sorted({key for index in indexes.values() for key in index})
    winners: dict[str, GroupRef] = {}
    conflicts: list[dict] = []
    shared: list[dict] = []
    overrides: dict[str, dict[str, bytes]] = {}
    owner_items: dict[str, dict] = {}
    semantic_records: list[dict] = []
    resolved_camera_conflicts: list[dict] = []
    overlaps: list[dict] = []
    effective: dict[str, dict] = {}
    out_dir = out_dir.resolve()
    semantic_work = out_dir / "_semantic_work" / "table"

    for key in keys:
        refs = [
            GroupRef(label, next(item.path for item in inputs if item.label == label),
                     indexes[label][key])
            for label in labels
            if key in indexes[label]
        ]
        refs.sort(key=lambda ref: ref.label)

        if len(refs) == 1:
            ref = refs[0]
            if key == semantic.TARGET_TABLE_GROUP and semantic_merge:
                if base_data_table is None:
                    raise MergeError(
                        "semantic merge of Table_gun_data requires --base-data-table"
                    )
                record = _validate_single_table(
                    repak, uassetgui, ref, base_data_table, semantic_work / ref.label
                )
                semantic_records.append(record)
                _record_effective(record, effective, key)
                owner_items[key] = {
                    "assetGroup": key,
                    "winner": ref.label,
                    "providers": [ref.label],
                    "semanticMerge": "datatable-validation-only",
                    "overridesBaseGame": True,
                    "members": [
                        {"path": path, "sha256": sha} for path, sha in ref.group.members
                    ],
                }
            winners[key] = ref
            continue

        digests = sorted({ref.group.content_hash() for ref in refs})
        if len(digests) == 1:
            chosen = next((ref for ref in refs if ref.label == owner), refs[0])
            winners[key] = chosen
            shared.append(
                {
                    "assetGroup": key,
                    "providers": [ref.label for ref in refs],
                    "contentSha256": chosen.group.content_hash(),
                }
            )
            if key == semantic.TARGET_TABLE_GROUP and semantic_merge:
                if base_data_table is None:
                    raise MergeError(
                        "semantic validation of Table_gun_data requires --base-data-table"
                    )
                record = _validate_single_table(
                    repak, uassetgui, chosen, base_data_table, semantic_work / chosen.label
                )
                semantic_records.append(record)
                _record_effective(record, effective, key)
            continue

        if key == semantic.TARGET_TABLE_GROUP:
            if not semantic_merge:
                raise MergeError(
                    "overlapping Table_gun_data Paks require --semantic-merge and "
                    "--base-data-table; refusing to silently choose a winner"
                )
            if base_data_table is None:
                raise MergeError(
                    "semantic merge of Table_gun_data requires --base-data-table"
                )
            merged = semantic.merge_table_group(
                repak, uassetgui, refs, base_data_table, semantic_work,
                camera_owner=owner,
            )
            resolved_camera_conflicts.extend(
                {"assetGroup": key, **record} for record in merged.resolved_conflicts
            )
            merged_hashes = merged.member_hashes()
            synthetic_group = AssetGroup(key, tuple(sorted(merged_hashes.items())))
            # Report only providers that actually contribute effective fields.
            # A+B+C with owner A must report A+C, never A+B+C.
            effective_sources = sorted({change.source for change in merged.fields})
            synthetic_label = "+".join(effective_sources) or (owner or refs[0].label)
            winners[key] = GroupRef(synthetic_label, refs[0].pak, synthetic_group)
            overrides[key] = {
                semantic.TABLE_HEAD: merged.merged_uasset,
                semantic.TABLE_EXP: merged.merged_uexp,
            }
            owner_items[key] = {
                "assetGroup": key,
                "winner": synthetic_label,
                "providers": [ref.label for ref in refs],
                "semanticMerge": "datatable-row-field-3way",
                "overridesBaseGame": True,
                "members": [
                    {"path": path, "sha256": sha} for path, sha in synthetic_group.members
                ],
            }
            semantic_records.append(merged.as_report())
            overlaps.append(
                {
                    "assetGroup": key,
                    "providers": [ref.label for ref in refs],
                    "overlappingMembers": sorted(
                        set.intersection(*[
                            {path for path, _ in ref.group.members} for ref in refs
                        ])
                    ),
                    "providerMemberHashes": {
                        ref.label: dict(ref.group.members) for ref in refs
                    },
                    "note": (
                        "Pak-level file overlap is real: every provider ships the same "
                        "cooked Table_gun_data.uasset/.uexp paths. The semantic merge only "
                        "resolves the verified row/field scope; it does not make the assets disjoint."
                    ),
                }
            )
            for change in merged.fields:
                effective.setdefault(key, {}).setdefault(change.row, {})[change.field] = {
                    "value": change.value,
                    "source": change.source,
                }
            continue

        if owner is None:
            raise MergeError(
                f"conflict on {key!r} requires an explicit owner: "
                f"{[ref.label for ref in refs]}"
            )
        if owner not in [ref.label for ref in refs]:
            raise MergeError(
                f"conflict on {key!r} has no provider {owner!r}: "
                f"{[ref.label for ref in refs]}"
            )
        winners[key] = next(ref for ref in refs if ref.label == owner)
        conflicts.append(_conflict_record(key, refs, owner))

    # A/B losing camera provider must have no other asset group left enabled.
    # Otherwise profile-level disablement is required to guarantee no effect.
    for resolved in resolved_camera_conflicts:
        for loser in resolved["losers"]:
            extra = sorted(set(indexes[loser]) - {semantic.TARGET_TABLE_GROUP})
            if extra:
                raise MergeError(
                    f"camera loser {loser} also owns other groups {extra}; "
                    "disable that Mod entirely before building"
                )

    plan = MergePlan(tuple(inputs), owner or "semantic", indexes, winners, conflicts, shared)
    report_extra = {
        "mergeMode": "p01-controlled-semantic" if semantic_merge else "p0-atomic",
        "pakLevel": {
            "overlappingAssetGroups": [item["assetGroup"] for item in overlaps],
            "overlappingMembers": sorted({
                path for item in overlaps for path in item["overlappingMembers"]
            }),
            "details": overlaps,
            "note": (
                "Pak-level file overlap and semantic conflict are different results. "
                "A+C/B+C overlap at the cooked file level but have no row-level conflict "
                "inside the verified DataTable scope."
            ) if overlaps else "No overlapping asset groups were found.",
        },
        "semanticMerges": semantic_records,
        "semanticConflicts": [],
        "resolvedSemanticConflicts": resolved_camera_conflicts,
        "semanticStatus": (
            "camera-conflict-resolved-plus-independent-mods" if resolved_camera_conflicts
            else "separable-rows-merged" if any(
                item.get("mode") == "datatable-row-field-3way" for item in semantic_records
            ) else "no-semantic-conflict"
        ),
        "effective": effective,
    }
    result = build(
        repak,
        plan,
        out_dir,
        base_paths=base_paths,
        profile_id=profile_id,
        member_overrides=overrides,
        owner_items=owner_items,
        report_extra=report_extra,
    )

    packed = repak.hash_list(result.output)
    for key, members in overrides.items():
        for path, data in members.items():
            if packed.get(path) != semantic.sha256_bytes(data):
                raise MergeError(f"packed semantic member mismatch: {path}")
    for record in semantic_records:
        merged_info = record.get("merged")
        if merged_info:
            if packed.get(semantic.TABLE_HEAD) != merged_info["uassetSha256"]:
                raise MergeError("packed table .uasset does not match the semantic result")
            if packed.get(semantic.TABLE_EXP) != merged_info["uexpSha256"]:
                raise MergeError("packed table .uexp does not match the semantic result")

    return P01Result(
        output=result.output,
        pak_sha256=result.pak_sha256,
        content_sha256=result.content_sha256,
        members=result.members,
        info=result.info,
        owners_path=result.owners_path,
        report_path=result.report_path,
        semantic_merges=semantic_records,
        conflicts=result.conflicts,
        build=result,
    )
