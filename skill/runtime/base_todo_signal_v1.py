"""Home badge is a reason to inspect, not proof of a specific harvest. No device input."""
from pathlib import Path
import re
import unicodedata
import cv2
import numpy as np


def image(path,mode):
    try:return cv2.imdecode(np.fromfile(str(path),np.uint8),mode)
    except (OSError,ValueError,cv2.error):return None


def template(app):
    root=getattr(app,'_maa_install_root',None)
    if not callable(root):return None
    path=Path(root())/'resource/template/InfrastPic/Notification/InfrastNotification.png'
    return image(path,cv2.IMREAD_COLOR)


def native_bell(app,path):
    """Official InfrastNotification ROI: (1100,0,180,300) on 1280x720."""
    t=template(app);im=image(path,cv2.IMREAD_COLOR)
    if t is None or im is None or im.shape[:2]!=(1080,1920):return None
    roi=cv2.resize(im,(1280,720))[:300,1100:1280]
    if not (0<t.shape[0]<=300 and 0<t.shape[1]<=180):return None
    s=cv2.matchTemplate(roi,t,cv2.TM_CCOEFF_NORMED);_,score,_,(x,y)=cv2.minMaxLoc(s)
    if score<.9:return None
    return dict(x=round(1.5*(1100+x+t.shape[1]/2)),y=round(1.5*(y+t.shape[0]/2)),
                score=float(score),source='MAA.InfrastNotification')


def visible_bell(path,items,bell):
    """A toast can darken the bell without changing its template correlation."""
    if not bell or any(1500<x and 80<y<245 and '获得' in str(t) for t,x,y in items):
        return False
    frame=image(path,cv2.IMREAD_COLOR)
    if frame is None or frame.shape[:2]!=(1080,1920):return False
    x,y=bell['x'],bell['y']
    if not (1680<x<1885 and 32<y<429):return False
    tile=frame[y-28:y+28,x-32:x+32]
    blue=cv2.inRange(cv2.cvtColor(tile,cv2.COLOR_BGR2HSV),(85,75,80),(125,255,255))
    return np.mean(blue>0)>.25 and np.mean(np.all(tile>175,axis=2))>.05


def white_shapes(im):
    mask=cv2.inRange(cv2.cvtColor(im,cv2.COLOR_BGR2HSV),(0,0,178),(180,92,255))
    return cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]


def home_badge(app,path,rows,detail=None):
    from operator_home_labels_v1 import is_home
    if not is_home(rows):return 'unknown'
    def one(word,box):
        a,b,c,d=box
        return sum(str(t).strip()==word and a<x<c and b<y<d for t,x,y in rows)==1
    if not one('基建',(1370,820,1570,992)) or not one('仓库',(1670,825,1910,1030)):return 'unknown'
    im=image(path,cv2.IMREAD_COLOR)
    if im is None or im.shape[:2]!=(1080,1920):return 'unknown'
    left,top=1565,840
    crop=im[top:938,left:1735]
    hsv=cv2.cvtColor(crop,cv2.COLOR_BGR2HSV);mask=cv2.inRange(hsv,(87,85,95),(114,255,255))
    contours=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    boxes=[(x,y,w,h) for x,y,w,h in map(cv2.boundingRect,contours) if 82<=w<=154 and 35<=h<=76 and 12<=x<=60]
    if not boxes:
        # Only the proved light, uncovered base tile can be empty. Never call a changed skin empty.
        slot=hsv[39:68,39:140]
        if np.mean((slot[:,:,1]<52)&(slot[:,:,2]>170))>.97 and np.count_nonzero(mask)<120:
            return 'clear'
        return 'unknown'
    if len(boxes)!=1:return 'unknown'
    t=template(app)
    if t is None:return 'unknown'
    refs=white_shapes(t)
    if not refs:return 'unknown'
    ref=max(refs,key=cv2.contourArea);x,y,w,h=boxes[0]
    bells=[q for q in white_shapes(crop[y:y+h,x:x+w]) if 4<cv2.boundingRect(q)[0]<w*.38
           and cv2.contourArea(q)>180 and cv2.matchShapes(ref,q,cv2.CONTOURS_MATCH_I1,0)<.17]
    if len(bells)!=1:return 'unknown'
    x+=left;y+=top
    def digits(tokens):
        return {int(s) for t,a,b in tokens if x+w*.44<a<x+w and y<b<y+h
                and re.fullmatch(r'\d{1,2}',s:=unicodedata.normalize('NFKC',str(t)).strip())}
    values=digits(rows)
    if not values:
        recognize=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
        shapes=[q for q in white_shapes(im[y:y+h,x:x+w]) if .43*w<cv2.boundingRect(q)[0]<.96*w
                and .30*h<=cv2.boundingRect(q)[3]<.82*h and cv2.boundingRect(q)[2]<w*.30]
        if callable(recognize) and 1<=len(shapes)<=2:
            a,b,c,d=cv2.boundingRect(np.concatenate(shapes))
            ink=cv2.inRange(cv2.cvtColor(im[y:y+h,x:x+w],cv2.COLOR_BGR2HSV),(0,0,178),(180,92,255))[b:b+d,a:a+c]
            glyph=cv2.copyMakeBorder(255-ink,4,4,4,4,cv2.BORDER_CONSTANT,value=255)
            rec,_=recognize([cv2.cvtColor(cv2.resize(glyph,None,fx=3,fy=3),cv2.COLOR_GRAY2BGR)])
            values={int(v) for s,score in rec if score>=.85 and re.fullmatch(r'\d{1,2}',v:=unicodedata.normalize('NFKC',str(s)).strip())}
    if len(values)==1 and next(iter(values))>0:
        if detail is not None:detail['count']=next(iter(values))
        return 'pending'
    return 'unknown'



