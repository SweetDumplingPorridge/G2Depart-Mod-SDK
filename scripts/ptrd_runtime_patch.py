"""Extend the observed runtime IK, ammunition and attachment dispatch paths."""

import copy
import json
from pathlib import Path
import subprocess

import ptrd_ui_patch as UI
import build_ptrd_mod as DATA

ROOT = Path(__file__).resolve().parents[1]
ROW_PATTERN = {1: 5, 2: 1, 3: 2, 4: 3, 5: 4, 6: 6, 7: 7, 8: 8}
# Per-second [PTRD:r24] combat trace through PrintString. Off by default: it
# spams the log and the AI stop-firing investigation is closed.
AI_COMBAT_LOG = False


def gun_switches(asset, function):
    fields = {field["Name"]: field for field in function["LoadedProperties"]}
    for switch in UI.nodes(function["ScriptBytecode"]):
        if UI.type_name(switch) != "EX_SwitchValue" or "Variable" not in switch["IndexTerm"]:
            continue
        field = fields.get(UI.variable_name(switch["IndexTerm"]), {})
        reference = field.get("Enum", 0)
        if reference < 0 and asset["Imports"][-reference - 1]["ObjectName"] == "00_gun_type":
            yield switch


def patch_function(asset, name, empty=False):
    function = UI.function_export(asset, name)
    assignments = {UI.variable_name(node["Variable"]): node for node in function["ScriptBytecode"]
                   if UI.type_name(node) == "EX_Let" and "Variable" in node["Variable"]}
    count = 0
    for switch in gun_switches(asset, function):
        cases = {case["CaseIndexValueTerm"].get("Value"): case for case in switch["Cases"]}
        assert set(cases) == set(range(13)), (name, set(cases))
        before = copy.deepcopy(switch["Cases"][:10])
        spare = cases[12]
        values = {}
        for index, case in cases.items():
            if "Variable" in case["CaseTerm"]:
                assignment = assignments.get(UI.variable_name(case["CaseTerm"]))
                if assignment:
                    values[index] = assignment["Expression"].get("Value")
        spare["CaseIndexValueTerm"]["Value"] = 13
        if not empty and all(values.get(index) == value for index, value in ROW_PATTERN.items()):
            # This dispatch chooses Table_gun_data row IDs, not animation types.
            target = UI.variable_name(spare["CaseTerm"])
            assignment = assignments[target]
            assert UI.type_name(assignment["Expression"]) == "EX_IntConst"
            assert assignment["Expression"]["Value"] == 0
            assert sum(UI.variable_name(case["CaseTerm"]) == target for case in cases.values()
                       if "Variable" in case["CaseTerm"]) == 1
            assignment["Expression"]["Value"] = 10
        elif not empty:
            # Both term kinds occupy one opcode plus one FProperty pointer in
            # the VM; changing the referenced field keeps every jump offset.
            fixed = {"EX_LocalVariable", "EX_InstanceVariable", "EX_LocalOutVariable"}
            assert UI.type_name(spare["CaseTerm"]) in fixed
            assert UI.type_name(cases[6]["CaseTerm"]) in fixed
            spare["CaseTerm"] = copy.deepcopy(cases[6]["CaseTerm"])
        assert switch["Cases"][:10] == before, name
        count += 1
    assert count, f"No typed gun dispatch found in {name}"
    return count


def patch_typed_dispatch(asset, name, index_variable, count, field_type, empty_value, sniper_value, ptrd_value=None):
    function = UI.function_export(asset, name)
    fields = {field["Name"]: field for field in function["LoadedProperties"]}
    assignments = {}
    for node in function["ScriptBytecode"]:
        if UI.type_name(node) == "EX_Let" and "Variable" in node["Variable"]:
            value = node["Expression"]
            if UI.type_name(value) in ("EX_NameConst", "EX_ByteConst", "EX_FloatConst", "EX_IntConst"):
                assignments[UI.variable_name(node["Variable"])] = value["Value"]

    switches = [switch for switch in gun_switches(asset, function)
                if UI.variable_name(switch["IndexTerm"]) == index_variable]
    assert len(switches) == count, (name, len(switches))
    for switch in switches:
        cases = {case["CaseIndexValueTerm"].get("Value"): case for case in switch["Cases"]}
        assert set(cases) == set(range(13)), name
        spare = cases[12]
        sniper = cases[6]["CaseTerm"]
        assert UI.type_name(spare["CaseTerm"]) == UI.type_name(sniper) == "EX_LocalVariable"
        sniper_name = UI.variable_name(sniper)
        assert assignments.get(sniper_name, sniper_name) == sniper_value
        assert assignments[UI.variable_name(spare["CaseTerm"])] == empty_value
        default_name = UI.variable_name(switch["DefaultTerm"])
        assert fields[default_name]["SerializedType"] == field_type
        assert assignments.get(default_name, empty_value) == empty_value
        spare["CaseIndexValueTerm"]["Value"] = 13
        if ptrd_value is None:
            spare["CaseTerm"] = copy.deepcopy(sniper)
        else:
            assert UI.type_name(spare["CaseTerm"]) == "EX_LocalVariable"
            spare_name = UI.variable_name(spare["CaseTerm"])
            assert sum(UI.variable_name(case["CaseTerm"]) == spare_name for case in cases.values()) == 1
            assignment = next(node for node in function["ScriptBytecode"]
                              if UI.type_name(node) == "EX_Let" and "Variable" in node["Variable"]
                              and UI.variable_name(node["Variable"]) == spare_name)
            assignment["Expression"]["Value"] = ptrd_value
    return len(switches)


