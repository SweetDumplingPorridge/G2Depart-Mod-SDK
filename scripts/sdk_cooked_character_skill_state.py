"""Complete distinct player/AI skill-state save routes for registered roles.

This extends verified native accessors only. Native character switching respawn
and latent lifecycle are audited separately; field registration alone is not a
claim that arbitrary in-place identity changes are safe.
"""
from copy import deepcopy

from scripts.sdk_cooked_character_vitals import _export, _field, _extend_route
from scripts.sdk_cooked_character_menu_identity import _append_switch
from scripts.sdk_cooked_blink_module import _default_property
from scripts import r71_ammo_shoot_bytecode as D

PLAYER_ROUTES = {
    **{prefix + '_U_skill_CD_' + suffix: 'U_skill_CD_' + suffix
       for prefix in ('GSS', 'SSS')
       for suffix in ('max_state_cache', 'current_dynamic_cache')},
    **{prefix + '_AI_' + skill + '_CD_' + suffix: 'AI_' + skill + '_CD_' + field
       for prefix in ('GSS', 'SSS') for skill in ('skill', 'U_skill')
       for suffix, field in (('max_state_cache', 'max'), ('current_dynamic_cache', 'current'))},
}
COMPANION_ROUTES = {
    **{prefix + '_' + skill + '_CD_' + suffix: skill + '_CD_' + suffix
       for prefix in ('GSS', 'SSS') for skill in ('skill', 'U_skill')
       for suffix in ('max_state_cache', 'current_dynamic_cache')},
    **{prefix + '_' + field: field for prefix in ('GSS', 'SSS')
       for field in ('EXP_current', 'Point_skill_total', 'Point_skill_current')},
}
NEW_COOLDOWN_FIELDS = ('U_skill_CD_max_state_cache', 'U_skill_CD_current_dynamic_cache',
                       'AI_skill_CD_max', 'AI_skill_CD_current',
                       'AI_U_skill_CD_max', 'AI_U_skill_CD_current')


def _validate_profiles(profiles):
    if not isinstance(profiles, dict) or not all(type(role) is int and 6 <= role <= 254
            and type(donor) is int and 0 <= donor <= 5 for role, donor in profiles.items()):
        raise ValueError('invalid character skill-state profiles')


def _extend_max_selector(asset, name, profiles):
    fn = _export(asset, name)
    if len(fn['ScriptBytecode']) <= 7:
        raise ValueError('unknown skill max-time function')
    roots = [n for n in D.C.walk(fn['ScriptBytecode'][7])
             if isinstance(n, dict) and D.type_name(n) == 'EX_SwitchValue']
    if len(roots) != 1:
        raise ValueError('unknown skill max-time selector')
    switch, = roots
    if [c['CaseIndexValueTerm']['Value'] for c in switch['Cases']] != list(range(6)):
        raise ValueError('skill max-time selector already extended or drifted')
    cases = {c['CaseIndexValueTerm']['Value']: c['CaseTerm'] for c in switch['Cases']}
    _append_switch(asset, fn, 7, [(role, deepcopy(cases[donor])) for role, donor in sorted(profiles.items())])
    D.decode(asset, fn)


def extend_character_skill_state(player, companion, save, profiles):
    """Return copies with 12 player and 14 companion routes plus save fields.

    The player's ordinary skill routes/max time are already handled by
    sdk_cooked_skill_cooldown and are deliberately not extended twice here.
    Companion ordinary max time continues to use its action profile; the test
    blink module is player-only and does not replace the companion AI's skill.
    """
    _validate_profiles(profiles)
    player, companion, save = deepcopy((player, companion, save))
    result = dict(player=player, companion=companion, dynamicSave=save)
    if not profiles:
        return result
    cls, cdo = _export(save, 'GG_save_D_C'), _export(save, 'Default__GG_save_D_C')
    properties = {p['Name']: p for p in cls['LoadedProperties']}
    defaults = {p['Name']: p for p in cdo['Data']}
    for field in NEW_COOLDOWN_FIELDS:
        donor = properties.get(field + '_AYA')
        if donor is None or donor.get('SerializedType') != 'FloatProperty':
            raise ValueError('missing native float cooldown donor: ' + field)
        for role in sorted(profiles):
            name = _field(field, role)
            if name in properties:
                raise ValueError('skill-state field already registered: ' + name)
            prop = deepcopy(donor)
            prop['Name'] = name
            item = deepcopy(defaults.get(field + '_AYA', _default_property(field + '_AYA', 'Float', '+0')))
            item.update(Name=name, Value='+0')
            cls['LoadedProperties'].append(prop)
            cdo['Data'].append(item)
            properties[name] = prop
            defaults[name] = item
            if name not in save['NameMap']:
                save['NameMap'].append(name)
    for field in set(COMPANION_ROUTES.values()):
        for role in profiles:
            if _field(field, role) not in properties:
                raise ValueError('missing upstream registered skill-state field: ' + _field(field, role))
    for asset, routes in ((player, PLAYER_ROUTES), (companion, COMPANION_ROUTES)):
        for name, field in routes.items():
            _extend_route(asset, name, (field,), sorted(profiles))
    _extend_max_selector(player, 'set_U_skill_CD_max_state', profiles)
    for name in ('set_skill_CD_max_state', 'set_U_skill_CD_max_state'):
        _extend_max_selector(companion, name, profiles)
    return result
