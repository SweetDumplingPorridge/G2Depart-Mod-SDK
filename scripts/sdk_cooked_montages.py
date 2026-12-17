"""Route selected stock player montage arguments without changing play results."""
from copy import deepcopy

from scripts.sdk_cooked_graph_layout import C, capture_graph, relocate_graph
from scripts.sdk_cooked_imports import object_import
from scripts.sdk_cooked_view_bones import GRAPH, PREFIX, _field, _op

# Only verified 1.0.54 assets may be introduced as hard stock dependencies.
BASE = '/Game/player_character_BP/01_aya_F/montage/'
STOCK = {
    'fire': BASE + 'shooting/W2_Stand_Fire_Single_IP_Montage_AR_01',
    'fireHip': BASE + 'shooting/W2_Stand_Fire_Single_IP_hip_Montage',
    'fireSMG': BASE + 'shooting/W2_Stand_Fire_Single_IP_Montage_SMG_02',
    'firePistol': BASE + 'shooting/MIL2_M3_W1_Stand_Fire_Single_Montage_handgun_light',
    'firePistolN': BASE + 'shooting/MIL2_M3_W1_Stand_Fire_Single_Montage_N_handgun_light',
    'firePistolHip': BASE + 'shooting/MIL2_M3_W1_Stand_Fire_Single_hip_Montage_handgun_light',
    'equipPrimary': BASE + 'change_weapon/W2_Stand_Relaxed_Unholster_IP_Montage',
    'equipSecondary': BASE + 'change_weapon/MIL2_M3_W1_Stand_Relaxed_Unholster_Montage',
}


def _select(index, pairs, original):
    # UE warns on an unmatched select even when a default is present.
    cases = [*pairs, (index, original)]
    return _op('SwitchValue', IndexTerm=deepcopy(index), EndGotoOffset=0,
               DefaultTerm=deepcopy(original),
               Cases=[{'$type': PREFIX + 'FKismetSwitchCase, UAssetAPI', 'NextOffset': 0,
                       'CaseIndexValueTerm': deepcopy(k), 'CaseTerm': deepcopy(v)} for k, v in cases])


def _calls(asset, graph):
    for node in C.walk(graph['ScriptBytecode']):
        if isinstance(node, dict) and node.get('StackNode', 0) < 0:
            if C.import_name(asset, node['StackNode']) == 'Montage_Play':
                yield node['Parameters']


def _argument(selector, original, routes):
    table = []
    for ordinal, mapping in sorted(routes.items()):
        if C.type_name(original) == 'EX_ObjectConst':
            ref = mapping.get(original['Value'])
            if ref is None:
                continue
            result = _op('ObjectConst', Value=ref)
        elif C.type_name(original) in ('EX_LocalVariable', 'EX_InstanceVariable'):
            pairs = [(_op('ObjectConst', Value=k), _op('ObjectConst', Value=v)) for k, v in mapping.items()]
            result = _select(original, pairs, original)
        else:
            continue
        table.append((_op('ByteConst', Value=int(ordinal)), result))
    return _select(selector, table, original) if table else original


def bind_montages(asset, overrides):
    graph = C.function_export(asset, GRAPH)
    selector = _field(graph['ScriptBytecode'], 'character_type')
    old = capture_graph(asset, GRAPH)
    routes = {}
    paths = {}
    for ordinal, mapping in sorted(overrides.items()):
        row = routes[ordinal] = {}
        for event, path in sorted(mapping.items()):
            stock = STOCK[event]
            pair = []
            for target in (stock + '.' + stock.split('/')[-1], path):
                ref = object_import(asset, target, 'AnimMontage')
                paths[str(ref)] = target
                pair.append(ref)
                if ref not in graph['CreateBeforeSerializationDependencies']:
                    graph['CreateBeforeSerializationDependencies'].append(ref)
            row[pair[0]] = pair[1]
    count = 0
    for args in list(_calls(asset, graph)):
        original = args[0]
        args[0] = _argument(selector, original, routes)
        count += args[0] is not original
    if not count:
        raise ValueError('no player montage bindings')
    relocate_graph(asset, GRAPH, old)
    return dict(count=count, paths=paths, routes=routes)


def verify_montages(asset, evidence):
    graph = C.function_export(asset, GRAPH)
    selector = _field(graph['ScriptBytecode'], 'character_type')
    for index, path in evidence['paths'].items():
        ref = int(index)
        item = asset['Imports'][-ref-1]
        package = asset['Imports'][-item['OuterIndex']-1]
        if (item['ClassName'] != 'AnimMontage' or package['ObjectName']+'.'+item['ObjectName'] != path
                or ref not in graph['CreateBeforeSerializationDependencies']):
            raise ValueError('montage dependency changed')
    def semantic(node):
        value = deepcopy(node)
        for entry in C.walk(value):
            if isinstance(entry, dict):
                entry.pop('NextOffset', None)
                entry.pop('EndGotoOffset', None)
        return value
    count = 0
    for args in _calls(asset, graph):
        switch = args[0]
        if switch.get('IndexTerm') == selector:
            if semantic(switch) != semantic(_argument(selector, switch['DefaultTerm'], evidence['routes'])):
                raise ValueError('montage route changed')
            count += 1
    if count != evidence['count']:
        raise ValueError('missing montage routes')
