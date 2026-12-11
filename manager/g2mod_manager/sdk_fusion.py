"""DATA-ONLY fusion of a verified central stock Pak and trusted author-owned Paks.
Inputs are trusted internal manifests/Paks. This writer never launches the game,
activates a mod, executes Pak bytes, or probes malformed player-supplied payloads."""
from __future__ import annotations
import hashlib
import os
import re
import stat
from collections.abc import Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any, NoReturn
from . import groups
from .merge import sha256_file
from .owned_assets import combine_owned_pak_members, validate_owned_pak_members
VERSION, MOUNT = "V11", "../../../"
_RESERVED = {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
_RESERVED |= {"CON", "PRN", "AUX", "NUL"}
_UNSAFE, _SIDECARS = set('<>:"|?*'), (".tmp", ".part", ".bak", ".orig", ".rej",
                                   ".swp", ".lock", ".crdownload", ".sig", ".sha1",
                                   ".sha256", ".md5")
class FusionError(ValueError):
    """A fusion input failed a safety or consistency check."""
def _fail(message: str) -> NoReturn:
    raise FusionError(message)
def _is_reparse(path: Path) -> bool:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0)
        & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
def _safe_member(member: str) -> str:
    if (not isinstance(member, str) or not member or "\x00" in member or "\\" in member
            or PurePosixPath(member).as_posix() != member or member.startswith("/")):
        _fail(f"unsafe Pak member {member!r}")
    for part in member.split("/"):
        stem = part.split(".", 1)[0].rstrip(" .").upper()
        if (not part or part in (".", "..") or part.rstrip(" .") != part
                or stem in _RESERVED or any(ord(c) < 32 or c in _UNSAFE for c in part)):
            _fail(f"unsafe Pak member {member!r}")
    if member.lower().startswith("~$") or member.lower().endswith(_SIDECARS):
        _fail(f"sidecar/temporary Pak member {member!r}")
    return member
def _inspect(repak: Any, pak: Path) -> dict[str, str]:
    info = repak.info(pak)
    if info.version != VERSION or info.mount_point != MOUNT or info.encrypted:
        _fail(f"{pak}: Pak must be {VERSION}, mount {MOUNT!r}, unencrypted")
    names = repak.list(pak)
    hashes = repak.hash_list(pak)
    if len(names) != info.entries or len(names) != len(set(names)) or set(names) != set(hashes):
        _fail(f"{pak}: list/hash/info inventory mismatch")
    for member, digest in hashes.items():
        _safe_member(member)
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            _fail(f"{pak}: invalid digest for {member!r}")
    return {member: hashes[member] for member in names}
