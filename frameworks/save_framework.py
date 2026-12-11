"""Offline SaveFramework v0.1 -- slot repository, backups and Mod metadata.

Hard boundaries:

* This module is **offline only**. It is not a game runtime adapter and it
  cannot read, save or load anything inside G2_depart.
* It never touches a real ``.sav`` file. A repository rooted at (or inside) a
  ``SaveGames`` / ``G2_depart\\Saved`` directory is refused at construction.
* Slot payloads are opaque bytes. Nothing here parses Unreal ``SaveGame`` data.
* The protected game slots (``GG_save_S_ACHI``, ``GG_save_S_NGBU_0`` and any
  ``*_BK_999`` backup) are rejected by name on every write path.

Evidence for these rules: ``docs/research-round1/国际版-运行时与存档证据.md``
§7.2, §8.1, §8.3 and §12.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import shutil
import struct
import time
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

FRAMEWORK_API = "g2saveframework/0.1"
SLOT_SCHEMA = "g2save-slot/1"
INDEX_SCHEMA = "g2save-index/1"
JOURNAL_SCHEMA = "g2save-journal/1"
LOCK_SCHEMA = "g2save-lock/1"
BACKUP_SCHEMA = "g2save-backup/1"
BUNDLE_SCHEMA = "g2save-bundle/1"
MAGIC = b"G2SAV\x00\x01"

MAX_HEADER_BYTES = 1 << 20
MAX_SLOT_BYTES = 64 << 20
MAX_BUNDLE_BYTES = 256 << 20
MIN_MANUAL_SLOTS = 100
TMP_PREFIX = ".tmp-"

PROTECTED_SLOT_NAMES = frozenset({"gg_save_s_achi", "gg_save_s_ngbu_0"})
PROTECTED_SLOT_PREFIX = "gg_save_"
PROTECTED_SLOT_SUFFIX = "_bk_999"

SLOT_ID_RE = re.compile(r"^(manual|auto)-(\d{3,})$")  # no Mod-imposed slot-count ceiling
TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MOD_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
MOD_GROUP_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
MOD_API_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,63}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$"
)

_O_BINARY = getattr(os, "O_BINARY", 0)
_WINDOWS_RESERVED = (
    {"con", "prn", "aux", "nul"}
    | {"com%d" % index for index in range(1, 10)}
    | {"lpt%d" % index for index in range(1, 10)}
)

BACKUP_README = """G2 offline save backup: {backup_id}

This directory was produced by frameworks/save_framework.py. It contains only
offline copies in the framework's own container format; it does not contain or
replace any game .sav file.

Rules enforced by the framework:
  * GG_save_S_ACHI, GG_save_S_NGBU_0 and any *_BK_999 slot are never written.
  * Restore requires an explicit confirmation and a pre-restore backup.
  * Every slot is verified by SHA256 before it is copied back.

Manual restore procedure:
  1. Close the game completely (the game rewrites BK_999 on exit).
  2. Verify manifest.json hashes if you copy files by hand.
  3. Never mix files from different backups.
"""


class SaveError(Exception):
    """Base class for every SaveFramework error."""


class PathSecurityError(SaveError, ValueError):
    """A path escaped the repository or targets the game's save directory."""


class SlotNameError(PathSecurityError):
    """A slot identifier is not one of the framework's own names."""


class ProtectedSlotError(SaveError):
    """The name belongs to a game slot the framework must never write."""


class ChecksumError(SaveError):
    """Content or metadata failed SHA256 verification."""


class ConcurrentWriterError(SaveError):
    """Another writer is active, a lock is unreadable, or the revision moved."""


class SlotError(SaveError):
    """Slot missing, out of range, or otherwise unusable."""


class ManifestError(SaveError):
    """index.json / backup manifest is present but cannot be trusted."""


class BundleError(SaveError):
    """Export bundle is malformed or has an unsupported schema."""


class ModProfileError(SaveError, ValueError):
    """A Mod profile violates the metadata contract."""


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def canonical_json(value: Any, *, indent: int | None = None) -> str:
    if indent is None:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(value, sort_keys=True, ensure_ascii=False, indent=indent)


def parse_version(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise ModProfileError("version must be a string: %r" % (value,))
    match = SEMVER_RE.fullmatch(value.strip())
    if match is None:
        raise ModProfileError("invalid SemVer: %r" % (value,))
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def _fsync_dir(path: Path) -> None:
    """fsync a directory after a rename (POSIX only; Windows has no equivalent)."""
    if os.name != "posix":
        return
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_write(
    path: Path,
    data: bytes,
    *,
    temp_name: str | None = None,
    on_before_replace: Callable[[], None] | None = None,
    on_after_replace: Callable[[], None] | None = None,
) -> None:
    """Write ``data`` to ``path`` through temp + flush + fsync + atomic replace."""
    path = Path(path)
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    temp = parent / (temp_name or (TMP_PREFIX + uuid.uuid4().hex))
    descriptor = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o600)
    try:
        handle = os.fdopen(descriptor, "wb")
    except BaseException:
        os.close(descriptor)
        raise
    try:
        with handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if on_before_replace is not None:
            on_before_replace()
        os.replace(str(temp), str(path))
    except BaseException:
        try:
            if temp.exists():
                temp.unlink()
        except OSError:
            pass
        raise
    _fsync_dir(parent)
    if on_after_replace is not None:
        on_after_replace()


def _assert_not_game_location(path: Path) -> None:
    """Refuse a repository/export location inside the game's save tree."""
    parts = [part.lower() for part in Path(os.path.abspath(str(path))).parts]
    if "savegames" in parts:
        raise PathSecurityError(
            "refusing to use a SaveGames directory; this framework only writes its own repository"
        )
    if "g2_depart" in parts and "saved" in parts:
        raise PathSecurityError("refusing to write inside G2_depart/Saved")


def is_protected_slot_name(name: str) -> bool:
    if not isinstance(name, str):
        return False
    lowered = name.strip().lower()
    if lowered in PROTECTED_SLOT_NAMES or lowered.startswith(PROTECTED_SLOT_PREFIX):
        return True
    return lowered.endswith(PROTECTED_SLOT_SUFFIX)


def validate_slot_name(name: str) -> str:
    """Return ``name`` if it is a safe framework slot id, else raise."""
    if not isinstance(name, str):
        raise SlotNameError("slot id must be a string")
    if not name or name != name.strip():
        raise SlotNameError("slot id is empty or has surrounding whitespace")
    if any(char in name for char in ("/", "\\", ":", "\x00")) or ".." in name:
        raise SlotNameError("slot id contains a path separator or traversal: %r" % (name,))
    if name.startswith(".") or name.endswith("."):
        raise SlotNameError("slot id must not start or end with a dot: %r" % (name,))
    if not name.isascii():
        raise SlotNameError("slot id must be ASCII: %r" % (name,))
    if is_protected_slot_name(name):
        raise ProtectedSlotError("protected game slot is never written: %r" % (name,))
    if name.split(".")[0].lower() in _WINDOWS_RESERVED:
        raise SlotNameError("slot id is a reserved Windows device name: %r" % (name,))
    if SLOT_ID_RE.fullmatch(name) is None:
        raise SlotNameError("unsupported slot id: %r" % (name,))
    return name


