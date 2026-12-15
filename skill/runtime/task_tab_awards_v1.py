"""Post-Award: inspect only the current task page and its marked free tabs."""
from datetime import datetime
import json
import re
import unicodedata

import cv2
import numpy as np

TABS=('日常任务','周常任务','主线任务','特勤任务')
EXTRAS=('主线任务',)
DEFERRED=('特勤任务',)  # Detection only. XP limits and breakthroughs are not ordinary claims.
CENTERS=(863,1161,1458,1756)
RISK=('确认','取消','购买','兑换','支付','消耗','解锁高级','补签','网络异常','正在连接','是否','充值')
ALL=('收集全部','全部收集','领取全部','全部领取','一键领取')


def clean(t):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(t)))


def orange(bgr,index):
    """Top-right diamond. Reject fills, decorative borders and stray orange text."""
    x=CENTERS[index]+109
    roi=bgr[:44,x-28:x+28]
    mask=cv2.inRange(cv2.cvtColor(roi,cv2.COLOR_BGR2HSV),(4,145,175),(26,255,255))
    for l,t,w,h,area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if (14<=w<=34 and 14<=h<=34 and abs(l+w/2-28)<=9 and 8<=t+h/2<=28
                and .65<w/h<1.45 and .32<=area/(w*h)<=.78):
            return True
    return False


def task_bar(bgr,items):
    if bgr is None or bgr.shape[:2]!=(1080,1920):return None
    words=[(clean(t),x,y) for t,x,y in items]
    if any(t in RISK or any(k in t for k in ('确认购买','确认兑换','是否','获得物资','获得奖励',
                                             '消耗源石','购买数量','总计支付','网络异常','正在连接'))
           for t,x,y in words if 95<y<1050):
        return None
    points={}; selected=[]; marked=[]
    for i,(tab,cx) in enumerate(zip(TABS,CENTERS)):
        hits=[(x,y) for t,x,y in words if t==tab and 18<=y<=85 and abs(x-cx)<90]
        if len(hits)!=1:return None
        points[tab]=hits[0]
        hue=cv2.cvtColor(bgr[74:97,cx-34:cx+34],cv2.COLOR_BGR2HSV)
        if cv2.countNonZero(cv2.inRange(hue,(88,130,125),(110,255,255)))>=90:
            selected.append(tab)
        if i>=2 and orange(bgr,i):marked.append(tab)
    if len(selected)!=1:return None
    return dict(points=points,active=selected[0],marked=marked)


def claim_point(bgr,rows):
    """Top-right collect-all, or a blue claim button on a completed mission."""
    options=[]
    for label,x,y in rows:
        s=clean(label)
        if not (1460<=x<=1880 and 124<=y<=1005):continue
        is_all=s in ALL and y<=288
        if not is_all and s not in ('点击领取','领取','领取奖励'):continue
        # The grey claimed card can retain the original verb under a stamp.
        neighbors=[clean(t) for t,u,v in rows if abs(v-y)<74 and u>550]
        if any(any(k in t for k in ('已领取','报酬已领取','前往','去完成','未完成')) for t in neighbors):continue
        if not is_all and not any(t in ('已完成','任务完成','可领取') for t in neighbors):continue
        tile=bgr[int(y)-23:int(y)+24,int(x)-58:int(x)+59]
        mask=cv2.inRange(cv2.cvtColor(tile,cv2.COLOR_BGR2HSV),(85,125,130),(111,255,255))
        if cv2.countNonZero(mask)>.28*mask.size:
            options.append((not is_all,int(y),int(x)))
    if not options:return None
    options.sort()
    if len(options)>1 and options[0][0]==options[1][0] and abs(options[0][1]-options[1][1])<38:
        return None
    _,y,x=options[0]
    return (x,y)


def observe(app,tag):
    from poll_frames_v1 import image_of
    p=app.shot('extra_award_'+tag)
    if not p:return None
    rows=app.ocr(p)
    img=image_of(p)
    if img is None:return None
    return dict(path=str(p),bar=task_bar(img,rows),rows=rows,image=img)


def reward_screen(frame):
    labels=[clean(t) for t,x,y in frame['rows']]
    return (not frame['bar'] and any(t in ('获得物资','获得奖励') for t in labels)
            and not any(any(k in t for k in RISK) for t in labels))


