"""Offline explicit fifth-slot eject UI for 4-choice attachment pickers.

Clones vanilla Button_B4 (including widget subtree), creates B5 click and
hover delegate handlers as direct calls to the same original public functions,
extends button/name arrays and value loop, and *requires* a real -1 sentinel
as fifth attachment row in the central Table_attach_select_data.
"""
from __future__ import annotations
import copy,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import r7_merged_cooked_common as K
import r7_heavy_dualammo_common as C

def require(x,msg):
    if not x:raise ValueError("R71_EJECT_BLOCKED: "+msg)
def kind(x):return x.get("$type","").split(",")[0].rsplit(".",1)[-1]
def ex_named(a,n):return next(e for e in a['Exports'] if e['ObjectName']==n)
def prop(e,n):return next(p for p in e.get('Data',[]) if p['Name']==n)
def size(a,code):return sum(C.vm_size(x,a) for x in code)
def type_node(t,**kw):return {"$type":f"UAssetAPI.Kismet.Bytecode.Expressions.{t}, UAssetAPI",**kw}

def add_slot(asset:dict)->dict:
    ex=asset['Exports'];orig_len=len(ex)
    require(len(asset.get('DependsMap',[]))==len(ex),"depends count drift")
    cl=next(x for x in ex if kind(x)=='ClassExport')
    template_idx=next(i for i,x in enumerate(ex,1) if x['ObjectName']=='CanvasPanel_B4')
    require(not any(x.get('ObjectName')=='CanvasPanel_B5' for x in ex),"B5 already exists")
    template_slot=prop(ex[template_idx-1],'Slot')['Value']
    subtree=set()
    K._collect_subtree(ex,template_idx,subtree)
    subtree.add(template_slot)
    require(template_idx in subtree and template_slot in subtree,"B4 subtree incomplete")
    old_parent=prop(ex[template_slot-1],'Parent')['Value']
    parent=ex[old_parent-1]
    slots=prop(parent,'Slots')['Value']
    require(len(slots)==4 and slots[-1]['Value']==template_slot,
            "parent vertical box does not have exact 4 rows")
    remap={old:len(ex)+i for i,old in enumerate(sorted(subtree),1)}
    def rename(oldname,oldidx):
        if oldidx==template_slot:
            return "VerticalBoxSlot_4"
        return oldname.replace('B4','B5').replace('attach_name_4','attach_name_5').replace(
            'attach_text_4','attach_text_5').replace('Border_BG_4','Border_BG_5').replace(
            'Border_block_4','Border_block_5')
    renames={ex[old-1]['ObjectName']:rename(ex[old-1]['ObjectName'],old)
             for old in subtree}
    def transform(node):
        if isinstance(node,list):return [transform(x) for x in node]
        if not isinstance(node,dict):
            return renames.get(node,node) if isinstance(node,str) else node
        result={k:transform(v) for k,v in node.items()}
        if kind(node)=='ObjectPropertyData' and isinstance(node.get('Value'),int):
            result['Value']=remap.get(node['Value'],node['Value'])
        for field in ('OuterIndex','TemplateIndex','ClassIndex','SuperIndex'):
            if field in result and isinstance(node.get(field),int):
                result[field]=remap.get(node[field],node[field])
        for field in ('SerializationBeforeSerializationDependencies','CreateBeforeSerializationDependencies',
                      'SerializationBeforeCreateDependencies','CreateBeforeCreateDependencies'):
            if field in node and isinstance(node[field],list):
                result[field]=[remap.get(n,n) for n in node[field]]
        return result
    for old in sorted(subtree):
        clone=transform(copy.deepcopy(ex[old-1]))
        ex.append(clone)
        asset.setdefault('DependsMap',[]).append([])
        name=clone['ObjectName']
        if name not in asset['NameMap']:asset['NameMap'].append(name)
    slot=copy.deepcopy(slots[-1]);slot['Name']='4';slot['Value']=remap[template_slot]
    slots.append(slot)
    parent.setdefault('CreateBeforeSerializationDependencies',[]).append(remap[template_slot])
    require(ex_named(asset,'CanvasPanel_B5')['OuterIndex']==ex_named(asset,'CanvasPanel_B4')['OuterIndex'],
            "new row belongs to wrong tree")
    lp=cl['LoadedProperties']
    for obj_name in ('Button_B4','TextBlock_attach_name_4'):
        donor=next(p for p in lp if p['Name']==obj_name)
        new=copy.deepcopy(donor);new['Name']=obj_name.replace('Button_B4','Button_B5').replace('attach_name_4','attach_name_5')
        require(all(p['Name']!=new['Name'] for p in lp),'duplicate class field')
        lp.append(new)
        if new['Name'] not in asset['NameMap']:asset['NameMap'].append(new['Name'])

    for fname,target in (('get_all_buttom_array','Button_B5'),
                         ('get_all_text_name_array','TextBlock_attach_name_5')):
        f=ex_named(asset,fname)
        v=f['ScriptBytecode'][0]
        require(kind(v)=='EX_SetArray' and len(v['Elements'])==5,
                f"original {fname} cell array is not 5")
        donor=copy.deepcopy(v['Elements'][-1])
        require(kind(donor)=='EX_InstanceVariable' and donor['Variable']['New']['Path'][0] in ('Button_B4','TextBlock_attach_name_4'),
                f"{fname} donor is not B4")
        donor['Variable']['New']['Path']=[target]
        v['Elements'].append(donor)
        f['ScriptBytecodeSize']+=C.vm_size(donor,asset)

    loop=ex_named(asset,'update_value_loop')
    less=[x for x in loop['ScriptBytecode']
          if kind(x)=='EX_LetBool' and
          kind(x.get('AssignmentExpression',{}))=='EX_CallMath' and
          any(kind(p)=='EX_IntConst' and p.get('Value')==3
              for p in x['AssignmentExpression'].get('Parameters',[]))]
    require(len(less)==1,'cannot locate unique 0..3 range loop')
    last=next(p for p in less[0]['AssignmentExpression']['Parameters']
              if kind(p)=='EX_IntConst' and p['Value']==3)
    last['Value']=4

    binding=ex_named(asset,'ComponentDelegateBinding_0')
    binds=prop(binding,'ComponentDelegateBindings')['Value']
    donor_events=[]
    for b in binds:
        v={p['Name']:p.get('Value') for p in b['Value']}
        if v.get('ComponentPropertyName')=='Button_B4' and v.get('DelegatePropertyName') in ('OnClicked','OnHovered','OnUnhovered'):
            donor_events.append((b,v))
    require(len(donor_events)==3,'B4 must have click+hover+unhover bindings')
    class_idx=ex.index(cl)+1
    for bind,meta in donor_events:
        event=meta['DelegatePropertyName']
        original=ex_named(asset,meta['FunctionNameToBind'])
        fn=copy.deepcopy(original)
        handler=f"R71_AttachB5_{event}"
        fn['ObjectName']=handler
        if event=='OnClicked':
            invoke=type_node('EX_LocalVirtualFunction',VirtualFunctionName='update_attach_by_select',
                             Parameters=[type_node('EX_IntConst',Value=4)])
        else:
            invoke=type_node('EX_LocalVirtualFunction',VirtualFunctionName='hovered_select_buttom',
                             Parameters=[type_node('EX_True' if event=='OnHovered' else 'EX_False'),
                                         type_node('EX_IntConst',Value=5)])
        fn['ScriptBytecode']=[invoke,*copy.deepcopy(original['ScriptBytecode'][1:])]
        fn['ScriptBytecodeSize']=size(asset,fn['ScriptBytecode'])
        ex.append(fn)
        asset['DependsMap'].append([])
        export_index=len(ex)
        cl.setdefault('Children',[]).insert(0,export_index)
        cl.setdefault('FuncMap',[]).append([handler,export_index])
        cl.setdefault('CreateBeforeSerializationDependencies',[]).append(export_index)
        new_binding=copy.deepcopy(bind)
        for item in new_binding['Value']:
            if item['Name']=='ComponentPropertyName':item['Value']='Button_B5'
            if item['Name']=='FunctionNameToBind':item['Value']=handler
        binds.append(new_binding)
        for newname in ('Button_B5',handler):
            if newname not in asset['NameMap']:asset['NameMap'].append(newname)
    require(len(ex)==orig_len+len(subtree)+3,'unexpected export count')
    require(len(asset['DependsMap'])==len(ex),'DependsMap mismatch after addition')
    return {'status':'APPLIED_NOT_GAME_TESTED','extraExports':len(subtree)+3,
            'rowCount':5,'buttonArrayCells':6,'selectorLoopBound':4,
            'button':'Button_B5','events':['OnClicked','OnHovered','OnUnhovered'],
            'ejectValue':-1,'requiresTableRow29Sentinel':True}

