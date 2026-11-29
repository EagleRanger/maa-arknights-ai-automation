"""Game-facing transaction for one scoped mission potion. Never changes daily policy."""
from pathlib import Path
import json,re

def matches(frame,resources,name):
    import cv2,numpy as np
    from PIL import Image
    d=resources/'template/Battle/Sanity/Medicine'/f'{name}.png'
    tasks=json.loads((resources/'tasks/tasks.json').read_text('utf-8-sig'));x,y,w,h=tasks[name]['roi']
    with Image.open(frame['screenshot']) as im:
        if im.size!=(1920,1080):return []
        image=np.asarray(im.convert('L').resize((1280,720)))
    with Image.open(d) as im:tpl=np.asarray(im.convert('L'))
    t,l=tpl.shape
    if l>w or t>h:return []
    scores=cv2.matchTemplate(image[y:y+h,x:x+w],tpl,cv2.TM_CCOEFF_NORMED)
    hits=[]
    for _ in range(8):
        _,s,_,(a,b)=cv2.minMaxLoc(scores)
        if s<.82:break
        hits.append((x+a,y+b,l,t))
        scores[max(0,b-t//2):b+t//2+1,max(0,a-l//2):a+l//2+1]=-1
    return hits

def quote(app,frame,resources):
    from scan_retry_v1 import recover
    # Both tabs can be visible; the body must say the quoted cost is medicine.
    if not medicine_gain(frame):return None
    if len(matches(frame,resources,'UseMedicine'))!=1:return None
    selected=matches(frame,resources,'MedicineReduceIcon');confirm=matches(frame,resources,'MedicineConfirm')
    if len(selected)!=1 or len(confirm)!=1:return None
    x,y,_,_=selected[0]
    l,t,r,b=[round(v*1.5) for v in (x-95,y+28,x+10,y+88)]
    def counts(rows):
        return {int(m[1]) for text,xx,yy in rows if l<=xx<=r and t<=yy<=b and
                (m:=re.fullmatch(r'[×xX]?\s*(\d+)',str(text).strip()))}
    rows=frame['items'];n=counts(rows)
    if not n:n=counts(recover(app,frame['screenshot'],rows,roi=(l,t,r,b)))
    if not n:
        # Reuse MAA's anchored UsingMedicineCount ROI. A large isolated
        # numeral often has no OCR detection box; run recognition on that
        # region directly and corroborate with the native white-digit mask.
        import cv2,numpy as np
        from PIL import Image
        reader=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
        if not callable(reader):return None
        with Image.open(frame['screenshot']) as im:raw=np.asarray(im.convert('L').crop((l,t,r,b)))
        mask=cv2.threshold(raw,220,255,cv2.THRESH_BINARY)[1]
        _,_,stats,_=cv2.connectedComponentsWithStats(mask)
        glyphs=[(x,y,w,h) for x,y,w,h,a in stats[1:] if h>15 and a>40]
        if len(glyphs)!=1:return None
        x,y,w,h=glyphs[0]
        digit=255-mask[max(0,y-3):y+h+3,max(0,x-3):x+w+3]
        digit=cv2.copyMakeBorder(digit,3,3,8,8,cv2.BORDER_CONSTANT,value=255)
        got=reader([cv2.cvtColor(a,cv2.COLOR_GRAY2BGR) for a in (raw,digit)])[0]
        if len(got)!=2 or any(str(t).strip()!='1' or float(score)<.92 for t,score in got):return None
        n={1}
    if n!={1}:return None
    x,y,w,h=confirm[0]
    return (round(1.5*(x+w/2)),round(1.5*(y+h/2)))

def medicine_gain(frame):
    from scan_retry_v1 import norm
    line=''.join(norm(t) for t,x,y in sorted(frame['items'],key=lambda r:r[1]) if 950<x<1880 and 684<y<817)
    m=re.fullmatch(r'是否花费以上理智合剂提升(\d{1,3})理智[?？]?',line)
    return int(m[1]) if m and 0<int(m[1])<=200 else None

def restore(app,goal,identity,stage,verified,out):
    from module_target_flow_v1 import _shot,_tap,_ready_owner
    from ark_host.cooperation_v1 import atomic_json
    plan=getattr(app,'module_mission_supply',None)
    if (not isinstance(plan,dict) or plan.get('account')!=identity or plan.get('operator')!=goal.get('name')
            or plan.get('branch')!=goal.get('branch') or plan.get('stage')!=stage['code']
            or plan.get('max_potions')!=1 or plan.get('allow_originium') is not False):return 'mission_stamina_insufficient'
    journal=Path(plan['journal']);before=verified['stamina'];owner=_ready_owner(app)
    if journal.is_file():return 'one_potion_budget_already_dispatched'
    if not owner or before>=stage['apCost'] or len(set(verified['frames']))!=2:return 'one_potion_detail_unverified'
    def idle():return _ready_owner(app)==owner and app._maa_task_queue_running() is False
    if not idle():return 'one_potion_owner_changed'
    f=_shot(app,out,'potion_detail_before');resources=Path(app._maa_install_root())/'resource'
    # Recheck the same detail and AP before the reversible opening action.
    from module_mission_recipe_v1 import _detail_observation
    current=_detail_observation(f['items'],stage,{})
    start=[(x,y) for s,x,y in f['items'] if str(s).strip()=='开始行动' and x>1500 and y>880]
    if not current or current[0]!=before or len(start)!=1:return 'one_potion_detail_unverified'
    _tap(app,start[0])
    f=_shot(app,out,'potion_overlay');a=quote(app,f,resources)
    if not a:
        if idle() and medicine_gain(f) and matches(f,resources,'UseMedicine'):
            app.back();app.wait(.8)  # cancel only this recognizable, unpaid overlay
        return 'one_potion_selection_unverified'
    again=_shot(app,out,'potion_offer_check')
    if quote(app,again,resources)!=a or medicine_gain(f)!=medicine_gain(again) or not idle():return 'one_potion_selection_unverified'
    intent=dict(status='dispatch_started',account=identity,operator=goal['name'],branch=goal['branch'],
                stage=stage['code'],before=before,count=1,gain=medicine_gain(again),proof=again['screenshot'])
    journal.parent.mkdir(parents=True,exist_ok=True)
    with journal.open('x',encoding='utf8') as file:json.dump(intent,file,ensure_ascii=False)
    _tap(app,a)
    frame=_shot(app,out,'potion_after')
    if matches(frame,resources,'UseMedicine') and idle():app.back();app.wait(1)
    return 'one_potion_submitted_verify_detail'
