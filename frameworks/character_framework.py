"""Engine-free character catalog model for the G2Depart character framework.

This module is deliberately offline: it does not import Unreal, touch packages
or read the game's Paks.  It models three things the runtime layer needs:

* ``CharacterID`` - a stable, namespaced identity for a selectable character.
  The canonical text form is ``namespace:variant:moniker`` and is guaranteed
  round-trippable, so ids survive serialization and cross-mod namespacing.
* ``ReferenceDescriptor`` / ``MaterialInversionDescriptor`` - declarative
  descriptions of which assets a character binds and how an "inverted" variant
  derives its materials from a vanilla source.
* ``CharacterCatalog`` - an insertion-ordered registry with *no* hard cap.
  ``build_default_roster`` seeds the 6 vanilla characters observed in the
  domestic build plus 6 colour-inverted counterparts (12 entries).

Observed evidence (read-only extracts, see docs/CharacterFramework-设计与验证.md):

* ``build/round1/cn/extracted/01_character_type_Enum.json`` - six enumerators.
* UI ``NameMap`` of ``UI_main_character_select`` - ``UI_S_01_aya`` ...
  ``UI_S_06_yuk`` portraits and ``.../z_sound_CV/...`` select cues.
* ``research/PTRD/core-reference/.../00_char_bp/{0_skill_aya,...,6_skill_yuk}``
  skill folders.

Nothing here mutates the game, the UI or saves.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Iterable, Iterator, Mapping, Optional, Sequence, Tuple

__all__ = [
    "VANILLA",
    "INVERTED",
    "ASSET_KINDS",
    "INVERSION_MODES",
    "CharacterFrameworkError",
    "InvalidCharacterID",
    "InvalidDescriptor",
    "DuplicateCharacterID",
    "UnknownCharacterID",
    "CharacterID",
    "ReferenceDescriptor",
    "MaterialInversionDescriptor",
    "invert_rgb",
    "CharacterEntry",
    "CatalogReport",
    "CharacterCatalog",
    "DEFAULT_NAMESPACE",
    "DEFAULT_ROSTER",
    "build_default_roster",
]

VANILLA = "vanilla"
INVERTED = "inverted"

DEFAULT_NAMESPACE = "g2.character"

ASSET_KINDS = frozenset(
    {
        "static_mesh",
        "skeletal_mesh",
        "material",
        "material_instance",
        "texture",
        "sound",
        "animation",
        "widget",
    }
)

INVERSION_MODES = frozenset(
    {
        "material_instance_swap",
        "vector_parameter",
        "scalar_parameter",
        "texture_swap",
        "post_process",
    }
)

_SEGMENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_NAMESPACE_SEGMENT_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_OBJECT_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
_MAX_ID_LENGTH = 160


class CharacterFrameworkError(ValueError):
    """Base class for every validation failure in this module."""


class InvalidCharacterID(CharacterFrameworkError):
    """Raised when a character id is not syntactically valid."""


class InvalidDescriptor(CharacterFrameworkError):
    """Raised when a reference or inversion descriptor is malformed."""


class DuplicateCharacterID(CharacterFrameworkError):
    """Raised when a catalog already holds the requested id."""


class UnknownCharacterID(KeyError, CharacterFrameworkError):
    """Raised when a lookup names an id the catalog does not hold."""

    def __str__(self) -> str:  # KeyError adds quotes; keep the message plain.
        return str(self.args[0]) if self.args else "unknown character id"


def _validate_namespace(namespace: str) -> None:
    if not isinstance(namespace, str) or not namespace:
        raise InvalidCharacterID("namespace must be a non-empty string")
    if len(namespace) > _MAX_ID_LENGTH:
        raise InvalidCharacterID(f"namespace is longer than {_MAX_ID_LENGTH} characters")
    for segment in namespace.split("."):
        if not _NAMESPACE_SEGMENT_RE.match(segment):
            raise InvalidCharacterID(
                f"namespace segment {segment!r} must match [a-z][a-z0-9_]*"
            )


def _validate_segment(kind: str, value: str) -> None:
    if not isinstance(value, str) or not _SEGMENT_RE.match(value):
        raise InvalidCharacterID(f"{kind} {value!r} must match [a-z][a-z0-9_]*")


def _validate_package_path(path: str) -> None:
    if not isinstance(path, str) or not path:
        raise InvalidDescriptor("package_path must be a non-empty string")
    if not path.startswith("/"):
        raise InvalidDescriptor(f"package_path {path!r} must be rooted at '/'")
    if path.endswith("/"):
        raise InvalidDescriptor(f"package_path {path!r} must not end with '/'")
    if "\\" in path:
        raise InvalidDescriptor(f"package_path {path!r} must use '/' separators")
    segments = path.split("/")[1:]
    if any(segment in ("", ".", "..") for segment in segments):
        raise InvalidDescriptor(f"package_path {path!r} contains an empty or traversal segment")
    if any(segment.strip() != segment for segment in segments):
        raise InvalidDescriptor(f"package_path {path!r} contains surrounding whitespace")
    if ":" in path:
        raise InvalidDescriptor(f"package_path {path!r} must not contain ':'")


@dataclass(frozen=True, order=True)
class CharacterID:
    """A stable, namespaced character identity.

    ``namespace`` is a dotted lowercase identifier (``g2.character``), so two
    mods can ship a ``vanilla:aya`` without colliding.  ``variant`` names the
    roster flavour (``vanilla`` / ``inverted`` / anything a future mod adds).
    ``moniker`` is the in-roster short key (``aya`` ... ``yuk``).
    """

    namespace: str
    variant: str
    moniker: str

    def __post_init__(self) -> None:
        _validate_namespace(self.namespace)
        _validate_segment("variant", self.variant)
        _validate_segment("moniker", self.moniker)
        if len(self.key) > _MAX_ID_LENGTH:
            raise InvalidCharacterID(f"character id is longer than {_MAX_ID_LENGTH} characters")

    @property
    def key(self) -> str:
        """Canonical text form, ``namespace:variant:moniker``."""

        return f"{self.namespace}:{self.variant}:{self.moniker}"

    def __str__(self) -> str:
        return self.key

    @classmethod
    def parse(cls, text: str) -> "CharacterID":
        if not isinstance(text, str):
            raise InvalidCharacterID(f"character id must be a string, got {type(text).__name__}")
        parts = text.split(":")
        if len(parts) != 3:
            raise InvalidCharacterID(
                f"character id {text!r} must be 'namespace:variant:moniker'"
            )
        return cls(namespace=parts[0], variant=parts[1], moniker=parts[2])

    @classmethod
    def coerce(cls, value: "CharacterID | str") -> "CharacterID":
        if isinstance(value, CharacterID):
            return value
        return cls.parse(value)

    def with_variant(self, variant: str) -> "CharacterID":
        return CharacterID(self.namespace, variant, self.moniker)


@dataclass(frozen=True)
class ReferenceDescriptor:
    """One asset a character binds, addressed by package path.

    ``role`` is the framework's slot name (``portrait``, ``voice``, ``mesh``,
    ``material`` ...).  Roles are unique per character entry so a lookup by
    role is unambiguous.
    """

    role: str
    package_path: str
    kind: str
    object_name: Optional[str] = None
    required: bool = True
    notes: str = ""

    def __post_init__(self) -> None:
        _validate_segment("reference role", self.role)
        if self.kind not in ASSET_KINDS:
            raise InvalidDescriptor(
                f"reference kind {self.kind!r} is not one of {sorted(ASSET_KINDS)}"
            )
        _validate_package_path(self.package_path)
        if self.object_name is not None:
            if not isinstance(self.object_name, str) or not _OBJECT_NAME_RE.match(self.object_name):
                raise InvalidDescriptor(
                    f"object_name {self.object_name!r} must match [A-Za-z0-9_]+"
                )
        if not isinstance(self.required, bool):
            raise InvalidDescriptor("required must be a bool")
        if not isinstance(self.notes, str):
            raise InvalidDescriptor("notes must be a string")

    @property
    def object_path(self) -> str:
        if self.object_name is None:
            return self.package_path
        return f"{self.package_path}.{self.object_name}"

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "package_path": self.package_path,
            "kind": self.kind,
            "object_name": self.object_name,
            "required": self.required,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "ReferenceDescriptor":
        return cls(
            role=data["role"],
            package_path=data["package_path"],
            kind=data["kind"],
            object_name=data.get("object_name"),
            required=data.get("required", True),
            notes=data.get("notes", ""),
        )


def invert_rgb(
    rgb: Sequence[float],
    *,
    alpha: float = 1.0,
    channels: Tuple[bool, bool, bool] = (True, True, True),
    preserve_alpha: bool = True,
) -> Tuple[float, float, float, float]:
    """Return the inverted RGBA of ``rgb``.

    Inverted channels become ``1 - value``; channels whose flag is ``False``
    are copied through.  Alpha is copied when ``preserve_alpha`` is true.  All
    inputs must be finite and inside ``[0, 1]``; no clamping is applied because
    silently clamping would hide authoring errors.
    """

    if len(rgb) != 3:
        raise InvalidDescriptor("rgb must have exactly three channels")
    if len(channels) != 3 or not all(isinstance(flag, bool) for flag in channels):
        raise InvalidDescriptor("channels must be three bools")

    def check(name: str, value: float) -> float:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise InvalidDescriptor(f"{name} must be a number")
        value = float(value)
        if not math.isfinite(value) or value < 0.0 or value > 1.0:
            raise InvalidDescriptor(f"{name} {value!r} must be finite and within [0, 1]")
        return value

    out = []
    for index, value in enumerate(rgb):
        checked = check(f"rgb[{index}]", value)
        out.append(1.0 - checked if channels[index] else checked)
    alpha_value = check("alpha", alpha)
    if not preserve_alpha:
        alpha_value = 1.0 - alpha_value
    return (out[0], out[1], out[2], alpha_value)


@dataclass(frozen=True)
class MaterialInversionDescriptor:
    """How an inverted variant derives one material from a vanilla material."""

    source: ReferenceDescriptor
    target_package_path: str
    mode: str = "material_instance_swap"
    parameter: Optional[str] = None
    preserve_alpha: bool = True
    channels: Tuple[bool, bool, bool] = (True, True, True)
    notes: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.source, ReferenceDescriptor):
            raise InvalidDescriptor("source must be a ReferenceDescriptor")
        if self.source.kind not in {"material", "material_instance"}:
            raise InvalidDescriptor(
                f"inversion source kind must be material/material_instance, got {self.source.kind!r}"
            )
        _validate_package_path(self.target_package_path)
        if self.mode not in INVERSION_MODES:
            raise InvalidDescriptor(
                f"inversion mode {self.mode!r} is not one of {sorted(INVERSION_MODES)}"
            )
        if self.mode in {"vector_parameter", "scalar_parameter", "texture_swap"}:
            if not isinstance(self.parameter, str) or not self.parameter:
                raise InvalidDescriptor(f"mode {self.mode!r} requires a parameter name")
        elif self.parameter is not None and not isinstance(self.parameter, str):
            raise InvalidDescriptor("parameter must be a string or None")
        if not isinstance(self.preserve_alpha, bool):
            raise InvalidDescriptor("preserve_alpha must be a bool")
        if len(self.channels) != 3 or not all(isinstance(flag, bool) for flag in self.channels):
            raise InvalidDescriptor("channels must be three bools")
        if not isinstance(self.notes, str):
            raise InvalidDescriptor("notes must be a string")

    def invert(self, rgb: Sequence[float], *, alpha: float = 1.0) -> Tuple[float, float, float, float]:
        return invert_rgb(
            rgb,
            alpha=alpha,
            channels=self.channels,
            preserve_alpha=self.preserve_alpha,
        )

    def to_dict(self) -> dict:
        return {
            "source": self.source.to_dict(),
            "target_package_path": self.target_package_path,
            "mode": self.mode,
            "parameter": self.parameter,
            "preserve_alpha": self.preserve_alpha,
            "channels": list(self.channels),
            "notes": self.notes,
        }


@dataclass(frozen=True)
class CharacterEntry:
    """A catalog row: identity, display name and its asset bindings."""

    id: CharacterID
    display_name: str
    source: Optional[CharacterID] = None
    references: Tuple[ReferenceDescriptor, ...] = ()
    inversions: Tuple[MaterialInversionDescriptor, ...] = ()
    tags: Tuple[str, ...] = ()
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.id, CharacterID):
            raise InvalidDescriptor("id must be a CharacterID")
        if not isinstance(self.display_name, str) or not self.display_name.strip():
            raise InvalidDescriptor("display_name must be a non-empty string")
        if self.source is not None:
            if not isinstance(self.source, CharacterID):
                raise InvalidDescriptor("source must be a CharacterID or None")
            if self.source.variant != VANILLA:
                raise InvalidDescriptor("source must name a vanilla character")
            if self.source.namespace != self.id.namespace or self.source.moniker != self.id.moniker:
                raise InvalidDescriptor(
                    "source must share the entry namespace and moniker"
                )
        seen_roles = set()
        for reference in self.references:
            if not isinstance(reference, ReferenceDescriptor):
                raise InvalidDescriptor("references must contain ReferenceDescriptor values")
            if reference.role in seen_roles:
                raise InvalidDescriptor(f"duplicate reference role {reference.role!r}")
            seen_roles.add(reference.role)
        for inversion in self.inversions:
            if not isinstance(inversion, MaterialInversionDescriptor):
                raise InvalidDescriptor("inversions must contain MaterialInversionDescriptor values")
            if inversion.source.role not in seen_roles:
                raise InvalidDescriptor(
                    f"inversion source role {inversion.source.role!r} is not declared in references"
                )
        for tag in self.tags:
            if not isinstance(tag, str) or not tag:
                raise InvalidDescriptor("tags must be non-empty strings")
        if not isinstance(self.metadata, Mapping):
            raise InvalidDescriptor("metadata must be a mapping")
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))

    def reference(self, role: str) -> ReferenceDescriptor:
        for reference in self.references:
            if reference.role == role:
                return reference
        raise KeyError(f"character {self.id.key} has no reference role {role!r}")

    def to_dict(self) -> dict:
        return {
            "id": self.id.key,
            "display_name": self.display_name,
            "source": self.source.key if self.source else None,
            "references": [reference.to_dict() for reference in self.references],
            "inversions": [inversion.to_dict() for inversion in self.inversions],
            "tags": list(self.tags),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "CharacterEntry":
        return cls(
            id=CharacterID.coerce(data["id"]),
            display_name=data["display_name"],
            source=CharacterID.coerce(data["source"]) if data.get("source") else None,
            references=tuple(ReferenceDescriptor.from_dict(item) for item in data.get("references", ())),
            inversions=tuple(
                MaterialInversionDescriptor(
                    source=ReferenceDescriptor.from_dict(item["source"]),
                    target_package_path=item["target_package_path"],
                    mode=item.get("mode", "material_instance_swap"),
                    parameter=item.get("parameter"),
                    preserve_alpha=item.get("preserve_alpha", True),
                    channels=tuple(item.get("channels", (True, True, True))),
                    notes=item.get("notes", ""),
                )
                for item in data.get("inversions", ())
            ),
            tags=tuple(data.get("tags", ())),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True)
class CatalogReport:
    """Result of :meth:`CharacterCatalog.validate`."""

    missing_sources: Tuple[str, ...] = ()
    inversion_source_missing: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not (self.missing_sources or self.inversion_source_missing)


class CharacterCatalog:
    """Insertion-ordered character registry with no hard cap.

    The catalog intentionally has no maximum size.  It is a plain ``dict`` keyed
    by the canonical id string, so registration and lookup are O(1) and a mod
    can append any number of entries.  :meth:`build_default_roster` happens to
    seed 12, but that is data, not a limit.
    """

    def __init__(self, namespace: str = DEFAULT_NAMESPACE) -> None:
        _validate_namespace(namespace)
        self.namespace = namespace
        self._entries: dict[str, CharacterEntry] = {}

    def register(self, entry: CharacterEntry, *, replace: bool = False) -> CharacterEntry:
        if not isinstance(entry, CharacterEntry):
            raise InvalidDescriptor("register expects a CharacterEntry")
        if entry.id.namespace != self.namespace:
            raise InvalidDescriptor(
                f"entry namespace {entry.id.namespace!r} does not match catalog {self.namespace!r}"
            )
        key = entry.id.key
        if key in self._entries and not replace:
            raise DuplicateCharacterID(f"character {key} is already registered")
        self._entries[key] = entry
        return entry

    def register_many(self, entries: Iterable[CharacterEntry], *, replace: bool = False) -> None:
        staged = list(entries)
        # Validate the whole batch before touching the catalog so a failure
        # cannot leave a half-registered roster.
        seen = {} if replace else dict(self._entries)
        for entry in staged:
            if not isinstance(entry, CharacterEntry):
                raise InvalidDescriptor("register_many expects CharacterEntry values")
            if entry.id.namespace != self.namespace:
                raise InvalidDescriptor(
                    f"entry namespace {entry.id.namespace!r} does not match catalog {self.namespace!r}"
                )
            key = entry.id.key
            if key in seen and not replace:
                raise DuplicateCharacterID(f"character {key} is already registered")
            seen[key] = entry
        for entry in staged:
            self._entries[entry.id.key] = entry

    def get(self, character: "CharacterID | str") -> CharacterEntry:
        key = CharacterID.coerce(character).key
        try:
            return self._entries[key]
        except KeyError:
            raise UnknownCharacterID(f"character {key} is not registered") from None

    def try_get(self, character: "CharacterID | str") -> Optional[CharacterEntry]:
        try:
            return self.get(character)
        except UnknownCharacterID:
            return None

    def __contains__(self, character: object) -> bool:
        try:
            key = CharacterID.coerce(character).key  # type: ignore[arg-type]
        except (InvalidCharacterID, TypeError):
            return False
        return key in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def __iter__(self) -> Iterator[CharacterEntry]:
        return iter(self._entries.values())

    def ids(self) -> Tuple[CharacterID, ...]:
        return tuple(entry.id for entry in self._entries.values())

    def by_variant(self, variant: str) -> Tuple[CharacterEntry, ...]:
        return tuple(entry for entry in self._entries.values() if entry.id.variant == variant)

    def vanilla(self) -> Tuple[CharacterEntry, ...]:
        return self.by_variant(VANILLA)

    def inverted(self) -> Tuple[CharacterEntry, ...]:
        return self.by_variant(INVERTED)

    def source_of(self, character: "CharacterID | str") -> CharacterEntry:
        entry = self.get(character)
        if entry.source is None:
            raise UnknownCharacterID(f"character {entry.id.key} has no source")
        return self.get(entry.source)

    def validate(self) -> CatalogReport:
        missing_sources = []
        inversion_source_missing = []
        for entry in self._entries.values():
            if entry.id.variant == INVERTED:
                if entry.source is None:
                    missing_sources.append(entry.id.key)
                elif self.try_get(entry.source) is None:
                    missing_sources.append(entry.id.key)
            source_entry = self.try_get(entry.source) if entry.source is not None else None
            for inversion in entry.inversions:
                if source_entry is None:
                    inversion_source_missing.append(f"{entry.id.key}:{inversion.source.role}")
                    continue
                source_roles = {
                    reference.role: reference.package_path for reference in source_entry.references
                }
                if source_roles.get(inversion.source.role) != inversion.source.package_path:
                    inversion_source_missing.append(f"{entry.id.key}:{inversion.source.role}")
        return CatalogReport(
            missing_sources=tuple(missing_sources),
            inversion_source_missing=tuple(inversion_source_missing),
        )


# --------------------------------------------------------------------------
# Default roster seed
# --------------------------------------------------------------------------

# moniker, display code, portrait asset, select voice cue, observed mesh asset.
# Portraits and voice cues are exact strings from the UI package NameMap; the
# mesh rows exist only for the two characters whose mesh packages were
# extracted (`aa_actor_2/01_aya_06` and `aa_actor_2/02_mmj_02`).
DEFAULT_ROSTER: Tuple[Tuple[str, str, str, str, Optional[str]], ...] = (
    (
        "aya",
        "AYA",
        "/Game/RoboBars/Textures/new/character_select/UI_S_01_aya",
        "/Game/player_character_BP/z_sound_CV/01_AYA/AYA_CHOOSE_1_Cue1",
        "/Game/AA_actor_2/01_aya_06/aya_08_mesh",
    ),
    (
        "mmj",
        "MMJ",
        "/Game/RoboBars/Textures/new/character_select/UI_S_02_mmj",
        "/Game/player_character_BP/z_sound_CV/02_MMJ/MOMIJI_CHOOSE_1_Cue1",
        "/Game/AA_actor_2/02_mmj_02/mmj_01_mesh",
    ),
    (
        "nue",
        "NUE",
        "/Game/RoboBars/Textures/new/character_select/UI_S_03_nue",
        "/Game/player_character_BP/z_sound_CV/03_NUE/NUE_CHOOSE_1_Cue1",
        None,
    ),
    (
        "res",
        "RES",
        "/Game/RoboBars/Textures/new/character_select/UI_S_04_res",
        "/Game/player_character_BP/z_sound_CV/04_RES/REISEN_CHOOSE_1_Cue1",
        None,
    ),
    (
        "ten",
        "TEN",
        "/Game/RoboBars/Textures/new/character_select/UI_S_05_ten",
        "/Game/player_character_BP/z_sound_CV/05_TEN/TENSHI_CHOOSE_1_Cue1",
        None,
    ),
    (
        "yuk",
        "YUK",
        "/Game/RoboBars/Textures/new/character_select/UI_S_06_yuk",
        "/Game/player_character_BP/z_sound_CV/06_YUK/YUUKA_CHOOSE_1_Cue1",
        None,
    ),
)

_COLOR_MATERIAL = "/Game/AA_actor_2/character_material/002_pure_color_main/M_002_pure_color_texture_main"


def _object_name(package_path: str) -> str:
    return package_path.rsplit("/", 1)[-1]


def _vanilla_entry(namespace: str, moniker: str, display: str, portrait: str, voice: str, mesh: Optional[str]) -> CharacterEntry:
    references = [
        ReferenceDescriptor(
            role="portrait",
            package_path=portrait,
            kind="texture",
            object_name=_object_name(portrait),
            notes="observed in UI_main_character_select NameMap",
        ),
        ReferenceDescriptor(
            role="voice",
            package_path=voice,
            kind="sound",
            object_name=_object_name(voice),
            notes="observed character-select voice cue",
        ),
        ReferenceDescriptor(
            role="material",
            package_path=_COLOR_MATERIAL,
            kind="material",
            object_name=_object_name(_COLOR_MATERIAL),
            required=False,
            notes="observed pure-colour character material; inversion source",
        ),
    ]
    if mesh is not None:
        references.append(
            ReferenceDescriptor(
                role="mesh",
                package_path=mesh,
                kind="skeletal_mesh",
                object_name=_object_name(mesh),
                notes="mesh package observed in the domestic extract",
            )
        )
    return CharacterEntry(
        id=CharacterID(namespace=namespace, variant=VANILLA, moniker=moniker),
        display_name=display,
        references=tuple(references),
        tags=("vanilla", "roster6"),
        metadata={"source": "domestic-build"},
    )


def _inverted_entry(namespace: str, moniker: str, display: str, portrait: str, voice: str) -> CharacterEntry:
    material_source = ReferenceDescriptor(
        role="material",
        package_path=_COLOR_MATERIAL,
        kind="material",
        object_name=_object_name(_COLOR_MATERIAL),
        notes="inversion source observed in the domestic extract",
    )
    target = f"/Game/MCPGenerated/FrameworkP0/Materials/MI_{moniker}_inverted"
    inversion = MaterialInversionDescriptor(
        source=material_source,
        target_package_path=target,
        mode="material_instance_swap",
        parameter=None,
        preserve_alpha=True,
        notes="colour inversion applied by the mod-owned material instance",
    )
    references = (
        ReferenceDescriptor(
            role="portrait",
            package_path=portrait,
            kind="texture",
            object_name=_object_name(portrait),
            required=False,
            notes="reuses the vanilla portrait until an inverted one exists",
        ),
        ReferenceDescriptor(
            role="voice",
            package_path=voice,
            kind="sound",
            object_name=_object_name(voice),
            required=False,
            notes="reuses the vanilla select cue",
        ),
        material_source,
    )
    return CharacterEntry(
        id=CharacterID(namespace=namespace, variant=INVERTED, moniker=moniker),
        display_name=f"{display} (Inverted)",
        source=CharacterID(namespace=namespace, variant=VANILLA, moniker=moniker),
        references=references,
        inversions=(inversion,),
        tags=("inverted", "roster6"),
        metadata={"source": "derived", "material_mode": "material_instance_swap"},
    )


def build_default_roster(namespace: str = DEFAULT_NAMESPACE) -> CharacterCatalog:
    """Return the 6 vanilla + 6 inverted default catalog (12 entries).

    Six is roster data observed in the build, not a registry limit.  Callers may
    add any number of further entries afterwards.
    """

    catalog = CharacterCatalog(namespace)
    for moniker, display, portrait, voice, mesh in DEFAULT_ROSTER:
        catalog.register(_vanilla_entry(namespace, moniker, display, portrait, voice, mesh))
    for moniker, display, portrait, voice, _mesh in DEFAULT_ROSTER:
        catalog.register(_inverted_entry(namespace, moniker, display, portrait, voice))
    return catalog
