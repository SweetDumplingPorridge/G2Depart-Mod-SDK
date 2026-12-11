"""P0.1 static tests: ordinary pistol full-auto + camera semantic coexistence.

No test launches the game, writes into the real game or replaces the base Pak.
All merge outputs go to isolated ``build/p01-tests`` directories.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST_CAMERA = ROOT / "dist/P0Camera"
DIST_PISTOL = ROOT / "dist/P0Pistol"
BASE_DIR = ROOT / "build/scratch/P0Pistol/base"
TEST_BUILD = ROOT / "build/p01-tests"
REPAK_EXE = ROOT / "tools/repak-v0.2.3/repak.exe"
UASSETGUI_EXE = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
BASE_PAK = ROOT / "G2Depart_v1.0.52/G2_depart/Content/Paks/G2_depart-WindowsNoEditor.pak"
GAME_PAKS = ROOT / "tests/PTRDGame/G2_depart/Content/Paks"

TABLE = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"
TABLE_HEAD = TABLE + ".uasset"
TABLE_EXP = TABLE + ".uexp"
AUTO = "shooting_mode_auto?_23_6C6313F744473A18F2C669A0F50F6DA6"
DAMAGE = "gun_damage_9_BDAB6E634FF077C49F7977895B6ABE01"
RANGE = "shooting_range_17_AF99360C4CD58C7DBCDF1E9B68B18D2E"
SPREAD = "shooting_spread_13_1CC6CA1D44AF077407A81E98A8E572B0"
AMMO_MAX = "ammo_max_90_C93C6D174F8C46E4DEA7099B94452220"

sys.path.insert(0, str(ROOT / "manager"))
from g2mod_manager import semantic  # noqa: E402
from g2mod_manager.groups import GroupError, build_groups, validate_member_path  # noqa: E402
from g2mod_manager.merge import (  # noqa: E402
    InputPak,
    MergeError,
    content_digest,
    plan_merge,
)
from g2mod_manager.p01 import merge_paks  # noqa: E402
from g2mod_manager.pak import Repak  # noqa: E402
from g2mod_manager.semantic import SemanticError  # noqa: E402
from g2mod_manager.uassetgui import UAssetGui  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_module(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rows_of(asset: dict) -> dict[str, dict[str, dict]]:
    return {
        row["Name"]: {prop["Name"]: prop for prop in row["Value"]}
        for row in asset["Exports"][0]["Table"]["Data"]
    }


def raw_value(asset: dict, row: str, field: str):
    return rows_of(asset)[row][field].get("Value")


def normal_value(asset: dict, row: str, field: str):
    value = raw_value(asset, row, field)
    if isinstance(value, str) and value in ("+0", "-0", "0"):
        return 0.0
    return value


def changed_fields(base: dict, other: dict) -> list[tuple[str, str, object, object]]:
    base_rows = rows_of(base)
    other_rows = rows_of(other)
    if set(base_rows) != set(other_rows):
        raise AssertionError("row sets differ")
    changes = []
    for row in base_rows:
        if set(base_rows[row]) != set(other_rows[row]):
            raise AssertionError(f"property sets differ in row {row}")
        for field in base_rows[row]:
            left = normal_value(base, row, field)
            right = normal_value(other, row, field)
            if left != right:
                changes.append((row, field, left, right))
    return sorted(changes)


def restore_scope(asset: dict, base: dict, scope: dict[str, set[str]]) -> dict:
    clone = json.loads(json.dumps(asset))
    clone_rows = rows_of(clone)
    base_rows = rows_of(base)
    for row, fields in scope.items():
        for field in fields:
            clone_rows[row][field]["Value"] = json.loads(
                json.dumps(base_rows[row][field].get("Value"))
            )
    return clone


def pack_tree(repak: Repak, root: Path, out_pak: Path) -> None:
    repak.pack(root, out_pak, version="V11", compression="Zlib", mount_point="../../../")


def materialise_group(repak: Repak, pak: Path, stem: str, dest: Path) -> Path:
    uasset = None
    for ext in (".uasset", ".uexp"):
        data = repak.get(pak, stem + ext)
        target = dest / (stem + ext)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        if ext == ".uasset":
            uasset = target
    return uasset


class P01Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repak = Repak(REPAK_EXE)
        cls.uassetgui = UAssetGui(UASSETGUI_EXE)
        cls.camera_builder = load_module("p0_camera_build", "scripts/p0_camera_build.py")
        cls.pistol_builder = load_module("p0_pistol_auto_build", "scripts/p0_pistol_auto_build.py")

        cls.camera_builder.main([])
        cls.pistol_builder.main([])
        cls.base_asset = json.loads((BASE_DIR / "Table_gun_data.json").read_text(encoding="utf-8"))
        cls.base_uasset = BASE_DIR / "Table_gun_data.uasset"
        cls.base_uexp = BASE_DIR / "Table_gun_data.uexp"

        TEST_BUILD.mkdir(parents=True, exist_ok=True)
        cls.work = Path(tempfile.mkdtemp(prefix="p01-", dir=TEST_BUILD))
        cls.paks = {
            "A": DIST_CAMERA / "Camera_A_P.pak",
            "B": DIST_CAMERA / "Camera_B_P.pak",
            "C": DIST_PISTOL / "Pistol_Auto_P.pak",
        }
        cls.results = {}
        for label, labels in (("AC", ("A", "C")), ("BC", ("B", "C")), ("C", ("C",))):
            cls.results[label] = merge_paks(
                cls.repak,
                cls.uassetgui,
                [InputPak(name, cls.paks[name]) for name in labels],
                cls.work / f"merge_{label}",
                base_data_table=cls.base_uasset,
                semantic_merge=True,
            )
        cls.merged_assets = {
            label: cls.read_table(result.output) for label, result in cls.results.items()
        }
        cls.extra_group = "G2_depart/Content/P01Test/ExtraAsset"
        cls.c_plus = cls.make_pak_with_extra(cls.paks["C"], "CPlus", cls.extra_group)
        cls.ac_plus = merge_paks(
            cls.repak,
            cls.uassetgui,
            [InputPak("A", cls.paks["A"]), InputPak("CPlus", cls.c_plus)],
            cls.work / "merge_ACPlus",
            base_data_table=cls.base_uasset,
            semantic_merge=True,
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    @classmethod
    def read_table(cls, pak: Path) -> dict:
        dest = Path(tempfile.mkdtemp(prefix="read-", dir=cls.work))
        uasset = materialise_group(cls.repak, pak, TABLE, dest)
        out_json = uasset.with_suffix(".json")
        cls.uassetgui.to_json(uasset, out_json)
        return json.loads(out_json.read_text(encoding="utf-8"))

    @classmethod
    def make_pak_with_extra(cls, source_pak: Path, label: str, extra_group: str) -> Path:
        staging = cls.work / f"staging_{label}"
        materialise_group(cls.repak, source_pak, TABLE, staging)
        for ext, content in ((".uasset", b"P01-EXTRA-UASSET"), (".uexp", b"P01-EXTRA-UEXP")):
            target = staging / Path(extra_group + ext)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        out = cls.work / f"{label}_P.pak"
        pack_tree(cls.repak, staging, out)
        return out

    @classmethod
    def make_non_separable_pak(cls) -> Path:
        asset = json.loads(json.dumps(cls.base_asset))
        rows_of(asset)["1"][AMMO_MAX]["Value"] = 99
        staging = cls.work / "staging_nonseparable"
        uasset = materialise_group(cls.repak, cls.paks["C"], TABLE, staging)
        variant_json = cls.work / "variant_nonseparable.json"
        variant_json.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")
        cls.uassetgui.from_json(variant_json, uasset)
        out = cls.work / "NonSeparable_P.pak"
        pack_tree(cls.repak, staging, out)
        return out

    @classmethod
    def make_foreign_head_pak(cls) -> Path:
        staging = cls.work / "staging_foreign"
        camera_uasset = ROOT / "build/scratch/P0Camera/base/MP_bp_camera_child.uasset"
        camera_uexp = ROOT / "build/scratch/P0Camera/base/MP_bp_camera_child.uexp"
        if not (camera_uasset.is_file() and camera_uexp.is_file()):
            raise unittest.SkipTest("camera baseline assets are unavailable")
        target = staging / Path(TABLE)
        target.parent.mkdir(parents=True, exist_ok=True)
        (staging / Path(TABLE_HEAD)).write_bytes(camera_uasset.read_bytes())
        (staging / Path(TABLE_EXP)).write_bytes(camera_uexp.read_bytes())
        out = cls.work / "ForeignHead_P.pak"
        pack_tree(cls.repak, staging, out)
        return out


class ModCBuildTests(P01Base):
    def test_manifest_pins_row_field_and_values(self):
        manifest = json.loads(
            (DIST_PISTOL / "Pistol_Auto_P.manifest.json").read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["row"], "1")
        self.assertEqual(manifest["field"], AUTO)
        self.assertEqual(manifest["baseValue"], False)
        self.assertEqual(manifest["targetValue"], True)
        self.assertEqual(manifest["readbackValue"], True)
        self.assertEqual(manifest["uexpDiff"]["byteCount"], 1)
        self.assertEqual(manifest["allRowsAutoReadback"]["1"], True)
        for row, value in manifest["allRowsAutoBase"].items():
            if row != "1":
                self.assertEqual(manifest["allRowsAutoReadback"][row], value)

    def test_pak_format_and_group_completeness(self):
        self.assert_pak_format(DIST_PISTOL / "Pistol_Auto_P.pak")
        groups = build_groups(self.repak.hash_list(DIST_PISTOL / "Pistol_Auto_P.pak"))
        self.assertEqual(list(groups), [TABLE])
        self.assertEqual(
            sorted(Path(path).suffix for path, _ in groups[TABLE].members),
            [".uasset", ".uexp"],
        )

    def test_only_uexp_differs_from_base(self):
        members = self.repak.hash_list(DIST_PISTOL / "Pistol_Auto_P.pak")
        self.assertEqual(members[TABLE_HEAD], sha256_file(self.base_uasset))
        self.assertNotEqual(members[TABLE_EXP], sha256_file(self.base_uexp))

    def test_rebuild_is_content_deterministic(self):
        before = self.repak.hash_list(DIST_PISTOL / "Pistol_Auto_P.pak")
        self.pistol_builder.main([])
        after = self.repak.hash_list(DIST_PISTOL / "Pistol_Auto_P.pak")
        self.assertEqual(before, after)

    def assert_pak_format(self, pak: Path):
        info = self.repak.info(pak)
        self.assertEqual(info.mount_point, "../../../")
        self.assertEqual(info.version, "V11")
        self.assertEqual(info.compression, "Zlib")
        self.assertFalse(info.encrypted)
        self.assertEqual(info.entries, 2)
        self.assertEqual(sorted(self.repak.list(pak)), [TABLE_HEAD, TABLE_EXP])
        self.assertEqual(pak.name, "Pistol_Auto_P.pak")
        self.assertNotRegex(pak.name, r"_\d+_P\.pak$")


class CoexistenceTests(P01Base):
    def test_ac_values_and_untouched_rows(self):
        self.assert_merged("AC", {"1": {AUTO: True}, "8": {DAMAGE: 1000.0, RANGE: 1400.0}})

    def test_bc_values_and_untouched_rows(self):
        self.assert_merged("BC", {"1": {AUTO: True}, "8": {DAMAGE: 750.0, RANGE: 1900.0}})

    def test_c_only_values_and_untouched_rows(self):
        self.assert_merged("C", {"1": {AUTO: True}})

    def test_c_only_members_equal_standalone_c(self):
        self.assertEqual(
            self.repak.hash_list(self.results["C"].output),
            self.repak.hash_list(self.paks["C"]),
        )

    def test_ac_bc_heads_are_baseline_and_uexp_is_new(self):
        base_head = sha256_file(self.base_uasset)
        for label in ("AC", "BC"):
            members = self.repak.hash_list(self.results[label].output)
            self.assertEqual(members[TABLE_HEAD], base_head)
            for source in "ABC":
                self.assertNotEqual(
                    members[TABLE_EXP],
                    self.repak.hash_list(self.paks[source])[TABLE_EXP],
                )

    def test_reports_separate_pak_overlap_from_semantic_conflict(self):
        for label in ("AC", "BC"):
            report = json.loads(self.results[label].report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["semanticConflicts"], [])
            self.assertEqual(report["semanticStatus"], "separable-rows-merged")
            self.assertEqual(report["pakLevel"]["overlappingAssetGroups"], [TABLE])
            self.assertEqual(
                sorted(report["pakLevel"]["overlappingMembers"]),
                [TABLE_HEAD, TABLE_EXP],
            )
            self.assertIn("Pak-level file overlap", report["pakLevel"]["note"])
            record = report["semanticMerges"][0]
            self.assertEqual(record["verification"]["rowLevelConflicts"], [])
            self.assertTrue(record["verification"]["untouchedFieldsEqualBase"])
            self.assertTrue(record["verification"]["uassetHeadUnchanged"])
            self.assertTrue(record["verification"]["readbackMatchesTarget"])
            for field in record["fields"]:
                self.assertRegex(field["originUexpSha256"], r"^[0-9a-f]{64}$")

    def test_owners_json_explains_effective_sources(self):
        expected = {
            "AC": ("A+C", ["A", "C"], {"A": 1000.0, "C": True}),
            "BC": ("B+C", ["B", "C"], {"B": 750.0, "C": True}),
        }
        for label, (winner, providers, values) in expected.items():
            owners = json.loads(
                (self.results[label].owners_path).read_text(encoding="utf-8")
            )
            item = owners["items"][0]
            self.assertEqual(item["winner"], winner)
            self.assertEqual(item["providers"], providers)
            self.assertEqual(item["semanticMerge"], "datatable-row-field-3way")
            self.assertTrue(item["overridesBaseGame"])
            report = json.loads(self.results[label].report_path.read_text(encoding="utf-8"))
            effective = report["effective"][TABLE]
            self.assertEqual(effective["1"][AUTO]["value"], values["C"])
            damage_source = "A" if label == "AC" else "B"
            self.assertEqual(effective["8"][DAMAGE]["value"], values[damage_source])
            self.assertEqual(effective["8"][DAMAGE]["source"], damage_source)

    def test_c_only_report_is_validation_only(self):
        report = json.loads(self.results["C"].report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["semanticMerges"][0]["mode"], "datatable-validation-only")
        self.assertEqual(report["pakLevel"]["overlappingAssetGroups"], [])
        self.assertEqual(report["semanticConflicts"], [])
        self.assertEqual(report["effective"][TABLE]["1"][AUTO]["value"], True)
        owners = json.loads(self.results["C"].owners_path.read_text(encoding="utf-8"))
        self.assertTrue(owners["items"][0]["overridesBaseGame"])

    def test_repeated_merge_is_content_deterministic(self):
        again = merge_paks(
            self.repak,
            self.uassetgui,
            [InputPak("A", self.paks["A"]), InputPak("C", self.paks["C"])],
            self.work / "merge_AC_again",
            base_data_table=self.base_uasset,
            semantic_merge=True,
        )
        self.assertEqual(
            content_digest(self.repak.hash_list(self.results["AC"].output)),
            content_digest(self.repak.hash_list(again.output)),
        )
        self.assertEqual(
            self.results["AC"].semantic_merges[0]["merged"],
            again.semantic_merges[0]["merged"],
        )

    def test_extra_group_is_never_swallowed(self):
        merged = self.repak.hash_list(self.ac_plus.output)
        extra_head = self.extra_group + ".uasset"
        extra_exp = self.extra_group + ".uexp"
        self.assertIn(extra_head, merged)
        self.assertIn(extra_exp, merged)
        self.assertEqual(merged[extra_head], hashlib.sha256(b"P01-EXTRA-UASSET").hexdigest())
        self.assertEqual(merged[extra_exp], hashlib.sha256(b"P01-EXTRA-UEXP").hexdigest())
        asset = self.read_table(self.ac_plus.output)
        self.assert_scope(asset, {"1": {AUTO: True}, "8": {DAMAGE: 1000.0, RANGE: 1400.0}})

    def assert_merged(self, label: str, scope: dict[str, dict[str, object]]):
        asset = self.merged_assets[label]
        self.assert_scope(asset, scope)

    def assert_scope(self, asset: dict, scope: dict[str, dict[str, object]]):
        expected_changes = sorted(
            (row, field, normal_value(self.base_asset, row, field), value)
            for row, fields in scope.items()
            for field, value in fields.items()
        )
        self.assertEqual(changed_fields(self.base_asset, asset), expected_changes)
        restored = restore_scope(
            asset, self.base_asset,
            {row: set(fields) for row, fields in scope.items()},
        )
        self.assertEqual(restored, self.base_asset)
        for row, fields in scope.items():
            for field, value in fields.items():
                self.assertEqual(normal_value(asset, row, field), value)


class ConflictAndRejectionTests(P01Base):
    def test_ab_semantic_merge_is_a_hard_row_conflict(self):
        with self.assertRaises(SemanticError) as ctx:
            merge_paks(
                self.repak,
                self.uassetgui,
                [InputPak("A", self.paks["A"]), InputPak("B", self.paks["B"])],
                self.work / "merge_AB_must_fail",
                base_data_table=self.base_uasset,
                semantic_merge=True,
            )
        message = str(ctx.exception)
        self.assertIn("row-level conflict", message)
        self.assertIn('"row": "8"', message)
        self.assertIn(DAMAGE, message)
        self.assertIn(RANGE, message)

    def test_ab_p0_atomic_merge_still_reports_real_conflict(self):
        plan = plan_merge(
            self.repak,
            [InputPak("A", self.paks["A"]), InputPak("B", self.paks["B"])],
            "A",
        )
        self.assertEqual(len(plan.conflicts), 1)
        self.assertEqual(plan.conflicts[0]["providers"], ["A", "B"])
        self.assertEqual(plan.conflicts[0]["winner"], "A")

    def test_unmerged_path_is_rejected(self):
        with self.assertRaises(MergeError) as ctx:
            merge_paks(
                self.repak,
                self.uassetgui,
                [InputPak("A", self.paks["A"]), InputPak("C", self.paks["C"])],
                self.work / "merge_unmerged_reject",
                base_data_table=self.base_uasset,
                semantic_merge=False,
            )
        self.assertIn("require --semantic-merge", str(ctx.exception))

    def test_semantic_merge_requires_base_data_table(self):
        with self.assertRaises(MergeError) as ctx:
            merge_paks(
                self.repak,
                self.uassetgui,
                [InputPak("A", self.paks["A"]), InputPak("C", self.paks["C"])],
                self.work / "merge_no_base",
                base_data_table=None,
                semantic_merge=True,
            )
        self.assertIn("--base-data-table", str(ctx.exception))

    def test_non_separable_field_change_is_blocked(self):
        bad = self.make_non_separable_pak()
        with self.assertRaises(SemanticError) as ctx:
            merge_paks(
                self.repak,
                self.uassetgui,
                [InputPak("C", self.paks["C"]), InputPak("D", bad)],
                self.work / "merge_nonseparable",
                base_data_table=self.base_uasset,
                semantic_merge=True,
            )
        self.assertIn("unverified field", str(ctx.exception))

    def test_struct_or_non_scalar_change_is_blocked(self):
        base = json.loads(json.dumps(self.base_asset))
        variant = json.loads(json.dumps(self.base_asset))
        rows = rows_of(variant)
        struct_name = next(
            name for name, prop in rows["1"].items()
            if prop.get("$type", "").startswith("UAssetAPI.PropertyTypes.Structs.StructPropertyData")
        )
        rows["1"][struct_name]["Value"] = []
        with self.assertRaises(SemanticError):
            semantic.diff_provider(base, variant, "D")

    def test_foreign_head_is_rejected(self):
        foreign = self.make_foreign_head_pak()
        with self.assertRaises(SemanticError) as ctx:
            merge_paks(
                self.repak,
                self.uassetgui,
                [InputPak("C", self.paks["C"]), InputPak("F", foreign)],
                self.work / "merge_foreign",
                base_data_table=self.base_uasset,
                semantic_merge=True,
            )
        self.assertIn("same baseline is required", str(ctx.exception))


class SafetyTests(P01Base):
    def test_zip_and_path_safety(self):
        for path in (
            "G2_depart/Content/../x.uasset",
            "C:/G2_depart/Content/x.uasset",
            "G2_depart\\Content\\x.uasset",
            "/G2_depart/Content/x.uasset",
            "Engine/Content/x.uasset",
        ):
            with self.assertRaises(GroupError):
                validate_member_path(path)
        with self.assertRaises(GroupError):
            build_groups({TABLE_HEAD: "0" * 64})
        with self.assertRaises(GroupError):
            build_groups({TABLE_EXP: "0" * 64})

    def test_output_is_always_g2mods_p_pak(self):
        for result in self.results.values():
            self.assertEqual(result.output.name, "G2Mods_P.pak")
            self.assertNotRegex(result.output.name, r"_\d+_P\.pak$")
            self.assertTrue(result.output.resolve().is_relative_to(ROOT / "build/p01-tests"))

    def test_base_pak_and_isolated_game_are_untouched(self):
        log = json.loads((DIST_PISTOL / "build.log.json").read_text(encoding="utf-8"))
        stat = BASE_PAK.stat()
        self.assertEqual(stat.st_size, log["basePakStat"]["size"])
        self.assertEqual(stat.st_mtime_ns, log["basePakStat"]["mtime_ns"])
        recorded = log.get("basePakSha256File") or ""
        self.assertRegex(recorded, r"^[0-9a-f]{64}\s+\*")
        self.assertIn("G2_depart-WindowsNoEditor.pak", recorded)

    def test_isolated_game_paks_unchanged_by_tests(self):
        if not GAME_PAKS.is_dir():
            self.skipTest("isolated game Paks directory is absent")
        snapshot = {
            path.relative_to(GAME_PAKS).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in GAME_PAKS.rglob("*.pak")
        }
        # Build/merge once more; the isolated game directory must stay untouched.
        merge_paks(
            self.repak,
            self.uassetgui,
            [InputPak("A", self.paks["A"]), InputPak("C", self.paks["C"])],
            self.work / "merge_game_safety",
            base_data_table=self.base_uasset,
            semantic_merge=True,
        )
        after = {
            path.relative_to(GAME_PAKS).as_posix(): (path.stat().st_size, path.stat().st_mtime_ns)
            for path in GAME_PAKS.rglob("*.pak")
        }
        self.assertEqual(snapshot, after)
        self.assertNotIn("G2Mods_P.pak", after)


class CLITests(P01Base):
    def cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(ROOT / "manager/g2mod_manager/cli.py"), *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_cli_ac_success(self):
        out = self.work / "cli_ac"
        completed = self.cli(
            "merge-semantic",
            "--input", f"A={self.paks['A']}",
            "--input", f"C={self.paks['C']}",
            "--base-data-table", str(self.base_uasset),
            "--out", str(out),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        summary = json.loads(completed.stdout)
        self.assertEqual(summary["semanticMerges"], 1)
        self.assertTrue((out / "G2Mods_P.pak").is_file())
        report = json.loads((out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(report["semanticConflicts"], [])

    def test_cli_ab_conflict_exits_nonzero_with_json_error(self):
        completed = self.cli(
            "merge-semantic",
            "--input", f"A={self.paks['A']}",
            "--input", f"B={self.paks['B']}",
            "--base-data-table", str(self.base_uasset),
            "--out", str(self.work / "cli_ab"),
        )
        self.assertNotEqual(completed.returncode, 0)
        error = json.loads(completed.stderr)
        self.assertEqual(error["error"], "SemanticError")
        self.assertIn("row-level conflict", error["detail"])

    def test_cli_requires_base_and_owner_rules(self):
        no_base = self.cli(
            "merge-semantic",
            "--input", f"C={self.paks['C']}",
            "--out", str(self.work / "cli_no_base"),
        )
        self.assertNotEqual(no_base.returncode, 0)
        no_owner = self.cli(
            "merge",
            "--input", f"A={self.paks['A']}",
            "--input", f"C={self.paks['C']}",
            "--out", str(self.work / "cli_no_owner"),
        )
        self.assertNotEqual(no_owner.returncode, 0)
        self.assertIn("--owner", no_owner.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