def guard_duplicate_ptrd(asset):
    function = UI.function_export(asset, "change_weapon_and_update")
    code = function["ScriptBytecode"]
    assert len(code) == 35 and UI.type_name(code[0]) == "EX_LetBool"
    local_owner = asset["Exports"].index(function) + 1
    class_owner = function["OuterIndex"]

    def expression(kind, **fields):
        return {"$type": UI.EXPRESSION + kind + ", UAssetAPI", **fields}

    def variable(name, local=True):
        pointer = {
            "$type": "UAssetAPI.Kismet.Bytecode.KismetPropertyPointer, UAssetAPI",
            "New": {
                "$type": "UAssetAPI.UnrealTypes.FFieldPath, UAssetAPI",
                "Path": [name],
                "ResolvedOwner": local_owner if local else class_owner,
            },
        }
        return expression("EX_LocalVariable" if local else "EX_InstanceVariable", Variable=pointer)

    imports = {item["ObjectName"]: -i - 1 for i, item in enumerate(asset["Imports"])
               if item["ClassName"] == "Function"}

    def call(name, *args):
        return expression("EX_CallMath", StackNode=imports[name], Parameters=list(args))

    def opposite_has_ptrd(slot, opposite):
        return call("BooleanAND",
                    call("EqualEqual_IntInt", variable("weapon_slot"), expression("EX_IntConst", Value=slot)),
                    call("EqualEqual_IntInt", variable(opposite, False), expression("EX_IntConst", Value=10)))

    player_conflict = call("BooleanAND",
                           call("Not_PreBool", variable("skill_same_weapon", False)),
                           call("BooleanOR", opposite_has_ptrd(1, "weapon_2"), opposite_has_ptrd(2, "weapon_1")))
    offline_ai = call("BooleanAND", variable("AI_is_select?", False),
                      call("Not_PreBool", variable("online_mode?", False)))
    ai_conflict = call("BooleanAND", offline_ai,
                       call("BooleanAND", call("Not_PreBool", variable("skill_same_weapon_AI", False)),
                            call("BooleanOR", opposite_has_ptrd(4, "weapon_AI_2"), opposite_has_ptrd(5, "weapon_AI_1"))))
    duplicate = call("BooleanAND", call("EqualEqual_ByteByte", variable("gun_type"),
                                       expression("EX_ByteConst", Value=13)),
                     call("BooleanOR", player_conflict, ai_conflict))
    temporary = copy.deepcopy(code[0]["VariableExpression"])

    def vm_size(node):
        kind = UI.type_name(node)
        if kind == "EX_CallMath":
            # Opcode, 64-bit function pointer, operands and EX_EndFunctionParms.
            return 10 + sum(vm_size(arg) for arg in node["Parameters"])
        return {"EX_LocalVariable": 9, "EX_InstanceVariable": 9,
                "EX_ByteConst": 2, "EX_IntConst": 5}[kind]

    # EX_LetBool plus its destination, EX_JumpIfNot plus its operands,
    # and EX_Return EX_Nothing. Original jumps stay relative to the same code.
    extra_bytes = 1 + vm_size(temporary) + vm_size(duplicate) + 5 + vm_size(temporary) + 2
    for node in UI.nodes(code):
        if "CodeOffset" in node:
            assert UI.type_name(node) in ("EX_Jump", "EX_JumpIfNot")
            node["CodeOffset"] += extra_bytes
        assert UI.type_name(node) not in ("EX_SwitchValue", "EX_PushExecutionFlow", "EX_ComputedJump")
    code[:0] = [
        expression("EX_LetBool", VariableExpression=temporary, AssignmentExpression=duplicate),
        expression("EX_JumpIfNot", CodeOffset=extra_bytes, BooleanExpression=copy.deepcopy(temporary)),
        expression("EX_Return", ReturnExpression=expression("EX_Nothing")),
    ]
    function["ScriptBytecodeSize"] += extra_bytes
    return extra_bytes


UBERGRAPH_DISPATCHES = {
    "Player_BP_Child": ("___byte_Variable_48", 4, "NameProperty", "None", "S_gun_01"),
    "Player_BP_AI_friend": ("___byte_Variable_35", 4, "NameProperty", "None", "S_gun_01"),
    "UI_crosshair_weapon_show": ("___byte_Variable_13", 1, "ByteProperty", 0, 3),
    "W_Crosshair": ("___byte_Variable_8", 1, "FloatProperty", "+0", 5.0),
    "W_UI_main_right": ("___byte_Variable_19", 1, "ByteProperty", 0, 3),
}


def patch_shooting_range(asset):
    function = UI.function_export(asset, "set_shooting_range")
    code = function["ScriptBytecode"]
    assert len(code) == 52 and function["ScriptBytecodeSize"] == 1553
    assert UI.type_name(code[20]) == "EX_Jump" and code[20]["CodeOffset"] == 1550
    assert UI.type_name(code[-2]) == "EX_Return" and UI.type_name(code[-1]) == "EX_EndOfScript"
    compare, sniper_branch = copy.deepcopy(code[12:14])
    key = compare["AssignmentExpression"]["Parameters"][1]
    assert UI.type_name(key) == "EX_ByteConst" and key["Value"] == 6
    assert UI.type_name(sniper_branch) == "EX_JumpIfNot" and sniper_branch["CodeOffset"] == 455
    key["Value"] = 13
    return_branch = copy.deepcopy(code[20])
    # Append only at the old end marker so all existing instruction offsets
    # survive. The original default now enters the PTRD-only branch.
    code[20]["CodeOffset"] = function["ScriptBytecodeSize"] - 1
    code[-1:-1] = [compare, sniper_branch, return_branch]
    function["ScriptBytecodeSize"] += 50  # VM sizes of the three instructions.
    return 1


def patch_shooting_trace(asset, name):
    pop_index, sniper_target = {
        "Player_BP_Child": (23133, 626023),
        "Player_BP_AI_friend": (11951, 335930),
    }[name]
    return extend_gun_type_dispatch(asset, name, pop_index, 9, sniper_target)


def patch_reload_input(asset):
    return extend_gun_type_dispatch(asset, "Player_BP_Child", 29681, 8, 783718)


def patch_reload_ammo(asset):
    # Patch from the highest instruction index down so earlier indices stay valid.
    player = "Player_BP_Child"
    return (
        extend_gun_type_dispatch(asset, player, 30068, 8, 795035)
        + extend_gun_type_dispatch(asset, player, 29997, 8, 790443)
    )


def patch_ai_reload_ammo(asset):
    ai = "Player_BP_AI_friend"
    return (
        extend_gun_type_dispatch(asset, ai, 17327, 8, 463996)
        # AI_reload reaches the gun-type check at 461722 before the
        # magazine-capacity check and the native montage entry.
        + extend_gun_type_dispatch(asset, ai, 17308, 8, 461616)
        + extend_gun_type_dispatch(asset, ai, 17258, 8, 460417)
    )


def patch_ai_ptrd_full_reload(asset):
    attack = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")
    code = attack["ScriptBytecode"]
    for index, address in ((17484, 467167), (17478, 466916)):
        original = code[index]
        modified = copy.deepcopy(original)
        factor = modified["Expression"]["Parameters"][1]
        assert UI.type_name(factor) == "EX_FloatConst" and factor["Value"] == 0.75
        assert code[index + 1]["Parameters"][1] == original["Variable"]
        modified["Expression"]["Parameters"][1] = call_math(
            asset, "SelectFloat", expression("EX_FloatConst", Value=1.0), factor, is_ptrd(asset))
        tail = attack["ScriptBytecodeSize"] - 1
        resume = address + value_size(original)
        redirect_block(code, index, 1, address, tail)
        branch = [modified, jump(resume)]
        code[-1:-1] = branch
        attack["ScriptBytecodeSize"] += sum(map(value_size, branch))

    rounds = variable_ref(code[855:856], "EX_InstanceVariable", "Ammo_current_state")
    loaded = call_math(asset, "Greater_IntInt", rounds, expression("EX_IntConst", Value=0))
    reloading = variable_ref(code[618:619], "EX_InstanceVariable", "Is_reloading?")
    for name, condition in (("reloading_ammo", loaded), ("AI_shoot_event_loop", reloading)):
        entry = UI.function_export(asset, name)
        entry_code = entry["ScriptBytecode"]
        assert entry["ScriptBytecodeSize"] == 18 and UI.type_name(entry_code[1]) == "EX_Return"
        blocked = call_math(asset, "BooleanAND", is_ptrd(asset), condition)
        guard = jump_unless(blocked, 0)
        early_return = copy.deepcopy(entry_code[1])
        guard["CodeOffset"] = value_size(guard) + value_size(early_return)
        entry_code[0:0] = [guard, early_return]
        entry["ScriptBytecodeSize"] += guard["CodeOffset"]
    return 4


