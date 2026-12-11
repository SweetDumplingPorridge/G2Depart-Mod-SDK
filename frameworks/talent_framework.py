"""Engine-free talent DAG model for the G2Depart talent framework.

The model treats a talent tree as a directed acyclic graph plus a small amount
of gating metadata, and it is deliberately independent of Unreal:

* ``TalentID`` - a stable ``namespace:tree:key`` identity.
* ``TalentNode`` - tier, cost and a prerequisite gate whose mode is one of
  ``all`` (every listed talent), ``any`` (at least one listed talent) or
  ``exclusive`` (none of the listed talents, symmetric across the graph).
* ``TalentTree`` - per-tree tier thresholds measured in points spent in that
  tree, so a high tier cannot be bought before the low tiers.
* ``TalentRegistry`` - registration, DAG validation (missing references and
  cycles), deterministic topological order, and unlock evaluation.
* ``TalentState`` - learned set plus unspent points, with learning, refunding
  and orphan-protected (de)serialization.

Evidence anchoring: the domestic extract exposes ``spell_need_spell_type_LV``
(a prerequisite/level requirement), ``spell_max_Lv``, ``spell_gain_type``,
``U_skill_lv_floor`` (a tier floor), and per-character ``skill_point`` /
``state_point`` maps.  This module models those semantics, not the assets.

Nothing here mutates the game.
"""

from __future__ import annotations

import heapq
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

__all__ = [
    "ALL",
    "ANY",
    "EXCLUSIVE",
    "MODES",
    "TalentFrameworkError",
    "InvalidTalentID",
    "InvalidTalentDefinition",
    "DuplicateTalent",
    "UnknownTalent",
    "TalentLockedError",
    "TalentCycleError",
    "TalentSerializationError",
    "TalentID",
    "TalentTree",
    "TalentNode",
    "ValidationReport",
    "UnlockResult",
    "TalentRegistry",
    "TalentState",
    "LoadResult",
    "DEFAULT_NAMESPACE",
    "SERIAL_SCHEMA",
]

ALL = "all"
ANY = "any"
EXCLUSIVE = "exclusive"
MODES = frozenset({ALL, ANY, EXCLUSIVE})

DEFAULT_NAMESPACE = "g2.talent"
SERIAL_SCHEMA = 1

_SEGMENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_NAMESPACE_SEGMENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_MAX_ID_LENGTH = 160


class TalentFrameworkError(ValueError):
    """Base class for every validation failure in this module."""


class InvalidTalentID(TalentFrameworkError):
    """Raised when a talent id is not syntactically valid."""


class InvalidTalentDefinition(TalentFrameworkError):
    """Raised when a tree or node definition is inconsistent."""


class DuplicateTalent(TalentFrameworkError):
    """Raised when a registry already holds the id or tree."""


class UnknownTalent(KeyError, TalentFrameworkError):
    """Raised when a lookup names an id the registry does not hold."""

    def __str__(self) -> str:
        return str(self.args[0]) if self.args else "unknown talent"


class TalentLockedError(TalentFrameworkError):
    """Raised when learning or refunding would violate the talent rules."""

    def __init__(self, talent: "TalentID", reasons: Sequence[str]) -> None:
        self.talent = talent
        self.reasons = tuple(reasons)
        super().__init__(f"talent {talent.key} is locked: {', '.join(self.reasons)}")


class TalentCycleError(TalentFrameworkError):
    """Raised when a topological order is requested from a cyclic graph."""

    def __init__(self, cycles: Sequence[Sequence["TalentID"]]) -> None:
        self.cycles = tuple(tuple(cycle) for cycle in cycles)
        rendered = " | ".join(" -> ".join(item.key for item in cycle) for cycle in self.cycles)
        super().__init__(f"talent prerequisite cycle detected: {rendered}")


class TalentSerializationError(TalentFrameworkError):
    """Raised when serialized talent state is structurally malformed."""


