"""Bridge verified G2mod v1 packages into the SDK content registry."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sdk.content_registry import compile_registry
from sdk.platform_sdk import ModDescriptor, load_descriptor

from .container import ContainerInspection, ContainerLimits, inspect_container

_SCHEMA, _EXTENSION = "g2.sdk-content.v1", "g2sdk"


def _registrations(descriptor: Any, path: Path) -> list:
    extension = (descriptor.extensions or {}).get(_EXTENSION)
    if (isinstance(extension, dict) and set(extension) == {"schema", "registrations"}
            and extension.get("schema") == _SCHEMA
            and isinstance(extension.get("registrations"), list)):
        return extension["registrations"]
    raise ValueError(f"{path}: missing required {_SCHEMA} {_EXTENSION!r} extension; "
                     "legacy packages must use the legacy pack path")


def load_package_descriptors(
    package_paths: Iterable[str | Path], *, container_limits: ContainerLimits = ContainerLimits(),
) -> tuple[list[ModDescriptor], tuple[ContainerInspection, ...]]:
    """Inspect containers and normalize their declared SDK registrations."""
    paths = [Path(path) for path in package_paths]
    inspections = [inspect_container(path, limits=container_limits) for path in paths]
    descriptors = [load_descriptor({**inspection.descriptor.canonical_payload(),
                                    "registrations": _registrations(inspection.descriptor, path)})
                   for path, inspection in zip(paths, inspections)]
    inspections.sort(key=lambda inspection: inspection.descriptor.mod_id)
    return descriptors, tuple(inspections)


def compile_package_registry(
    package_paths: Iterable[str | Path], limits: Any, *, profile: Any = None,
    previous: Any = None, container_limits: ContainerLimits = ContainerLimits(),
) -> tuple[dict, tuple[ContainerInspection, ...]]:
    """Inspect, normalize, and compile packages without extracting or mutating them."""
    descriptors, inspections = load_package_descriptors(package_paths, container_limits=container_limits)
    registry = compile_registry(descriptors, limits, profile=profile, previous=previous)
    return registry, inspections
