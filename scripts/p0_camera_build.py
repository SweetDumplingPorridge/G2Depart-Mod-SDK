"""Build deterministic, conflicting A/B Paks for Aya's camera weapon.

Variant A: damage x2, range +500 (5 m), angle (spread) x1.25
Variant B: damage x1.5, range +1000 (10 m), angle unchanged

Only `Table_gun_data` row "8" is modified.  Every step is re-runnable; the
15 GB base Pak is opened read-only through repak.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_PAK = ROOT / "G2Depart_v1.0.52/G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak"
REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"
UASSETGUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"

ASSET_REL = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"
ROW = "8"

FIELDS = {
    "damage": "gun_damage_9_BDAB6E634FF077C49F7977895B6ABE01",
    "range": "shooting_range_17_AF99360C4CD58C7DBCDF1E9B68B18D2E",
    "spread": "shooting_spread_13_1CC6CA1D44AF077407A81E98A8E572B0",
}

# Original values are asserted at build time; a drift fails loudly.
# Range/spread units: 1 m = 100 u (see docs/P0-相机武器-字段调查.md).
BASE_EXPECTED = {"damage": 500.0, "range": 900.0, "spread": 0.0}
VARIANTS = {
    "A": {"damage": ("mul", 2.0), "range": ("add", 5 * 100.0), "spread": ("mul", 1.25)},
    "B": {"damage": ("mul", 1.5), "range": ("add", 10 * 100.0), "spread": ("mul", 1.0)},
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _read_optional(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return None


def run(command: list[str], log: list[list[str]]) -> None:
    log.append(command)
    subprocess.run(command, check=True)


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
        with (base_dir / (Path(ASSET_REL).name + ext)).open("wb") as handle:
            log.append([str(REPAK), "get", str(base_pak), entry])
            completed = subprocess.run([str(REPAK), "get", str(base_pak), entry], check=True,
                                       capture_output=True)
            handle.write(completed.stdout)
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


def row_of(asset: dict, name: str) -> dict:
    rows = asset["Exports"][0]["Table"]["Data"]
    matches = [row for row in rows if row["Name"] == name]
    if len(matches) != 1:
        raise RuntimeError(f"expected exactly one row {name!r}, found {len(matches)}")
    return matches[0]


def field_of(row: dict, property_name: str) -> dict:
    matches = [prop for prop in row["Value"] if prop["Name"] == property_name]
    if len(matches) != 1:
        raise RuntimeError(f"expected exactly one property {property_name!r}")
    return matches[0]


def numeric(prop: dict) -> float:
    value = prop["Value"]
    if isinstance(value, str):  # UAssetGUI writes float zero as "+0"
        return 0.0
    return float(value)


def read_values(asset: dict) -> dict:
    row = row_of(asset, ROW)
    return {key: numeric(field_of(row, name)) for key, name in FIELDS.items()}


def apply_variant(base_values: dict, spec: dict) -> dict:
    result = {}
    for key, (op, amount) in spec.items():
        if op == "mul":
            result[key] = f32(base_values[key] * amount)
        elif op == "add":
            result[key] = f32(base_values[key] + amount)
        else:
            raise ValueError(op)
    return result


def build_variant(label: str, base_json: Path, base_dir: Path, build_dir: Path,
                  out_pak: Path, log: list[list[str]]) -> dict:
    asset = json.loads(base_json.read_text(encoding="utf-8"))
    base_values = read_values(asset)
    for key, expected in BASE_EXPECTED.items():
        if abs(base_values[key] - expected) > 1e-6:
            raise RuntimeError(f"base row drifted: {key}={base_values[key]!r}, expected {expected}")

    target_values = apply_variant(base_values, VARIANTS[label])
    row = row_of(asset, ROW)
    for key, name in FIELDS.items():
        value = target_values[key]
        field_of(row, name)["Value"] = value  # zero serialises back as "+0"

    variant_json = build_dir / f"variant_{label}.json"
    variant_json.parent.mkdir(parents=True, exist_ok=True)
    variant_json.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")

    staging = build_dir / "staging" / label / Path(ASSET_REL).parent
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    for ext in (".uasset", ".uexp"):
        shutil.copy2(base_dir / (Path(ASSET_REL).name + ext), staging / (Path(ASSET_REL).name + ext))

    staged_uasset = staging / (Path(ASSET_REL).name + ".uasset")
    from_json(variant_json, staged_uasset, log)

    readback_json = build_dir / "readback" / f"variant_{label}.json"
    to_json(staged_uasset, readback_json, log)
    readback = json.loads(readback_json.read_text(encoding="utf-8"))
    verified = read_values(readback)
    for key in FIELDS:
        if abs(verified[key] - target_values[key]) > 1e-6:
            raise RuntimeError(
                f"variant {label} readback mismatch: {key}={verified[key]!r} != {target_values[key]!r}"
            )

    members = {}
    for ext in (".uasset", ".uexp"):
        path = staging / (Path(ASSET_REL).name + ext)
        if not path.is_file():
            raise RuntimeError(f"UAssetGUI did not write {path}")
        members[ASSET_REL + ext] = {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
    if members[ASSET_REL + ".uasset"]["sha256"] != sha256_file(base_dir / (Path(ASSET_REL).name + ".uasset")):
        raise RuntimeError("head .uasset unexpectedly changed; only .uexp should carry values")

    temporary = out_pak.parent / (out_pak.stem + ".tmp.pak")
    temporary.parent.mkdir(parents=True, exist_ok=True)
    run([str(REPAK), "pack", str(build_dir / "staging" / label), str(temporary),
         "--version", "V11", "--compression", "Zlib", "--mount-point", "../../../"], log)
    info = subprocess.run([str(REPAK), "info", str(temporary)], check=True,
                          capture_output=True).stdout.decode("utf-8", "replace")
    for needle in ("mount point: ../../../", "version: V11", "compression: Zlib"):
        if needle not in info:
            raise RuntimeError(f"{label}: pak info missing {needle!r}:\n{info}")
    listed = sorted(line.strip() for line in subprocess.run(
        [str(REPAK), "list", str(temporary)], check=True, capture_output=True
    ).stdout.decode("utf-8").splitlines() if line.strip())
    if listed != sorted(members):
        raise RuntimeError(f"{label}: pak members {listed} != {sorted(members)}")
    out_pak.parent.mkdir(parents=True, exist_ok=True)
    out_pak.unlink(missing_ok=True)
    temporary.replace(out_pak)

    record = {
        "variant": label,
        "pak": str(out_pak),
        "pakSha256": sha256_file(out_pak),
        "assetGroup": ASSET_REL,
        "row": ROW,
        "baseValues": base_values,
        "targetValues": target_values,
        "readbackValues": verified,
        "members": members,
        "log": log,
        "builtAtUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    manifest = out_pak.with_suffix(".manifest.json")
    manifest.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-pak", type=Path, default=BASE_PAK)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist/P0Camera")
    parser.add_argument("--only", choices=sorted(VARIANTS), action="append")
    args = parser.parse_args(argv)

    base_dir = ROOT / "build/scratch/P0Camera/base"
    build_dir = ROOT / "build/p0-camera"
    log: list[list[str]] = []

    cache = ensure_base_assets(args.base_pak.resolve(), base_dir, log)
    base_json = base_dir / "Table_gun_data.json"
    to_json(base_dir / (Path(ASSET_REL).name + ".uasset"), base_json, log)

    results = []
    for label in args.only or sorted(VARIANTS):
        out_pak = args.out_dir / f"Camera_{label}_P.pak"
        results.append(build_variant(label, base_json, base_dir, build_dir, out_pak, log))

    uexp_hashes = {record["variant"]: record["members"][ASSET_REL + ".uexp"]["sha256"]
                   for record in results}
    if len(set(uexp_hashes.values())) != len(uexp_hashes):
        raise RuntimeError(f"variants unexpectedly share .uexp: {uexp_hashes}")

    build_log = {
        "basePak": str(args.base_pak.resolve()),
        "basePakStat": {
            "size": args.base_pak.stat().st_size,
            "mtime_ns": args.base_pak.stat().st_mtime_ns,
        },
        "basePakSha256File": _read_optional(ROOT / "build/P0Camera/base_pak.sha256"),
        "baseAssetHashes": cache["hashes"],
        "row": ROW,
        "fieldNames": FIELDS,
        "variants": results,
        "commands": log,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "build.log.json").write_text(
        json.dumps(build_log, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(json.dumps({
        "outputs": [record["pak"] for record in results],
        "sha256": {record["variant"]: record["pakSha256"] for record in results},
        "uexp": uexp_hashes,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
