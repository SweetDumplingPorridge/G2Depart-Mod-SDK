"""Versioned author contract for Pawn-scoped Unreal Blueprint components."""
from __future__ import annotations

import re

from .asset_namespace import asset_namespace
from .content_lock import ContentID, WORLD_STATE_LIMIT

EXTENSION = 'g2runtime'
TARGETS = ('player', 'companion')
WORLD_STATE_LOADED = 'world-state.loaded'
DAILY_STAGE = 'daily.stage'
DAILY_LIFECYCLE = 'daily.lifecycle'
CHARACTER_SKILL = 'character.skill'
CHARACTER_ROLL_REQUEST = 'character.roll-request'
CHARACTER_LOCOMOTION_INPUT = 'character.locomotion-input'
CHARACTER_MOVEMENT_SPEED = 'character.movement-speed'
CHARACTER_ACTION_STATE = 'character.action-state'
CHARACTER_DOT_CLEANSE = 'character.dot-cleanse-request'
CHARACTER_RECOVERY = 'character.recovery-request'
STAMINA_RECOVERY_DELAY = 'character.stamina-recovery-delay'
STAMINA_COST = 'stamina.cost'
SPRINT_HEALTH_RATIO = 'stamina.sprint-health-ratio'
TALENT_LEVEL = 'talent.level'
RESEARCH_REQUEST = 'economy.research-request'
CHARACTER_EVENTS = {CHARACTER_SKILL: 'skill handler', STAMINA_RECOVERY_DELAY: 'stamina delay handler',
                    CHARACTER_ROLL_REQUEST: 'roll request handler',
                    CHARACTER_LOCOMOTION_INPUT: 'locomotion input handler',
                    CHARACTER_MOVEMENT_SPEED: 'movement speed handler',
                    CHARACTER_ACTION_STATE: 'action state listener',
                    CHARACTER_DOT_CLEANSE: 'damage-over-time cleanse handler'}
WEAPON_CAN_FIRE = 'weapon.can-fire'
WEAPON_TRACE = 'weapon.trace'
WEAPON_RELOAD_STARTED = 'weapon.reload-started'
WEAPON_RELOAD_COMMITTED = 'weapon.reload-committed'
WEAPON_FIRE_ON_RELEASE = 'weapon.fire-on-release'
WEAPON_EVENTS = {WEAPON_TRACE: 'trace handler', WEAPON_CAN_FIRE: 'fire authorization handler',
                 WEAPON_RELOAD_STARTED: 'reload-started listener',
                 WEAPON_RELOAD_COMMITTED: 'reload-committed listener', WEAPON_FIRE_ON_RELEASE: 'release handler'}
