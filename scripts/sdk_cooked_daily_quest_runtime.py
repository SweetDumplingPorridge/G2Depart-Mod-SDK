"""Fail-closed cooked daily kill dispatcher extension; no filesystem side effects.

This reuses the stock eligible-enemy predicate and input-progress route. It does
not claim to support per-quest enemy filters or change native reward behavior.
"""
from copy import deepcopy
import hashlib
import json

from scripts import r71_ammo_shoot_bytecode as D


FUNCTION = "QS_day_kill_enemy_quest"
STOCK_BYTECODE_SHA256 = "974a2442eb9f57e73a59dd8cd5b8ae5fef48abbf53d602535ca6306be564c772"
STOCK_1054_BYTECODE_SHA256 = "552000dcf3073dcd14bcf2897290d4185698610729f12dad94e49b76d13a428a"
BLOCK_SIZE = 384


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def extend_daily_quest_runtime(player, quest_ids):
    """Return an isolated player asset with deterministic additional dispatchers.

    IDs must be unique integer values in 6001..9999. A second application or
    any drift in the frozen stock function is rejected rather than relocated
    with approximate offsets. Empty input returns an unchanged deep copy.
    """
    ids = list(quest_ids)
    _require(all(type(value) is int and 6001 <= value <= 9999 for value in ids),
             "daily quest IDs must be integer values in 6001..9999")
    _require(len(ids) == len(set(ids)), "duplicate daily quest IDs")
    result = deepcopy(player)
    if not ids:
        return result
    matches = [e for e in result.get("Exports", []) if e.get("ObjectName") == FUNCTION]
    _require(len(matches) == 1, "expected exactly one stock daily kill function")
    fn = matches[0]
    code = fn.get("ScriptBytecode", [])
    digest = hashlib.sha256(json.dumps(code, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    _require(fn.get("ScriptBytecodeSize") == 1297 and len(code) == 42
             and digest in (STOCK_BYTECODE_SHA256, STOCK_1054_BYTECODE_SHA256),
             "daily kill function source drift or repeated extension")
    decoded = D.decode(result, fn)
    nodes = decoded["nodes"]
    _require(nodes[3]["address"] == 107 and nodes[13]["address"] == 491,
             "stock donor boundaries drifted")
    _require("QS_quest_index_02_current" in nodes[0]["text"]
             and "Greater_IntInt" in nodes[1]["text"]
             and D.type_name(code[2]) == "EX_JumpIfNot",
             "stock current-task guard drifted")
    for quest_id in (4501, 4502, 4503):
        _require(any(f"QS_request_input_class({quest_id}, 1," in n["text"] for n in nodes),
                 "stock 450x dispatcher drifted")
    _require(result["Imports"][811]["ObjectName"] == "table_enemy_day_info",
             "eligible-enemy table import drifted")
    # All mutable data comes from deepcopy. Reuse the donor's already declared
    # locals; Context.Offset fields are expression lengths, not code addresses.
    donor = deepcopy(code[3:13])
    _require([i for i, n in enumerate(donor) if D.type_name(n) == "EX_JumpIfNot"] == [2, 6, 8],
             "donor branch shape drifted")
    prefix = []
    for block, quest_id in enumerate(sorted(ids)):
        clone = deepcopy(donor)
        clone[0]["Expression"]["Value"] = quest_id
        clone[9]["ContextExpression"]["Parameters"][0]["Value"] = quest_id
        for index in (2, 6, 8):
            clone[index]["CodeOffset"] = (block + 1) * BLOCK_SIZE
        prefix.extend(clone)
    D.relocate(fn, 0, BLOCK_SIZE * len(ids))
    fn["ScriptBytecode"] = prefix + fn["ScriptBytecode"]
    checked = D.decode(result, fn)
    _require(len(checked["nodes"]) == 42 + 10 * len(ids), "extension node count mismatch")
    # Exact decoding verifies every absolute jump lands on an instruction. Also
    # verify block starts/end and the unmodified stock tail's shifted start.
    for block in range(len(ids) + 1):
        _require(checked["nodes"][block * 10]["address"] == block * BLOCK_SIZE,
                 "extension block boundary mismatch")
    return result
