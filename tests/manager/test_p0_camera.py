"""P0 static/integration tests for the Aya camera weapon A/B conflict prototype.

These tests exercise only local files and the pinned tools; they never launch
the game and never write into the game directories.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIST = ROOT / "dist/P0Camera"
BUILD = ROOT / "build/p0-camera-tests"
REPAK_EXE = ROOT / "tools/repak-v0.2.3/repak.exe"
ASSET_REL = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"

sys.path.insert(0, str(ROOT / "manager"))
from g2mod_manager.groups import GroupError, build_groups, validate_member_path  # noqa: E402
from g2mod_manager.merge import (  # noqa: E402
    InputPak,
    MergeError,
    build,
    content_digest,
    plan_merge,
)
from g2mod_manager.pak import PakError, Repak  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_builder():
    spec = importlib.util.spec_from_file_location(
        "p0_camera_build", ROOT / "scripts/p0_camera_build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CameraPrototypeBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repak = Repak(REPAK_EXE)
        cls.builder = load_builder()
        # Deterministic rebuild of both variants before assertions.
        cls.builder.main([])
        cls.merged_dir = Path(tempfile.mkdtemp(prefix="merge-", dir=cls.ensure_build()))
        shutil.rmtree(cls.merged_dir, ignore_errors=True)
        a = DIST / "Camera_A_P.pak"
        b = DIST / "Camera_B_P.pak"
        cls.inputs = [InputPak("A", a), InputPak("B", b)]
        cls.plan_a = plan_merge(cls.repak, cls.inputs, "A")
        cls.plan_b = plan_merge(cls.repak, cls.inputs, "B")
        cls.result_a = build(cls.repak, cls.plan_a, cls.merged_dir / "A")
        cls.result_b = build(cls.repak, cls.plan_b, cls.merged_dir / "B")

    @classmethod
    def ensure_build(cls) -> Path:
        BUILD.mkdir(parents=True, exist_ok=True)
        return BUILD

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.merged_dir, ignore_errors=True)

    def manifest(self, label: str) -> dict:
        return json.loads((DIST / f"Camera_{label}_P.manifest.json").read_text(encoding="utf-8"))


class VariantValueTests(CameraPrototypeBase):
    def test_base_values_are_the_documented_ones(self):
        for label in "AB":
            manifest = self.manifest(label)
            self.assertEqual(manifest["baseValues"], {"damage": 500.0, "range": 900.0, "spread": 0.0})
            self.assertEqual(manifest["row"], "8")

    def test_variant_a_values(self):
        manifest = self.manifest("A")
        self.assertEqual(manifest["readbackValues"], {"damage": 1000.0, "range": 1400.0, "spread": 0.0})

    def test_variant_b_values(self):
        manifest = self.manifest("B")
        # 0 * 1.25 == 0: the "angle" component is a numerical no-op for the camera.
        self.assertEqual(manifest["readbackValues"], {"damage": 750.0, "range": 1900.0, "spread": 0.0})

    def test_only_uexp_differs_between_variants(self):
        a = self.manifest("A")["members"]
        b = self.manifest("B")["members"]
        self.assertEqual(a[ASSET_REL + ".uasset"]["sha256"], b[ASSET_REL + ".uasset"]["sha256"])
        self.assertNotEqual(a[ASSET_REL + ".uexp"]["sha256"], b[ASSET_REL + ".uexp"]["sha256"])

    def test_rebuild_is_content_deterministic(self):
        before = {label: self.repak.hash_list(DIST / f"Camera_{label}_P.pak") for label in "AB"}
        self.builder.main([])
        after = {label: self.repak.hash_list(DIST / f"Camera_{label}_P.pak") for label in "AB"}
        self.assertEqual(before, after)
        self.assertEqual(
            self.manifest("A")["readbackValues"], {"damage": 1000.0, "range": 1400.0, "spread": 0.0}
        )


class PakFormatTests(CameraPrototypeBase):
    def test_format_mount_and_members(self):
        for label in "AB":
            pak = DIST / f"Camera_{label}_P.pak"
            info = self.repak.info(pak)
            self.assertEqual(info.mount_point, "../../../")
            self.assertEqual(info.version, "V11")
            self.assertEqual(info.compression, "Zlib")
            self.assertFalse(info.encrypted)
            self.assertEqual(info.entries, 2)
            self.assertEqual(
                sorted(self.repak.list(pak)),
                [ASSET_REL + ".uasset", ASSET_REL + ".uexp"],
            )

    def test_asset_group_is_complete_and_same_origin(self):
        for label in "AB":
            groups = build_groups(self.repak.hash_list(DIST / f"Camera_{label}_P.pak"))
            self.assertEqual(list(groups), [ASSET_REL])
            suffixes = sorted(Path(path).suffix for path, _ in groups[ASSET_REL].members)
            self.assertEqual(suffixes, [".uasset", ".uexp"])

    def test_no_numbered_pak_names(self):
        for pak in (DIST / "Camera_A_P.pak", DIST / "Camera_B_P.pak",
                    self.result_a.output, self.result_b.output):
            self.assertEqual(pak.name.endswith("_1_P.pak"), False)
            self.assertNotRegex(pak.name, r"_\d+_P\.pak$")


class ManagerMergeTests(CameraPrototypeBase):
    def test_conflict_is_reported_once_with_owner(self):
        self.assertEqual(len(self.plan_a.conflicts), 1)
        conflict = self.plan_a.conflicts[0]
        self.assertEqual(conflict["assetGroup"], ASSET_REL)
        self.assertEqual(conflict["providers"], ["A", "B"])
        self.assertEqual(conflict["winner"], "A")
        self.assertEqual(conflict["losers"], ["B"])
        self.assertEqual(self.plan_b.conflicts[0]["winner"], "B")

    def test_winner_output_equals_full_winner_pak(self):
        self.assertEqual(
            self.repak.hash_list(self.result_a.output),
            self.repak.hash_list(DIST / "Camera_A_P.pak"),
        )
        self.assertEqual(
            self.repak.hash_list(self.result_b.output),
            self.repak.hash_list(DIST / "Camera_B_P.pak"),
        )

    def test_loser_content_never_appears(self):
        a_uexp = self.manifest("A")["members"][ASSET_REL + ".uexp"]["sha256"]
        b_uexp = self.manifest("B")["members"][ASSET_REL + ".uexp"]["sha256"]
        merged_a = self.repak.hash_list(self.result_a.output)
        merged_b = self.repak.hash_list(self.result_b.output)
        self.assertEqual(merged_a[ASSET_REL + ".uexp"], a_uexp)
        self.assertNotEqual(merged_a[ASSET_REL + ".uexp"], b_uexp)
        self.assertEqual(merged_b[ASSET_REL + ".uexp"], b_uexp)
        self.assertNotEqual(merged_b[ASSET_REL + ".uexp"], a_uexp)

    def test_output_metadata_is_complete(self):
        for label in "AB":
            directory = self.merged_dir / label
            self.assertEqual((directory / "G2Mods_P.pak").name, "G2Mods_P.pak")
            owners = json.loads((directory / "owners.json").read_text(encoding="utf-8"))
            report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
            self.assertEqual(owners["owner"], label)
            self.assertEqual(owners["items"][0]["winner"], label)
            self.assertEqual(report["verification"]["loserResidue"], False)
            self.assertTrue(report["verification"]["memberHashesMatch"])
            self.assertEqual(report["verification"]["mountPoint"], "../../../")

    def test_merge_is_content_deterministic(self):
        first = content_digest(self.repak.hash_list(self.result_a.output))
        second_dir = self.merged_dir / "A2"
        second = build(self.repak, plan_merge(self.repak, self.inputs, "A"), second_dir)
        self.assertEqual(first, content_digest(self.repak.hash_list(second.output)))
        self.assertEqual(self.result_a.content_sha256, second.content_sha256)

    def test_owner_must_be_a_provider(self):
        with self.assertRaises(MergeError):
            plan_merge(self.repak, [InputPak("A", DIST / "Camera_A_P.pak")], "B")

    def test_identical_duplicates_are_deduplicated(self):
        same = DIST / "Camera_A_P.pak"
        plan = plan_merge(self.repak, [InputPak("A", same), InputPak("C", same)], "A")
        self.assertEqual(plan.conflicts, [])
        self.assertEqual(len(plan.shared), 1)
        self.assertEqual(plan.winners[ASSET_REL].label, "A")


class GroupSafetyTests(unittest.TestCase):
    def test_rejects_traversal_and_drive_paths(self):
        for path in (
            "G2_depart/Content/../x.uasset",
            "C:/G2_depart/Content/x.uasset",
            "G2_depart\\Content\\x.uasset",
            "/G2_depart/Content/x.uasset",
            "Engine/Content/x.uasset",
        ):
            with self.assertRaises(GroupError):
                validate_member_path(path)

    def test_rejects_incomplete_groups(self):
        with self.assertRaises(GroupError):
            build_groups({"G2_depart/Content/A/x.uasset": "0" * 64})
        with self.assertRaises(GroupError):
            build_groups({"G2_depart/Content/A/x.uexp": "0" * 64})

    def test_accepts_valid_group(self):
        groups = build_groups({
            "G2_depart/Content/A/x.uasset": "a" * 64,
            "G2_depart/Content/A/x.uexp": "b" * 64,
        })
        self.assertEqual(list(groups), ["G2_depart/Content/A/x"])


class BasePakSafetyTests(CameraPrototypeBase):
    def test_base_pak_fingerprint_unchanged(self):
        log = json.loads((DIST / "build.log.json").read_text(encoding="utf-8"))
        base = Path(log["basePak"])
        self.assertTrue(base.is_file())
        self.assertEqual(base.stat().st_size, log["basePakStat"]["size"])
        self.assertEqual(base.stat().st_mtime_ns, log["basePakStat"]["mtime_ns"])
        recorded = log.get("basePakSha256File")
        self.assertRegex(recorded or "", r"^[0-9a-f]{64}\s+\*")
        self.assertIn("G2_depart-WindowsNoEditor.pak", recorded)


if __name__ == "__main__":
    unittest.main(verbosity=2)
