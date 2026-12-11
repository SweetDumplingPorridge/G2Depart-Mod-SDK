"""``compile-registry`` subcommand for the g2mod manager CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from sdk.platform_sdk import Profile, SdkError, canonical_json

from .content_packages import compile_package_registry


def add_registry_parser(subparsers: Any) -> argparse.ArgumentParser:
    """Register ``compile-registry`` and wire its handler."""
    parser = subparsers.add_parser(
        "compile-registry",
        help="Compile an offline package registry from content packages.",
    )
    parser.add_argument("package_paths", nargs="+", type=Path, metavar="PACKAGE")
    parser.add_argument(
        "--limits",
        required=True,
        type=Path,
        metavar="JSON",
        help="JSON file containing the content capacity limits.",
    )
    parser.add_argument(
        "--previous-lock",
        type=Path,
        default=None,
        metavar="JSON",
        help="Optional JSON file directly containing a contentLock object.",
    )
    parser.add_argument("--game-version", default="1.0.52")
    parser.set_defaults(func=compile_registry_command)
    return parser


def compile_registry_command(args: argparse.Namespace) -> int:
    """Compile the registry offline and emit one canonical JSON object."""
    try:
        limits = _read_json(args.limits)
        loaded_previous = (
            _read_json(args.previous_lock) if args.previous_lock else None
        )
        registry, inspections = compile_package_registry(
            args.package_paths,
            limits,
            profile=Profile(game_version=args.game_version),
            previous=loaded_previous,
        )
        artifacts = {
            inspection.descriptor.mod_id: inspection.descriptor.artifact_sha256
            for inspection in inspections
        }
    except (ValueError, OSError) as exc:
        error = (
            exc.as_dict()
            if isinstance(exc, SdkError)
            else {"code": "invalid-input", "message": str(exc)}
        )
        _emit(sys.stderr, {"status": "ERROR", "error": error})
        return 2

    _emit(
        sys.stdout,
        {
            "status": "OFFLINE",
            "deployable": False,
            "registry": registry,
            "artifacts": artifacts,
        },
    )
    return 0


def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def _emit(stream: Any, payload: dict) -> None:
    text = canonical_json(payload) + "\n"
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        stream.write(text)
        stream.flush()
