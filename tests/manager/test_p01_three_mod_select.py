"""Regression: A+B+C must select one camera winner while retaining C."""
from __future__ import annotations
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "manager"))
from g2mod_manager.pak import Repak
from g2mod_manager.uassetgui import UAssetGui
from g2mod_manager.merge import InputPak, MergeError, index_inputs
from g2mod_manager.p01 import merge_paks
from g2mod_manager.semantic import SemanticError

A = ROOT / "dist/P0Camera/Camera_A_P.pak"
B = ROOT / "dist/P0Camera/Camera_B_P.pak"
C = ROOT / "dist/P0Pistol/Pistol_Auto_P.pak"
BASE = ROOT / "build/scratch/P0Camera/base/Table_gun_data.uasset"
REPAK = ROOT / "tools/repak-v0.2.3/repak.exe"
GUI = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
FIELD_AUTO = "shooting_mode_auto?_23_6C6313F744473A18F2C669A0F50F6DA6"
FIELD_DAMAGE = "gun_damage_9_BDAB6E634FF077C49F7977895B6ABE01"
FIELD_RANGE = "shooting_range_17_AF99360C4CD58C7DBCDF1E9B68B18D2E"
GROUP = "G2_depart/Content/player_character_BP/00_char_bp/weapon_table/table/Table_gun_data"

class TripleSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repak = Repak(REPAK)
        cls.gui = UAssetGui(GUI)
        cls.inputs = [InputPak(k, p) for k,p in (("A",A), ("B",B), ("C",C))]
        cls.results = {}
        cls.reports = {}
        for owner in ("A","B"):
            result = merge_paks(cls.repak, cls.gui, cls.inputs,
                   ROOT / "build/p01-triple-tests" / owner,
                   owner=owner, base_data_table=BASE, semantic_merge=True)
            cls.results[owner] = result
            cls.reports[owner] = json.loads(result.report_path.read_text(encoding="utf-8"))

    def test_A_plus_C_and_B_plus_C_content(self):
        for owner, suffix in (("A","AC"), ("B","BC")):
            expected = ROOT / "dist/P0Pistol" / ("merge_" + suffix) / "G2Mods_P.pak"
            self.assertEqual(self.repak.hash_list(self.results[owner].output),
                             self.repak.hash_list(expected))
            self.assertEqual(self.results[owner].info.entries,2)

    def test_both_are_real_camera_conflicts_with_explicit_winner(self):
        for owner in ("A","B"):
            record = self.reports[owner]["resolvedSemanticConflicts"]
            self.assertEqual(len(record),1)
            self.assertEqual(record[0]["row"],"8")
            self.assertEqual(record[0]["winner"],owner)
            self.assertEqual(record[0]["losers"],[("B" if owner=="A" else "A")])
            self.assertEqual(self.reports[owner]["winners"][GROUP], f"{owner}+C")
            owners = json.loads(self.results[owner].owners_path.read_text(encoding="utf-8"))
            self.assertEqual(owners["items"][0]["winner"], f"{owner}+C")
            self.assertEqual(self.reports[owner]["semanticStatus"],
                             "camera-conflict-resolved-plus-independent-mods")

    def test_C_remains_effective(self):
        for owner in ("A","B"):
            effective = self.reports[owner]["effective"][GROUP]
            self.assertEqual(effective["1"][FIELD_AUTO],{"source":"C","value":True})
            self.assertEqual(effective["8"][FIELD_DAMAGE]["source"],owner)
            self.assertEqual(effective["8"][FIELD_RANGE]["source"],owner)

    def test_camera_numerics_exclusive(self):
        for owner,dmg,rng in (("A",1000.0,1400.0),("B",750.0,1900.0)):
            effective = self.reports[owner]["effective"][GROUP]["8"]
            self.assertEqual(effective[FIELD_DAMAGE]["value"],dmg)
            self.assertEqual(effective[FIELD_RANGE]["value"],rng)
            self.assertEqual(len(effective),2)

    def test_without_winner_fails_closed(self):
        with self.assertRaises(SemanticError):
            merge_paks(self.repak, self.gui, self.inputs,
                ROOT/"build/p01-triple-tests/noowner",base_data_table=BASE,
                semantic_merge=True)

    def test_non_camera_winner_cannot_override_camera(self):
        with self.assertRaises(SemanticError):
            merge_paks(self.repak, self.gui, self.inputs,
                ROOT/"build/p01-triple-tests/wrongowner",owner="C",
                base_data_table=BASE,semantic_merge=True)

    def test_rejects_unsafe_input_label(self):
        with self.assertRaises(MergeError):
            index_inputs(self.repak,[InputPak("../outside",C)])

if __name__=="__main__":
    unittest.main()
