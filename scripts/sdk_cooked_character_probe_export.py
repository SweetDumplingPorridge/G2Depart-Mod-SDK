"""Persist F7 snapshots to a dedicated diagnostic bank, never a world slot."""
from copy import deepcopy
from scripts.sdk_character_action_audit import expression_size, audit_player_asset
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function
from scripts.sdk_cooked_blink_module import _op, _var, _pointer, _assign, _context, _export, _import, _inherited, _default_property
from scripts.sdk_character_probe_protocol import (SLOT, MAGIC, MAGIC_FIELD, CURRENT_FLOATS, PREVIOUS_FLOATS,
                                                 CURRENT_INTS, PREVIOUS_INTS)

PERSIST = 'G2SDKPersistCharacterProbe'
INT_FIELDS = ('G2SDK_LastProbeEvent', 'G2SDK_CostCalls', 'G2SDK_StaggerCalls', 'G2SDK_ResetCalls')
FLOAT_FIELD = 'G2SDK_LastStaggerDamage'
BOOL_FIELDS = ('G2SDK_LastStaggerABS', 'G2SDK_ProbeSaveSucceeded')


def extend_probe_export(player):
    result = deepcopy(player)
    if any(e['ObjectName'] == PERSIST for e in result['Exports']):
        raise ValueError('probe persistence already registered')
    cls = _export(result, 'Player_BP_Child_C')
    cls_id = result['Exports'].index(cls) + 1
    cdo = result['Exports'][cls['ClassDefaultObject'] - 1]
    for name, typ, value in [(n, 'Int', 0) for n in INT_FIELDS] + [(FLOAT_FIELD, 'Float', '+0')] + [(n, 'Bool', False) for n in BOOL_FIELDS]:
        prop = deepcopy(next(p for p in cls['LoadedProperties'] if p['SerializedType'] == typ + 'Property'))
        prop.update(Name=name, PropertyFlags='CPF_Transient', RepNotifyFunc='None', Flags='RF_Public')
        if typ == 'Bool': prop['Value'] = False
        cls['LoadedProperties'].append(prop)
        cdo['Data'].append(_default_property(name, typ, value))
    def own(name): return _var(name, cls_id)
    def native(name, *args): return _op('EX_CallMath', StackNode=_import(result, name), Parameters=list(args))
    def integer(value): return _op('EX_IntConst', Value=value)
    def hook(name, event, counter, stagger=False):
        fn = _export(result, name)
        owner = result['Exports'].index(fn) + 1
        def mutate(function):
            prefix = [_assign(own(INT_FIELDS[0]), integer(event)),
                      _assign(own(counter), native('Add_IntInt', own(counter), integer(1)))]
            if stagger:
                prefix += [_assign(own(FLOAT_FIELD), _var('damage', owner, True)),
                           _assign(own(BOOL_FIELDS[0]), _var('ABS_event', owner, True), 'EX_LetBool')]
            function['ScriptBytecode'][0:0] = prefix
        rewrite_vm_function(result, name, mutate)
    hook('OFL_resistence_cost', 1, INT_FIELDS[1])
    hook('play_resistence_montage', 2, INT_FIELDS[2], True)
    hook('reset_resistence_mode', 3, INT_FIELDS[3])

    # Only this newly created/loaded diagnostic object is written. Native
    # gameplay banks and save wrappers are never called by this function.
    fn = deepcopy(_export(result, 'reset_steamina_current_to_max'))
    fn.update(ObjectName=PERSIST, LoadedProperties=[], Children=[], SuperStruct=0, SuperIndex=0,
              FunctionFlags='FUNC_Public, FUNC_BlueprintCallable, FUNC_BlueprintEvent')
    fn_id = len(result['Exports']) + 1
    bank_class = _import(result, 'GG_save_D_C')
    prop = next(p for e in result['Exports'] for p in e.get('LoadedProperties', [])
                if p.get('SerializedType') == 'ObjectProperty' and p.get('PropertyClass') == bank_class)
    prop = deepcopy(prop); prop.update(Name='G2SDK_ProbeBank', PropertyFlags='CPF_None')
    fn['LoadedProperties'] = [prop]
    bank = _var('G2SDK_ProbeBank', fn_id, True)
    def saved(name):
        term = _var(name, bank_class)
        return _context(deepcopy(bank), term, term['Variable'])
    def put(name, value):
        target = saved(name)
        return _op('EX_Let', Value=deepcopy(target['RValuePointer']), Variable=target, Expression=value)
    slot = _op('EX_StringConst', Value=SLOT)
    def cast(value): return _op('EX_DynamicCast', ClassPtr=bank_class, Target=value)
    code, labels, jumps = [], {}, []
    def mark(label): labels[label] = len(code)
    def jump(label, condition=None):
        node = _op('EX_Jump', CodeOffset=0) if condition is None else _op('EX_JumpIfNot', BooleanExpression=condition, CodeOffset=0)
        code.append(node); jumps.append((node, label))
    jump('create', native('DoesSaveGameExist', deepcopy(slot), integer(0)))
    code.append(_assign(deepcopy(bank), cast(native('LoadGameFromSlot', deepcopy(slot), integer(0))), 'EX_LetObj'))
    jump('create', native('IsValid', deepcopy(bank)))
    jump('create', native('EqualEqual_IntInt', saved(MAGIC_FIELD), integer(MAGIC)))
    for key, target in PREVIOUS_FLOATS.items(): code.append(put(target, saved(CURRENT_FLOATS[key])))
    for key, target in PREVIOUS_INTS.items(): code.append(put(target, native('Conv_IntToFloat', saved(CURRENT_INTS[key]))))
    code.append(put(CURRENT_INTS['sequence'], native('Add_IntInt', saved(CURRENT_INTS['sequence']), integer(1))))
    jump('fill')
    mark('create')
    code.append(_assign(deepcopy(bank), cast(native('CreateSaveGameObject', _op('EX_ObjectConst', Value=bank_class))), 'EX_LetObj'))
    jump('return', native('IsValid', deepcopy(bank)))
    for target in (*PREVIOUS_FLOATS.values(), *PREVIOUS_INTS.values()):
        code.append(put(target, _op('EX_FloatConst', Value='+0')))
    code.append(put(CURRENT_INTS['sequence'], integer(1)))
    mark('fill')
    code.append(put(MAGIC_FIELD, integer(MAGIC)))
    role_math = _import(result, 'Add_IntInt')
    library = result['Imports'][-role_math - 1]['OuterIndex']
    _import(result, 'Conv_ByteToInt', library)
    _import(result, 'Conv_BoolToInt', library)
    values = dict(level=_inherited(result, 'LV_current'), role=native('Conv_ByteToInt', _inherited(result, 'character_type')),
                  vit=_inherited(result, 'State_VIT'), lastEvent=own(INT_FIELDS[0]), costCalls=own(INT_FIELDS[1]),
                  staggerCalls=own(INT_FIELDS[2]), resetCalls=own(INT_FIELDS[3]),
                  resistanceAnimation=native('Conv_BoolToInt', _inherited(result, 'resistence_anim')),
                  resistanceDisabled=native('Conv_BoolToInt', _inherited(result, 'resistence_disable')),
                  resistanceInvulnerable=native('Conv_BoolToInt', _inherited(result, 'resistence_god_mode')),
                  gameBeginning=native('Conv_BoolToInt', _inherited(result, 'GG_game_begin')),
                  lastStaggerABS=native('Conv_BoolToInt', own(BOOL_FIELDS[0])),
                  isDown=native('Conv_BoolToInt', _inherited(result, 'Is_down?')))
    for key, value in values.items(): code.append(put(CURRENT_INTS[key], value))
    values = dict(remaining=_inherited(result, 'resistence_state_current'), maximum=_inherited(result, 'resistence_state_max'),
                  before=_inherited(result, 'G2SDK_LastResistenceBefore'), cost=_inherited(result, 'G2SDK_LastResistenceCost'),
                  lastMaximum=_inherited(result, 'G2SDK_LastResistenceMax'), staggerDamage=own(FLOAT_FIELD),
                  health=_inherited(result, 'HP_current'), healthMaximum=_inherited(result, 'HP_max'))
    for key, value in values.items(): code.append(put(CURRENT_FLOATS[key], value))
    code.append(_assign(own(BOOL_FIELDS[1]), native('SaveGameToSlot', deepcopy(bank), deepcopy(slot), integer(0)), 'EX_LetBool'))
    mark('return')
    code += [_op('EX_Return', ReturnExpression=_op('EX_Nothing')), _op('EX_EndOfScript')]
    offsets, offset = [], 0
    for node in code: offsets.append(offset); offset += expression_size(node)
    for node, label in jumps: node['CodeOffset'] = offsets[labels[label]]
    fn.update(ScriptBytecode=code, ScriptBytecodeRaw=None, ScriptBytecodeSize=offset)
    result['Exports'].append(fn)
    result['DependsMap'].append([])
    cls['FuncMap'].append([PERSIST, fn_id]); cls['Children'].insert(0, fn_id)
    cls['CreateBeforeSerializationDependencies'].append(fn_id)
    # F7 already calls the console function. Capture a durable record on each
    # invocation, including a sequence increment when every value is identical.
    def persist_first(command):
        command['ScriptBytecode'].insert(1, _op('EX_LocalFinalFunction', StackNode=fn_id, Parameters=[]))
    rewrite_vm_function(result, 'G2SDKCharacterState', persist_first)
    for name in (*INT_FIELDS, FLOAT_FIELD, *BOOL_FIELDS, PERSIST, 'G2SDK_ProbeBank', SLOT,
                 'Conv_ByteToInt', 'Conv_BoolToInt', *CURRENT_FLOATS.values(), *PREVIOUS_FLOATS.values(),
                 *CURRENT_INTS.values(), *PREVIOUS_INTS.values(), MAGIC_FIELD):
        if name not in result['NameMap']: result['NameMap'].append(name)
    for name in (PERSIST, 'OFL_resistence_cost', 'play_resistence_montage', 'reset_resistence_mode', 'G2SDKCharacterState'):
        if not audit_player_asset(result, name)['exact']:
            raise ValueError('probe export VM mismatch: ' + name)
    return result