def safe_child(root: Path, filename: str) -> Path:
    """Build a plain child file path and prove it stays under ``root``.

    ``filename`` is a repository-internal file name (``manual-001.g2sav``); the
    slot id itself is validated separately by :func:`validate_slot_name`.
    """
    if not isinstance(filename, str) or not filename or filename != filename.strip():
        raise SlotNameError("unsafe file name: %r" % (filename,))
    if any(char in filename for char in ("/", "\\", ":", "\x00")) or ".." in filename:
        raise PathSecurityError("file name contains a path separator or traversal")
    if filename.startswith(".") or not filename.isascii():
        raise PathSecurityError("file name is not a plain ASCII name")
    candidate = Path(root) / filename
    root_abs = os.path.normcase(os.path.abspath(str(root)))
    candidate_abs = os.path.normcase(os.path.abspath(str(candidate)))
    try:
        common = os.path.commonpath([root_abs, candidate_abs])
    except ValueError as exc:  # different drives
        raise PathSecurityError("slot path escapes the repository") from exc
    if common != root_abs:
        raise PathSecurityError("slot path escapes the repository")
    return candidate


def _validate_tag(value: str, what: str = "tag") -> str:
    if not isinstance(value, str) or TAG_RE.fullmatch(value) is None or ".." in value:
        raise SlotNameError("invalid %s: %r" % (what, value))
    return value


def _slot_id(kind: str, seq: int) -> str:
    if kind == "manual":
        return "manual-%03d" % seq
    if kind == "autosave":
        return "auto-%04d" % seq
    raise SlotError("unknown slot kind: %r" % (kind,))


def _split_slot_id(value: str) -> tuple[str, int]:
    match = SLOT_ID_RE.fullmatch(value or "")
    if match is None:
        raise SlotNameError("unsupported slot id: %r" % (value,))
    return ("manual" if match.group(1) == "manual" else "autosave"), int(match.group(2))


def _process_alive(pid: Any) -> bool:
    """Best-effort liveness check. Unknown/unreadable states count as alive."""
    if not isinstance(pid, int) or isinstance(pid, bool):
        return True
    if pid == os.getpid():
        return True
    if os.name != "posix":
        # os.kill(pid, 0) would call TerminateProcess on Windows; stay fail-closed.
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


# --------------------------------------------------------------------------- #
# slot container
# --------------------------------------------------------------------------- #


def _empty_mods_snapshot() -> dict[str, Any]:
    return {
        "frameworkApi": FRAMEWORK_API,
        "profileId": None,
        "gameVersion": None,
        "fingerprint": None,
        "order": [],
        "mods": [],
        "winners": {},
        "excluded": [],
    }


def slot_header(
    slot_id: str,
    kind: str,
    seq: int,
    payload: bytes,
    *,
    created_at: float,
    mods: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema": SLOT_SCHEMA,
        "frameworkApi": FRAMEWORK_API,
        "slotId": slot_id,
        "kind": kind,
        "seq": seq,
        "createdAt": created_at,
        "payloadSize": len(payload),
        "payloadSha256": sha256_bytes(payload),
        "mods": dict(mods) if mods is not None else _empty_mods_snapshot(),
    }


def encode_slot(header: Mapping[str, Any], payload: bytes) -> bytes:
    header_bytes = canonical_json(dict(header)).encode("utf-8")
    if len(header_bytes) > MAX_HEADER_BYTES:
        raise SlotError("slot header is too large")
    return MAGIC + struct.pack("<I", len(header_bytes)) + header_bytes + payload


def decode_slot(data: bytes) -> tuple[dict[str, Any], bytes]:
    if not isinstance(data, (bytes, bytearray)):
        raise SlotError("slot content must be bytes")
    data = bytes(data)
    prefix = len(MAGIC) + 4
    if len(data) < prefix or not data.startswith(MAGIC):
        raise SlotError("slot file has a bad magic prefix")
    (header_size,) = struct.unpack("<I", data[len(MAGIC) : prefix])
    if header_size > MAX_HEADER_BYTES:
        raise SlotError("slot header length is unsafe")
    end = prefix + header_size
    if len(data) < end:
        raise SlotError("slot file is truncated")
    try:
        header = json.loads(data[prefix:end].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise SlotError("slot header is not valid JSON") from exc
    if not isinstance(header, dict) or header.get("schema") != SLOT_SCHEMA:
        raise SlotError("unsupported slot schema")
    payload = data[end:]
    if header.get("payloadSize") != len(payload):
        raise ChecksumError("payload size does not match the header")
    if header.get("payloadSha256") != sha256_bytes(payload):
        raise ChecksumError("payload checksum does not match the header")
    return header, payload


# --------------------------------------------------------------------------- #
# Mod metadata
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ModRecord:
    name: str
    version: str
    sha256: str
    enabled: bool = True
    group: str | None = None
    api_version: str = "g2mod-sdk/0.1"


@dataclass(frozen=True)
class ModEntry:
    name: str
    version: str
    sha256: str
    api_version: str
    group: str | None
    winner: bool


@dataclass(frozen=True)
class EffectiveMods:
    framework_api: str
    game_version: str | None
    profile_id: str
    entries: tuple[ModEntry, ...]
    excluded: tuple[dict[str, str], ...]
    winners: tuple[tuple[str, str], ...]
    fingerprint: str

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "frameworkApi": self.framework_api,
            "gameVersion": self.game_version,
            "profileId": self.profile_id,
            "fingerprint": self.fingerprint,
            "order": [entry.name for entry in self.entries],
            "mods": [
                {
                    "name": entry.name,
                    "version": entry.version,
                    "sha256": entry.sha256,
                    "apiVersion": entry.api_version,
                    "group": entry.group,
                    "winner": entry.winner,
                }
                for entry in self.entries
            ],
            "winners": dict(self.winners),
            "excluded": [dict(item) for item in self.excluded],
        }


