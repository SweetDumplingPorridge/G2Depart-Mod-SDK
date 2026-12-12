"""Select owned combat portraits while retaining each native brush default."""
from copy import deepcopy

from scripts.sdk_character_action_audit import audit_player_asset, C
from scripts.sdk_cooked_imports import texture_import
from scripts.sdk_exact_vm_rewrite import rewrite_vm_function

GRAPH = 'ExecuteUbergraph_W_UI_main_right'
PREFIX = 'UAssetAPI.Kismet.Bytecode.Expressions.'


def _routes(asset, portraits):
    graph, = (e for e in asset['Exports'] if e['ObjectName'] == GRAPH)
    cls, = (e for e in asset['Exports'] if e['ObjectName'] == 'W_UI_main_right_C')
    code = graph['ScriptBytecode']
    donors = [code[236 + 2*i]['CodeOffset'] for i in range(6)]
    if len(set(donors)) != 6:
        raise ValueError('ambiguous HUD profile gates')
    groups = {}
    for key, path in portraits.items():
        ordinal = int(key)
        if not 6 <= ordinal <= 255:
            raise ValueError('invalid HUD ordinal')
        index = 235 + 2*ordinal
        selector, value = code[index]['AssignmentExpression']['Parameters']
        gate = code[index+1]
        if (C.type_name(gate) != 'EX_JumpIfNot' or C.type_name(value) != 'EX_ByteConst'
                or value['Value'] != ordinal or selector != code[235]['AssignmentExpression']['Parameters'][0]
                or selector['ContextExpression']['Variable']['New']['Path'] != ['character_type']):
            raise ValueError('unsupported HUD selector')
        donor = donors.index(gate['CodeOffset'])
        groups.setdefault(donor, []).append((ordinal, path))
    for donor, entries in groups.items():
        root = code[124 + 21*donor]
        original = root['AssignmentExpression']
        if C.type_name(original) == 'EX_SwitchValue':
            original = original['DefaultTerm']
        ref = original['Value']
        expected = 'Player_profile_' + ('aya','mmj','nue','yuk','ten','ris')[donor]
        if (C.type_name(root) != 'EX_LetObj' or C.type_name(original) != 'EX_ObjectConst'
                or not -len(asset['Imports']) <= ref < 0 or asset['Imports'][-1-ref]['ObjectName'] != expected):
            raise ValueError('unsupported HUD portrait assignment')
        yield donor, root, selector, sorted(entries), (graph['CreateBeforeSerializationDependencies'],
                                               cls['SerializationBeforeSerializationDependencies'])


def bind_hud_portraits(asset, portraits):
    def mutate(fn):
        for _, root, selector, entries, dependencies in _routes(asset, portraits):
            original = root['AssignmentExpression']
            if C.type_name(original) != 'EX_ObjectConst':
                raise ValueError('HUD portrait already routed')
            cases = []
            for ordinal, path in entries:
                ref = texture_import(asset, path)
                for deps in dependencies:
                    if ref not in deps:
                        deps.append(ref)
                cases.append({'$type': PREFIX+'FKismetSwitchCase, UAssetAPI', 'NextOffset': 0,
                              'CaseIndexValueTerm': {'$type': PREFIX+'EX_ByteConst, UAssetAPI', 'Value': ordinal},
                              'CaseTerm': dict(original, Value=ref)})
            root['AssignmentExpression'] = {'$type': PREFIX+'EX_SwitchValue, UAssetAPI',
                'IndexTerm': deepcopy(selector), 'Cases': cases,
                'DefaultTerm': deepcopy(original), 'EndGotoOffset': 0}
    rewrite_vm_function(asset, GRAPH, mutate)
    verify_hud_portraits(asset, portraits)


def verify_hud_portraits(asset, portraits):
    if not audit_player_asset(asset, GRAPH)['exact']:
        raise ValueError('invalid HUD VM offsets')
    imports = asset['Imports']
    for _, root, selector, entries, dependencies in _routes(asset, portraits):
        switch = root['AssignmentExpression']
        if C.type_name(switch) != 'EX_SwitchValue' or switch['IndexTerm'] != selector:
            raise ValueError('HUD selector changed')
        for case, (ordinal, path) in zip(switch['Cases'], entries, strict=True):
            ref = case['CaseTerm']['Value']
            if not -len(imports) <= ref < 0 or any(ref not in deps for deps in dependencies):
                raise ValueError('missing HUD texture dependency')
            texture = imports[-1-ref]
            outer = texture['OuterIndex']
            if (case['CaseIndexValueTerm']['Value'] != ordinal or texture['ClassName'] != 'Texture2D'
                    or not -len(imports) <= outer < 0
                    or imports[-1-outer]['ObjectName'] + '.' + texture['ObjectName'] != path):
                raise ValueError('HUD texture changed')
