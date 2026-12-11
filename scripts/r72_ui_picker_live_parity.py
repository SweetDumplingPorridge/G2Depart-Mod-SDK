"""R7.2 primary picker B7/B8 real vanilla state refresh registration.

Repair a proven broken R71 UI: donor B7/B8 widgets exist, but only B1..B6
appear in the five get_all arrays, update loops stop at six, and cloned
Border/TextBlock class properties were never registered. Idempotent refusal.
"""
from __future__ import annotations
import copy
import r7_heavy_dualammo_common as C

TEXT_ARRAYS={
    "get_all_buttom":("Button_B6","Button_B"),
    "get_all_border":("Border_B6_hovered","Border_B"),
    "get_all_text_CN":("TextBlock_weapon_name_6_CN","TextBlock_weapon_name_"),
    "get_all_text_EN":("TextBlock_weapon_name_6_EN","TextBlock_weapon_name_"),
    "get_all_text_block":("TextBlock_weapon_name_6_block","TextBlock_weapon_name_"),
}
def require(condition,message):
    if not condition:
        raise ValueError("R72_PICKER_PARITY_BLOCKED: "+message)
def kind(x):return x["$type"].split(",")[0].rsplit(".",1)[-1]
def exported(asset,name):
    match=[x for x in asset["Exports"] if x.get("ObjectName")==name]
    require(len(match)==1,"export "+name+" absent or duplicated")
    return match[0]
def get_field(row,prop):
    return next(x for x in row.get("LoadedProperties",[]) if x.get("Name")==prop)
def instance_ref(node):return node["Variable"]["New"]["Path"][0]
def patch(asset:dict)->dict:
    classes=[e for e in asset["Exports"] if kind(e)=="ClassExport"]
    require(len(classes)==1,"unexpected compiled widget class")
    cl=classes[0]
    existing={p["Name"] for p in cl["LoadedProperties"]}
    rows=(7,8)
    refs=set()
    for row in rows:
        for key,(donor,base) in TEXT_ARRAYS.items():
            if key.startswith("get_all_text"):
                expected=base+str(row)+donor[len(base)+1:]
            else:
                expected=donor.replace("6",str(row))
            exported(asset,expected)
            refs.add(expected)
    props_added=[]
    for row in rows:
        for donor in ("Border_B6_hovered",
                      "TextBlock_weapon_name_6_CN",
                      "TextBlock_weapon_name_6_EN",
                      "TextBlock_weapon_name_6_block"):
            expected=donor.replace("6",str(row))
            require(expected not in existing,"new field already exists "+expected)
            template=get_field(cl,donor)
            p=copy.deepcopy(template)
            p["Name"]=expected
            cl["LoadedProperties"].append(p)
            existing.add(expected)
            if expected not in asset["NameMap"]:
                asset["NameMap"].append(expected)
            props_added.append(expected)
    arrays={}
    for fname,(donor,base) in TEXT_ARRAYS.items():
        fn=exported(asset,fname)
        code=fn["ScriptBytecode"]
        require(kind(code[0])=="EX_SetArray","expected EX_SetArray "+fname)
        refs=[instance_ref(x) if kind(x)=="EX_InstanceVariable" else None
              for x in code[0]["Elements"]]
        require(len(refs)==7 and refs[-1]==donor,
                "six-cell array drift "+fname+" "+repr(refs))
        added=[]
        for row in rows:
            expected=donor.replace("6",str(row))
            new=copy.deepcopy(code[0]["Elements"][-1])
            new["Variable"]["New"]["Path"]=[expected]
            code[0]["Elements"].append(new)
            fn["ScriptBytecodeSize"]+=C.vm_size(new,asset)
            added.append(expected)
        require(len(code[0]["Elements"])==9,
                "expected 8 registered row items "+fname)
        arrays[fname]={"new":added,"size":fn["ScriptBytecodeSize"]}
    loop_info={}
    for fname in ("update_current_weapon_effect","update_all_weapon_name_text"):
        f=exported(asset,fname)
        candidates=[]
        for n in f["ScriptBytecode"]:
            if kind(n)!="EX_LetBool":
                continue
            e=n.get("AssignmentExpression",{})
            if kind(e)!="EX_CallMath":
                continue
            params=e.get("Parameters",[])
            if (len(params)==2 and kind(params[0])=="EX_LocalVariable"
                    and params[0]["Variable"]["New"]["Path"]==["___int_Variable"]
                    and kind(params[1])=="EX_IntConst" and params[1]["Value"]==6):
                candidates.append(params[1])
        require(len(candidates)==1,"loop index <=6 not unique: "+fname)
        candidates[0]["Value"]=8
        loop_info[fname]={"from":6,"to":8,
                          "functionByteSize":f["ScriptBytecodeSize"],
                          "byteWidthUnchanged":True}
    for donor in ("Button_B7","Button_B8"):
        require(donor in existing,"new primary button class property absent: "+donor)
    return {"status":"COOKED_TRANSFORM_APPLIED_NOT_GAME_TESTED",
            "classPropertiesAdded":props_added,
            "arrays":arrays,"loops":loop_info,
            "visualState":"old B1..B6 state refresh now applies to new B7/B8"}