class ModProfile:
    """Deterministic offline Mod set: order, exclusive winners and hashes."""

    def __init__(
        self,
        *,
        framework_api: str = FRAMEWORK_API,
        game_version: str | None = None,
        profile_id: str = "default",
    ) -> None:
        if not isinstance(framework_api, str) or not framework_api:
            raise ModProfileError("framework_api must be a non-empty string")
        if MOD_API_RE.fullmatch(profile_id) is None:
            raise ModProfileError("invalid profile id: %r" % (profile_id,))
        self.framework_api = framework_api
        self.game_version = game_version
        self.profile_id = profile_id
        self._mods: dict[str, ModRecord] = {}
        self._order: list[str] = []
        self._winners: dict[str, str] = {}

    @property
    def mods(self) -> dict[str, ModRecord]:
        return dict(self._mods)

    @property
    def order(self) -> tuple[str, ...]:
        return tuple(self._order)

    def add(self, mod: ModRecord) -> None:
        if not isinstance(mod.name, str) or MOD_NAME_RE.fullmatch(mod.name) is None:
            raise ModProfileError("invalid Mod name: %r" % (mod.name,))
        parse_version(mod.version)
        digest = mod.sha256.lower() if isinstance(mod.sha256, str) else ""
        if SHA256_RE.fullmatch(digest) is None:
            raise ModProfileError("Mod %s needs a 64 hex char sha256" % mod.name)
        if not isinstance(mod.api_version, str) or MOD_API_RE.fullmatch(mod.api_version) is None:
            raise ModProfileError("invalid api version for %s" % mod.name)
        if mod.group is not None and MOD_GROUP_RE.fullmatch(mod.group) is None:
            raise ModProfileError("invalid group %r" % (mod.group,))
        if mod.name in self._mods:
            raise ModProfileError("duplicate Mod name: %s" % mod.name)
        self._mods[mod.name] = ModRecord(
            name=mod.name,
            version=mod.version.strip(),
            sha256=digest,
            enabled=bool(mod.enabled),
            group=mod.group,
            api_version=mod.api_version,
        )
        self._order.append(mod.name)

    def set_order(self, names: list[str] | tuple[str, ...]) -> None:
        if sorted(names) != sorted(self._mods):
            raise ModProfileError("load order must list every registered Mod exactly once")
        if len(set(names)) != len(names):
            raise ModProfileError("load order contains duplicates")
        self._order = list(names)

    def set_winner(self, group: str, name: str) -> None:
        if MOD_GROUP_RE.fullmatch(group or "") is None:
            raise ModProfileError("invalid group: %r" % (group,))
        if name not in self._mods:
            raise ModProfileError("winner is not a registered Mod: %s" % name)
        if self._mods[name].group != group:
            raise ModProfileError("Mod %s does not belong to group %s" % (name, group))
        if not self._mods[name].enabled:
            raise ModProfileError("winner must be enabled: %s" % name)
        self._winners[group] = name

    def effective(self) -> EffectiveMods:
        members: dict[str, list[str]] = {}
        for name in sorted(self._mods):
            group = self._mods[name].group
            if group is not None:
                members.setdefault(group, []).append(name)

        losers: dict[str, str] = {}
        resolved_winners: dict[str, str] = {}
        for group in sorted(members):
            active = [name for name in members[group] if self._mods[name].enabled]
            if not active:
                continue
            winner = self._winners.get(group)
            if winner is not None and winner not in active:
                raise ModProfileError("winner %s of group %s is not enabled" % (winner, group))
            if len(active) > 1:
                if winner is None:
                    raise ModProfileError(
                        "exclusive group %s needs an explicit winner: %s" % (group, sorted(active))
                    )
                for name in active:
                    if name != winner:
                        losers[name] = "exclusive-group-loser:%s" % group
            resolved_winners[group] = winner if winner is not None else active[0]

        entries: list[ModEntry] = []
        for name in self._order:
            record = self._mods[name]
            if not record.enabled or name in losers:
                continue
            entries.append(
                ModEntry(
                    name=record.name,
                    version=record.version,
                    sha256=record.sha256,
                    api_version=record.api_version,
                    group=record.group,
                    winner=record.group is not None
                    and resolved_winners.get(record.group) == record.name,
                )
            )

        excluded: list[dict[str, str]] = []
        for name in sorted(self._mods):
            record = self._mods[name]
            if name in losers:
                excluded.append({"name": name, "reason": losers[name]})
            elif not record.enabled:
                excluded.append({"name": name, "reason": "disabled"})

        canonical = {
            "frameworkApi": self.framework_api,
            "gameVersion": self.game_version,
            "order": [entry.name for entry in entries],
            "mods": [
                {
                    "name": entry.name,
                    "version": entry.version,
                    "sha256": entry.sha256,
                    "apiVersion": entry.api_version,
                    "group": entry.group,
                }
                for entry in entries
            ],
            "winners": {group: resolved_winners[group] for group in sorted(resolved_winners)},
        }
        fingerprint = sha256_bytes(canonical_json(canonical).encode("utf-8"))
        return EffectiveMods(
            framework_api=self.framework_api,
            game_version=self.game_version,
            profile_id=self.profile_id,
            entries=tuple(entries),
            excluded=tuple(excluded),
            winners=tuple(sorted(resolved_winners.items())),
            fingerprint=fingerprint,
        )


def _as_snapshot(value: EffectiveMods | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(value, EffectiveMods):
        return value.to_snapshot()
    if isinstance(value, Mapping):
        snapshot = dict(value)
        if not isinstance(snapshot.get("mods"), list) or not isinstance(
            snapshot.get("order"), list
        ):
            raise ModProfileError("Mod snapshot needs 'mods' and 'order' lists")
        for entry in snapshot["mods"]:
            if not isinstance(entry, dict) or not all(
                isinstance(entry.get(key), str) for key in ("name", "version", "sha256")
            ):
                raise ModProfileError("Mod snapshot has a malformed Mod entry")
        snapshot.setdefault("frameworkApi", FRAMEWORK_API)
        snapshot.setdefault("gameVersion", None)
        snapshot.setdefault("profileId", None)
        snapshot.setdefault("fingerprint", None)
        snapshot.setdefault("winners", {})
        snapshot.setdefault("excluded", [])
        return snapshot
    raise TypeError("expected EffectiveMods or a snapshot mapping")


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    mod: str | None
    detail: str


@dataclass(frozen=True)
class MismatchReport:
    verdict: str
    findings: tuple[Finding, ...]
    saved_fingerprint: str | None
    current_fingerprint: str | None

    @property
    def can_load(self) -> bool:
        return self.verdict != "incompatible"

    @property
    def blocking(self) -> tuple[Finding, ...]:
        return tuple(item for item in self.findings if item.severity == "blocking")

    def as_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "canLoad": self.can_load,
            "savedFingerprint": self.saved_fingerprint,
            "currentFingerprint": self.current_fingerprint,
            "findings": [
                {
                    "code": item.code,
                    "severity": item.severity,
                    "mod": item.mod,
                    "detail": item.detail,
                }
                for item in self.findings
            ],
            "blockingCodes": [item.code for item in self.blocking],
        }


_SEVERITY_RANK = {"blocking": 0, "warning": 1, "info": 2}


