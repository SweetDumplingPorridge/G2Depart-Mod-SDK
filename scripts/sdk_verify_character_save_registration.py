"""Verify every proven role save accessor and newly referenced bank field."""
import json
from pathlib import Path
from scripts import r7_heavy_dualammo_common as C

def verify_save_registration(player,companion,dynamic_save,static_save,roles=(6,7)):
    banks={}
    for asset in (dynamic_save,static_save):
        cls=next(e for e in asset['Exports'] if e.get('LoadedProperties') and e['ObjectName'].startswith('GG_save_'))
        banks[cls['ObjectName']]={p['Name'] for p in cls['LoadedProperties']}
    report={}
    for asset,label in ((player,'player'),(companion,'companion')):
        routes=[];missing=[];unresolved=[];refs=0
        for fn in asset['Exports']:
            code=fn.get('ScriptBytecode') or []
            for node in C.walk(code):
                if not isinstance(node,dict) or not node.get('$type','').endswith('FFieldPath, UAssetAPI'):continue
                owner=node.get('ResolvedOwner',0);path=node.get('Path',[])
                if owner<0 and path and path[0].startswith('G2SDK_'):
                    bank=asset['Imports'][-owner-1]['ObjectName']
                    if bank in banks:
                        refs+=1
                        if path[0] not in banks[bank]:unresolved.append([fn['ObjectName'],bank,path[0]])
            if not fn['ObjectName'].startswith(('GSS_','SSS_')):continue
            cases=[];selector=None
            for node in code:
                if C.type_name(node)!='EX_LetBool':continue
                args=node.get('AssignmentExpression',{}).get('Parameters',[])
                if len(args)!=2 or C.type_name(args[1])!='EX_ByteConst':continue
                name=args[0].get('Variable',{}).get('New',{}).get('Path',[])
                if name and ('character' in name[0].lower() or 'friend' in name[0].lower()):
                    selector=name;cases.append(args[1]['Value'])
            if cases:
                item=dict(function=fn['ObjectName'],selector=selector,cases=cases)
                routes.append(item)
                if not set(roles)<=set(cases):missing.append(item)
        report[label]=dict(routes=routes,missing=missing,resolvedNewFieldReferences=refs,unresolved=unresolved)
    report['pass']=all(not report[k]['missing'] and not report[k]['unresolved'] for k in ('player','companion'))
    return report

if __name__=='__main__':
    import sys
    base=Path('build/Verification/SDK-Engineering/character-blink-v3/complete-save-verified/readback/G2_depart/Content/player_character_BP')
    def read(p):return json.loads((base/p).read_bytes())
    result=verify_save_registration(read('01_aya/bp/Player_BP_Child.uasset.json'),read('01_aya/bp/Player_BP_AI_friend.uasset.json'),
                                    read('00_char_bp/save/GG_save_D.uasset.json'),read('00_char_bp/save/GG_save_S.uasset.json'))
    output=Path('build/Verification/SDK-Engineering/character-followup-v3/save-registration-final.json')
    output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:{'routes':len(result[k]['routes']),'missing':len(result[k]['missing']),
                         'newFieldReferences':result[k]['resolvedNewFieldReferences'],'unresolved':result[k]['unresolved']} for k in ('player','companion')}))
    sys.exit(0 if result['pass'] else 1)