def extend_gun_type_dispatch(asset, name, pop_index, last_gun_type, sniper_target):
    function = UI.function_export(asset, "ExecuteUbergraph_" + name)
    code = function["ScriptBytecode"]
    check_last, jump_last, default_exit = code[pop_index - 2:pop_index + 1]
    sniper_index = pop_index - 2 * (last_gun_type - 6 + 1)
    check_sniper, jump_sniper = copy.deepcopy(code[sniper_index:sniper_index + 2])
    assert [UI.type_name(node) for node in (check_last, jump_last, default_exit)] == [
        "EX_LetBool", "EX_JumpIfNot", "EX_PopExecutionFlow"]
    assert UI.type_name(code[-2]) in ("EX_Return", "EX_PopExecutionFlow", "EX_Jump")
    assert UI.type_name(code[-1]) == "EX_EndOfScript"
    last_key = check_last["AssignmentExpression"]["Parameters"][1]
    assert UI.type_name(last_key) == "EX_ByteConst" and last_key["Value"] == last_gun_type
    key = check_sniper["AssignmentExpression"]["Parameters"][1]
    assert UI.type_name(key) == "EX_ByteConst" and key["Value"] == 6
    assert UI.type_name(jump_sniper) == "EX_JumpIfNot"
    assert jump_sniper["CodeOffset"] == sniper_target
    for compare in (check_last, check_sniper):
        condition = compare["AssignmentExpression"]
        assert UI.type_name(condition) == "EX_CallMath"
        assert asset["Imports"][-condition["StackNode"] - 1]["ObjectName"] == "NotEqual_ByteByte"
        assert UI.variable_name(condition["Parameters"][0]) == "Gun_type_Emnu"

    # The final comparison and conditional jump occupy 45 VM bytes, followed
    # by a one-byte flow pop. Its matching case starts immediately afterward.
    block_size = 46
    after = jump_last["CodeOffset"]
    start = after - block_size
    for node in UI.nodes(code):
        for field in ("CodeOffset", "PushingAddress", "EndGotoOffset", "NextOffset"):
            if field in node:
                assert not start < node[field] < after, (name, field, node[field])
    tail = function["ScriptBytecodeSize"] - 1
    key["Value"] = 13
    code[pop_index - 2:pop_index + 1] = [
        {"$type": UI.EXPRESSION + "EX_Jump, UAssetAPI", "CodeOffset": tail},
        *[{"$type": UI.EXPRESSION + "EX_Nothing, UAssetAPI"} for _ in range(block_size - 5)],
    ]
    code[-1:-1] = [check_last, jump_last, check_sniper, jump_sniper, default_exit]
    function["ScriptBytecodeSize"] += block_size + 45
    return 1


def expression(kind, **fields):
    return {"$type": UI.EXPRESSION + kind + ", UAssetAPI", **fields}


def call_math(asset, name, *parameters):
    index = next(-index - 1 for index, item in enumerate(asset["Imports"])
                 if item["ObjectName"] == name and item["ClassName"] == "Function")
    return expression("EX_CallMath", StackNode=index, Parameters=list(parameters))


def variable_ref(code, kind, name):
    return copy.deepcopy(next(node for node in UI.nodes(code)
                              if UI.type_name(node) == kind and UI.variable_name(node) == name))


def value_size(node):
    kind = UI.type_name(node)
    if kind in ("EX_CallMath", "EX_FinalFunction", "EX_LocalFinalFunction"):
        return 10 + sum(value_size(arg) for arg in node["Parameters"])
    if kind in ("EX_LocalVirtualFunction", "EX_VirtualFunction"):
        # Virtual calls carry a 12-byte script name instead of a function pointer.
        return 14 + sum(value_size(arg) for arg in node["Parameters"])
    if kind in ("EX_LetBool", "EX_LetObj"):
        return 1 + value_size(node["VariableExpression"]) + value_size(node["AssignmentExpression"])
    if kind == "EX_Let":
        return 9 + value_size(node["Variable"]) + value_size(node["Expression"])
    if kind == "EX_Context":
        return 13 + value_size(node["ObjectExpression"]) + value_size(node["ContextExpression"])
    if kind == "EX_DynamicCast":
        return 9 + value_size(node["Target"])
    if kind == "EX_StructMemberContext":
        return 9 + value_size(node["StructExpression"])
    if kind == "EX_SetArray":
        return 2 + value_size(node["AssigningProperty"]) + sum(map(value_size, node["Elements"]))
    if kind in ("EX_JumpIfNot", "EX_PopExecutionFlowIfNot"):
        return (5 if kind == "EX_JumpIfNot" else 1) + value_size(node["BooleanExpression"])
    if kind == "EX_StructConst":
        return 14 + sum(map(value_size, node["Value"]))
    if kind == "EX_SwitchValue":
        return (7 + value_size(node["IndexTerm"]) + value_size(node["DefaultTerm"])
                + sum(4 + value_size(case["CaseIndexValueTerm"]) + value_size(case["CaseTerm"])
                      for case in node["Cases"]))
    if kind == "EX_StringConst":
        return 2 + len(node["Value"].encode("ascii"))
    if kind == "EX_Return":
        return 1 + value_size(node["ReturnExpression"])
    return {"EX_LocalVariable": 9, "EX_LocalOutVariable": 9, "EX_InstanceVariable": 9,
            "EX_ByteConst": 2, "EX_FloatConst": 5, "EX_IntConst": 5, "EX_ObjectConst": 9,
            "EX_NameConst": 13, "EX_Jump": 5, "EX_True": 1, "EX_False": 1, "EX_Self": 1,
            "EX_PopExecutionFlow": 1, "EX_Nothing": 1}[kind]


def jump(offset):
    return expression("EX_Jump", CodeOffset=offset)


def jump_unless(condition, offset):
    return expression("EX_JumpIfNot", CodeOffset=offset, BooleanExpression=condition)


def redirect_block(code, index, count, address, tail):
    original = code[index:index + count]
    size = sum(map(value_size, original))
    assert size >= 5
    for node in UI.nodes(code):
        for field in ("CodeOffset", "PushingAddress", "EndGotoOffset", "NextOffset"):
            assert field not in node or not address < node[field] < address + size, (index, field, node)
    code[index:index + count] = [jump(tail), *[expression("EX_Nothing") for _ in range(size - 5)]]
    return original


def patch_ptrd_root_grip(asset, name):
    function = UI.function_export(asset, name)
    code = function["ScriptBytecode"]
    delta = int(name.endswith("_NPC"))
    index = 59 + delta
    original = code[index]
    marker = original["ObjectExpression"]
    assert UI.variable_name(marker) == "SM_Grip_IK"
    address = code[24 + delta]["CodeOffset"] + sum(map(value_size, code[38 + delta:index]))
    resume = address + value_size(original)
    assert resume + 1 == code[8 + delta]["PushingAddress"]
    tail = function["ScriptBytecodeSize"] - 1

    def imported(owner, method):
        imports = asset["Imports"]
        outer = next(-i - 1 for i, item in enumerate(imports) if item["ObjectName"] == owner)
        for i, item in enumerate(imports):
            if item["ObjectName"] == method and item["OuterIndex"] == outer:
                return -i - 1
        item = copy.deepcopy(next(item for item in imports if item["ClassName"] == "Function"))
        item.update(ObjectName=method, OuterIndex=outer)
        imports.append(item)
        if method not in asset["NameMap"]:
            asset["NameMap"].append(method)
        return -len(imports)

    eq = imported("KismetMathLibrary", "EqualEqual_ByteByte")
    root_getter = imported("Actor", "K2_GetRootComponent")
    attach_method = imported("SceneComponent", "K2_AttachToComponent")
    for method in (eq, root_getter, attach_method):
        deps = function["SerializationBeforeSerializationDependencies"]
        if method not in deps:
            deps.append(method)
    selection = code[52 + delta]["Variable"]
    is_ptrd = expression("EX_CallMath", StackNode=eq,
                         Parameters=[selection, expression("EX_ByteConst", Value=13)])
    grip = copy.deepcopy(original)
    root = expression("EX_FinalFunction", StackNode=root_getter, Parameters=[])
    relative = expression("EX_ByteConst", Value=0)
    attach = expression("EX_FinalFunction", StackNode=attach_method,
                        Parameters=[root, expression("EX_NameConst", Value="None"),
                                    relative, relative, relative, expression("EX_False")])
    grip.update(ContextExpression=attach, Offset=value_size(attach))
    guard = jump_unless(is_ptrd, 0)
    guard["CodeOffset"] = tail + value_size(guard) + value_size(grip)
    branch = [guard, grip, original, jump(resume)]
    redirect_block(code, index, 1, address, tail)
    code[-1:-1] = branch
    function["ScriptBytecodeSize"] += sum(map(value_size, branch))
    return 1