def classify_mismatch(
    saved: EffectiveMods | Mapping[str, Any],
    current: EffectiveMods | Mapping[str, Any],
) -> MismatchReport:
    """Factorio-like comparison between a slot's Mod snapshot and a live profile."""
    saved_snapshot = _as_snapshot(saved)
    current_snapshot = _as_snapshot(current)

    saved_fp = saved_snapshot.get("fingerprint")
    current_fp = current_snapshot.get("fingerprint")
    if saved_fp is not None and saved_fp == current_fp:
        return MismatchReport("identical", (), saved_fp, current_fp)

    findings: list[Finding] = []

    if saved_snapshot.get("frameworkApi") != current_snapshot.get("frameworkApi"):
        findings.append(
            Finding(
                "framework-api-mismatch",
                "blocking",
                None,
                "save used %s, profile uses %s"
                % (saved_snapshot.get("frameworkApi"), current_snapshot.get("frameworkApi")),
            )
        )

    saved_mods = {item["name"]: item for item in saved_snapshot.get("mods", [])}
    current_mods = {item["name"]: item for item in current_snapshot.get("mods", [])}

    for name in sorted(set(saved_mods) - set(current_mods)):
        findings.append(
            Finding("missing-mod", "blocking", name, "required by the save, absent from the profile")
        )
    for name in sorted(set(current_mods) - set(saved_mods)):
        findings.append(
            Finding("extra-mod", "warning", name, "added by the profile, absent from the save")
        )

    for name in sorted(set(saved_mods) & set(current_mods)):
        before = saved_mods[name]
        after = current_mods[name]
        before_version = parse_version(before["version"])
        after_version = parse_version(after["version"])
        if before_version[0] != after_version[0]:
            findings.append(
                Finding(
                    "version-major-mismatch",
                    "blocking",
                    name,
                    "%s -> %s (major change)" % (before["version"], after["version"]),
                )
            )
        elif before_version[1] != after_version[1]:
            findings.append(
                Finding(
                    "version-minor-mismatch",
                    "warning",
                    name,
                    "%s -> %s (minor change)" % (before["version"], after["version"]),
                )
            )
        elif before_version[2] != after_version[2]:
            findings.append(
                Finding(
                    "version-patch-mismatch",
                    "info",
                    name,
                    "%s -> %s (patch change)" % (before["version"], after["version"]),
                )
            )
        if before["version"] == after["version"] and before.get("sha256") != after.get("sha256"):
            findings.append(
                Finding(
                    "hash-mismatch",
                    "warning",
                    name,
                    "same version, different content hash",
                )
            )
        if before.get("apiVersion") != after.get("apiVersion"):
            findings.append(
                Finding(
                    "mod-api-mismatch",
                    "blocking",
                    name,
                    "%s -> %s" % (before.get("apiVersion"), after.get("apiVersion")),
                )
            )

    common = set(saved_mods) & set(current_mods)
    saved_order = [item["name"] for item in saved_snapshot.get("mods", []) if item["name"] in common]
    current_order = [
        item["name"] for item in current_snapshot.get("mods", []) if item["name"] in common
    ]
    if saved_order != current_order:
        findings.append(
            Finding(
                "load-order-mismatch",
                "warning",
                None,
                "saved order %s, current order %s" % (saved_order, current_order),
            )
        )

    if saved_snapshot.get("gameVersion") != current_snapshot.get("gameVersion"):
        findings.append(
            Finding(
                "game-version-mismatch",
                "warning",
                None,
                "save %s, profile %s"
                % (saved_snapshot.get("gameVersion"), current_snapshot.get("gameVersion")),
            )
        )

    findings.sort(key=lambda item: (_SEVERITY_RANK[item.severity], item.code, item.mod or ""))
    if any(item.severity == "blocking" for item in findings):
        verdict = "incompatible"
    elif any(item.severity == "warning" for item in findings):
        verdict = "compatible-with-warnings"
    elif findings:
        verdict = "compatible"
    else:
        verdict = "identical"
    return MismatchReport(verdict, tuple(findings), saved_fp, current_fp)


def _mods_snapshot(mods: EffectiveMods | Mapping[str, Any] | None) -> dict[str, Any]:
    if mods is None:
        return _empty_mods_snapshot()
    snapshot = _as_snapshot(mods)
    if not isinstance(snapshot.get("winners"), dict) or not isinstance(
        snapshot.get("excluded"), list
    ):
        raise ModProfileError("Mod snapshot has malformed winners/excluded")
    return snapshot


# --------------------------------------------------------------------------- #
# records
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class SlotRecord:
    slot_id: str
    kind: str
    seq: int
    file: str
    size: int
    sha256: str
    payload_sha256: str
    payload_size: int
    created_at: float
    mods_fingerprint: str | None
    mod_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "slotId": self.slot_id,
            "kind": self.kind,
            "seq": self.seq,
            "file": self.file,
            "size": self.size,
            "sha256": self.sha256,
            "payloadSha256": self.payload_sha256,
            "payloadSize": self.payload_size,
            "createdAt": self.created_at,
            "modsFingerprint": self.mods_fingerprint,
            "modCount": self.mod_count,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SlotRecord":
        return cls(
            slot_id=data["slotId"],
            kind=data["kind"],
            seq=data["seq"],
            file=data["file"],
            size=data["size"],
            sha256=data["sha256"],
            payload_sha256=data["payloadSha256"],
            payload_size=data["payloadSize"],
            created_at=data["createdAt"],
            mods_fingerprint=data.get("modsFingerprint"),
            mod_count=data.get("modCount", 0),
        )


@dataclass(frozen=True)
class SaveEntry:
    payload: bytes
    header: dict[str, Any]
    record: SlotRecord

    @property
    def mods(self) -> dict[str, Any]:
        return self.header.get("mods", {})


@dataclass(frozen=True)
class BackupRecord:
    backup_id: str
    path: Path
    created_at: float
    slot_ids: tuple[str, ...]
    manifest: dict[str, Any]


# --------------------------------------------------------------------------- #
# repository
# --------------------------------------------------------------------------- #


