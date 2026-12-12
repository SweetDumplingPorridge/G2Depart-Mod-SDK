"""Exercise both author playback and stock restoration after a mesh change."""
from scripts import sdk_cooked_character_animation_class as binding


def test_reflected_animation_switch(monkeypatch):
    code = [{}, {"ContextExpression": {}}, {}, {"ContextExpression": {}}]
    graph = {"ScriptBytecode": code, "CreateBeforeSerializationDependencies": []}
    asset = {"Exports": [
        {"ObjectName": "Player_BP_Child_C", "SerializationBeforeSerializationDependencies": []},
        {"ObjectName": "CharacterMesh0", "Data": [{"Name": "AnimClass", "Value": -4}]},
    ]}
    rows = iter(["custom", None, "stock"])
    monkeypatch.setattr(binding.C, "function_export", lambda *_: graph)
    monkeypatch.setattr(binding, "_body_swap", lambda *_: next(rows))
    monkeypatch.setattr(binding, "object_import", lambda *_: -7)
    for name in ("capture_graph", "relocate_graph", "add_names"):
        monkeypatch.setattr(binding, name, lambda *_: None)
    binding.bind_animation_classes(asset, {"custom": ("clip", "AnimSequence")})
    assert code[2]["ContextExpression"]["VirtualFunctionName"] == "PlayAnimation"
    restore = code[5]["ContextExpression"]
    assert restore["VirtualFunctionName"] == "SetAnimClass"
    assert restore["Parameters"][0]["Value"] == -4