# Only explicitly paired bottom-row free actions. A trust card and a recycler
# card may both say "点击全部收取"; neither name nor its old position is enough.
CAPTIONS={'可收获':'harvest','订单交付':'orders','干员信赖':'trust','材料产出':'materials'}
VERBS={'收获':{'harvest'},'交付':{'orders'},'收取':{'harvest','trust','materials'}}
ORDER=('harvest','orders','trust','materials')


def panel_choices(items):
    rows=[(re.sub(r'\s+','',unicodedata.normalize('NFKC',str(t))),x,y) for t,x,y in items]
    if any(any(token in t for token in ('确认升级','确认购买','确认兑换','确定','取消','网络连接','获得物资'))
           for t,x,y in rows if 200<y<920):
        return [],'overlay'
    choices={}
    for label,x,y in rows:
        if not (0<x<1200 and 900<y<1030):continue
        match=re.fullmatch(r'(\d{0,3})点击全部(收取|收获|交付)',label)
        if not match:continue
        names={t for t,cx,cy in rows if abs(cx-x)<95 and 0<cy-y<85 and t in CAPTIONS}
        if len(names)!=1:continue
        kind=CAPTIONS[names.pop()]
        if kind not in VERBS[match[2]] or match[1] and int(match[1])==0:continue
        if kind in choices:return [],'ambiguous'
        choices[kind]=(label,x,y)
    labels={CAPTIONS[t] for t,x,y in rows if t in CAPTIONS and 0<x<1200 and 925<y<1080}
    return [(k,choices[k]) for k in ORDER if k in choices], ('unpaired' if labels-choices.keys() else None)

def drain_panel(app,row,other_actions,*,limited=False,first=None):
    """One owner, fresh read per transition. Retry *reading* only, never a claim."""
    from daily_base_notifications_v3 import recycle_reward_overlay
    seen=set()
    history=row['steps']
    pending=None
    overview_bell=None
    retry=0
    for i in range(12):
        if app._maa_task_queue_running() is not False:
            row['reason']='queue_not_idle';return False
        if i==0 and first is not None:p,items=first
        else:
            p=app.shot(f'base_notify_panel_{i}')
            items=app.ocr(p) if p else []
        if not p or history and str(p)==history[-1].get('evidence'):
            row['reason']='notification_frame_not_fresh';return False
        txt=' '.join(str(t) for t,*_ in items)
        choices,problem=panel_choices(items)
        kinds={k for k,_ in choices}
        known=any(w in txt for w in ('待办事项','线索交流','线索收集','干员休整','干员疲劳','信赖已满','暂无待办','暂无可领取'))
        if (limited or pending) and not choices and any('点击全部' in str(t) and y>900 for t,x,y in items):
            problem=problem or 'unpaired'
        other=[] if limited or choices else other_actions(items)
        if recycle_reward_overlay(items) and pending and pending['kind']=='materials' and 'dismiss' not in seen:
            seen.add('dismiss')
            choices=[]
            other=[('关闭已确认的回收站奖励展示',*app.POS_DISMISS)]
            problem=None
        if problem or kinds&seen or (not choices and not known and not other):
            if not problem and not choices and not other:
                from daily_base_overview_v1 import overview
                if overview(items):
                    # Last card can close the drawer. Require a second fresh
                    # empty overview, never tap the panel exit on the base map.
                    from daily_base_notifications_v4 import empty_overview
                    if empty_overview(p,items) and app._maa_task_queue_running() is False:
                        app.wait(.4)
                        confirm=app.shot('base_notify_verify_collapsed')
                        if confirm and str(confirm)!=str(p) and empty_overview(confirm,app.ocr(confirm)):
                            if pending:
                                row.setdefault('verified_actions',[]).append(dict(pending,after=str(confirm),proof='empty_overview_twice'))
                                row.pop('pending_panel_action',None)
                            row.update(complete=True,panel_closed=True,one_click_collectables_cleared=True,
                                       remaining_notifications_not_assumed_zero=True,empty_verification=[str(p),str(confirm)])
                            return True
            # Only reopen the navigation control. Never re-submit a free action.
            last=overview_bell
            overview_bell=None
            if (not history and not pending and not seen and first is None and row.get('bell')
                and not row.get('bell_reopened') and not problem and not known and not choices and not other
                and str(p)!=row.get('before') and overview(items)):
                current=native_bell(app,p)
                if visible_bell(p,items,current):
                    overview_bell=(str(p),current['x'],current['y'])
                    if (last and last[0]!=str(p) and abs(last[1]-current['x'])<=4
                        and abs(last[2]-current['y'])<=4):
                        if app._maa_task_queue_running() is not False:
                            row['reason']='queue_not_idle';return False
                        row['bell_reopened']=dict(first=last[0],second=str(p),target=current)
                        app.tap(current['x'],current['y'])
                        app.wait(2)
                        retry=0
                        continue
            retry+=1
            row.setdefault('panel_rechecks',[]).append(dict(frame=str(p),reason=problem or 'unchanged_or_unreadable'))
            if retry<=2:
                app.wait(.6)
                continue
            row['reason']='notification_action_unverified' if (problem or kinds&seen) else 'notification_page_unknown'
            row['unconfirmed_panel_frame']=str(p)
            return False
        retry=0
        if pending and (known or choices) and not recycle_reward_overlay(items):
            row.setdefault('verified_actions',[]).append(dict(pending,after=str(p)))
            row.pop('pending_panel_action',None)
            pending=None
        if choices:
            kind,chosen=choices[0]
            candidates=[c for _,c in choices]
        elif other:
            kind=None;chosen=other[0];candidates=other
        else:
            history.append(dict(evidence=str(p),items=items,actions=[]))
            row.update(complete=True,one_click_collectables_cleared=True,
                       remaining_notifications_not_assumed_zero=True,final_panel=str(p))
            return True
        if app._maa_task_queue_running() is not False:row['reason']='queue_not_idle';return False
        history.append(dict(evidence=str(p),items=items,actions=candidates))
        if kind:
            seen.add(kind)
            pending=dict(kind=kind,before=str(p),label=chosen[0])
            row['pending_panel_action']=pending
        app.tap(chosen[1],chosen[2]);app.wait(2)
    row['reason']='notification_action_limit'
    return False