GAMEPLAY_EVENTS = {
    'fire.pressed': 'G2SDK_OnFirePressed',
    'fire.released': 'G2SDK_OnFireReleased',
    'damage.authorize': 'G2SDKCanReceiveDamage',
    'damage.dot-authorize': 'G2SDKCanReceiveDot',
    'damage.settlement-authorize': 'G2SDKCanCommitDamage',
    'damage.before': 'G2SDKDamageBefore',
    'kill.confirmed': 'G2SDKKillConfirmed',
    'consumable.effect-applied': 'G2SDKConsumableEffectApplied',
    DAILY_STAGE: 'G2SDKShouldAdvanceDailyStage',
    DAILY_LIFECYCLE: 'G2SDKDailyLifecycle',
    CHARACTER_SKILL: 'G2SDKActivateCharacterSkill',
    CHARACTER_ROLL_REQUEST: 'G2SDKHandleRollRequest',
    CHARACTER_LOCOMOTION_INPUT: 'G2SDKHandleLocomotionInput',
    CHARACTER_MOVEMENT_SPEED: 'G2SDKGetMovementSpeedMultiplier',
    CHARACTER_ACTION_STATE: 'G2SDKOnCharacterActionState',
    CHARACTER_DOT_CLEANSE: 'G2SDKRequestDotCleanse',
    CHARACTER_RECOVERY: 'G2SDKRequestCharacterRecovery',
    STAMINA_RECOVERY_DELAY: 'G2SDKModifyStaminaRecoveryDelay',
    STAMINA_COST: 'G2SDKModifyStaminaCost',
    SPRINT_HEALTH_RATIO: 'G2SDKGetSprintHealthRatio',
    TALENT_LEVEL: 'G2SDKOnTalentLevel',
    RESEARCH_REQUEST: 'G2SDKRequestResearchPoints',
    WEAPON_CAN_FIRE: 'G2SDKCanFireWeapon',
    WEAPON_TRACE: 'G2SDKHandleWeaponTrace',
    WEAPON_RELOAD_STARTED: 'G2SDKWeaponReloadStarted',
    WEAPON_RELOAD_COMMITTED: 'G2SDKWeaponReloadCommitted',
    WEAPON_FIRE_ON_RELEASE: 'G2SDKShouldFireOnRelease',
    WORLD_STATE_LOADED: 'G2SDKWorldStateLoaded',
}
GAMEPLAY_INPUTS = {
    'damage.authorize': (('BaseDamage', 'float'), ('DamageCauser', 'Actor'),
                         ('DamageType', 'DamageType'), ('Channel', 'byte'),
                         ('Health', 'float'), ('MaxHealth', 'float')),
    'damage.dot-authorize': (('TickDamage', 'float'), ('DamageCauser', 'Actor'),
                             ('DamageType', 'DamageType'), ('Health', 'float'), ('MaxHealth', 'float')),
    'damage.settlement-authorize': (('HealthBefore', 'float'), ('HealthAfter', 'float'),
                                    ('ArmorBefore', 'float'), ('ArmorAfter', 'float'),
                                    ('ShieldBefore', 'float'), ('ShieldAfter', 'float'),
                                    ('DamageCauser', 'Actor'), ('DamageType', 'DamageType')),
    'damage.before': (('BaseDamage', 'float'), ('DamageCauser', 'Actor'),
                      ('DamageType', 'DamageType'), ('Channel', 'byte')),
    'kill.confirmed': (('Victim', 'Actor'), ('EnemyRow', 'int'),
                       ('DamageAmount', 'float'), ('DamageType', 'DamageType')),
    'consumable.effect-applied': (('Kind', 'byte'),),
    DAILY_STAGE: (('QuestId', 'string'), ('CurrentStage', 'int'), ('StageCount', 'int')),
    DAILY_LIFECYCLE: (('QuestId', 'string'), ('Transition', 'byte')),
    CHARACTER_SKILL: (('CharacterId', 'string'), ('Slot', 'byte')),
    CHARACTER_ROLL_REQUEST: (('CharacterId', 'string'), ('MoveForward', 'float'), ('MoveRight', 'float'),
                             ('IsSprinting', 'bool')),
    CHARACTER_LOCOMOTION_INPUT: (('CharacterId', 'string'), ('Action', 'string'), ('MoveForward', 'float'),
                                 ('MoveRight', 'float'), ('IsSprinting', 'bool')),
    CHARACTER_MOVEMENT_SPEED: (('CharacterId', 'string'),),
    CHARACTER_ACTION_STATE: (('CharacterId', 'string'), ('State', 'int')),
    CHARACTER_DOT_CLEANSE: (('CharacterId', 'string'),),
    CHARACTER_RECOVERY: (('Resource', 'byte'), ('Current', 'float'), ('Maximum', 'float')),
    STAMINA_RECOVERY_DELAY: (('CharacterId', 'string'), ('Seconds', 'float'),
                             ('Current', 'float'), ('Maximum', 'float')),
    STAMINA_COST: (('Kind', 'byte'), ('Cost', 'float'), ('Current', 'float'),
                   ('Maximum', 'float'), ('Continuous', 'bool')),
    SPRINT_HEALTH_RATIO: (('Current', 'float'), ('Maximum', 'float'),
                         ('Health', 'float'), ('MaxHealth', 'float')),
    TALENT_LEVEL: (('TalentId', 'string'), ('Level', 'int')),
    WEAPON_CAN_FIRE: (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoInMagazine', 'int')),
    WEAPON_TRACE: (('WeaponSlot', 'int'), ('GunDataRow', 'int')),
    WEAPON_RELOAD_STARTED: (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoInMagazine', 'int')),
    WEAPON_RELOAD_COMMITTED: (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoBefore', 'int'),
                              ('AmmoInMagazine', 'int'), ('AmmoInReserve', 'int')),
    WEAPON_FIRE_ON_RELEASE: (('WeaponSlot', 'int'), ('GunDataRow', 'int'), ('AmmoInMagazine', 'int')),
    WORLD_STATE_LOADED: (('WorldSlot', 'int'),),
}
GAMEPLAY_RETURNS = {'damage.authorize': ('ReturnValue', 'bool'), 'damage.dot-authorize': ('ReturnValue', 'bool'),
                    'damage.settlement-authorize': ('ReturnValue', 'bool'),
                    'damage.before': ('ReturnValue', 'float'), CHARACTER_SKILL: ('ReturnValue', 'float'),
                    CHARACTER_RECOVERY: ('ReturnValue', 'float'),
                    CHARACTER_ROLL_REQUEST: ('ReturnValue', 'bool'),
                    CHARACTER_LOCOMOTION_INPUT: ('ReturnValue', 'bool'),
                    CHARACTER_MOVEMENT_SPEED: ('ReturnValue', 'float'),
                    CHARACTER_DOT_CLEANSE: ('ReturnValue', 'bool'),
                    STAMINA_RECOVERY_DELAY: ('ReturnValue', 'float'),
                    STAMINA_COST: ('ReturnValue', 'float'),
                    SPRINT_HEALTH_RATIO: ('ReturnValue', 'float'),
                    RESEARCH_REQUEST: ('ReturnValue', 'float'),
                    WEAPON_TRACE: ('ReturnValue', 'bool'),
                    WEAPON_CAN_FIRE: ('ReturnValue', 'bool'), WEAPON_FIRE_ON_RELEASE: ('ReturnValue', 'bool'),
                    DAILY_STAGE: ('ReturnValue', 'bool')}
GAMEPLAY_OBJECTS = {'Actor': '/Script/Engine.Actor', 'DamageType': '/Script/Engine.DamageType'}
POINT_DAMAGE_PINS = (
    'DamagedActor', 'BaseDamage', 'HitFromDirection', 'HitInfo',
    'EventInstigator', 'DamageCauser', 'DamageTypeClass',
)
_CLASS_PATH = re.compile(r'(?P<package>(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+)\.(?P<name>[A-Za-z0-9_]+)_C')
_STATE_PROPERTY = re.compile(r'[A-Za-z_][A-Za-z0-9_]{0,63}')


def component_declarations(descriptor):
    """Validate a component manifest before it reaches a Pak build."""
    extensions = descriptor.extensions or {}
    if EXTENSION not in extensions:
        return []
    config = extensions[EXTENSION]
    owner = descriptor.mod_id
    if (not isinstance(config, dict) or set(config) != {'version', 'components'}
            or type(config['version']) is not int or config['version'] not in (1, 2)
            or not isinstance(config['components'], list) or not 1 <= len(config['components']) <= 32):
        raise ValueError(f'{owner}: g2runtime requires version 1 or 2 and 1 to 32 components')
    scope = asset_namespace(owner)
    prefix = scope['unrealRoot'] + '/'
    result, seen = [], set()
    for row in config['components']:
        required = {'attachTo', 'class'}
        allowed = required | {'events', 'weaponIds', 'dailyIds', 'characterIds', 'talentIds'} if config['version'] == 2 else required
        if (not isinstance(row, dict) or not required <= row.keys() <= allowed
                or row['attachTo'] not in TARGETS or not isinstance(row['class'], str)):
            raise ValueError(f'{owner}: each runtime component needs a class and a supported attachTo')
        class_path = row['class']
        match = _CLASS_PATH.fullmatch(class_path.removeprefix(prefix))
        if not class_path.startswith(prefix) or not match or match['package'].rsplit('/', 1)[-1] != match['name']:
            raise ValueError(f'{owner}: runtime component must be a generated class in its exact author namespace')
        identity = (row['attachTo'], class_path.casefold())
        if identity in seen:
            raise ValueError(f'{owner}: duplicate runtime component for {row["attachTo"]}: {class_path}')
        seen.add(identity)
        events = row.get('events', [])
        if not isinstance(events, list) or any(not isinstance(e, str) or e not in GAMEPLAY_EVENTS for e in events):
            raise ValueError(f'{class_path}: unsupported runtime event subscription')
        if len(events) != len(set(events)):
            raise ValueError(f'{class_path}: duplicate runtime event subscription')
        if row['attachTo'] != 'player' and any(e.startswith('fire.') for e in events):
            raise ValueError(f'{class_path}: fire input events require a player component')
        if row['attachTo'] != 'player' and WORLD_STATE_LOADED in events:
            raise ValueError(f'{class_path}: world-state.loaded requires a player component')
        if row['attachTo'] != 'player' and DAILY_STAGE in events:
            raise ValueError(f'{class_path}: daily.stage requires a player component')
        if row['attachTo'] != 'player' and STAMINA_COST in events:
            raise ValueError(f'{class_path}: stamina.cost requires a player component')
        if row['attachTo'] != 'player' and SPRINT_HEALTH_RATIO in events:
            raise ValueError(f'{class_path}: stamina.sprint-health-ratio requires a player component')
        if row['attachTo'] != 'player' and RESEARCH_REQUEST in events:
            raise ValueError(f'{class_path}: economy.research-request requires a player component')
        if TALENT_LEVEL in events:
            if row['attachTo'] != 'player':
                raise ValueError(f'{class_path}: talent.level requires a player component')
            ids = row.get('talentIds')
            if not isinstance(ids, list) or not ids:
                raise ValueError(f'{class_path}: talent.level requires a non-empty talentIds list')
            parsed = [ContentID.parse(key, owner=owner) for key in ids]
            if any(key.kind != 'talent' for key in parsed) or len(parsed) != len(set(parsed)):
                raise ValueError(f'{class_path}: talentIds must be unique local talent IDs')
        elif 'talentIds' in row:
            raise ValueError(f'{class_path}: talentIds requires a talent.level subscription')
        if DAILY_LIFECYCLE in events:
            if row['attachTo'] != 'player':
                raise ValueError(f'{class_path}: daily.lifecycle requires a player component')
            ids = row.get('dailyIds')
            if not isinstance(ids, list) or not ids:
                raise ValueError(f'{class_path}: daily.lifecycle requires a non-empty dailyIds list')
            parsed = [ContentID.parse(key, owner=owner) for key in ids]
            if any(key.kind != 'daily-quest' for key in parsed) or len(parsed) != len(set(parsed)):
                raise ValueError(f'{class_path}: dailyIds must be unique local daily-quest IDs')
        elif 'dailyIds' in row:
            raise ValueError(f'{class_path}: dailyIds requires a daily.lifecycle subscription')
        character_event = next((event for event in CHARACTER_EVENTS if event in events), None)
        if character_event:
            if row['attachTo'] != 'player':
                raise ValueError(f'{class_path}: {character_event} requires a player component')
            ids = row.get('characterIds')
            if not isinstance(ids, list) or not ids:
                raise ValueError(f'{class_path}: {character_event} requires a non-empty characterIds list')
            parsed = [ContentID.parse(key, owner=owner) for key in ids]
            if any(key.kind != 'character' for key in parsed) or len(parsed) != len(set(parsed)):
                raise ValueError(f'{class_path}: characterIds must be unique local character IDs')
        elif 'characterIds' in row:
            raise ValueError(f'{class_path}: characterIds requires a character-scoped event subscription')
        for event in (WEAPON_CAN_FIRE, WEAPON_RELOAD_STARTED, WEAPON_RELOAD_COMMITTED, WEAPON_FIRE_ON_RELEASE):
            if row['attachTo'] != 'player' and event in events:
                raise ValueError(f'{class_path}: {event} requires a player component')
        if WEAPON_EVENTS.keys() & events:
            ids = row.get('weaponIds')
            if not isinstance(ids, list) or not ids:
                raise ValueError(f'{class_path}: weapon callbacks need a non-empty weaponIds list')
            parsed = [ContentID.parse(key, owner=owner) for key in ids]
            if any(key.kind != 'weapon' for key in parsed) or len(parsed) != len(set(parsed)):
                raise ValueError(f'{class_path}: weaponIds must be unique local weapon IDs')
        elif 'weaponIds' in row:
            raise ValueError(f'{class_path}: weaponIds require a weapon event subscription')
        header = f'{scope["pakRoot"]}/{match["package"]}.uasset'
        result.append((row['attachTo'], class_path, header, tuple(e for e in GAMEPLAY_EVENTS if e in events)))
    return sorted(result)


def runtime_component_bindings(descriptors, owned):
    """Resolve component classes only against their owning, verified payload."""
    result = {target: [] for target in TARGETS}
    for descriptor in descriptors:
        for target, class_path, header, _ in component_declarations(descriptor):
            member = owned.get(header)
            if member is None or member[2] != descriptor.mod_id:
                raise ValueError(f'{descriptor.mod_id}: runtime component has no owned package: {header}')
            result[target].append((class_path, header))
    return result


def runtime_event_bindings(descriptors):
    """Return opted-in callback events in resolved Mod order."""
    result = {target: {} for target in TARGETS}
    for descriptor in descriptors:
        for target, class_path, _, events in component_declarations(descriptor):
            if events:
                result[target][class_path] = events
    return result


def runtime_weapon_trace_bindings(descriptors, weapons):
    """Resolve each custom weapon's one trace handler through the fused equipment table."""
    return runtime_weapon_event_bindings(descriptors, weapons, WEAPON_TRACE)


def runtime_daily_lifecycle_bindings(descriptors, daily):
    """Resolve the unique owning listener for each subscribed native daily ID."""
    resolved = {}
    for descriptor in descriptors:
        if not any(DAILY_LIFECYCLE in events for _, _, _, events in component_declarations(descriptor)):
            continue
        for row in descriptor.extensions[EXTENSION]['components']:
            if DAILY_LIFECYCLE not in row.get('events', ()):
                continue
            for key in row['dailyIds']:
                binding = daily.get(key)
                runtime_id = binding['runtimeId'] if binding else None
                if type(runtime_id) is not int or runtime_id < 1:
                    raise ValueError(f'{key}: daily.lifecycle requires a registered and fused daily quest')
                if runtime_id in resolved:
                    raise ValueError(f'{key}: each daily quest may have one lifecycle listener')
                resolved[runtime_id] = (key, row['class'])
    return resolved


def runtime_character_skill_bindings(descriptors, characters):
    return runtime_character_event_bindings(descriptors, characters, CHARACTER_SKILL)


def runtime_talent_level_bindings(descriptors, talents):
    """Resolve watched author talent IDs to current fused native data rows."""
    result = {}
    for descriptor in descriptors:
        if not any(TALENT_LEVEL in events for _, _, _, events in component_declarations(descriptor)):
            continue
        for component in descriptor.extensions[EXTENSION]['components']:
            if TALENT_LEVEL not in component.get('events', ()):
                continue
            rows = {}
            for key in component['talentIds']:
                row = talents.get(key)
                if type(row) is not int or not 1 <= row < 1 << 31:
                    raise ValueError(f'{key}: talent.level requires a registered and fused talent')
                rows[key] = row
            result[component['class']] = rows
    return result


def runtime_character_event_bindings(descriptors, characters, event):
    """Resolve one owner callback of this type for each claimed character ordinal."""
    handler = CHARACTER_EVENTS[event]
    resolved = {}
    for descriptor in descriptors:
        if not any(event in events for _, _, _, events in component_declarations(descriptor)):
            continue
        for row in descriptor.extensions[EXTENSION]['components']:
            if event not in row.get('events', ()):
                continue
            for key in row['characterIds']:
                binding = characters.get(key)
                ordinal = binding['ordinal'] if binding else None
                if type(ordinal) is not int or not 6 <= ordinal < 255:
                    raise ValueError(f'{key}: {event} requires a registered and fused character')
                if ordinal in resolved:
                    raise ValueError(f'{key}: each character may have one {handler}')
                resolved[ordinal] = (key, row['class'])
    return resolved


def runtime_weapon_event_bindings(descriptors, weapons, event):
    """Bind a weapon callback to a unique fused row per Pawn target."""
    kind = WEAPON_EVENTS[event]
    resolved = {target: {} for target in TARGETS}
    for descriptor in descriptors:
        if not any(event in events for _, _, _, events in component_declarations(descriptor)):
            continue
        for row in descriptor.extensions[EXTENSION]['components']:
            if event not in row.get('events', ()):
                continue
            target = row['attachTo']
            for key in row.get('weaponIds', ()):
                binding = weapons.get(key)
                gun_row = binding['gunDataRow'] if binding else None
                if type(gun_row) is not int or gun_row < 1:
                    raise ValueError(f'{key}: {event} requires a registered and fused weapon')
                if gun_row in resolved[target]:
                    raise ValueError(f'{key}: each weapon may have one {kind} for {target}')
                resolved[target][gun_row] = row['class']
    return resolved


def validate_world_state_detail(owner, detail):
    if not isinstance(detail, dict) or set(detail) != {'component', 'property', 'version', 'default'}:
        raise ValueError('world-state detail requires component, property, version and default')
    prefix = asset_namespace(owner)['unrealRoot'] + '/'
    if not isinstance(detail['component'], str) or not detail['component'].startswith(prefix):
        raise ValueError('world-state requires a component in the owned asset namespace')
    if not isinstance(detail['property'], str) or _STATE_PROPERTY.fullmatch(detail['property']) is None:
        raise ValueError('world-state property must be a Blueprint member name')
    if type(detail['version']) is not int or not 1 <= detail['version'] < 1 << 31:
        raise ValueError('world-state version must be a positive int32')
    if type(detail['default']) is not int or not -(1 << 31) <= detail['default'] < 1 << 31:
        raise ValueError('world-state default must be an int32')


def bind_world_state(contents, runtime):
    """Bind namespaced state IDs to the author's selected-world player component."""
    player_classes = {path for path, _ in runtime['player']}
    entries, components, claimed = {}, {}, set()
    for key, entry in sorted(contents.items()):
        if entry['kind'] != 'world-state':
            continue
        detail, slot = entry['detail'], entry['slot']
        validate_world_state_detail(ContentID.parse(key).mod_id, detail)
        path, prop = detail['component'], detail['property']
        if path not in player_classes:
            raise ValueError(f'{key}: world-state requires a registered player component')
        if type(slot) is not int or not 1 <= slot <= WORLD_STATE_LIMIT or slot in entries:
            raise ValueError(f'{key}: invalid or duplicate frozen world-state slot')
        identity = (path.casefold(), prop.casefold())
        if identity in claimed:
            raise ValueError(f'{key}: multiple state IDs bind the same component property')
        claimed.add(identity)
        entries[slot] = {'version': detail['version'], 'default': detail['default']}
        components.setdefault(path, []).append({'id': slot, 'property': prop})
    return entries, components


def gameplay_callback(event):
    """Describe the names and types of the author Blueprint callback pins."""
    if event not in GAMEPLAY_EVENTS:
        raise ValueError(f'unknown runtime gameplay event: {event!r}')
    return {'name': GAMEPLAY_EVENTS[event], 'inputs': GAMEPLAY_INPUTS.get(event, ()),
            'returns': GAMEPLAY_RETURNS.get(event)}


def gameplay_event(node_id, event):
    """Return an author Blueprint node for a public callback with no return value."""
    callback = gameplay_callback(event)
    if callback['returns'] is not None:
        raise ValueError(f'{event} must be implemented as a Blueprint function')
    params = {'event_name': callback['name']}
    if callback['inputs']:
        params['parameters'] = [
            {'name': name, 'type': {'category': 'object', 'sub_category_object': GAMEPLAY_OBJECTS[kind]}
             if kind in GAMEPLAY_OBJECTS else {'category': kind, 'sub_category_object': ''}}
            for name, kind in callback['inputs']
        ]
    return {'id': node_id, 'type': 'CustomEvent', 'params': params}


def component_event(node_id, event):
    """Return a UE4.27 graph node for a Pawn-owned component lifetime event."""
    names = {'begin': 'ReceiveBeginPlay', 'end': 'ReceiveEndPlay'}
    if event not in names:
        raise ValueError(f'unknown runtime component event: {event!r}')
    return {'id': node_id, 'type': 'Event', 'params': {
        'parent_class': '/Script/Engine.ActorComponent', 'event_name': names[event],
    }}


def final_point_damage(node_id, *, execute, **inputs):
    """Emit the native point-damage call for a trusted Blueprint author graph."""
    for pin in POINT_DAMAGE_PINS:
        if not isinstance(inputs.get(pin), str) or not inputs[pin]:
            raise ValueError(f'final point damage needs a connected {pin} pin')
    if set(inputs) != set(POINT_DAMAGE_PINS) or not isinstance(execute, str) or not execute:
        raise ValueError('final point damage requires an execution wire and only its seven native inputs')
    node = {'id': node_id, 'type': 'CallFunction',
            'params': {'class': '/Script/Engine.GameplayStatics', 'function': 'ApplyPointDamage'}}
    connections = [{'from': execute, 'to': f'{node_id}.execute'}]
    connections.extend({'from': inputs[pin], 'to': f'{node_id}.{pin}'} for pin in POINT_DAMAGE_PINS)
    return node, connections
