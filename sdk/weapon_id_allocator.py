"""Authoritative deterministic gun-type allocator for SDK-driven cooked merges.

The enum's numeric ordinal, generated FName and available UI row mappings are
resolved from **actual existing assets**, never guessed from a Mod's hand-coded
NewEnumeratorN declaration. The lock is an input to builders, not informational.

Existing/legacy identifiers are immovable. Allocates pre-existing vacant enum
slots ONLY when preallocated scale and hand table rows agree with the gun row
identity; adding brand-new enum members is not safe without a bytecode-aware UI
extension, and deliberately fails closed here.
"""
from __future__ import annotations

from dataclasses import dataclass,asdict
import hashlib,json,re
from pathlib import Path
from typing import Mapping,Sequence

class AllocationError(ValueError):pass
def require(cond,msg):
    if not cond:raise AllocationError(msg)

def key(name):
    return re.sub(r"_\d+_[0-9A-Fa-f]{32}$","",str(name))

def rows(asset:dict) -> list[dict]:
    exports=asset.get("Exports")
    require(isinstance(exports,list) and len(exports)==1,"invalid DataTable exports")
    result=exports[0].get("Table",{}).get("Data")
    require(isinstance(result,list),"DataTable missing rows")
    names=[row.get("Name") for row in result]
    require(len(names)==len(set(names)),"DataTable duplicate row IDs")
    return result

def value(row:dict,prop:str):
    matched=[p for p in row.get("Value",[]) if key(p.get("Name"))==prop]
    require(len(matched)==1,f"row {row.get('Name')} property {prop} missing/duplicate")
    p=matched[0]
    return p.get("EnumValue",p.get("Value"))

def member_num(name:str)->int:
    m=re.search(r"NewEnumerator(\d+)$",str(name))
    require(m is not None,f"not enum member {name!r}")
    return int(m.group(1))

def canonical_json(value)->bytes:
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode("utf8")
def sha(value)->str:return hashlib.sha256(canonical_json(value)).hexdigest()

@dataclass(frozen=True)
class WeaponClaim:
    mod_id:str
    weapon_id:str
    kind:str="weapon"
    # A released legacy Mod is pinned to a validated existing runtime class ID.
    legacy_member:str|None=None
    # No manually chosen enum member for new Mod; rows are allocated by the SDK.
    requested_gun_row:int|None=None

