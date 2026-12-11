"""Exercise legacy SMG save migration through an actual isolated game write."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil

from r72_auto_verify import check_map, load_save, tag, verify_pak
from r72_feedback_candidate import B, RELEASE
from r72_sdk_save import map_value, seed_equipment_map
from r72_smg_save_migration import FIELDS


def read_magazines(path):
    data = load_save(path)
    return {name: map_value(data, name.encode(), 4) for name in FIELDS}


def default_magazines(candidate):
    asset = B.load(candidate / "GG_save_D-readback.json")
    defaults, = (export["Data"] for export in asset["Exports"] if export["ObjectName"] == "Default__GG_save_D_C")
    slot = "MP_weapon_attach_name_Enum::NewEnumerator4"
    result = {}
    for name in FIELDS:
        values, = (prop["Value"] for prop in defaults if prop["Name"] == name)
        result[name], = (value["Value"] for key, value in values if key["EnumValue"] == slot)
    B.check(set(result.values()) == {7}, "the native save defaults no longer use the stock magazine")
    return result


def effective_magazines(path, defaults, encoded_values):
    data = load_save(path).lower()
    omitted = [field for field in defaults if tag(field.encode()).lower() not in data]
    effective = {field: defaults[field] if field in omitted else row for field, row in encoded_values.items()}
    return effective, omitted


def evaluate(candidate, folder, report_name="smg-save-migration.json"):
    runtime = B.load(folder / "battle.json")
    relative = "GG_save_D_0.sav"
    dynamic = folder / "seed" / relative
    before = read_magazines(dynamic)
    B.check(list(before.values()) == [130, -1, None, 130, 0, None], "unexpected seeded magazine map")
    target = folder / "User-battle/Saved/SaveGames" / relative
    after = read_magazines(target)
    defaults = default_magazines(candidate)
    effective, omitted = effective_magazines(target, defaults, after)
    expected_after = {field: defaults[field] if row is None or row < 1 else row for field, row in before.items()}
    source = candidate / "fixtures/ptrd-stale-drum/SaveGames"
    expected = B.load(source.parent / "save-manifest.json")
    source_preserved = all(B.sha(source / name) == digest for name, digest in expected.items())
    wrote_save = B.sha(dynamic) != B.sha(target)
    passed = runtime["status"] == "PASS" and wrote_save and source_preserved and effective == expected_after
    result = {"status": "PASS" if passed else "FAIL", "beforeEncoded": before, "afterEncoded": after,
              "omittedNativeDefaultMaps": omitted,
              "cookedDefaults": defaults, "afterEffective": effective, "expectedAfterEffective": expected_after,
              "runtimeSave": str(target), "runtimeSha256": B.sha(target),
              "engineWriteObserved": wrote_save, "sourcePreserved": source_preserved}
    B.dump(result, folder / report_name)
    print(result, flush=True)
    return int(not passed)


def reload_migrated_save(candidate, folder, pak):
    original = folder / "User-battle/Saved/SaveGames"
    before = original / "GG_save_D_0.sav"
    original_hash = B.sha(before)
    reload_folder = folder / "reload"
    reload_folder.mkdir()
    defaults = default_magazines(candidate)
    expected, _ = effective_magazines(before, defaults, read_magazines(before))
    runtime = check_map(original, reload_folder, pak, "battle", timeout=115)
    copied = reload_folder / "User-battle/Saved/SaveGames" / before.name
    actual, omitted = effective_magazines(copied, defaults, read_magazines(copied))
    source_preserved = B.sha(before) == original_hash
    passed = runtime["status"] == "PASS" and actual == expected and source_preserved
    result = {"status": "PASS" if passed else "FAIL", "expectedAfterReload": expected,
              "afterReload": actual, "omittedNativeDefaultMaps": omitted, "sourcePreserved": source_preserved,
              "engineWroteDifferentBytes": B.sha(copied) != original_hash, "runtime": str(reload_folder / "battle.json")}
    B.dump(result, folder / "smg-save-reload.json")
    print(result, flush=True)
    return int(not passed)


def probe(candidate):
    candidate = candidate.resolve(strict=True)
    B.check(candidate.parent == RELEASE.resolve(), "select an R72 candidate")
    pak, _, _ = verify_pak(candidate)
    source = candidate / "fixtures/ptrd-stale-drum/SaveGames"
    expected = B.load(source.parent / "save-manifest.json")
    B.check({file.name: B.sha(file) for file in source.glob("*.sav")} == expected, "unexpected input fixture")
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d-%H%M%S-%f")
    folder = candidate / "verification" / f"smg-save-migration-{stamp}"
    seed = folder / "seed"
    shutil.copytree(source, seed)
    dynamic = seed / "GG_save_D_0.sav"

    data = load_save(dynamic)
    for field, value in ((FIELDS[1], -1), (FIELDS[4], 0)):
        data = seed_equipment_map(data, field.encode(), 4, value)
    dynamic.write_bytes(data)
    print(folder, flush=True)
    check_map(seed, folder, pak, "battle", timeout=115, ptrd_regression=True)
    return evaluate(candidate, folder) or reload_migrated_save(candidate, folder, pak)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    raise SystemExit(probe(parser.parse_args().candidate))