def _validate_namespace(namespace: str) -> None:
    if not isinstance(namespace, str) or not namespace:
        raise InvalidTalentID("namespace must be a non-empty string")
    if len(namespace) > _MAX_ID_LENGTH:
        raise InvalidTalentID(f"namespace is longer than {_MAX_ID_LENGTH} characters")
    for segment in namespace.split("."):
        if not _NAMESPACE_SEGMENT_RE.match(segment):
            raise InvalidTalentID(
                f"namespace segment {segment!r} must match [a-z][a-z0-9_]*"
            )


def _validate_segment(kind: str, value: str) -> None:
    if not isinstance(value, str) or not _SEGMENT_RE.match(value):
        raise InvalidTalentID(f"{kind} {value!r} must match [a-z][a-z0-9_]*")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass(frozen=True, order=True)
class TalentID:
    """A stable, namespaced talent identity: ``namespace:tree:key``."""

    namespace: str
    tree: str
    key: str

    def __post_init__(self) -> None:
        _validate_namespace(self.namespace)
        _validate_segment("tree", self.tree)
        _validate_segment("talent key", self.key)
        if len(self.canonical) > _MAX_ID_LENGTH:
            raise InvalidTalentID(f"talent id is longer than {_MAX_ID_LENGTH} characters")

    @property
    def canonical(self) -> str:
        return f"{self.namespace}:{self.tree}:{self.key}"

    def __str__(self) -> str:
        return self.canonical

    @classmethod
    def parse(cls, text: str) -> "TalentID":
        if not isinstance(text, str):
            raise InvalidTalentID(f"talent id must be a string, got {type(text).__name__}")
        parts = text.split(":")
        if len(parts) != 3:
            raise InvalidTalentID(f"talent id {text!r} must be 'namespace:tree:key'")
        return cls(namespace=parts[0], tree=parts[1], key=parts[2])

    @classmethod
    def coerce(cls, value: "TalentID | str") -> "TalentID":
        if isinstance(value, TalentID):
            return value
        return cls.parse(value)


@dataclass(frozen=True)
class TalentTree:
    """A talent tree and its tier thresholds, in points spent inside the tree."""

    key: str
    display_name: str = ""
    tier_thresholds: Tuple[Tuple[int, int], ...] = ((0, 0),)

    def __post_init__(self) -> None:
        _validate_segment("tree key", self.key)
        thresholds = tuple(self.tier_thresholds)
        if not thresholds:
            raise InvalidTalentDefinition("tier_thresholds must not be empty")
        expected_tier = 0
        previous_points = -1
        for tier, points in thresholds:
            if not _is_int(tier) or tier < 0:
                raise InvalidTalentDefinition("tier thresholds need non-negative integer tiers")
            if tier != expected_tier:
                raise InvalidTalentDefinition(
                    f"tier thresholds must be contiguous from 0; expected {expected_tier}, got {tier}"
                )
            if not _is_int(points) or points < 0:
                raise InvalidTalentDefinition("tier thresholds need non-negative integer points")
            if points < previous_points:
                raise InvalidTalentDefinition("tier thresholds must be non-decreasing")
            previous_points = points
            expected_tier += 1
        if not isinstance(self.display_name, str):
            raise InvalidTalentDefinition("display_name must be a string")
        object.__setattr__(self, "tier_thresholds", thresholds)

    @classmethod
    def from_mapping(
        cls, key: str, thresholds: Mapping[int, int], *, display_name: str = ""
    ) -> "TalentTree":
        return cls(
            key=key,
            display_name=display_name,
            tier_thresholds=tuple(sorted((int(tier), int(points)) for tier, points in thresholds.items())),
        )

    def threshold(self, tier: int) -> int:
        if not _is_int(tier) or tier < 0:
            raise InvalidTalentDefinition("tier must be a non-negative integer")
        # Thresholds are contiguous from tier 0, so the last defined tier also
        # covers every higher tier a node may declare.
        index = min(tier, len(self.tier_thresholds) - 1)
        return self.tier_thresholds[index][1]


