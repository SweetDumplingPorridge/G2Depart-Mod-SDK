"""Offline platform SDK tests.

Every test is pure Python and touches only temporary files.  No game, Pak,
save, manager module or Unreal editor asset is read or written.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sdk import platform_sdk as sdk  # noqa: E402

SCHEMA_PATH = ROOT / "sdk" / "manifest.schema.json"


def artifact_for(mod_id: str, version: str = "1.0.0") -> str:
    return hashlib.sha256(f"{mod_id}@{version}".encode("utf-8")).hexdigest()


def make_desc(
    mod_id: str = "mod.alpha",
    version: str = "1.0.0",
    *,
    game_version: str = ">=1.0.52 <1.0.53",
    game_id: str = "g2depart",
    engine: str = "4.27",
    pak: str = "V11",
    deps: list[dict] | None = None,
    incompatibilities: list[dict] | None = None,
    load_after: list[str] | None = None,
    load_before: list[str] | None = None,
    registrations: list | None = None,
    patches: list[dict] | None = None,
    groups: list[str] | None = None,
    features: list[str] | None = None,
    artifact: str | None = None,
    extensions: dict | None = None,
    extra: dict | None = None,
) -> dict:
    data = {
        "descriptorVersion": 1,
        "id": mod_id,
        "name": mod_id,
        "version": version,
        "target": {
            "gameId": game_id,
            "gameVersion": game_version,
            "engineVersion": engine,
            "pakVersion": pak,
        },
        "artifact": {"sha256": artifact or artifact_for(mod_id, version)},
        "dependencies": list(deps or []),
        "incompatibilities": list(incompatibilities or []),
        "loadAfter": list(load_after or []),
        "loadBefore": list(load_before or []),
        "registrations": list(registrations or []),
        "patches": list(patches or []),
        "exclusiveGroups": list(groups or []),
        "requiredFeatures": list(features or []),
    }
    if extensions is not None:
        data["extensions"] = extensions
    if extra:
        data.update(extra)
    return data


def dep(mod_id: str, constraint: str = ">=1.0.0", kind: str = "required") -> dict:
    return {"id": mod_id, "version": constraint, "kind": kind}


def patch(target: str, op: str, value, behavior: str | None = None) -> dict:
    data = {"target": target, "op": op, "value": value}
    if behavior is not None:
        data["behavior"] = behavior
    return data


def resolve(descriptors, **profile_kwargs):
    profile_kwargs.setdefault("profile_id", "default")
    return sdk.resolve_profile(descriptors, sdk.Profile(**profile_kwargs))


class SemVerTests(unittest.TestCase):
    def test_semver_precedence_order(self):
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
        ]
        parsed = [sdk.SemVer.parse(text) for text in ordered]
        self.assertEqual(sorted(reversed(parsed)), parsed)

    def test_build_metadata_is_ignored_for_precedence(self):
        left = sdk.SemVer.parse("1.2.3+build.1")
        right = sdk.SemVer.parse("1.2.3+build.2")
        self.assertEqual(left, right)
        self.assertEqual(sdk.compare_versions(left, right), 0)

    def test_invalid_semver_rejected(self):
        for text in ("1.0", "01.0.0", "1.0.0-", "1.0.0+", "v1.0.0", "1.0.0 ", "1.0.0-01", "1.0.0.0"):
            with self.subTest(text=text):
                with self.assertRaises(sdk.SemVerError):
                    sdk.SemVer.parse(text)


class VersionRangeTests(unittest.TestCase):
    def test_star_matches_stable_but_not_prerelease(self):
        any_range = sdk.VersionRange.parse("*")
        self.assertTrue(any_range.matches(sdk.SemVer.parse("9.9.9")))
        self.assertFalse(any_range.matches(sdk.SemVer.parse("1.0.0-rc.1")))

    def test_and_range_satisfied_and_unsatisfied(self):
        version_range = sdk.VersionRange.parse(">=1.2.0 <2.0.0")
        self.assertTrue(version_range.matches(sdk.SemVer.parse("1.9.9")))
        self.assertFalse(version_range.matches(sdk.SemVer.parse("2.0.0")))
        self.assertFalse(version_range.matches(sdk.SemVer.parse("1.1.9")))

    def test_exact_and_strict_comparators(self):
        self.assertTrue(sdk.VersionRange.parse("==1.2.3").matches(sdk.SemVer.parse("1.2.3+local")))
        self.assertTrue(sdk.VersionRange.parse(">1.2.3").matches(sdk.SemVer.parse("1.2.4")))
        self.assertFalse(sdk.VersionRange.parse("<=1.2.3").matches(sdk.SemVer.parse("1.2.4")))

    def test_unsupported_range_syntax_rejected(self):
        for text in ("^1.2.3", "~1.2.3", "1.2.3", ">=1.0.0 || <2.0.0", ">=1.0.0, <2.0.0", ""):
            with self.subTest(text=text):
                with self.assertRaises(sdk.RangeError):
                    sdk.VersionRange.parse(text)

    def test_prerelease_needs_explicit_same_core_comparator(self):
        explicit = sdk.VersionRange.parse(">=1.0.0-alpha <1.0.0")
        self.assertTrue(explicit.matches(sdk.SemVer.parse("1.0.0-beta")))
        implicit = sdk.VersionRange.parse(">=1.0.0 <2.0.0")
        self.assertFalse(implicit.matches(sdk.SemVer.parse("1.5.0-beta")))

    def test_range_canonicalisation_is_order_independent(self):
        left = sdk.VersionRange.parse("<2.0.0 >=1.0.0")
        right = sdk.VersionRange.parse(">=1.0.0 <2.0.0")
        self.assertEqual(left.canonical(), right.canonical())


class DescriptorTests(unittest.TestCase):
    def test_full_descriptor_valid_and_hashable(self):
        raw = make_desc(
            registrations=[
                "weapon.camera",
                {"id": "ui.panel", "kind": "panel", "detail": {"slot": 1}},
            ],
            patches=[patch("row.8.damage", "set", 4500)],
            extensions={"vendor": {"note": "kept but ignored"}},
        )
        desc = sdk.validate_descriptor(raw)
        self.assertEqual(desc.id, "mod.alpha")
        self.assertEqual(desc.version_text, "1.0.0")
        self.assertEqual(len(desc.registrations), 2)
        self.assertEqual(len(hashlib.sha256(desc.descriptor_sha256().encode()).hexdigest()), 64)

    def test_mod_id_validation(self):
        for bad in ("Mod.Alpha", "ab", "-bad", "bad space", "x" * 129, ""):
            with self.subTest(bad=bad):
                with self.assertRaises(sdk.DescriptorError):
                    sdk.validate_mod_id(bad)
        self.assertEqual(sdk.validate_mod_id("publisher.mod-name_1"), "publisher.mod-name_1")

    def test_physical_container_fields_are_rejected(self):
        for field, value in (
            ("files", []),
            ("payloads", []),
            ("payload", "payload/x.pak"),
            ("formatVersion", 1),
            ("installScript", "install.bat"),
            ("pakPath", "x.pak"),
            ("zipEntries", 10),
        ):
            with self.subTest(field=field):
                raw = make_desc(extra={field: value})
                with self.assertRaises(sdk.PhysicalContainerError) as caught:
                    sdk.validate_descriptor(raw)
                self.assertIn(field, caught.exception.details["fields"])
                self.assertEqual(caught.exception.details["offlineField"], "artifact.sha256")

    def test_unknown_top_level_field_rejected(self):
        with self.assertRaises(sdk.DescriptorError) as caught:
            sdk.validate_descriptor(make_desc(extra={"magic": True}))
        self.assertIn("magic", caught.exception.details["unknown"])

    def test_missing_required_fields_are_named(self):
        raw = make_desc()
        del raw["target"]
        with self.assertRaises(sdk.DescriptorError) as caught:
            sdk.validate_descriptor(raw)
        self.assertEqual(caught.exception.code, "DESCRIPTOR_MISSING_FIELD")
        self.assertIn("target", caught.exception.details["missing"])

    def test_artifact_hash_must_be_lowercase_full_and_non_placeholder(self):
        for bad in ("A" * 64, "a" * 63, "g" * 64, "0" * 64):
            with self.subTest(bad=bad[:8]):
                raw = make_desc(artifact=bad)
                with self.assertRaises(sdk.DescriptorError):
                    sdk.validate_descriptor(raw)

    def test_artifact_size_must_be_non_negative_integer(self):
        for bad in (-1, 1.5, True, "12"):
            with self.subTest(bad=bad):
                raw = make_desc()
                raw["artifact"]["size"] = bad
                with self.assertRaises(sdk.DescriptorError):
                    sdk.validate_descriptor(raw)

    def test_unsupported_required_feature_rejected(self):
        with self.assertRaises(sdk.DescriptorError) as caught:
            sdk.validate_descriptor(make_desc(features=["patches", "time-travel"]))
        self.assertEqual(caught.exception.code, "UNSUPPORTED_FEATURE")
        self.assertIn("time-travel", caught.exception.details["unsupported"])

    def test_duplicate_json_key_rejected(self):
        text = (
            '{"descriptorVersion":1,"descriptorVersion":1,"id":"mod.alpha","name":"x",'
            '"version":"1.0.0","target":{"gameId":"g2depart","gameVersion":"*",'
            '"engineVersion":"4.27","pakVersion":"V11"},"artifact":{"sha256":"'
            + "a" * 64
            + '"}}'
        )
        with self.assertRaises(sdk.DescriptorError) as caught:
            sdk.load_descriptor_json(text)
        self.assertEqual(caught.exception.code, "DESCRIPTOR_DUPLICATE_KEY")

    def test_utf8_is_strict(self):
        with self.assertRaises(sdk.DescriptorError):
            sdk.load_descriptor_json(b"\xff\xfe\x00")
        with self.assertRaises(sdk.DescriptorError):
            sdk.load_descriptor_json("\ufeff{}")

    def test_non_finite_json_constant_rejected(self):
        with self.assertRaises(sdk.DescriptorError):
            sdk.load_descriptor_json('{"descriptorVersion": NaN}')

    def test_dependency_and_order_self_references_rejected(self):
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(deps=[dep("mod.alpha")]))
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(load_after=["mod.alpha"]))
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(load_after=["mod.beta"], load_before=["mod.beta"]))

    def test_duplicate_dependency_rejected(self):
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(deps=[dep("mod.beta"), dep("mod.beta")]))

    def test_duplicate_registration_casefold_rejected(self):
        with self.assertRaises(sdk.DescriptorError) as caught:
            sdk.validate_descriptor(make_desc(registrations=["Weapon.Camera", "weapon.camera"]))
        self.assertEqual(caught.exception.code, "DESCRIPTOR_DUPLICATE_REGISTRATION")

    def test_patch_validation(self):
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(patches=[patch("x", "divide", 2)]))
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(patches=[patch("x", "add", True)]))
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(patches=[patch("x", "add", 1, "absolute-set")]))
        nan_patch = patch("x", "set", float("nan"))
        with self.assertRaises(sdk.DescriptorError):
            sdk.validate_descriptor(make_desc(patches=[nan_patch]))

    def test_descriptor_hash_ignores_list_ordering(self):
        one = make_desc(deps=[dep("mod.beta"), dep("mod.gamma")], registrations=["b", "a"])
        two = make_desc(deps=[dep("mod.gamma"), dep("mod.beta")], registrations=["a", "b"])
        self.assertEqual(
            sdk.validate_descriptor(one).descriptor_sha256(),
            sdk.validate_descriptor(two).descriptor_sha256(),
        )

    def test_descriptor_file_loader_uses_utf8_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "descriptor.json"
            path.write_text(json.dumps(make_desc()), encoding="utf-8")
            desc = sdk.load_descriptor_file(path)
            self.assertEqual(desc.id, "mod.alpha")


class DependencyResolutionTests(unittest.TestCase):
    def test_single_descriptor_mapping_is_accepted(self):
        plan = resolve(make_desc("mod.solo"))
        self.assertEqual(plan.order, ("mod.solo",))

    def test_required_dependency_is_ordered_before_dependent(self):
        plan = resolve(
            [
                make_desc("mod.app", deps=[dep("mod.lib", ">=1.2.0 <2.0.0")]),
                make_desc("mod.lib", "1.5.0"),
            ]
        )
        self.assertEqual(plan.order, ("mod.lib", "mod.app"))
        self.assertEqual(plan.selected_ids, ("mod.lib", "mod.app"))
        self.assertIn(("mod.lib", "mod.app"), plan.edges)

    def test_missing_required_dependency_lists_all_downstream_mods(self):
        with self.assertRaises(sdk.DependencyResolutionError) as caught:
            resolve(
                [
                    make_desc("mod.app", deps=[dep("mod.missing")]),
                    make_desc("mod.qt", deps=[dep("mod.app")]),
                ]
            )
        details = caught.exception.details
        self.assertEqual([problem["code"] for problem in details["problems"]], ["DEPENDENCY_MISSING"])
        self.assertEqual(details["affected"], ["mod.app", "mod.qt"])

    def test_required_version_mismatch_is_blocking(self):
        with self.assertRaises(sdk.DependencyResolutionError) as caught:
            resolve(
                [
                    make_desc("mod.app", deps=[dep("mod.lib", ">=2.0.0")]),
                    make_desc("mod.lib", "1.5.0"),
                ]
            )
        problem = caught.exception.details["problems"][0]
        self.assertEqual(problem["code"], "VERSION_UNSATISFIED")
        self.assertEqual(problem["actualVersion"], "1.5.0")

    def test_optional_dependency_absent_only_warns(self):
        plan = resolve([make_desc("mod.app", deps=[dep("mod.optional", kind="optional")])])
        codes = [warning["code"] for warning in plan.warnings]
        self.assertIn("OPTIONAL_DEPENDENCY_ABSENT", codes)
        self.assertFalse(plan.requires_acknowledgement)

    def test_optional_dependency_present_but_unsatisfied_requires_acknowledgement(self):
        descriptors = [
            make_desc("mod.app", deps=[dep("mod.lib", ">=2.0.0", "optional")]),
            make_desc("mod.lib", "1.0.0"),
        ]
        plan = resolve(descriptors)
        self.assertTrue(plan.requires_acknowledgement)
        warning = next(w for w in plan.warnings if w["code"] == "OPTIONAL_DEPENDENCY_UNSATISFIED")
        self.assertFalse(warning["acknowledged"])
        self.assertTrue(plan.lock["requiresAcknowledgement"])

        acknowledged = resolve(descriptors, acknowledge_optional=True)
        self.assertFalse(acknowledged.requires_acknowledgement)
        warning = next(w for w in acknowledged.warnings if w["code"] == "OPTIONAL_DEPENDENCY_UNSATISFIED")
        self.assertTrue(warning["acknowledged"])

    def test_target_game_version_and_engine_are_checked(self):
        bad_version = make_desc(game_version=">=1.0.53 <1.0.54")
        with self.assertRaises(sdk.TargetError) as caught:
            resolve([bad_version])
        self.assertIn("TARGET_GAME_VERSION_UNSATISFIED", [p["code"] for p in caught.exception.details["problems"]])

        bad_engine = make_desc(engine="4.26")
        with self.assertRaises(sdk.TargetError) as caught:
            resolve([bad_engine])
        self.assertIn("TARGET_ENGINE_UNSUPPORTED", [p["code"] for p in caught.exception.details["problems"]])

    def test_descriptor_game_id_mismatch_is_blocked(self):
        with self.assertRaises(sdk.TargetError):
            resolve([make_desc(game_id="another.game")])

    def test_profile_game_id_must_be_supported(self):
        with self.assertRaises(sdk.TargetError):
            resolve([make_desc()], game_id="another.game")

    def test_incompatibility_is_a_hard_conflict(self):
        with self.assertRaises(sdk.IncompatibilityError) as caught:
            resolve(
                [
                    make_desc(
                        "mod.app",
                        incompatibilities=[{"id": "mod.rival", "version": "*", "reason": "same hook"}],
                    ),
                    make_desc("mod.rival"),
                ]
            )
        conflicts = caught.exception.details["conflicts"]
        self.assertEqual(conflicts[0]["mods"], ["mod.app", "mod.rival"])
        self.assertEqual(conflicts[0]["reason"], "same hook")


class TopologyTests(unittest.TestCase):
    def test_default_order_is_deterministic_across_input_order(self):
        descriptors_one = [make_desc("mod.c"), make_desc("mod.a"), make_desc("mod.b")]
        descriptors_two = [make_desc("mod.b"), make_desc("mod.c"), make_desc("mod.a")]
        first = resolve(descriptors_one)
        second = resolve(descriptors_two)
        self.assertEqual(first.order, ("mod.a", "mod.b", "mod.c"))
        self.assertEqual(first.order, second.order)
        self.assertEqual(sdk.canonical_json(first.lock), sdk.canonical_json(second.lock))

    def test_load_after_and_load_before_edges(self):
        plan = resolve(
            [
                make_desc("mod.a", load_after=["mod.b"], load_before=["mod.c"]),
                make_desc("mod.b"),
                make_desc("mod.c"),
            ]
        )
        self.assertEqual(plan.order, ("mod.b", "mod.a", "mod.c"))
        self.assertIn(("mod.b", "mod.a"), plan.edges)
        self.assertIn(("mod.a", "mod.c"), plan.edges)

    def test_preferred_order_breaks_ties(self):
        plan = resolve(
            [make_desc("mod.a"), make_desc("mod.b"), make_desc("mod.c")],
            preferred_order=("mod.c", "mod.a"),
        )
        self.assertEqual(plan.order, ("mod.c", "mod.a", "mod.b"))

    def test_unknown_preferred_id_warns(self):
        plan = resolve([make_desc("mod.a")], preferred_order=("mod.unknown",))
        self.assertIn("ORDER_PREFERENCE_UNKNOWN", [w["code"] for w in plan.warnings])

    def test_cycle_detection_reports_concrete_edges(self):
        with self.assertRaises(sdk.CycleError) as caught:
            resolve(
                [
                    make_desc("mod.a", load_after=["mod.b"]),
                    make_desc("mod.b", load_after=["mod.a"]),
                ]
            )
        details = caught.exception.details
        self.assertTrue(details["cycle"])
        self.assertEqual(details["cycle"][0], details["cycle"][-1])
        self.assertGreaterEqual(len(details["edges"]), 2)

    def test_dependency_cycle_detected(self):
        with self.assertRaises(sdk.CycleError):
            resolve(
                [
                    make_desc("mod.a", deps=[dep("mod.b")]),
                    make_desc("mod.b", deps=[dep("mod.a")]),
                ]
            )

    def test_duplicate_active_mod_id_rejected(self):
        with self.assertRaises(sdk.DescriptorError) as caught:
            resolve([make_desc("mod.a", "1.0.0"), make_desc("mod.a", "2.0.0")])
        self.assertEqual(caught.exception.code, "DUPLICATE_ACTIVE_ID")


class ExclusiveGroupTests(unittest.TestCase):
    def test_explicit_winner_excludes_loser_entirely(self):
        plan = resolve(
            [
                make_desc(
                    "mod.camera-a",
                    registrations=["camera.owner"],
                    patches=[patch("camera.row", "set", "A")],
                    groups=["camera"],
                ),
                make_desc(
                    "mod.camera-b",
                    registrations=["camera.owner"],
                    patches=[patch("camera.row", "set", "B")],
                    groups=["camera"],
                    deps=[dep("mod.missing")],
                ),
            ],
            exclusive_groups=(sdk.ExclusiveGroupRule("camera", "mod.camera-a", "explicit A/B choice"),),
        )
        self.assertEqual(plan.order, ("mod.camera-a",))
        self.assertEqual([item["id"] for item in plan.registrations], ["camera.owner"])
        self.assertEqual(plan.registrations[0]["provenance"]["modId"], "mod.camera-a")
        self.assertEqual([c["modId"] for c in plan.patches[0]["contributors"]], ["mod.camera-a"])
        decision = plan.exclusive_decisions[0]
        self.assertEqual(decision["winner"], "mod.camera-a")
        self.assertEqual(decision["excluded"], ["mod.camera-b"])
        self.assertEqual(decision["excludedProvenance"][0]["modId"], "mod.camera-b")
        self.assertEqual(
            decision["excludedProvenance"][0]["artifactSha256"],
            artifact_for("mod.camera-b"),
        )

    def test_profile_level_members_can_define_the_ab_group(self):
        plan = resolve(
            [
                make_desc("mod.a", registrations=["shared.id"], patches=[patch("x", "set", 1)]),
                make_desc("mod.b", registrations=["shared.id"], patches=[patch("x", "set", 2)]),
            ],
            exclusive_groups=(
                sdk.ExclusiveGroupRule(
                    "camera", "mod.a", "profile-declared A/B", members=("mod.a", "mod.b")
                ),
            ),
        )
        self.assertEqual(plan.order, ("mod.a",))
        self.assertEqual(plan.exclusive_decisions[0]["excluded"], ["mod.b"])

    def test_explicit_members_must_include_the_winner(self):
        with self.assertRaises(sdk.DescriptorError):
            resolve(
                [make_desc("mod.a")],
                exclusive_groups=(
                    sdk.ExclusiveGroupRule("camera", "mod.a", members=("mod.b",)),
                ),
            )

    def test_multiple_group_members_require_explicit_winner(self):
        with self.assertRaises(sdk.ExclusiveGroupError) as caught:
            resolve([make_desc("mod.a", groups=["g"]), make_desc("mod.b", groups=["g"])])
        self.assertEqual(caught.exception.details["code"], "EXCLUSIVE_WINNER_REQUIRED")

    def test_winner_must_be_a_group_member(self):
        with self.assertRaises(sdk.ExclusiveGroupError) as caught:
            resolve(
                [make_desc("mod.a", groups=["g"]), make_desc("mod.b", groups=["g"]), make_desc("mod.c")],
                exclusive_groups=(sdk.ExclusiveGroupRule("g", "mod.c"),),
            )
        self.assertEqual(caught.exception.details["code"], "EXCLUSIVE_WINNER_NOT_MEMBER")

    def test_kept_mod_cannot_require_excluded_loser(self):
        with self.assertRaises(sdk.DependencyResolutionError) as caught:
            resolve(
                [
                    make_desc("mod.a", groups=["g"]),
                    make_desc("mod.b", groups=["g"]),
                    make_desc("mod.consumer", deps=[dep("mod.b")]),
                ],
                exclusive_groups=(sdk.ExclusiveGroupRule("g", "mod.a"),),
            )
        problem = caught.exception.details["problems"][0]
        self.assertEqual(problem["code"], "DEPENDENCY_EXCLUDED_BY_GROUP")
        self.assertEqual(caught.exception.details["affected"], ["mod.consumer"])

    def test_winner_excluded_by_another_group_is_an_error(self):
        with self.assertRaises(sdk.ExclusiveGroupError) as caught:
            resolve(
                [
                    make_desc("mod.a", groups=["g1", "g2"]),
                    make_desc("mod.b", groups=["g1"]),
                    make_desc("mod.c", groups=["g2"]),
                ],
                exclusive_groups=(
                    sdk.ExclusiveGroupRule("g1", "mod.a"),
                    sdk.ExclusiveGroupRule("g2", "mod.c"),
                ),
            )
        self.assertEqual(caught.exception.details["code"], "EXCLUSIVE_WINNER_EXCLUDED")

    def test_rule_for_absent_group_warns_but_does_not_block(self):
        plan = resolve(
            [make_desc("mod.a")],
            exclusive_groups=(sdk.ExclusiveGroupRule("ghost", "mod.a"),),
        )
        self.assertEqual(plan.order, ("mod.a",))
        self.assertIn("EXCLUSIVE_GROUP_ABSENT", [w["code"] for w in plan.warnings])


class RegistrationTests(unittest.TestCase):
    def test_registration_provenance_is_recorded_and_sorted(self):
        plan = resolve(
            [
                make_desc("mod.zeta", registrations=["ui.z"]),
                make_desc("mod.alpha", registrations=[{"id": "ui.a", "kind": "panel", "detail": {"x": 1}}]),
            ]
        )
        self.assertEqual([item["id"] for item in plan.registrations], ["ui.a", "ui.z"])
        for item in plan.registrations:
            provenance = item["provenance"]
            self.assertIn(provenance["modId"], {"mod.alpha", "mod.zeta"})
            self.assertEqual(len(provenance["artifactSha256"]), 64)
            self.assertEqual(len(provenance["descriptorSha256"]), 64)

    def test_duplicate_registration_across_mods_conflicts_case_insensitively(self):
        with self.assertRaises(sdk.RegistrationConflictError) as caught:
            resolve(
                [
                    make_desc("mod.alpha", registrations=["weapon.Camera"]),
                    make_desc("mod.beta", registrations=["weapon.camera"]),
                ]
            )
        conflict = caught.exception.details["conflicts"][0]
        self.assertEqual([owner["modId"] for owner in conflict["owners"]], ["mod.alpha", "mod.beta"])


class PatchResolutionTests(unittest.TestCase):
    def test_conflicting_absolute_sets_block(self):
        with self.assertRaises(sdk.PatchConflictError) as caught:
            resolve(
                [
                    make_desc("mod.a", patches=[patch("row.8.damage", "set", 4500)]),
                    make_desc("mod.b", patches=[patch("row.8.damage", "set", 5000)]),
                ]
            )
        conflict = caught.exception.details["conflicts"][0]
        self.assertEqual(conflict["code"], "PATCH_SET_DIVERGENCE")

    def test_identical_sets_are_deduplicated(self):
        plan = resolve(
            [
                make_desc("mod.a", patches=[patch("row.1.auto", "set", True)]),
                make_desc("mod.b", patches=[patch("row.1.auto", "set", True)]),
            ]
        )
        self.assertEqual(plan.patches[0]["value"], True)
        self.assertEqual(len(plan.patches[0]["contributors"]), 2)
        self.assertEqual(plan.patches[0]["behavior"], "absolute-set")

    def test_additive_patches_are_commutative(self):
        one = resolve(
            [
                make_desc("mod.a", patches=[patch("stat", "add", 2)]),
                make_desc("mod.b", patches=[patch("stat", "add", 3.5)]),
            ],
            patch_base_values={"stat": 10},
        )
        two = resolve(
            [
                make_desc("mod.b", patches=[patch("stat", "add", 3.5)]),
                make_desc("mod.a", patches=[patch("stat", "add", 2)]),
            ],
            patch_base_values={"stat": 10},
        )
        self.assertAlmostEqual(one.patches[0]["value"], 15.5)
        self.assertAlmostEqual(two.patches[0]["value"], 15.5)
        self.assertEqual(one.patches[0]["behavior"], "cumulative-add")
        self.assertTrue(one.patches[0]["behaviorDescriptor"]["commutative"])

    def test_multiplicative_patches(self):
        plan = resolve(
            [
                make_desc("mod.a", patches=[patch("stat", "multiply", 2)]),
                make_desc("mod.b", patches=[patch("stat", "multiply", 3)]),
            ],
            patch_base_values={"stat": 10},
        )
        self.assertEqual(plan.patches[0]["value"], 60)
        self.assertEqual(plan.patches[0]["behavior"], "cumulative-multiply")

    def test_add_then_multiply_is_a_fixed_order(self):
        plan = resolve(
            [
                make_desc("mod.a", patches=[patch("stat", "add", 2)]),
                make_desc("mod.b", patches=[patch("stat", "multiply", 3)]),
            ],
            patch_base_values={"stat": 10},
        )
        self.assertEqual(plan.patches[0]["value"], 36)
        self.assertEqual(plan.patches[0]["behavior"], "ordered-relative")

    def test_set_cannot_mix_with_relative_patches(self):
        with self.assertRaises(sdk.PatchConflictError) as caught:
            resolve(
                [
                    make_desc("mod.a", patches=[patch("stat", "set", 10)]),
                    make_desc("mod.b", patches=[patch("stat", "add", 1)]),
                ]
            )
        self.assertEqual(caught.exception.details["conflicts"][0]["code"], "PATCH_ABSOLUTE_RELATIVE_MIX")

    def test_replace_is_exclusive_unless_identical(self):
        with self.assertRaises(sdk.PatchConflictError) as caught:
            resolve(
                [
                    make_desc("mod.a", patches=[patch("struct", "replace", {"x": 1})]),
                    make_desc("mod.b", patches=[patch("struct", "replace", {"x": 2})]),
                ]
            )
        self.assertEqual(caught.exception.details["conflicts"][0]["code"], "PATCH_REPLACE_EXCLUSIVE")

        plan = resolve(
            [
                make_desc("mod.a", patches=[patch("struct", "replace", {"x": 1})]),
                make_desc("mod.b", patches=[patch("struct", "replace", {"x": 1})]),
            ]
        )
        self.assertEqual(plan.patches[0]["value"], {"x": 1})
        self.assertEqual(plan.patches[0]["behavior"], "structural-replace")

    def test_relative_patch_without_base_stays_unresolved(self):
        plan = resolve([make_desc("mod.a", patches=[patch("stat", "add", 2)])])
        self.assertFalse(plan.patches[0]["resolved"])
        self.assertIsNone(plan.patches[0]["value"])

    def test_non_finite_patch_result_is_rejected(self):
        with self.assertRaises(sdk.PatchConflictError) as caught:
            resolve(
                [make_desc("mod.a", patches=[patch("stat", "multiply", 1e308)])],
                patch_base_values={"stat": 1e308},
            )
        self.assertEqual(caught.exception.details["conflicts"][0]["code"], "PATCH_RESULT_NON_FINITE")


class LockTests(unittest.TestCase):
    def _plan(self):
        return resolve(
            [
                make_desc(
                    "mod.a",
                    version="1.2.3",
                    registrations=["ui.a"],
                    patches=[patch("stat", "add", 1)],
                ),
                make_desc("mod.b", version="0.9.0", registrations=["ui.b"]),
            ],
            preferred_order=("mod.b",),
            patch_base_values={"stat": 5},
        )

    def test_lock_contains_required_provenance(self):
        plan = self._plan()
        lock = plan.lock
        self.assertEqual(lock["lockVersion"], 1)
        self.assertEqual(lock["profileId"], "default")
        self.assertEqual(lock["resolvedOrder"], ["mod.b", "mod.a"])
        self.assertEqual([item["id"] for item in lock["selected"]], ["mod.b", "mod.a"])
        self.assertEqual(lock["selected"][1]["artifactSha256"], artifact_for("mod.a", "1.2.3"))
        self.assertTrue(all(len(item["descriptorSha256"]) == 64 for item in lock["selected"]))
        self.assertEqual(lock["registrations"][0]["provenance"]["modId"], "mod.a")
        self.assertEqual(lock["patchBaseValues"], {"stat": 5})
        self.assertEqual(plan.fingerprint, lock["fingerprint"])
        self.assertTrue(sdk.verify_lock_fingerprint(lock))

    def test_fingerprint_is_deterministic_across_input_order(self):
        first = self._plan()
        second = resolve(
            [
                make_desc("mod.b", version="0.9.0", registrations=["ui.b"]),
                make_desc(
                    "mod.a",
                    version="1.2.3",
                    registrations=["ui.a"],
                    patches=[patch("stat", "add", 1)],
                ),
            ],
            preferred_order=("mod.b",),
            patch_base_values={"stat": 5},
        )
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(sdk.canonical_json(first.lock), sdk.canonical_json(second.lock))

    def test_fingerprint_changes_with_artifact_hash(self):
        base = [make_desc("mod.a")]
        changed = [make_desc("mod.a", artifact="b" * 64)]
        self.assertNotEqual(resolve(base).fingerprint, resolve(changed).fingerprint)

    def test_tampered_lock_is_detected(self):
        lock = dict(self._plan().lock)
        lock["resolvedOrder"] = list(reversed(lock["resolvedOrder"]))
        with self.assertRaises(sdk.LockError) as caught:
            sdk.verify_lock_fingerprint(lock)
        self.assertEqual(caught.exception.code, "LOCK_FINGERPRINT_MISMATCH")

    def test_canonical_json_is_key_order_independent_and_rejects_nan(self):
        self.assertEqual(
            sdk.canonical_json({"b": 2, "a": {"d": 4, "c": 3}}),
            sdk.canonical_json({"a": {"c": 3, "d": 4}, "b": 2}),
        )
        with self.assertRaises(sdk.DescriptorError):
            sdk.canonical_json({"x": float("nan")})


class SchemaAndSeparationTests(unittest.TestCase):
    def test_schema_matches_code_fields_and_excludes_physical_fields(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(set(schema["properties"]), set(sdk.DESCRIPTOR_FIELDS))
        self.assertNotIn("files", schema["properties"])
        self.assertNotIn("payloads", schema["properties"])
        self.assertNotIn("formatVersion", schema["properties"])
        self.assertEqual(
            schema["definitions"]["artifact"]["properties"]["sha256"]["pattern"],
            "^[0-9a-f]{64}$",
        )

    def test_schema_version_and_target_are_offline_v1(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["descriptorVersion"]["const"], 1)
        self.assertEqual(schema["definitions"]["target"]["properties"]["engineVersion"]["const"], "4.27")
        self.assertEqual(schema["definitions"]["target"]["properties"]["pakVersion"]["const"], "V11")

    def test_sdk_is_offline_by_surface(self):
        self.assertFalse(hasattr(sdk, "open_g2mod"))
        self.assertFalse(hasattr(sdk, "mount_pak"))
        self.assertIs(sdk.PhysicalContainerError, getattr(sdk, "PhysicalContainerError"))
        self.assertEqual(sdk.SUPPORTED_ENGINE_VERSION, "4.27")
        self.assertEqual(sdk.SUPPORTED_PAK_VERSION, "V11")


if __name__ == "__main__":
    unittest.main(verbosity=2)