def patch_ptrd_penetration(asset, name):
    function = UI.function_export(asset, "ExecuteUbergraph_" + name)
    code = function["ScriptBytecode"]
    player = name == "Player_BP_Child"
    index, loop_jump, get_index, bonus_guard, bonus_anchor = (
        (23782, 23959, 23797, 23905, 23901) if player else (12524, 12683, 12539, 12635, 12631)
    )
    init, trace, length, compare, test, damage, counter_init, array_index = code[index:index + 8]
    assert UI.type_name(test) == "EX_JumpIfNot" and UI.type_name(code[loop_jump]) == "EX_Jump"
    # The native loop back edge points to Array_Length immediately after array_index.
    resume = code[loop_jump]["CodeOffset"] - sum(map(value_size, (length, compare, test, damage, counter_init, array_index)))
    address = resume - value_size(trace) - value_size(init)
    params = trace["AssignmentExpression"]["Parameters"]
    ignore, hits = params[5], params[7]
    chunk = variable_ref(code, "EX_LocalVariable", "CallFunc_LineTraceMulti_OutHits_2" if player
                         else "CallFunc_LineTraceMulti_OutHits_1")
    seen = variable_ref(code, "EX_LocalVariable", "K2Node_MakeArray_Array_40" if player
                        else "K2Node_MakeArray_Array_17")
    assert len({UI.variable_name(v) for v in (ignore, hits, chunk, seen)}) == 4
    iterator = counter_init["Variable"]
    hit_length = length["Variable"]
    trace_succeeded = trace["VariableExpression"]
    get_hit, _, break_hit = copy.deepcopy(code[get_index:get_index + 3])
    temporary_hit = get_hit["ContextExpression"]["Parameters"][2]
    get_hit["ContextExpression"]["Parameters"] = [chunk, iterator, temporary_hit]
    assert len(break_hit["Parameters"]) == 18
    blocking, actor = (break_hit["Parameters"][i] for i in (1, 10))
    assert "bBlockingHit" in UI.variable_name(blocking) and "HitActor" in UI.variable_name(actor)

    def array_call(method, args, result=None):
        stack = next(-i - 1 for i, item in enumerate(asset["Imports"])
                     if item["ObjectName"] == method and item["ClassName"] == "Function")
        call = expression("EX_FinalFunction", StackNode=stack, Parameters=args)
        context = copy.deepcopy(get_hit)
        context.update(Offset=value_size(call), ContextExpression=call)
        if result is not None:
            context["RValuePointer"] = result["Variable"]
        return context

    chunk_trace = copy.deepcopy(trace)
    chunk_trace["AssignmentExpression"]["Parameters"][7] = chunk
    chunk_length = copy.deepcopy(length)
    chunk_length["Expression"] = array_call("Array_Length", [chunk], hit_length)
    zero = expression("EX_IntConst", Value=0)
    increment = copy.deepcopy(counter_init)
    increment["Expression"] = call_math(asset, "Add_IntInt", iterator, expression("EX_IntConst", Value=1))
    pawn = next(-i - 1 for i, item in enumerate(asset["Imports"])
                if item["ObjectName"] == "Pawn" and item["ClassName"] == "Class")
    is_pawn = call_math(asset, "IsValid", expression("EX_DynamicCast", ClassPtr=pawn, Target=actor))
    actor_tag = next(n for n in UI.nodes(code[get_index:get_index + 40])
                     if UI.type_name(n) == "EX_Context"
                     and n["ContextExpression"].get("StackNode", 0) < 0
                     and asset["Imports"][-n["ContextExpression"]["StackNode"] - 1]["ObjectName"] == "ActorHasTag"
                     and n["ContextExpression"]["Parameters"][0]["Value"] == "apply_damage")
    damageable = copy.deepcopy(actor_tag)
    damageable["ObjectExpression"] = actor

    tail = function["ScriptBytecodeSize"] - 1
    branch = []
    offset = tail

    def emit(*nodes):
        nonlocal offset
        for node in nodes:
            branch.append(node)
            offset += value_size(node)

    native = jump_unless(is_ptrd(asset), 0)
    done = jump_unless(call_math(asset, "Less_IntInt", iterator, hit_length), resume)
    seen_before = jump_unless(call_math(asset, "Not_PreBool", array_call("Array_Contains", [seen, actor], trace_succeeded)), 0)
    next_hit = jump_unless(blocking, 0)
    emit(native, init, expression("EX_SetArray", AssigningProperty=seen, ArrayInnerProp=None, Elements=[]))
    retrace = offset
    emit(chunk_trace, chunk_length, counter_init)
    iterate = offset
    emit(done, get_hit, break_hit, seen_before, array_call("Array_Add", [seen, actor]),
         array_call("Array_Add", [hits, temporary_hit]))
    seen_before["CodeOffset"] = offset
    emit(next_hit, jump_unless(is_pawn, resume), jump_unless(damageable, resume),
         jump_unless(call_math(asset, "Not_PreBool", array_call("Array_Contains", [ignore, actor], trace_succeeded)), resume),
         array_call("Array_Add", [ignore, actor]), jump(retrace))
    next_hit["CodeOffset"] = offset
    emit(increment, jump(iterate))
    native["CodeOffset"] = offset
    emit(init, trace, jump(resume))
    # The native S61 proc issues a second point-damage event for the same hit.
    assert UI.variable_name(code[bonus_guard]["BooleanExpression"]) == "S61_on"
    bonus_address = code[bonus_anchor]["PushingAddress"]
    bonus_tail = offset
    bonus = expression("EX_PopExecutionFlowIfNot", BooleanExpression=call_math(
        asset, "BooleanAND", code[bonus_guard]["BooleanExpression"],
        call_math(asset, "Not_PreBool", is_ptrd(asset))))
    emit(bonus, jump(bonus_address + value_size(code[bonus_guard])))
    redirect_block(code, bonus_guard, 1, bonus_address, bonus_tail)
    redirect_block(code, index, 2, address, tail)
    code[-1:-1] = branch
    function["ScriptBytecodeSize"] = offset + 1
    return 1