def _prepare_out_dir(out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    if (not out_dir.is_absolute() or out_dir == out_dir.parent
            or ".." in out_dir.parts or out_dir.exists() or out_dir.is_symlink()):
        _fail("out_dir must be a fresh absolute non-root path")
    if any(not p.is_dir() or _is_reparse(p) for p in (out_dir.parent, *out_dir.parent.parents)):
        _fail("out_dir parents must be existing non-reparse directories")
    os.mkdir(out_dir)
    return out_dir
def _stage_member(stage: Path, member: str, data: bytes, digest: str) -> None:
    if not isinstance(data, bytes):
        _fail(f"repak.get did not return bytes for {member!r}")
    target = stage.joinpath(*member.split("/"))
    root = os.path.realpath(stage)
    try:
        inside = os.path.commonpath([root, os.path.realpath(target)]) == root
    except ValueError:
        inside = False
    if not inside:
        _fail(f"write would escape out_dir: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if hashlib.sha256(data).hexdigest() != digest:
        _fail(f"extracted digest mismatch for {member!r}")
    try:
        with open(target, "xb") as handle:
            handle.write(data)
    except FileExistsError:
        _fail(f"refusing to overwrite staged member {member!r}")
def _validate_central(repak: Any, pak: Path, expected: Mapping[str, str],
                      stock: set[str]) -> dict[str, str]:
    hashes = _inspect(repak, pak)
    trusted = {str(member): str(digest) for member, digest in expected.items()}
    if set(hashes) != set(trusted):
        _fail("central Pak member set differs from trusted expected manifest")
    for member, digest in hashes.items():
        if digest.lower() != trusted[member].lower():
            _fail(f"central Pak digest differs from trusted manifest: {member!r}")
        if member not in stock:
            _fail(f"central member is not a known stock path: {member!r}")
        groups.validate_member_path(member)
    groups.build_groups(hashes)
    return hashes
def fuse_verified_paks(repak: Any, central_pak: Path, expected_central: Mapping[str, str],
                       author_paks: Mapping[str, Path], stock_members: Iterable[str],
                       out_dir: Path) -> dict[str, Any]:
    """Fuse verified central/author Paks into a fresh evidence-only Pak and receipt."""
    central_pak = Path(central_pak)
    stock = {str(member) for member in stock_members}
    if not central_pak.is_file():
        _fail("central Pak is not a file")
    central_hashes = _validate_central(repak, central_pak, expected_central, stock)
    owner_paths, seen = {}, {os.path.realpath(central_pak)}
    for owner, path in author_paks.items():
        path = Path(path)
        real = os.path.realpath(path)
        if not isinstance(owner, str) or not owner or not path.is_file() or real in seen:
            _fail(f"invalid or duplicate author Pak for owner {owner!r}")
        seen.add(real)
        owner_paths[owner] = path
    if not owner_paths:
        _fail("at least one trusted author Pak is required")
    owner_hashes = {
        owner: validate_owned_pak_members(owner, MOUNT, _inspect(repak, path))
        for owner, path in sorted(owner_paths.items())
    }
    combined = combine_owned_pak_members(owner_hashes, stock_members=stock)
    if {m.casefold() for m in combined} & {m.casefold() for m in central_hashes}:
        _fail("central and author Pak paths collide")
    out_dir = _prepare_out_dir(Path(out_dir))
    stage = out_dir / "_stage"
    stage.mkdir()
    expected_all, provenance = {}, {}
    def take(source: Path, member: str, digest: str, label: str) -> None:
        if member in expected_all:
            _fail(f"path collision while staging {member!r}")
        _stage_member(stage, member, repak.get(source, member), digest)
        expected_all[member] = digest.lower()
        provenance[member] = {"provenance": label, "source": str(source),
                              "sha256": digest.lower()}
    for member in sorted(central_hashes):
        take(central_pak, member, central_hashes[member], "central")
    for owner in sorted(owner_hashes):
        for member in sorted(owner_hashes[owner]):
            take(owner_paths[owner], member, owner_hashes[owner][member], owner)
    fused = out_dir / "fused.pak"
    if fused.exists() or fused.is_symlink():
        _fail("refusing to overwrite fused Pak")
    repak.pack(stage, fused, version=VERSION, compression="Zlib", mount_point=MOUNT)
    final_hashes = _inspect(repak, fused)
    if repak.info(fused).compression.lower() != "zlib":
        _fail("unexpected fused Pak compression")
    if set(final_hashes) != set(expected_all):
        _fail("fused Pak inventory differs from verified inventory")
    for member, digest in expected_all.items():
        if final_hashes[member].lower() != digest:
            _fail(f"fused Pak digest differs for {member!r}")
    return {"schema": "g2mod.sdk_fusion.receipt.v1", "task": "SDK-M1-CENTRAL-OWNED-PAK-FUSION",
            "evidence": "DATA_ONLY", "status": "PENDING", "runtime": "PENDING",
            "deployable": False, "activation": "NOT_PERFORMED",
            "central_pak": str(central_pak),
            "author_paks": {o: str(owner_paths[o]) for o in sorted(owner_paths)},
            "out_dir": str(out_dir), "fused_pak": str(fused),
            "fused_pak_sha256": sha256_file(fused),
            "version": VERSION, "mount_point": MOUNT, "unencrypted": True,
            "member_count": len(expected_all), "digests": expected_all,
            "members": {m: provenance[m] for m in sorted(provenance)},
            "owners": {o: sorted(owner_hashes[o]) for o in sorted(owner_hashes)}}