@dataclass(frozen=True)
class TalentNode:
    """One talent node inside a tree."""

    id: TalentID
    tier: int = 0
    cost: int = 1
    requires: Tuple[TalentID, ...] = ()
    mode: str = ALL
    display_name: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.id, TalentID):
            raise InvalidTalentDefinition("id must be a TalentID")
        if not _is_int(self.tier) or self.tier < 0:
            raise InvalidTalentDefinition("tier must be a non-negative integer")
        if not _is_int(self.cost) or self.cost < 0:
            raise InvalidTalentDefinition("cost must be a non-negative integer")
        if self.mode not in MODES:
            raise InvalidTalentDefinition(f"mode {self.mode!r} must be one of {sorted(MODES)}")
        requires = tuple(TalentID.coerce(item) for item in self.requires)
        if len(set(requires)) != len(requires):
            raise InvalidTalentDefinition("requires must not repeat a talent")
        if self.mode == ANY and not requires:
            raise InvalidTalentDefinition("an 'any' gate needs at least one prerequisite")
        for item in requires:
            if item.tree != self.id.tree:
                raise InvalidTalentDefinition(
                    f"prerequisite {item.key} is outside tree {self.id.tree!r}"
                )
        if not isinstance(self.display_name, str):
            raise InvalidTalentDefinition("display_name must be a string")
        object.__setattr__(self, "requires", requires)


@dataclass(frozen=True)
class ValidationReport:
    """Result of :meth:`TalentRegistry.validate`."""

    missing_references: Tuple[Tuple[TalentID, TalentID], ...] = ()
    cycles: Tuple[Tuple[TalentID, ...], ...] = ()

    @property
    def ok(self) -> bool:
        return not self.missing_references and not self.cycles

    def missing_for(self, talent: "TalentID | str") -> Tuple[TalentID, ...]:
        talent_id = TalentID.coerce(talent)
        return tuple(target for node, target in self.missing_references if node == talent_id)


@dataclass(frozen=True)
class UnlockResult:
    """Outcome of evaluating one talent against a learned set."""

    talent: TalentID
    unlockable: bool
    reasons: Tuple[str, ...] = ()
    missing: Tuple[TalentID, ...] = ()
    conflicts: Tuple[TalentID, ...] = ()
    spent_in_tree: int = 0
    tier_threshold: int = 0


@dataclass(frozen=True)
class LoadResult:
    """Outcome of restoring serialized talent state."""

    state: "TalentState"
    orphans: Tuple[str, ...] = ()
    repairs: Tuple[Tuple[TalentID, str], ...] = ()


