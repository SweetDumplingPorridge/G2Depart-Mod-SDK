"""Guard the original attachment purchase transaction at confirmation time."""
from __future__ import annotations

import copy

from r71_selector_fifth_eject import type_node
import r7_heavy_dualammo_common as C
import r71_ammo_shoot_bytecode as D
import r7_merged_cooked_common as K


def patch_research_transaction(asset):
    purchase = K.function_export(asset, "Do_upgrade_attach")
    preview = K.function_export(asset, "creat_check_UI")
    refresh = K.function_export(asset, "update_attach_have")
    button = K.function_export(asset, "update_buttom")
    owners = {export["ObjectName"]: i for i, export in enumerate(asset["Exports"], 1)
              if C.type_name(export) == "FunctionExport"}
    code = purchase["ScriptBytecode"]
    graph = D.decode(asset, purchase)
    debit = 6
    K.require(".use_ECO_tech(1, need_point)" in D.render(asset, code[debit])
          and ".save_attach_player_have(attach_number)" in D.render(asset, code[debit + 1]),
          "original research transaction changed")
    K.require("update_tech_point(" in D.render(asset, code[4]) and
          code[1]["CodeOffset"] == graph["nodes"][12]["address"],
          "research confirmation control flow changed")

    def transplant(source, nodes, renamed=None):
        renamed = renamed or {}
        old_owner = owners[source["ObjectName"]]
        new_owner = owners[purchase["ObjectName"]]
        result = copy.deepcopy(nodes)
        installed = {p["Name"] for p in purchase["LoadedProperties"]}
        locals_by_name = {p["Name"]: p for p in source["LoadedProperties"]}
        for node in C.walk(result):
            if C.type_name(node) != "FFieldPath" or node["ResolvedOwner"] != old_owner:
                continue
            old_name, = node["Path"]
            new_name = renamed.get(old_name, old_name)
            if new_name not in installed:
                prop = copy.deepcopy(locals_by_name[old_name])
                prop["Name"] = new_name
                purchase["LoadedProperties"].append(prop)
                installed.add(new_name)
            node["Path"] = [new_name]
            node["ResolvedOwner"] = new_owner
        return result

    # Re-read the attachment row and its price. The open confirmation dialog
    # may hold old data if another purchase completed after it was created.
    look_up = transplant(preview, preview["ScriptBytecode"][3:7])
    refresh_owned = transplant(refresh, refresh["ScriptBytecode"][2:4])
    contains, invert = transplant(button, button["ScriptBytecode"][18:20],
                                  {"___int_Variable": "attach_number"})
    enough, enough_branch = transplant(preview, preview["ScriptBytecode"][8:10])
    need_point = code[2]["Expression"]["Parameters"][0]
    current_cost = enough["AssignmentExpression"]["Parameters"][1]
    replace_cost = type_node("EX_Let", Value=need_point["Variable"], Variable=need_point,
                             Expression=current_cost)
    not_owned = type_node("EX_JumpIfNot", CodeOffset=0,
                          BooleanExpression=invert["VariableExpression"])
    guarded = [*look_up, *refresh_owned, contains, invert, not_owned, code[4], enough,
               enough_branch, replace_cost, *code[2:4], code[5]]

    # EDL must create the imports referenced by the graft before these
    # expressions deserialize. The copied row local also needs its struct.
    create = purchase["CreateBeforeSerializationDependencies"]
    for node in C.walk(guarded):
        references = [node.get("StackNode"), node.get("ResolvedOwner")]
        if C.type_name(node) == "EX_ObjectConst":
            references.append(node["Value"])
        for ref in references:
            if isinstance(ref, int) and ref and ref not in create:
                create.append(ref)
    serialize = purchase["SerializationBeforeSerializationDependencies"]
    for ref in preview["SerializationBeforeSerializationDependencies"]:
        if ref not in serialize:
            serialize.append(ref)

    old_start = graph["nodes"][2]["address"]
    old_end = graph["nodes"][debit]["address"]
    D.relocate(purchase, old_end, sum(C.vm_size(n, asset) for n in guarded) - (old_end - old_start))
    for branch in (look_up[-1], not_owned, enough_branch):
        branch["CodeOffset"] = code[1]["CodeOffset"]
    code[2:debit] = guarded
    D.decode(asset, purchase)
