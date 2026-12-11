"""Offline declarative WeaponFramework v0.2. NOT a game runtime adapter.

v0.2 adds the build-time extension surface shared by the R7 weapon Mods:

* ``Origin`` records which stable Mod/artifact declared a registration.
* ``AssetOperation`` is a declarative, fail-closed delta against one cooked
  asset (logical table key or full package path), with an original-asset SHA
  baseline and explicit merge semantics.
* ``UIExtension`` describes a new selectable gun / attachment picker entry.
* ``WeaponRegistry`` keeps the v0.1 planning behaviour and adds validation,
  provenance and deterministic operation ordering.

Nothing in this module writes Pak files, reads the game, or claims runtime
availability.  It is a contract layer consumed by ``sdk.weapon_extension_sdk``
and the central R7 merger.
"""
from __future__ import annotations
from dataclasses import asdict, dataclass, field as _dc_field
import hashlib
import json
import math
import re
from typing import Any, Callable

IDENTIFIER = re.compile(r"^[a-z0-9][a-z0-9._-]{2,127}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")

ASSET_OPERATIONS = frozenset({
    "insert-row",
    "clone-row",
    "set-field",
    "add-field",
    "multiply-field",
    "append-array",
    "enum-insert",
    "replace-asset",
})
MERGE_SEMANTICS = frozenset({"exclusive", "identical", "add", "multiply", "append"})
EXTENSION_STATUSES = frozenset({
    "OFFLINE_PLAN",
    "COOKED_STATIC_PASS",
    "PUBLISHED_GAME_PASS",
    "BLOCKED",
})
UI_KINDS = frozenset({"weapon", "attachment"})


class WeaponError(ValueError):
    pass


@dataclass(frozen=True)
class Weapon:
    id: str
    owner: str
    properties: dict[str, Any]
    category: str = "unknown"
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Attachment:
    id: str
    owner: str
    slot: str
    supports: tuple[str, ...]
    excludes: tuple[str, ...] = ()
    properties: dict[str, Any] = _dc_field(default_factory=dict)


@dataclass(frozen=True)
class Change:
    mod: str
    weapon: str
    field: str
    operation: str
    value: Any
    conflict_group: str | None = None


@dataclass(frozen=True)
class Origin:
    """Provenance for one loaded Mod implementation."""

    mod: str
    version: str = "0.0.0"
    build: str | None = None
    artifact_sha256: str | None = None
    descriptor_sha256: str | None = None
    module_path: str | None = None
    descriptor_source: str = "module"


@dataclass(frozen=True)
class AssetOperation:
    """One declarative delta against a cooked asset.

    ``asset`` is a logical key (for example ``gun_data``) or a full cooked
    package path.  ``mod`` owns the operation; the central merger refuses to
    let a later Mod silently overwrite an earlier field ("last Pak wins").
    """

    mod: str
    asset: str
    op: str
    row: str | None = None
    field: str | None = None
    value: Any = None
    source_sha256: str | None = None
    merge: str = "exclusive"
    precondition: dict[str, Any] = _dc_field(default_factory=dict)
    origin: str = "module"
    status: str = "OFFLINE_PLAN"
    detail: dict[str, Any] = _dc_field(default_factory=dict)


@dataclass(frozen=True)
class UIExtension:
    """A picker/UI registration for a new gun or attachment."""

    mod: str
    kind: str
    registration_id: str
    weapon_id: str | None = None
    attachment_id: str | None = None
    display_cn: str = ""
    display_en: str = ""
    gun_type: int | None = None
    data_row: int | None = None
    select_row: int | None = None
    slot: int | None = None
    target_gun_type: int | None = None
    attach_row: int | None = None
    priority: int = 0
    status: str = "OFFLINE_PLAN"
    detail: dict[str, Any] = _dc_field(default_factory=dict)


