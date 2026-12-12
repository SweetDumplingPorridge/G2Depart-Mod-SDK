"""Cook-guard: retarget MCPBridge.uplugin modules to EditorNoCommandlet."""
import json
import re
_BOM = b"\xef\xbb\xbf"
_TARGETS = {"MCPBridgePuerTS", "MCPBridgeEditorPanel"}
_PAT = re.compile(r'("Type"\s*:\s*)"Editor"')
_NEW = r'\1"EditorNoCommandlet"'

def _fail(msg):
    raise ValueError(msg)

def _pairs(items):
    out = {}
    for key, val in items:
        if key in out:
            _fail("duplicate key: %r" % key)
        out[key] = val
    return out

def cook_descriptor(raw):
    if not isinstance(raw, (bytes, bytearray)):
        _fail("bytes required")
    raw = bytes(raw)
    bom = _BOM if raw.startswith(_BOM) else b""
    try:
        text = raw[len(bom):].decode("utf-8")
    except UnicodeDecodeError:
        _fail("invalid utf-8")
    data = json.loads(text, object_pairs_hook=_pairs)
    if not isinstance(data, dict):
        _fail("root must be object")
    mods = data.get("Modules")
    if not isinstance(mods, list):
        _fail("need modules array")
    names = set()
    for mod in mods:
        if not isinstance(mod, dict) or not isinstance(mod.get("Name"), str):
            _fail("unexpected module")
        name = mod["Name"]
        if name in names:
            _fail("duplicate module")
        names.add(name)
        if name in _TARGETS:
            if mod.get("Type") != "Editor":
                _fail("unexpected module type")
            mod["Type"] = "EditorNoCommandlet"
    if not _TARGETS <= names:
        _fail("missing bridge module")
    # Preserve formatting and require a semantic match, including unrelated fields.
    pattern = re.compile(r'"Name"\s*:\s*"(?:MCPBridgePuerTS|MCPBridgeEditorPanel)"[^{}]*?"Type"\s*:\s*"Editor"')
    out, count = pattern.subn(lambda m: _PAT.sub(_NEW, m.group()), text)
    if count != 2 or json.loads(out, object_pairs_hook=_pairs) != data:
        _fail("unsupported descriptor layout")
    return bom + out.encode("utf-8")
