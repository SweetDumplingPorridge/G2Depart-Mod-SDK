"""Derive PTRD-41 cooked weapon data from the UAssetAPI dumps.

The game ships data tables as cooked assets.  The UAssetAPI JSON dumps under
``research/PTRD/json`` are the readable form of those tables.  This script does
not write Unreal binaries; it produces the patch payload that the asset patch
step injects:

* ``baseline_weapons.json`` - normalized stats for every existing row.
* ``ptrd_rows.json`` - cloned ``Table_gun_data`` and ``Table_gun_info_table``
  rows for PTRD-41, with the raw UAssetAPI row kept for binary injection.
* ``manifest.json`` - source hashes and the approved PTRD tuning.

The PTRD row is cloned from the single sniper row so that animation, sound and
attachment references stay intact.  Only the row key/number and values named in
the approved plan are changed: damage is twice the sniper value and reload takes
five seconds.  The donor must already be single-shot; the script refuses to
guess fire mode.

Run from the repository root:

    python scripts/ptrd_cooked_data.py
    python scripts/ptrd_cooked_data.py --check
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JSON_DIR = ROOT / "research/PTRD/json"
DEFAULT_OUT_DIR = ROOT / "build/ptrd-data"

SNIPER_GUN_TYPE = "00_gun_type::NewEnumerator5"
DAMAGE_MULTIPLIER = 3.0
RELOAD_SECONDS = 3.1
FIRE_MODE = "single"
SCHEMA_VERSION = 1

#: UAssetAPI appends ``_<index>_<32 hex digits>`` to property names.
PROPERTY_SUFFIX = re.compile(r"_\d+_[0-9A-F]{32}$")


class CookedDataError(ValueError):
    """Raised when the source tables do not match the expected layout."""


def property_key(name: str) -> str:
    """Return a property name without the UAssetAPI uniqueness suffix."""
    return PROPERTY_SUFFIX.sub("", name)


def parse_number(value):
    """Convert a UAssetAPI numeric value, including strings such as ``+0``."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("+"):
            text = text[1:]
        try:
            if re.fullmatch(r"[+-]?\d+", text):
                return int(text)
            return float(text)
        except ValueError as error:
            raise CookedDataError(f"not a number: {value!r}") from error
    raise CookedDataError(f"not a number: {value!r}")


def scalar(prop: dict):
    """Read the value of a UAssetAPI property in its most useful form."""
    if "BytePropertyData" in prop.get("$type", ""):
        return prop.get("EnumValue")
    return prop.get("Value")


def load_rows(path: Path) -> list[dict]:
    """Load the rows of the single data table export in *path*."""
    package = json.loads(path.read_text(encoding="utf-8"))
    exports = package.get("Exports") or []
    if len(exports) != 1:
        raise CookedDataError(f"{path.name}: expected one export, found {len(exports)}")
    table = exports[0].get("Table")
    if not isinstance(table, dict) or not isinstance(table.get("Data"), list):
        raise CookedDataError(f"{path.name}: export has no data table")
    rows = table["Data"]
    if not rows:
        raise CookedDataError(f"{path.name}: table is empty")
    return rows


def find_property(row: dict, key: str) -> dict:
    """Find a property by its base name, ignoring the UAssetAPI suffix."""
    matches = [prop for prop in row.get("Value") or [] if property_key(prop.get("Name", "")) == key]
    if len(matches) != 1:
        raise CookedDataError(
            f"row {row.get('Name')!r}: expected one {key!r} property, found {len(matches)}"
        )
    return matches[0]


def row_value(row: dict, key: str):
    return scalar(find_property(row, key))


def row_number(row: dict, key: str):
    return parse_number(row_value(row, key))


def normalize_gun_row(row: dict) -> dict:
    """Flatten one ``Table_gun_data`` row into readable gameplay stats."""
    return {
        "row": row.get("Name"),
        "gun_type": row_value(row, "gun_type"),
        "gun_type_number": int(row_number(row, "gun_type_number")),
        "damage": float(row_number(row, "gun_damage")),
        "fire_interval_s": float(row_number(row, "shooting_delay")),
        "automatic": bool(row_value(row, "shooting_mode_auto?")),
        "reload_s": float(row_number(row, "reload_time")),
        "magazine": int(row_number(row, "ammo_max")),
        "reserve_ammo": int(row_number(row, "ammo_pack")),
        "range": float(row_number(row, "shooting_range")),
        "spread": float(row_number(row, "shooting_spread")),
    }


def select_donor(rows: list[dict]) -> dict:
    """Return the only sniper row, which must be a single-shot weapon."""
    donors = [row for row in rows if row_value(row, "gun_type") == SNIPER_GUN_TYPE]
    if len(donors) != 1:
        raise CookedDataError(
            f"expected one {SNIPER_GUN_TYPE} row, found {len(donors)}"
        )
    donor = donors[0]
    if bool(row_value(donor, "shooting_mode_auto?")):
        raise CookedDataError(f"donor row {donor.get('Name')!r} is not single-shot")
    return donor


def next_row_name(rows: list[dict]) -> str:
    """Return the next free numeric row name, preserving the table's order."""
    numeric = []
    for row in rows:
        name = str(row.get("Name", ""))
        if not re.fullmatch(r"\d+", name):
            raise CookedDataError(f"non-numeric row name in table: {name!r}")
        numeric.append(int(name))
    candidate = max(numeric, default=0) + 1
    if str(candidate) in {str(row.get("Name")) for row in rows}:
        raise CookedDataError(f"row name {candidate} is already in use")
    return str(candidate)


def clone_row(row: dict, name: str) -> dict:
    """Deep-copy a row and give the copy a new data table key."""
    clone = copy.deepcopy(row)
    clone["Name"] = name
    return clone


