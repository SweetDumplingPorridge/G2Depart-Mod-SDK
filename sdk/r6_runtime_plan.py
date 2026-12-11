"""Offline R6 build-time runtime execution plan (frozen scheduling contract).

R5 froze a *declaration* registry (who is registered, in what order).  R6
extends that into a plan the UE4.27 build pipeline can actually consume: the
cooked ``BP_R6ModBootstrap`` must, at BeginPlay, print a begin marker and
really ``SpawnActorFromClass`` each registered module so that every module's
own BeginPlay prints its own marker.  This module is the build-time half of
that contract.  It never opens a Pak, starts the game, reads a save or talks
to the Unreal editor.

Differences from ``sdk/r5_bootstrap.py` (rest is deliberate reuse)
------------------------------------------------------------------
* ``bootstrap`` block pins the R6 Blueprint and *two* markers
  (``beginMarker`` / ``endMarker``) instead of one loaded marker.
* Module entries additionally require ``classPath`` (must equal the derived
  class path of ``blueprint``) and ``marker`` (the BeginPlay print marker).
* New ``dependsOn`` edges: missing targets, self dependencies and dependency
  cycles fail closed; a dependency whose (loadOrder, id) sort key is not
  strictly smaller than its dependent is rejected as an ordering
  contradiction, so the final order stays a plain stable sort by
  ``(loadOrder, id.casefold())`` — reordering the input cannot change it.
* The lock embeds an execution ``schedule`` and an *abstract* graph plan for
  the bootstrap BeginPlay chain.  Graph builder node-type names are NOT
  claimed here: until Agent A proves which node types the MCP graph builder
  accepts, ``graphPlan.mode`` stays ``"abstract-unverified"``.

Fail-closed contract
--------------------
Any malformed field, duplicate id / blueprint / marker, class-path mismatch,
path traversal, missing dependency, cycle, ordering contradiction, explicit
conflict, or lock-fingerprint tamper raises :class:`RuntimePlanError`.  No
partial plan is ever returned.

Missing-module semantics: at *build* time a declared dependency that has no
manifest entry is an immediate fail-closed error.  What a *cooked release*
does when a module asset is absent at runtime is NOT decided or tested here
(no game process is started in this workflow); consumers must treat that
runtime behaviour as Blocked until a real release test proves it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sdk.r5_bootstrap import (
    BootstrapError,
    canonical_json,
    derived_class_path,
    parse_manifest,
)

MANIFEST_VERSION = 1
LOCK_VERSION = 1
LOCK_FINGERPRINT_ALGORITHM = "sha256-canonical-json-v1"

BOOTSTRAP_BLUEPRINT = "/Game/MCPGenerated/ReleaseProbe/BP_R6ModBootstrap"
BOOTSTRAP_CLASS = (
    "/Game/MCPGenerated/ReleaseProbe/BP_R6ModBootstrap.BP_R6ModBootstrap_C"
)
BOOTSTRAP_BEGIN_MARKER = "G2_R6_BOOTSTRAP_BEGIN_20261120"
BOOTSTRAP_END_MARKER = "G2_R6_BOOTSTRAP_END_20261120"

# Frozen two-module probe interface shared with Agent A / Agent C.
MODULE_ALPHA = {
    "id": "g2.r6.example.alpha",
    "version": "0.1.0",
    "loadOrder": 100,
    "blueprint": "/Game/MCPGenerated/ReleaseProbe/BP_R6ExampleModuleA",
    "classPath": (
        "/Game/MCPGenerated/ReleaseProbe/BP_R6ExampleModuleA"
        ".BP_R6ExampleModuleA_C"
    ),
    "marker": "G2_R6_MODULE_A_STARTED_20261120",
}
MODULE_BETA = {
    "id": "g2.r6.example.beta",
    "version": "0.1.0",
    "loadOrder": 200,
    "blueprint": "/Game/MCPGenerated/ReleaseProbe/BP_R6ExampleModuleB",
    "classPath": (
        "/Game/MCPGenerated/ReleaseProbe/BP_R6ExampleModuleB"
        ".BP_R6ExampleModuleB_C"
    ),
    "marker": "G2_R6_MODULE_B_STARTED_20261120",
}
FROZEN_EXAMPLE_MODULES: tuple[dict[str, Any], ...] = (MODULE_ALPHA, MODULE_BETA)

# Graph plan state.  Agent A has not yet proven any node-type name in the
# MCP graph builder, so the plan is emitted in abstract mode only.
GRAPH_MODE_ABSTRACT = "abstract-unverified"
NODE_KIND_PRINT = "printString"
NODE_KIND_SPAWN = "spawnActorFromClass"

MAX_MANIFEST_BYTES = 1_000_000
MAX_MODULES = 1024
MAX_EDGE_TARGETS = 128

_MOD_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
_SEMVER = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_BLUEPRINT_PACKAGE = re.compile(r"^/Game/[A-Za-z0-9_]+(?:/[A-Za-z0-9_]+)*$")
_MARKER = re.compile(r"^[A-Z][A-Z0-9_]{7,127}$")

_TOP_LEVEL_FIELDS = frozenset({"manifestVersion", "bootstrap", "modules"})
_BOOTSTRAP_FIELDS = frozenset(
    {"blueprint", "classPath", "beginMarker", "endMarker"}
)
_MODULE_FIELDS = frozenset(
    {
        "id",
        "version",
        "loadOrder",
        "blueprint",
        "classPath",
        "marker",
        "dependsOn",
        "conflictsWith",
        "description",
    }
)
_MODULE_REQUIRED = frozenset(
    {"id", "version", "loadOrder", "blueprint", "classPath", "marker"}
)


class RuntimePlanError(ValueError):
    """A manifest or lock violated the fail-closed R6 plan contract."""

    def __init__(self, code: str, message: str, path: str = "") -> None:
        self.code = code
        self.path = path
        super().__init__(f"{code}: {message}" + (f" ({path})" if path else ""))


@dataclass(frozen=True)
class ModulePlan:
    id: str
    version: str
    load_order: int
    blueprint: str
    class_path: str
    marker: str
    depends_on: tuple[str, ...]
    conflicts_with: tuple[str, ...]
    order_index: int
    description: str | None = None


@dataclass(frozen=True)
class RuntimePlan:
    entries: tuple[ModulePlan, ...]
    manifest_fingerprint: str
    lock: dict[str, Any]

    @property
    def fingerprint(self) -> str:
        return self.lock["fingerprint"]

    @property
    def class_paths(self) -> tuple[str, ...]:
        return tuple(e.class_path for e in self.entries)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_manifest_text(raw: bytes | str) -> dict[str, Any]:
    """Parse UTF-8 input, reusing the R5 parser (BOM/size/duplicate-key safe)."""

    try:
        return parse_manifest(raw)
    except BootstrapError as exc:
        raise RuntimePlanError(exc.code, exc.args[0]) from exc


def load_manifest_file(path: str | Path) -> dict[str, Any]:
    file = Path(path)
    if not file.is_file():
        raise RuntimePlanError("E_SIZE", f"manifest file not found: {file}")
    if file.stat().st_size > MAX_MANIFEST_BYTES:
        raise RuntimePlanError(
            "E_SIZE", f"manifest exceeds {MAX_MANIFEST_BYTES} bytes"
        )
    return parse_manifest_text(file.read_bytes())


def _check_fields(
    value: dict[str, Any],
    allowed: frozenset[str],
    required: frozenset[str],
    path: str,
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise RuntimePlanError(
            "E_UNKNOWN_FIELD", f"unknown field(s): {', '.join(unknown)}", path
        )
    missing = sorted(required - set(value))
    if missing:
        raise RuntimePlanError(
            "E_MISSING_FIELD", f"missing field(s): {', '.join(missing)}", path
        )


def _validate_bootstrap(block: Any) -> None:
    if not isinstance(block, dict):
        raise RuntimePlanError(
            "E_BOOTSTRAP_BLOCK", "bootstrap must be an object", "bootstrap"
        )
    _check_fields(block, _BOOTSTRAP_FIELDS, _BOOTSTRAP_FIELDS, "bootstrap")
    expected = {
        "blueprint": BOOTSTRAP_BLUEPRINT,
        "classPath": BOOTSTRAP_CLASS,
        "beginMarker": BOOTSTRAP_BEGIN_MARKER,
        "endMarker": BOOTSTRAP_END_MARKER,
    }
    for key, want in expected.items():
        if block[key] != want:
            raise RuntimePlanError(
                "E_BOOTSTRAP_FIELD",
                f"bootstrap.{key} must be {want!r}",
                f"bootstrap.{key}",
            )


def _check_blueprint_path(blueprint: Any, path: str) -> str:
    if not isinstance(blueprint, str) or not _BLUEPRINT_PACKAGE.fullmatch(blueprint):
        raise RuntimePlanError(
            "E_BLUEPRINT_PATH",
            "blueprint must be a /Game package path without object suffix",
            f"{path}.blueprint",
        )
    segments = blueprint.split("/")[2:]
    if any(segment in {"", ".", ".."} for segment in segments):
        raise RuntimePlanError(
            "E_BLUEPRINT_PATH_TRAVERSAL",
            f"blueprint path contains a traversal segment: {blueprint!r}",
            f"{path}.blueprint",
        )
    if blueprint.casefold() == BOOTSTRAP_BLUEPRINT.casefold():
        raise RuntimePlanError(
            "E_BOOTSTRAP_SELF_REFERENCE",
            "a module may not register the shared bootstrap Blueprint itself",
            f"{path}.blueprint",
        )
    return blueprint


def _validate_module(entry: Any, index: int) -> dict[str, Any]:
    path = f"modules[{index}]"
    if not isinstance(entry, dict):
        raise RuntimePlanError("E_MODULE_SHAPE", "module entry must be an object", path)
    _check_fields(entry, _MODULE_FIELDS, _MODULE_REQUIRED, path)

    mod_id = entry["id"]
    if not isinstance(mod_id, str) or not _MOD_ID.fullmatch(mod_id):
        raise RuntimePlanError("E_MODULE_ID", f"invalid module id {mod_id!r}", f"{path}.id")

    version = entry["version"]
    if not isinstance(version, str) or not _SEMVER.fullmatch(version):
        raise RuntimePlanError(
            "E_MODULE_VERSION", f"invalid SemVer {version!r}", f"{path}.version"
        )

    load_order = entry["loadOrder"]
    if isinstance(load_order, bool) or not isinstance(load_order, int):
        raise RuntimePlanError(
            "E_LOAD_ORDER", "loadOrder must be an integer", f"{path}.loadOrder"
        )
    if not 0 <= load_order <= 2_147_483_647:
        raise RuntimePlanError(
            "E_LOAD_ORDER", "loadOrder is out of range", f"{path}.loadOrder"
        )

    blueprint = _check_blueprint_path(entry["blueprint"], path)

    class_path = entry["classPath"]
    derived = derived_class_path(blueprint)
    if not isinstance(class_path, str) or class_path != derived:
        raise RuntimePlanError(
            "E_CLASS_PATH_MISMATCH",
            f"classPath must be {derived!r} for blueprint {blueprint!r}",
            f"{path}.classPath",
        )

    marker = entry["marker"]
    if not isinstance(marker, str) or not _MARKER.fullmatch(marker):
        raise RuntimePlanError(
            "E_MARKER_INVALID",
            "marker must be 8-128 chars of A-Z, 0-9 and '_', starting with a letter",
            f"{path}.marker",
        )
    if marker in {BOOTSTRAP_BEGIN_MARKER, BOOTSTRAP_END_MARKER}:
        raise RuntimePlanError(
            "E_MARKER_COLLIDES_WITH_BOOTSTRAP",
            f"module marker collides with a bootstrap marker: {marker!r}",
            f"{path}.marker",
        )

    depends_on = entry.get("dependsOn", [])
    if not isinstance(depends_on, list) or len(depends_on) > MAX_EDGE_TARGETS:
        raise RuntimePlanError(
            "E_DEPENDENCY_TARGET", "dependsOn must be an array of at most "
            f"{MAX_EDGE_TARGETS} ids", f"{path}.dependsOn"
        )
    _check_edge_targets(depends_on, mod_id, f"{path}.dependsOn")

    conflicts = entry.get("conflictsWith", [])
    if not isinstance(conflicts, list) or len(conflicts) > MAX_EDGE_TARGETS:
        raise RuntimePlanError(
            "E_CONFLICT_TARGET", "conflictsWith must be an array of at most "
            f"{MAX_EDGE_TARGETS} ids", f"{path}.conflictsWith"
        )
    _check_edge_targets(conflicts, mod_id, f"{path}.conflictsWith")

    description = entry.get("description")
    if description is not None:
        if not isinstance(description, str) or len(description) > 400:
            raise RuntimePlanError(
                "E_MODULE_FIELD",
                "description must be a string of at most 400 characters",
                f"{path}.description",
            )

    return {
        "id": mod_id,
        "version": version,
        "loadOrder": load_order,
        "blueprint": blueprint,
        "classPath": class_path,
        "marker": marker,
        "dependsOn": depends_on,
        "conflictsWith": conflicts,
        "description": description,
    }


def _check_edge_targets(targets: list[Any], owner_id: str, path: str) -> None:
    seen: set[str] = set()
    for i, target in enumerate(targets):
        if not isinstance(target, str) or not _MOD_ID.fullmatch(target):
            raise RuntimePlanError(
                "E_EDGE_ID", f"invalid module id {target!r}", f"{path}[{i}]"
            )
        folded = target.casefold()
        if folded == owner_id.casefold():
            raise RuntimePlanError(
                "E_SELF_DEPENDENCY" if path.endswith("dependsOn") else "E_SELF_CONFLICT",
                f"a module may not reference itself: {target!r}",
                path,
            )
        if folded in seen:
            raise RuntimePlanError(
                "E_EDGE_ID",
                f"duplicate target id {target!r}",
                path,
            )
        seen.add(folded)


def _normalized_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise RuntimePlanError("E_TOP_LEVEL", "manifest must be a JSON object")
    _check_fields(manifest, _TOP_LEVEL_FIELDS, _TOP_LEVEL_FIELDS, "$")
    if manifest["manifestVersion"] != MANIFEST_VERSION:
        raise RuntimePlanError(
            "E_MANIFEST_VERSION",
            f"manifestVersion must be {MANIFEST_VERSION}",
            "manifestVersion",
        )
    _validate_bootstrap(manifest["bootstrap"])

    raw_modules = manifest["modules"]
    if not isinstance(raw_modules, list):
        raise RuntimePlanError("E_MODULES_TYPE", "modules must be an array", "modules")
    if len(raw_modules) > MAX_MODULES:
        raise RuntimePlanError(
            "E_MODULE_COUNT", f"at most {MAX_MODULES} modules are allowed", "modules"
        )
    modules = [_validate_module(entry, i) for i, entry in enumerate(raw_modules)]
    modules.sort(key=lambda m: (m["loadOrder"], m["id"].casefold()))
    return {
        "manifestVersion": MANIFEST_VERSION,
        "bootstrap": {
            "blueprint": BOOTSTRAP_BLUEPRINT,
            "classPath": BOOTSTRAP_CLASS,
            "beginMarker": BOOTSTRAP_BEGIN_MARKER,
            "endMarker": BOOTSTRAP_END_MARKER,
        },
        "modules": modules,
    }


def _check_duplicates(modules: Iterable[dict[str, Any]]) -> None:
    by_id: dict[str, str] = {}
    by_blueprint: dict[str, str] = {}
    by_marker: dict[str, str] = {}
    for mod in modules:
        folded_id = mod["id"].casefold()
        if folded_id in by_id:
            raise RuntimePlanError(
                "E_DUPLICATE_MODULE_ID",
                f"module id {mod['id']!r} duplicates {by_id[folded_id]!r}",
                "modules",
            )
        by_id[folded_id] = mod["id"]

        folded_bp = mod["blueprint"].casefold()
        if folded_bp in by_blueprint:
            raise RuntimePlanError(
                "E_DUPLICATE_BLUEPRINT",
                f"blueprint {mod['blueprint']!r} is registered by both "
                f"{by_blueprint[folded_bp]!r} and {mod['id']!r}",
                "modules",
            )
        by_blueprint[folded_bp] = mod["id"]

        folded_marker = mod["marker"].casefold()
        if folded_marker in by_marker:
            raise RuntimePlanError(
                "E_DUPLICATE_MARKER",
                f"marker {mod['marker']!r} is declared by both "
                f"{by_marker[folded_marker]!r} and {mod['id']!r}",
                "modules",
            )
        by_marker[folded_marker] = mod["id"]


def _check_conflicts(modules: Iterable[dict[str, Any]]) -> None:
    by_id = {m["id"].casefold(): m["id"] for m in modules}
    for mod in modules:
        for other in mod["conflictsWith"]:
            folded = other.casefold()
            if folded not in by_id:
                raise RuntimePlanError(
                    "E_CONFLICT_TARGET",
                    f"{mod['id']!r} declares a conflict with absent module {other!r}",
                    "modules",
                )
            raise RuntimePlanError(
                "E_EXPLICIT_CONFLICT",
                f"{mod['id']!r} and {by_id[folded]!r} are both active but declared "
                "mutually exclusive",
                "modules",
            )


def _sort_key(mod: dict[str, Any]) -> tuple[int, str]:
    return (mod["loadOrder"], mod["id"].casefold())


def _check_dependencies(modules: list[dict[str, Any]]) -> None:
    by_id = {m["id"].casefold(): m for m in modules}
    for mod in modules:
        for target in mod["dependsOn"]:
            folded = target.casefold()
            if folded not in by_id:
                raise RuntimePlanError(
                    "E_MISSING_DEPENDENCY",
                    f"{mod['id']!r} depends on module {target!r} which is not "
                    "declared in this manifest (build-time fail-closed)",
                    "modules",
                )

    # Kahn cycle detection over the dependsOn edges.
    indegree = {m["id"].casefold(): 0 for m in modules}
    edges: dict[str, list[str]] = {m["id"].casefold(): [] for m in modules}
    for mod in modules:
        dep_folded = mod["id"].casefold()
        for target in mod["dependsOn"]:
            folded = target.casefold()
            edges[folded].append(dep_folded)
            indegree[dep_folded] += 1
    ready = [node for node, degree in indegree.items() if degree == 0]
    visited = 0
    while ready:
        node = ready.pop()
        visited += 1
        for nxt in edges[node]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
    if visited != len(indegree):
        raise RuntimePlanError(
            "E_DEPENDENCY_CYCLE", "dependsOn edges form a dependency cycle", "modules"
        )

    # Ordering contradiction: a dependency must sort strictly before its
    # dependent, otherwise the frozen (loadOrder, id) order could not honour
    # the dependency without an implicit reorder.
    for mod in modules:
        for target in mod["dependsOn"]:
            dep = by_id[target.casefold()]
            if _sort_key(dep) >= _sort_key(mod):
                raise RuntimePlanError(
                    "E_LOAD_ORDER_CONTRADICTS_DEPENDENCY",
                    f"{mod['id']!r} (key {_sort_key(mod)}) depends on "
                    f"{dep['id']!r} (key {_sort_key(dep)}) which does not sort "
                    "strictly before it",
                    "modules",
                )


def build_graph_plan(entries: Iterable[ModulePlan]) -> dict[str, Any]:
    """Abstract BeginPlay execution chain for BP_R6ModBootstrap.

    Abstract mode only: no Unreal node-type name is claimed until Agent A
    proves which node types the MCP graph builder accepts.  ``nodeKindCandidates``
    are names observed in MCPBridgeGraphBuilder source and are explicitly
    unverified.
    """

    nodes: list[dict[str, Any]] = [
        {
            "nodeId": "n0",
            "kind": NODE_KIND_PRINT,
            "role": "bootstrapBegin",
            "params": {"text": BOOTSTRAP_BEGIN_MARKER, "bPrintToLog": True},
        }
    ]
    connections: list[dict[str, str]] = []
    previous = "n0"
    for index, entry in enumerate(entries, start=1):
        node_id = f"n{index}"
        nodes.append(
            {
                "nodeId": node_id,
                "kind": NODE_KIND_SPAWN,
                "role": "spawnModule",
                "params": {"classPath": entry.class_path},
                "expectedModuleId": entry.id,
                "expectedBeginPlayMarker": entry.marker,
            }
        )
        connections.append({"from": previous, "to": node_id, "pin": "exec"})
        previous = node_id
    nodes.append(
        {
            "nodeId": f"n{len(nodes)}",
            "kind": NODE_KIND_PRINT,
            "role": "bootstrapEnd",
            "params": {"text": BOOTSTRAP_END_MARKER, "bPrintToLog": True},
        }
    )
    connections.append({"from": previous, "to": nodes[-1]["nodeId"], "pin": "exec"})
    return {
        "mode": GRAPH_MODE_ABSTRACT,
        "note": (
            "Abstract schedule only. Node-type names in the MCP graph builder "
            "are not claimed until Agent A proves them; map these abstract "
            "kinds to concrete graph-builder nodes after that verification."
        ),
        "nodeKindCandidates": ["PrintString", "SpawnActor"],
        "nodes": nodes,
        "connections": connections,
    }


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


def resolve_runtime_manifest(manifest: Mapping[str, Any]) -> RuntimePlan:
    """Validate and resolve a manifest into a deterministic plan or raise."""

    normalized = _normalized_manifest(manifest)
    modules = normalized["modules"]
    _check_duplicates(modules)
    _check_conflicts(modules)
    _check_dependencies(modules)

    entries: list[ModulePlan] = []
    for index, mod in enumerate(modules, start=1):
        entries.append(
            ModulePlan(
                id=mod["id"],
                version=mod["version"],
                load_order=mod["loadOrder"],
                blueprint=mod["blueprint"],
                class_path=mod["classPath"],
                marker=mod["marker"],
                depends_on=tuple(mod["dependsOn"]),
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
                "marker": entry.marker,
                "dependsOn": list(entry.depends_on),
            }
            for entry in entries
        ],
        "schedule": {
            "ordering": "(loadOrder, id.casefold())",
            "moduleCount": len(entries),
            "spawnOrder": [entry.id for entry in entries],
        },
        "graphPlan": build_graph_plan(entries),
        "manifestFingerprint": manifest_fingerprint,
        "fingerprintAlgorithm": LOCK_FINGERPRINT_ALGORITHM,
    }
    lock["fingerprint"] = lock_fingerprint(lock)
    return RuntimePlan(
        entries=tuple(entries),
        manifest_fingerprint=manifest_fingerprint,
        lock=lock,
    )


def freeze_runtime_plan(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Return the frozen lock document for a manifest.  Raises on any violation."""

    plan = resolve_runtime_manifest(manifest)
    if not verify_lock_fingerprint(plan.lock):
        raise RuntimePlanError("E_FINGERPRINT", "internal lock fingerprint mismatch")
    return plan.lock


def write_atomic(path: str | Path, text: str) -> None:
    """Atomically write ``text`` (UTF-8, trailing newline) via temp + os.replace."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        dir=str(target.parent),
        prefix=f".{target.name}.",
        suffix=".tmp",
        delete=False,
    )
    tmp_name = handle.name
    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
