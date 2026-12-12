import json

import pytest

from sdk.cook_guard import configure
from sdk.cook_descriptor import cook_descriptor


def fixture(tmp_path):
    source = tmp_path / 'source'
    project = tmp_path / 'project/Author.uproject'
    plugin = 'Plugins/MCPBridge/MCPBridge.uplugin'
    data = {'Modules': [{'Name': name, 'Type': 'Editor'} for name in
                        ['MCPBridgeEditorPanel', 'Other', 'MCPBridgePuerTS']]}
    raw = json.dumps(data, indent=2).replace('\n', '\r\n').encode('utf-8-sig')
    for base in (source, project.parent):
        path = base / plugin
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
    project.write_text('{"EngineAssociation":"4.27"}', encoding='utf8')
    return project, source, path, raw


def test_cook_guard_round_trip(tmp_path):
    project, source, path, raw = fixture(tmp_path)
    configure(project, source, 'prepare')
    assert path.read_bytes() == raw
    configure(project, source, 'prepare', True)
    guarded = path.read_bytes()
    assert guarded.count(b'EditorNoCommandlet') == 2
    assert guarded.replace(b'EditorNoCommandlet', b'Editor') == raw
    assert json.loads(guarded)['Modules'][1]['Type'] == 'Editor'
    assert configure(project, source, 'prepare', True) == 'already prepared'
    configure(project, source, 'restore', True)
    assert path.read_bytes() == raw


def test_cook_guard_refuses_drift(tmp_path):
    project, source, path, raw = fixture(tmp_path)
    path.write_bytes(raw + b' ')
    for mode in ['prepare', 'restore']:
        with pytest.raises(ValueError):
            configure(project, source, mode, True)
    assert path.read_bytes() == raw + b' '
    with pytest.raises(ValueError):
        cook_descriptor(raw.replace(b'MCPBridgeEditorPanel', b'MCPBridgePuerTS'))
