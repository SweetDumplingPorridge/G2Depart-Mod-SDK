"""Inspect a complete Mod profile without extracting packages or writing state."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

from sdk.platform_sdk import ModDescriptor, Profile, ResolutionPlan, SdkError, resolve_profile

from .container import inspect_container
from .registry_cli import _emit


DEFAULT_GAME_VERSION = Profile().game_version


def add_profile_parser(subparsers) -> None:
    parser = subparsers.add_parser(
        "check-profile", help="Verify .g2mod packages and resolve their dependencies offline.",
    )
    parser.add_argument("package_paths", nargs="+", type=Path, metavar="PACKAGE")
    parser.add_argument("--game-version", default=DEFAULT_GAME_VERSION)
    parser.set_defaults(func=check_profile_command)


def _inspect(path: Path) -> ModDescriptor:
    try:
        return inspect_container(path).descriptor
    except SdkError as exc:
        raise SdkError(
            exc.message, code=exc.code, details={**exc.details, "path": str(path)},
        ) from exc
    except (OSError, ValueError) as exc:
        raise SdkError(
            str(exc), code="INVALID_MOD_PACKAGE", details={"path": str(path)},
        ) from exc


def check_package_profile(
    package_paths: Iterable[str | Path], *, game_version: str = DEFAULT_GAME_VERSION,
) -> ResolutionPlan:
    """Return a complete offline plan or raise a structured policy error."""
    descriptors = [_inspect(Path(path)) for path in package_paths]
    plan = resolve_profile(descriptors, Profile(game_version=game_version))
    deactivated = sorted({item.mod_id for item in descriptors} - set(plan.selected_ids))
    if deactivated:
        raise SdkError(
            "the profile deactivated one or more supplied packages",
            code="PROFILE_DEACTIVATED_MODS",
            details={"deactivated": deactivated, "exclusiveGroups": plan.exclusive_decisions},
        )
    if plan.requires_acknowledgement:
        raise SdkError(
            "the profile requires explicit acknowledgement",
            code="PROFILE_ACKNOWLEDGEMENT_REQUIRED",
            details={"warnings": plan.warnings},
        )
    return plan


def check_profile_command(args: argparse.Namespace) -> int:
    try:
        plan = check_package_profile(args.package_paths, game_version=args.game_version)
    except SdkError as exc:
        _emit(sys.stderr, {"status": "ERROR", "error": exc.as_dict()})
        return 2

    _emit(sys.stdout, {
        "status": "OFFLINE",
        "deployable": False,
        "gameId": plan.game_id,
        "gameVersion": plan.game_version,
        "selected": [item.as_dict() for item in plan.selected],
        "resolvedOrder": plan.order,
        "warnings": plan.warnings,
        "fingerprint": plan.fingerprint,
    })
    return 0