class SaveRepository:
    """Offline slot repository with atomic writes, backups and recovery."""

    def __init__(
        self,
        root: str | Path,
        *,
        manual_capacity: int | None = None,
        clock: Callable[[], float] | None = None,
        stale_lock_seconds: float = 300.0,
    ) -> None:
        self.root = Path(root)
        _assert_not_game_location(self.root)
        if manual_capacity is not None and (not isinstance(manual_capacity, int) or isinstance(manual_capacity, bool)):
            raise ValueError("manual_capacity must be an integer")
        if manual_capacity is not None and manual_capacity < MIN_MANUAL_SLOTS:
            raise ValueError("manual_capacity must be at least %d" % MIN_MANUAL_SLOTS)
        if stale_lock_seconds <= 0:
            raise ValueError("stale_lock_seconds must be positive")

        self.manual_capacity = manual_capacity
        self.stale_lock_seconds = float(stale_lock_seconds)
        self._clock = clock or time.time
        self.fault_hook: Callable[[str, Path], None] | None = None

        self.slots_dir = self.root / "slots"
        self.backups_dir = self.root / "backups"
        self.journal_dir = self.root / "journal"
        self.trash_dir = self.root / "trash"
        self.quarantine_dir = self.root / "quarantine"
        self.index_path = self.root / "index.json"
        self.lock_path = self.root / "writer.lock"

    # -- layout / clock ---------------------------------------------------- #

    def _now(self) -> float:
        return float(self._clock())

    def _ensure_layout(self) -> None:
        for path in (
            self.root,
            self.slots_dir,
            self.backups_dir,
            self.journal_dir,
            self.trash_dir,
            self.quarantine_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def _fire(self, stage: str, path: Path) -> None:
        hook = self.fault_hook
        if hook is not None:
            hook(stage, path)

    # -- writer lock -------------------------------------------------------- #

    @contextmanager
    def writer(self, *, expected_revision: int | None = None, stale_after: float | None = None):
        self.root.mkdir(parents=True, exist_ok=True)
        self._ensure_layout()
        token = uuid.uuid4().hex
        document = {
            "schema": LOCK_SCHEMA,
            "token": token,
            "pid": os.getpid(),
            "createdAt": self._now(),
        }
        if not self._acquire_lock(document, self.stale_lock_seconds if stale_after is None else stale_after):
            raise ConcurrentWriterError("could not acquire the repository writer lock")
        try:
            if expected_revision is not None:
                revision = self.revision()
                if revision != expected_revision:
                    raise ConcurrentWriterError(
                        "revision moved: expected %d, found %d" % (expected_revision, revision)
                    )
            yield self
        finally:
            self._release_lock(token)

    def _acquire_lock(self, document: dict[str, Any], stale_after: float) -> bool:
        for _ in range(3):
            try:
                descriptor = os.open(
                    str(self.lock_path),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY,
                    0o600,
                )
            except FileExistsError:
                try:
                    existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    raise ConcurrentWriterError(
                        "writer.lock is unreadable; refusing to break it"
                    )
                if not isinstance(existing, dict):
                    raise ConcurrentWriterError("writer.lock is malformed; refusing to break it")
                created = existing.get("createdAt")
                age = self._now() - created if isinstance(created, (int, float)) else None
                if _process_alive(existing.get("pid")) and (age is None or age <= stale_after):
                    raise ConcurrentWriterError(
                        "another writer holds the lock (pid=%r)" % (existing.get("pid"),)
                    )
                stale_path = self.root / ("writer.lock.stale-" + uuid.uuid4().hex)
                try:
                    os.replace(str(self.lock_path), str(stale_path))
                except FileNotFoundError:
                    continue
                try:
                    stale_path.unlink()
                except OSError:
                    pass
                continue
            except OSError as exc:
                raise ConcurrentWriterError("cannot create writer.lock: %s" % exc) from exc
            else:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    handle.write(canonical_json(document))
                    handle.flush()
                    os.fsync(handle.fileno())
                return True
        return False

    def _release_lock(self, token: str) -> None:
        try:
            document = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(document, dict) and document.get("token") == token:
            try:
                self.lock_path.unlink()
            except OSError:
                pass

    # -- index -------------------------------------------------------------- #

    def _load_index(self) -> dict[str, Any]:
        if not self.index_path.is_file():
            return {
                "schema": INDEX_SCHEMA,
                "frameworkApi": FRAMEWORK_API,
                "revision": 0,
                "slots": [],
                "invalid": [],
            }
        try:
            document = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ManifestError("index.json is unreadable: %s" % exc) from exc
        if not isinstance(document, dict) or document.get("schema") != INDEX_SCHEMA:
            raise ManifestError("index.json has an unsupported schema")
        if not isinstance(document.get("slots"), list) or not isinstance(
            document.get("invalid"), list
        ):
            raise ManifestError("index.json has malformed slot lists")
        if not isinstance(document.get("revision"), int):
            raise ManifestError("index.json has no integer revision")
        return document

    def revision(self) -> int:
        return int(self._load_index()["revision"])

    def list_slots(self) -> list[SlotRecord]:
        document = self._load_index()
        records: list[SlotRecord] = []
        for item in document.get("slots", []):
            try:
                records.append(SlotRecord.from_dict(item))
            except (KeyError, TypeError) as exc:
                raise ManifestError("index.json has a malformed slot record") from exc
        return records

    def invalid_entries(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._load_index().get("invalid", [])]

    def _write_index(
        self,
        records: list[SlotRecord],
        invalid: list[dict[str, str]],
        *,
        revision_base: int | None = None,
    ) -> dict[str, Any]:
        if revision_base is None:
            revision_base = self.revision()
        document = {
            "schema": INDEX_SCHEMA,
            "frameworkApi": FRAMEWORK_API,
            "revision": revision_base + 1,
            "writtenAt": self._now(),
            "slots": [record.as_dict() for record in records],
            "invalid": list(invalid),
        }
        payload = (canonical_json(document, indent=2) + "\n").encode("utf-8")
        _atomic_write(
            self.index_path,
            payload,
            on_before_replace=lambda: self._fire("index-before-replace", self.index_path),
        )
        return document

    def _rebuild_index(self, *, revision_base: int | None = None) -> dict[str, Any]:
        records: list[SlotRecord] = []
        invalid: list[dict[str, str]] = []
        if self.slots_dir.is_dir():
            for path in sorted(self.slots_dir.glob("*.g2sav"), key=lambda item: item.name):
                try:
                    data = path.read_bytes()
                    header, payload = decode_slot(data)
                    slot_id = validate_slot_name(header.get("slotId"))
                    if path.name != slot_id + ".g2sav":
                        raise SlotError("file name does not match the slot id")
                    kind, seq = _split_slot_id(slot_id)
                    if header.get("kind") != kind or header.get("seq") != seq:
                        raise SlotError("slot kind/sequence does not match the slot id")
                    if seq < 1:
                        raise SlotError("slot sequence must be positive")
                    if kind == "manual" and self.manual_capacity is not None and seq > self.manual_capacity:
                        raise SlotError("manual slot is outside the configured capacity")
                    mods = header.get("mods") if isinstance(header.get("mods"), dict) else {}
                    mod_entries = mods.get("mods") if isinstance(mods.get("mods"), list) else []
                    records.append(
                        SlotRecord(
                            slot_id=slot_id,
                            kind=kind,
                            seq=seq,
                            file=path.name,
                            size=len(data),
                            sha256=sha256_bytes(data),
                            payload_sha256=header["payloadSha256"],
                            payload_size=len(payload),
                            created_at=float(header.get("createdAt", 0.0)),
                            mods_fingerprint=mods.get("fingerprint"),
                            mod_count=len(mod_entries),
                        )
                    )
                except (OSError, SaveError, TypeError, ValueError) as exc:
                    invalid.append({"file": path.name, "error": str(exc)})
        records.sort(key=lambda record: (0 if record.kind == "manual" else 1, record.seq))
        return self._write_index(records, invalid, revision_base=revision_base)

    # -- low-level file transaction ---------------------------------------- #

    def _commit_file(
        self,
        target: Path,
        data: bytes,
        *,
        journal: bool = True,
        fire_hooks: bool = True,
    ) -> None:
        expected = sha256_bytes(data)
        temp = target.parent / (TMP_PREFIX + uuid.uuid4().hex)
        journal_path: Path | None = None
        if journal:
            self.journal_dir.mkdir(parents=True, exist_ok=True)
            journal_path = self.journal_dir / (uuid.uuid4().hex + ".json")
            document = {
                "schema": JOURNAL_SCHEMA,
                "target": target.name,
                "temp": temp.name,
                "expectedSha256": expected,
                "createdAt": self._now(),
            }
            _atomic_write(journal_path, canonical_json(document).encode("utf-8"))
        try:
            _atomic_write(
                target,
                data,
                temp_name=temp.name,
                on_before_replace=(lambda: self._fire("slot-before-replace", target))
                if fire_hooks
                else None,
                on_after_replace=(lambda: self._fire("slot-after-replace", target))
                if fire_hooks
                else None,
            )
            if sha256_file(target) != expected:
                raise ChecksumError("post-write verification failed for %s" % target.name)
        except BaseException:
            if journal_path is not None:
                try:
                    journal_path.unlink()
                except OSError:
                    pass
            raise
        if journal_path is not None:
            try:
                journal_path.unlink()
            except OSError:
                pass

    def _restore_previous(self, target: Path, old: bytes | None) -> None:
        if old is None:
            if target.is_file():
                self._retire(target)
            return
        self._commit_file(target, old, journal=False, fire_hooks=False)

    def _retire(self, path: Path) -> Path | None:
        if not path.is_file():
            return None
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        destination = self.trash_dir / ("%s.%s%s" % (path.stem, uuid.uuid4().hex[:8], path.suffix))
        os.replace(str(path), str(destination))
        return destination

    def _quarantine(self, path: Path) -> Path | None:
        if not path.is_file():
            return None
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        destination = self.quarantine_dir / ("%s.%s" % (path.name, uuid.uuid4().hex[:8]))
        os.replace(str(path), str(destination))
        return destination

    # -- slot writes -------------------------------------------------------- #

    def _validate_payload(self, payload: bytes) -> bytes:
        if isinstance(payload, bytearray):
            payload = bytes(payload)
        if not isinstance(payload, bytes):
            raise TypeError("slot payload must be bytes")
        if len(payload) > MAX_SLOT_BYTES:
            raise SlotError("slot payload exceeds %d bytes" % MAX_SLOT_BYTES)
        return payload

    def save_manual(
        self,
        index: int,
        payload: bytes,
        *,
        mods: EffectiveMods | Mapping[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> SlotRecord:
        if isinstance(index, bool) or not isinstance(index, int):
            raise SlotError("manual slot index must be an integer")
        if index < 1 or (self.manual_capacity is not None and index > self.manual_capacity):
            raise SlotError(
                "manual slot %r is outside allowed positive range" % (index,)
            )
        data = self._validate_payload(payload)
        snapshot = _mods_snapshot(mods)
        with self.writer(expected_revision=expected_revision):
            return self._write_slot("manual", index, data, snapshot)

    def autosave(
        self,
        payload: bytes,
        *,
        world_slot: str,
        mods: EffectiveMods | Mapping[str, Any] | None = None,
        expected_revision: int | None = None,
    ) -> SlotRecord:
        """Atomically save the selected existing world in its original slot.

        ``manual-*`` is the retained on-disk identifier for independent worlds.
        Historical ``auto-*`` records remain readable, but are never generated
        or pruned by this operation. The caller supplies world identity on each
        write so a process-global active-world cache cannot redirect a save.
        """
        world_slot = validate_slot_name(world_slot)
        kind, seq = _split_slot_id(world_slot)
        if kind != 'manual' or world_slot != _slot_id(kind, seq):
            raise SlotError('autosave requires an existing canonical world slot')
        data = self._validate_payload(payload)
        with self.writer(expected_revision=expected_revision):
            current = self.read_slot(world_slot)
            snapshot = _mods_snapshot(current.mods if mods is None else mods)
            return self._write_slot('manual', seq, data, snapshot)

    def _write_slot(
        self, kind: str, seq: int, payload: bytes, snapshot: Mapping[str, Any]
    ) -> SlotRecord:
        slot_id = _slot_id(kind, seq)
        target = safe_child(self.slots_dir, slot_id + ".g2sav")
        header = slot_header(slot_id, kind, seq, payload, created_at=self._now(), mods=snapshot)
        data = encode_slot(header, payload)
        old = target.read_bytes() if target.is_file() else None
        try:
            self._commit_file(target, data)
            self._rebuild_index()
        except BaseException:
            self._restore_previous(target, old)
            try:
                self._rebuild_index()
            except Exception:
                pass
            raise
        return self._record(slot_id)

    def _record(self, slot_id: str) -> SlotRecord:
        for record in self.list_slots():
            if record.slot_id == slot_id:
                return record
        raise SlotError("slot %s is missing after the write" % slot_id)

    def delete_slot(self, slot_id: str, *, confirm: bool = False) -> dict[str, Any]:
        slot_id = validate_slot_name(slot_id)
        if not confirm:
            raise SaveError("delete_slot requires confirm=True")
        with self.writer():
            target = safe_child(self.slots_dir, slot_id + ".g2sav")
            if not target.is_file():
                raise SlotError("unknown slot: %s" % slot_id)
            moved = self._retire(target)
            self._rebuild_index()
        return {"slotId": slot_id, "retiredTo": moved.name if moved is not None else None}

    # -- reads -------------------------------------------------------------- #

    def read_slot(self, slot_id: str) -> SaveEntry:
        slot_id = validate_slot_name(slot_id)
        record = None
        for item in self.list_slots():
            if item.slot_id == slot_id:
                record = item
                break
        if record is None:
            raise SlotError("slot %s is not in the index" % slot_id)
        path = safe_child(self.slots_dir, record.file)
        if not path.is_file():
            raise SlotError("slot file is missing: %s" % record.file)
        if sha256_file(path) != record.sha256:
            raise ChecksumError("slot file checksum does not match the index: %s" % record.file)
        header, payload = decode_slot(path.read_bytes())
        if header.get("slotId") != record.slot_id:
            raise ChecksumError("slot file identity does not match the index: %s" % record.file)
        return SaveEntry(payload=payload, header=header, record=record)

    def verify_all(self) -> dict[str, Any]:
        index = self._load_index()
        missing: list[str] = []
        mismatched: list[str] = []
        for record in self.list_slots():
            path = safe_child(self.slots_dir, record.file)
            if not path.is_file():
                missing.append(record.slot_id)
            elif sha256_file(path) != record.sha256:
                mismatched.append(record.slot_id)
        invalid = [dict(item) for item in index.get("invalid", [])]
        return {
            "ok": not missing and not mismatched and not invalid,
            "slots": len(index.get("slots", [])),
            "missing": missing,
            "mismatched": mismatched,
            "invalid": invalid,
        }

    # -- backups ------------------------------------------------------------ #

    def _new_backup_id(self, tag: str) -> str:
        base = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(self._now())) + "-" + tag
        candidate = base
        counter = 2
        while (self.backups_dir / candidate).exists():
            candidate = "%s-%d" % (base, counter)
            counter += 1
        return candidate

    def backup(self, tag: str = "manual") -> BackupRecord:
        _validate_tag(tag)
        with self.writer():
            return self._create_backup(tag)

    def _create_backup(self, tag: str) -> BackupRecord:
        self.backups_dir.mkdir(parents=True, exist_ok=True)
        backup_id = self._new_backup_id(tag)
        directory = self.backups_dir / backup_id
        slot_directory = directory / "slots"
        records = self.list_slots()
        entries: list[dict[str, Any]] = []
        try:
            slot_directory.mkdir(parents=True)
            for record in records:
                source = self.slots_dir / record.file
                data = source.read_bytes()
                if sha256_bytes(data) != record.sha256:
                    raise ChecksumError("slot changed while backing up: %s" % record.slot_id)
                destination = slot_directory / record.file
                _atomic_write(destination, data)
                if sha256_file(destination) != record.sha256:
                    raise ChecksumError("backup copy verification failed: %s" % record.slot_id)
                entries.append(
                    {
                        "slotId": record.slot_id,
                        "file": record.file,
                        "kind": record.kind,
                        "seq": record.seq,
                        "size": record.size,
                        "sha256": record.sha256,
                        "payloadSha256": record.payload_sha256,
                        "modsFingerprint": record.mods_fingerprint,
                        "modCount": record.mod_count,
                    }
                )
            manifest = {
                "schema": BACKUP_SCHEMA,
                "frameworkApi": FRAMEWORK_API,
                "backupId": backup_id,
                "createdAt": self._now(),
                "revision": self.revision(),
                "slots": entries,
                "protected": sorted(PROTECTED_SLOT_NAMES),
                "note": "offline copies only; no game .sav was read or written",
            }
            _atomic_write(
                directory / "manifest.json",
                (canonical_json(manifest, indent=2) + "\n").encode("utf-8"),
            )
            _atomic_write(
                directory / "README.txt",
                BACKUP_README.format(backup_id=backup_id).encode("utf-8"),
            )
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        return BackupRecord(
            backup_id=backup_id,
            path=directory,
            created_at=manifest["createdAt"],
            slot_ids=tuple(entry["slotId"] for entry in entries),
            manifest=manifest,
        )

    def list_backups(self) -> list[str]:
        if not self.backups_dir.is_dir():
            return []
        return sorted(
            path.name for path in self.backups_dir.iterdir() if (path / "manifest.json").is_file()
        )

    def _load_backup_manifest(self, backup_id: str) -> dict[str, Any]:
        _validate_tag(backup_id, "backup id")
        path = self.backups_dir / backup_id / "manifest.json"
        if not path.is_file():
            raise SlotError("unknown backup: %s" % backup_id)
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ManifestError("backup manifest is unreadable: %s" % exc) from exc
        if not isinstance(document, dict) or document.get("schema") != BACKUP_SCHEMA:
            raise ManifestError("backup manifest has an unsupported schema")
        if document.get("backupId") != backup_id or not isinstance(document.get("slots"), list):
            raise ManifestError("backup manifest does not match its directory")
        for entry in document["slots"]:
            if not isinstance(entry, dict):
                raise ManifestError("backup manifest has a malformed slot entry")
            validate_slot_name(entry.get("slotId"))
            file_name = entry.get("file")
            if not isinstance(file_name, str) or Path(file_name).name != file_name:
                raise ManifestError("backup manifest has an unsafe file name")
            if not isinstance(entry.get("sha256"), str) or SHA256_RE.fullmatch(entry["sha256"]) is None:
                raise ManifestError("backup manifest has a malformed digest")
        identifiers = [entry["slotId"] for entry in document["slots"]]
        if len(set(identifiers)) != len(identifiers):
            raise ManifestError("backup manifest lists a slot twice")
        return document

    def restore(
        self,
        backup_id: str,
        *,
        slots: list[str] | tuple[str, ...] | None = None,
        confirm: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        manifest = self._load_backup_manifest(backup_id)
        entries = {entry["slotId"]: entry for entry in manifest["slots"]}
        if slots is None:
            selected = sorted(entries)
        else:
            selected = [validate_slot_name(name) for name in slots]
        unknown = [name for name in selected if name not in entries]
        if unknown:
            raise SlotError("backup %s has no slots %s" % (backup_id, unknown))

        plan: list[dict[str, Any]] = []
        for slot_id in selected:
            entry = entries[slot_id]
            path = self.backups_dir / backup_id / "slots" / entry["file"]
            if not path.is_file():
                raise SlotError("backup slot file is missing: %s" % entry["file"])
            digest = sha256_file(path)
            if digest != entry["sha256"]:
                raise ChecksumError("backup slot failed verification: %s" % slot_id)
            plan.append(
                {
                    "slotId": slot_id,
                    "sha256": digest,
                    "size": entry["size"],
                    "modsFingerprint": entry.get("modsFingerprint"),
                }
            )
        if dry_run:
            return {"dryRun": True, "backupId": backup_id, "plan": plan}
        if not confirm:
            raise SaveError("restore requires confirm=True after reviewing the dry run")

        with self.writer():
            pre_backup = self._create_backup("pre-restore")
            applied: list[tuple[Path, bytes | None]] = []
            try:
                for slot_id in selected:
                    target = safe_child(self.slots_dir, slot_id + ".g2sav")
                    old = target.read_bytes() if target.is_file() else None
                    source = self.backups_dir / backup_id / "slots" / entries[slot_id]["file"]
                    data = source.read_bytes()
                    if sha256_bytes(data) != entries[slot_id]["sha256"]:
                        raise ChecksumError("backup slot changed during restore: %s" % slot_id)
                    try:
                        self._commit_file(target, data)
                    except BaseException:
                        self._restore_previous(target, old)
                        raise
                    applied.append((target, old))
                self._rebuild_index()
            except BaseException:
                for target, old in reversed(applied):
                    try:
                        self._restore_previous(target, old)
                    except SaveError:
                        pass
                try:
                    self._rebuild_index()
                except Exception:
                    pass
                raise
        return {
            "dryRun": False,
            "backupId": backup_id,
            "restored": selected,
            "preBackup": pre_backup.backup_id,
        }

    # -- export / import ---------------------------------------------------- #

    def export_bundle(self, path: str | Path, *, note: str = "") -> dict[str, Any]:
        target = Path(path)
        _assert_not_game_location(target.parent)
        slots: list[dict[str, Any]] = []
        for record in self.list_slots():
            entry = self.read_slot(record.slot_id)
            slots.append(
                {
                    "slotId": record.slot_id,
                    "kind": record.kind,
                    "seq": record.seq,
                    "createdAt": entry.header.get("createdAt"),
                    "mods": entry.mods,
                    "size": len(entry.payload),
                    "payloadSha256": sha256_bytes(entry.payload),
                    "payloadBase64": base64.b64encode(entry.payload).decode("ascii"),
                }
            )
        document: dict[str, Any] = {
            "schema": BUNDLE_SCHEMA,
            "frameworkApi": FRAMEWORK_API,
            "createdAt": self._now(),
            "note": note,
            "slots": slots,
        }
        document["checksum"] = sha256_bytes(canonical_json(document).encode("utf-8"))
        payload = (canonical_json(document, indent=2) + "\n").encode("utf-8")
        _atomic_write(target, payload)
        return {
            "file": target.name,
            "slotCount": len(slots),
            "checksum": document["checksum"],
            "bytes": len(payload),
        }

    def import_bundle(
        self,
        path: str | Path,
        *,
        overwrite: bool = False,
        confirm: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        source = Path(path)
        if not source.is_file():
            raise BundleError("bundle not found: %s" % source)
        if source.stat().st_size > MAX_BUNDLE_BYTES:
            raise BundleError("bundle is larger than %d bytes" % MAX_BUNDLE_BYTES)
        try:
            document = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BundleError("bundle is unreadable: %s" % exc) from exc
        if not isinstance(document, dict) or document.get("schema") != BUNDLE_SCHEMA:
            raise BundleError("unsupported bundle schema")
        if document.get("frameworkApi") != FRAMEWORK_API:
            raise BundleError(
                "framework API mismatch: bundle %r, framework %r"
                % (document.get("frameworkApi"), FRAMEWORK_API)
            )
        body = {key: value for key, value in document.items() if key != "checksum"}
        if document.get("checksum") != sha256_bytes(canonical_json(body).encode("utf-8")):
            raise ChecksumError("bundle checksum mismatch")
        if not isinstance(document.get("slots"), list):
            raise BundleError("bundle has no slot list")

        plan: list[tuple[str, bytes, dict[str, Any]]] = []
        seen: set[str] = set()
        for item in document["slots"]:
            if not isinstance(item, dict):
                raise BundleError("bundle slot entry is not an object")
            slot_id = validate_slot_name(item.get("slotId"))
            if slot_id in seen:
                raise BundleError("bundle contains duplicate slot %s" % slot_id)
            seen.add(slot_id)
            kind, seq = _split_slot_id(slot_id)
            if item.get("kind") != kind or item.get("seq") != seq:
                raise BundleError("bundle slot %s has inconsistent kind/seq" % slot_id)
            encoded = item.get("payloadBase64")
            if not isinstance(encoded, str):
                raise BundleError("bundle slot %s has no payload" % slot_id)
            try:
                payload = base64.b64decode(encoded.encode("ascii"), validate=True)
            except (binascii.Error, ValueError) as exc:
                raise BundleError("bundle slot %s has invalid base64" % slot_id) from exc
            if len(payload) > MAX_SLOT_BYTES:
                raise BundleError("bundle slot %s is too large" % slot_id)
            if item.get("size") != len(payload):
                raise ChecksumError("bundle slot %s size mismatch" % slot_id)
            if item.get("payloadSha256") != sha256_bytes(payload):
                raise ChecksumError("bundle slot %s payload checksum mismatch" % slot_id)
            plan.append((slot_id, payload, item))

        existing = [
            slot_id
            for slot_id, _, _ in plan
            if (self.slots_dir / (slot_id + ".g2sav")).is_file()
        ]
        if existing and not overwrite:
            raise SlotError("slots already exist (overwrite=False): %s" % sorted(existing))
        if dry_run:
            return {
                "dryRun": True,
                "slots": [slot_id for slot_id, _, _ in plan],
                "replaces": sorted(existing),
            }
        if not confirm:
            raise SaveError("import requires confirm=True after reviewing the dry run")

        with self.writer():
            inside = [
                slot_id
                for slot_id, _, _ in plan
                if (self.slots_dir / (slot_id + ".g2sav")).is_file()
            ]
            if inside and not overwrite:
                raise SlotError("slots already exist (overwrite=False): %s" % sorted(inside))
            pre_backup = self._create_backup("pre-import") if inside else None
            applied: list[tuple[Path, bytes | None]] = []
            try:
                for slot_id, payload, item in plan:
                    kind, seq = _split_slot_id(slot_id)
                    target = safe_child(self.slots_dir, slot_id + ".g2sav")
                    old = target.read_bytes() if target.is_file() else None
                    created_at = item.get("createdAt")
                    header = slot_header(
                        slot_id,
                        kind,
                        seq,
                        payload,
                        created_at=created_at if isinstance(created_at, (int, float)) else self._now(),
                        mods=_mods_snapshot(item.get("mods")),
                    )
                    try:
                        self._commit_file(target, encode_slot(header, payload))
                    except BaseException:
                        self._restore_previous(target, old)
                        raise
                    applied.append((target, old))
                self._rebuild_index()
            except BaseException:
                for target, old in reversed(applied):
                    try:
                        self._restore_previous(target, old)
                    except SaveError:
                        pass
                try:
                    self._rebuild_index()
                except Exception:
                    pass
                raise
        return {
            "dryRun": False,
            "imported": [slot_id for slot_id, _, _ in plan],
            "replaced": sorted(inside),
            "preBackup": pre_backup.backup_id if pre_backup is not None else None,
        }

    # -- recovery ----------------------------------------------------------- #

    def recover(self) -> dict[str, Any]:
        """Finish or quarantine interrupted writes. Never deletes slot data."""
        with self.writer():
            report: dict[str, Any] = {
                "completed": [],
                "droppedJournals": [],
                "quarantined": [],
                "invalidJournals": [],
                "adopted": [],
                "missing": [],
            }
            for journal_path in sorted(self.journal_dir.glob("*.json"), key=lambda item: item.name):
                try:
                    document = json.loads(journal_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    report["invalidJournals"].append(journal_path.name)
                    continue
                if not isinstance(document, dict) or document.get("schema") != JOURNAL_SCHEMA:
                    report["invalidJournals"].append(journal_path.name)
                    continue
                target_name = document.get("target")
                temp_name = document.get("temp")
                expected = document.get("expectedSha256")
                try:
                    if not isinstance(target_name, str) or not target_name.endswith(".g2sav"):
                        raise SlotNameError("journal target must be a framework slot file")
                    validate_slot_name(target_name[:-len(".g2sav")])
                    if (not isinstance(temp_name, str) or not temp_name.startswith(TMP_PREFIX)
                            or any(ch in temp_name for ch in ("/", "\\", ":", "\x00"))
                            or ".." in temp_name):
                        raise SlotNameError("journal names an unsafe temp file")
                except SaveError:
                    report["invalidJournals"].append(journal_path.name)
                    continue
                if not isinstance(expected, str) or SHA256_RE.fullmatch(expected) is None:
                    report["invalidJournals"].append(journal_path.name)
                    continue
                target = self.slots_dir / target_name
                temp = self.slots_dir / temp_name
                if target.is_file() and sha256_file(target) == expected:
                    journal_path.unlink()
                    report["droppedJournals"].append(journal_path.name)
                    continue
                if temp.is_file() and sha256_file(temp) == expected and not target.is_file():
                    os.replace(str(temp), str(target))
                    _fsync_dir(self.slots_dir)
                    journal_path.unlink()
                    report["completed"].append(target_name)
                    continue
                if temp.is_file():
                    quarantined = self._quarantine(temp)
                    if quarantined is not None:
                        report["quarantined"].append(quarantined.name)
                journal_path.unlink()
                report["droppedJournals"].append(journal_path.name)

            for temp in sorted(self.slots_dir.glob(TMP_PREFIX + "*"), key=lambda item: item.name):
                quarantined = self._quarantine(temp)
                if quarantined is not None:
                    report["quarantined"].append(quarantined.name)
            for leftover_dir in (self.journal_dir, self.root):
                for temp in sorted(leftover_dir.glob(TMP_PREFIX + "*"), key=lambda item: item.name):
                    quarantined = self._quarantine(temp)
                    if quarantined is not None:
                        report["quarantined"].append(quarantined.name)

            try:
                before = {record.slot_id for record in self.list_slots()}
                revision_base: int | None = None
            except ManifestError:
                quarantined = self._quarantine(self.index_path)
                if quarantined is not None:
                    report["quarantined"].append(quarantined.name)
                before = set()
                revision_base = 0
            self._rebuild_index(revision_base=revision_base)
            after = {record.slot_id for record in self.list_slots()}
            report["adopted"] = sorted(after - before)
            # Recovery repairs interrupted transactions; it does not retire
            # worlds or historical autosave archives.
            for record in self.list_slots():
                if not (self.slots_dir / record.file).is_file():
                    report["missing"].append(record.slot_id)
            return report
