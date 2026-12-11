"""Conflict detection, explicit-owner resolution and deterministic single-Pak merge."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .groups import AssetGroup, build_groups
from .pak import PakInfo, Repak


class MergeError(RuntimeError):
    pass


@dataclass(frozen=True)
class InputPak:
    label: str
    path: Path


@dataclass(frozen=True)
class GroupRef:
    label: str
    pak: Path
    group: AssetGroup


@dataclass
class MergePlan:
    inputs: tuple[InputPak, ...]
    owner: str
    indexes: dict[str, dict[str, AssetGroup]]
    winners: dict[str, GroupRef]
    conflicts: list[dict]
    shared: list[dict]

    def expected_members(self) -> dict[str, str]:
        expected: dict[str, str] = {}
        for key in sorted(self.winners):
            for path, sha in self.winners[key].group.members:
                expected[path] = sha
        return expected


@dataclass
class BuildResult:
    output: Path
    pak_sha256: str
    content_sha256: str
    members: dict[str, str]
    info: PakInfo
    owners_path: Path
    report_path: Path
    conflicts: list[dict] = field(default_factory=list)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def content_digest(members: dict[str, str]) -> str:
    digest = hashlib.sha256()
    for path in sorted(members):
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(members[path].encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def index_inputs(repak: Repak, inputs: list[InputPak]) -> dict[str, dict[str, AssetGroup]]:
    if len(inputs) < 1:
        raise MergeError("at least one input Pak is required")
    labels = [item.label for item in inputs]
    if any(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", label) is None for label in labels):
        raise MergeError("input labels must be safe ASCII identifiers (1-64 characters)")
    if len(set(labels)) != len(labels):
        raise MergeError(f"duplicate input labels: {labels}")
    indexes: dict[str, dict[str, AssetGroup]] = {}
    for item in inputs:
        if not item.path.is_file():
            raise MergeError(f"input Pak missing: {item.path}")
        hashes = repak.hash_list(item.path)
        indexes[item.label] = build_groups(hashes)
    return indexes


def plan_merge(
    repak: Repak,
    inputs: list[InputPak],
    owner: str,
) -> MergePlan:
    indexes = index_inputs(repak, inputs)
    if owner not in indexes:
        raise MergeError(f"owner {owner!r} is not one of {sorted(indexes)}")
    labels = [item.label for item in inputs]
    keys = sorted({key for index in indexes.values() for key in index})
    winners: dict[str, GroupRef] = {}
    conflicts: list[dict] = []
    shared: list[dict] = []
    for key in keys:
        refs = [
            GroupRef(label, next(i.path for i in inputs if i.label == label), indexes[label][key])
            for label in labels
            if key in indexes[label]
        ]
        refs.sort(key=lambda ref: ref.label)
        digests = sorted({ref.group.content_hash() for ref in refs})
        if len(refs) == 1:
            winners[key] = refs[0]
            continue
        if len(digests) == 1:
            # Identical bytes from several mods: de-duplicate, prefer owner.
            chosen = next((ref for ref in refs if ref.label == owner), refs[0])
            winners[key] = chosen
            shared.append(
                {
                    "assetGroup": key,
                    "providers": [ref.label for ref in refs],
                    "contentSha256": chosen.group.content_hash(),
                }
            )
            continue
        if owner not in [ref.label for ref in refs]:
            raise MergeError(
                f"conflict on {key!r} has no provider {owner!r}: {[ref.label for ref in refs]}"
            )
        winner = next(ref for ref in refs if ref.label == owner)
        losers = [ref.label for ref in refs if ref.label != owner]
        winners[key] = winner
        conflicts.append(
            {
                "assetGroup": key,
                "providers": [ref.label for ref in refs],
                "providerHashes": {ref.label: ref.group.content_hash() for ref in refs},
                "winner": owner,
                "losers": losers,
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
        )
    return MergePlan(tuple(inputs), owner, indexes, winners, conflicts, shared)


def _assert_safe_output_name(name: str) -> None:
    if name != "G2Mods_P.pak":
        raise MergeError(f"final Pak must be exactly G2Mods_P.pak, got {name!r}")
    if re.search(r"_\d+_P\.pak$", name, re.I):
        raise MergeError(f"numbered _n_P name is forbidden: {name!r}")


def build(
    repak: Repak,
    plan: MergePlan,
    out_dir: Path,
    *,
    base_paths: set[str] | None = None,
    profile_id: str = "default",
    member_overrides: dict[str, dict[str, bytes]] | None = None,
    owner_items: dict[str, dict] | None = None,
    report_extra: dict | None = None,
) -> BuildResult:
    out_dir = out_dir.resolve()
    overrides = {key: dict(members) for key, members in (member_overrides or {}).items()}
    for key in overrides:
        if key not in plan.winners:
            raise MergeError(f"override supplied for unknown asset group: {key!r}")
        expected_paths = {path for path, _ in plan.winners[key].group.members}
        if set(overrides[key]) != expected_paths:
            raise MergeError(
                f"override members for {key!r} do not match the planned group: "
                f"{sorted(overrides[key])} != {sorted(expected_paths)}"
            )
    expected = plan.expected_members()
    for key, members in overrides.items():
        for path, data in members.items():
            expected[path] = sha256_bytes(data)
    if not expected:
        raise MergeError("plan selects no members")

    staging = out_dir / "_staging"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    # Stage only winning members; verify each byte against the indexed hash.
    for key in sorted(plan.winners):
        if key in overrides:
            for path in sorted(overrides[key]):
                data = overrides[key][path]
                if sha256_bytes(data) != expected[path]:
                    raise MergeError(f"override hash mismatch: {path}")
                target = staging / PurePosixPath(path)
                if not target.resolve().is_relative_to(staging.resolve()):
                    raise MergeError(f"staging escape: {path!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            continue
        ref = plan.winners[key]
        for path, sha in ref.group.members:
            data = repak.get(ref.pak, path)
            if sha256_bytes(data) != sha:
                raise MergeError(f"source hash mismatch: {ref.label}:{path}")
            target = staging / PurePosixPath(path)
            if not target.resolve().is_relative_to(staging.resolve()):
                raise MergeError(f"staging escape: {path!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

    actual = {
        path.relative_to(staging).as_posix()
        for path in staging.rglob("*")
        if path.is_file()
    }
    if actual != set(expected):
        raise MergeError(
            f"staging mismatch: missing={sorted(set(expected) - actual)} "
            f"extra={sorted(actual - set(expected))}"
        )

    final = out_dir / "G2Mods_P.pak"
    _assert_safe_output_name(final.name)
    temporary = out_dir / "G2Mods_P.tmp.pak"
    repak.pack(staging, temporary)
    info = repak.info(temporary)
    if info.mount_point != "../../../":
        raise MergeError(f"mount point must be ../../../, got {info.mount_point!r}")
    if info.version != "V11":
        raise MergeError(f"pak version must be V11, got {info.version!r}")
    if info.compression.lower() != "zlib":
        raise MergeError(f"compression must be Zlib, got {info.compression!r}")
    if info.encrypted:
        raise MergeError("output Pak must not be encrypted")

    packed = repak.hash_list(temporary)
    if packed != expected:
        raise MergeError("packed member hashes do not match the plan")
    if info.entries != len(expected):
        raise MergeError(f"entry count {info.entries} != expected {len(expected)}")

    # A loser must never leak into the winning output.
    for conflict in plan.conflicts:
        for ref in plan.inputs:
            index = plan.indexes[ref.label]
            if conflict["assetGroup"] not in index:
                continue
            if ref.label == plan.owner:
                continue
            for path, sha in index[conflict["assetGroup"]].members:
                if packed.get(path) == sha and expected.get(path) != sha:
                    raise MergeError(f"loser residue detected: {ref.label}:{path}")

    os.replace(temporary, final)
    shutil.rmtree(staging, ignore_errors=True)

    members = repak.hash_list(final)
    pak_sha = sha256_file(final)
    content_sha = content_digest(members)

    owners_items: list[dict] = []
    for key in sorted(plan.winners):
        if owner_items and key in owner_items:
            item = dict(owner_items[key])
            item.setdefault("assetGroup", key)
            item.setdefault(
                "members",
                [{"path": path, "sha256": expected[path]}
                 for path, _ in plan.winners[key].group.members],
            )
            owners_items.append(item)
            continue
        owners_items.append(
            {
                "assetGroup": key,
                "winner": plan.winners[key].label,
                "overridesBaseGame": (
                    None
                    if base_paths is None
                    else any(path in base_paths for path, _ in plan.winners[key].group.members)
                ),
                "members": [
                    {"path": path, "sha256": sha}
                    for path, sha in plan.winners[key].group.members
                ],
            }
        )
    owners = {
        "ownersSchemaVersion": 1,
        "gameId": "g2depart",
        "profileId": profile_id,
        "owner": plan.owner,
        "items": owners_items,
    }
    owners_path = out_dir / "owners.json"
    owners_path.write_text(json.dumps(owners, indent=2, sort_keys=True), encoding="utf-8")

    report = {
        "reportSchemaVersion": 1,
        "profileId": profile_id,
        "owner": plan.owner,
        "inputs": [
            {
                "label": item.label,
                "path": str(item.path),
                "sha256": sha256_file(item.path),
                "groups": len(plan.indexes[item.label]),
            }
            for item in plan.inputs
        ],
        "conflicts": plan.conflicts,
        "sharedIdentical": plan.shared,
        "winners": {key: plan.winners[key].label for key in sorted(plan.winners)},
        "verification": {
            "mountPoint": info.mount_point,
            "version": info.version,
            "compression": info.compression,
            "entries": info.entries,
            "memberHashesMatch": True,
            "loserResidue": False,
        },
        "output": {
            "path": str(final),
            "pakSha256": pak_sha,
            "contentSha256": content_sha,
        },
    }
    if report_extra:
        overlapping = set(report) & set(report_extra)
        if overlapping:
            raise MergeError(f"report extras collide with reserved keys: {sorted(overlapping)}")
        report.update(report_extra)
    report_path = out_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    return BuildResult(final, pak_sha, content_sha, members, info, owners_path, report_path,
                       plan.conflicts)
