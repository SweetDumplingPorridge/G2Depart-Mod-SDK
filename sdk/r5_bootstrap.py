"""Offline R5 shared ModBootstrap declaration registry.

The cooked game cannot enumerate new Mods at runtime.  This module therefore
defines a *build-time* declaration protocol: an integrator validates a manifest
of active mods, resolves it deterministically and freezes the result into a
lock document.  The cooked ``BP_R5ModBootstrap`` only proves that the shared
entry point loaded, by printing :data:`BOOTSTRAP_MARKER`.

Everything here is offline and standard-library only.  It never opens a Pak,
starts the game, reads a save, or talks to the Unreal editor.

Fail-closed contract
--------------------
Any malformed field, duplicate id, duplicate Blueprint path, dangling or
triggered conflict raises :class:`BootstrapError`.  No partial plan is ever
returned.  Callers that want a plan must fix the manifest first.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MANIFEST_VERSION = 1
LOCK_VERSION = 1
LOCK_FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"

BOOTSTRAP_BLUEPRINT = "/Game/MCPGenerated/ReleaseProbe/BP_R5ModBootstrap"
BOOTSTRAP_CLASS = (
    "/Game/MCPGenerated/ReleaseProbe/BP_R5ModBootstrap.BP_R5ModBootstrap_C"
)
BOOTSTRAP_MARKER = "G2_R5_MODBOOTSTRAP_LOADED_20261120"

MAX_MANIFEST_BYTES = 1_000_000
MAX_MODS = 1024

_MOD_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
_SEMVER = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_BLUEPRINT_PACKAGE = re.compile(r"^/Game/[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)*$")

_TOP_LEVEL_FIELDS = frozenset({"manifestVersion", "bootstrap", "mods"})
_BOOTSTRAP_FIELDS = frozenset({"blueprint", "classPath", "marker"})
_MOD_FIELDS = frozenset(
    {"id", "version", "loadOrder", "blueprint", "conflictsWith", "description"}
)
_MOD_REQUIRED = frozenset({"id", "version", "loadOrder"})


class BootstrapError(ValueError):
    """A manifest violated the fail-closed declaration contract."""

    def __init__(self, code: str, message: str, path: str = "") -> None:
        self.code = code
        self.path = path
        super().__init__(f"{code}: {message}" + (f" ({path})" if path else ""))


@dataclass(frozen=True)
class ModRegistration:
    id: str
    version: str
    load_order: int
    blueprint: str | None
    class_path: str | None
    conflicts_with: tuple[str, ...]
    order_index: int
    description: str | None = None


@dataclass(frozen=True)
class BootstrapPlan:
    entries: tuple[ModRegistration, ...]
    manifest_fingerprint: str
    lock: dict[str, Any]

    @property
    def fingerprint(self) -> str:
        return self.lock["fingerprint"]

    @property
    def blueprint_paths(self) -> tuple[str, ...]:
        return tuple(e.blueprint for e in self.entries if e.blueprint)


def canonical_json(value: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, no NaN/Infinity."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def derived_class_path(package_path: str) -> str:
    """Return the generated class path for a Blueprint package path."""

    return f"{package_path}.{package_path.rsplit('/', 1)[-1]}_C"


def _object_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: set[str] = set()
    for key, _ in pairs:
        if key in seen:
            raise BootstrapError("E_DUPLICATE_KEY", f"duplicate JSON key {key!r}")
        seen.add(key)
    return dict(pairs)


def parse_manifest(raw: bytes | str) -> dict[str, Any]:
    """Parse UTF-8 manifest bytes/text, rejecting BOM, oversize and duplicate keys."""

    if isinstance(raw, str):
        text = raw
        if text.startswith("\ufeff"):
            raise BootstrapError("E_ENCODING", "manifest must not start with a BOM")
    else:
        if len(raw) > MAX_MANIFEST_BYTES:
            raise BootstrapError(
                "E_SIZE",
                f"manifest exceeds {MAX_MANIFEST_BYTES} bytes",
            )
        if raw.startswith(b"\xef\xbb\xbf"):
            raise BootstrapError("E_ENCODING", "manifest must not start with a BOM")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BootstrapError("E_ENCODING", f"manifest is not UTF-8: {exc}") from exc
        if len(raw) > MAX_MANIFEST_BYTES:
            raise BootstrapError("E_SIZE", "manifest too large")
    if len(text.encode("utf-8")) > MAX_MANIFEST_BYTES:
        raise BootstrapError("E_SIZE", f"manifest exceeds {MAX_MANIFEST_BYTES} bytes")
    try:
        value = json.loads(text, object_pairs_hook=_object_pairs_hook)
    except BootstrapError:
        raise
    except json.JSONDecodeError as exc:
        raise BootstrapError("E_PARSE_JSON", f"invalid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise BootstrapError("E_TOP_LEVEL", "manifest must be a JSON object")
    return value


def load_manifest(path: str | Path) -> dict[str, Any]:
    file = Path(path)
    if not file.is_file():
        raise BootstrapError("E_SIZE", f"manifest file not found: {file}")
    if file.stat().st_size > MAX_MANIFEST_BYTES:
        raise BootstrapError("E_SIZE", f"manifest exceeds {MAX_MANIFEST_BYTES} bytes")
    return parse_manifest(file.read_bytes())


def _check_fields(
    value: dict[str, Any],
    allowed: frozenset[str],
    required: frozenset[str],
    path: str,
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise BootstrapError(
            "E_UNKNOWN_FIELD", f"unknown field(s): {', '.join(unknown)}", path
        )
    missing = sorted(required - set(value))
    if missing:
        raise BootstrapError(
            "E_MISSING_FIELD", f"missing field(s): {', '.join(missing)}", path
        )


def _validate_bootstrap(block: Any) -> None:
    if not isinstance(block, dict):
        raise BootstrapError("E_BOOTSTRAP_BLOCK", "bootstrap must be an object", "bootstrap")
    _check_fields(block, _BOOTSTRAP_FIELDS, _BOOTSTRAP_FIELDS, "bootstrap")
    expected = {
        "blueprint": BOOTSTRAP_BLUEPRINT,
        "classPath": BOOTSTRAP_CLASS,
        "marker": BOOTSTRAP_MARKER,
    }
    for key, want in expected.items():
        if block[key] != want:
            raise BootstrapError(
                "E_BOOTSTRAP_FIELD",
                f"bootstrap.{key} must be {want!r}",
                f"bootstrap.{key}",
            )


def _validate_mod(entry: Any, index: int) -> dict[str, Any]:
    path = f"mods[{index}]"
    if not isinstance(entry, dict):
        raise BootstrapError("E_MOD_SHAPE", "mod entry must be an object", path)
    _check_fields(entry, _MOD_FIELDS, _MOD_REQUIRED, path)

    mod_id = entry["id"]
    if not isinstance(mod_id, str) or not _MOD_ID.fullmatch(mod_id):
        raise BootstrapError("E_MOD_ID", f"invalid mod id {mod_id!r}", f"{path}.id")

    version = entry["version"]
    if not isinstance(version, str) or not _SEMVER.fullmatch(version):
        raise BootstrapError(
            "E_MOD_VERSION", f"invalid SemVer {version!r}", f"{path}.version"
        )

    load_order = entry["loadOrder"]
    if isinstance(load_order, bool) or not isinstance(load_order, int):
        raise BootstrapError(
            "E_LOAD_ORDER", "loadOrder must be an integer", f"{path}.loadOrder"
        )
    if not 0 <= load_order <= 2_147_483_647:
        raise BootstrapError(
            "E_LOAD_ORDER", "loadOrder is out of range", f"{path}.loadOrder"
        )

    blueprint = entry.get("blueprint")
    if blueprint is not None:
        if not isinstance(blueprint, str) or not _BLUEPRINT_PACKAGE.fullmatch(blueprint):
            raise BootstrapError(
                "E_BLUEPRINT_PATH",
                "blueprint must be null or a /Game package path without object suffix",
                f"{path}.blueprint",
            )
        if blueprint.casefold() == BOOTSTRAP_BLUEPRINT.casefold():
            raise BootstrapError(
                "E_BOOTSTRAP_SELF_REFERENCE",
                "a mod may not register the shared bootstrap Blueprint itself",
                f"{path}.blueprint",
            )

    conflicts = entry.get("conflictsWith", [])
    if not isinstance(conflicts, list):
        raise BootstrapError(
            "E_CONFLICT_TARGET", "conflictsWith must be an array", f"{path}.conflictsWith"
        )
    if len(conflicts) > 128:
        raise BootstrapError(
            "E_CONFLICT_TARGET", "conflictsWith has too many entries", f"{path}.conflictsWith"
        )
    seen: set[str] = set()
    normalized: list[str] = []
    for i, other in enumerate(conflicts):
        if not isinstance(other, str) or not _MOD_ID.fullmatch(other):
            raise BootstrapError(
                "E_CONFLICT_TARGET", f"invalid mod id {other!r}", f"{path}.conflictsWith[{i}]"
            )
        folded = other.casefold()
        if folded == mod_id.casefold():
            raise BootstrapError(
                "E_SELF_CONFLICT", "a mod may not conflict with itself", f"{path}.conflictsWith"
            )
        if folded in seen:
            raise BootstrapError(
                "E_CONFLICT_TARGET", f"duplicate conflictsWith id {other!r}", f"{path}.conflictsWith"
            )
        seen.add(folded)
        normalized.append(other)

    description = entry.get("description")
    if description is not None:
        if not isinstance(description, str) or len(description) > 400:
            raise BootstrapError(
                "E_MOD_FIELD", "description must be a string of at most 400 characters", f"{path}.description"
            )

    return {
        "id": mod_id,
        "version": version,
        "loadOrder": load_order,
        "blueprint": blueprint,
        "conflictsWith": normalized,
        "description": description,
    }


def _normalized_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise BootstrapError("E_TOP_LEVEL", "manifest must be a JSON object")
    _check_fields(manifest, _TOP_LEVEL_FIELDS, _TOP_LEVEL_FIELDS, "$")
    if manifest["manifestVersion"] != MANIFEST_VERSION:
        raise BootstrapError(
            "E_MANIFEST_VERSION",
            f"manifestVersion must be {MANIFEST_VERSION}",
            "manifestVersion",
        )
    _validate_bootstrap(manifest["bootstrap"])

    raw_mods = manifest["mods"]
    if not isinstance(raw_mods, list):
        raise BootstrapError("E_MODS_TYPE", "mods must be an array", "mods")
    if len(raw_mods) > MAX_MODS:
        raise BootstrapError("E_MOD_COUNT", f"at most {MAX_MODS} mods are allowed", "mods")
    mods = [_validate_mod(entry, i) for i, entry in enumerate(raw_mods)]

    mods.sort(key=lambda m: (m["loadOrder"], m["id"].casefold()))
    return {
        "manifestVersion": MANIFEST_VERSION,
        "bootstrap": {
            "blueprint": BOOTSTRAP_BLUEPRINT,
            "classPath": BOOTSTRAP_CLASS,
            "marker": BOOTSTRAP_MARKER,
        },
        "mods": mods,
    }


def _check_conflicts(mods: Iterable[dict[str, Any]]) -> None:
    by_id: dict[str, dict[str, Any]] = {}
    for mod in mods:
        folded = mod["id"].casefold()
        if folded in by_id:
            raise BootstrapError(
                "E_DUPLICATE_MOD_ID",
                f"mod id {mod['id']!r} duplicates {by_id[folded]['id']!r}",
                "mods",
            )
        by_id[folded] = mod

    by_blueprint: dict[str, str] = {}
    for mod in mods:
        blueprint = mod["blueprint"]
        if blueprint is None:
            continue
        folded = blueprint.casefold()
        if folded in by_blueprint:
            raise BootstrapError(
                "E_DUPLICATE_BLUEPRINT",
                f"blueprint {blueprint!r} is registered by both {by_blueprint[folded]!r} and {mod['id']!r}",
                "mods",
            )
        by_blueprint[folded] = mod["id"]

    for mod in mods:
        for other in mod["conflictsWith"]:
            folded = other.casefold()
            if folded not in by_id:
                raise BootstrapError(
                    "E_CONFLICT_TARGET",
                    f"{mod['id']!r} declares a conflict with absent mod {other!r}",
                    "mods",
                )
            raise BootstrapError(
                "E_EXPLICIT_CONFLICT",
                f"{mod['id']!r} and {by_id[folded]['id']!r} are both active but declared mutually exclusive",
                "mods",
            )


def _lock_without_fingerprint(lock: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in lock.items() if key != "fingerprint"}


def lock_fingerprint(lock: dict[str, Any]) -> str:
    return _sha256_text(canonical_json(_lock_without_fingerprint(lock)))


def verify_lock_fingerprint(lock: dict[str, Any]) -> bool:
    if not isinstance(lock, dict):
        return False
    claimed = lock.get("fingerprint")
    if not isinstance(claimed, str):
        return False
    return hmac.compare_digest(claimed, lock_fingerprint(lock))


def resolve_manifest(manifest: dict[str, Any]) -> BootstrapPlan:
    """Validate and resolve a manifest into a deterministic plan or raise.

    Fail closed: the first violation raises :class:`BootstrapError`; there is
    no partial plan, implicit winner or best-effort ordering.
    """

    normalized = _normalized_manifest(manifest)
    _check_conflicts(normalized["mods"])

    entries: list[ModRegistration] = []
    for index, mod in enumerate(normalized["mods"], start=1):
        blueprint = mod["blueprint"]
        entries.append(
            ModRegistration(
                id=mod["id"],
                version=mod["version"],
                load_order=mod["loadOrder"],
                blueprint=blueprint,
                class_path=derived_class_path(blueprint) if blueprint else None,
                conflicts_with=tuple(mod["conflictsWith"]),
                order_index=index,
                description=mod["description"],
            )
        )

    manifest_fingerprint = _sha256_text(canonical_json(normalized))
    lock: dict[str, Any] = {
        "lockVersion": LOCK_VERSION,
        "bootstrap": normalized["bootstrap"],
        "entries": [
            {
                "order": entry.order_index,
                "id": entry.id,
                "version": entry.version,
                "loadOrder": entry.load_order,
                "blueprint": entry.blueprint,
                "classPath": entry.class_path,
                "conflictsWith": list(entry.conflicts_with),
            }
            for entry in entries
        ],
        "manifestFingerprint": manifest_fingerprint,
        "fingerprintAlgorithm": LOCK_FINGERPRINT_ALGORITHM,
    }
    lock["fingerprint"] = lock_fingerprint(lock)
    return BootstrapPlan(
        entries=tuple(entries),
        manifest_fingerprint=manifest_fingerprint,
        lock=lock,
    )


def freeze_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Return the frozen lock document for a manifest.  Raises on any violation."""

    plan = resolve_manifest(manifest)
    if not verify_lock_fingerprint(plan.lock):
        raise BootstrapError("E_FINGERPRINT", "internal lock fingerprint mismatch")
    return plan.lock