class TalentRegistry:
    """Talent trees, nodes and DAG validation.

    The registry has no size cap; it is a pair of dicts plus a symmetric
    exclusivity map.  Registration is O(1) and validation is linear apart from
    cycle discovery.
    """

    def __init__(self) -> None:
        self._trees: Dict[str, TalentTree] = {}
        self._nodes: Dict[TalentID, TalentNode] = {}
        self._exclusive: Dict[TalentID, Set[TalentID]] = {}

    # -- registration ------------------------------------------------------

    def add_tree(self, tree: TalentTree) -> TalentTree:
        if not isinstance(tree, TalentTree):
            raise InvalidTalentDefinition("add_tree expects a TalentTree")
        if tree.key in self._trees:
            raise DuplicateTalent(f"tree {tree.key!r} is already registered")
        self._trees[tree.key] = tree
        return tree

    def get_tree(self, key: str) -> TalentTree:
        try:
            return self._trees[key]
        except KeyError:
            raise UnknownTalent(f"tree {key!r} is not registered") from None

    def add_node(self, node: TalentNode) -> TalentNode:
        if not isinstance(node, TalentNode):
            raise InvalidTalentDefinition("add_node expects a TalentNode")
        if node.id.tree not in self._trees:
            raise InvalidTalentDefinition(
                f"talent {node.id.key} names unregistered tree {node.id.tree!r}"
            )
        if node.id in self._nodes:
            raise DuplicateTalent(f"talent {node.id.key} is already registered")
        self._nodes[node.id] = node
        self._exclusive.setdefault(node.id, set())
        if node.mode == EXCLUSIVE:
            for forbidden in node.requires:
                self._exclusive[node.id].add(forbidden)
                self._exclusive.setdefault(forbidden, set()).add(node.id)
        return node

    # -- lookup ------------------------------------------------------------

    def get(self, talent: "TalentID | str") -> TalentNode:
        talent_id = TalentID.coerce(talent)
        try:
            return self._nodes[talent_id]
        except KeyError:
            raise UnknownTalent(f"talent {talent_id.key} is not registered") from None

    def __contains__(self, talent: object) -> bool:
        try:
            talent_id = TalentID.coerce(talent)  # type: ignore[arg-type]
        except (InvalidTalentID, TypeError):
            return False
        return talent_id in self._nodes

    def __len__(self) -> int:
        return len(self._nodes)

    def __iter__(self) -> Iterator[TalentNode]:
        return iter(self._nodes.values())

    def ids(self) -> Tuple[TalentID, ...]:
        return tuple(self._nodes.keys())

    def nodes_in_tree(self, tree: str) -> Tuple[TalentNode, ...]:
        return tuple(node for node in self._nodes.values() if node.id.tree == tree)

    def dependencies(self, talent: "TalentID | str") -> Tuple[TalentID, ...]:
        node = self.get(talent)
        if node.mode == EXCLUSIVE:
            return ()
        return node.requires

    def exclusivity(self, talent: "TalentID | str") -> Tuple[TalentID, ...]:
        talent_id = TalentID.coerce(talent)
        return tuple(sorted(self._exclusive.get(talent_id, set())))

    # -- validation --------------------------------------------------------

    def _dep_map(self) -> Dict[TalentID, Tuple[TalentID, ...]]:
        return {
            talent_id: (
                tuple(dep for dep in node.requires if dep in self._nodes)
                if node.mode != EXCLUSIVE
                else ()
            )
            for talent_id, node in self._nodes.items()
        }

    def validate(self) -> ValidationReport:
        missing: List[Tuple[TalentID, TalentID]] = []
        for talent_id in sorted(self._nodes):
            node = self._nodes[talent_id]
            for reference in node.requires:
                if reference not in self._nodes:
                    missing.append((talent_id, reference))
        return ValidationReport(
            missing_references=tuple(missing),
            cycles=self._find_cycles(),
        )

    def _find_cycles(self) -> Tuple[Tuple[TalentID, ...], ...]:
        """Iterative DFS; returns each simple cycle once, canonically rotated."""

        deps = self._dep_map()
        white, gray, black = 0, 1, 2
        color = {talent_id: white for talent_id in self._nodes}
        cycles: List[Tuple[TalentID, ...]] = []
        seen: Set[Tuple[str, ...]] = set()
        for root in sorted(self._nodes):
            if color[root] != white:
                continue
            path: List[TalentID] = []
            index: Dict[TalentID, int] = {}
            color[root] = gray
            path.append(root)
            index[root] = 0
            stack: List[Tuple[TalentID, Iterator[TalentID]]] = [
                (root, iter(sorted(deps.get(root, ())))),
            ]
            while stack:
                node, iterator = stack[-1]
                advanced = False
                for nxt in iterator:
                    state = color.get(nxt, white)
                    if state == white:
                        color[nxt] = gray
                        index[nxt] = len(path)
                        path.append(nxt)
                        stack.append((nxt, iter(sorted(deps.get(nxt, ())))))
                        advanced = True
                        break
                    if state == gray:
                        cycle = path[index[nxt]:] + [nxt]
                        canonical = self._canonical_cycle(cycle)
                        if canonical not in seen:
                            seen.add(canonical)
                            cycles.append(canonical)
                if not advanced:
                    color[node] = black
                    index.pop(node, None)
                    path.pop()
                    stack.pop()
        return tuple(cycles)

    @staticmethod
    def _canonical_cycle(cycle: Sequence[TalentID]) -> Tuple[TalentID, ...]:
        body = list(cycle[:-1]) if len(cycle) > 1 and cycle[0] == cycle[-1] else list(cycle)
        rotations = [tuple(body[index:] + body[:index]) for index in range(len(body))]
        return min(rotations) if rotations else tuple(cycle)

    def topological_order(self) -> Tuple[TalentID, ...]:
        deps = self._dep_map()
        indegree = {talent_id: len(dependencies) for talent_id, dependencies in deps.items()}
        dependents: Dict[TalentID, List[TalentID]] = {talent_id: [] for talent_id in deps}
        for talent_id, dependencies in deps.items():
            for dependency in dependencies:
                dependents.setdefault(dependency, []).append(talent_id)
        ready = [talent_id for talent_id, count in indegree.items() if count == 0]
        heapq.heapify(ready)
        order: List[TalentID] = []
        while ready:
            current = heapq.heappop(ready)
            order.append(current)
            for dependent in sorted(dependents.get(current, ())):
                indegree[dependent] -= 1
                if indegree[dependent] == 0:
                    heapq.heappush(ready, dependent)
        if len(order) != len(self._nodes):
            raise TalentCycleError(self._find_cycles() or (tuple(order),))
        return tuple(order)

    # -- gating ------------------------------------------------------------

    def points_spent(self, learned: Iterable["TalentID | str"], tree: str) -> int:
        total = 0
        for item in learned:
            try:
                talent_id = TalentID.coerce(item)
            except InvalidTalentID:
                continue
            node = self._nodes.get(talent_id)
            if node is not None and node.id.tree == tree:
                total += node.cost
        return total

    def tier_threshold(self, tree: str, tier: int) -> int:
        return self.get_tree(tree).threshold(tier)

    def requirement_blockers(
        self, node: TalentNode, learned: Iterable["TalentID | str"]
    ) -> Tuple[str, ...]:
        """Return structural reasons the node cannot be learned (no points check)."""

        learned_set = {TalentID.coerce(item) for item in learned}
        reasons: List[str] = []
        if node.mode == ALL:
            if any(dep not in learned_set for dep in node.requires):
                reasons.append("missing_prerequisite")
        elif node.mode == ANY:
            if not any(dep in learned_set for dep in node.requires):
                reasons.append("any_prerequisite")
        elif node.mode == EXCLUSIVE:
            if any(dep in learned_set for dep in node.requires):
                reasons.append("exclusive_conflict")
        if self._exclusive.get(node.id, set()) & learned_set:
            reasons.append("exclusive_conflict")
        spent = self.points_spent(learned_set, node.id.tree)
        if spent < self.tier_threshold(node.id.tree, node.tier):
            reasons.append("tier_locked")
        return _dedupe(reasons)

    def evaluate(
        self,
        talent: "TalentID | str",
        learned: Iterable["TalentID | str"],
        *,
        available_points: Optional[int] = None,
    ) -> UnlockResult:
        node = self.get(talent)
        learned_set = {TalentID.coerce(item) for item in learned}
        reasons: List[str] = []
        if node.id in learned_set:
            reasons.append("already_learned")
        reasons.extend(self.requirement_blockers(node, learned_set))
        if available_points is not None:
            if not _is_int(available_points) or available_points < 0:
                raise InvalidTalentDefinition("available_points must be a non-negative integer")
            if available_points < node.cost:
                reasons.append("insufficient_points")
        missing = (
            tuple(dep for dep in node.requires if dep not in learned_set and dep in self._nodes)
            if node.mode != EXCLUSIVE
            else ()
        )
        conflicts = tuple(sorted(self._exclusive.get(node.id, set()) & learned_set))
        return UnlockResult(
            talent=node.id,
            unlockable=not reasons,
            reasons=_dedupe(reasons),
            missing=missing,
            conflicts=conflicts,
            spent_in_tree=self.points_spent(learned_set, node.id.tree),
            tier_threshold=self.tier_threshold(node.id.tree, node.tier),
        )


