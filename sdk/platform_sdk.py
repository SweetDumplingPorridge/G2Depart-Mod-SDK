"""Offline descriptor SDK for the G2Depart mod platform.

This module is deliberately *offline* and *static*:

* it never opens a ``.g2mod`` ZIP container, a Pak, the game, a save file or UE;
* it never writes assets, deploys anything or talks to the Unreal editor;
* it consumes a plain JSON **descriptor** whose artifact identity is an explicit
  SHA-256, resolves dependencies/conflicts deterministically and emits a lock
  document with a canonical fingerprint.

The physical ``.g2mod`` ZIP specification (``g2mod.json`` + ``files`` +
``payloads`` + Pak bytes) is a different layer.  Physical-container fields are
rejected here on purpose with :class:`PhysicalContainerError`.  See
``sdk/README.md`` and ``docs/ModSDK-接口规范.md``.

Everything is pure standard-library Python and deterministic: the same set of
descriptors always produces the same order, registration table, patch table and
lock fingerprint regardless of input ordering.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import heapq
import json
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import total_ordering
from pathlib import Path
from typing import Any

DESCRIPTOR_VERSION = 1
LOCK_VERSION = 1
LOCK_FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"

SUPPORTED_ENGINE_VERSION = "4.27"
SUPPORTED_PAK_VERSION = "V11"
SUPPORTED_GAME_ID = "g2depart"

# Feature tokens an offline descriptor may require.  Unknown tokens are a hard
# rejection: the resolver must never silently ignore a required capability.
SUPPORTED_FEATURES = frozenset(
    {
        "offline-descriptor.v1",
        "semver-ranges",
        "dependencies",
        "exclusive-groups",
        "registrations",
        "patches",
    }
)

MAX_DESCRIPTOR_BYTES = 1_000_000
MAX_JSON_DEPTH = 32

_MOD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SEMVER_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_COMPARATOR_RE = re.compile(r"^(==|>=|<=|>|<)(.+)$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PLACEHOLDER_HASH = "0" * 64

_PATCH_OPS = ("set", "add", "multiply", "replace")
_PATCH_BEHAVIOR_BY_OP = {
    "set": "absolute-set",
    "add": "cumulative-add",
    "multiply": "cumulative-multiply",
    "replace": "structural-replace",
}

BEHAVIOR_DESCRIPTORS: dict[str, dict[str, Any]] = {
    "absolute-set": {
        "name": "absolute-set",
        "absolute": True,
        "commutative": False,
        "merge": "identical-values-only",
        "conflictsWithRelative": True,
        "description": "Assigns a literal value; differing absolute sets conflict.",
    },
    "cumulative-add": {
        "name": "cumulative-add",
        "absolute": False,
        "commutative": True,
        "merge": "sum",
        "conflictsWithRelative": False,
        "description": "Adds numeric deltas; order-independent sum.",
    },
    "cumulative-multiply": {
        "name": "cumulative-multiply",
        "absolute": False,
        "commutative": True,
        "merge": "product",
        "conflictsWithRelative": False,
        "description": "Multiplies numeric factors; order-independent product.",
    },
    "ordered-relative": {
        "name": "ordered-relative",
        "absolute": False,
        "commutative": False,
        "merge": "base + sum(adds), then product(multiplies)",
        "conflictsWithRelative": False,
        "description": "Mixes additive and multiplicative deltas in a fixed order.",
    },
    "structural-replace": {
        "name": "structural-replace",
        "absolute": True,
        "commutative": False,
        "merge": "exclusive-structural-value",
        "conflictsWithRelative": True,
        "description": "Replaces a whole structure; only one identical replacement is allowed.",
    },
}

DESCRIPTOR_FIELDS = frozenset(
    {
        "descriptorVersion",
        "id",
        "name",
        "version",
        "build",
        "description",
        "authors",
        "license",
        "target",
        "artifact",
        "dependencies",
        "incompatibilities",
        "loadAfter",
        "loadBefore",
        "registrations",
        "patches",
        "exclusiveGroups",
        "requiredFeatures",
        "extensions",
    }
)

PHYSICAL_CONTAINER_FIELDS = frozenset(
    {
        "formatVersion",
        "files",
        "payloads",
        "payload",
        "installScript",
        "pakPath",
        "zipEntries",
    }
)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class SdkError(ValueError):
    """Base error with a stable machine code and structured details."""

    code = "SDK_ERROR"

    def __init__(self, message: str, *, code: str | None = None, details: Mapping[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.details: dict[str, Any] = dict(details or {})

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class DescriptorError(SdkError):
    code = "DESCRIPTOR_INVALID"


class PhysicalContainerError(DescriptorError):
    code = "PHYSICAL_CONTAINER_FIELD"


class SemVerError(SdkError):
    code = "SEMVER_INVALID"


class RangeError(SdkError):
    code = "VERSION_RANGE_INVALID"


class DependencyResolutionError(SdkError):
    code = "DEPENDENCY_RESOLUTION_FAILED"


class IncompatibilityError(SdkError):
    code = "INCOMPATIBLE_MODS"


class TargetError(SdkError):
    code = "TARGET_UNSATISFIED"


class CycleError(SdkError):
    code = "ORDER_CYCLE"


class ExclusiveGroupError(SdkError):
    code = "EXCLUSIVE_GROUP_ERROR"


class RegistrationConflictError(SdkError):
    code = "REGISTRATION_CONFLICT"


class PatchConflictError(SdkError):
    code = "PATCH_CONFLICT"


class LockError(SdkError):
    code = "LOCK_INVALID"


# ---------------------------------------------------------------------------
# Canonical JSON and hashing
# ---------------------------------------------------------------------------


def canonical_json(value: Any) -> str:
    """Canonical JSON used for every identity/hash decision.

    Sorted keys, no insignificant whitespace, UTF-8 text, no NaN/Infinity.
    """

    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise DescriptorError(f"value is not canonical JSON: {exc}") from exc


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# SemVer 2.0.0 and restricted version ranges
# ---------------------------------------------------------------------------


def _is_ascii_digits(text: str) -> bool:
    return bool(text) and all("0" <= ch <= "9" for ch in text)


def _compare_prerelease(left: tuple[str, ...], right: tuple[str, ...]) -> int:
    if not left and not right:
        return 0
    if not left:
        return 1  # stable > prerelease
    if not right:
        return -1
    for a, b in zip(left, right):
        if a == b:
            continue
        a_num = _is_ascii_digits(a)
        b_num = _is_ascii_digits(b)
        if a_num and b_num:
            return -1 if int(a) < int(b) else 1
        if a_num != b_num:
            return -1 if a_num else 1  # numeric identifiers sort lower
        return -1 if a < b else 1
    if len(left) == len(right):
        return 0
    return -1 if len(left) < len(right) else 1


@total_ordering
@dataclass(frozen=True)
class SemVer:
    """SemVer value. Precedence ignores build metadata, per SemVer 2.0.0."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[str, ...] = ()
    build: tuple[str, ...] = field(default=(), compare=False)
    text: str = field(default="", compare=False)

    @classmethod
    def parse(cls, value: str, *, field_name: str = "version") -> "SemVer":
        if not isinstance(value, str):
            raise SemVerError(f"{field_name} must be a string", details={"field": field_name, "value": value})
        raw = value
        if raw != raw.strip() or not raw:
            raise SemVerError(
                f"{field_name} must be a non-empty SemVer without surrounding whitespace",
                details={"field": field_name, "value": raw},
            )
        match = _SEMVER_RE.fullmatch(raw)
        if not match:
            raise SemVerError(
                f"{field_name} is not SemVer 2.0.0: {raw!r}",
                details={"field": field_name, "value": raw},
            )
        prerelease = tuple(match.group(4).split(".")) if match.group(4) else ()
        build = tuple(match.group(5).split(".")) if match.group(5) else ()
        for identifier in prerelease:
            if _is_ascii_digits(identifier) and len(identifier) > 1 and identifier[0] == "0":
                raise SemVerError(
                    f"{field_name} has a numeric prerelease identifier with a leading zero: {raw!r}",
                    details={"field": field_name, "value": raw, "identifier": identifier},
                )
        return cls(
            major=int(match.group(1)),
            minor=int(match.group(2)),
            patch=int(match.group(3)),
            prerelease=prerelease,
            build=build,
            text=raw,
        )

    @property
    def core_text(self) -> str:
        core = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            core += "-" + ".".join(self.prerelease)
        return core

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.text or self.core_text

    def __lt__(self, other: "SemVer") -> bool:
        if not isinstance(other, SemVer):
            return NotImplemented
        left_core = (self.major, self.minor, self.patch)
        right_core = (other.major, other.minor, other.patch)
        if left_core != right_core:
            return left_core < right_core
        return _compare_prerelease(self.prerelease, other.prerelease) < 0


