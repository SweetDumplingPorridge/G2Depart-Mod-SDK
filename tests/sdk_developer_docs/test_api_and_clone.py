"""Minimum API surface plus a real DataTable clone-row proof."""

from __future__ import annotations

import hashlib
import inspect
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from frameworks import weapon_framework  # noqa: E402
from frameworks.weapon_framework import AssetOperation  # noqa: E402
from sdk import platform_sdk  # noqa: E402
from sdk import weapon_extension_sdk as extension  # noqa: E402


def descriptor(**overrides):
    base = {
        "descriptorVersion": 1,
        "id": "sdk.test.descriptor",
        "name": "SDK Test",
        "version": "1.0.0",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": "a" * 64},
    }
    base.update(overrides)
    return base


class MinimumApiTests(unittest.TestCase):
    def test_platform_functions_exist(self) -> None:
        for name in (
            "load_descriptor_json",
            "load_descriptor_file",
            "validate_descriptor",
            "resolve_profile",
            "canonical_json",
            "verify_lock_fingerprint",
        ):
            self.assertTrue(callable(getattr(platform_sdk, name, None)), name)

    def test_extension_functions_exist(self) -> None:
        for name in (
            "OriginalAssets",
            "discover_mod_paths",
            "load_module",
            "probe_ui",
            "plan_ui",
            "merge_asset_operations",
            "build_extension_plan",
            "build_lock",
            "verify_lock",
            "write_plan_artifacts",
        ):
            self.assertTrue(callable(getattr(extension, name, None)), name)

    def test_build_extension_plan_signature(self) -> None:
        parameters = inspect.signature(extension.build_extension_plan).parameters
        for name in (
            "mod_paths",
            "original_dir",
            "profile",
            "allow_synthetic_descriptors",
            "allow_partial_modules",
            "allow_blocked_ui",
            "require_partial",
        ):
            self.assertIn(name, parameters)

    def test_dataclass_fields_match_documentation(self) -> None:
        self.assertEqual(
            list(weapon_framework.Weapon.__dataclass_fields__),
            ["id", "owner", "properties", "category", "tags"],
        )
        self.assertEqual(
            list(weapon_framework.Attachment.__dataclass_fields__),
            ["id", "owner", "slot", "supports", "excludes", "properties"],
        )
        self.assertEqual(
            list(weapon_framework.AssetOperation.__dataclass_fields__),
            [
                "mod", "asset", "op", "row", "field", "value", "source_sha256",
                "merge", "precondition", "origin", "status", "detail",
            ],
        )
        self.assertEqual(
            list(weapon_framework.UIExtension.__dataclass_fields__),
            [
                "mod", "kind", "registration_id", "weapon_id", "attachment_id",
                "display_cn", "display_en", "gun_type", "data_row", "select_row",
                "slot", "target_gun_type", "attach_row", "priority", "status", "detail",
            ],
        )

    def test_status_constants_exist(self) -> None:
        self.assertEqual(extension.STATUS_OFFLINE_PLAN, "OFFLINE_PLAN")
        self.assertEqual(extension.STATUS_COOKED_STATIC_PASS, "COOKED_STATIC_PASS")
        self.assertEqual(extension.STATUS_PUBLISHED_GAME_PASS, "PUBLISHED_GAME_PASS")
        self.assertEqual(extension.STATUS_BLOCKED, "BLOCKED")

    def test_descriptor_constraints(self) -> None:
        with self.assertRaises(platform_sdk.DescriptorError) as placeholder:
            platform_sdk.validate_descriptor(
                descriptor(artifact={"sha256": "0" * 64})
            )
        self.assertEqual(placeholder.exception.code, "ARTIFACT_HASH_PLACEHOLDER")

        with self.assertRaises(platform_sdk.PhysicalContainerError) as physical:
            platform_sdk.validate_descriptor(
                descriptor(formatVersion=1, files=[], payloads=[])
            )
        self.assertEqual(physical.exception.code, "PHYSICAL_CONTAINER_FIELD")

    def test_lock_verifies(self) -> None:
        plan = platform_sdk.resolve_profile([descriptor()])
        self.assertTrue(platform_sdk.verify_lock_fingerprint(plan.lock))
        tampered = dict(plan.lock)
        tampered["gameVersion"] = "9.9.9"
        with self.assertRaises(platform_sdk.LockError) as error:
            platform_sdk.verify_lock_fingerprint(tampered)
        self.assertEqual(error.exception.code, "LOCK_FINGERPRINT_MISMATCH")


class CloneRowProofTests(unittest.TestCase):
    def test_clone_row_copies_donor_and_overrides_only_declared_field(self) -> None:
        table = {
            "Exports": [{
                "ObjectName": "Table_gun_data",
                "Table": {"Data": [
                    {"Name": "6", "Value": [
                        {"Name": "gun_damage", "Value": 100.0},
                        {"Name": "gun_name", "Value": "Donor"},
                    ]},
                ]},
            }],
            "NameMap": [],
        }

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Table_gun_data.json"
            path.write_text(json.dumps(table), encoding="utf-8")
            baseline = hashlib.sha256(path.read_bytes()).hexdigest()

            provider = extension.OriginalAssets(tmp)
            merged = extension.merge_asset_operations(provider, [AssetOperation(
                mod="sdk.test.rowproof",
                asset="gun_data",
                op="clone-row",
                row="21",
                value={"from": "6", "overrides": {"gun_damage": 600.0}},
                source_sha256=baseline,
                merge="exclusive",
            )])

            self.assertEqual(len(merged), 1)
            rows = merged[0].json["Exports"][0]["Table"]["Data"]
            self.assertEqual([row["Name"] for row in rows], ["6", "21"])
            self.assertEqual(merged[0].original_rows, 1)
            self.assertEqual(merged[0].output_rows, 2)

            cloned = {prop["Name"]: prop["Value"] for prop in rows[1]["Value"]}
            self.assertEqual(cloned["gun_damage"], 600.0)
            self.assertEqual(cloned["gun_name"], "Donor")
            self.assertEqual(len(merged[0].output_sha256), 64)

    def test_stale_source_sha_is_refused(self) -> None:
        table = {
            "Exports": [{
                "ObjectName": "Table_gun_data",
                "Table": {"Data": [
                    {"Name": "6", "Value": [{"Name": "gun_damage", "Value": 100.0}]},
                ]},
            }],
            "NameMap": [],
        }

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Table_gun_data.json"
            path.write_text(json.dumps(table), encoding="utf-8")
            provider = extension.OriginalAssets(tmp)
            with self.assertRaises(extension.AssetBaselineError) as error:
                extension.merge_asset_operations(provider, [AssetOperation(
                    mod="sdk.test.rowproof",
                    asset="gun_data",
                    op="clone-row",
                    row="21",
                    value={"from": "6", "overrides": {}},
                    source_sha256="f" * 64,
                )])
            self.assertEqual(error.exception.code, "STALE_SOURCE_SHA")


if __name__ == "__main__":
    unittest.main()