class WeaponRegistry:
    def __init__(self):
        self.weapons: dict[str, Weapon] = {}
        self.attachments: dict[str, Attachment] = {}
        self.changes: list[Change] = []
        self.behaviors: list[dict] = []
        self.origins: dict[str, Origin] = {}
        self.asset_operations: list[AssetOperation] = []
        self.ui_extensions: list[UIExtension] = []
        self.source_sha_resolver: Callable[[str], str] | None = None

    @staticmethod
    def _id(value: str):
        if not isinstance(value, str) or IDENTIFIER.fullmatch(value) is None:
            raise WeaponError(f"Invalid stable ID: {value!r}")

    def register_weapon(self, weapon: Weapon):
        self._id(weapon.id)
        self._id(weapon.owner)
        if weapon.id in self.weapons:
            raise WeaponError("Duplicate WeaponID " + weapon.id)
        self.weapons[weapon.id] = weapon

    def register_attachment(self, attachment: Attachment):
        self._id(attachment.id)
        self._id(attachment.owner)
        if attachment.id in self.attachments:
            raise WeaponError("Duplicate AttachmentID " + attachment.id)
        self.attachments[attachment.id] = attachment

    def register_origin(self, origin: Origin):
        self._id(origin.mod)
        if origin.artifact_sha256 is not None and SHA256.fullmatch(origin.artifact_sha256) is None:
            raise WeaponError(f"Invalid artifact SHA256 for {origin.mod}")
        if origin.descriptor_sha256 is not None and SHA256.fullmatch(origin.descriptor_sha256) is None:
            raise WeaponError(f"Invalid descriptor SHA256 for {origin.mod}")
        if origin.mod in self.origins:
            raise WeaponError("Duplicate Origin " + origin.mod)
        self.origins[origin.mod] = origin

    def set_source_sha_resolver(self, resolver: Callable[[str], str] | None):
        self.source_sha_resolver = resolver

    def source_sha(self, asset: str) -> str:
        if self.source_sha_resolver is None:
            raise WeaponError("No original-asset SHA resolver is attached to this registry")
        digest = self.source_sha_resolver(asset)
        if not isinstance(digest, str) or SHA256.fullmatch(digest) is None:
            raise WeaponError(f"Original-asset SHA resolver returned an invalid digest for {asset!r}")
        return digest

    def register_asset_operation(self, operation: AssetOperation):
        self._id(operation.mod)
        if not isinstance(operation.asset, str) or not operation.asset.strip():
            raise WeaponError("AssetOperation.asset must be a non-empty logical key or package path")
        if operation.op not in ASSET_OPERATIONS:
            raise WeaponError(f"Unsupported asset operation {operation.op!r}")
        if operation.merge not in MERGE_SEMANTICS:
            raise WeaponError(f"Unsupported merge semantics {operation.merge!r}")
        if operation.source_sha256 is not None and SHA256.fullmatch(operation.source_sha256) is None:
            raise WeaponError(f"Invalid source SHA256 for {operation.mod} {operation.asset}")
        if operation.status not in EXTENSION_STATUSES:
            raise WeaponError(f"Unknown extension status {operation.status!r}")
        if operation.op in {"insert-row", "clone-row"} and not operation.row:
            raise WeaponError(f"{operation.op} requires a target row")
        if operation.op in {"set-field", "add-field", "multiply-field", "append-array"}:
            if not operation.row or not operation.field:
                raise WeaponError(f"{operation.op} requires row and field")
        if operation.op in {"add-field", "multiply-field"}:
            if operation.merge not in {"add", "multiply"}:
                raise WeaponError(f"{operation.op} must use matching merge semantics")
        if operation.op == "append-array" and operation.merge != "append":
            raise WeaponError("append-array must use merge='append'")
        if operation.op == "clone-row" and not isinstance(operation.value, dict):
            raise WeaponError("clone-row value must be an object with from/overrides")
        if operation.op == "enum-insert" and not isinstance(operation.value, dict):
            raise WeaponError("enum-insert value must be an object with member/value")
        for key in ("absent", "rowAbsent", "rowPresent", "equals", "notEquals"):
            if key in operation.precondition and not isinstance(
                operation.precondition[key], (str, int, float, bool, type(None))
            ):
                raise WeaponError(f"Unsupported precondition value for {key!r}")
        identity = (
            operation.asset.casefold(),
            operation.row,
            operation.field,
            operation.op,
        )
        for existing in self.asset_operations:
            if existing.mod != operation.mod:
                continue
            other = (
                existing.asset.casefold(),
                existing.row,
                existing.field,
                existing.op,
            )
            if other != identity:
                continue
            if (
                existing.value == operation.value
                and existing.merge == operation.merge
                and existing.precondition == operation.precondition
            ):
                return
            raise WeaponError(
                f"Conflicting asset operations in {operation.mod}: "
                f"{operation.asset}.{operation.row}.{operation.field} ({operation.op})"
            )
        self.asset_operations.append(operation)

    def register_ui_extension(self, extension: UIExtension):
        self._id(extension.mod)
        self._id(extension.registration_id)
        if extension.kind not in UI_KINDS:
            raise WeaponError(f"Unknown UI extension kind {extension.kind!r}")
        if extension.kind == "weapon" and not extension.weapon_id:
            raise WeaponError("Weapon UI extension requires weapon_id")
        if extension.kind == "attachment" and not extension.attachment_id:
            raise WeaponError("Attachment UI extension requires attachment_id")
        if extension.weapon_id:
            self._id(extension.weapon_id)
        if extension.attachment_id:
            self._id(extension.attachment_id)
        if extension.status not in EXTENSION_STATUSES:
            raise WeaponError(f"Unknown extension status {extension.status!r}")
        for name in ("gun_type", "data_row", "select_row", "slot", "target_gun_type", "attach_row"):
            value = getattr(extension, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                raise WeaponError(f"{name} must be a non-negative integer")
        for existing in self.ui_extensions:
            if existing.kind == extension.kind:
                identifier = extension.weapon_id or extension.attachment_id
                other = existing.weapon_id or existing.attachment_id
                if identifier == other:
                    raise WeaponError(f"Duplicate UI registration {extension.kind} {identifier}")
            if existing.mod == extension.mod and existing.registration_id == extension.registration_id:
                raise WeaponError("Duplicate UI registration id " + extension.registration_id)
        self.ui_extensions.append(extension)

    def inferred_ui_extensions(self) -> list[UIExtension]:
        """Infer picker entries from v0.1 Weapon/Attachment registrations."""
        entries: list[UIExtension] = []
        explicit_weapons = {entry.weapon_id for entry in self.ui_extensions if entry.kind == "weapon"}
        explicit_attachments = {entry.attachment_id for entry in self.ui_extensions if entry.kind == "attachment"}
        for weapon in sorted(self.weapons.values(), key=lambda item: item.id):
            if weapon.owner == "game.vanilla" or weapon.id in explicit_weapons:
                continue
            props = weapon.properties
            entries.append(
                UIExtension(
                    mod=weapon.owner,
                    kind="weapon",
                    registration_id="ui.weapon." + weapon.id,
                    weapon_id=weapon.id,
                    display_cn=str(props.get("display_cn", props.get("displayCN",
                                    props.get("displayName", weapon.id)))),
                    display_en=str(props.get("display_en", props.get("displayEN", weapon.id))),
                    gun_type=props.get("gun_type", props.get("gunType")),
                    data_row=props.get("data_row", props.get("dataRow", props.get("dataTableRow"))),
                    select_row=props.get("select_row", props.get("selectRow")),
                    priority=int(props.get("ui_priority", props.get("uiPriority", 0))),
                    status=str(props.get("status", "OFFLINE_PLAN")),
                    detail={"category": weapon.category, "tags": list(weapon.tags),
                            "weaponProperties": dict(props)},
                )
            )
        for attachment in sorted(self.attachments.values(), key=lambda item: item.id):
            if attachment.owner == "game.vanilla" or attachment.id in explicit_attachments:
                continue
            props = attachment.properties
            entries.append(
                UIExtension(
                    mod=attachment.owner,
                    kind="attachment",
                    registration_id="ui.attachment." + attachment.id,
                    attachment_id=attachment.id,
                    display_cn=str(props.get("display_cn", props.get("displayCN",
                                    props.get("displayName", attachment.id)))),
                    display_en=str(props.get("display_en", props.get("displayEN", attachment.id))),
                    slot=props.get("slot_index", props.get("slotIndex")),
                    target_gun_type=props.get("target_gun_type", props.get("targetGunType")),
                    attach_row=props.get("attach_row", props.get("attachRow")),
                    priority=int(props.get("ui_priority", props.get("uiPriority", 0))),
                    status=str(props.get("status", "OFFLINE_PLAN")),
                    detail={"slot": attachment.slot, "supports": list(attachment.supports),
                            "attachmentProperties": dict(props)},
                )
            )
        return entries

    def compatible(self, weapon_id: str, attachment_id: str) -> tuple[bool, str]:
        weapon = self.weapons[weapon_id]
        attachment = self.attachments[attachment_id]
        if attachment.slot not in weapon.properties.get("slots", ()):
            return False, "missing-slot"
        if attachment.supports and not set(attachment.supports).intersection(weapon.tags):
            return False, "required-tag-missing"
        if set(attachment.excludes).intersection(weapon.tags):
            return False, "excluded-weapon-tag"
        return True, "compatible"

    def register_change(self, change: Change):
        self._id(change.mod)
        if change.weapon not in self.weapons:
            raise WeaponError(f"Unknown weapon {change.weapon}")
        if change.operation not in {"Set", "Add", "Multiply", "Replace"}:
            raise WeaponError(f"Unsupported operation {change.operation}")
        if change.operation in {"Add", "Multiply"}:
            if isinstance(change.value, bool) or not isinstance(change.value, (int,float)) or not math.isfinite(change.value):
                raise WeaponError("Nonfinite or non-numeric patch")
        self.changes.append(change)

    def register_behavior(self, mod: str, weapon: str, behavior_id: str, *, adapter: str, status: str):
        self._id(mod)
        self._id(behavior_id)
        if weapon not in self.weapons:
            raise WeaponError("Unknown weapon")
        if status not in {"static-verified", "runtime-verified", "blocked", "hypothesis"}:
            raise WeaponError("Unknown verification status")
        self.behaviors.append({"mod":mod,"weapon":weapon,"id":behavior_id,"adapter":adapter,"status":status})

    def plan(self, *, enabled: set[str], owners: dict[str,str] | None = None) -> dict:
        owners = owners or {}
        by_group: dict[str, set[str]] = {}
        for patch in self.changes:
            if patch.mod in enabled and patch.conflict_group:
                by_group.setdefault(patch.conflict_group, set()).add(patch.mod)
        losers: set[str] = set()
        for group, contenders in sorted(by_group.items()):
            if len(contenders) <= 1:
                continue
            winner = owners.get(group)
            if winner not in contenders:
                raise WeaponError(f"Explicit winner needed for {group}: {sorted(contenders)}")
            losers.update(contenders - {winner})
        # A losing Mod must contribute NO registrations, behavior changes or patches.
        active = enabled - losers
        for item in self.behaviors:
            if item["mod"] in losers:
                raise WeaponError("Disabled conflict loser appears in behavior plan")
        for item in self.weapons.values():
            if item.owner in losers:
                raise WeaponError("A conflicting loser registers a new weapon; resolve at full-mod granularity")
        for item in self.asset_operations:
            if item.mod in losers:
                raise WeaponError("A conflicting loser registers asset operations; resolve at full-mod granularity")
        for item in self.ui_extensions:
            if item.mod in losers:
                raise WeaponError("A conflicting loser registers UI entries; resolve at full-mod granularity")
        effects: dict[str, dict] = {}
        provenance: dict[str, dict] = {}
        blocked: list[dict] = []
        for wid, weapon in sorted(self.weapons.items()):
            if weapon.owner not in active and weapon.owner != "game.vanilla":
                continue
            effects[wid] = dict(weapon.properties)
            provenance[wid] = {}
        grouped: dict[tuple[str,str], list[Change]] = {}
        for ch in self.changes:
            if ch.mod in active and ch.weapon in effects:
                grouped.setdefault((ch.weapon,ch.field),[]).append(ch)
        for (wid,field), patches in sorted(grouped.items()):
            mods = set(p.mod for p in patches)
            if len(mods) > 1:
                raise WeaponError(f"Same-field ambiguity: {wid}.{field} by {sorted(mods)}")
            baseline = effects[wid].get(field)
            for patch in patches:
                if baseline is None:
                    blocked.append({"mod":patch.mod,"weapon":wid,"field":field,
                                    "reason":"unverified game field / original value"})
                    continue
                if patch.operation in {"Add","Multiply"} and (isinstance(baseline, bool) or not isinstance(baseline,(float,int))):
                    raise WeaponError(f"Numeric patch on nonnumeric field {wid}.{field}")
                if patch.operation in {"Set","Replace"}:
                    baseline = patch.value
                elif patch.operation == "Add":
                    baseline += patch.value
                elif patch.operation == "Multiply":
                    baseline *= patch.value
                provenance[wid][field] = patch.mod
            if baseline is not None:
                effects[wid][field] = baseline
        behavior_plan = sorted((b for b in self.behaviors if b["mod"] in active),key=lambda b:(b["weapon"],b["id"],b["mod"]))
        blocked.extend({"mod":b["mod"],"weapon":b["weapon"],"behavior":b["id"],"reason":"requires native game runtime test"}
                       for b in behavior_plan if b["status"] != "runtime-verified")
        operations = sorted(
            (op for op in self.asset_operations if op.mod in active),
            key=lambda op: (op.asset.casefold(), op.row or "", op.field or "", op.op, op.mod,
                            json.dumps(op.value, sort_keys=True, ensure_ascii=False, default=str)),
        )
        ui_entries = sorted(
            (entry for entry in [*self.ui_extensions, *self.inferred_ui_extensions()] if entry.mod in active),
            key=lambda entry: (entry.kind, entry.priority, entry.weapon_id or entry.attachment_id or "", entry.mod),
        )
        result = {"schema":"weaponframework-offline-v0.2","activeMods":sorted(active),
                  "disabledMods":sorted(losers),"owners":dict(sorted(owners.items())),
                  "effectiveProperties":effects,"propertyOwners":provenance,
                  "behaviors":behavior_plan,"blocked":blocked,
                  "origins":{mod_id: _origin_dict(origin) for mod_id, origin in sorted(self.origins.items())},
                  "assetOperations":[_operation_dict(op) for op in operations],
                  "uiExtensions":[_ui_extension_dict(entry) for entry in ui_entries],
                  "statuses":{"OFFLINE_PLAN":True,"COOKED_STATIC_PASS":False,"PUBLISHED_GAME_PASS":False},
                  "runtimeRegistrationAvailable":False,
                  "cookedAssetOutputAvailable":False}
        result["fingerprint"] = hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        return result


def _origin_dict(origin: Origin) -> dict:
    return asdict(origin)


def _operation_dict(operation: AssetOperation) -> dict:
    return asdict(operation)


def _ui_extension_dict(entry: UIExtension) -> dict:
    return asdict(entry)


def baseline_registry() -> WeaponRegistry:
    reg = WeaponRegistry()
    reg.register_weapon(Weapon("game.camera","game.vanilla",
        {"damage":500.0,"rangeCm":900.0,"attackAngleDegrees":None,"automatic":False,
         "shootingIntervalSeconds":0.5,"slots":[]},category="camera",tags=("camera",)))
    reg.register_weapon(Weapon("game.pistol_light","game.vanilla",
        {"damage":375.0,"rangeCm":1600.0,"automatic":False,
         "shootingIntervalSeconds":0.2,"slots":["magazine","sight"]},
        category="pistol",tags=("pistol","light")))
    reg.register_change(Change("test.camera.a","game.camera","damage","Multiply",2.0,"test.camera.scheme"))
    reg.register_change(Change("test.camera.a","game.camera","rangeCm","Add",500.0,"test.camera.scheme"))
    reg.register_change(Change("test.camera.a","game.camera","attackAngleDegrees","Multiply",1.25,"test.camera.scheme"))
    reg.register_change(Change("test.camera.b","game.camera","damage","Multiply",1.5,"test.camera.scheme"))
    reg.register_change(Change("test.camera.b","game.camera","rangeCm","Add",1000.0,"test.camera.scheme"))
    reg.register_change(Change("test.pistol.c","game.pistol_light","automatic","Set",True))
    reg.register_behavior("test.camera.d","game.camera","test.camera.hold_repeat",adapter="UNVERIFIED_CAMERA_INPUT_HOOK",status="blocked")
    return reg
