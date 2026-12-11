"""Register native cooldown caches and max-time selection for new roles."""
from copy import deepcopy
import math
from scripts.sdk_cooked_character_vitals import _export, _field, _extend_route
from scripts.sdk_cooked_character_menu_identity import _append_switch
from scripts.sdk_cooked_blink_module import _op, _inherited, _import, _default_property
from scripts.sdk_character_action_audit import expression_size
from scripts import r71_ammo_shoot_bytecode as D

FIELDS = ('skill_CD_max_state_cache', 'skill_CD_current_dynamic_cache')

def extend_skill_cooldown(player, save, profiles, cooldowns):
    if (not isinstance(profiles, dict) or not all(type(k) is int and 6 <= k <= 254
            and type(v) is int and 0 <= v <= 5 for k,v in profiles.items())
            or not set(cooldowns) <= set(profiles)):
        raise ValueError('invalid cooldown profiles')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v < .1 for v in cooldowns.values()):
        raise ValueError('invalid cooldown seconds')
    player, save = deepcopy((player, save))
    cls, cdo = _export(save, 'GG_save_D_C'), _export(save, 'Default__GG_save_D_C')
    for field in FIELDS:
        prop = next(p for p in cls['LoadedProperties'] if p['Name'] == field + '_AYA')
        value = next((p for p in cdo['Data'] if p['Name'] == field + '_AYA'),
                     _default_property(field + '_AYA', 'Float', '+0'))
        for ordinal in sorted(profiles):
            name = _field(field, ordinal)
            if any(p['Name'] == name for p in cls['LoadedProperties']):
                raise ValueError('cooldown field already registered: ' + name)
            p, d = deepcopy((prop, value))
            p['Name'] = d['Name'] = name
            d['Value'] = float(cooldowns[ordinal]) if field == FIELDS[0] and ordinal in cooldowns else '+0'
            cls['LoadedProperties'].append(p)
            cdo['Data'].append(d)
            save['NameMap'].append(name)
        for prefix in ('GSS', 'SSS'):
            _extend_route(player, prefix + '_' + field, (field,), sorted(profiles))
    fn = _export(player, 'set_skill_CD_max_state')
    switches = [n for n in D.C.walk(fn['ScriptBytecode'][7])
                if isinstance(n, dict) and D.type_name(n) == 'EX_SwitchValue']
    if len(switches) != 1:
        raise ValueError('unknown native cooldown row selector')
    switch, = switches
    cases = {c['CaseIndexValueTerm']['Value']: c['CaseTerm'] for c in switch['Cases']}
    _append_switch(player, fn, 7, [(role, deepcopy(cases[donor])) for role,donor in sorted(profiles.items())])
    # Blink's authored fixed cooldown bypasses stock attribute reductions.
    prefix = []
    for role,seconds in sorted(cooldowns.items()):
        condition = _op('EX_CallMath', StackNode=_import(player, 'EqualEqual_ByteByte'),
                        Parameters=[_inherited(player, 'character_type'), _op('EX_ByteConst', Value=role)])
        guard = _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0)
        prefix.extend([guard, _op('EX_Return', ReturnExpression=_op('EX_FloatConst', Value=float(seconds)))])
        guard['CodeOffset'] = sum(expression_size(n) for n in prefix)
    growth = sum(expression_size(n) for n in prefix)
    D.relocate(fn, 0, growth)
    fn['ScriptBytecode'][:0] = prefix
    D.decode(player, fn)
    return player, save
