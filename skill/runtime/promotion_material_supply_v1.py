"""Resolve a real promotion quote against the game's character costs, not OCR slot numbers."""
from pathlib import Path
import time
from uuid import uuid4


def bind(app, snapshot, gate, role):
    from module_inventory_v1 import load_game_table
    from dualchip_mfg_v1 import ROLES
    from operator_threshold_v1 import ROLES as NATIVE_ROLES
    if (gate.get('status') != 'promotion_materials_short' or not gate.get('panel')
            or not Path(gate['panel']).is_file()):return None
    actual=snapshot['operator'];next_elite=gate.get('to_elite')
    if (gate.get('from_elite')!=actual['elite'] or gate.get('operator')!=actual['name']
            or next_elite!=actual['elite']+1 or role not in ROLES):return None
    table,source=load_game_table(app,'character_table.json')
    char=table.get(actual['id']) or {}
    if (char.get('name')!=actual['name'] or NATIVE_ROLES.get(char.get('profession'))!=role
            or len(char.get('phases',[]))<=next_elite):return None
    costs=char['phases'][next_elite].get('evolveCost') or []
    visual=gate.get('materials') or []
    if not costs or len(costs)!=len(visual):return None
    bound={}
    for n,(cost,slot) in enumerate(zip(costs,visual),1):
        key=cost.get('id');count=cost.get('count')
        if (not isinstance(key,str) or key in bound or type(count) is not int or count<=0
                or slot.get('id')!=f'promotion_slot_{n}' or slot.get('required')!=count
                or type(slot.get('owned')) is not int or slot['owned']<0):return None
        bound[key]=dict(id=key,owned=slot['owned'],required=count,deficit=max(0,count-slot['owned']))
    lmd=gate.get('lmd_required')
    if type(lmd) is not int or lmd<=0:return None
    chip=ROLES[role][0]+'3' if next_elite==2 else ''
    return dict(materials=bound,chip_id=chip,lmd=lmd,source=source)


def finish_factory(app,out,record,*,remaining=None,sleep=time.sleep):
    """Wait on the game's displayed timer in this owner, not a new AI job."""
    from dualchip_mfg_v1 import service
    if not record.get('submitted'):return record
    while record.get('status')=='production_in_progress':
        seconds=(record.get('current') or {}).get('seconds')
        if type(seconds) is not int or seconds<=0 or remaining is None:return record
        if remaining()<seconds+60:return record  # preserve durable restoration intent
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if remaining()<55 or not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:return record
            sleep(min(30,max(0,until-time.monotonic())))
        record=service(app,out,role=record['role'],required=record['required'],
                       expected_account=record['account'],remaining=remaining,resume_only=True)
    return record


def prepare(app,out,*,snapshot,gate,role,remaining=None):
    """Called ONLY by an authorized named promotion; never initiates currency exchanges/farming."""
    from dualchip_mfg_v1 import service
    mapped=bind(app,snapshot,gate,role)
    if not mapped:return dict(status='promotion_material_identity_unverified',original_quote=gate)
    identity=snapshot['account'];actual=snapshot['operator'];out=Path(out)
    mats=mapped['materials'];chip=mats.get(mapped['chip_id'])
    goal=dict(kind='promotion',operator=actual['name'],operator_id=actual['id'],elite=gate['to_elite'])
    result=dict(goal=goal,requirements=mapped,shopping_submitted=False,farming_submitted=False)
    if chip and chip['deficit']>0:
        made=service(app,out/'factory',role=role,required=chip['required'],quoted_owned=chip['owned'],
                     expected_account=identity,remaining=remaining)
        result['factory']=made=finish_factory(app,out/'factory',made,remaining=remaining)
        result['shopping_submitted']=made.get('shopping_submitted',False)
        if made['status'] not in ('manufactured_verified','already_stocked'):
            return dict(result,status=made['status'],materials=made.get('materials',[]),
                        next_options=made.get('next_options',[]))
    if any(v['deficit'] for k,v in mats.items() if k!=mapped['chip_id']):
        from workshop_materials_v1 import satisfy,jump_from_quote
        from operator_threshold_v1 import capture_promotion_panel,promotion_quote_from_rows,_character
        needs={k:v['required'] for k,v in mats.items()};needs['4001']=mapped['lmd']
        _,char=_character(app,actual['name'],role,gate['to_elite'],1)
        def navigate(step):
            key=step['item_id']
            if key not in mats:return '所选根材料不属于当前晋升报价'
            nav=capture_promotion_panel(app,actual['name'],role,out/('workshop_quote_'+uuid4().hex),
                                        before=snapshot,remaining=remaining)
            if nav.get('status')!='promotion_panel_observed':return '未在本人晋升材料页'
            current=promotion_quote_from_rows(nav['panel'],snapshot,role,char)
            if not current:return '新晋升报价未确认'
            check=bind(app,snapshot,current,role)
            if not check or key not in check['materials']:return '材料槽身份或缺额已变化'
            index=list(check['materials']).index(key)
            slot=check['materials'][key]
            return jump_from_quote(app,step,point=((564,770,976)[index],900),out=out/'workshop',remaining=remaining,
                                   quote_slot=dict(item_id=key,have=slot['owned'],need=slot['required']))
        observed={k:v['owned'] for k,v in mats.items()}
        if chip and chip['deficit']>0:observed.pop(mapped['chip_id'],None)  # old quote predates manufacture
        crafted=satisfy(app,account=identity,goal=goal,requirements=needs,output=out/'workshop',
                        observed_counts=observed,prepare=navigate,remaining=remaining,
                        requirements_revision=mapped['source'].get('commit'))
        result['workshop']=crafted
        if crafted.get('purchase_submitted') is not False:result['shopping_submitted']=crafted.get('purchase_submitted')
        if crafted['status']!='materials_verified':
            return dict(result,status=crafted['status'],materials=crafted.get('shortage_details',crafted.get('shortages',{})),
                        next_options=crafted.get('player_options',[]))
    return dict(result,status='reread_promotion_quote')
