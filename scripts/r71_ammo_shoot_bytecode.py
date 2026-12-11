"""R7.1 Agent A: measured bytecode decoding and control-flow graphs.

This module is read-only with respect to shared R7 code.  It reuses the
frozen, read-only size/calibration helpers in ``r7_heavy_dualammo_common``
but never trusts them blindly: every function it decodes must satisfy

* the modelled total equals ``ScriptBytecodeSize`` exactly, and
* every absolute ``CodeOffset`` / ``PushingAddress`` value in the function
  lands on the start address of a decoded instruction.

Only functions passing both checks are considered *measured*; callers must
not relocate code in a function that fails them.  That is the reason the
ubergraph (declared 913471 B, modelled 914452 B, residual -981 B) is decoded
for analysis but never edited by an address-shifting transform here.

Diagnostic anchors produced by this module (see ``docs/R71-AgentA-ShootingAmmo.md``):

``check_ultra_ammo_by_weapon`` in the R7-tested asset
    body start          800   (0x0320 - the offset printed by the runaway log)
    ultra_ammo assign   1097
    ordinal-11 alias    1116  (G.patch_ultra_ammo inserted here)
    alias jump          1156  JumpIfNot -> 800  (back edge, gun_type == 11)
    return              1175
    end of script       1177
    cycle               800 .. 1097 -> 1116 -> 1156 -> 800
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import r7_heavy_dualammo_common as C

OFFSET_FIELDS = ("CodeOffset", "PushingAddress", "EndGotoOffset", "NextOffset")
BRANCH_OPS = ("EX_Jump", "EX_JumpIfNot", "EX_PopExecutionFlowIfNot", "EX_ComputedJump")
TERMINAL_OPS = ("EX_Return", "EX_EndOfScript", "EX_PopExecutionFlow")


class R71Error(ValueError):
    """Fail-closed refusal: never guess an address or a bytecode shape."""


def require(condition, message):
    if not condition:
        raise R71Error(message)


def type_name(node) -> str:
    return C.type_name(node)


def render(asset: dict, node) -> str:
    try:
        return C.render(asset, node)
    except Exception:  # pragma: no cover - defensive only
        return type_name(node)


def decode(asset: dict, function: dict, *, measured: bool = True, native_text: bool = False) -> dict:
    """Return instruction addresses, kinds and edges for one function export.

    ``measured=True`` refuses any function whose declared byte size or jump
    targets do not resolve exactly.  ``measured=False`` is for read-only
    inspection of the ubergraph, whose address model has a known residual.
    """
    code = function["ScriptBytecode"]
    declared = int(function["ScriptBytecodeSize"])
    calibration = (C.native_text_offsets(asset, function) if native_text
                   else C.calibrated_offsets(asset, function))
    prefix = calibration["prefix"]
    exact = bool(calibration["exact"])
    if measured:
        require(exact,
                f"{function.get('ObjectName')}: bytecode size model is not exact "
                f"({prefix[-1]} != {declared})")
        require(calibration["resolvedTargets"] == calibration["targetCount"],
                f"{function.get('ObjectName')}: jump targets do not all land on boundaries")
    addresses = prefix[:-1]
    index_of = {address: index for index, address in enumerate(addresses)}
    nodes = []
    for index, node in enumerate(code):
        nodes.append({
            "index": index,
            "address": addresses[index],
            "size": prefix[index + 1] - addresses[index],
            "kind": type_name(node),
            "text": render(asset, node),
        })
    edges = {}
    unresolved = []
    for index, node in enumerate(code):
        kind = type_name(node)
        targets = []
        if kind == "EX_Jump":
            targets = [("goto", node.get("CodeOffset"))]
        elif kind == "EX_JumpIfNot":
            targets = [("ifnot", node.get("CodeOffset")), ("fallthrough", None)]
        elif kind == "EX_PopExecutionFlowIfNot":
            targets = [("pop", None), ("fallthrough", None)]
        elif kind in ("EX_Return", "EX_EndOfScript", "EX_PopExecutionFlow"):
            targets = []
        else:
            targets = [("fallthrough", None)]
        resolved = []
        for label, target in targets:
            if target is None:
                if index + 1 < len(code):
                    resolved.append((label, addresses[index + 1]))
                continue
            if int(target) in index_of:
                resolved.append((label, int(target)))
            else:
                unresolved.append({"index": index, "kind": kind,
                                   "field": "CodeOffset", "target": int(target)})
        edges[addresses[index]] = resolved
    if measured:
        require(not unresolved,
                f"{function.get('ObjectName')}: unresolved jump targets {unresolved[:4]}")
    return {
        "name": function.get("ObjectName"),
        "size": declared,
        "exact": exact,
        "nodes": nodes,
        "addressToIndex": index_of,
        "edges": edges,
        "unresolved": unresolved,
    }


def offset_fields(node) -> list[tuple[str, int]]:
    """Every absolute address carried by a node, including nested expressions."""
    found = []
    for child in C.walk(node):
        if not isinstance(child, dict):
            continue
        for field in OFFSET_FIELDS:
            value = child.get(field)
            if isinstance(value, int) and not isinstance(value, bool):
                found.append((field, value))
    return found


def relocate(function: dict, insertion_address: int, delta: int) -> dict:
    """Shift every absolute offset at/after *insertion_address* by *delta*."""
    moved = 0
    samples = []
    for node in C.walk(function["ScriptBytecode"]):
        if not isinstance(node, dict):
            continue
        for field in OFFSET_FIELDS:
            value = node.get(field)
            if isinstance(value, int) and not isinstance(value, bool) and value >= insertion_address:
                if len(samples) < 8:
                    samples.append({"field": field, "from": value, "to": value + delta})
                node[field] = value + delta
                moved += 1
    function["ScriptBytecodeSize"] = int(function["ScriptBytecodeSize"]) + delta
    return {"shiftedFields": moved, "samples": samples, "delta": delta,
            "insertionAddress": insertion_address}


def _node_at(decoded: dict, address: int):
    return decoded["nodes"][decoded["addressToIndex"][address]]


def cycles(decoded: dict) -> list[list[int]]:
    """All elementary cycles reachable from the function entry (address 0)."""
    entry = decoded["nodes"][0]["address"] if decoded["nodes"] else 0
    colour = {}
    stack = []
    found = []

    def visit(address):
        state = colour.get(address, 0)
        if state == 1:
            if address in stack:
                start = stack.index(address)
                found.append(stack[start:] + [address])
            return
        if state == 2:
            return
        colour[address] = 1
        stack.append(address)
        for _label, target in decoded["edges"].get(address, []):
            visit(target)
        stack.pop()
        colour[address] = 2

    visit(entry)
    return found


def path_exists(decoded: dict, source: int, target: int, blocked: set[int] | None = None) -> bool:
    blocked = set() if blocked is None else set(blocked)
    seen = set()
    todo = [source]
    while todo:
        address = todo.pop()
        if address == target:
            return True
        if address in seen or address in blocked:
            continue
        seen.add(address)
        todo.extend(dest for _label, dest in decoded["edges"].get(address, []))
    return False


def describe(decoded: dict, limits: int = 24) -> list[str]:
    lines = []
    for node in decoded["nodes"][:limits]:
        lines.append(f"{node['address']:6d} {node['kind']:24s} {node['text'][:110]}")
    if len(decoded["nodes"]) > limits:
        lines.append(f"... {len(decoded['nodes']) - limits} more instructions")
    return lines