def collect(app,available,receipt):
    """One visit, one action per verified state. A missing effect is never retried."""
    def stop(reason):
        receipt.update(status='needs_review',reason=reason)
        return receipt
    def read(tag):
        if not available():return None
        frame=observe(app,tag)
        if frame:
            if frame['path'] in receipt['frames']:return None
            receipt['frames'].append(frame['path'])
        return frame
    def act(point,kind):
        if not available():return False
        receipt['actions'].append(dict(kind=kind,point=list(point),before=frame['path']))
        if app.tap(*point) is False:return False
        app.wait(1.3)
        return True
    frame=read('before')
    if not frame or not frame['bar']:return stop('task_page_not_verified')
    bar=frame['bar']
    receipt['initial_tabs']=bar['marked']
    receipt['deferred_tabs']=[t for t in bar['marked'] if t in DEFERRED]
    for target in EXTRAS:
        if target not in frame['bar']['marked']:continue
        receipt['target']=target
        if frame['bar']['active']!=target:
            if not act(frame['bar']['points'][target],'tab'):return stop('tab_not_sent')
            frame=read('selected')
            if not frame or not frame['bar'] or frame['bar']['active']!=target:
                return stop('tab_not_verified')
        point=claim_point(frame['image'],frame['rows'])
        if not point:return stop('marked_tab_no_verified_free_claim')
        receipt['pending_claim']=dict(tab=target,before=frame['path'])
        if not act(point,'claim'):return stop('claim_not_verified')
        frame=read('after')
        if frame and reward_screen(frame):
            receipt['pending_claim']['reward_frame']=frame['path']
            if not act(app.POS_DISMISS,'dismiss_reward'):return stop('reward_panel_unresolved')
            frame=read('dismissed')
        if not frame or not frame['bar'] or frame['bar']['active']!=target:
            return stop('claim_return_unverified')
        if target in frame['bar']['marked'] or claim_point(frame['image'],frame['rows']):
            return stop('tab_still_pending')
        receipt['claims'].append(dict(receipt.pop('pending_claim'),after=frame['path']))
    if any(t in EXTRAS for t in frame['bar']['marked']):return stop('remaining_marks')
    receipt.update(status='verified_claim' if receipt['claims'] else
                   'deferred' if receipt['deferred_tabs'] else 'no_visible_marks')
    return receipt


def after_award(app, *, available=None, identity=None):
    """Never infer a cleared tab from MAA's DailyTask/WeeklyTask completion."""
    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or not isinstance(getattr(app,'_RUN_SUMMARY',None),dict):
        return None  # No current session identity or place for the action receipt.
    owner=app._RUN_MUTEX_HANDLE
    def ready():
        return (owner==app._RUN_MUTEX_HANDLE and app._maa_task_queue_running() is False
                and (available is None or available()))
    book=app._RUN_SUMMARY.setdefault('extra_task_awards',[])
    if book and (book[-1].get('pending_claim') or identity and book[-1].get('identity')==identity):
        return book[-1]
    receipt=dict(identity=identity,status='checking',actions=[],claims=[],frames=[])
    book.append(receipt)
    try:
        if not ready():receipt.update(status='needs_review',reason='controller_or_queue_changed')
        else:collect(app,ready,receipt)
    except (OSError,ValueError,TypeError,AttributeError,RuntimeError,cv2.error) as exc:
        receipt.update(status='needs_review',reason=type(exc).__name__+': '+str(exc)[:120])
    app.log(f"[任务补领] {receipt['status']}，已核实 {[r['tab'] for r in receipt['claims']]}，{receipt.get('reason','')}")
    if receipt['status']=='needs_review':
        note=dict(reason=receipt['reason'],affected_scope='extra_task_awards',blocks_daily=False,
                  target=receipt.get('target'),submitted=bool(receipt.get('pending_claim')))
        if getattr(app,'OUTPUT_DIR',None):
            from event_page_guard_v1 import publish_page_attention
            key=app._RUN_SUMMARY.setdefault('navigation_guard_run_key',datetime.now().astimezone().isoformat())
            try:
                note['path']=publish_page_attention(app.OUTPUT_DIR,key,receipt.get('target','额外任务'),
                    'extra_award_'+receipt['reason'],[dict(screenshot=p) for p in receipt['frames'][-3:]])
            except OSError as exc:
                note['write_error']=type(exc).__name__
        print('[PROJECT_ATTENTION_NOW] '+json.dumps(note,ensure_ascii=False),flush=True)
    return receipt