def patch_ai_ptrd_combat_priority(asset):
    attack = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")
    code = attack["ScriptBytecode"]
    index = 626
    target = variable_ref(code[627:628], "EX_InstanceVariable", "AI_target_current")
    armed = variable_ref(code[898:899], "EX_InstanceVariable", "handle_weapon")
    held_weapon = variable_ref(code, "EX_InstanceVariable", "AA_weapon_main")
    rounds = variable_ref(code[855:856], "EX_InstanceVariable", "Ammo_current_state")
    capacity = variable_ref(code, "EX_InstanceVariable", "Ammo_max_current")
    zero = expression("EX_IntConst", Value=0)
    has_magazine = call_math(asset, "Greater_IntInt", capacity, zero)
    empty = call_math(asset, "LessEqual_IntInt", rounds, zero)
    can_use_ptrd = [is_ptrd(asset), armed, call_math(asset, "IsValid", held_weapon), has_magazine]

    # This callback's native retry resumes at 16342. Both native range/LOS
    # failures lead to Delay at 17293, which anchors the instruction sizes.
    assert code[628]["CodeOffset"] == code[630]["CodeOffset"] == 17293
    assert 16342 + sum(map(value_size, code[618:645])) == 17293
    address = 16342 + sum(map(value_size, code[618:index]))
    native = code[index]
    resume = address + value_size(native)
    tail = attack["ScriptBytecodeSize"] - 1
    checks = [jump_unless(condition, 0) for condition in (*can_use_ptrd, empty)]
    reload = code[858]
    assert reload["VirtualFunctionName"] == "AI_reload"
    # The native attack entry has already excluded reloading, weapon changes
    # and busy actions. Let the same reload event enforce its own conditions.
    retry = jump(code[625]["CodeOffset"])
    fallback = tail + sum(map(value_size, (*checks, reload, retry)))
    for check in checks:
        check["CodeOffset"] = fallback
    branch = [*checks, reload, retry, native, jump(resume)]
    redirect_block(code, index, 1, address, tail)
    code[-1:-1] = branch
    attack["ScriptBytecodeSize"] = tail + sum(map(value_size, branch)) + 1

    retreat = UI.function_export(asset, "AI_move_away_from_target")
    retreat_code = retreat["ScriptBytecode"]
    assert retreat["ScriptBytecodeSize"] == 18
    assert UI.type_name(retreat_code[0]) == "EX_LocalFinalFunction"
    guards = [jump_unless(condition, 0) for condition in
              (*can_use_ptrd, call_math(asset, "IsValid", target), ai_target_is_close(asset, target))]
    hold = copy.deepcopy(retreat_code[-2])
    original_entry = sum(map(value_size, (*guards, hold)))
    for guard in guards:
        guard["CodeOffset"] = original_entry
    retreat_code[0:0] = [*guards, hold]
    retreat["ScriptBytecodeSize"] += original_entry
    return 2


def patch_ai_ptrd_reload_completion(asset):
    attack = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")
    code = attack["ScriptBytecode"]
    index = 1885
    native = code[index:index + 3]
    flags = [UI.variable_name(n["VariableExpression"]) for n in native]
    assert flags == ["Is_reloading?", "Is_N-shotgun_reloading?", "sprint_door_close"]
    assert UI.type_name(code[index - 1]) == "EX_PopExecutionFlowIfNot"
    # Native 48937 is the successful reload continuation, which first
    # applies the montage's interruption guard and then clears these flags.
    assert code[1881]["PushingAddress"] == 49020 and code[1895]["CodeOffset"] == 48937
    address = 48937 + 5 + 5 + value_size(code[1883]) + value_size(code[1884])
    resume = address + sum(map(value_size, native))
    assert resume == 49019 and UI.type_name(code[1888]) == "EX_PopExecutionFlow"
    tail = attack["ScriptBytecodeSize"] - 1
    local = expression("EX_VirtualFunction", VirtualFunctionName="IsLocallyControlled", Parameters=[])
    ammo = variable_ref(code[1951:1952], "EX_InstanceVariable", "Ammo_current_state")
    held = variable_ref(code[898:899], "EX_InstanceVariable", "handle_weapon")
    target = variable_ref(code[627:628], "EX_InstanceVariable", "AI_target_current")
    zero = expression("EX_IntConst", Value=0)
    gates = [jump_unless(condition, 0) for condition in (is_ptrd(asset), local, held)]
    check_empty = jump_unless(call_math(asset, "LessEqual_IntInt", ammo, zero), 0)
    fill = expression("EX_LocalVirtualFunction", VirtualFunctionName="reloading_ammo", Parameters=[])
    prepare = [*gates, check_empty, fill]
    check_empty["CodeOffset"] = tail + sum(map(value_size, prepare))
    restart_checks = [jump_unless(call_math(asset, "IsValid", target), 0),
                      jump_unless(call_math(asset, "Greater_IntInt", ammo, zero), 0)]
    restart = expression("EX_LocalVirtualFunction", VirtualFunctionName="AI_shoot_event_reset",
                         Parameters=[expression("EX_FloatConst", Value=0.25)])
    ptrd_path = [*prepare, *native, *restart_checks, restart, jump(resume)]
    fallback = tail + sum(map(value_size, ptrd_path))
    for gate in gates:
        gate["CodeOffset"] = fallback
    for check in restart_checks:
        check["CodeOffset"] = fallback - 5
    branch = [*ptrd_path, *native, jump(resume)]
    redirect_block(code, index, 3, address, tail)
    code[-1:-1] = branch
    attack["ScriptBytecodeSize"] = tail + sum(map(value_size, branch)) + 1
    return 1


def ai_target_distance(asset, target):
    distance = copy.deepcopy(UI.function_export(asset, "AI_attack_free")["ScriptBytecode"][0]["Expression"])
    distance["Parameters"] = [target]
    return distance


def ai_target_is_close(asset, target):
    return call_math(asset, "LessEqual_FloatFloat", ai_target_distance(asset, target),
                     expression("EX_FloatConst", Value=250.0))


def ai_trace_logger(asset, timer):
    imports = asset["Imports"]
    library = next(-i - 1 for i, item in enumerate(imports) if item["ObjectName"] == "KismetSystemLibrary")
    template = next(item for item in imports if item["OuterIndex"] == library and item["ClassName"] == "Function")
    printed = copy.deepcopy(template)
    printed["ObjectName"] = "PrintString"
    imports.append(printed)
    print_index = -len(imports)
    asset["NameMap"].append("PrintString")
    color = next(-i - 1 for i, item in enumerate(imports) if item["ObjectName"] == "LinearColor")
    timer["SerializationBeforeSerializationDependencies"].extend((print_index, color))

    def write(prefix, fields):
        message = expression("EX_StringConst", Value=prefix)
        for label, value, boolean in fields:
            if boolean:
                value = call_math(asset, "SelectInt", expression("EX_IntConst", Value=1),
                                  expression("EX_IntConst", Value=0), value)
            fragment = call_math(asset, "Concat_StrStr", expression("EX_StringConst", Value=" " + label + "="),
                                 call_math(asset, "Conv_IntToString", value))
            message = call_math(asset, "Concat_StrStr", message, fragment)
        return expression("EX_CallMath", StackNode=print_index, Parameters=[
            expression("EX_Self"), message, expression("EX_False"), expression("EX_True"),
            expression("EX_StructConst", Struct=color, StructSize=16,
                       Value=[expression("EX_FloatConst", Value=1.0) for _ in range(4)]),
            expression("EX_FloatConst", Value=2.0),
        ])

    return write


