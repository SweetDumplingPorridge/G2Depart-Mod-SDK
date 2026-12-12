import pytest

from sdk.animation_readback import verify_animation_readback


def sample():
    common = dict(asset_path='/Game/A', generated_class_path='/Game/A.A_C')
    node = dict(type='CustomEvent', params=dict(event_name='Begin'))
    request = dict(asset_path='/Game/A', skeleton_path='/Game/S.S',
                   state_machine=dict(states=[{}], transitions=[]),
                   event_graph=dict(nodes=[node], connections=[{}]))
    anim = dict(**common, blueprint_status='UpToDate', target_skeleton='/Game/S.S',
                counts=dict(state_count=1, transition_count=0))
    graph = dict(graph_name='EventGraph', nodes=[dict(type='Event'), node],
                 connections=[{}], node_count=2, connection_count=1)
    return request, anim, dict(**common, compile_status='UpToDate', graph=graph)


def test_default_event_allowed():
    assert verify_animation_readback(*sample())['event_node_count'] == 2


@pytest.mark.parametrize('key,value', [
    ('nodes', [{'type': 'Event'}, {'type': 'VariableGet'}]),
    ('nodes', [{'type': 'Event'}, {'type': 'CustomEvent', 'params': {'event_name': 'End'}}]),
    ('connection_count', 0), ('graph_name', 'AnimGraph'), ('node_count', True),
])
def test_discarded_or_mismatched_graph(key, value):
    request, anim, event = sample()
    event['graph'][key] = value
    with pytest.raises(ValueError):
        verify_animation_readback(request, anim, event)


@pytest.mark.parametrize('key', ['target_skeleton', 'blueprint_status', 'generated_class_path', 'asset_path'])
def test_wrong_asset_or_compile_status(key):
    request, anim, event = sample()
    anim[key] = 'wrong'
    with pytest.raises(ValueError):
        verify_animation_readback(request, anim, event)
