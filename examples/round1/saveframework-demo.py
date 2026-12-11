#!/usr/bin/env python3
"""Offline SaveFramework demo.

Writes only inside a TemporaryDirectory (or the ``--workdir`` subdirectory),
uses opaque bytes, and never touches G2_depart, a Pak or a game ``.sav``.

Run:
    python examples/round1/saveframework-demo.py
    python examples/round1/saveframework-demo.py --workdir D:/tmp/demo
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "save_framework", ROOT / "frameworks" / "save_framework.py"
)
SF = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SF
SPEC.loader.exec_module(SF)

MANUAL_BYTES = b"manual-slot-bytes\x00\xff"


def build_profile(version: str = "1.0.0"):
    profile = SF.ModProfile(profile_id="demo-profile", game_version="1.0.5")
    profile.add(SF.ModRecord("demo.pistol", version, "1" * 64, group="autofire"))
    profile.add(SF.ModRecord("demo.camera", "0.3.0", "2" * 64, group="autofire"))
    profile.add(SF.ModRecord("demo.hud", "2.0.0", "3" * 64))
    profile.set_order(["demo.pistol", "demo.camera", "demo.hud"])
    profile.set_winner("autofire", "demo.pistol")
    return profile.effective()


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline SaveFramework demo")
    parser.add_argument("--workdir", default=None, help="directory outside the game tree")
    args = parser.parse_args()

    temporary = None
    if args.workdir:
        workdir = Path(args.workdir).expanduser().resolve() / "saveframework-demo"
        workdir.mkdir(parents=True, exist_ok=True)
    else:
        temporary = tempfile.TemporaryDirectory(prefix="saveframework-demo-")
        workdir = Path(temporary.name)

    repo = SF.SaveRepository(workdir / "repo")
    effective = build_profile()

    repo.save_manual(1, MANUAL_BYTES, mods=effective)
    repo.save_manual(2, b"new world", mods=effective)
    for index in range(16):
        repo.autosave(("autosave-%02d" % index).encode("ascii"), world_slot="manual-002", mods=effective)
    autosave_ids = [record.slot_id for record in repo.list_slots() if record.kind == "autosave"]

    backup = repo.backup("demo")
    repo.save_manual(1, b"changed-again", mods=effective)
    restore = repo.restore(backup.backup_id, confirm=True)
    restored_bytes = repo.read_slot("manual-001").payload

    bundle = workdir / "bundle.json"
    export = repo.export_bundle(bundle, note="offline demo")
    clone = SF.SaveRepository(workdir / "repo-copy")
    imported = clone.import_bundle(bundle, confirm=True)

    newer = build_profile("1.1.0")
    mismatch = SF.classify_mismatch(repo.read_slot("manual-001").mods, newer)
    verify = repo.verify_all()

    assert restored_bytes == MANUAL_BYTES, "restore did not return the original bytes"
    assert not autosave_ids, "world autosave generated history slots"
    assert len(repo.list_slots()) == 2, "world identity changed during autosave"
    assert repo.read_slot("manual-002").payload == b"autosave-15"
    assert len(imported["imported"]) == len(repo.list_slots())
    assert "manual-001" in imported["imported"]
    assert mismatch.verdict == "compatible-with-warnings", mismatch.verdict
    assert verify["ok"], verify

    summary = {
        "frameworkApi": SF.FRAMEWORK_API,
        "workdir": workdir.name,
        "worldSlots": 2,
        "manualCapacity": None,  # no hard-coded cap by default
        "generatedHistorySlots": len(autosave_ids),
        "autosaveWorld": "manual-002",
        "backupId": backup.backup_id,
        "restored": restore["restored"],
        "preRestoreBackup": restore["preBackup"],
        "exportedSlots": export["slotCount"],
        "importedSlots": len(imported["imported"]),
        "mismatchVerdict": mismatch.verdict,
        "mismatchCodes": [item.code for item in mismatch.findings],
        "verifyOk": verify["ok"],
        "runtimeIntegration": False,
        "gameSaveTouched": False,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if temporary is not None:
        temporary.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