def patch_ai_ptrd_sense_attack(asset):
    timer = UI.function_export(asset, "AI_sense_loop_event")
    code = timer["ScriptBytecode"]
    assert timer["ScriptBytecodeSize"] == 18 and code[0]["Parameters"][0]["Value"] == 420770
    ubergraph = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")["ScriptBytecode"]
    targeting = UI.function_export(asset, "AI_reload_selecter")["ScriptBytecode"]
    target = variable_ref(targeting, "EX_InstanceVariable", "AI_target_current")
    alive = targeting[2]["AssignmentExpression"]
    assert alive["Parameters"][0]["ObjectExpression"] == target

    def instance(name):
        return variable_ref(ubergraph, "EX_InstanceVariable", name)

    def inactive(name):
        return call_math(asset, "Not_PreBool", instance(name))

    radius = call_math(asset, "Multiply_FloatFloat", instance("shooting_range_LOCO"),
                       expression("EX_FloatConst", Value=1.9500000476837158))
    checks = (
        is_ptrd(asset), expression("EX_VirtualFunction", VirtualFunctionName="IsLocallyControlled", Parameters=[]),
        instance("handle_weapon"), inactive("Is_down?"), inactive("Is_death?"),
        inactive("Is_reloading?"), inactive("Is_changeing_weapon?"),
        call_math(asset, "IsValid", instance("AA_weapon_main")),
        call_math(asset, "IsValid", target), alive,
        call_math(asset, "LessEqual_FloatFloat", ai_target_distance(asset, target), radius),
    )
    guards = [jump_unless(check, 0) for check in checks]
    # The per-second combat trace was only needed while the AI stop-firing bug
    # was open. It prints through PrintString and spams the log, so it is off
    # unless a future investigation needs it again.
    before, visible = [], []
    if AI_COMBAT_LOG:
        log = ai_trace_logger(asset, timer)
        fields = [(label, instance(variable), True) for label, variable in (
            ("held", "handle_weapon"), ("down", "Is_down?"), ("reload", "Is_reloading?"),
            ("ready", "FireDelayComplete"), ("busy", "AI_busy_event"), ("roll", "rolling"),
            ("forcedMove", "AI_ABS_moving"), ("hitStun", "resistence_anim"),
            ("stopInput", "stop_move_input"), ("attackLoop", "attack_loop_on"),
        )]
        fields.extend((("ammo", instance("Ammo_current_state"), False),
                       ("target", call_math(asset, "IsValid", target), True),
                       ("weapon", call_math(asset, "IsValid", instance("AA_weapon_main")), True)))
        before = [log("[PTRD:r24] AI combat", fields)]
    trace = UI.function_export(asset, "AI_shoot_path_trace")
    output = copy.deepcopy(next(prop for prop in trace["LoadedProperties"]
                                if prop["Name"] == "CallFunc_BoxTraceSingle_ReturnValue_3"))
    output["Name"] = "ptrd_sense_los"
    timer["LoadedProperties"].append(output)
    asset["NameMap"].append(output["Name"])
    source = variable_ref(trace["ScriptBytecode"], "EX_LocalVariable", "CallFunc_BoxTraceSingle_ReturnValue_3")
    source["Variable"]["New"].update(Path=[output["Name"]], ResolvedOwner=asset["Exports"].index(timer) + 1)
    probe = expression("EX_LocalVirtualFunction", VirtualFunctionName="AI_shoot_path_trace", Parameters=[source])
    if AI_COMBAT_LOG:
        visible = [ai_trace_logger(asset, timer)("[PTRD:r24] AI shot check", [("los", source, True)])]
    # The standard attack event still owns line of sight, firing cooldown,
    # ammunition, reload, hit reactions and all actual shooting effects.
    fire = expression("EX_LocalVirtualFunction", VirtualFunctionName="AI_shoot_event_loop", Parameters=[])
    branch = [*guards[:2], *before, *guards[2:], probe, *visible, fire]
    end = value_size(code[0]) + sum(map(value_size, branch))
    for guard in guards:
        guard["CodeOffset"] = end
    code[1:1] = branch
    timer["ScriptBytecodeSize"] = end + 3
    return 1


def patch_ai_ptrd_shoot_cadence(asset):
    targeting = UI.function_export(asset, "AI_reload_selecter")["ScriptBytecode"]
    target = variable_ref(targeting, "EX_InstanceVariable", "AI_target_current")
    alive = targeting[2]["AssignmentExpression"]
    assert alive["Parameters"][0]["ObjectExpression"] == target
    for index in (1, 2, 3):
        timer = UI.function_export(asset, f"AI_shoot_event_{index}")
        code = timer["ScriptBytecode"]
        assert timer["ScriptBytecodeSize"] == 18 and UI.type_name(code[1]) == "EX_Return"
        guards = [jump_unless(condition, 0) for condition in
                  (is_ptrd(asset), call_math(asset, "IsValid", target), alive)]
        fire = expression("EX_LocalVirtualFunction", VirtualFunctionName="AI_shoot_event_loop", Parameters=[])
        branch = [*guards, fire, code[1]]
        native = sum(map(value_size, branch))
        for guard in guards:
            guard["CodeOffset"] = native
        code[0:0] = branch
        timer["ScriptBytecodeSize"] += native

    reset = UI.function_export(asset, "AI_shoot_event_reset")
    store_delay = reset["ScriptBytecode"][0]
    assert reset["ScriptBytecodeSize"] == 36 and UI.type_name(store_delay) == "EX_LetValueOnPersistentFrame"
    requested_delay = store_delay["AssignmentExpression"]
    assert UI.variable_name(requested_delay) == "delay_to_reset_shot_loop"
    cap = expression("EX_FloatConst", Value=0.25)
    cap_delay = call_math(asset, "BooleanAND", is_ptrd(asset),
                          call_math(asset, "Greater_FloatFloat", requested_delay, cap))
    new_delay = call_math(asset, "SelectFloat", cap, requested_delay, cap_delay)
    store_delay["AssignmentExpression"] = new_delay
    reset["ScriptBytecodeSize"] += value_size(new_delay) - value_size(requested_delay)
    return 4