def alloc(original:Mapping[str,dict],claims:Sequence[WeaponClaim],baseline_hashes:Mapping[str,str]|None=None)->dict:
    """Return a deterministic frozen mapping, independent of Mod enumeration order."""
    for name in ("gun_enum","gun_data","gun_select","gun_scale","gun_hand"):
        require(name in original,f"missing authoritative asset {name}")
    raw=original["gun_enum"]["Exports"][0]["Enum"]["Names"]
    enum={str(item["Item1"]):int(item["Item2"]) for item in raw}
    require(len(enum)==len(raw),"duplicate existing gun enum members")
    maximum=[v for n,v in enum.items() if n.endswith("_MAX")]
    require(len(maximum)==1,"missing enum sentinel")
    maxvalue=maximum[0]
    require(set(enum.values())==set(range(maxvalue+1)),"enum numeric values are noncontiguous")
    require(all(name.startswith("00_gun_type::") for name in enum),"unexpected enum namespace")
    existing_data=rows(original["gun_data"])
    existing_select=rows(original["gun_select"])
    existing_scale=rows(original["gun_scale"])
    existing_hand=rows(original["gun_hand"])
    used_names={str(value(row,"gun_type")) for row in existing_data}
    used_names|={str(value(row,"gun_type")) for row in existing_select}
    require(used_names <= set(enum),"existing tables refer to undefined enum")
    scale_by={int(row["Name"]):str(value(row,"weapon_type")) for row in existing_scale}
    hand_by={int(row["Name"]):str(value(row,"weapon_type")) for row in existing_hand}
    for rowid in set(scale_by)&set(hand_by):
        require(scale_by[rowid]==hand_by[rowid],f"preallocated scale/hand mismatch row {rowid}")
    claims=list(claims)
    require(all(c.mod_id and c.weapon_id and c.kind=="weapon" for c in claims),"invalid weapon claim")
    require(len({c.mod_id for c in claims})==len(claims),"duplicate mod ID")
    require(len({c.weapon_id for c in claims})==len(claims),"duplicate stable weapon ID")
    order=sorted(claims,key=lambda c:(c.mod_id,c.weapon_id))
    allocations={}; chosen=set(); occupied_data={int(row["Name"]) for row in existing_data}
    occupied_select={int(row["Name"]) for row in existing_select}
    for claim in order:
        if claim.legacy_member:
            pinned=claim.legacy_member
            require(pinned in enum and pinned in used_names,f"legacy member not installed: {pinned}")
            require(pinned not in chosen,f"duplicate legacy ID {pinned}")
            gun_row=next((int(r["Name"]) for r in existing_data if value(r,"gun_type")==pinned),None)
            select_row=next((int(r["Name"]) for r in existing_select if value(r,"gun_type")==pinned),None)
            require(gun_row is not None and select_row is not None,"legacy member must be present in both tables")
            allocations[claim.mod_id]={"modId":claim.mod_id,"weaponId":claim.weapon_id,
              "member":pinned,"ordinal":enum[pinned],"gunDataRow":gun_row,
              "selectRow":select_row,"reuseExisting":True,"isLegacy":True}
            chosen.add(pinned)
            continue
        # Free row ID is assigned deterministically by SDK, not by the Mod.
        if claim.requested_gun_row is not None:
            gun_row=int(claim.requested_gun_row)
            require(gun_row>=1 and gun_row not in occupied_data,f"requested row {gun_row} not free")
        else:
            gun_row=max(occupied_data,default=0)+1
            while gun_row in occupied_data:gun_row+=1
        # Preallocated table row must exist, with exactly one common available
        # ordinal. The associated FName is read from current enum, not constructed.
        candidate=scale_by.get(gun_row)
        require(candidate is not None and candidate==hand_by.get(gun_row),
                f"no complete preallocated scale/hand slot for row {gun_row}")
        require(candidate in enum and not candidate.endswith("_MAX"),"invalid preallocated enum")
        ordinal=enum[candidate]
        require(candidate not in used_names and candidate not in chosen,
                f"preallocated slot {candidate} already owned")
        require(ordinal<maxvalue,"enum candidate collides with MAX")
        select_row=max(occupied_select,default=0)+1
        while select_row in occupied_select:select_row+=1
        allocations[claim.mod_id]={"modId":claim.mod_id,"weaponId":claim.weapon_id,
          "member":candidate,"ordinal":ordinal,"gunDataRow":gun_row,
          "selectRow":select_row,"scaleRow":gun_row,"handRow":gun_row,
          "reuseExisting":True,"isLegacy":False}
        occupied_data.add(gun_row)
        occupied_select.add(select_row)
        chosen.add(candidate)
    report={"schema":"g2.weapon-id-lock.v1","strategy":"read-cooked-preallocated-slots",
      "enumSentinel":maxvalue,"sourceFingerprints":{
        k:sha(original[k]) for k in sorted(original)
      },"bindings":{k:allocations[k] for k in sorted(allocations)}}
    if baseline_hashes:report["sourceBinarySha256"]={k:baseline_hashes[k] for k in sorted(baseline_hashes)}
    report["fingerprint"]=sha(report)
    return report

def verify(lock:dict,original:Mapping[str,dict],claims:Sequence[WeaponClaim],
           baseline_hashes:Mapping[str,str]|None=None)->dict:
    require(lock.get("schema")=="g2.weapon-id-lock.v1","unrecognized lock schema")
    require(sha({k:v for k,v in lock.items() if k!="fingerprint"})==lock.get("fingerprint"),
            "lock fingerprint mismatch")
    expected=alloc(original,claims,baseline_hashes)
    require(lock==expected,"source assets or Mod declarations changed since lock")
    return expected