def append_eject_row(table:dict)->dict:
    rows=table['Exports'][0]['Table']['Data']
    target=next(x for x in rows if str(x.get('Name'))=='29')
    prop_value=next(p for p in target['Value'] if p['Name'].startswith('attach_number_array_'))
    arr=prop_value['Value']
    values=[x['Value'] for x in arr]
    require(values==[7,47,48,130],"SMG magazine row29 no longer contains baseline choices")
    entry=copy.deepcopy(arr[-1])
    entry['Name']=str(len(arr))
    entry['Value']=-1
    arr.append(entry)
    return {'status':'APPLIED','row':29,'old':values,'new':[x['Value'] for x in arr],
            'explicitUnequipSentinel':-1}

def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--asset')
    parser.add_argument('--table')
    parser.add_argument('--out',required=True)
    parser.add_argument('--cook',action='store_true')
    args=parser.parse_args()
    require(bool(args.asset)!=bool(args.table),'choose exactly one source')
    source=Path(args.asset or args.table)
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True)
    a=json.loads(source.read_text(encoding='utf-8-sig'))
    report=add_slot(a) if args.asset else append_eject_row(a)
    out.write_text(json.dumps(a,ensure_ascii=False),encoding='utf-8')
    if args.cook:
        uasset=out.with_suffix('.uasset')
        K.gui_from_json(out,uasset)
        actual=K.gui_to_json(uasset,out.with_suffix('.readback.json'))
        K.verify_asset_readback(a,actual)
        report['cooked']=str(uasset)
        report['structure']=K.verify_blueprint_structure(actual)
    print(json.dumps(report,indent=2,ensure_ascii=False))
if __name__=='__main__':main()