def patch_ai_ptrd_close_fire(asset):
    function = UI.function_export(asset, "AI_shoot_path_trace")
    code = function["ScriptBytecode"]
    assert function["ScriptBytecodeSize"] == 4655 and UI.type_name(code[-2]) == "EX_Return"
    ubergraph = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")["ScriptBytecode"]
    target = variable_ref(code, "EX_InstanceVariable", "AI_target_current")
    visible = variable_ref(code, "EX_LocalOutVariable", "can_shoot?")
    down = variable_ref(ubergraph[829:830], "EX_InstanceVariable", "Is_down?")
    head, center, old_probe, read_hit = copy.deepcopy([code[i] for i in (3, 4, 6, 7)])
    head_context = copy.deepcopy(ubergraph[12694]["Expression"])
    assert head_context["ContextExpression"]["VirtualFunctionName"] == "GetSocketLocation"
    head_context["RValuePointer"] = head["Value"]
    head["Expression"] = head_context
    probe = copy.deepcopy(old_probe)
    line_trace = copy.deepcopy(ubergraph[12300]["AssignmentExpression"])
    old_params = old_probe["AssignmentExpression"]["Parameters"]
    line_trace["Parameters"][1:3] = [head["Variable"], center["Variable"]]
    line_trace["Parameters"][5] = old_params[7]
    line_trace["Parameters"][7] = read_hit["Parameters"][0]
    probe["AssignmentExpression"] = line_trace
    assert line_trace["Parameters"][3]["Value"] == 3
    hit = read_hit["Parameters"][10]
    assert "HitActor" in UI.variable_name(hit)

    branch = [
        jump_unless(is_ptrd(asset), 0),
        jump_unless(call_math(asset, "Not_PreBool", visible), 0),
        jump_unless(call_math(asset, "IsValid", target), 0),
        # Upright PTRD can use the ballistic visibility test at ordinary
        # combat distances. The downed firing path retains the close check.
        jump_unless(call_math(asset, "BooleanOR", call_math(asset, "Not_PreBool", down),
                              ai_target_is_close(asset, target)), 0),
    ]
    clear_path = jump_unless(probe["VariableExpression"], 0)
    enemy_class = next(-i - 1 for i, item in enumerate(asset["Imports"])
                       if item["ObjectName"] == "MG_AI_actor_master_C")
    other_enemy = call_math(asset, "BooleanAND", call_math(asset, "Not_PreBool", down),
                            call_math(asset, "IsValid", expression("EX_DynamicCast", ClassPtr=enemy_class, Target=hit)))
    hit_target = jump_unless(call_math(asset, "BooleanOR",
                                     call_math(asset, "EqualEqual_ObjectObject", hit, target), other_enemy), 0)
    checks = [*branch, head, center, probe, clear_path, read_hit, hit_target]
    clear_path["CodeOffset"] = 4652 + sum(map(value_size, checks))
    aim_at_center = copy.deepcopy(code[56])
    assert UI.variable_name(aim_at_center["VariableExpression"]) == "AI_trace_get_body"
    permit = expression("EX_LetBool", VariableExpression=visible, AssignmentExpression=expression("EX_True"))
    actions = [*checks, aim_at_center, permit]
    end = 4652 + sum(map(value_size, actions))
    for guard in (*branch, hit_target):
        guard["CodeOffset"] = end
    code[-2:-2] = actions
    function["ScriptBytecodeSize"] = end + 3
    return 1


def patch_ai_ptrd_close_origin(asset):
    function = UI.function_export(asset, "ExecuteUbergraph_Player_BP_AI_friend")
    code = function["ScriptBytecode"]
    # Start of the original sniper attack branch, before the muzzle assignment.
    index = 12510
    native = code[index]
    assert UI.variable_name(native["Variable"]) == "shooting_trace_start"
    assert UI.variable_name(native["Expression"]) == "CallFunc_K2_GetComponentLocation_ReturnValue_8"
    address = 335930 + sum(map(value_size, code[12507:index]))
    resume = address + value_size(native)
    # Match the existing head socket used when no weapon actor is available.
    socket = next(n for n in code if UI.type_name(n) == "EX_Let"
                  and UI.type_name(n["Variable"]) == "EX_LocalVariable"
                  and UI.variable_name(n["Variable"]) == "CallFunc_GetSocketLocation_ReturnValue_10")
    aim_from_head = copy.deepcopy(native)
    aim_from_head["Expression"] = socket["Variable"]
    target = variable_ref(code[12511:12512], "EX_InstanceVariable", "AI_target_current")
    guards = [jump_unless(is_ptrd(asset), 0), jump_unless(call_math(asset, "IsValid", target), 0),
              jump_unless(ai_target_is_close(asset, target), 0)]
    tail = function["ScriptBytecodeSize"] - 1
    close_path = [*guards, socket, aim_from_head, jump(resume)]
    fallback = tail + sum(map(value_size, close_path))
    for guard in guards:
        guard["CodeOffset"] = fallback
    branch = [*close_path, native, jump(resume)]
    redirect_block(code, index, 1, address, tail)
    code[-1:-1] = branch
    function["ScriptBytecodeSize"] = tail + sum(map(value_size, branch)) + 1
    return 1


def is_ptrd(asset):
    code = UI.function_export(asset, "set_shooting_range")["ScriptBytecode"]
    gun_type = variable_ref(code, "EX_InstanceVariable", "Gun_type_Emnu")
    return call_math(asset, "EqualEqual_ByteByte", gun_type, expression("EX_ByteConst", Value=13))


def patch_ptrd_spread(asset):
    function = UI.function_export(asset, "set_spread_on_shooting")
    code = function["ScriptBytecode"]
    output = code[-3]
    assert UI.type_name(output) == "EX_Let" and UI.variable_name(output["Variable"]) == "spread"
    assert UI.type_name(code[-2]) == "EX_Return" and UI.type_name(code[-1]) == "EX_EndOfScript"
    original = output["Expression"]
    speed = variable_ref(code, "EX_LocalVariable", "CallFunc_VSize_ReturnValue")
    timer = UI.function_export(asset, "set_reloading_timer")["ScriptBytecode"]
    crouching = variable_ref(timer, "EX_InstanceVariable", "IsCrouching")
    stationary = call_math(asset, "LessEqual_FloatFloat", speed, expression("EX_FloatConst", Value=5.0))
    stationary_spread = call_math(
        asset, "SelectFloat", expression("EX_FloatConst", Value=0.20000000298023224),
        expression("EX_FloatConst", Value=35.0), crouching)
    ptrd_spread = call_math(asset, "SelectFloat", stationary_spread,
                            expression("EX_FloatConst", Value=55.0), stationary)
    output["Expression"] = call_math(asset, "SelectFloat", ptrd_spread, original, is_ptrd(asset))
    function["ScriptBytecodeSize"] += value_size(output["Expression"]) - value_size(original)
    return 1


def patch_ptrd_default_ammo(asset, name):
    function = UI.function_export(asset, "Load_bullet_type_current")
    code = function["ScriptBytecode"]
    assert function["ScriptBytecodeSize"] == 18
    assert [UI.type_name(node) for node in code] == ["EX_LocalFinalFunction", "EX_Return", "EX_EndOfScript"]
    ubergraph = UI.function_export(asset, "ExecuteUbergraph_" + name)["ScriptBytecode"]
    start, end = (10879, 10899) if name == "Player_BP_Child" else (4389, 4423)
    load_path = ubergraph[start:end]
    current = variable_ref(load_path, "EX_InstanceVariable", "bullet_type_enum_current")
    is_standard = call_math(asset, "EqualEqual_ByteByte", current, expression("EX_ByteConst", Value=0))
    locally_controlled = expression("EX_VirtualFunction", VirtualFunctionName="IsLocallyControlled", Parameters=[])
    use_ap = call_math(asset, "BooleanAND", locally_controlled,
                       call_math(asset, "BooleanAND", is_ptrd(asset), is_standard))
    actions = []
    if name == "Player_BP_Child":
        active_slot = variable_ref(load_path, "EX_InstanceVariable", "weapon_in_used")
        actions.append(expression("EX_LocalVirtualFunction", VirtualFunctionName="save_bullet_type_by_weapon",
                                  Parameters=[active_slot, expression("EX_ByteConst", Value=5)]))
    actions.append(expression("EX_LocalVirtualFunction", VirtualFunctionName="AOI_bullet_type_current",
                              Parameters=[expression("EX_ByteConst", Value=5),
                                          expression("EX_IntConst", Value=17)]))
    extra_bytes = 5 + value_size(use_ap) + sum(value_size(action) for action in actions)
    code[1:1] = [expression("EX_JumpIfNot", CodeOffset=15 + extra_bytes, BooleanExpression=use_ap), *actions]
    function["ScriptBytecodeSize"] += extra_bytes
    return 1


