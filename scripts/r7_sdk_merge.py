"""Central R7 weapon-extension merger (build-time only).

Discovers ``mod.py`` implementations, resolves them through
``sdk.platform_sdk``, merges every declared asset delta into *one* patched copy
per original asset, allocates UI ids against the real original switch/widget
constraints, and optionally applies/cooks the central UI patch.

No Pak is produced or deployed.  Nothing under ``mods/``, the original Pak, the
installed game or saves is written.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sdk.platform_sdk import SdkError  # noqa: E402
from sdk.weapon_extension_sdk import (  # noqa: E402
    STATUS_BLOCKED,
    STATUS_COOKED_STATIC_PASS,
    STATUS_OFFLINE_PLAN,
    STATUS_PUBLISHED_GAME_PASS,
    ExtensionError,
    ExtensionPlan,
    _sha256_json,
    build_extension_plan,
    discover_mod_paths,
    verify_lock,
    write_plan_artifacts,
)
from scripts.r7_ui_adapter import apply_ui_plan  # noqa: E402

AGENT_OUT = ROOT / "build/ReleaseProbe/R7/agent_d"


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    unique: dict[str, Path] = {}
    for path in paths:
        unique[str(path.resolve()).casefold()] = path.resolve()
    return [unique[key] for key in sorted(unique)]


def _module_ids(paths: list[Path]) -> set[str]:
    ids = set()
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("MOD_ID"):
                _, _, value = line.partition("=")
                ids.add(value.strip().strip("'\""))
    return ids


def discover(
    mods_dir: Path,
    fixtures_dir: Path,
    use_fixtures: str,
) -> tuple[list[Path], list[Path], list[Path]]:
    real = discover_mod_paths([mods_dir]) if mods_dir.is_dir() else []
    fixtures = discover_mod_paths([fixtures_dir]) if fixtures_dir.is_dir() else []
    if use_fixtures == "never":
        return real, [], real
    if use_fixtures == "always":
        return real, fixtures, fixtures
    if real:
        return real, fixtures, real
    return real, fixtures, fixtures


def diagnose(paths: list[Path], original: str) -> list[dict]:
    from sdk.weapon_extension_sdk import OriginalAssets, load_module
    provider = OriginalAssets(original)
    results = []
    for path in paths:
        load = load_module(path, provider)
        results.append({
            "path": str(path),
            "modId": load.mod_id,
            "status": load.status,
            "error": load.error,
            "errorCode": load.error_code,
            "operationBlockers": load.operation_blockers,
            "uiEntries": [{"kind": entry.kind, "id": entry.weapon_id or entry.attachment_id,
                           "targetGunType": entry.target_gun_type, "slot": entry.slot,
                           "attachRow": entry.attach_row} for entry in load.ui_extensions],
        })
    return results


def _report_markdown(plan: ExtensionPlan, ui_report: dict | None, discovery: dict) -> str:
    lines = [
        "# R7 Agent D — central weapon-extension merge report",
        "",
        "Statuses are intentionally separate: `OFFLINE_PLAN`, `COOKED_STATIC_PASS`,",
        "`PUBLISHED_GAME_PASS` (never claimed here). No Pak was built or deployed.",
        "",
        "## Discovery",
        "",
        f"- real Mod modules: {len(discovery['real'])}",
        f"- fixture modules: {len(discovery['fixtures'])}",
        f"- used modules: {len(discovery['used'])}",
        f"- selected source: {discovery.get('selected')}",
    ]
    if discovery.get("fallbackReason"):
        lines += ["- fallback reason: `" + discovery["fallbackReason"]["code"] + "` "
                  + discovery["fallbackReason"]["message"] + " (real module diagnostics below)"]
    lines += [
        "",
        "## Cross-agent real module diagnostics",
        "",
        "| Mod | status | error | blocker codes |",
        "| --- | --- | --- | --- |",
    ]
    for item in discovery.get("realModuleDiagnostics", []):
        codes = sorted({blocker.get("code") for blocker in item.get("operationBlockers") or []})
        lines.append(f"| {item.get('modId') or item.get('path')} | {item.get('status')} | "
                     f"{item.get('errorCode') or ''} | {', '.join(codes)} |")
    lines += [
        "",
        "## Module results (modules actually merged in this stage)",
        "",
        "| Mod | status | descriptor | asset ops | UI entries | warnings |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for load in plan.modules:
        lines.append(
            f"| {load.mod_id or load.path} | {load.status} | {load.descriptor_source} | "
            f"{len(load.operations)} | {len(load.ui_extensions)} | {len(load.warnings)} |"
        )
    lines += ["", "## Merged assets (one patched copy per original path)", "",
              "| asset | rows | exports | contributors | output SHA256 |",
              "| --- | --- | --- | --- | --- |"]
    for asset in plan.merged_assets:
        rows = f"{asset.original_rows}->{asset.output_rows}" if asset.output_rows or asset.original_rows else "-"
        lines.append(f"| {asset.key} | {rows} | {asset.original_exports}->{asset.output_exports} | "
                     f"{', '.join(asset.contributors)} | `{asset.output_sha256[:16]}…` |")
    lines += ["", "## UI allocation", "",
              f"- plan status: **{plan.ui_plan['status']}**",
              f"- plan fingerprint: `{plan.ui_plan['fingerprint']}`",
              f"- capacity: {json.dumps(plan.ui_plan.get('capacity', {}), ensure_ascii=False)}",
              f"- blockers: {len(plan.ui_plan.get('blockers', []))}"]
    for allocation in plan.ui_plan.get("allocations", []):
        lines.append(
            f"  - {allocation['kind']} `{allocation['identifier']}`: "
            f"gun_type={allocation.get('gunType')} data_row={allocation.get('dataRow')} "
            f"select_row={allocation.get('selectRow')} attach_row={allocation.get('attachRow')} "
            f"live={allocation.get('liveHud')} status={allocation.get('status')}"
        )
    if ui_report:
        lines += ["", "## Central UI apply", "",
                  f"- status: **{ui_report.get('status')}**",
                  f"- report fingerprint: `{ui_report.get('fingerprint')}`",
                  "- assets:"]
        for record in ui_report.get("results", []):
            lines.append(f"  - {record['asset']}: {record['status']} "
                         f"exports {record['originalExports']}->{record['outputExports']}")
        if ui_report.get("blockedPatches"):
            lines.append(f"- blocked UI patches: {len(ui_report['blockedPatches'])} (live HUD only)")
    if plan.blockers or plan.ui_plan.get("blockers"):
        lines += ["", "## Blockers (fail-closed)", ""]
        for blocker in [*plan.blockers, *plan.ui_plan.get("blockers", [])]:
            lines.append(f"- `{blocker.get('code')}` {json.dumps(blocker, ensure_ascii=False, sort_keys=True)}")
    lines += ["", "## Status table", "",
              "| status | value |", "| --- | --- |"]
    for key, value in plan.statuses.items():
        lines.append(f"| {key} | {value} |")
    if ui_report:
        lines.append(f"| UI apply fingerprint | `{ui_report.get('fingerprint')}` |")
    lines.append(f"| {STATUS_PUBLISHED_GAME_PASS} | not-run (no deployment, no game launch) |")
    lines += ["", "## Lock", "", f"- fingerprint: `{plan.lock['fingerprint']}`", ""]
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    out_dir = Path(args.out).resolve()
    agent_root = AGENT_OUT.resolve()
    try:
        out_dir.relative_to(agent_root)
    except ValueError:
        print(f"refusing to write outside {agent_root}: {out_dir}", file=sys.stderr)
        return 1
    real, fixtures, used = discover(Path(args.mods), Path(args.fixtures), args.use_fixtures)
    if not used:
        print("no Mod modules discovered (real or fixtures)", file=sys.stderr)
        return 1
    discovery = {"real": [str(path) for path in real], "fixtures": [str(path) for path in fixtures],
                 "used": [str(path) for path in used], "selected": "real" if used is real else "fixtures"}
    real_diagnostics = diagnose(real, args.original) if real else []
    if args.hybrid and real and fixtures:
        ok_real = {item["modId"]: item["path"] for item in real_diagnostics
                   if item["status"] == "OK" and not item.get("operationBlockers")}
        fixture_ids = {}
        for path in fixtures:
            for mod_id in _module_ids([path]):
                fixture_ids[mod_id] = path
        selected: list[Path] = []
        for mod_id, fixture_path in sorted(fixture_ids.items()):
            selected.append(Path(ok_real[mod_id]) if mod_id in ok_real else fixture_path)
        for mod_id, real_path in sorted(ok_real.items()):
            if mod_id not in fixture_ids:
                selected.append(Path(real_path))
        used = _dedupe_paths(selected)
        discovery["used"] = [str(path) for path in used]
        discovery["selected"] = "hybrid"
        discovery["hybridReal"] = sorted(set(ok_real) & set(fixture_ids))
        discovery["hybridFixtures"] = sorted(set(fixture_ids) - set(ok_real))
    print(json.dumps({"discovery": discovery}, ensure_ascii=False, indent=2))
    build_error = None
    try:
        plan = build_extension_plan(
            used,
            args.original,
            allow_synthetic_descriptors=not args.strict_descriptors,
            allow_blocked_ui=args.allow_blocked_ui,
            allow_partial_modules=args.allow_partial_modules,
        )
    except (ExtensionError, SdkError) as error:
        build_error = error
        if args.use_fixtures == "auto" and real and fixtures and used is real:
            # Cross-agent modules are not mergeable yet: keep their diagnostics
            # and fall back to the fixture ABI demonstration.
            discovery["selected"] = "fixtures"
            discovery["fallbackReason"] = error.as_dict()
            used = fixtures
            discovery["used"] = [str(path) for path in used]
            try:
                plan = build_extension_plan(
                    used,
                    args.original,
                    allow_synthetic_descriptors=not args.strict_descriptors,
                    allow_blocked_ui=args.allow_blocked_ui,
                    allow_partial_modules=False,
                )
                build_error = None
            except (ExtensionError, SdkError) as fallback_error:
                build_error = fallback_error
                plan = None
        else:
            plan = None
    if plan is None:
        payload = build_error.as_dict() if build_error else {"code": "UNKNOWN", "message": "build failed"}
        payload["discovery"] = discovery
        payload["realModuleDiagnostics"] = real_diagnostics
        if not args.dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "merge-error.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                                      encoding="utf-8")
            (out_dir / "module-diagnostics.json").write_text(
                json.dumps(real_diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2 if payload.get("code") in ("UI_ALLOCATION_BLOCKED", "MODULE_BLOCKED") else 1

    verify_lock(plan.lock)
    ui_report = None
    ui_error = None
    if args.apply_ui and not args.dry_run and plan.ui_plan["status"] != STATUS_BLOCKED:
        try:
            ui_report = apply_ui_plan(
                plan.ui_plan,
                args.original,
                args.ui_out,
                cook=args.cook,
                uasset_gui=args.uasset_gui,
                allow_blocked=args.allow_blocked_ui,
            )
        except ExtensionError as error:
            ui_error = error.as_dict()
            print(json.dumps(ui_error, ensure_ascii=False, indent=2), file=sys.stderr)

    if ui_report:
        body = dict(plan.lock)
        body.pop("fingerprint", None)
        body["statuses"] = dict(body.get("statuses") or {})
        body["statuses"][STATUS_COOKED_STATIC_PASS] = ui_report["status"]
        body["uiApplyStatus"] = ui_report["status"]
        body["uiApplyFingerprint"] = ui_report["fingerprint"]
        body["uiApplyAssets"] = list(ui_report["touchedAssets"])
        plan.lock = dict(body)
        plan.lock["fingerprint"] = _sha256_json(body)
        plan.statuses[STATUS_COOKED_STATIC_PASS] = ui_report["status"]
        verify_lock(plan.lock)

    report = plan.report()
    discovery["realModuleDiagnostics"] = real_diagnostics
    report["discovery"] = discovery
    report["realModuleDiagnostics"] = real_diagnostics
    report["uiApply"] = ui_report
    report["uiApplyError"] = ui_error
    report["statuses"] = dict(plan.statuses)
    if ui_report:
        report["statuses"][STATUS_COOKED_STATIC_PASS] = ui_report["status"]
    report["statuses"][STATUS_PUBLISHED_GAME_PASS] = "not-run"
    report["deployment"] = "none"
    report["pakBuilt"] = False
    report["gameLaunched"] = False

    if not args.dry_run:
        out_dir.mkdir(parents=True, exist_ok=True)
        paths = write_plan_artifacts(plan, out_dir)
        (out_dir / "module-diagnostics.json").write_text(
            json.dumps(real_diagnostics, ensure_ascii=False, indent=2), encoding="utf-8")
        paths["module-diagnostics.json"] = str(out_dir / "module-diagnostics.json")
        (out_dir / "r7-merge-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "r7-merge-report.md").write_text(
            _report_markdown(plan, ui_report, discovery), encoding="utf-8")
        paths["r7-merge-report.json"] = str(out_dir / "r7-merge-report.json")
        paths["r7-merge-report.md"] = str(out_dir / "r7-merge-report.md")
        print(json.dumps({"written": paths, "statuses": report["statuses"],
                          "lockFingerprint": plan.lock["fingerprint"],
                          "uiStatus": (ui_report or {}).get("status")},
                         ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"dryRun": True, "statuses": report["statuses"],
                          "lockFingerprint": plan.lock["fingerprint"],
                          "mergedAssets": [asset.key for asset in plan.merged_assets],
                          "uiStatus": plan.ui_plan["status"]}, ensure_ascii=False, indent=2))
    if ui_error:
        return 1
    if plan.ui_plan["status"] == STATUS_BLOCKED:
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mods", default=str(ROOT / "mods"))
    parser.add_argument("--fixtures", default=str(ROOT / "tests/r7_weapon_framework/fixtures"))
    parser.add_argument("--use-fixtures", choices=("auto", "always", "never"), default="auto")
    parser.add_argument("--hybrid", action="store_true",
                        help="use every real module that loads OK, with fixtures filling blocked IDs")
    parser.add_argument("--original", default=str(ROOT / "research/PTRD/json"))
    parser.add_argument("--out", default=str(AGENT_OUT / "merge"))
    parser.add_argument("--ui-out", default=str(AGENT_OUT / "ui"))
    parser.add_argument("--apply-ui", action="store_true")
    parser.add_argument("--cook", action="store_true", help="cook UI via UAssetGUI and verify readback")
    parser.add_argument("--uasset-gui", default=None)
    parser.add_argument("--allow-blocked-ui", action="store_true")
    parser.add_argument("--allow-partial-modules", action="store_true",
                        help="exclude blocked modules and continue (reported as partial)")
    parser.add_argument("--strict-descriptors", action="store_true",
                        help="reject modules without a real descriptor")
    parser.add_argument("--dry-run", action="store_true")
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
