"""The registry-only example must load as documented, without touching assets."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from frameworks.weapon_framework import WeaponRegistry  # noqa: E402
from sdk.platform_sdk import validate_descriptor  # noqa: E402
from sdk.weapon_extension_sdk import (  # noqa: E402
    OriginalAssets,
    discover_mod_paths,
    load_module,
)

EXAMPLE = ROOT / "examples" / "sdk_developers" / "simple_weapon" / "mod.py"
ORIGINAL = ROOT / "research" / "PTRD" / "json"


def load_example_module():
    spec = importlib.util.spec_from_file_location("sdk_demo_simple_weapon", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ExampleRegistryProofTests(unittest.TestCase):
    def test_example_is_discoverable(self) -> None:
        found = discover_mod_paths([EXAMPLE.parent])
        self.assertIn(EXAMPLE.resolve(), [path.resolve() for path in found])

    def test_descriptor_is_valid_and_matches_mod_id(self) -> None:
        module = load_example_module()
        descriptor = validate_descriptor(module.descriptor())
        self.assertEqual(descriptor.mod_id, module.MOD_ID)
        self.assertEqual(descriptor.version.text, "0.1.0")
        self.assertEqual(len(descriptor.artifact_sha256), 64)

    def test_registry_contains_identity_and_ui_intent(self) -> None:
        module = load_example_module()
        registry = WeaponRegistry()
        module.register(registry)

        self.assertEqual(sorted(registry.weapons), [module.MOD_ID + ".weapon"])
        self.assertEqual(len(registry.ui_extensions), 1)
        entry = registry.ui_extensions[0]
        self.assertEqual(entry.kind, "weapon")
        self.assertIsNone(entry.gun_type)
        self.assertIsNone(entry.data_row)
        self.assertIsNone(entry.select_row)
        self.assertEqual(registry.asset_operations, [])
        self.assertEqual(registry.origins, {})  # the loader registers Origin, not the module

    def test_registry_plan_is_deterministic_and_not_runtime(self) -> None:
        module = load_example_module()
        first_registry = WeaponRegistry()
        module.register(first_registry)
        second_registry = WeaponRegistry()
        module.register(second_registry)

        first = first_registry.plan(enabled={module.MOD_ID})
        second = second_registry.plan(enabled={module.MOD_ID})

        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertEqual(len(first["fingerprint"]), 64)
        self.assertFalse(first["runtimeRegistrationAvailable"])
        self.assertEqual(first["runtimeRegistrationAvailable"], False)
        self.assertIn(module.MOD_ID, first["activeMods"])

    @unittest.skipUnless(ORIGINAL.is_dir(), "requires locally decoded stock assets")
    def test_loader_reports_partial_exactly_as_documented(self) -> None:
        provider = OriginalAssets(ORIGINAL)
        load = load_module(EXAMPLE, provider, allow_synthetic_descriptor=False)
        self.assertEqual(load.status, "PARTIAL")
        self.assertEqual(load.descriptor_source, "module")
        self.assertIsNone(load.error)
        self.assertIsNone(load.error_code)
        self.assertEqual(len(load.ui_extensions), 1)
        self.assertEqual(load.operation_blockers, [])


if __name__ == "__main__":
    unittest.main()
