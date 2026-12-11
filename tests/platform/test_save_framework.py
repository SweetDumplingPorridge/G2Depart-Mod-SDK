"""Offline tests for frameworks/save_framework.py.

Every test works inside a TemporaryDirectory with opaque bytes. No test reads,
writes or launches anything in G2_depart, and no test needs the game.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "save_framework", ROOT / "frameworks" / "save_framework.py"
)
SF = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = SF
SPEC.loader.exec_module(SF)


class RepositoryCase(unittest.TestCase):
    NOW = 1_700_000_000.0

    def setUp(self) -> None:
        self._tempdir = tempfile.TemporaryDirectory(prefix="g2save-test-")
        self.base = Path(self._tempdir.name)
        self.root = self.base / "repo"
        self.now = self.NOW
        self.repo = SF.SaveRepository(self.root, clock=lambda: self.now)

    def tearDown(self) -> None:
        self._tempdir.cleanup()

    def tick(self, seconds: float = 1.0) -> None:
        self.now += seconds

    def payload(self, seed: int, size: int = 96) -> bytes:
        return bytes((seed * 37 + index * 11) % 256 for index in range(size))

    def slot_path(self, repo: SF.SaveRepository, slot_id: str) -> Path:
        return repo.slots_dir / (slot_id + ".g2sav")

    def autosave_ids(self, repo: SF.SaveRepository | None = None) -> list[str]:
        repo = repo or self.repo
        return [record.slot_id for record in repo.list_slots() if record.kind == "autosave"]

    def profile(
        self,
        specs,
        *,
        order=None,
        groups=None,
        winners=None,
        game_version="1.0.5",
        framework_api=SF.FRAMEWORK_API,
    ):
        profile = SF.ModProfile(
            framework_api=framework_api,
            game_version=game_version,
            profile_id="unit-profile",
        )
        for name, version, digest in specs:
            profile.add(
                SF.ModRecord(
                    name,
                    version,
                    digest * 64,
                    group=(groups or {}).get(name),
                )
            )
        profile.set_order(order if order is not None else [spec[0] for spec in specs])
        for group, winner in (winners or {}).items():
            profile.set_winner(group, winner)
        return profile


class PathSafetyTests(RepositoryCase):
    def test_repository_refuses_savegames_directory(self) -> None:
        target = self.base / "G2_depart" / "Saved" / "SaveGames"
        target.mkdir(parents=True)
        with self.assertRaises(SF.PathSecurityError):
            SF.SaveRepository(target)
        self.assertEqual(list(target.iterdir()), [])

    def test_repository_refuses_game_saved_tree(self) -> None:
        target = self.base / "G2_depart" / "Saved"
        target.mkdir(parents=True)
        with self.assertRaises(SF.PathSecurityError):
            SF.SaveRepository(target)

    def test_slot_names_reject_traversal_and_windows_devices(self) -> None:
        evil = [
            "../manual-001",
            "manual-001/..",
            "manual-001\\x",
            "C:manual-001",
            "manual-001\x00",
            " manual-001",
            "manual-001.",
            "CON",
            "..",
            "",
        ]
        for name in evil:
            with self.subTest(name=name):
                with self.assertRaises(SF.PathSecurityError):
                    SF.validate_slot_name(name)

    def test_protected_game_slots_are_rejected(self) -> None:
        for name in ("GG_save_S_ACHI", "GG_save_S_NGBU_0", "GG_save_D_BK_999", "gg_save_s_0"):
            with self.subTest(name=name):
                with self.assertRaises(SF.ProtectedSlotError):
                    SF.validate_slot_name(name)
        self.assertTrue(SF.is_protected_slot_name("GG_save_S_AI_BK_999"))
        self.assertFalse(SF.is_protected_slot_name("manual-001"))

    def test_safe_child_stays_inside_the_repository(self) -> None:
        root = self.repo.slots_dir
        root.mkdir(parents=True, exist_ok=True)
        self.assertEqual(SF.safe_child(root, "manual-001.g2sav"), root / "manual-001.g2sav")
        for bad in ("../x.g2sav", "sub/x.g2sav", "..\\x.g2sav", ".hidden", ""):
            with self.subTest(name=bad):
                with self.assertRaises(SF.PathSecurityError):
                    SF.safe_child(root, bad)


class SlotTests(RepositoryCase):
    def test_roundtrip_preserves_opaque_bytes(self) -> None:
        data = bytes(range(256)) * 3 + b"\x00\xff\x00opaque\x80"
        record = self.repo.save_manual(1, data)
        self.assertEqual(record.slot_id, "manual-001")
        self.assertEqual(record.payload_sha256, SF.sha256_bytes(data))
        self.assertEqual(self.repo.read_slot("manual-001").payload, data)
        self.assertEqual(len(self.repo.list_slots()), 1)

    def test_slot_ids_are_zero_padded(self) -> None:
        self.repo.save_manual(7, b"manual")
        self.repo.autosave(b"auto", world_slot="manual-007")
        self.assertEqual([record.slot_id for record in self.repo.list_slots()], ["manual-007"])

    def test_manual_capacity_is_at_least_one_hundred(self) -> None:
        self.assertGreaterEqual(SF.MIN_MANUAL_SLOTS, 100)
        with self.assertRaises(ValueError):
            SF.SaveRepository(self.base / "small", manual_capacity=99)

        wide = SF.SaveRepository(self.base / "wide", manual_capacity=100, clock=lambda: self.now)
        wide.save_manual(1, b"first")
        wide.save_manual(100, b"last")
        self.assertEqual(
            [record.slot_id for record in wide.list_slots()], ["manual-001", "manual-100"]
        )
        with self.assertRaises(SF.SlotError):
            wide.save_manual(101, b"overflow")
        with self.assertRaises(SF.SlotError):
            wide.save_manual(0, b"underflow")
        with self.assertRaises(SF.SlotError):
            wide.save_manual(True, b"bool")

    def test_overwrite_replaces_payload_atomically(self) -> None:
        self.repo.save_manual(1, b"first")
        self.repo.save_manual(1, b"second")
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"second")
        self.assertEqual(len(self.repo.list_slots()), 1)

    def test_checksum_is_verified_on_read(self) -> None:
        self.repo.save_manual(1, self.payload(3))
        path = self.slot_path(self.repo, "manual-001")
        blob = bytearray(path.read_bytes())
        blob[-1] ^= 0xFF
        path.write_bytes(bytes(blob))
        with self.assertRaises(SF.ChecksumError):
            self.repo.read_slot("manual-001")

    def test_payload_checksum_is_checked_independently_of_the_index(self) -> None:
        self.repo.save_manual(1, self.payload(4, 128))
        path = self.slot_path(self.repo, "manual-001")
        blob = bytearray(path.read_bytes())
        blob[-1] ^= 0x01
        tampered = bytes(blob)
        path.write_bytes(tampered)

        index = json.loads(self.repo.index_path.read_text(encoding="utf-8"))
        index["slots"][0]["sha256"] = SF.sha256_bytes(tampered)
        self.repo.index_path.write_text(SF.canonical_json(index, indent=2), encoding="utf-8")
        with self.assertRaises(SF.ChecksumError):
            self.repo.read_slot("manual-001")

    def test_corrupt_index_fails_closed(self) -> None:
        self.repo.save_manual(1, b"data")
        self.repo.index_path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SF.ManifestError):
            self.repo.list_slots()
        with self.assertRaises(SF.ManifestError):
            self.repo.save_manual(2, b"blocked")

    def test_delete_requires_confirmation_and_retires_the_file(self) -> None:
        self.repo.save_manual(1, b"data")
        with self.assertRaises(SF.SaveError):
            self.repo.delete_slot("manual-001")
        result = self.repo.delete_slot("manual-001", confirm=True)
        self.assertEqual(result["slotId"], "manual-001")
        self.assertEqual(self.repo.list_slots(), [])
        retired = list(self.repo.trash_dir.iterdir())
        self.assertEqual(len(retired), 1)


class AtomicWriteTests(RepositoryCase):
    def test_no_temp_files_remain_after_success(self) -> None:
        self.repo.save_manual(1, b"data")
        for directory in (self.repo.root, self.repo.slots_dir, self.repo.journal_dir):
            self.assertEqual(list(directory.glob(SF.TMP_PREFIX + "*")), [], directory)

    def test_failed_replace_keeps_the_original_bytes(self) -> None:
        self.repo.save_manual(1, b"original")

        def hook(stage, path):
            if stage == "slot-before-replace" and path.name == "manual-001.g2sav":
                raise RuntimeError("injected replace failure")

        self.repo.fault_hook = hook
        with self.assertRaises(RuntimeError):
            self.repo.save_manual(1, b"replacement")
        self.repo.fault_hook = None
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"original")
        self.assertEqual(list(self.repo.slots_dir.glob(SF.TMP_PREFIX + "*")), [])

    def test_failure_after_replace_rolls_back(self) -> None:
        self.repo.save_manual(1, b"original")

        def hook(stage, path):
            if stage == "slot-after-replace" and path.name == "manual-001.g2sav":
                raise RuntimeError("injected post-replace failure")

        self.repo.fault_hook = hook
        with self.assertRaises(RuntimeError):
            self.repo.save_manual(1, b"replacement")
        self.repo.fault_hook = None
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"original")

    def test_recover_completes_a_journaled_write(self) -> None:
        for directory in (self.repo.slots_dir, self.repo.journal_dir):
            directory.mkdir(parents=True, exist_ok=True)
        payload = b"recovered payload\x00\xff"
        header = SF.slot_header(
            "manual-002", "manual", 2, payload, created_at=self.now
        )
        temp = self.repo.slots_dir / ".tmp-interrupted"
        temp.write_bytes(SF.encode_slot(header, payload))
        journal = {
            "schema": SF.JOURNAL_SCHEMA,
            "target": "manual-002.g2sav",
            "temp": temp.name,
            "expectedSha256": SF.sha256_bytes(temp.read_bytes()),
            "createdAt": self.now,
        }
        (self.repo.journal_dir / "txn.json").write_text(
            SF.canonical_json(journal), encoding="utf-8"
        )

        report = self.repo.recover()
        self.assertIn("manual-002.g2sav", report["completed"])
        self.assertEqual(self.repo.read_slot("manual-002").payload, payload)
        self.assertEqual(list(self.repo.journal_dir.glob("*.json")), [])

    def test_recover_quarantines_an_orphan_temp_file(self) -> None:
        self.repo.slots_dir.mkdir(parents=True, exist_ok=True)
        orphan = self.repo.slots_dir / ".tmp-orphan"
        orphan.write_bytes(b"half written junk")
        report = self.repo.recover()
        self.assertTrue(report["quarantined"])
        self.assertFalse(orphan.exists())
        self.assertTrue(any(self.repo.quarantine_dir.iterdir()))

    def test_recover_drops_a_journal_when_the_target_is_already_committed(self) -> None:
        self.repo.save_manual(1, b"committed")
        digest = SF.sha256_file(self.slot_path(self.repo, "manual-001"))
        journal = {
            "schema": SF.JOURNAL_SCHEMA,
            "target": "manual-001.g2sav",
            "temp": ".tmp-gone",
            "expectedSha256": digest,
            "createdAt": self.now,
        }
        (self.repo.journal_dir / "stale.json").write_text(
            SF.canonical_json(journal), encoding="utf-8"
        )
        report = self.repo.recover()
        self.assertIn("stale.json", report["droppedJournals"])
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"committed")

    def test_recover_adopts_an_orphan_slot_file(self) -> None:
        self.repo.save_manual(1, b"one")
        payload = b"orphan slot"
        header = SF.slot_header("manual-002", "manual", 2, payload, created_at=self.now)
        self.slot_path(self.repo, "manual-002").write_bytes(SF.encode_slot(header, payload))
        report = self.repo.recover()
        self.assertIn("manual-002", report["adopted"])
        self.assertEqual(self.repo.read_slot("manual-002").payload, payload)

    def test_recover_quarantines_a_corrupt_index_and_rebuilds(self) -> None:
        self.repo.save_manual(1, b"data")
        self.repo.index_path.write_text("{broken", encoding="utf-8")
        report = self.repo.recover()
        self.assertTrue(report["quarantined"])
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"data")

    def test_invalid_slot_file_is_reported_and_not_adopted(self) -> None:
        self.repo.save_manual(1, b"good")
        (self.repo.slots_dir / "manual-009.g2sav").write_bytes(b"not a slot")
        report = self.repo.recover()
        self.assertEqual(report["adopted"], [])
        invalid = [entry["file"] for entry in self.repo.invalid_entries()]
        self.assertIn("manual-009.g2sav", invalid)
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"good")


class AutosaveTests(RepositoryCase):
    def test_autosave_does_not_choose_a_world_implicitly(self) -> None:
        self.repo.save_manual(1, b"keep")
        with self.assertRaises(TypeError):
            self.repo.autosave(b"ambiguous")
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"keep")

    def test_obsolete_retention_configuration_is_rejected(self) -> None:
        with self.assertRaises(TypeError):
            SF.SaveRepository(self.base / "old-policy", autosave_keep=10)

    def test_many_autosaves_never_create_other_slots(self) -> None:
        self.repo.save_manual(1, b"old world")
        self.repo.save_manual(2, b"new world")
        for index in range(16):
            self.repo.autosave(b"progress-%d" % index, world_slot="manual-002")
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"old world")
        self.assertEqual(self.repo.read_slot("manual-002").payload, b"progress-15")
        self.assertEqual(self.autosave_ids(), [])
        self.assertEqual(len(self.repo.list_slots()), 2)


class BackupTests(RepositoryCase):
    def test_backup_manifest_readme_and_hashes(self) -> None:
        self.repo.save_manual(1, self.payload(1))
        self.repo.save_manual(2, self.payload(2))
        before = {
            path.name: SF.sha256_file(path)
            for path in self.repo.slots_dir.glob("*.g2sav")
        }
        backup = self.repo.backup("unit")
        manifest_path = backup.path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(manifest["schema"], SF.BACKUP_SCHEMA)
        self.assertEqual(manifest["backupId"], backup.backup_id)
        self.assertEqual(len(manifest["slots"]), 2)
        for entry in manifest["slots"]:
            copied = backup.path / "slots" / entry["file"]
            self.assertTrue(copied.is_file())
            self.assertEqual(SF.sha256_file(copied), entry["sha256"])
        self.assertTrue((backup.path / "README.txt").is_file())
        self.assertNotIn(str(self.base), manifest_path.read_text(encoding="utf-8"))

        after = {
            path.name: SF.sha256_file(path)
            for path in self.repo.slots_dir.glob("*.g2sav")
        }
        self.assertEqual(before, after)

    def test_backup_rejects_unsafe_tags(self) -> None:
        with self.assertRaises(SF.SaveError):
            self.repo.backup("../evil")
        with self.assertRaises(SF.SaveError):
            self.repo.backup("with space")

    def test_restore_roundtrip_and_pre_restore_backup(self) -> None:
        self.repo.save_manual(1, b"version-one")
        backup = self.repo.backup("manual")
        self.repo.save_manual(1, b"version-two")

        result = self.repo.restore(backup.backup_id, confirm=True)
        self.assertEqual(result["restored"], ["manual-001"])
        self.assertIn("pre-restore", result["preBackup"])
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"version-one")
        self.assertTrue(any("pre-restore" in item for item in self.repo.list_backups()))

    def test_restore_requires_explicit_confirmation(self) -> None:
        self.repo.save_manual(1, b"one")
        backup = self.repo.backup("manual")
        self.repo.save_manual(1, b"two")

        plan = self.repo.restore(backup.backup_id, dry_run=True)
        self.assertTrue(plan["dryRun"])
        self.assertEqual(plan["plan"][0]["slotId"], "manual-001")
        with self.assertRaises(SF.SaveError):
            self.repo.restore(backup.backup_id)
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"two")

    def test_restore_rejects_a_corrupt_backup_before_writing(self) -> None:
        self.repo.save_manual(1, b"one")
        backup = self.repo.backup("manual")
        self.repo.save_manual(1, b"two")

        copied = backup.path / "slots" / "manual-001.g2sav"
        blob = bytearray(copied.read_bytes())
        blob[-1] ^= 0xFF
        copied.write_bytes(bytes(blob))

        with self.assertRaises(SF.ChecksumError):
            self.repo.restore(backup.backup_id, confirm=True)
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"two")
        self.assertFalse(any("pre-restore" in item for item in self.repo.list_backups()))

    def test_restore_failure_rolls_back_every_applied_slot(self) -> None:
        self.repo.save_manual(1, b"one-old")
        self.repo.save_manual(2, b"two-old")
        backup = self.repo.backup("manual")
        self.repo.save_manual(1, b"one-new")
        self.repo.save_manual(2, b"two-new")

        def hook(stage, path):
            if stage == "slot-after-replace" and path.name == "manual-002.g2sav":
                raise RuntimeError("injected restore failure")

        self.repo.fault_hook = hook
        with self.assertRaises(RuntimeError):
            self.repo.restore(backup.backup_id, confirm=True)
        self.repo.fault_hook = None
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"one-new")
        self.assertEqual(self.repo.read_slot("manual-002").payload, b"two-new")


class BundleTests(RepositoryCase):
    def export(self, repo: SF.SaveRepository, name: str = "bundle.json") -> Path:
        target = self.base / name
        result = repo.export_bundle(target)
        self.assertEqual(result["file"], name)
        self.assertEqual(result["slotCount"], len(repo.list_slots()))
        return target

    def rewrite(self, path: Path, document: dict) -> None:
        body = {key: value for key, value in document.items() if key != "checksum"}
        document["checksum"] = SF.sha256_bytes(SF.canonical_json(body).encode("utf-8"))
        path.write_text(SF.canonical_json(document, indent=2), encoding="utf-8")

    def test_export_import_roundtrip_into_a_fresh_repository(self) -> None:
        effective = self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "2.1.0", "b")]
        ).effective()
        self.repo.save_manual(1, self.payload(9), mods=effective)
        self.repo.save_manual(2, b"world-two", mods=effective)
        self.repo.autosave(b"auto-payload", world_slot="manual-002", mods=effective)
        bundle = self.export(self.repo)

        other = SF.SaveRepository(self.base / "repo-b", clock=lambda: self.now)
        result = other.import_bundle(bundle, confirm=True)
        self.assertEqual(sorted(result["imported"]), ["manual-001", "manual-002"])
        entry = other.read_slot("manual-001")
        self.assertEqual(entry.payload, self.payload(9))
        self.assertEqual(entry.mods["fingerprint"], effective.fingerprint)
        self.assertEqual(entry.mods["order"], ["base.alpha", "test.beta"])

    def test_bundle_checksum_is_verified(self) -> None:
        self.repo.save_manual(1, b"data")
        bundle = self.export(self.repo)
        document = json.loads(bundle.read_text(encoding="utf-8"))
        document["note"] = "tampered"
        bundle.write_text(SF.canonical_json(document, indent=2), encoding="utf-8")

        other = SF.SaveRepository(self.base / "repo-b", clock=lambda: self.now)
        with self.assertRaises(SF.ChecksumError):
            other.import_bundle(bundle, confirm=True)
        self.assertEqual(other.list_slots(), [])

    def test_bundle_slot_payload_is_verified_even_with_a_valid_bundle_checksum(self) -> None:
        self.repo.save_manual(1, b"data")
        bundle = self.export(self.repo)
        document = json.loads(bundle.read_text(encoding="utf-8"))
        document["slots"][0]["payloadBase64"] = "ZXZpbA=="
        document["slots"][0]["size"] = 4
        self.rewrite(bundle, document)

        other = SF.SaveRepository(self.base / "repo-b", clock=lambda: self.now)
        with self.assertRaises(SF.ChecksumError):
            other.import_bundle(bundle, confirm=True)
        self.assertEqual(other.list_slots(), [])

    def test_bundle_rejects_path_traversal_slot_ids(self) -> None:
        self.repo.save_manual(1, b"data")
        bundle = self.export(self.repo)
        document = json.loads(bundle.read_text(encoding="utf-8"))
        document["slots"][0]["slotId"] = "../../evil"
        self.rewrite(bundle, document)

        other = SF.SaveRepository(self.base / "repo-b", clock=lambda: self.now)
        with self.assertRaises(SF.PathSecurityError):
            other.import_bundle(bundle, confirm=True)

    def test_import_requires_overwrite_and_confirmation(self) -> None:
        self.repo.save_manual(1, b"one")
        bundle = self.export(self.repo)
        self.repo.save_manual(1, b"two")

        with self.assertRaises(SF.SlotError):
            self.repo.import_bundle(bundle, confirm=True)
        with self.assertRaises(SF.SaveError):
            self.repo.import_bundle(bundle, overwrite=True, confirm=False)

        result = self.repo.import_bundle(bundle, overwrite=True, confirm=True)
        self.assertEqual(result["imported"], ["manual-001"])
        self.assertIn("pre-import", result["preBackup"])
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"one")

    def test_export_refuses_a_savegames_target(self) -> None:
        self.repo.save_manual(1, b"data")
        target = self.base / "SaveGames" / "bundle.json"
        target.parent.mkdir()
        with self.assertRaises(SF.PathSecurityError):
            self.repo.export_bundle(target)


class ModMetadataTests(RepositoryCase):
    def test_effective_metadata_records_versions_hashes_order_and_api(self) -> None:
        effective = self.profile(
            [("base.alpha", "1.2.3", "a"), ("test.beta", "0.4.0", "b")],
            order=["test.beta", "base.alpha"],
        ).effective()
        snapshot = effective.to_snapshot()

        self.assertEqual(snapshot["frameworkApi"], SF.FRAMEWORK_API)
        self.assertEqual(snapshot["order"], ["test.beta", "base.alpha"])
        self.assertEqual(snapshot["mods"][0]["name"], "test.beta")
        self.assertEqual(snapshot["mods"][0]["version"], "0.4.0")
        self.assertEqual(snapshot["mods"][0]["sha256"], "b" * 64)
        self.assertEqual(len(effective.fingerprint), 64)

    def test_fingerprint_is_deterministic_across_insertion_orders(self) -> None:
        first = self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "2.0.0", "b")],
            order=["base.alpha", "test.beta"],
        ).effective()
        second = self.profile(
            [("test.beta", "2.0.0", "b"), ("base.alpha", "1.0.0", "a")],
            order=["base.alpha", "test.beta"],
        ).effective()
        self.assertEqual(first.fingerprint, second.fingerprint)

    def test_exclusive_group_requires_an_explicit_winner(self) -> None:
        profile = self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")],
            groups={"base.alpha": "autofire", "test.beta": "autofire"},
        )
        with self.assertRaises(SF.ModProfileError):
            profile.effective()

    def test_winner_excludes_the_loser_entirely(self) -> None:
        effective = self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")],
            groups={"base.alpha": "autofire", "test.beta": "autofire"},
            winners={"autofire": "base.alpha"},
        ).effective()
        snapshot = effective.to_snapshot()

        self.assertEqual(snapshot["order"], ["base.alpha"])
        self.assertEqual(snapshot["winners"], {"autofire": "base.alpha"})
        self.assertEqual(snapshot["excluded"], [{"name": "test.beta", "reason": "exclusive-group-loser:autofire"}])
        self.assertTrue(snapshot["mods"][0]["winner"])
        self.assertNotIn("test.beta", [item["name"] for item in snapshot["mods"]])

    def test_unknown_or_mismatched_winner_is_rejected(self) -> None:
        profile = self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")],
            groups={"base.alpha": "autofire", "test.beta": "autofire"},
        )
        with self.assertRaises(SF.ModProfileError):
            profile.set_winner("autofire", "missing.mod")
        with self.assertRaises(SF.ModProfileError):
            profile.set_winner("other", "base.alpha")
        with self.assertRaises(SF.ModProfileError):
            SF.ModProfile().add(SF.ModRecord("Bad Name", "1.0.0", "a" * 64))
        with self.assertRaises(SF.ModProfileError):
            SF.ModProfile().add(SF.ModRecord("base.alpha", "1.0", "a" * 64))
        with self.assertRaises(SF.ModProfileError):
            SF.ModProfile().add(SF.ModRecord("base.alpha", "1.0.0", "abc"))

    def test_effective_metadata_is_stored_in_the_slot_header(self) -> None:
        effective = self.profile([("base.alpha", "3.2.1", "c")]).effective()
        self.repo.save_manual(1, b"payload", mods=effective)
        entry = self.repo.read_slot("manual-001")
        self.assertEqual(entry.mods["fingerprint"], effective.fingerprint)
        self.assertEqual(entry.mods["mods"][0]["version"], "3.2.1")
        self.assertEqual(entry.record.mod_count, 1)


class MismatchTests(RepositoryCase):
    def classification(self, saved, current):
        report = SF.classify_mismatch(saved.effective().to_snapshot(), current.effective().to_snapshot())
        return report, [item.code for item in report.findings]

    def test_identical_profiles_report_identical(self) -> None:
        profile = self.profile([("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")])
        report, codes = self.classification(profile, self.profile(
            [("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")]
        ))
        self.assertEqual(report.verdict, "identical")
        self.assertEqual(codes, [])
        self.assertTrue(report.can_load)

    def test_missing_mod_blocks_loading(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")]),
            self.profile([("base.alpha", "1.0.0", "a")]),
        )
        self.assertEqual(report.verdict, "incompatible")
        self.assertEqual(codes, ["missing-mod"])
        self.assertFalse(report.can_load)

    def test_extra_mod_is_only_a_warning(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.0.0", "a")]),
            self.profile([("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")]),
        )
        self.assertEqual(report.verdict, "compatible-with-warnings")
        self.assertEqual(codes, ["extra-mod"])
        self.assertTrue(report.can_load)

    def test_major_version_change_blocks_loading(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.4.0", "a")]),
            self.profile([("base.alpha", "2.0.0", "a")]),
        )
        self.assertEqual(report.verdict, "incompatible")
        self.assertEqual(codes, ["version-major-mismatch"])

    def test_minor_change_warns_and_patch_change_informs(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.4.0", "a")]),
            self.profile([("base.alpha", "1.5.0", "a")]),
        )
        self.assertEqual(report.verdict, "compatible-with-warnings")
        self.assertEqual(codes, ["version-minor-mismatch"])

        report, codes = self.classification(
            self.profile([("base.alpha", "1.4.0", "a")]),
            self.profile([("base.alpha", "1.4.1", "a")]),
        )
        self.assertEqual(report.verdict, "compatible")
        self.assertEqual(codes, ["version-patch-mismatch"])

    def test_same_version_hash_change_warns(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.0.0", "a")]),
            self.profile([("base.alpha", "1.0.0", "b")]),
        )
        self.assertEqual(report.verdict, "compatible-with-warnings")
        self.assertEqual(codes, ["hash-mismatch"])

    def test_load_order_change_warns(self) -> None:
        specs = [("base.alpha", "1.0.0", "a"), ("test.beta", "1.0.0", "b")]
        report, codes = self.classification(
            self.profile(specs, order=["base.alpha", "test.beta"]),
            self.profile(specs, order=["test.beta", "base.alpha"]),
        )
        self.assertEqual(report.verdict, "compatible-with-warnings")
        self.assertEqual(codes, ["load-order-mismatch"])

    def test_framework_api_change_blocks_loading(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.0.0", "a")]),
            self.profile([("base.alpha", "1.0.0", "a")], framework_api="g2saveframework/9.0"),
        )
        self.assertEqual(report.verdict, "incompatible")
        self.assertIn("framework-api-mismatch", codes)

    def test_game_version_change_warns(self) -> None:
        report, codes = self.classification(
            self.profile([("base.alpha", "1.0.0", "a")], game_version="1.0.5"),
            self.profile([("base.alpha", "1.0.0", "a")], game_version="1.1.0"),
        )
        self.assertEqual(codes, ["game-version-mismatch"])
        self.assertTrue(report.can_load)


class ConcurrencyTests(RepositoryCase):
    def test_second_writer_is_rejected(self) -> None:
        with self.repo.writer():
            with self.assertRaises(SF.ConcurrentWriterError):
                with self.repo.writer():
                    pass

    def test_stale_lock_is_recovered(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        stale = {
            "schema": SF.LOCK_SCHEMA,
            "token": "dead-writer",
            "pid": os.getpid(),
            "createdAt": self.now - 120.0,
        }
        self.repo.lock_path.write_text(SF.canonical_json(stale), encoding="utf-8")
        repo = SF.SaveRepository(self.root, clock=lambda: self.now, stale_lock_seconds=60)
        with repo.writer():
            pass
        self.assertFalse(repo.lock_path.exists())

    def test_corrupt_lock_fails_closed(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        self.repo.lock_path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SF.ConcurrentWriterError):
            with self.repo.writer():
                pass

    def test_revision_conflict_is_rejected(self) -> None:
        self.repo.save_manual(1, b"one")
        revision = self.repo.revision()
        with self.assertRaises(SF.ConcurrentWriterError):
            self.repo.save_manual(2, b"two", expected_revision=revision + 1)
        self.assertEqual([record.slot_id for record in self.repo.list_slots()], ["manual-001"])

    def test_writer_lock_is_released_after_a_failed_save(self) -> None:
        def hook(stage, path):
            raise RuntimeError("boom")

        self.repo.fault_hook = hook
        with self.assertRaises(RuntimeError):
            self.repo.save_manual(1, b"data")
        self.repo.fault_hook = None
        self.assertFalse(self.repo.lock_path.exists())
        self.repo.save_manual(1, b"data")
        self.assertEqual(self.repo.read_slot("manual-001").payload, b"data")


class NoHardSlotCeilingTests(RepositoryCase):
    def test_seven_digit_manual_slot_number(self):
        self.repo.save_manual(1_000_000, b'large-index')
        self.assertEqual(self.repo.read_slot('manual-1000000').payload, b'large-index')


if __name__ == "__main__":
    unittest.main()