def on_visible_panel(app,handler):
    """Observe the popup handler's own frame; never redirect a read-only probe or open a new page."""
    from contextlib import ExitStack
    from unittest.mock import patch
    def wrapped(*args,**kwargs):
        summary=getattr(app,'_RUN_SUMMARY',{})
        if (not getattr(app,'_RUN_MUTEX_HANDLE',None) or not (summary.get('login_visual') or {}).get('home_verified')
                or not callable(getattr(app,'ocr',None)) or not callable(getattr(app,'shot',None))):
            return handler(*args,**kwargs)
        current={}
        shot,ocr=app.shot,app.ocr
        def capture(tag,*a,**kw):
            current.clear()
            path=shot(tag,*a,**kw)
            if tag=='popup':current['path']=path
            return path
        def read(path,*a,**kw):
            rows=ocr(path,*a,**kw)
            if path and current.get('path')==path:current['items']=list(rows)
            return rows
        def invalidate(fn):
            def call(*a,**kw):
                current.clear()
                return fn(*a,**kw)
            return call
        with ExitStack() as stack:
            stack.enter_context(patch.object(app,'shot',capture))
            stack.enter_context(patch.object(app,'ocr',read))
            for attr in ('tap','back','swipe','wait'):
                fn=getattr(app,attr,None)
                if callable(fn):stack.enter_context(patch.object(app,attr,invalidate(fn)))
            result=handler(*args,**kwargs)
        rows=current.get('items') or []
        if result or not any(str(t).strip()=='待办事项' and x<280 and y>950 for t,x,y in rows):
            return result
        choices,issue=panel_choices(rows)
        if not choices or issue or app._maa_task_queue_running() is not False:return result
        receipts=summary.setdefault('visible_free_panels',[])
        if receipts and not receipts[-1].get('complete'):return result
        row=dict(complete=False,steps=[])
        receipts.append(row)
        if not drain_panel(app,row,None,limited=True,first=(current['path'],rows)):return result
        return True
    return wrapped


def observe_home(app, first=None):
    if not callable(getattr(app,'goto_main_menu',None)) or app._maa_task_queue_running() is not False or (first is None and not app.goto_main_menu()):
        return dict(status='unknown',evidence=[])
    proof=[]
    for i in range(2):
        if i==0 and first is not None:path,rows=first;path=str(path)
        else:path=str(app.shot('base_closeout_badge_'+str(i)));rows=app.ocr(path)
        details={};score=home_badge(app,path,rows,details)
        if score=='pending':
            details['entry']=next(([int(x),int(y)] for s,x,y in rows if str(s).strip()=='基建' and 1370<x<1570 and 820<y<992),None)
        proof.append(path)
        if score!='clear':return dict(status=score,evidence=proof,**details)
        if i==0:app.wait(.35)
    return dict(status='clear' if proof[0]!=proof[1] else 'unknown',evidence=proof)