def _dedupe(values: Iterable[str]) -> Tuple[str, ...]:
    seen: Set[str] = set()
    ordered: List[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return tuple(ordered)


@dataclass
class TalentState:
    """Learned talents plus unspent points."""

    learned: Set[TalentID] = field(default_factory=set)
    available_points: int = 0

    def __post_init__(self) -> None:
        if not _is_int(self.available_points) or self.available_points < 0:
            raise InvalidTalentDefinition("available_points must be a non-negative integer")
        self.learned = {TalentID.coerce(item) for item in self.learned}

    def spent(self, registry: TalentRegistry, tree: str) -> int:
        return registry.points_spent(self.learned, tree)

    def can_learn(self, registry: TalentRegistry, talent: "TalentID | str") -> UnlockResult:
        return registry.evaluate(talent, self.learned, available_points=self.available_points)

    def learn(self, registry: TalentRegistry, talent: "TalentID | str") -> UnlockResult:
        result = self.can_learn(registry, talent)
        if not result.unlockable:
            raise TalentLockedError(result.talent, result.reasons)
        node = registry.get(result.talent)
        self.learned.add(node.id)
        self.available_points -= node.cost
        return result

    def try_learn(self, registry: TalentRegistry, talent: "TalentID | str") -> UnlockResult:
        result = self.can_learn(registry, talent)
        if result.unlockable:
            node = registry.get(result.talent)
            self.learned.add(node.id)
            self.available_points -= node.cost
        return result

    def refund(self, registry: TalentRegistry, talent: "TalentID | str") -> TalentNode:
        talent_id = TalentID.coerce(talent)
        node = registry.get(talent_id)
        if talent_id not in self.learned:
            raise TalentLockedError(talent_id, ("not_learned",))
        candidate = set(self.learned)
        candidate.discard(talent_id)
        for other in sorted(candidate):
            blockers = registry.requirement_blockers(registry.get(other), candidate)
            if blockers:
                raise TalentLockedError(talent_id, ("would_break_dependency",) + blockers)
        self.learned = candidate
        self.available_points += node.cost
        return node

    def to_dict(self) -> dict:
        return {
            "schema": SERIAL_SCHEMA,
            "learned": sorted(item.canonical for item in self.learned),
            "available_points": self.available_points,
        }

    @classmethod
    def from_dict(cls, data: Mapping, registry: TalentRegistry) -> LoadResult:
        if not isinstance(data, Mapping):
            raise TalentSerializationError("serialized talent state must be a mapping")
        schema = data.get("schema", SERIAL_SCHEMA)
        if schema != SERIAL_SCHEMA:
            raise TalentSerializationError(f"unsupported talent schema {schema!r}")
        raw_learned = data.get("learned", ())
        if not isinstance(raw_learned, (list, tuple)):
            raise TalentSerializationError("learned must be a list of talent ids")
        points = data.get("available_points", 0)
        if not _is_int(points) or points < 0:
            raise TalentSerializationError("available_points must be a non-negative integer")

        orphans: List[str] = []
        learned: Set[TalentID] = set()
        for item in raw_learned:
            if not isinstance(item, str):
                raise TalentSerializationError("every learned entry must be a string")
            try:
                talent_id = TalentID.parse(item)
            except InvalidTalentID:
                orphans.append(item)
                continue
            if talent_id not in registry:
                orphans.append(item)
                continue
            learned.add(talent_id)

        repairs: List[Tuple[TalentID, str]] = []
        # Prune until stable: removing a node can invalidate a dependent or drop
        # the tree's spent points below a tier threshold, which is why this is
        # a fixed point rather than one pass.  A node that DECLARES exclusivity
        # is considered first, so the passive partner survives an exclusive
        # conflict and the outcome stays predictable.
        def prune_order(talent_id: TalentID) -> Tuple[int, TalentID]:
            node = registry.get(talent_id)
            return (0 if node.mode == EXCLUSIVE else 1, talent_id)

        while True:
            removed = False
            for talent_id in sorted(learned, key=prune_order):
                if talent_id not in learned:
                    continue
                blockers = registry.requirement_blockers(registry.get(talent_id), learned)
                if blockers:
                    learned.discard(talent_id)
                    repairs.append((talent_id, blockers[0]))
                    removed = True
                    break
            if not removed:
                break

        state = cls(learned=learned, available_points=points)
        return LoadResult(state=state, orphans=tuple(orphans), repairs=tuple(repairs))
