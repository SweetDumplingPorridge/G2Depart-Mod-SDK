import json

import pytest

from sdk.author_cli import main


def test_duplicate_keys_are_rejected_before_graph_validation(tmp_path, capsys):
    path = tmp_path / 'request.json'
    path.write_text('{"variables":[],"variables":[]}', encoding='utf-8')
    assert main(['check-animation', str(path)]) == 2
    assert json.loads(capsys.readouterr().out)['error']['code'] == 'duplicate_json_key'


@pytest.mark.parametrize('strict', [False, True])
def test_external_sender_is_unverified_even_with_claims(tmp_path, capsys, strict):
    path = tmp_path / 'request.json'
    path.write_text(json.dumps({
        'asset_path': '/Game/MCPGenerated/ABP_Example',
        'skeleton_path': '/Game/Rig/S.S',
        'state_machine': {'states': [
            {'id': 'rest', 'name': 'Rest', 'animation': '/Game/Rig/Rest.Rest',
             'looping': True, 'is_entry': True}
        ], 'transitions': []},
        'variables': [],
        'event_graph': {'nodes': [
            {'id': 'event', 'type': 'CustomEvent', 'params': {'event_name': 'Wake'}}
        ], 'connections': []},
        'caller_verified': True,
    }), encoding='utf-8')
    args = ['check-animation', str(path)] + (['--strict'] if strict else [])
    assert main(args) == (2 if strict else 0)
    report = json.loads(capsys.readouterr().out)
    assert report['ok'] is (not strict)
    assert report['warnings']
    assert report['status'] == 'OFFLINE'
    assert report['compilation'] == report['runtime'] == 'NOT_RUN'
