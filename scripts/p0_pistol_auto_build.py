"""Build Mod C: switch the ordinary pistol from semi-auto to full-auto.

The only mutation is the ``shooting_mode_auto?`` BoolProperty of
``Table_gun_data`` row ``"1"`` (Light Pistol / ``MP_bp_pistal_light_child``).
The 15 GB base Pak is opened read-only through repak.  Every run is
re-runnable; a UAssetGUI fromjson -> tojson roundtrip must reproduce the
baseline JSON except for that single boolean before a Pak is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_PAK = ROOT / "G2Depart_v1.0.52/G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak"
REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"
UASSETGUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"

ASSET_REL = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"
ROW = "1"
AUTO_FIELD = "shooting_mode_auto?_23_6C6313F744473A18F2C669A0F50F6DA6"

# Verified baseline: row 1 is the Light Pistol (gun_type enum index 2),
# distinct from Heavy Pistol row 2 and Revolver row 9.
BASE_EXPECTED_ROW1 = {
    "gun_type_number_3_DAC6A7914A76C79663E5E2A684E97FC9": 1,
    "gun_damage_9_BDAB6E634FF077C49F7977895B6ABE01": 375.0,
    "shooting_range_17_AF99360C4CD58C7DBCDF1E9B68B18D2E": 1600.0,
    "shooting_delay_11_0AEA592546AD2D3BC962819F57204972": 0.2,
    "ammo_max_90_C93C6D174F8C46E4DEA7099B94452220": 12,
}
BASE_EXPECTED_AUTO = {
    "1": False,
    "2": False,
    "3": False,
    "4": True,
    "5": True,
    "6": False,
    "7": True,
    "8": False,
    "9": True,
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_optional(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def run(command: list[str], log: list[list[str]]) -> None:
    log.append(command)
    completed = subprocess.run(command, check=False, capture_output=True)
    if completed.returncode != 0:
        raise RuntimeError(
            f"command failed ({completed.returncode}): {command}\n"
            f"stdout={completed.stdout.decode('utf-8', 'replace')}\n"
            f"stderr={completed.stderr.decode('utf-8', 'replace')}"
        )


def ensure_base_assets(base_pak: Path, base_dir: Path, log: list[list[str]]) -> dict:
    base_dir.mkdir(parents=True, exist_ok=True)
    stat = base_pak.stat()
    meta_path = base_dir / "cache.json"
    expected_meta = {"pak": str(base_pak), "size": stat.st_size, "mtime_ns": stat.st_mtime_ns}
    present = all((base_dir / (Path(ASSET_REL).name + ext)).is_file() for ext in (".uasset", ".uexp"))
    if present and meta_path.is_file():
        cached = json.loads(meta_path.read_text(encoding="utf-8"))
        if cached.get("source") == expected_meta:
            return cached
    for ext in (".uasset", ".uexp"):
        entry = ASSET_REL + ext
        log.append([str(REPAK), "get", str(base_pak), entry])
        completed = subprocess.run([str(REPAK), "get", str(base_pak), entry], check=True,
                                   capture_output=True)
        (base_dir / (Path(ASSET_REL).name + ext)).write_bytes(completed.stdout)
    cache = {
        "source": expected_meta,
        "hashes": {
            ext: sha256_file(base_dir / (Path(ASSET_REL).name + ext))
            for ext in (".uasset", ".uexp")
        },
    }
    meta_path.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    return cache


def to_json(uasset: Path, out_json: Path, log: list[list[str]]) -> None:
    out_json.parent.mkdir(parents=True, exist_ok=True)
    run([str(UASSETGUI), "tojson", str(uasset), str(out_json), "VER_UE4_27"], log)
    if not out_json.is_file():
        raise RuntimeError(f"UAssetGUI produced no JSON for {uasset}")


def from_json(in_json: Path, uasset: Path, log: list[list[str]]) -> None:
    run([str(UASSETGUI), "fromjson", str(in_json), str(uasset)], log)


def rows_of(asset: dict) -> dict[str, dict]:
    exports = asset.get("Exports")
    if not isinstance(exports, list) or len(exports) != 1:
        raise RuntimeError("expected exactly one Table export")
    table = exports[0].get("Table")
    if not isinstance(table, dict) or not isinstance(table.get("Data"), list):
        raise RuntimeError("expected a DataTable export")
    rows: dict[str, dict] = {}
    for row in table["Data"]:
        name = row.get("Name")
        if not isinstance(name, str) or name in rows:
            raise RuntimeError(f"duplicate/invalid row name: {name!r}")
        rows[name] = row
    return rows


def property_of(row: dict, name: str) -> dict:
    matches = [prop for prop in row["Value"] if prop.get("Name") == name]
    if len(matches) != 1:
        raise RuntimeError(f"expected exactly one property {name!r} in row {row.get('Name')!r}")
    return matches[0]


def bool_value(prop: dict) -> bool:
    value = prop.get("Value")
    if not isinstance(value, bool):
        raise RuntimeError(f"expected BoolProperty value, got {value!r}")
    return value


def auto_values(asset: dict) -> dict[str, bool]:
    rows = rows_of(asset)
    return {name: bool_value(property_of(row, AUTO_FIELD)) for name, row in rows.items()}


def numeric(prop: dict) -> float:
    value = prop.get("Value")
    if isinstance(value, str):
        if value in ("+0", "-0", "0"):
            return 0.0
        raise RuntimeError(f"unexpected float string {value!r}")
    return float(value)


def row1_values(asset: dict) -> dict:
    row = rows_of(asset)[ROW]
    values = {}
    for name in BASE_EXPECTED_ROW1:
        if name.endswith("gun_type_number_3_DAC6A7914A76C79663E5E2A684E97FC9") or \
                name.endswith("ammo_max_90_C93C6D174F8C46E4DEA7099B94452220"):
            values[name] = int(property_of(row, name)["Value"])
        else:
            values[name] = numeric(property_of(row, name))
    return values


def close_int(value: int, expected: int) -> bool:
    return value == expected


def close_float(value: float, expected: float) -> bool:
    return abs(value - expected) <= 1e-6


def json_without_auto(asset: dict, value: bool) -> dict:
    """Deep copy with row 1's auto flag forced to *value* (for exact diffing)."""
    clone = json.loads(json.dumps(asset, ensure_ascii=False))
    property_of(rows_of(clone)[ROW], AUTO_FIELD)["Value"] = value
    return clone