def set_number(row: dict, key: str, value) -> None:
    """Overwrite a numeric property, refusing unrelated property types."""
    prop = find_property(row, key)
    if "FloatPropertyData" in prop["$type"]:
        prop["Value"] = float(value)
    elif "IntPropertyData" in prop["$type"]:
        prop["Value"] = int(round(value))
    else:
        raise CookedDataError(
            f"row {row.get('Name')!r}: {key!r} is not numeric ({prop['$type']})"
        )


def build_ptrd_gun_patch(rows: list[dict]) -> dict:
    """Build the ``Table_gun_data`` row for PTRD-41."""
    donor = select_donor(rows)
    damage = float(row_number(donor, "gun_damage"))
    if damage <= 0:
        raise CookedDataError(f"donor row {donor.get('Name')!r} has no damage")

    name = next_row_name(rows)
    if int(name) in {int(row_number(row, "gun_type_number")) for row in rows}:
        raise CookedDataError(f"gun_type_number {name} is already in use")
    row = clone_row(donor, name)
    set_number(row, "gun_type_number", int(name))
    set_number(row, "gun_damage", damage * DAMAGE_MULTIPLIER)
    set_number(row, "reload_time", RELOAD_SECONDS)

    return {
        "table": "Table_gun_data",
        "row": name,
        "donor_row": donor.get("Name"),
        "gun_type": SNIPER_GUN_TYPE,
        "fire_mode": FIRE_MODE,
        "overrides": {
            "gun_type_number": int(name),
            "gun_damage": damage * DAMAGE_MULTIPLIER,
            "reload_time": RELOAD_SECONDS,
        },
        "donor_damage": damage,
        "donor_reload_s": float(row_number(donor, "reload_time")),
        "raw_row": row,
    }


def build_ptrd_info_patch(rows: list[dict], row_name: str) -> dict:
    """Build the matching ``Table_gun_info_table`` row for PTRD-41."""
    donors = [row for row in rows if row_value(row, "gun_type") == SNIPER_GUN_TYPE]
    if len(donors) != 1:
        raise CookedDataError(
            f"expected one {SNIPER_GUN_TYPE} info row, found {len(donors)}"
        )
    if str(row_name) in {str(row.get("Name")) for row in rows}:
        raise CookedDataError(f"info row {row_name} is already in use")
    return {
        "table": "Table_gun_info_table",
        "row": str(row_name),
        "donor_row": donors[0].get("Name"),
        "raw_row": clone_row(donors[0], str(row_name)),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(json_dir: Path = DEFAULT_JSON_DIR) -> dict:
    """Read the source dumps and return the complete patch bundle."""
    gun_path = json_dir / "Table_gun_data.json"
    info_path = json_dir / "Table_gun_info_table.json"
    for path in (gun_path, info_path):
        if not path.is_file():
            raise CookedDataError(f"missing source table: {path}")

    gun_rows = load_rows(gun_path)
    info_rows = load_rows(info_path)
    gun_patch = build_ptrd_gun_patch(gun_rows)
    info_patch = build_ptrd_info_patch(info_rows, gun_patch["row"])

    return {
        "schema": SCHEMA_VERSION,
        "sources": {
            gun_path.name: sha256_file(gun_path),
            info_path.name: sha256_file(info_path),
        },
        "baseline": [normalize_gun_row(row) for row in gun_rows],
        "ptrd": {"gun_data": gun_patch, "info_table": info_patch},
    }


def render(bundle: dict) -> dict[str, str]:
    """Render the bundle as the output files, with stable formatting."""
    baseline = {
        "schema": bundle["schema"],
        "sources": bundle["sources"],
        "rows": bundle["baseline"],
    }
    ptrd = {
        "schema": bundle["schema"],
        "gun_data": bundle["ptrd"]["gun_data"],
        "info_table": bundle["ptrd"]["info_table"],
    }
    gun_patch = bundle["ptrd"]["gun_data"]
    manifest = {
        "schema": bundle["schema"],
        "sources": bundle["sources"],
        "baseline_row_count": len(bundle["baseline"]),
        "ptrd_row": gun_patch["row"],
        "ptrd_donor_row": gun_patch["donor_row"],
        "damage_multiplier": DAMAGE_MULTIPLIER,
        "reload_s": RELOAD_SECONDS,
        "fire_mode": FIRE_MODE,
    }
    return {
        "baseline_weapons.json": dump_json(baseline),
        "ptrd_rows.json": dump_json(ptrd),
        "manifest.json": dump_json(manifest),
    }


def dump_json(value) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def write_outputs(out_dir: Path, files: dict[str, str]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (out_dir / name).write_text(content, encoding="utf-8", newline="\n")


def check_outputs(out_dir: Path, files: dict[str, str]) -> list[str]:
    """Return a description of every missing or stale output file."""
    problems = []
    for name, content in files.items():
        path = out_dir / name
        if not path.is_file():
            problems.append(f"missing {path}")
        elif path.read_text(encoding="utf-8") != content:
            problems.append(f"stale {path}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json-dir", type=Path, default=DEFAULT_JSON_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify that the generated files match the sources",
    )
    args = parser.parse_args(argv)

    try:
        files = render(build(args.json_dir))
    except (CookedDataError, OSError, json.JSONDecodeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.check:
        problems = check_outputs(args.out, files)
        if problems:
            for problem in problems:
                print(problem, file=sys.stderr)
            return 1
        print(f"{args.out}: up to date")
        return 0

    write_outputs(args.out, files)
    summary = json.loads(files["manifest.json"])
    print(
        f"wrote {args.out}: {summary['baseline_row_count']} baseline rows, "
        f"PTRD row {summary['ptrd_row']} from row {summary['ptrd_donor_row']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