def compare_versions(left: SemVer, right: SemVer) -> int:
    if left < right:
        return -1
    if right < left:
        return 1
    return 0


@dataclass(frozen=True)
class Comparator:
    op: str
    version: SemVer

    def matches(self, candidate: SemVer) -> bool:
        cmp = compare_versions(candidate, self.version)
        if self.op == "==":
            return cmp == 0
        if self.op == ">=":
            return cmp >= 0
        if self.op == ">":
            return cmp > 0
        if self.op == "<=":
            return cmp <= 0
        if self.op == "<":
            return cmp < 0
        raise RangeError(f"unknown comparator {self.op!r}")  # pragma: no cover


_OP_RANK = {"==": 0, ">=": 1, ">": 2, "<=": 3, "<": 4}


@dataclass(frozen=True)
class VersionRange:
    """Restricted range grammar: ``*`` or space-joined ``== >= > <= <`` terms."""

    text: str
    comparators: tuple[Comparator, ...] = ()

    @property
    def is_any(self) -> bool:
        return not self.comparators

    @classmethod
    def parse(cls, value: str, *, field_name: str = "version range") -> "VersionRange":
        if not isinstance(value, str):
            raise RangeError(
                f"{field_name} must be a string",
                details={"field": field_name, "value": value},
            )
        raw = value.strip()
        if not raw:
            raise RangeError(f"{field_name} must not be empty", details={"field": field_name})
        if any(ch in raw for ch in ("^", "~", ",", "|")):
            raise RangeError(
                f"{field_name} uses unsupported range syntax (only *, ==, >=, >, <=, < and spaces are supported): {value!r}",
                details={"field": field_name, "value": value, "syntax": "restricted-semver-v1"},
            )
        if raw == "*":
            return cls(text="*", comparators=())
        comparators: list[Comparator] = []
        for part in raw.split():
            match = _COMPARATOR_RE.fullmatch(part)
            if not match:
                hint = "use == for an exact version" if part.startswith("=") and not part.startswith("==") else "bare versions and unsupported operators are rejected"
                raise RangeError(
                    f"{field_name} term {part!r} is invalid: {hint}",
                    details={"field": field_name, "value": value, "term": part},
                )
            comparators.append(
                Comparator(op=match.group(1), version=SemVer.parse(match.group(2), field_name=f"{field_name} term"))
            )
        return cls(text=raw, comparators=tuple(comparators))

    def matches(self, candidate: SemVer) -> bool:
        if candidate.prerelease:
            # A prerelease is only in range when a comparator names a prerelease
            # with the same major.minor.patch, matching standard SemVer range
            # behavior and the format draft.
            same_core_prerelease = any(
                comparator.version.prerelease
                and (comparator.version.major, comparator.version.minor, comparator.version.patch)
                == (candidate.major, candidate.minor, candidate.patch)
                for comparator in self.comparators
            )
            if not same_core_prerelease:
                return False
        return all(comparator.matches(candidate) for comparator in self.comparators)

    def canonical(self) -> str:
        if self.is_any:
            return "*"
        ordered = sorted(
            self.comparators,
            key=lambda comparator: (
                _OP_RANK[comparator.op],
                comparator.version.major,
                comparator.version.minor,
                comparator.version.patch,
                comparator.version.core_text,
            ),
        )
        # Build metadata never participates in range precedence.
        return " ".join(f"{c.op}{c.version.core_text}" for c in ordered)


# ---------------------------------------------------------------------------
# Descriptor value objects
# ---------------------------------------------------------------------------


def validate_mod_id(value: Any, *, field_name: str = "id") -> str:
    if not isinstance(value, str) or not _MOD_ID_RE.fullmatch(value):
        raise DescriptorError(
            f"{field_name} must match ^[a-z0-9][a-z0-9._-]{{2,127}}$ (lowercase, stable)",
            details={"field": field_name, "value": value},
        )
    return value


