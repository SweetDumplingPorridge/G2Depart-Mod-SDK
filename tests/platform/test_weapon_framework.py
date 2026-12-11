import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from frameworks.weapon_framework import (
    baseline_registry, WeaponRegistry, Weapon, Attachment, Change, WeaponError
)

A="test.camera.a"
B="test.camera.b"
C="test.pistol.c"
D="test.camera.d"

class WeaponFrameworkTests(unittest.TestCase):
    def setUp(self):
        self.r = baseline_registry()

    def test_only_A(self):
        p=self.r.plan(enabled={A},owners={})
        self.assertEqual(p["effectiveProperties"]["game.camera"]["damage"],1000)
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1400)

    def test_only_B(self):
        p=self.r.plan(enabled={B},owners={})
        self.assertEqual(p["effectiveProperties"]["game.camera"]["damage"],750)
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1900)

    def test_C_independent(self):
        p=self.r.plan(enabled={C},owners={})
        self.assertTrue(p["effectiveProperties"]["game.pistol_light"]["automatic"])
        self.assertEqual(p["effectiveProperties"]["game.camera"]["damage"],500)

    def test_A_C(self):
        p=self.r.plan(enabled={A,C})
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1400)
        self.assertTrue(p["effectiveProperties"]["game.pistol_light"]["automatic"])

    def test_B_C(self):
        p=self.r.plan(enabled={B,C})
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1900)
        self.assertTrue(p["effectiveProperties"]["game.pistol_light"]["automatic"])

    def test_AB_unresolved(self):
        with self.assertRaisesRegex(WeaponError,"Explicit winner"):
            self.r.plan(enabled={A,B})

    def test_ABCD_A(self):
        p=self.r.plan(enabled={A,B,C,D},owners={"test.camera.scheme":A})
        self.assertEqual(set(p["activeMods"]),{A,C,D})
        self.assertEqual(p["disabledMods"],[B])
        self.assertEqual(p["effectiveProperties"]["game.camera"]["damage"],1000)
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1400)
        self.assertTrue(p["effectiveProperties"]["game.pistol_light"]["automatic"])
        self.assertEqual(len(p["behaviors"]),1)

    def test_ABCD_B(self):
        p=self.r.plan(enabled={A,B,C,D},owners={"test.camera.scheme":B})
        self.assertEqual(set(p["activeMods"]),{B,C,D})
        self.assertEqual(p["disabledMods"],[A])
        self.assertEqual(p["effectiveProperties"]["game.camera"]["damage"],750)
        self.assertEqual(p["effectiveProperties"]["game.camera"]["rangeCm"],1900)
        self.assertEqual(len(p["behaviors"]),1)

    def test_A_angle_blocked(self):
        p=self.r.plan(enabled={A})
        self.assertIsNone(p["effectiveProperties"]["game.camera"]["attackAngleDegrees"])
        self.assertTrue(any(i.get("field")=="attackAngleDegrees" for i in p["blocked"]))

    def test_D_runtime_blocked(self):
        p=self.r.plan(enabled={D})
        self.assertFalse(p["runtimeRegistrationAvailable"])
        self.assertEqual(p["behaviors"][0]["status"],"blocked")
        self.assertTrue(any(i.get("behavior")=="test.camera.hold_repeat" for i in p["blocked"]))

    def test_C_does_not_change_damage(self):
        p=self.r.plan(enabled={C})
        self.assertEqual(p["effectiveProperties"]["game.pistol_light"]["damage"],375.0)

    def test_intervals_unchanged(self):
        p=self.r.plan(enabled={A,B,C,D},owners={"test.camera.scheme":A})
        self.assertEqual(p["effectiveProperties"]["game.camera"]["shootingIntervalSeconds"],0.5)
        self.assertEqual(p["effectiveProperties"]["game.pistol_light"]["shootingIntervalSeconds"],0.2)

    def test_determinism(self):
        a=self.r.plan(enabled={A,C})
        b=self.r.plan(enabled={C,A})
        self.assertEqual(a["fingerprint"],b["fingerprint"])

    def test_invalid_id(self):
        with self.assertRaises(WeaponError):
            self.r.register_weapon(Weapon("bad ID","test.x",{}))

    def test_duplicate_weapon(self):
        with self.assertRaises(WeaponError):
            self.r.register_weapon(Weapon("game.camera","test.other",{}))

    def test_duplicate_attachment(self):
        a=Attachment("addon.scope","test.addon","sight",("pistol",))
        self.r.register_attachment(a)
        with self.assertRaises(WeaponError):
            self.r.register_attachment(a)

    def test_attachment_compatible(self):
        self.r.register_attachment(Attachment("addon.scope","test.addon","sight",("pistol",)))
        self.assertEqual(self.r.compatible("game.pistol_light","addon.scope"),(True,"compatible"))

    def test_attachment_invalid_slot(self):
        self.r.register_attachment(Attachment("addon.scope","test.addon","optic",("pistol",)))
        self.assertEqual(self.r.compatible("game.pistol_light","addon.scope"),(False,"missing-slot"))

    def test_attachment_invalid_tag(self):
        self.r.register_attachment(Attachment("addon.scope","test.addon","sight",("rifle",)))
        self.assertEqual(self.r.compatible("game.pistol_light","addon.scope"),(False,"required-tag-missing"))

    def test_attachment_excluded_tag(self):
        self.r.register_attachment(Attachment("addon.scope","test.addon","sight",("pistol",),("light",)))
        self.assertEqual(self.r.compatible("game.pistol_light","addon.scope"),(False,"excluded-weapon-tag"))

    def test_unverified_new_behavior_status(self):
        with self.assertRaises(WeaponError):
            self.r.register_behavior("test.other","game.camera","test.cam.behavior",adapter="x",status="verified")

    def test_non_numeric_add_rejected(self):
        with self.assertRaises(WeaponError):
            self.r.register_change(Change("test.other","game.camera","damage","Add",float("nan")))

    def test_unknown_weapon_change(self):
        with self.assertRaises(WeaponError):
            self.r.register_change(Change("test.other","game.unknown","damage","Set",12))

    def test_same_field_conflict(self):
        self.r.register_change(Change("test.other","game.camera","rangeCm","Add",100))
        with self.assertRaisesRegex(WeaponError,"Same-field ambiguity"):
            self.r.plan(enabled={A,"test.other"})

    def test_no_Pak_claim(self):
        p=self.r.plan(enabled={A,C,D})
        self.assertFalse(p["cookedAssetOutputAvailable"])

if __name__=="__main__":
    unittest.main()
