"""Cooked asset-group indexing.

A group is the set of sidecar files sharing one stem:
``X.uasset``, ``X.uexp``, ``X.ubulk``, ``X.uptnl``.  Groups are atomic; this
module never mixes members from different source Paks.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath

SIDECAR_SUFFIXES = (".uasset", ".uexp", ".ubulk", ".uptnl")
CONTENT_PREFIX = "G2_depart/Content/"
_DRIVE = re.compile(r"^[A-Za-z]:")


class GroupError(ValueError):
    pass


@dataclass(frozen=True)
class AssetGroup:
    key: str
    members: tuple[tuple[str, str], ...]  # (path, sha256), sorted by path

    def content_hash(self) -> str:
        digest = hashlib.sha256()
        for path, sha in self.members:
            digest.update(path.encode("utf-8"))
            digest.update(b"\0")
            digest.update(sha.encode("ascii"))
            digest.update(b"\n")
        return digest.hexdigest()


def validate_member_path(path: str) -> PurePosixPath:
    if not path or path != path.strip():
        raise GroupError(f"invalid member path: {path!r}")
    if "\\" in path or "\0" in path:
        raise GroupError(f"invalid member path: {path!r}")
    if _DRIVE.match(path):
        raise GroupError(f"absolute/Drive path rejected: {path!r}")
    pure = PurePosixPath(path)
    if pure.is_absolute() or any(part in ("..", "") for part in pure.parts):
        raise GroupError(f"path traversal rejected: {path!r}")
    if not path.startswith(CONTENT_PREFIX):
        raise GroupError(f"outside cooked Content: {path!r}")
    if pure.suffix.lower() not in SIDECAR_SUFFIXES:
        raise GroupError(f"unsupported sidecar: {path!r}")
    return pure


def group_key(path: str) -> str:
    pure = validate_member_path(path)
    return pure.with_suffix("").as_posix()


def build_groups(hashes: dict[str, str]) -> dict[str, AssetGroup]:
    if not hashes:
        raise GroupError("pak contains no cooked Content members")
    buckets: dict[str, dict[str, str]] = {}
    casefold_keys: dict[str, str] = {}
    for path, sha in hashes.items():
        key = group_key(path)
        folded = key.casefold()
        if folded in casefold_keys and casefold_keys[folded] != key:
            raise GroupError(
                f"case-only ambiguous asset keys: {casefold_keys[folded]!r} vs {key!r}"
            )
        casefold_keys[folded] = key
        buckets.setdefault(key, {})[path] = sha
    groups: dict[str, AssetGroup] = {}
    for key, members in buckets.items():
        suffixes = {PurePosixPath(path).suffix.lower() for path in members}
        if ".uasset" in suffixes and ".uexp" not in suffixes:
            raise GroupError(f"incomplete asset group (uasset without uexp): {key}")
        if ".uasset" not in suffixes:
            raise GroupError(f"asset group has no .uasset head: {key}")
        groups[key] = AssetGroup(key, tuple(sorted(members.items())))
    return groups