TARGETS = (
    ("Player_BP_Child", "player_character_BP/01_aya/bp", (
        ("WP_update_weapon_IK_name", False), ("Apply_ECO_Bullet", False))),
    ("Player_BP_AI_friend", "player_character_BP/01_aya/bp", (
        ("WP_update_weapon_IK_name", False),)),
    ("UI_main_weapon_box", "TD_Dynamic_Crosshair/UI_ECO_sys/weapon_box", (
        ("Apply ECO Bullet", False), ("get_weapon_attach_map_by_slot_number_and_weapon", True))),
    ("UI_main_ammo_box", "TD_Dynamic_Crosshair/UI_ECO_sys/ammo_box", (
        ("Apply ECO Bullet", False), ("load_gun_name/type/image_1-3", False),
        ("update_combo_box_option_child_BP_all", False))),
    ("UI_crosshair_weapon_show", "TD_Dynamic_Crosshair/UI_ECO_sys/cross_UI_weapon_show", ()),
    ("W_Crosshair", "TD_Dynamic_Crosshair/UI_main_screen", ()),
    ("W_UI_main_right", "TD_Dynamic_Crosshair/UI_main_screen", ()),
    ("MP_bp_Weapon_main", "WeaponFactory/00_Blueprints_main", ()),
)


def build():
    folder = ROOT / "build/ptrd-runtime"
    records = []
    for name, path, functions in TARGETS:
        source = ROOT / "research/PTRD/json" / (name + ".json")
        if name == "UI_main_weapon_box":
            source = ROOT / "build/ptrd-ui/json" / (name + ".json")
        asset = json.loads(source.read_text(encoding="utf-8-sig"))
        changes = {function: patch_function(asset, function, empty) for function, empty in functions}
        if name == "UI_main_weapon_box":
            changes["duplicate_ptrd_guard_bytes"] = guard_duplicate_ptrd(asset)
        if name in UBERGRAPH_DISPATCHES:
            route = UBERGRAPH_DISPATCHES[name]
            function = "ExecuteUbergraph_" + name
            changes[function] = patch_typed_dispatch(asset, function, *route)
        if name in ("Player_BP_Child", "Player_BP_AI_friend"):
            changes["default_armor_piercing"] = patch_ptrd_default_ammo(asset, name)
            changes["posture_spread"] = patch_ptrd_spread(asset)
            changes["set_shooting_range"] = patch_shooting_range(asset)
            if name == "Player_BP_Child":
                changes["reload_ammo"] = patch_reload_ammo(asset)
                changes["reload_input"] = patch_reload_input(asset)
            else:
                changes["full_reload"] = patch_ai_ptrd_full_reload(asset)
                changes["reload_ammo"] = patch_ai_reload_ammo(asset)
                changes["close_fire"] = patch_ai_ptrd_close_fire(asset)
                changes["reload_hand"] = sum(
                    patch_typed_dispatch(asset, "ExecuteUbergraph_" + name, variable, 1, "ByteProperty", 1, 1)
                    for variable in ("___byte_Variable_58", "___byte_Variable_72",
                                     "___byte_Variable_88", "___byte_Variable_102")
                )
            changes["penetration"] = patch_ptrd_penetration(asset, name)
            if name == "Player_BP_AI_friend":
                changes["close_origin"] = patch_ai_ptrd_close_origin(asset)
            changes["shooting_trace_event"] = patch_shooting_trace(asset, name)
            if name == "Player_BP_AI_friend":
                changes["reload_completion"] = patch_ai_ptrd_reload_completion(asset)
                changes["combat_priority"] = patch_ai_ptrd_combat_priority(asset)
                changes["shoot_cadence"] = patch_ai_ptrd_shoot_cadence(asset)
                changes["sense_attack"] = patch_ai_ptrd_sense_attack(asset)
        if name == "Player_BP_Child":
            changes["ammo_pack_hud"] = patch_typed_dispatch(
                asset, "ExecuteUbergraph_Player_BP_Child", "___byte_Variable_209", 1,
                "IntProperty", 0, "K2Node_Event_ammo_pack")
        if name == "MP_bp_Weapon_main":
            for function in ("set_attach_child_actor", "set_attach_child_actor_NPC"):
                changes[function] = patch_typed_dispatch(asset, function, "___byte_Variable", 1,
                                                         "IntProperty", 0, 6, ptrd_value=10)
                changes[function] += patch_ptrd_root_grip(asset, function)
        json_path = folder / "json" / (name + ".json")
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(asset, ensure_ascii=False, indent=2), encoding="utf-8")
        destination = folder / "G2_depart/Content" / path / (name + ".uasset")
        destination.parent.mkdir(parents=True, exist_ok=True)
        gui = ROOT / "tools/UAssetGUI-v1.1.0/UAssetGUI.exe"
        subprocess.run([str(gui), "fromjson", str(json_path), str(destination)], check=True, timeout=120)
        readback = json_path.with_suffix(".readback.json")
        subprocess.run([str(gui), "tojson", str(destination), str(readback), "VER_UE4_27"], check=True, timeout=120)
        actual = json.loads(readback.read_text(encoding="utf-8-sig"))
        DATA.verify_asset_readback(asset, actual)
        if name == "UI_main_weapon_box":
            function = "change_weapon_and_update"
            assert UI.function_export(actual, function)["ScriptBytecodeSize"] == UI.function_export(asset, function)["ScriptBytecodeSize"]
        if name == "MP_bp_Weapon_main":
            for function in changes:
                assert UI.function_export(actual, function)["ScriptBytecodeSize"] == UI.function_export(asset, function)["ScriptBytecodeSize"]
        if "set_shooting_range" in changes:
            verified_functions = ["set_shooting_range", "ExecuteUbergraph_" + name,
                                  "Load_bullet_type_current", "set_spread_on_shooting"]
            if "close_fire" in changes:
                verified_functions.append("AI_shoot_path_trace")
            if "combat_priority" in changes:
                verified_functions.append("AI_move_away_from_target")
            if "shoot_cadence" in changes:
                verified_functions.extend(("AI_shoot_event_1", "AI_shoot_event_2",
                                           "AI_shoot_event_3", "AI_shoot_event_reset"))
            if "sense_attack" in changes:
                verified_functions.append("AI_sense_loop_event")
            if "full_reload" in changes:
                verified_functions.extend(("reloading_ammo", "AI_shoot_event_loop"))
            for function in verified_functions:
                actual_size = UI.function_export(actual, function)["ScriptBytecodeSize"]
                expected_size = UI.function_export(asset, function)["ScriptBytecodeSize"]
                assert actual_size == expected_size, (name, function, actual_size, expected_size)
        records.append({"asset": name, "functions": changes})
        print(f"Built and verified runtime {name}: {changes}", flush=True)
    (folder / "manifest.json").write_text(json.dumps(records, indent=2), encoding="utf-8")


if __name__ == "__main__":
    build()