def _require_object(value: Any, field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise DescriptorError(f"{field_name} must be an object", details={"field": field_name})
    return value


def _require_string(value: Any, field_name: str, *, allow_empty: bool = False, max_length: int = 512) -> str:
    if not isinstance(value, str):
        raise DescriptorError(f"{field_name} must be a string", details={"field": field_name})
    if not allow_empty and not value.strip():
        raise DescriptorError(f"{field_name} must not be empty", details={"field": field_name})
    if _CONTROL_RE.search(value):
        raise DescriptorError(f"{field_name} must not contain control characters", details={"field": field_name})
    if len(value) > max_length:
        raise DescriptorError(
            f"{field_name} is too long (max {max_length})",
            details={"field": field_name, "length": len(value)},
        )
    return value


def _optional_string(value: Any, field_name: str, *, max_length: int = 512) -> str | None:
    if value is None:
        return None
    return _require_string(value, field_name, max_length=max_length)


def _reject_unknown(obj: Mapping[str, Any], allowed: frozenset[str], field_name: str) -> None:
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise DescriptorError(
            f"{field_name} has unknown field(s): {', '.join(unknown)}",
            details={"field": field_name, "unknown": unknown, "allowed": sorted(allowed)},
        )


def _require_list(value: Any, field_name: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise DescriptorError(f"{field_name} must be an array", details={"field": field_name})
    return value


def _validate_string_list(value: Any, field_name: str, *, max_length: int = 512) -> tuple[str, ...]:
    items = _require_list(value, field_name)
    result: list[str] = []
    for index, item in enumerate(items):
        result.append(_require_string(item, f"{field_name}[{index}]", max_length=max_length))
    if len(set(result)) != len(result):
        raise DescriptorError(f"{field_name} contains duplicate entries", details={"field": field_name})
    return tuple(result)


def _validate_registration_id(value: Any, field_name: str) -> str:
    text = _require_string(value, field_name, max_length=512)
    if text != text.strip():
        raise DescriptorError(f"{field_name} must not have surrounding whitespace", details={"field": field_name})
    return text


def _validate_json_value(value: Any, field_name: str) -> Any:
    try:
        canonical_json(value)
    except DescriptorError as exc:
        raise DescriptorError(f"{field_name} must be finite JSON data: {exc}", details={"field": field_name}) from exc
    return value


@dataclass(frozen=True)
class Target:
    game_id: str
    game_version: VersionRange
    engine_version: str
    pak_version: str

    def canonical(self) -> dict[str, str]:
        return {
            "gameId": self.game_id,
            "gameVersion": self.game_version.canonical(),
            "engineVersion": self.engine_version,
            "pakVersion": self.pak_version,
        }


@dataclass(frozen=True)
class Dependency:
    mod_id: str
    version: VersionRange
    kind: str

    def canonical(self) -> dict[str, str]:
        return {"id": self.mod_id, "version": self.version.canonical(), "kind": self.kind}


@dataclass(frozen=True)
class Incompatibility:
    mod_id: str
    version: VersionRange
    reason: str | None = None

    def canonical(self) -> dict[str, str | None]:
        return {"id": self.mod_id, "version": self.version.canonical(), "reason": self.reason}


@dataclass(frozen=True)
class Registration:
    registration_id: str
    kind: str | None = None
    detail: Any = None

    def canonical(self) -> dict[str, Any]:
        return {"id": self.registration_id, "kind": self.kind, "detail": self.detail}


@dataclass(frozen=True)
class Patch:
    target: str
    op: str
    value: Any
    behavior: str

    def canonical(self) -> dict[str, Any]:
        return {"target": self.target, "op": self.op, "value": self.value, "behavior": self.behavior}


@dataclass(frozen=True)
class ModDescriptor:
    mod_id: str
    name: str
    version: SemVer
    target: Target
    artifact_sha256: str
    build: str | None = None
    description: str | None = None
    authors: tuple[str, ...] = ()
    license: str | None = None
    artifact_size: int | None = None
    dependencies: tuple[Dependency, ...] = ()
    incompatibilities: tuple[Incompatibility, ...] = ()
    load_after: tuple[str, ...] = ()
    load_before: tuple[str, ...] = ()
    registrations: tuple[Registration, ...] = ()
    patches: tuple[Patch, ...] = ()
    exclusive_groups: tuple[str, ...] = ()
    required_features: tuple[str, ...] = ()
    extensions: Mapping[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.mod_id

    @property
    def version_text(self) -> str:
        return self.version.text

    def canonical_payload(self) -> dict[str, Any]:
        dependencies = sorted((dep.canonical() for dep in self.dependencies), key=canonical_json)
        incompatibilities = sorted((inc.canonical() for inc in self.incompatibilities), key=canonical_json)
        registrations = sorted(
            (reg.canonical() for reg in self.registrations),
            key=lambda item: (item["id"].casefold(), item["id"]),
        )
        patches = sorted(
            (patch.canonical() for patch in self.patches),
            key=lambda item: (
                item["target"],
                _PATCH_OPS.index(item["op"]),
                canonical_json(item["value"]),
                item["behavior"],
            ),
        )
        artifact: dict[str, Any] = {"sha256": self.artifact_sha256}
        if self.artifact_size is not None:
            artifact["size"] = self.artifact_size
        return {
            "descriptorVersion": DESCRIPTOR_VERSION,
            "id": self.mod_id,
            "name": self.name,
            "version": self.version.text,
            "build": self.build,
            "description": self.description,
            "authors": list(self.authors),
            "license": self.license,
            "target": self.target.canonical(),
            "artifact": artifact,
            "dependencies": dependencies,
            "incompatibilities": incompatibilities,
            "loadAfter": sorted(self.load_after),
            "loadBefore": sorted(self.load_before),
            "registrations": registrations,
            "patches": patches,
            "exclusiveGroups": sorted(self.exclusive_groups),
            "requiredFeatures": sorted(self.required_features),
            "extensions": self.extensions,
        }

    def descriptor_sha256(self) -> str:
        return sha256_text(canonical_json(self.canonical_payload()))


# ---------------------------------------------------------------------------
# Descriptor parsing/validation
# ---------------------------------------------------------------------------


def _check_depth(value: Any, depth: int = 0) -> None:
    if depth > MAX_JSON_DEPTH:
        raise DescriptorError(
            f"descriptor JSON nesting exceeds {MAX_JSON_DEPTH}",
            details={"maxDepth": MAX_JSON_DEPTH},
        )
    if isinstance(value, Mapping):
        for item in value.values():
            _check_depth(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check_depth(item, depth + 1)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise DescriptorError(
                f"descriptor JSON contains duplicate key {key!r}",
                code="DESCRIPTOR_DUPLICATE_KEY",
                details={"key": key},
            )
        result[key] = value
    return result


def _reject_json_constant(value: str) -> None:
    raise DescriptorError(
        f"descriptor JSON contains a non-finite constant: {value}",
        code="DESCRIPTOR_INVALID_JSON",
        details={"constant": value},
    )


def load_descriptor_json(data: str | bytes) -> ModDescriptor:
    """Parse UTF-8 JSON text/bytes with strict duplicate-key and depth checks."""

    if isinstance(data, bytes):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DescriptorError(
                f"descriptor is not valid UTF-8: {exc}",
                code="DESCRIPTOR_INVALID_UTF8",
            ) from exc
    elif isinstance(data, str):
        text = data
    else:
        raise DescriptorError("descriptor JSON input must be str or bytes")
    if text.startswith("\ufeff"):
        raise DescriptorError(
            "descriptor must be UTF-8 without BOM",
            code="DESCRIPTOR_INVALID_UTF8",
        )
    try:
        byte_length = len(text.encode("utf-8"))
    except UnicodeEncodeError as exc:  # pragma: no cover - defensive
        raise DescriptorError(f"descriptor is not encodable as UTF-8: {exc}") from exc
    if byte_length > MAX_DESCRIPTOR_BYTES:
        raise DescriptorError(
            f"descriptor exceeds {MAX_DESCRIPTOR_BYTES} bytes",
            details={"bytes": byte_length, "maxBytes": MAX_DESCRIPTOR_BYTES},
        )
    try:
        raw = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_json_constant,
        )
    except DescriptorError:
        raise
    except json.JSONDecodeError as exc:
        raise DescriptorError(f"descriptor is not valid JSON: {exc}", code="DESCRIPTOR_INVALID_JSON") from exc
    _check_depth(raw)
    if not isinstance(raw, Mapping):
        raise DescriptorError("descriptor root must be a JSON object")
    return validate_descriptor(raw)


def load_descriptor_file(path: str | Path) -> ModDescriptor:
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError as exc:
        raise DescriptorError(f"cannot stat descriptor file: {exc}", code="DESCRIPTOR_IO") from exc
    if size > MAX_DESCRIPTOR_BYTES:
        raise DescriptorError(
            f"descriptor exceeds {MAX_DESCRIPTOR_BYTES} bytes",
            details={"bytes": size, "maxBytes": MAX_DESCRIPTOR_BYTES},
        )
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        raise DescriptorError(f"cannot read descriptor file: {exc}", code="DESCRIPTOR_IO") from exc
    return load_descriptor_json(data)


def load_descriptor(raw: ModDescriptor | Mapping[str, Any] | str | bytes) -> ModDescriptor:
    if isinstance(raw, ModDescriptor):
        return raw
    if isinstance(raw, (str, bytes)):
        return load_descriptor_json(raw)
    if isinstance(raw, Mapping):
        return validate_descriptor(raw)
    raise DescriptorError(f"unsupported descriptor input type: {type(raw).__name__}")


def validate_descriptor(raw: Mapping[str, Any]) -> ModDescriptor:
    if not isinstance(raw, Mapping):
        raise DescriptorError("descriptor must be an object")

    physical = sorted(set(raw) & PHYSICAL_CONTAINER_FIELDS)
    if physical:
        raise PhysicalContainerError(
            "physical .g2mod ZIP container field(s) are not consumed by the offline SDK: "
            + ", ".join(physical)
            + "; use artifact.sha256 in the offline descriptor and the separate ZIP spec for files/payloads",
            details={"fields": physical, "offlineField": "artifact.sha256", "spec": "g2mod-physical-zip-v1"},
        )

    _reject_unknown(raw, DESCRIPTOR_FIELDS, "descriptor")

    required = ("descriptorVersion", "id", "name", "version", "target", "artifact")
    missing = [key for key in required if key not in raw]
    if missing:
        raise DescriptorError(
            "descriptor is missing required field(s): " + ", ".join(missing),
            code="DESCRIPTOR_MISSING_FIELD",
            details={"missing": missing},
        )

    version_value = raw["descriptorVersion"]
    if isinstance(version_value, bool) or not isinstance(version_value, int) or version_value != DESCRIPTOR_VERSION:
        raise DescriptorError(
            f"unsupported descriptorVersion {version_value!r}; supported: {DESCRIPTOR_VERSION}",
            code="DESCRIPTOR_VERSION_UNSUPPORTED",
            details={"supported": DESCRIPTOR_VERSION, "actual": version_value},
        )

    mod_id = validate_mod_id(raw["id"])
    name = _require_string(raw["name"], "name", max_length=200)
    version = SemVer.parse(raw["version"], field_name="version")
    build = _optional_string(raw.get("build"), "build", max_length=64)
    description = _optional_string(raw.get("description"), "description", max_length=4000)
    license_text = _optional_string(raw.get("license"), "license", max_length=200)

    authors_raw = _require_list(raw.get("authors"), "authors")
    authors = tuple(
        _require_string(item, f"authors[{index}]", max_length=128)
        for index, item in enumerate(authors_raw)
    )

    target_raw = _require_object(raw["target"], "target")
    _reject_unknown(
        target_raw,
        frozenset({"gameId", "gameVersion", "engineVersion", "pakVersion"}),
        "target",
    )
    missing_target = [key for key in ("gameId", "gameVersion", "engineVersion", "pakVersion") if key not in target_raw]
    if missing_target:
        raise DescriptorError(
            "target is missing required field(s): " + ", ".join(missing_target),
            code="DESCRIPTOR_MISSING_FIELD",
            details={"missing": missing_target, "field": "target"},
        )
    target = Target(
        game_id=_require_string(target_raw["gameId"], "target.gameId", max_length=128),
        game_version=VersionRange.parse(target_raw["gameVersion"], field_name="target.gameVersion"),
        engine_version=_require_string(target_raw["engineVersion"], "target.engineVersion", max_length=32),
        pak_version=_require_string(target_raw["pakVersion"], "target.pakVersion", max_length=32),
    )

    artifact_raw = _require_object(raw["artifact"], "artifact")
    _reject_unknown(artifact_raw, frozenset({"sha256", "size"}), "artifact")
    if "sha256" not in artifact_raw:
        raise DescriptorError(
            "artifact is missing required field sha256",
            code="DESCRIPTOR_MISSING_FIELD",
            details={"missing": ["sha256"], "field": "artifact"},
        )
    artifact_sha = artifact_raw["sha256"]
    if not isinstance(artifact_sha, str) or not _SHA256_RE.fullmatch(artifact_sha):
        raise DescriptorError(
            "artifact.sha256 must be 64 lowercase hexadecimal characters",
            details={"field": "artifact.sha256", "value": artifact_sha},
        )
    if artifact_sha == _PLACEHOLDER_HASH:
        raise DescriptorError(
            "artifact.sha256 must not be the all-zero placeholder",
            code="ARTIFACT_HASH_PLACEHOLDER",
            details={"field": "artifact.sha256"},
        )
    artifact_size = artifact_raw.get("size")
    if artifact_size is not None:
        if isinstance(artifact_size, bool) or not isinstance(artifact_size, int) or artifact_size < 0:
            raise DescriptorError(
                "artifact.size must be a non-negative integer",
                details={"field": "artifact.size", "value": artifact_size},
            )

    dependencies_raw = _require_list(raw.get("dependencies"), "dependencies")
    dependencies: list[Dependency] = []
    seen_dependency_ids: set[str] = set()
    for index, item in enumerate(dependencies_raw):
        field_name = f"dependencies[{index}]"
        obj = _require_object(item, field_name)
        _reject_unknown(obj, frozenset({"id", "version", "kind"}), field_name)
        for key in ("id", "version", "kind"):
            if key not in obj:
                raise DescriptorError(
                    f"{field_name} is missing {key}",
                    code="DESCRIPTOR_MISSING_FIELD",
                    details={"field": field_name, "missing": [key]},
                )
        dep_id = validate_mod_id(obj["id"], field_name=f"{field_name}.id")
        if dep_id == mod_id:
            raise DescriptorError(
                f"{field_name} must not depend on the mod itself",
                code="DESCRIPTOR_SELF_DEPENDENCY",
                details={"modId": mod_id},
            )
        if dep_id in seen_dependency_ids:
            raise DescriptorError(
                f"duplicate dependency id {dep_id!r}",
                details={"field": field_name, "dependencyId": dep_id},
            )
        seen_dependency_ids.add(dep_id)
        kind = obj["kind"]
        if kind not in ("required", "optional"):
            raise DescriptorError(
                f"{field_name}.kind must be 'required' or 'optional'",
                details={"field": f"{field_name}.kind", "value": kind},
            )
        dependencies.append(
            Dependency(
                mod_id=dep_id,
                version=VersionRange.parse(obj["version"], field_name=f"{field_name}.version"),
                kind=kind,
            )
        )

    incompatibilities_raw = _require_list(raw.get("incompatibilities"), "incompatibilities")
    incompatibilities: list[Incompatibility] = []
    for index, item in enumerate(incompatibilities_raw):
        field_name = f"incompatibilities[{index}]"
        obj = _require_object(item, field_name)
        _reject_unknown(obj, frozenset({"id", "version", "reason"}), field_name)
        for key in ("id", "version"):
            if key not in obj:
                raise DescriptorError(
                    f"{field_name} is missing {key}",
                    code="DESCRIPTOR_MISSING_FIELD",
                    details={"field": field_name, "missing": [key]},
                )
        inc_id = validate_mod_id(obj["id"], field_name=f"{field_name}.id")
        if inc_id == mod_id:
            raise DescriptorError(
                f"{field_name} must not declare incompatibility with itself",
                code="DESCRIPTOR_SELF_INCOMPATIBILITY",
                details={"modId": mod_id},
            )
        incompatibilities.append(
            Incompatibility(
                mod_id=inc_id,
                version=VersionRange.parse(obj["version"], field_name=f"{field_name}.version"),
                reason=_optional_string(obj.get("reason"), f"{field_name}.reason", max_length=400),
            )
        )

    load_after = _validate_string_list(raw.get("loadAfter"), "loadAfter", max_length=128)
    load_before = _validate_string_list(raw.get("loadBefore"), "loadBefore", max_length=128)
    for field_name, values in (("loadAfter", load_after), ("loadBefore", load_before)):
        for value in values:
            validate_mod_id(value, field_name=f"{field_name} entry")
            if value == mod_id:
                raise DescriptorError(
                    f"{field_name} must not reference the mod itself",
                    code="DESCRIPTOR_SELF_ORDER",
                    details={"modId": mod_id},
                )
    overlap = set(load_after) & set(load_before)
    if overlap:
        raise DescriptorError(
            "loadAfter and loadBefore cannot reference the same mod: " + ", ".join(sorted(overlap)),
            code="DESCRIPTOR_ORDER_CONTRADICTION",
            details={"modIds": sorted(overlap)},
        )

    registrations_raw = _require_list(raw.get("registrations"), "registrations")
    registrations: list[Registration] = []
    seen_registrations: set[str] = set()
    for index, item in enumerate(registrations_raw):
        field_name = f"registrations[{index}]"
        if isinstance(item, str):
            registration = Registration(registration_id=_validate_registration_id(item, field_name))
        else:
            obj = _require_object(item, field_name)
            _reject_unknown(obj, frozenset({"id", "kind", "detail"}), field_name)
            if "id" not in obj:
                raise DescriptorError(
                    f"{field_name} is missing id",
                    code="DESCRIPTOR_MISSING_FIELD",
                    details={"field": field_name, "missing": ["id"]},
                )
            registration = Registration(
                registration_id=_validate_registration_id(obj["id"], f"{field_name}.id"),
                kind=_optional_string(obj.get("kind"), f"{field_name}.kind", max_length=64),
                detail=_validate_json_value(obj.get("detail"), f"{field_name}.detail"),
            )
        key = registration.registration_id.casefold()
        if key in seen_registrations:
            raise DescriptorError(
                f"duplicate registration id {registration.registration_id!r} in one mod (case-insensitive)",
                code="DESCRIPTOR_DUPLICATE_REGISTRATION",
                details={"registrationId": registration.registration_id},
            )
        seen_registrations.add(key)
        registrations.append(registration)

    patches_raw = _require_list(raw.get("patches"), "patches")
    patches: list[Patch] = []
    for index, item in enumerate(patches_raw):
        field_name = f"patches[{index}]"
        obj = _require_object(item, field_name)
        _reject_unknown(obj, frozenset({"target", "op", "value", "behavior"}), field_name)
        for key in ("target", "op", "value"):
            if key not in obj:
                raise DescriptorError(
                    f"{field_name} is missing {key}",
                    code="DESCRIPTOR_MISSING_FIELD",
                    details={"field": field_name, "missing": [key]},
                )
        patch_target = _require_string(obj["target"], f"{field_name}.target", max_length=512)
        op = obj["op"]
        if op not in _PATCH_OPS:
            raise DescriptorError(
                f"{field_name}.op must be one of {list(_PATCH_OPS)}",
                details={"field": f"{field_name}.op", "value": op},
            )
        value = _validate_json_value(obj["value"], f"{field_name}.value")
        if op in ("add", "multiply"):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise DescriptorError(
                    f"{field_name}.value must be a finite number for op {op!r}",
                    details={"field": f"{field_name}.value", "op": op},
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise DescriptorError(
                    f"{field_name}.value must be finite for op {op!r}",
                    details={"field": f"{field_name}.value", "op": op},
                )
        expected_behavior = _PATCH_BEHAVIOR_BY_OP[op]
        behavior = obj.get("behavior")
        if behavior is None:
            behavior = expected_behavior
        elif behavior != expected_behavior:
            raise DescriptorError(
                f"{field_name}.behavior must be {expected_behavior!r} for op {op!r}",
                details={"field": f"{field_name}.behavior", "expected": expected_behavior, "value": behavior},
            )
        patches.append(Patch(target=patch_target, op=op, value=value, behavior=behavior))

    exclusive_groups_raw = _require_list(raw.get("exclusiveGroups"), "exclusiveGroups")
    exclusive_groups = _validate_string_list(exclusive_groups_raw, "exclusiveGroups", max_length=128)

    required_features_raw = _require_list(raw.get("requiredFeatures"), "requiredFeatures")
    required_features = _validate_string_list(required_features_raw, "requiredFeatures", max_length=64)
    unsupported = sorted(set(required_features) - SUPPORTED_FEATURES)
    if unsupported:
        raise DescriptorError(
            "descriptor requires unsupported feature(s): " + ", ".join(unsupported),
            code="UNSUPPORTED_FEATURE",
            details={"unsupported": unsupported, "supported": sorted(SUPPORTED_FEATURES)},
        )

    extensions_raw = raw.get("extensions")
    if extensions_raw is None:
        extensions: dict[str, Any] = {}
    else:
        extensions = dict(_require_object(extensions_raw, "extensions"))
        _validate_json_value(extensions, "extensions")

    return ModDescriptor(
        mod_id=mod_id,
        name=name,
        version=version,
        build=build,
        description=description,
        authors=authors,
        license=license_text,
        target=target,
        artifact_sha256=artifact_sha,
        artifact_size=artifact_size,
        dependencies=tuple(dependencies),
        incompatibilities=tuple(incompatibilities),
        load_after=load_after,
        load_before=load_before,
        registrations=tuple(registrations),
        patches=tuple(patches),
        exclusive_groups=exclusive_groups,
        required_features=required_features,
        extensions=extensions,
    )


# ---------------------------------------------------------------------------
# Profile and plan objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExclusiveGroupRule:
    group_id: str
    winner: str
    reason: str | None = None
    members: tuple[str, ...] = ()


@dataclass(frozen=True)
class Profile:
    profile_id: str = "default"
    game_id: str = SUPPORTED_GAME_ID
    game_version: str = "1.0.52"
    preferred_order: tuple[str, ...] = ()
    exclusive_groups: tuple[ExclusiveGroupRule, ...] = ()
    patch_base_values: Mapping[str, float] = field(default_factory=dict)
    acknowledge_optional: bool = False


@dataclass(frozen=True)
class SelectedMod:
    mod_id: str
    version: str
    build: str | None
    artifact_sha256: str
    descriptor_sha256: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.mod_id,
            "version": self.version,
            "build": self.build,
            "artifactSha256": self.artifact_sha256,
            "descriptorSha256": self.descriptor_sha256,
        }


@dataclass(frozen=True)
class ResolutionPlan:
    profile_id: str
    game_id: str
    game_version: str
    selected: tuple[SelectedMod, ...]
    order: tuple[str, ...]
    edges: tuple[tuple[str, str], ...]
    exclusive_decisions: tuple[dict[str, Any], ...]
    registrations: tuple[dict[str, Any], ...]
    patches: tuple[dict[str, Any], ...]
    warnings: tuple[dict[str, Any], ...]
    requires_acknowledgement: bool
    lock: dict[str, Any]

    @property
    def fingerprint(self) -> str:
        return self.lock["fingerprint"]

    @property
    def selected_ids(self) -> tuple[str, ...]:
        return tuple(item.mod_id for item in self.selected)


# ---------------------------------------------------------------------------
# Resolution helpers
# ---------------------------------------------------------------------------


def _normalise_profile(profile: Profile) -> tuple[Profile, SemVer, tuple[ExclusiveGroupRule, ...], dict[str, float]]:
    if not isinstance(profile, Profile):
        raise TypeError("profile must be a Profile")
    profile_id = _require_string(profile.profile_id, "profile.profile_id", max_length=128)
    game_id = _require_string(profile.game_id, "profile.game_id", max_length=128)
    if game_id != SUPPORTED_GAME_ID:
        raise TargetError(
            f"unsupported game id {game_id!r}; the offline v1 SDK targets {SUPPORTED_GAME_ID!r} only",
            details={"supported": SUPPORTED_GAME_ID, "actual": game_id},
        )
    game_version = SemVer.parse(profile.game_version, field_name="profile.game_version")

    preferred: list[str] = []
    for index, mod_id in enumerate(profile.preferred_order):
        preferred.append(validate_mod_id(mod_id, field_name=f"profile.preferred_order[{index}]"))
    if len(set(preferred)) != len(preferred):
        raise DescriptorError(
            "profile.preferred_order contains duplicate ids",
            code="PROFILE_INVALID",
            details={"field": "profile.preferred_order"},
        )

    rules: list[ExclusiveGroupRule] = []
    seen_groups: set[str] = set()
    for index, rule in enumerate(profile.exclusive_groups):
        if not isinstance(rule, ExclusiveGroupRule):
            raise DescriptorError(
                f"profile.exclusive_groups[{index}] must be an ExclusiveGroupRule",
                code="PROFILE_INVALID",
                details={"field": f"profile.exclusive_groups[{index}]"},
            )
        group_id = _require_string(rule.group_id, f"profile.exclusive_groups[{index}].group_id", max_length=128)
        winner = validate_mod_id(rule.winner, field_name=f"profile.exclusive_groups[{index}].winner")
        reason = _optional_string(rule.reason, f"profile.exclusive_groups[{index}].reason", max_length=400)
        members: list[str] = []
        for member_index, member in enumerate(rule.members or ()):
            members.append(
                validate_mod_id(
                    member,
                    field_name=f"profile.exclusive_groups[{index}].members[{member_index}]",
                )
            )
        if len(set(members)) != len(members):
            raise DescriptorError(
                f"exclusive group rule {group_id!r} has duplicate members",
                code="PROFILE_INVALID",
                details={"groupId": group_id},
            )
        if members and winner not in members:
            raise DescriptorError(
                f"exclusive group rule {group_id!r} winner {winner!r} must be listed in its explicit members",
                code="PROFILE_INVALID",
                details={"groupId": group_id, "winner": winner, "members": members},
            )
        if group_id in seen_groups:
            raise DescriptorError(
                f"duplicate exclusive group rule {group_id!r}",
                code="PROFILE_INVALID",
                details={"groupId": group_id},
            )
        seen_groups.add(group_id)
        rules.append(
            ExclusiveGroupRule(group_id=group_id, winner=winner, reason=reason, members=tuple(members))
        )

    if profile.patch_base_values is None:
        raw_base_values: Mapping[str, Any] = {}
    elif isinstance(profile.patch_base_values, Mapping):
        raw_base_values = profile.patch_base_values
    else:
        raise DescriptorError(
            "profile.patch_base_values must be an object",
            code="PROFILE_INVALID",
            details={"field": "profile.patch_base_values"},
        )
    base_values: dict[str, float] = {}
    for target, value in dict(raw_base_values).items():
        target_name = _require_string(target, "profile.patch_base_values key", max_length=512)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise DescriptorError(
                "profile.patch_base_values values must be numbers",
                code="PROFILE_INVALID",
                details={"target": target_name, "value": value},
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise DescriptorError(
                "profile.patch_base_values values must be finite",
                code="PROFILE_INVALID",
                details={"target": target_name},
            )
        base_values[target_name] = value

    return (
        Profile(
            profile_id=profile_id,
            game_id=game_id,
            game_version=profile.game_version,
            preferred_order=tuple(preferred),
            exclusive_groups=tuple(rules),
            patch_base_values=base_values,
            acknowledge_optional=bool(profile.acknowledge_optional),
        ),
        game_version,
        tuple(rules),
        base_values,
    )


def _provenance(desc: ModDescriptor) -> dict[str, Any]:
    return {
        "modId": desc.mod_id,
        "version": desc.version.text,
        "build": desc.build,
        "artifactSha256": desc.artifact_sha256,
        "descriptorSha256": desc.descriptor_sha256(),
    }


def _group_decisions(
    by_id: Mapping[str, ModDescriptor],
    rules: Sequence[ExclusiveGroupRule],
) -> tuple[dict[str, str], list[dict[str, Any]], list[dict[str, Any]]]:
    rule_by_group = {rule.group_id: rule for rule in rules}
    members_by_group: dict[str, list[str]] = {}
    for mod_id in sorted(by_id):
        for group_id in by_id[mod_id].exclusive_groups:
            members_by_group.setdefault(group_id, []).append(mod_id)
    # A profile may also declare the group membership explicitly (A/B pair),
    # which is unioned with any descriptor-level exclusiveGroups declarations.
    for rule in rules:
        active_members = [member for member in rule.members if member in by_id]
        if not active_members:
            continue
        bucket = members_by_group.setdefault(rule.group_id, [])
        for member in active_members:
            if member not in bucket:
                bucket.append(member)

    excluded: dict[str, str] = {}
    decisions: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for group_id in sorted(members_by_group):
        members = sorted(members_by_group[group_id])
        rule = rule_by_group.get(group_id)
        if rule is not None and rule.winner not in members:
            raise ExclusiveGroupError(
                f"exclusive group {group_id!r} winner {rule.winner!r} is not among its selected members",
                details={
                    "code": "EXCLUSIVE_WINNER_NOT_MEMBER",
                    "groupId": group_id,
                    "winner": rule.winner,
                    "members": members,
                },
            )
        if len(members) <= 1:
            if rule is not None:
                decisions.append(
                    {
                        "groupId": group_id,
                        "winner": rule.winner,
                        "members": members,
                        "excluded": [],
                        "excludedProvenance": [],
                        "reason": rule.reason,
                    }
                )
            continue
        if rule is None:
            raise ExclusiveGroupError(
                f"exclusive group {group_id!r} has multiple selected members and needs an explicit winner",
                details={
                    "code": "EXCLUSIVE_WINNER_REQUIRED",
                    "groupId": group_id,
                    "members": members,
                    "hint": "add Profile(exclusive_groups=(ExclusiveGroupRule(...),))",
                },
            )
        losers = [member for member in members if member != rule.winner]
        for loser in losers:
            excluded[loser] = group_id
        decisions.append(
            {
                "groupId": group_id,
                "winner": rule.winner,
                "members": members,
                "excluded": losers,
                "excludedProvenance": [_provenance(by_id[loser]) for loser in losers],
                "reason": rule.reason,
            }
        )

    for group_id in sorted(set(rule_by_group) - set(members_by_group)):
        warnings.append(
            {
                "code": "EXCLUSIVE_GROUP_ABSENT",
                "groupId": group_id,
                "winner": rule_by_group[group_id].winner,
            }
        )

    for decision in decisions:
        winner = decision["winner"]
        if winner in excluded:
            raise ExclusiveGroupError(
                f"exclusive winner {winner!r} for group {decision['groupId']!r} is excluded by group {excluded[winner]!r}",
                details={
                    "code": "EXCLUSIVE_WINNER_EXCLUDED",
                    "groupId": decision["groupId"],
                    "winner": winner,
                    "excludedBy": excluded[winner],
                },
            )

    decisions.sort(key=lambda item: item["groupId"])
    return excluded, decisions, warnings


def _find_cycle(adjacency: Mapping[str, Sequence[str]], remaining: set[str]) -> list[str] | None:
    colour: dict[str, int] = {}
    stack: list[str] = []
    index: dict[str, int] = {}

    def visit(node: str) -> list[str] | None:
        colour[node] = 1
        index[node] = len(stack)
        stack.append(node)
        for neighbour in sorted(adjacency.get(node, ())):
            if neighbour not in remaining:
                continue
            if colour.get(neighbour, 0) == 0:
                found = visit(neighbour)
                if found is not None:
                    return found
            elif colour.get(neighbour) == 1:
                return stack[index[neighbour] :] + [neighbour]
        colour[node] = 2
        stack.pop()
        return None

    for node in sorted(remaining):
        if colour.get(node, 0) == 0:
            found = visit(node)
            if found is not None:
                return found
    return None


def _topological_order(
    by_id: Mapping[str, ModDescriptor],
    kept: set[str],
    preferred_order: Sequence[str],
    warnings: list[dict[str, Any]],
) -> tuple[list[str], list[tuple[str, str]]]:
    edge_set: set[tuple[str, str]] = set()
    for mod_id, desc in by_id.items():
        if mod_id not in kept:
            continue
        for dependency in desc.dependencies:
            if dependency.kind == "required" and dependency.mod_id in kept:
                edge_set.add((dependency.mod_id, mod_id))
        for target in desc.load_after:
            if target in kept:
                edge_set.add((target, mod_id))
        for target in desc.load_before:
            if target in kept:
                edge_set.add((mod_id, target))

    adjacency: dict[str, list[str]] = {mod_id: [] for mod_id in kept}
    indegree: dict[str, int] = {mod_id: 0 for mod_id in kept}
    for before, after in sorted(edge_set):
        adjacency[before].append(after)
        indegree[after] += 1
    for values in adjacency.values():
        values.sort()

    preference = {
        mod_id: index
        for index, mod_id in enumerate(preferred_order)
        if mod_id in kept
    }
    for mod_id in preferred_order:
        if mod_id not in kept:
            warnings.append(
                {
                    "code": "ORDER_PREFERENCE_UNKNOWN",
                    "modId": mod_id,
                    "reason": "preferred id is not active after dependency/exclusive resolution",
                }
            )

    def priority(mod_id: str) -> tuple[int, str]:
        return (preference.get(mod_id, len(preference)), mod_id)

    ready: list[tuple[tuple[int, str], str]] = [
        (priority(mod_id), mod_id) for mod_id in kept if indegree[mod_id] == 0
    ]
    heapq.heapify(ready)
    order: list[str] = []
    while ready:
        _, mod_id = heapq.heappop(ready)
        order.append(mod_id)
        for neighbour in adjacency[mod_id]:
            indegree[neighbour] -= 1
            if indegree[neighbour] == 0:
                heapq.heappush(ready, (priority(neighbour), neighbour))

    if len(order) != len(kept):
        remaining = kept - set(order)
        cycle = _find_cycle(adjacency, remaining)
        cycle_edges: list[list[str]] = []
        if cycle:
            cycle_edges = [[cycle[index], cycle[index + 1]] for index in range(len(cycle) - 1)]
        raise CycleError(
            "dependency/order cycle detected: " + (" -> ".join(cycle) if cycle else ", ".join(sorted(remaining))),
            details={"cycle": cycle or [], "edges": cycle_edges, "remaining": sorted(remaining)},
        )

    return order, sorted(edge_set)


def _dependency_problems(
    by_id: Mapping[str, ModDescriptor],
    kept: set[str],
    excluded: Mapping[str, str],
    warnings: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str], bool]:
    required_reverse: dict[str, set[str]] = {}
    for mod_id in kept:
        for dependency in by_id[mod_id].dependencies:
            if dependency.kind == "required":
                required_reverse.setdefault(dependency.mod_id, set()).add(mod_id)

    def downstream(seed: str) -> set[str]:
        seen: set[str] = set()
        stack = [seed]
        while stack:
            current = stack.pop()
            for dependent in required_reverse.get(current, ()):
                if dependent not in seen:
                    seen.add(dependent)
                    stack.append(dependent)
        return seen

    problems: list[dict[str, Any]] = []
    affected: set[str] = set()
    acknowledgement_needed = False

    for mod_id in sorted(kept):
        for dependency in by_id[mod_id].dependencies:
            dep_id = dependency.mod_id
            if dependency.kind == "required":
                if dep_id not in by_id:
                    problems.append(
                        {
                            "code": "DEPENDENCY_MISSING",
                            "modId": mod_id,
                            "dependencyId": dep_id,
                            "constraint": dependency.version.text,
                        }
                    )
                    affected.add(mod_id)
                    affected |= downstream(mod_id)
                    continue
                if dep_id in excluded:
                    problems.append(
                        {
                            "code": "DEPENDENCY_EXCLUDED_BY_GROUP",
                            "modId": mod_id,
                            "dependencyId": dep_id,
                            "constraint": dependency.version.text,
                            "excludedByGroup": excluded[dep_id],
                        }
                    )
                    affected.add(mod_id)
                    affected |= downstream(mod_id)
                    continue
                actual = by_id[dep_id].version
                if not dependency.version.matches(actual):
                    problems.append(
                        {
                            "code": "VERSION_UNSATISFIED",
                            "modId": mod_id,
                            "dependencyId": dep_id,
                            "constraint": dependency.version.text,
                            "actualVersion": actual.text,
                        }
                    )
                    affected.add(mod_id)
                    affected |= downstream(mod_id)
                continue

            # optional dependencies never block; they warn.
            if dep_id not in by_id:
                warnings.append(
                    {
                        "code": "OPTIONAL_DEPENDENCY_ABSENT",
                        "modId": mod_id,
                        "dependencyId": dep_id,
                        "constraint": dependency.version.text,
                    }
                )
            elif dep_id in excluded:
                warnings.append(
                    {
                        "code": "OPTIONAL_DEPENDENCY_EXCLUDED",
                        "modId": mod_id,
                        "dependencyId": dep_id,
                        "constraint": dependency.version.text,
                        "excludedByGroup": excluded[dep_id],
                    }
                )
            elif not dependency.version.matches(by_id[dep_id].version):
                warnings.append(
                    {
                        "code": "OPTIONAL_DEPENDENCY_UNSATISFIED",
                        "modId": mod_id,
                        "dependencyId": dep_id,
                        "constraint": dependency.version.text,
                        "actualVersion": by_id[dep_id].version.text,
                    }
                )
                acknowledgement_needed = True

    problems.sort(key=canonical_json)
    warnings.sort(key=canonical_json)
    return problems, affected, acknowledgement_needed


def _target_problems(
    by_id: Mapping[str, ModDescriptor],
    kept: set[str],
    profile: Profile,
    game_version: SemVer,
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    for mod_id in sorted(kept):
        desc = by_id[mod_id]
        if desc.target.game_id != profile.game_id:
            problems.append(
                {
                    "code": "TARGET_GAME_ID_MISMATCH",
                    "modId": mod_id,
                    "expected": profile.game_id,
                    "actual": desc.target.game_id,
                }
            )
        if desc.target.engine_version != SUPPORTED_ENGINE_VERSION:
            problems.append(
                {
                    "code": "TARGET_ENGINE_UNSUPPORTED",
                    "modId": mod_id,
                    "supported": SUPPORTED_ENGINE_VERSION,
                    "actual": desc.target.engine_version,
                }
            )
        if desc.target.pak_version != SUPPORTED_PAK_VERSION:
            problems.append(
                {
                    "code": "TARGET_PAK_UNSUPPORTED",
                    "modId": mod_id,
                    "supported": SUPPORTED_PAK_VERSION,
                    "actual": desc.target.pak_version,
                }
            )
        if not desc.target.game_version.matches(game_version):
            problems.append(
                {
                    "code": "TARGET_GAME_VERSION_UNSATISFIED",
                    "modId": mod_id,
                    "constraint": desc.target.game_version.text,
                    "actualVersion": game_version.text,
                }
            )
    problems.sort(key=canonical_json)
    return problems


def _incompatibilities(
    by_id: Mapping[str, ModDescriptor],
    kept: set[str],
) -> list[dict[str, Any]]:
    conflicts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for mod_id in sorted(kept):
        for declaration in by_id[mod_id].incompatibilities:
            if declaration.mod_id not in kept:
                continue
            if not declaration.version.matches(by_id[declaration.mod_id].version):
                continue
            pair = tuple(sorted((mod_id, declaration.mod_id)))
            key = canonical_json(
                {"pair": pair, "reason": declaration.reason, "declaredBy": mod_id}
            )
            if key in seen:
                continue
            seen.add(key)
            conflicts.append(
                {
                    "mods": list(pair),
                    "declaredBy": mod_id,
                    "target": declaration.mod_id,
                    "constraint": declaration.version.text,
                    "actualVersion": by_id[declaration.mod_id].version.text,
                    "reason": declaration.reason,
                }
            )
    conflicts.sort(key=canonical_json)
    return conflicts


def _registration_plan(
    by_id: Mapping[str, ModDescriptor],
    order: Sequence[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    owners: dict[str, list[tuple[ModDescriptor, Registration]]] = {}
    for mod_id in order:
        desc = by_id[mod_id]
        for registration in desc.registrations:
            owners.setdefault(registration.registration_id.casefold(), []).append((desc, registration))

    conflicts: list[dict[str, Any]] = []
    for key in sorted(owners):
        entries = owners[key]
        if len(entries) > 1:
            conflicts.append(
                {
                    "registrationId": entries[0][1].registration_id,
                    "owners": [
                        {
                            **_provenance(desc),
                            "declaredId": registration.registration_id,
                            "kind": registration.kind,
                        }
                        for desc, registration in sorted(entries, key=lambda item: item[0].mod_id)
                    ],
                }
            )
    if conflicts:
        raise RegistrationConflictError(
            "registration id conflict(s): "
            + ", ".join(item["registrationId"] for item in conflicts),
            details={"conflicts": conflicts},
        )

    plan: list[dict[str, Any]] = []
    for key in sorted(owners):
        desc, registration = owners[key][0]
        plan.append(
            {
                "id": registration.registration_id,
                "kind": registration.kind,
                "detail": registration.detail,
                "provenance": _provenance(desc),
            }
        )
    plan.sort(key=lambda item: (item["id"].casefold(), item["id"]))
    return plan, []


def _patch_plan(
    by_id: Mapping[str, ModDescriptor],
    order: Sequence[str],
    base_values: Mapping[str, float],
) -> list[dict[str, Any]]:
    grouped: dict[str, list[tuple[ModDescriptor, Patch]]] = {}
    for mod_id in order:
        desc = by_id[mod_id]
        for patch in desc.patches:
            grouped.setdefault(patch.target, []).append((desc, patch))

    plans: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []

    for target in sorted(grouped):
        entries = grouped[target]
        entries.sort(
            key=lambda item: (
                item[0].mod_id,
                _PATCH_OPS.index(item[1].op),
                canonical_json(item[1].value),
            )
        )
        contributors = [
            {
                **_provenance(desc),
                "op": patch.op,
                "value": copy.deepcopy(patch.value),
                "behavior": patch.behavior,
            }
            for desc, patch in entries
        ]
        ops = {patch.op for _, patch in entries}

        if "replace" in ops:
            values = {canonical_json(patch.value) for _, patch in entries if patch.op == "replace"}
            if len(values) == 1 and ops == {"replace"}:
                first = next(patch.value for _, patch in entries)
                plans.append(
                    {
                        "target": target,
                        "behavior": "structural-replace",
                        "behaviorDescriptor": copy.deepcopy(BEHAVIOR_DESCRIPTORS["structural-replace"]),
                        "resolved": True,
                        "value": copy.deepcopy(first),
                        "contributors": contributors,
                    }
                )
            else:
                conflicts.append(
                    {
                        "target": target,
                        "code": "PATCH_REPLACE_EXCLUSIVE",
                        "message": "replace is exclusive and cannot mix with other operations or differing values",
                        "contributors": contributors,
                    }
                )
            continue

        if "set" in ops:
            if ops & {"add", "multiply"}:
                conflicts.append(
                    {
                        "target": target,
                        "code": "PATCH_ABSOLUTE_RELATIVE_MIX",
                        "message": "absolute set cannot mix with additive/multiplicative patches on the same target",
                        "contributors": contributors,
                    }
                )
                continue
            values = {canonical_json(patch.value) for _, patch in entries}
            if len(values) != 1:
                conflicts.append(
                    {
                        "target": target,
                        "code": "PATCH_SET_DIVERGENCE",
                        "message": "multiple absolute sets disagree on the same target",
                        "contributors": contributors,
                    }
                )
                continue
            first = entries[0][1].value
            plans.append(
                {
                    "target": target,
                    "behavior": "absolute-set",
                    "behaviorDescriptor": copy.deepcopy(BEHAVIOR_DESCRIPTORS["absolute-set"]),
                    "resolved": True,
                    "value": copy.deepcopy(first),
                    "contributors": contributors,
                }
            )
            continue

        adds = [(desc, patch) for desc, patch in entries if patch.op == "add"]
        multiplies = [(desc, patch) for desc, patch in entries if patch.op == "multiply"]
        if not adds and not multiplies:  # pragma: no cover - guarded by ops
            continue
        if adds and multiplies:
            behavior = "ordered-relative"
            merge_order = "base + sum(adds), then product(multiplies)"
        elif adds:
            behavior = "cumulative-add"
            merge_order = "sum"
        else:
            behavior = "cumulative-multiply"
            merge_order = "product"

        base = base_values.get(target)
        resolved = base is not None
        result: Any = None
        if resolved:
            result = base
            for _, patch in adds:
                result = result + patch.value
            for _, patch in multiplies:
                result = result * patch.value
            if isinstance(result, float) and not math.isfinite(result):
                conflicts.append(
                    {
                        "target": target,
                        "code": "PATCH_RESULT_NON_FINITE",
                        "message": "numeric patch evaluation produced a non-finite value",
                        "contributors": contributors,
                    }
                )
                continue
        plans.append(
            {
                "target": target,
                "behavior": behavior,
                "behaviorDescriptor": copy.deepcopy(BEHAVIOR_DESCRIPTORS[behavior]),
                "mergeOrder": merge_order,
                "resolved": resolved,
                "baseValue": base,
                "value": result,
                "contributors": contributors,
            }
        )

    if conflicts:
        conflicts.sort(key=canonical_json)
        raise PatchConflictError(
            "patch conflict(s) on target(s): " + ", ".join(item["target"] for item in conflicts),
            details={"conflicts": conflicts},
        )

    plans.sort(key=lambda item: item["target"])
    return plans


def _build_lock(
    profile: Profile,
    game_version: SemVer,
    order: Sequence[str],
    by_id: Mapping[str, ModDescriptor],
    decisions: Sequence[dict[str, Any]],
    registrations: Sequence[dict[str, Any]],
    patches: Sequence[dict[str, Any]],
    warnings: Sequence[dict[str, Any]],
    requires_acknowledgement: bool,
    used_base_values: Mapping[str, float],
) -> dict[str, Any]:
    selected = []
    for mod_id in order:
        desc = by_id[mod_id]
        selected.append(
            SelectedMod(
                mod_id=desc.mod_id,
                version=desc.version.text,
                build=desc.build,
                artifact_sha256=desc.artifact_sha256,
                descriptor_sha256=desc.descriptor_sha256(),
            ).as_dict()
        )
    kept_preferred = [mod_id for mod_id in profile.preferred_order if mod_id in order]
    body: dict[str, Any] = {
        "lockVersion": LOCK_VERSION,
        "profileId": profile.profile_id,
        "gameId": profile.game_id,
        "gameVersion": game_version.text,
        "preferredOrder": kept_preferred,
        "selected": copy.deepcopy(selected),
        "resolvedOrder": list(order),
        "exclusiveGroups": copy.deepcopy(list(decisions)),
        "registrations": copy.deepcopy(list(registrations)),
        "patches": copy.deepcopy(list(patches)),
        "warnings": copy.deepcopy(list(warnings)),
        "requiresAcknowledgement": requires_acknowledgement,
        "patchBaseValues": {key: used_base_values[key] for key in sorted(used_base_values)},
        "fingerprintAlgorithm": LOCK_FINGERPRINT_ALGORITHM,
    }
    fingerprint = sha256_text(canonical_json(body))
    lock = dict(body)
    lock["fingerprint"] = fingerprint
    return lock


def verify_lock_fingerprint(lock: Mapping[str, Any]) -> bool:
    if not isinstance(lock, Mapping):
        raise LockError("lock must be an object")
    actual = lock.get("fingerprint")
    if not isinstance(actual, str) or not actual:
        raise LockError("lock has no fingerprint", code="LOCK_FINGERPRINT_MISSING")
    lock_version = lock.get("lockVersion")
    if isinstance(lock_version, bool) or lock_version != LOCK_VERSION:
        raise LockError(
            f"unsupported lockVersion {lock_version!r}",
            code="LOCK_VERSION_UNSUPPORTED",
            details={"supported": LOCK_VERSION},
        )
    if lock.get("fingerprintAlgorithm") != LOCK_FINGERPRINT_ALGORITHM:
        raise LockError(
            "unsupported lock fingerprint algorithm",
            code="LOCK_FINGERPRINT_ALGORITHM_UNSUPPORTED",
            details={"actual": lock.get("fingerprintAlgorithm")},
        )
    body = dict(lock)
    body.pop("fingerprint", None)
    expected = sha256_text(canonical_json(body))
    if not hmac.compare_digest(actual, expected):
        raise LockError(
            "lock fingerprint mismatch",
            code="LOCK_FINGERPRINT_MISMATCH",
            details={"expected": expected, "actual": actual},
        )
    return True


# ---------------------------------------------------------------------------
# Public resolution entry point
# ---------------------------------------------------------------------------


def resolve_profile(
    descriptors: Iterable[ModDescriptor | Mapping[str, Any]],
    profile: Profile | None = None,
    **profile_kwargs: Any,
) -> ResolutionPlan:
    """Resolve a profile fully offline.

    The input is the set of *active* descriptors.  A repository may keep many
    versions, but an active profile contains at most one version per stable id.
    No ZIP, Pak, game or editor state is read.
    """

    if profile is not None and profile_kwargs:
        raise TypeError("pass either profile or profile keyword arguments, not both")
    if profile is None:
        profile = Profile(**profile_kwargs)

    profile, game_version, rules, base_values = _normalise_profile(profile)

    if isinstance(descriptors, (Mapping, ModDescriptor)):
        descriptors = [descriptors]

    by_id: dict[str, ModDescriptor] = {}
    for item in descriptors:
        desc = load_descriptor(item)
        if desc.mod_id in by_id:
            raise DescriptorError(
                f"active profile contains more than one version of {desc.mod_id!r}; "
                "a repository may hold several, a profile may activate only one",
                code="DUPLICATE_ACTIVE_ID",
                details={
                    "modId": desc.mod_id,
                    "versions": [by_id[desc.mod_id].version.text, desc.version.text],
                },
            )
        by_id[desc.mod_id] = desc

    if not by_id:
        raise DescriptorError("profile has no descriptors", code="PROFILE_EMPTY")

    excluded, decisions, warnings = _group_decisions(by_id, rules)
    kept = {mod_id for mod_id in by_id if mod_id not in excluded}

    target_problems = _target_problems(by_id, kept, profile, game_version)
    if target_problems:
        raise TargetError(
            "target validation failed for the active profile",
            details={
                "problems": target_problems,
                "affected": sorted({problem["modId"] for problem in target_problems}),
            },
        )

    dependency_problems, affected, acknowledgement_needed = _dependency_problems(
        by_id, kept, excluded, warnings
    )
    if dependency_problems:
        raise DependencyResolutionError(
            "dependency resolution failed",
            details={"problems": dependency_problems, "affected": sorted(affected)},
        )

    incompatibilities = _incompatibilities(by_id, kept)
    if incompatibilities:
        affected_mods = sorted({mod for item in incompatibilities for mod in item["mods"]})
        raise IncompatibilityError(
            "declared incompatibilities are active: "
            + ", ".join("+".join(item["mods"]) for item in incompatibilities),
            details={"conflicts": incompatibilities, "affected": affected_mods},
        )

    order, edges = _topological_order(by_id, kept, profile.preferred_order, warnings)

    registrations, _ = _registration_plan(by_id, order)
    patches = _patch_plan(by_id, order, base_values)

    requires_acknowledgement = acknowledgement_needed and not profile.acknowledge_optional
    for warning in warnings:
        if warning["code"] == "OPTIONAL_DEPENDENCY_UNSATISFIED":
            warning["acknowledged"] = bool(profile.acknowledge_optional)
    warnings.sort(key=canonical_json)

    used_base_values = {
        patch["target"]: base_values[patch["target"]]
        for patch in patches
        if patch.get("baseValue") is not None
    }

    lock = _build_lock(
        profile=profile,
        game_version=game_version,
        order=order,
        by_id=by_id,
        decisions=decisions,
        registrations=registrations,
        patches=patches,
        warnings=warnings,
        requires_acknowledgement=requires_acknowledgement,
        used_base_values=used_base_values,
    )

    selected = tuple(
        SelectedMod(
            mod_id=by_id[mod_id].mod_id,
            version=by_id[mod_id].version.text,
            build=by_id[mod_id].build,
            artifact_sha256=by_id[mod_id].artifact_sha256,
            descriptor_sha256=by_id[mod_id].descriptor_sha256(),
        )
        for mod_id in order
    )

    return ResolutionPlan(
        profile_id=profile.profile_id,
        game_id=profile.game_id,
        game_version=game_version.text,
        selected=selected,
        order=tuple(order),
        edges=tuple(edges),
        exclusive_decisions=tuple(decisions),
        registrations=tuple(registrations),
        patches=tuple(patches),
        warnings=tuple(warnings),
        requires_acknowledgement=requires_acknowledgement,
        lock=lock,
    )


__all__ = [
    "BEHAVIOR_DESCRIPTORS",
    "DESCRIPTOR_FIELDS",
    "DESCRIPTOR_VERSION",
    "Comparator",
    "CycleError",
    "Dependency",
    "DependencyResolutionError",
    "DescriptorError",
    "ExclusiveGroupError",
    "ExclusiveGroupRule",
    "Incompatibility",
    "IncompatibilityError",
    "LOCK_FINGERPRINT_ALGORITHM",
    "LOCK_VERSION",
    "LockError",
    "ModDescriptor",
    "PHYSICAL_CONTAINER_FIELDS",
    "Patch",
    "PatchConflictError",
    "PhysicalContainerError",
    "Profile",
    "RangeError",
    "Registration",
    "RegistrationConflictError",
    "ResolutionPlan",
    "SUPPORTED_FEATURES",
    "SelectedMod",
    "SemVer",
    "SemVerError",
    "SdkError",
    "Target",
    "TargetError",
    "VersionRange",
    "canonical_json",
    "compare_versions",
    "load_descriptor",
    "load_descriptor_file",
    "load_descriptor_json",
    "resolve_profile",
    "sha256_bytes",
    "sha256_text",
    "validate_descriptor",
    "validate_mod_id",
    "verify_lock_fingerprint",
]
