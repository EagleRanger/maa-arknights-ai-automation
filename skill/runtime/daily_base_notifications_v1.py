"""Reuse MAA's notification/one-click harvest route, not staff reassignment."""
from pathlib import Path
from contextlib import contextmanager
from unittest.mock import patch
import cv2,numpy as np

ROOT=Path(__file__).resolve().parent
from portable_resources_v1 import local_visual_path
# MAA 6.19 InfrastNotification / InfrastReward / InfrastExitReward, 1280x720.
COLLECT_WORDS=('可收获','订单交付','员信赖')


def bell_position(path):
    reference=local_visual_path('base_notification')
    if reference is None:return None
    frame=cv2.imdecode(np.fromfile(str(path),np.uint8),1)
    template=cv2.imdecode(np.fromfile(str(reference),np.uint8),0)
    if frame is None or frame.shape[:2]!=(1080,1920):return None
    frame=cv2.cvtColor(cv2.resize(frame,(1280,720)),cv2.COLOR_BGR2GRAY)
    roi=frame[0:300,1100:1280]
    scores=cv2.matchTemplate(roi,template,cv2.TM_CCOEFF_NORMED)
    _,score,_,(x,y)=cv2.minMaxLoc(scores)
    if score<.9:return None
    h,w=template.shape
    return dict(x=round((1100+x+w/2)*1.5),y=round((y+h/2)*1.5),score=score)


def actions(items):
    return [(text,x,y) for text,x,y in items if 0<x<1200 and 900<y<1077
        and any(word in str(text) for word in COLLECT_WORDS) and '换班' not in str(text)]


def collect(app,claim_tasks=False):
    row=dict(complete=False,new_queues=0,operator_assignment_taps=0,drone_taps=0,steps=[])
    continuation=getattr(app,'_base_panel_continuation',None)
    owner=getattr(app,'_RUN_MUTEX_HANDLE',None)
    app._RUN_SUMMARY['base_notification_cleanup']=row
    if app._maa_task_queue_running() is not False:row['reason']='queue_not_idle';return row
    from base_todo_signal_v1 import observe_home
    signal=getattr(app,'_base_closeout_observation',None)
    first=getattr(app,'_base_verified_home',None)
    if isinstance(first,dict) and first.get('frame') and first.get('items'):
        # Consume exactly once within the UID-verified, no-input scope.
        p,items=first.pop('frame'),first.pop('items')
        signal=observe_home(app,first=(p,items))
        row['verified_home_reused']=True
        pos=signal.get('entry') or app.find_text(items,'基建',exact=True)
    elif isinstance(signal,dict) and signal.get('status')=='pending' and signal.get('entry'):
        pos=signal['entry']  # same owner, no input since the fresh badge frame
    else:
        if not app.goto_main_menu():row['reason']='home_unverified';return row
        p=app.shot('base_notify_home');items=app.ocr(p)
        signal=observe_home(app,first=(p,items))
        pos=app.find_text(items,'基建',exact=True) or app.find_text(items,'BASE',exact=True)
    row['base_badge']=signal
    if signal['status']=='clear':
        row.update(complete=True,reason='home_badge_absent_verified',home_verified=True,
                   one_click_collectables_cleared=True,remaining_notifications_not_assumed_zero=True)
        return row
    if not pos or app._maa_task_queue_running() is not False:row['reason']='base_entry_unread_or_busy';return row
    app.tap(*pos);app.wait(3)
    from base_todo_signal_v1 import native_bell,drain_panel,panel_choices,visible_bell
    bell=None;first_panel=None;last=None
    for attempt in range(3):
        if app._maa_task_queue_running() is not False:row['reason']='queue_not_idle';return row
        if attempt:app.wait(.8)
        p=app.shot('base_notify_before' if not attempt else f'base_notify_bell_recheck_{attempt-1}')
        if not p or str(p)==last:continue
        last=str(p);items=app.ocr(p)
        if any('待办事项' in str(t) and x<280 and y>950 for t,x,y in items) and panel_choices(items)[0]:
            first_panel=(p,items)
            break
        if not any('进驻总览' in str(t) or '控制中枢' in str(t) for t,*_ in items):
            row['reason']='base_page_unverified'
            continue
        row.pop('reason',None)
        covered=any(w in str(t) for t,x,y in items for w in ('获得信用点','获得物资','确认升级','网络连接'))
        if not covered:
            bell=native_bell(app,p) or bell_position(p)
            if visible_bell(p,items,bell):break
            bell=None
        if not covered and signal.get('status')!='pending':break
        row.setdefault('occluded_or_unreadable',str(p))
    row.update(before=last,bell=bell)
    if not first_panel:
        if not bell:
            row.setdefault('reason','notification_template_unverified')
            return row
        if app._maa_task_queue_running() is not False:row['reason']='queue_not_idle';return row
        app.tap(bell['x'],bell['y']);app.wait(2)
    if not drain_panel(app,row,actions,limited=getattr(app,'_evening_free_panel',False) is True,first=first_panel):
        return row
    # MAA's documented blank exit region; only after this known panel.
    if app._maa_task_queue_running() is not False:
        row.update(complete=False,reason='queue_not_idle');return row
    if callable(continuation) and (not owner or owner!=getattr(app,'_RUN_MUTEX_HANDLE',None)):
        row.update(complete=False,home_verified=False,reason='base_owner_changed')
        return row
    if not row.get('panel_closed'):
        app.tap(412,187);app.wait(2)
    home=continuation(row) if callable(continuation) else None
    # None means no hand-off. Otherwise the visit already owned the return.
    if home is not None:
        row.update(home_verified=home is True,complete=row['complete'] and home is True)
        return row
    if callable(continuation) and (owner!=getattr(app,'_RUN_MUTEX_HANDLE',None)
                                   or app._maa_task_queue_running() is not False):
        row.update(complete=False,home_verified=False,reason='base_return_not_owned')
        return row
    row['home_verified']=app.goto_main_menu() is True
    if not row['home_verified'] and app._maa_task_queue_running() is False:
        from daily_home_state_v1 import home_anchors
        check=app.shot('base_notify_return_verify')
        row['home_verified']=home_anchors(app.ocr(check))
        row['home_recheck']=str(check)
    row['complete']=bool(row['complete'] and row['home_verified'])
    app.log('✅ 基建通知中可一键收取项已检查；非一键通知不伪报为0' if row['complete'] else '⚠️ 基建通知回程未核验')
    return row


@contextmanager
def boundary(app):
    import daily_mainline_completion_v1 as completion
    original_install=completion.install;saved=[]
    def late(runtime,*a,**k):
        result=original_install(runtime,*a,**k);saved.append(runtime.check_and_clear_badges)
        runtime.check_and_clear_badges=lambda *a,**k:collect(runtime,*a,**k)
        return result
    with patch.object(completion,'install',late):
        try:yield
        finally:
            for old in reversed(saved):app.check_and_clear_badges=old
