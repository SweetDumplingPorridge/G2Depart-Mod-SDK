"""Offline tests for the character and talent frameworks.

Every test here is pure Python: nothing launches the game, opens the editor,
reads a Pak or writes a save.  Run with ``python -m pytest
tests/platform/test_character_talent.py -v``.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from frameworks.character_framework import (  # noqa: E402
    ASSET_KINDS,
    DEFAULT_NAMESPACE,
    INVERTED,
    VANILLA,
    CharacterCatalog,
    CharacterEntry,
    CharacterID,
    DuplicateCharacterID,
    InvalidCharacterID,
    InvalidDescriptor,
    MaterialInversionDescriptor,
    ReferenceDescriptor,
    UnknownCharacterID,
    build_default_roster,
    invert_rgb,
)
from frameworks.talent_framework import (  # noqa: E402
    ALL,
    ANY,
    EXCLUSIVE,
    DuplicateTalent,
    InvalidTalentDefinition,
    InvalidTalentID,
    TalentCycleError,
    TalentID,
    TalentLockedError,
    TalentNode,
    TalentRegistry,
    TalentSerializationError,
    TalentState,
    TalentTree,
    UnknownTalent,
)

CNS = "g2.test"
TNS = "g2.test"


def cid(moniker: str, variant: str = VANILLA, namespace: str = DEFAULT_NAMESPACE) -> CharacterID:
    return CharacterID(namespace, variant, moniker)


def pref(role: str = "portrait", path: str = "/Game/Test/T_portrait", kind: str = "texture") -> ReferenceDescriptor:
    return ReferenceDescriptor(role=role, package_path=path, kind=kind, object_name=path.rsplit("/", 1)[-1])


def reference_entry(moniker: str = "aya", namespace: str = DEFAULT_NAMESPACE) -> CharacterEntry:
    return CharacterEntry(
        id=CharacterID(namespace, VANILLA, moniker),
        display_name=moniker.upper(),
        references=(pref("portrait", f"/Game/Test/Portraits/T_{moniker}"),),
    )


# ---------------------------------------------------------------------------
# Character framework
# ---------------------------------------------------------------------------


class CharacterIDTests(unittest.TestCase):
    def test_roundtrip_through_canonical_text(self) -> None:
        original = CharacterID("g2.character", INVERTED, "aya")
        self.assertEqual(original.key, "g2.character:inverted:aya")
        self.assertEqual(CharacterID.parse(original.key), original)
        self.assertEqual(str(original), original.key)

    def test_parse_requires_three_parts(self) -> None:
        for text in ("g2.character:aya", "g2.character:vanilla:aya:extra", ""):
            with self.subTest(text=text):
                with self.assertRaises(InvalidCharacterID):
                    CharacterID.parse(text)

    def test_rejects_uppercase_or_empty_segments(self) -> None:
        with self.assertRaises(InvalidCharacterID):
            CharacterID("g2.character", "vanilla", "AYA")
        with self.assertRaises(InvalidCharacterID):
            CharacterID("G2.Character", "vanilla", "aya")
        with self.assertRaises(InvalidCharacterID):
            CharacterID("g2.character", "", "aya")
        with self.assertRaises(InvalidCharacterID):
            CharacterID("g2..character", "vanilla", "aya")

    def test_namespaces_are_distinct(self) -> None:
        left = CharacterID("mod.alpha", VANILLA, "aya")
        right = CharacterID("mod.beta", VANILLA, "aya")
        self.assertNotEqual(left, right)
        self.assertNotEqual(left.key, right.key)

    def test_sort_order_is_deterministic(self) -> None:
        ordered = sorted([cid("yuk"), cid("aya"), cid("aya", INVERTED)])
        self.assertEqual(
            [str(item) for item in ordered],
            [
                "g2.character:inverted:aya",
                "g2.character:vanilla:aya",
                "g2.character:vanilla:yuk",
            ],
        )

    def test_with_variant_keeps_identity_namespace(self) -> None:
        vanilla = cid("aya")
        self.assertEqual(vanilla.with_variant(INVERTED).key, "g2.character:inverted:aya")


class ReferenceDescriptorTests(unittest.TestCase):
    def test_object_path_joins_package_and_object(self) -> None:
        ref = pref("voice", "/Game/Audio/V_aya", "sound")
        self.assertEqual(ref.object_path, "/Game/Audio/V_aya.V_aya")

    def test_rejects_relative_path(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            pref(path="Game/Test/T")

    def test_rejects_traversal_and_backslashes(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            pref(path="/Game/../Secret")
        with self.assertRaises(InvalidDescriptor):
            pref(path="/Game\\\\Test")

    def test_rejects_unknown_kind(self) -> None:
        self.assertNotIn("mesh", ASSET_KINDS)
        with self.assertRaises(InvalidDescriptor):
            pref(kind="mesh")

    def test_rejects_bad_object_name(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            ReferenceDescriptor("portrait", "/Game/Test/P", "texture", object_name="bad name")

    def test_from_dict_roundtrip(self) -> None:
        ref = pref()
        self.assertEqual(ReferenceDescriptor.from_dict(ref.to_dict()), ref)


class MaterialInversionTests(unittest.TestCase):
    def test_invert_rgb_inverts_every_channel(self) -> None:
        self.assertEqual(invert_rgb((0.2, 0.4, 0.6)), (0.8, 0.6, 0.4, 1.0))

    def test_invert_rgb_preserves_alpha(self) -> None:
        self.assertEqual(invert_rgb((0.1, 0.1, 0.1), alpha=0.25)[3], 0.25)
        self.assertAlmostEqual(
            invert_rgb((0.1, 0.1, 0.1), alpha=0.25, preserve_alpha=False)[3], 0.75
        )

    def test_invert_rgb_respects_channel_flags(self) -> None:
        self.assertEqual(invert_rgb((0.2, 0.4, 0.6), channels=(True, False, False)), (0.8, 0.4, 0.6, 1.0))

    def test_invert_rgb_rejects_out_of_range(self) -> None:
        for rgb in ((1.2, 0.0, 0.0), (0.0, -0.1, 0.0), (float("nan"), 0.0, 0.0)):
            with self.subTest(rgb=rgb):
                with self.assertRaises(InvalidDescriptor):
                    invert_rgb(rgb)

    def test_vector_mode_requires_parameter(self) -> None:
        source = pref("material", "/Game/Test/M_Color", "material")
        with self.assertRaises(InvalidDescriptor):
            MaterialInversionDescriptor(source, "/Game/Test/MI_Target", mode="vector_parameter")

    def test_source_must_be_material(self) -> None:
        source = pref("portrait", "/Game/Test/T_Color", "texture")
        with self.assertRaises(InvalidDescriptor):
            MaterialInversionDescriptor(source, "/Game/Test/MI_Target")

    def test_descriptor_invert_matches_helper(self) -> None:
        source = pref("material", "/Game/Test/M_Color", "material")
        descriptor = MaterialInversionDescriptor(source, "/Game/Test/MI_Target")
        self.assertEqual(descriptor.invert((0.25, 0.5, 0.75), alpha=0.5), (0.75, 0.5, 0.25, 0.5))


class CharacterEntryTests(unittest.TestCase):
    def test_rejects_duplicate_reference_roles(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            CharacterEntry(cid("aya"), "AYA", references=(pref("portrait"), pref("portrait")))

    def test_rejects_source_with_other_moniker(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            CharacterEntry(cid("aya", INVERTED), "AYA", source=cid("mmj"))

    def test_rejects_non_vanilla_source(self) -> None:
        with self.assertRaises(InvalidDescriptor):
            CharacterEntry(cid("aya", INVERTED), "AYA", source=cid("aya", INVERTED))

    def test_rejects_inversion_source_role_not_declared(self) -> None:
        source = pref("material", "/Game/Test/M_Color", "material")
        inversion = MaterialInversionDescriptor(source, "/Game/Test/MI_Target")
        with self.assertRaises(InvalidDescriptor):
            CharacterEntry(
                cid("aya", INVERTED),
                "AYA",
                source=cid("aya"),
                references=(pref("portrait"),),
                inversions=(inversion,),
            )

    def test_metadata_is_read_only(self) -> None:
        entry = CharacterEntry(cid("aya"), "AYA", metadata={"source": "test"})
        with self.assertRaises(TypeError):
            entry.metadata["source"] = "changed"  # type: ignore[index]

    def test_dict_roundtrip_preserves_structure(self) -> None:
        entry = build_default_roster().get(cid("aya", INVERTED))
        restored = CharacterEntry.from_dict(entry.to_dict())
        self.assertEqual(restored.id, entry.id)
        self.assertEqual(restored.display_name, entry.display_name)
        self.assertEqual(len(restored.references), len(entry.references))
        self.assertEqual(len(restored.inversions), len(entry.inversions))
        self.assertEqual(restored.inversions[0].invert((0.2, 0.4, 0.6)), entry.inversions[0].invert((0.2, 0.4, 0.6)))


class CharacterCatalogTests(unittest.TestCase):
    def test_default_roster_is_6_vanilla_plus_6_inverted(self) -> None:
        catalog = build_default_roster()
        self.assertEqual(len(catalog), 12)
        self.assertEqual(len(catalog.vanilla()), 6)
        self.assertEqual(len(catalog.inverted()), 6)
        self.assertEqual(len({entry.id.key for entry in catalog}), 12)

    def test_default_roster_inverted_sources_point_to_vanilla(self) -> None:
        catalog = build_default_roster()
        for entry in catalog.inverted():
            with self.subTest(moniker=entry.id.moniker):
                self.assertIsNotNone(entry.source)
                self.assertEqual(entry.source.variant, VANILLA)
                self.assertEqual(catalog.source_of(entry.id).id, entry.source)

    def test_default_roster_has_evidence_backed_references(self) -> None:
        catalog = build_default_roster()
        aya = catalog.get(cid("aya"))
        self.assertEqual(aya.reference("portrait").package_path, "/Game/RoboBars/Textures/new/character_select/UI_S_01_aya")
        self.assertEqual(aya.reference("voice").package_path, "/Game/player_character_BP/z_sound_CV/01_AYA/AYA_CHOOSE_1_Cue1")
        self.assertTrue(aya.reference("mesh").package_path.endswith("aya_08_mesh"))

    def test_default_catalog_validates(self) -> None:
        report = build_default_roster().validate()
        self.assertTrue(report.ok, report)
        self.assertEqual(report.missing_sources, ())
        self.assertEqual(report.inversion_source_missing, ())

    def test_duplicate_is_rejected_and_replace_is_allowed(self) -> None:
        catalog = CharacterCatalog(CNS)
        catalog.register(reference_entry(namespace=CNS))
        with self.assertRaises(DuplicateCharacterID):
            catalog.register(reference_entry(namespace=CNS))
        catalog.register(
            CharacterEntry(CharacterID(CNS, VANILLA, "aya"), "AYA-2"), replace=True
        )
        self.assertEqual(catalog.get(CharacterID(CNS, VANILLA, "aya")).display_name, "AYA-2")

    def test_register_many_is_atomic_on_duplicate(self) -> None:
        catalog = CharacterCatalog(CNS)
        entry = reference_entry("aya", namespace=CNS)
        with self.assertRaises(DuplicateCharacterID):
            catalog.register_many([reference_entry("mmj", namespace=CNS), entry, entry])
        self.assertEqual(len(catalog), 0)

    def test_unknown_id_raises(self) -> None:
        catalog = build_default_roster()
        with self.assertRaises(UnknownCharacterID):
            catalog.get(cid("ghost"))
        self.assertNotIn(cid("ghost"), catalog)

    def test_namespace_isolation(self) -> None:
        left = CharacterCatalog("mod.alpha")
        right = CharacterCatalog("mod.beta")
        left.register(reference_entry(namespace="mod.alpha"))
        right.register(reference_entry(namespace="mod.beta"))
        self.assertEqual(len(left), 1)
        self.assertEqual(len(right), 1)
        self.assertNotEqual(left.ids()[0], right.ids()[0])

    def test_catalog_rejects_foreign_namespace(self) -> None:
        catalog = CharacterCatalog("mod.alpha")
        with self.assertRaises(InvalidDescriptor):
            catalog.register(reference_entry(namespace="mod.beta"))

    def test_inverted_without_source_is_reported(self) -> None:
        catalog = CharacterCatalog(CNS)
        catalog.register(CharacterEntry(CharacterID(CNS, INVERTED, "aya"), "AYA Inv"))
        report = catalog.validate()
        self.assertFalse(report.ok)
        self.assertEqual(report.missing_sources, (f"{CNS}:inverted:aya",))

    def test_inverted_with_unregistered_source_is_reported(self) -> None:
        catalog = CharacterCatalog(CNS)
        catalog.register(
            CharacterEntry(CharacterID(CNS, INVERTED, "aya"), "AYA Inv", source=CharacterID(CNS, VANILLA, "aya"))
        )
        self.assertIn(f"{CNS}:inverted:aya", catalog.validate().missing_sources)

    def test_inversion_source_mismatch_is_reported(self) -> None:
        catalog = CharacterCatalog(CNS)
        catalog.register(reference_entry("aya", namespace=CNS))
        wrong_source = pref("material", "/Game/Test/M_Wrong", "material")
        inversion = MaterialInversionDescriptor(wrong_source, "/Game/Test/MI_Target")
        catalog.register(
            CharacterEntry(
                CharacterID(CNS, INVERTED, "aya"),
                "AYA Inv",
                source=CharacterID(CNS, VANILLA, "aya"),
                references=(wrong_source,),
                inversions=(inversion,),
            )
        )
        self.assertIn(f"{CNS}:inverted:aya:material", catalog.validate().inversion_source_missing)

    def test_handles_20_entries(self) -> None:
        catalog = self._seed(20)
        self.assertEqual(len(catalog), 20)
        for index in range(20):
            self.assertIn(CharacterID(CNS, VANILLA, f"mod_{index:03d}"), catalog)

    def test_handles_50_entries(self) -> None:
        catalog = self._seed(50)
        self.assertEqual(len(catalog), 50)
        self.assertEqual(len(catalog.ids()), 50)

    def test_has_no_hard_cap(self) -> None:
        catalog = self._seed(250)
        self.assertEqual(len(catalog), 250)
        self.assertIn(CharacterID(CNS, VANILLA, "mod_249"), catalog)

    @staticmethod
    def _seed(total: int) -> CharacterCatalog:
        catalog = CharacterCatalog(CNS)
        for index in range(total):
            moniker = f"mod_{index:03d}"
            catalog.register(CharacterEntry(CharacterID(CNS, VANILLA, moniker), moniker.upper()))
        return catalog


# ---------------------------------------------------------------------------
# Talent framework
# ---------------------------------------------------------------------------


def tid(key: str, tree: str = "aya", namespace: str = TNS) -> TalentID:
    return TalentID(namespace, tree, key)


def default_tree(key: str = "aya") -> TalentTree:
    return TalentTree(key, tier_thresholds=((0, 0), (1, 1), (2, 3)))


def tnode(
    key: str,
    *,
    tree: str = "aya",
    tier: int = 0,
    cost: int = 1,
    requires: tuple = (),
    mode: str = ALL,
) -> TalentNode:
    return TalentNode(tid(key, tree), tier=tier, cost=cost, requires=requires, mode=mode)


def registry_with(*nodes: TalentNode, trees: tuple = (default_tree(),)) -> TalentRegistry:
    registry = TalentRegistry()
    for tree in trees:
        registry.add_tree(tree)
    for node in nodes:
        registry.add_node(node)
    return registry


class TalentIDTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        original = TalentID("g2.talent", "aya", "skill_96_armor")
        self.assertEqual(original.canonical, "g2.talent:aya:skill_96_armor")
        self.assertEqual(TalentID.parse(original.canonical), original)
        self.assertEqual(TalentID.coerce(original.canonical), original)

    def test_rejects_two_parts(self) -> None:
        with self.assertRaises(InvalidTalentID):
            TalentID.parse("g2.talent:aya")

    def test_rejects_uppercase(self) -> None:
        with self.assertRaises(InvalidTalentID):
            TalentID("g2.talent", "AYA", "x")
        with self.assertRaises(InvalidTalentID):
            TalentID.parse("G2.talent:aya:x")


class TalentTreeTests(unittest.TestCase):
    def test_rejects_non_contiguous_tiers(self) -> None:
        with self.assertRaises(InvalidTalentDefinition):
            TalentTree("aya", tier_thresholds=((0, 0), (2, 1)))

    def test_rejects_decreasing_thresholds(self) -> None:
        with self.assertRaises(InvalidTalentDefinition):
            TalentTree("aya", tier_thresholds=((0, 0), (1, 2), (2, 1)))

    def test_threshold_caps_higher_tiers(self) -> None:
        tree = TalentTree("aya", tier_thresholds=((0, 0), (1, 2)))
        self.assertEqual(tree.threshold(0), 0)
        self.assertEqual(tree.threshold(1), 2)
        self.assertEqual(tree.threshold(9), 2)

    def test_from_mapping_sorts(self) -> None:
        tree = TalentTree.from_mapping("aya", {2: 5, 0: 0, 1: 2})
        self.assertEqual(tree.tier_thresholds, ((0, 0), (1, 2), (2, 5)))


class TalentRegistryTests(unittest.TestCase):
    def test_rejects_duplicate_tree_and_node(self) -> None:
        registry = registry_with()
        with self.assertRaises(DuplicateTalent):
            registry.add_tree(default_tree())
        registry.add_node(tnode("a"))
        with self.assertRaises(DuplicateTalent):
            registry.add_node(tnode("a"))

    def test_rejects_unknown_tree(self) -> None:
        registry = registry_with()
        with self.assertRaises(InvalidTalentDefinition):
            registry.add_node(tnode("a", tree="ghost"))

    def test_rejects_cross_tree_prerequisite_at_definition(self) -> None:
        with self.assertRaises(InvalidTalentDefinition):
            tnode("b", requires=(tid("a", "other"),))

    def test_validate_flags_missing_prerequisite(self) -> None:
        registry = registry_with(tnode("b", requires=(tid("a"),)))
        report = registry.validate()
        self.assertFalse(report.ok)
        self.assertEqual(report.missing_references, ((tid("b"), tid("a")),))
        self.assertEqual(report.missing_for(tid("b")), (tid("a"),))

    def test_validate_flags_cycle(self) -> None:
        registry = registry_with(
            tnode("a", requires=(tid("b"),)),
            tnode("b", requires=(tid("a"),)),
        )
        report = registry.validate()
        self.assertFalse(report.ok)
        self.assertTrue(report.cycles)
        cycle_nodes = {item for cycle in report.cycles for item in cycle}
        self.assertEqual(cycle_nodes, {tid("a"), tid("b")})

    def test_validate_flags_self_cycle(self) -> None:
        registry = registry_with(tnode("a", requires=(tid("a"),)))
        self.assertTrue(registry.validate().cycles)

    def test_validate_clean_dag(self) -> None:
        registry = registry_with(
            tnode("a"),
            tnode("b", requires=(tid("a"),)),
            tnode("c", requires=(tid("b"),)),
        )
        self.assertTrue(registry.validate().ok)
        self.assertFalse(registry.validate().cycles)

    def test_topological_order_respects_prerequisites(self) -> None:
        registry = registry_with(
            tnode("c", requires=(tid("b"),)),
            tnode("b", requires=(tid("a"),)),
            tnode("a"),
        )
        order = registry.topological_order()
        position = {item: index for index, item in enumerate(order)}
        self.assertLess(position[tid("a")], position[tid("b")])
        self.assertLess(position[tid("b")], position[tid("c")])
        self.assertEqual(len(order), 3)

    def test_topological_order_rejects_cycle(self) -> None:
        registry = registry_with(
            tnode("a", requires=(tid("b"),)),
            tnode("b", requires=(tid("a"),)),
        )
        with self.assertRaises(TalentCycleError):
            registry.topological_order()

    def test_topological_order_includes_exclusive_nodes(self) -> None:
        registry = registry_with(
            tnode("a"),
            tnode("b", requires=(tid("a"),), mode=EXCLUSIVE),
        )
        self.assertEqual(len(registry.topological_order()), 2)

    def test_evaluate_unknown_talent_raises(self) -> None:
        registry = registry_with()
        with self.assertRaises(UnknownTalent):
            registry.evaluate(tid("ghost"), ())


class GateTests(unittest.TestCase):
    def test_all_gate_requires_every_prerequisite(self) -> None:
        registry = registry_with(tnode("a"), tnode("b"), tnode("c", requires=(tid("a"), tid("b"))))
        self.assertFalse(registry.evaluate(tid("c"), {tid("a")}).unlockable)
        self.assertTrue(registry.evaluate(tid("c"), {tid("a"), tid("b")}).unlockable)

    def test_any_gate_requires_one_prerequisite(self) -> None:
        registry = registry_with(
            tnode("a"),
            tnode("b"),
            tnode("c", requires=(tid("a"), tid("b")), mode=ANY),
        )
        self.assertIn("any_prerequisite", registry.evaluate(tid("c"), ()).reasons)
        self.assertTrue(registry.evaluate(tid("c"), {tid("b")}).unlockable)

    def test_any_gate_rejects_empty_definition(self) -> None:
        with self.assertRaises(InvalidTalentDefinition):
            tnode("c", requires=(), mode=ANY)

    def test_exclusive_gate_blocks_conflict(self) -> None:
        registry = registry_with(tnode("a"), tnode("b", requires=(tid("a"),), mode=EXCLUSIVE))
        result = registry.evaluate(tid("b"), {tid("a")})
        self.assertFalse(result.unlockable)
        self.assertIn("exclusive_conflict", result.reasons)
        self.assertEqual(result.conflicts, (tid("a"),))

    def test_exclusivity_is_symmetric(self) -> None:
        registry = registry_with(tnode("a"), tnode("b", requires=(tid("a"),), mode=EXCLUSIVE))
        self.assertIn(tid("b"), registry.exclusivity(tid("a")))
        self.assertIn(tid("a"), registry.exclusivity(tid("b")))
        self.assertFalse(registry.evaluate(tid("a"), {tid("b")}).unlockable)

    def test_exclusive_gate_allows_unrelated_talent(self) -> None:
        registry = registry_with(
            tnode("a"),
            tnode("b", requires=(tid("a"),), mode=EXCLUSIVE),
            tnode("c"),
        )
        self.assertTrue(registry.evaluate(tid("b"), {tid("c")}).unlockable)


class TierAndPointTests(unittest.TestCase):
    def test_tier_gate_blocks_without_points(self) -> None:
        registry = registry_with(
            tnode("base"),
            tnode("mid", tier=1, requires=(tid("base"),)),
        )
        self.assertIn("tier_locked", registry.evaluate(tid("mid"), ()).reasons)
        self.assertTrue(registry.evaluate(tid("mid"), {tid("base")}).unlockable)

    def test_tier_two_needs_three_spent_points(self) -> None:
        registry = registry_with(
            tnode("base"),
            tnode("mid", tier=1, requires=(tid("base"),)),
            tnode("extra"),
            tnode("high", tier=2, requires=(tid("mid"),)),
        )
        self.assertIn(
            "tier_locked",
            registry.evaluate(tid("high"), {tid("base"), tid("mid")}).reasons,
        )
        self.assertTrue(
            registry.evaluate(tid("high"), {tid("base"), tid("mid"), tid("extra")}).unlockable
        )

    def test_tier_zero_is_open(self) -> None:
        registry = registry_with(tnode("base"))
        self.assertTrue(registry.evaluate(tid("base"), ()).unlockable)

    def test_insufficient_points_reason(self) -> None:
        registry = registry_with(tnode("expensive", cost=3))
        result = registry.evaluate(tid("expensive"), (), available_points=2)
        self.assertIn("insufficient_points", result.reasons)


class TalentStateTests(unittest.TestCase):
    def _chain(self) -> tuple[TalentRegistry, TalentID, TalentID]:
        base = tid("base")
        mid = tid("mid", "aya")
        registry = registry_with(tnode("base"), tnode("mid", tier=1, requires=(base,)))
        return registry, base, mid

    def test_learn_spends_points_and_records(self) -> None:
        registry, base, mid = self._chain()
        state = TalentState(available_points=5)
        state.learn(registry, base)
        state.learn(registry, mid)
        self.assertEqual(state.learned, {base, mid})
        self.assertEqual(state.available_points, 3)
        self.assertEqual(state.spent(registry, "aya"), 2)

    def test_learn_locked_raises_with_reasons(self) -> None:
        registry, _base, mid = self._chain()
        state = TalentState(available_points=5)
        with self.assertRaises(TalentLockedError) as caught:
            state.learn(registry, mid)
        self.assertIn("missing_prerequisite", caught.exception.reasons)
        self.assertIn("tier_locked", caught.exception.reasons)
        self.assertEqual(state.learned, set())

    def test_try_learn_reports_without_mutating(self) -> None:
        registry, _base, mid = self._chain()
        state = TalentState(available_points=5)
        result = state.try_learn(registry, mid)
        self.assertFalse(result.unlockable)
        self.assertEqual(state.available_points, 5)

    def test_refund_frees_points(self) -> None:
        registry, base, mid = self._chain()
        state = TalentState(available_points=5)
        state.learn(registry, base)
        state.learn(registry, mid)
        state.refund(registry, mid)
        self.assertEqual(state.learned, {base})
        self.assertEqual(state.available_points, 4)

    def test_refund_blocked_by_learned_dependent(self) -> None:
        registry, base, mid = self._chain()
        state = TalentState(available_points=5)
        state.learn(registry, base)
        state.learn(registry, mid)
        with self.assertRaises(TalentLockedError) as caught:
            state.refund(registry, base)
        self.assertIn("would_break_dependency", caught.exception.reasons)
        self.assertEqual(state.learned, {base, mid})

    def test_refund_unlearned_raises(self) -> None:
        registry, base, _mid = self._chain()
        state = TalentState(available_points=5)
        with self.assertRaises(TalentLockedError) as caught:
            state.refund(registry, base)
        self.assertEqual(caught.exception.reasons, ("not_learned",))


class SerializationTests(unittest.TestCase):
    def _registry(self) -> tuple[TalentRegistry, TalentID, TalentID]:
        base = tid("base")
        mid = tid("mid")
        return registry_with(tnode("base"), tnode("mid", tier=1, requires=(base,))), base, mid

    def test_roundtrip_preserves_state(self) -> None:
        registry, base, mid = self._registry()
        state = TalentState(learned={base, mid}, available_points=7)
        loaded = TalentState.from_dict(state.to_dict(), registry)
        self.assertEqual(loaded.state.learned, {base, mid})
        self.assertEqual(loaded.state.available_points, 7)
        self.assertEqual(loaded.orphans, ())
        self.assertEqual(loaded.repairs, ())

    def test_load_drops_unknown_orphans(self) -> None:
        registry, base, _mid = self._registry()
        data = {"schema": 1, "learned": [base.canonical, f"{TNS}:aya:ghost"], "available_points": 2}
        loaded = TalentState.from_dict(data, registry)
        self.assertEqual(loaded.state.learned, {base})
        self.assertEqual(loaded.orphans, (f"{TNS}:aya:ghost",))

    def test_load_cascades_missing_prerequisite_orphans(self) -> None:
        orphan_parent = tid("ghost_parent")
        child = tnode("child", requires=(orphan_parent,))
        registry = registry_with(child)
        data = {"schema": 1, "learned": [child.id.canonical, orphan_parent.canonical], "available_points": 0}
        loaded = TalentState.from_dict(data, registry)
        self.assertEqual(loaded.state.learned, set())
        self.assertIn(orphan_parent.canonical, loaded.orphans)
        self.assertEqual(loaded.repairs, ((child.id, "missing_prerequisite"),))

    def test_load_prunes_exclusive_conflict_deterministically(self) -> None:
        first = tnode("first")
        second = tnode("second", requires=(first.id,), mode=EXCLUSIVE)
        registry = registry_with(first, second)
        data = {
            "schema": 1,
            "learned": sorted([first.id.canonical, second.id.canonical]),
            "available_points": 3,
        }
        loaded = TalentState.from_dict(data, registry)
        self.assertEqual(loaded.state.learned, {first.id})
        self.assertEqual(loaded.repairs, ((second.id, "exclusive_conflict"),))
        self.assertEqual(loaded.state.available_points, 3)

    def test_load_prunes_tier_violations(self) -> None:
        base = tnode("base")
        high = tnode("high", tier=2, requires=(base.id,))
        registry = registry_with(base, high)
        # base(1) + high(1) = 2 points spent, below the tier-2 threshold of 3.
        data = {"schema": 1, "learned": [base.id.canonical, high.id.canonical], "available_points": 0}
        loaded = TalentState.from_dict(data, registry)
        self.assertEqual(loaded.state.learned, {base.id})
        self.assertEqual(loaded.repairs, ((high.id, "tier_locked"),))

    def test_load_rejects_malformed_payloads(self) -> None:
        registry, _base, _mid = self._registry()
        for payload in (
            "not-a-mapping",
            {"schema": 2, "learned": []},
            {"learned": [123]},
            {"learned": [], "available_points": -1},
            {"learned": "oops"},
        ):
            with self.subTest(payload=payload):
                with self.assertRaises(TalentSerializationError):
                    TalentState.from_dict(payload, registry)


class StressTests(unittest.TestCase):
    @staticmethod
    def _chain(length: int) -> TalentRegistry:
        registry = TalentRegistry()
        registry.add_tree(default_tree())
        previous = None
        for index in range(length):
            key = f"node_{index:03d}"
            node = tnode(key, requires=(previous,) if previous else ())
            registry.add_node(node)
            previous = node.id
        return registry

    def test_20_node_dag(self) -> None:
        registry = self._chain(20)
        self.assertTrue(registry.validate().ok)
        self.assertEqual(len(registry.topological_order()), 20)
        all_but_last = {tid(f"node_{index:03d}") for index in range(19)}
        self.assertTrue(registry.evaluate(tid("node_019"), all_but_last).unlockable)

    def test_50_node_dag(self) -> None:
        registry = self._chain(50)
        order = registry.topological_order()
        self.assertEqual(len(order), 50)
        self.assertEqual(order[0], tid("node_000"))
        self.assertEqual(order[-1], tid("node_049"))

    def test_no_hard_cap_on_registry(self) -> None:
        registry = TalentRegistry()
        registry.add_tree(default_tree())
        for index in range(300):
            registry.add_node(tnode(f"flat_{index:03d}"))
        self.assertEqual(len(registry), 300)
        self.assertTrue(registry.validate().ok)
        self.assertEqual(len(registry.topological_order()), 300)


if __name__ == "__main__":
    unittest.main(verbosity=2)
