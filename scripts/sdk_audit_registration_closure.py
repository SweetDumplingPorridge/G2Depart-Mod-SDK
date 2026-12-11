"""Hash-verified readback inventory of the shipped SDK character closure."""
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT/'scripts')]
from scripts import r7_merged_cooked_common as C
from scripts import r7_heavy_dualammo_common as VM
from scripts.sdk_character_registration_inventory import inventory

BASE=ROOT/'build/Verification/SDK-Engineering'
OUT=BASE/'character-followup-v3'
EXTRA=(
    'TD_Dynamic_Crosshair/UI_main_screen/W_UI_main_right',
    'TD_Dynamic_Crosshair/HUD/HUD_player_main',
    'TD_Dynamic_Crosshair/UI_main_menu/UI_menu_main',
    'TD_Dynamic_Crosshair/UI_main_menu_start/UI_main_menu_start_001',
    'MP_System/Game/Blueprints/menu_menu_start/character_main_menu',
    'AA_actor_show/00_show_character/002_show_NPC/NPC_main_show_000_player_main_menu',
    'AdvancedLocomotionV4/Blueprints/AnimNotifys/shake_Rolling_AnimNotify',
)

def main():
    fusion=BASE/'character-blink-v2/fusion'
    receipt=json.loads((fusion/'receipt.json').read_bytes())
    members={p['path']:p['sha256'] for p in receipt['members']}
    plan={path:fusion/'staging'/path for path in members if path.endswith('.uasset')}
    for package in EXTRA:
        path='G2_depart/Content/'+package+'.uasset'
        src=OUT/'originals'/path
        if not src.exists():
            src.parent.mkdir(parents=True,exist_ok=True)
            for suffix in ('.uasset','.uexp'):
                src.with_suffix(suffix).write_bytes(C.repak('get', VM.PAK, path[:-7]+suffix, binary=True))
        plan[path]=src
    records=[]
    for path,src in plan.items():
        digest=C.sha256_file(src)
        if path in members:assert digest==members[path]
        existing=BASE/'character-blink-v2/increment-final/readback'/Path(path+'.json')
        cache=OUT/'readback-cache'/(digest+'.json')
        if existing.exists(): raw=existing
        else:
            raw=cache
            if not cache.exists():C.gui_to_json(src,cache)
        asset=json.loads(raw.read_bytes())
        switches=inventory(asset)
        rows=dict(path=path,sha256=digest,json=str(raw),switches=switches)
        records.append(rows)
        print(path,len(switches),sum(bool(x['roleEvidence']) for x in switches),flush=True)
    (OUT/'registration-closure-before.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
