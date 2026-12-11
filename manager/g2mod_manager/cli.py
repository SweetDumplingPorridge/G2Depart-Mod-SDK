"""Inspect Paks, compile SDK registries, and merge supported Pak inputs."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):  # allow `python manager/g2mod_manager/cli.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from g2mod_manager.activation_cli import add_activation_parsers
    from g2mod_manager.groups import build_groups
    from g2mod_manager.merge import InputPak, MergeError, build, plan_merge
    from g2mod_manager.p01 import merge_paks as merge_p01_paks
    from g2mod_manager.pak import Repak
    from g2mod_manager.profile_cli import add_profile_parser
    from g2mod_manager.registry_cli import add_registry_parser
    from g2mod_manager.uassetgui import UAssetGui
else:
    from .activation_cli import add_activation_parsers
    from .groups import build_groups
    from .merge import InputPak, MergeError, build, plan_merge
    from .p01 import merge_paks as merge_p01_paks
    from .pak import Repak
    from .profile_cli import add_profile_parser
    from .registry_cli import add_registry_parser
    from .uassetgui import UAssetGui

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"
DEFAULT_UASSETGUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"


def _parse_input(value: str) -> InputPak:
    if "=" in value:
        label, _, path = value.partition("=")
    else:
        path = value
        label = Path(value).stem
    label = label.strip()
    if not label:
        raise argparse.ArgumentTypeError(f"empty label in {value!r}")
    return InputPak(label, Path(path).resolve())


def cmd_inspect(args: argparse.Namespace) -> int:
    repak = Repak(args.repak)
    for value in args.pak:
        pak = Path(value).resolve()
        info = repak.info(pak)
        groups = build_groups(repak.hash_list(pak))
        print(
            json.dumps(
                {
                    "pak": str(pak),
                    "mountPoint": info.mount_point,
                    "version": info.version,
                    "compression": info.compression,
                    "entries": info.entries,
                    "groups": {key: [path for path, _ in group.members] for key, group in sorted(groups.items())},
                },
                indent=2,
                sort_keys=True,
            )
        )
    return 0


def cmd_merge(args: argparse.Namespace) -> int:
    repak = Repak(args.repak)
    inputs = [_parse_input(value) for value in args.input]
    base_paths = None
    if args.base_paths:
        text = Path(args.base_paths).read_text(encoding="utf-8", errors="replace")
        base_paths = {line.strip() for line in text.splitlines() if line.strip()}
    if args.semantic_merge:
        if not args.base_data_table:
            raise SystemExit("--base-data-table is required with --semantic-merge")
        base_data_table = Path(args.base_data_table).resolve()
        result = merge_p01_paks(
            repak,
            UAssetGui(args.uassetgui),
            inputs,
            Path(args.out),
            owner=args.owner,
            base_data_table=base_data_table,
            semantic_merge=True,
            base_paths=base_paths,
        )
        summary = {
            "output": str(result.output),
            "pakSha256": result.pak_sha256,
            "contentSha256": result.content_sha256,
            "entries": result.info.entries,
            "owner": args.owner or "semantic",
            "conflicts": len(result.conflicts),
            "semanticMerges": len(result.semantic_merges),
            "semanticStatus": [
                record.get("mode") for record in result.semantic_merges
            ],
            "owners": str(result.owners_path),
            "report": str(result.report_path),
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    if not args.owner:
        raise SystemExit("--owner is required unless --semantic-merge is used")
    plan = plan_merge(repak, inputs, args.owner)
    result = build(repak, plan, Path(args.out), base_paths=base_paths)
    summary = {
        "output": str(result.output),
        "pakSha256": result.pak_sha256,
        "contentSha256": result.content_sha256,
        "entries": result.info.entries,
        "owner": plan.owner,
        "conflicts": len(result.conflicts),
        "owners": str(result.owners_path),
        "report": str(result.report_path),
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="g2mod-manager", description=__doc__)
    parser.add_argument("--repak", type=Path, default=DEFAULT_REPAK)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_parser = sub.add_parser("inspect", help="list asset groups of one or more Paks")
    inspect_parser.add_argument("pak", nargs="+")
    inspect_parser.set_defaults(func=cmd_inspect)
    add_registry_parser(sub)
    add_profile_parser(sub)
    add_activation_parsers(sub)

    merge_parser = sub.add_parser("merge", help="resolve conflicts and emit one G2Mods_P.pak")
    merge_parser.add_argument("--input", action="append", required=True,
                              help="LABEL=path (LABEL defaults to file stem)")
    merge_parser.add_argument("--owner", required=False,
                              help="explicit winning input label (P0 atomic mode)")
    merge_parser.add_argument("--out", required=True, help="output directory")
    merge_parser.add_argument("--base-paths", type=Path, default=None,
                              help="optional repak list text file used for overridesBaseGame")
    merge_parser.add_argument("--semantic-merge", action="store_true",
                              help="enable the controlled Table_gun_data three-way merge")
    merge_parser.add_argument("--base-data-table", type=Path, default=None,
                              help="baseline Table_gun_data.uasset (or its directory)")
    merge_parser.add_argument("--uassetgui", type=Path, default=DEFAULT_UASSETGUI,
                              help="pinned UAssetGUI.exe used by semantic merge")
    merge_parser.set_defaults(func=cmd_merge)

    semantic_parser = sub.add_parser(
        "merge-semantic",
        help="emit one G2Mods_P.pak with the controlled Table_gun_data merge",
    )
    semantic_parser.add_argument("--input", action="append", required=True,
                                 help="LABEL=path (LABEL defaults to file stem)")
    semantic_parser.add_argument("--owner", required=False,
                                 help="optional owner for non-table conflicts")
    semantic_parser.add_argument("--out", required=True, help="output directory")
    semantic_parser.add_argument("--base-paths", type=Path, default=None,
                                 help="optional repak list text file used for overridesBaseGame")
    semantic_parser.add_argument("--base-data-table", type=Path, required=True,
                                 help="baseline Table_gun_data.uasset (or its directory)")
    semantic_parser.add_argument("--uassetgui", type=Path, default=DEFAULT_UASSETGUI,
                                 help="pinned UAssetGUI.exe")
    semantic_parser.set_defaults(func=cmd_merge, semantic_merge=True)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except MergeError as exc:
        print(json.dumps({"error": type(exc).__name__, "detail": str(exc)},
                         indent=2, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