def build(out_dir: Path, base_pak: Path) -> dict:
    base_dir = ROOT / "build/scratch/P0Pistol/base"
    build_dir = ROOT / "build/p0-pistol"
    log: list[list[str]] = []

    cache = ensure_base_assets(base_pak, base_dir, log)
    base_uasset = base_dir / "Table_gun_data.uasset"
    base_uexp = base_dir / "Table_gun_data.uexp"
    base_json = base_dir / "Table_gun_data.json"
    to_json(base_uasset, base_json, log)
    baseline = json.loads(base_json.read_text(encoding="utf-8"))

    if auto_values(baseline) != BASE_EXPECTED_AUTO:
        raise RuntimeError(f"baseline auto flags drifted: {auto_values(baseline)!r}")

    base_row1 = row1_values(baseline)
    for name, expected in BASE_EXPECTED_ROW1.items():
        got = base_row1[name]
        ok = close_int(got, expected) if isinstance(expected, int) else close_float(got, expected)
        if not ok:
            raise RuntimeError(f"baseline row 1 drifted: {name}={got!r}, expected {expected!r}")

    target = json.loads(json.dumps(baseline, ensure_ascii=False))
    property_of(rows_of(target)[ROW], AUTO_FIELD)["Value"] = True

    variant_json = build_dir / "variant_Pistol_Auto.json"
    variant_json.parent.mkdir(parents=True, exist_ok=True)
    variant_json.write_text(json.dumps(target, ensure_ascii=False), encoding="utf-8")

    staging = build_dir / "staging" / Path(ASSET_REL).parent
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for ext in (".uasset", ".uexp"):
        shutil.copy2(base_dir / (Path(ASSET_REL).name + ext), staging / (Path(ASSET_REL).name + ext))
    staged_uasset = staging / "Table_gun_data.uasset"

    from_json(variant_json, staged_uasset, log)

    readback_json = build_dir / "readback" / "Pistol_Auto.json"
    readback_json.parent.mkdir(parents=True, exist_ok=True)
    to_json(staged_uasset, readback_json, log)
    readback = json.loads(readback_json.read_text(encoding="utf-8"))

    if auto_values(readback)[ROW] is not True:
        raise RuntimeError(f"row {ROW} auto flag did not roundtrip: {auto_values(readback)!r}")
    if auto_values(readback) != {**BASE_EXPECTED_AUTO, ROW: True}:
        raise RuntimeError(f"other rows' auto flags changed: {auto_values(readback)!r}")
    if json_without_auto(readback, False) != baseline:
        raise RuntimeError("readback differs from baseline outside the row 1 auto flag")

    staged_uexp = staging / "Table_gun_data.uexp"
    if sha256_file(staged_uasset) != cache["hashes"][".uasset"]:
        raise RuntimeError("head .uasset unexpectedly changed; only .uexp may carry values")
    base_uexp_bytes = base_uexp.read_bytes()
    new_uexp_bytes = staged_uexp.read_bytes()
    if len(base_uexp_bytes) != len(new_uexp_bytes):
        raise RuntimeError("uexp size changed unexpectedly")
    diff_offsets = [index for index, (a, b) in enumerate(zip(base_uexp_bytes, new_uexp_bytes)) if a != b]
    if len(diff_offsets) != 1:
        raise RuntimeError(f"expected exactly one changed uexp byte, got {len(diff_offsets)}")

    members = {}
    for ext in (".uasset", ".uexp"):
        path = staging / ("Table_gun_data" + ext)
        members[ASSET_REL + ext] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}

    out_dir.mkdir(parents=True, exist_ok=True)
    out_pak = out_dir / "Pistol_Auto_P.pak"
    temporary = out_dir / "Pistol_Auto_P.tmp.pak"
    run([str(REPAK), "pack", str(build_dir / "staging"), str(temporary),
         "--version", "V11", "--compression", "Zlib", "--mount-point", "../../../"], log)
    info = subprocess.run([str(REPAK), "info", str(temporary)], check=True,
                          capture_output=True).stdout.decode("utf-8", "replace")
    for needle in ("mount point: ../../../", "version: V11", "compression: Zlib"):
        if needle not in info:
            raise RuntimeError(f"pak info missing {needle!r}:\n{info}")
    listed = sorted(line.strip() for line in subprocess.run(
        [str(REPAK), "list", str(temporary)], check=True, capture_output=True
    ).stdout.decode("utf-8").splitlines() if line.strip())
    if listed != sorted(members):
        raise RuntimeError(f"pak members {listed} != {sorted(members)}")
    out_pak.unlink(missing_ok=True)
    temporary.replace(out_pak)

    record = {
        "variant": "Pistol_Auto",
        "pak": str(out_pak),
        "pakSha256": sha256_file(out_pak),
        "assetGroup": ASSET_REL,
        "row": ROW,
        "field": AUTO_FIELD,
        "propertyType": "BoolPropertyData",
        "baseValue": False,
        "targetValue": True,
        "readbackValue": True,
        "baseRow1Values": base_row1,
        "allRowsAutoBase": BASE_EXPECTED_AUTO,
        "allRowsAutoReadback": auto_values(readback),
        "untouchedRowsEqualBase": True,
        "untouchedFieldsEqualBase": True,
        "uexpDiff": {"byteCount": len(diff_offsets), "offsets": diff_offsets},
        "members": members,
        "log": log,
        "builtAtUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    manifest = out_dir / "Pistol_Auto_P.manifest.json"
    manifest.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")

    build_log = {
        "basePak": str(base_pak.resolve()),
        "basePakStat": {
            "size": base_pak.stat().st_size,
            "mtime_ns": base_pak.stat().st_mtime_ns,
        },
        "basePakSha256File": _read_optional(ROOT / "build/P0Camera/base_pak.sha256"),
        "baseAssetHashes": cache["hashes"],
        "assetGroup": ASSET_REL,
        "row": ROW,
        "field": AUTO_FIELD,
        "record": record,
        "commands": log,
    }
    (out_dir / "build.log.json").write_text(
        json.dumps(build_log, indent=2, sort_keys=True), encoding="utf-8"
    )
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-pak", type=Path, default=BASE_PAK)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist/P0Pistol")
    args = parser.parse_args(argv)
    record = build(args.out_dir, args.base_pak.resolve())
    print(json.dumps({
        "pak": record["pak"],
        "pakSha256": record["pakSha256"],
        "row": record["row"],
        "field": record["field"],
        "baseValue": record["baseValue"],
        "readbackValue": record["readbackValue"],
        "uexpDiff": record["uexpDiff"],
        "members": record["members"],
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
