"""Public character runtime declarations, compiled into data without asset edits.

An action profile explicitly selects one stock animation/action donor. It is
not a declaration of complete support for arbitrary custom animation rigs.
Blink distances and speeds remain in public SI units; the cooked binder owns
conversion to Unreal units and runtime execution/acceptance.
"""
from collections.abc import Mapping
from copy import deepcopy
import math


ACTION_PROFILES = {'aya': 0, 'momiji': 1, 'nue': 2, 'yuuka': 3, 'tenshi': 4, 'reisen': 5}
INITIAL_FIELDS = {'level', 'experience', 'health', 'armor'}
BLINK_FIELDS = {'type', 'cooldownSeconds', 'maxDistanceMeters', 'speedMetersPerSecond'}
PROFILE_KEYS = {'actionProfile', 'initialState', 'skillModule'}
DEFAULT_STATE = dict(level=1, experience=0.0, health=1000.0, armor=0.0)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def character_profile_options(cid, detail):
    """Validate the v1 optional declaration fields and return isolated copies."""
    _require(isinstance(detail, Mapping), f'{cid}: detail must be a mapping')
    if 'initialState' in detail or 'skillModule' in detail:
        _require('actionProfile' in detail, f'{cid}: initialState and skillModule require actionProfile')
    if 'actionProfile' in detail:
        profile = detail['actionProfile']
        _require(isinstance(profile, str) and profile in ACTION_PROFILES,
                 f'{cid}: actionProfile must name one of the six supported stock profiles')
    if 'initialState' in detail:
        state = detail['initialState']
        _require(isinstance(state, Mapping) and set(state) == INITIAL_FIELDS,
                 f'{cid}: initialState requires exactly level, experience, health, armor')
        _require(type(state['level']) is int and 1 <= state['level'] <= 200,
                 f'{cid}: initialState.level must be an integer from 1 to 200')
        for field in ('experience', 'health', 'armor'):
            value = state[field]
            _require(_finite_number(value) and (value > 0 if field == 'health' else value >= 0),
                     f'{cid}: invalid initialState.{field}')
    if 'skillModule' in detail:
        skill = detail['skillModule']
        _require(isinstance(skill, Mapping) and set(skill) == BLINK_FIELDS,
                 f'{cid}: skillModule v1 requires exactly the four blink fields')
        _require(skill['type'] == 'blink', f'{cid}: unsupported skillModule type')
        for field in ('cooldownSeconds', 'maxDistanceMeters', 'speedMetersPerSecond'):
            _require(_finite_number(skill[field]), f'{cid}: skillModule.{field} must be finite numeric')
        _require(skill['cooldownSeconds'] >= 0.1, f'{cid}: blink cooldown must be at least 0.1 seconds')
        _require(0 < skill['maxDistanceMeters'] <= 100,
                 f'{cid}: blink distance must be positive and no more than 100 meters')
        _require(0 < skill['speedMetersPerSecond'] <= 1000,
                 f'{cid}: blink speed must be positive and no more than 1000 meters/second')
    return {key: deepcopy(detail[key]) for key in sorted(PROFILE_KEYS) if key in detail}


def compile_character_runtime_profile(registry, bindings):
    """Compile explicitly selected stock profiles into independent ordinal data.

    Mesh-only legacy declarations produce no runtime role or action promise.
    New roles require bindings from the canonical character-data compilation.
    """
    # The data adapter also imports the option validator; keep the owning schema
    # checks local here to avoid a circular import during module initialization.
    from .character_data_adapter import RUNTIME_KEYS, _check_schema, character_runtime_options

    _check_schema(registry)
    _require(isinstance(bindings, Mapping), 'character bindings must be a mapping')
    contents = registry['contents']
    seen = set()
    ordered = []
    for cid, binding in bindings.items():
        record = contents.get(cid)
        _require(isinstance(record, Mapping) and record.get('kind') == 'character',
                 f'{cid}: binding must refer to a registered character')
        _require(isinstance(binding, Mapping), f'{cid}: invalid character binding')
        ordinal = binding.get('ordinal')
        _require(type(ordinal) is int and 6 <= ordinal <= 254,
                 f'{cid}: character binding ordinal must be an integer from 6 to 254')
        _require(ordinal not in seen, 'character binding ordinals must be unique')
        seen.add(ordinal)
        ordered.append((ordinal, cid))
    options = {}
    for cid, record in contents.items():
        _require(isinstance(record, Mapping), f'{cid}: invalid content record')
        if record.get('kind') != 'character':
            continue
        detail = record.get('detail')
        _require(isinstance(detail, Mapping) and set(detail) - RUNTIME_KEYS == {'displayName', 'meshVariants'},
                 f'{cid}: invalid character detail')
        _require(isinstance(detail['displayName'], str) and bool(detail['displayName'].strip()),
                 f'{cid}: invalid character displayName')
        runtime = character_runtime_options(cid, detail)
        if 'actionProfile' in runtime:
            _require(cid in bindings, f'{cid}: actionProfile requires a character binding')
            options[cid] = runtime
    result = dict(roles={}, actions={}, skills={})
    for ordinal, cid in sorted(ordered):
        if cid not in options:
            continue
        runtime = options[cid]
        state = runtime.get('initialState', DEFAULT_STATE)
        result['roles'][ordinal] = dict(
            displayName=contents[cid]['detail']['displayName'],
            LV_current=state['level'], EXP_current=float(state['experience']),
            HP_current=float(state['health']), Armor_current=float(state['armor']),
        )
        result['actions'][ordinal] = ACTION_PROFILES[runtime['actionProfile']]
        if 'skillModule' in runtime:
            skill = runtime['skillModule']
            result['skills'][ordinal] = dict(type='blink', cooldownSeconds=float(skill['cooldownSeconds']),
                                            maxDistanceMeters=float(skill['maxDistanceMeters']),
                                            speedMetersPerSecond=float(skill['speedMetersPerSecond']))
    return result
