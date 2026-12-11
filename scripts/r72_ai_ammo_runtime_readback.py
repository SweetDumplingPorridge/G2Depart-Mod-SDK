"""Read post-run Heavy XL teammate ammo snapshot evidence from an isolated scenario.

The scenario is produced by ``r72_visual_fixture.launch(..., ai_heavy_ammo=True)``. Before the
game runs it seeds one teammate ammo snapshot into ``GG_save_D_AI_5.sav``. After the game writes
its dynamic saves, this tool re-reads the final teammate and player saves and reports whether the
seeded snapshot survived independently:

* PASS    snapshot present, equal to the fixture counts, and teammate bytes differ from player bytes
* FAIL    snapshot absent/inconsistent, or teammate save is byte-identical to the player save
* UNKNOWN scenario metadata or save evidence is unavailable

Cast, actual firing and gameplay acceptance are never claimed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from r72_auto_verify import load_save, tag
from r72_heavy_ai_ammo_save import read_snapshot, slot_fields

UNKNOWN_GAPS = ("cast", "actual firing", "gameplay acceptance")
COUNTS = ("magazine", "reserve", "bullet")


def _resolve(path):
    return Path(path).expanduser().resolve(strict=False)


def _sha256(path):
    if path is None:
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def _has_field(data, name):
    return tag(name.encode("ascii")).lower() in data.lower()


def readback(scenario_path):
    """Return a deterministic evidence report for one isolated visual scenario.

    Pure: reads only the scenario and the save files named by it, never writes anything.
    """
    scenario_path = Path(scenario_path)
    if scenario_path.is_dir():
        scenario_path = scenario_path / "scenario.json"
    scenario_path = _resolve(scenario_path)
    report = {
        "status": "UNKNOWN",
        "reason": "",
        "scenario": str(scenario_path),
        "profile": None,
        "slot": None,
        "gunRow": None,
        "before": {name: None for name in COUNTS},
        "after": {name: None for name in COUNTS},
        "playerSave": None,
        "aiSave": None,
        "snapshotFields": None,
        "checks": {"snapshotPresent": False, "snapshotConsistent": False, "independentBytes": False},
        "unknown": list(UNKNOWN_GAPS),
    }
    failures = []
    unavailable = []

    def finish():
        if failures:
            report["status"] = "FAIL"
            report["reason"] = "; ".join(failures)
        elif unavailable:
            report["status"] = "UNKNOWN"
            report["reason"] = "; ".join(unavailable)
        else:
            report["status"] = "PASS"
            report["reason"] = "teammate ammo snapshot persisted and teammate save is independent"
        return report
    if not scenario_path.is_file():
        unavailable.append(f"scenario unavailable: {scenario_path}")
        return finish()
    try:
        scenario = json.loads(scenario_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        unavailable.append(f"scenario unreadable: {error}")
        return finish()
    if not isinstance(scenario, dict):
        unavailable.append("scenario is not a JSON object")
        return finish()

    profile = _resolve(scenario_path.parent / "User")
    report["profile"] = str(profile)
    fixture = scenario.get("aiAmmoFixture")
    if not isinstance(fixture, dict):
        unavailable.append("scenario has no aiAmmoFixture")
        return finish()

    slot = fixture.get("slot")
    gun_row = fixture.get("gunRow")
    try:
        fields = tuple(fixture.get("fields") or slot_fields(slot))
    except (TypeError, ValueError):
        fields = ()
    metadata_ok = (type(slot) is int and slot in (1, 2, 3)
                   and type(gun_row) is int and 0 < gun_row <= 0x7fffffff
                   and bool(fields) and all(isinstance(name, str) and name for name in fields))
    for name in COUNTS:
        value = fixture.get(name)
        report["before"][name] = value
        if type(value) is not int or value < 0:
            metadata_ok = False
    if not metadata_ok:
        unavailable.append("aiAmmoFixture slot, gun row, fields or counts unavailable")
        return finish()
    report["slot"] = slot
    report["gunRow"] = gun_row
    report["snapshotFields"] = {"expected": list(fields), "present": []}
    ai_path = None
    fixture_save = fixture.get("save")
    if not isinstance(fixture_save, str) or not fixture_save:
        unavailable.append("aiAmmoFixture save path unavailable")
    else:
        candidate = _resolve(fixture_save)
        if not candidate.is_relative_to(profile):
            failures.append(f"teammate save outside isolated profile: {candidate}")
        else:
            ai_path = candidate

    player_path = None
    before_meta = scenario.get("before")
    player_save = before_meta.get("path") if isinstance(before_meta, dict) else None
    if not isinstance(player_save, str) or not player_save:
        player_save = str(profile / "Saved/SaveGames/GG_save_D_0.sav")
    player_candidate = _resolve(player_save)
    if not player_candidate.is_relative_to(profile):
        failures.append(f"player save outside isolated profile: {player_candidate}")
    else:
        player_path = player_candidate

    ai_sha = _sha256(ai_path)
    player_sha = _sha256(player_path)
    fixture_sha = fixture.get("sha256")
    if ai_path is not None:
        report["aiSave"] = {
            "path": str(ai_path),
            "sha256": ai_sha,
            "fixtureSha256": fixture_sha if isinstance(fixture_sha, str) else None,
            "changedSinceFixture": (ai_sha is not None and isinstance(fixture_sha, str)
                                    and ai_sha != fixture_sha),
        }
    if player_path is not None:
        report["playerSave"] = {"path": str(player_path), "sha256": player_sha}
    ai_data = None
    if ai_path is not None:
        try:
            ai_data = load_save(ai_path)
        except (OSError, ValueError) as error:
            unavailable.append(f"teammate save unreadable: {error}")

    if ai_data is not None:
        present = [name for name in fields if _has_field(ai_data, name)]
        report["snapshotFields"]["present"] = present
        try:
            snapshot = read_snapshot(ai_data, slot, gun_row)
        except ValueError as error:
            unavailable.append(f"teammate snapshot unreadable: {error}")
        else:
            if snapshot is None:
                if fields[0] in present:
                    failures.append("snapshot inconsistent: stored identity does not match gun row")
                else:
                    failures.append("snapshot absent from final teammate save")
            else:
                after = {"magazine": snapshot.magazine, "reserve": snapshot.reserve,
                         "bullet": snapshot.bullet}
                report["after"] = after
                report["checks"]["snapshotPresent"] = True
                if after == report["before"]:
                    report["checks"]["snapshotConsistent"] = True
                else:
                    failures.append(f"snapshot inconsistent: {after} != {report['before']}")
    if ai_sha is not None and player_sha is not None:
        independent = ai_sha != player_sha
        report["checks"]["independentBytes"] = independent
        if not independent:
            failures.append("teammate save bytes equal player save")
    else:
        unavailable.append("dynamic save hash unavailable for independence check")

    return finish()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("scenario", type=Path, help="scenario.json or the isolated scenario directory")
    args = parser.parse_args(argv)
    report = readback(args.scenario)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())