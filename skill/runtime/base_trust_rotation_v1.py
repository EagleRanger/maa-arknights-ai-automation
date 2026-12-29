"""Trust-only assignments. No worker roster, Recall, resources or MAA queues."""
from pathlib import Path
import re

from activity_room_invite_v1 import blue_card_bounds, selected_trust
from activity_room_trust_select_v1 import ascending_arrow
from activity_room_navigation_v1 import actual_room
from activity_room_inventory_v1 import room_cards
from ark_host.cooperation_v1 import atomic_json, read_message

SLOTS = ('控制中枢', 'B1', 'B2', 'B3', 'B4')


class Unclear(RuntimeError):
    pass


def unique(rows, key, region=lambda x,y: True):
    points = [(x,y) for t,x,y in rows if t.strip()==key and region(x,y)]
    if len(points)!=1:
        raise Unclear(f'{key}: expected one label')
    return points[0]


def percent(rows, region):
    values = {int(m[1]) for t,x,y in rows if region(x,y)
              if (m := re.fullmatch(r'(\d{1,3})%', str(t).replace(' ','').replace('％','%')))}
    if len(values)==1 and max(values)<=200:
        return values.pop()
    return None


def deputies(rows):
    unique(rows,'罗德岛基建副手',lambda x,y:y<350)
    result={}
    for slot in SLOTS:
        x,y=unique(rows,slot,lambda x,y:x<1220 and y>380)
        trust=percent(rows,lambda a,b:abs(a-x)<75 and 15<b-y<70)
        result[slot]=(trust,(x,y-115))
    return result


def room_trust(rows):
    if not actual_room(rows):
        raise Unclear('not an activity room')
    return percent(rows,lambda x,y:x<510 and 878<y<994 or
                   x>1350 and 670<y<795 and any('当前使用者信息' in t for t,*_ in rows))


def selected_name(rows):
    names={t.strip() for t,x,y in rows if x<395 and 151<y<217 and
           re.fullmatch(r'[\w·\-\u00b7²]+', t.strip()) and not t.strip().isdigit()}
    if len(names)==1:
        return names.pop()
    raise Unclear('selected operator identity unclear')


def candidate(path, rows,skip=()):
    unique(rows,'信赖值',lambda x,y:x>1150 and y<110)
    unique(rows,'确认',lambda x,y:x>1400 and y>965)
    if not ascending_arrow(path):
        raise Unclear('not sorted by ascending trust')
    bounds,size=blue_card_bounds(path)
    if size!=(1920,1080) or len(bounds)!=1:
        raise Unclear('current selection not unique')
    bx,by,w,h=bounds[0]
    if percent(rows,lambda x,y:bx<x<bx+w and by+h*.75<y<by+h)!=200:
        raise Unclear('current selection is not full')
    for col in range(6):
        cx=666+219*col
        for cy in (320,736):
            if bx<cx<bx+w and by<cy<by+h:
                continue  # current holder is pinned before the ascending list
            if (cx,cy) in skip:
                continue
            if any(re.search(r'B\d{1,3}|ACTIVITY|副手|已入驻|已进驻',t,re.I)
                   and abs(x-cx)<105 and abs(y-cy)<200 for t,x,y in rows):
                continue
            score=percent(rows,lambda x,y:abs(x-cx)<100 and 130<y-cy<192)
            if score is None:
                raise Unclear('unreadable candidate')
            if score<200:
                return (cx,cy),score
            return None
    raise Unclear('no free candidate visible')


def selection(path,rows,point,score):
    name=selected_name(rows)
    bounds,size=blue_card_bounds(path)
    ok=selected_trust(rows,bounds,name,score,*size)
    if ok and ascending_arrow(path):
        x,y,w,h=bounds[0]
        if x<point[0]<x+w and y<point[1]<y+h:
            return name,ok
    raise Unclear('selection changed or candidate not eligible')


class Rotation:
    def __init__(self,port,out):
        self.port=port
        self.path=Path(out)/'trust-rotation.json'
        self.result=read_message(self.path) or {'verified':[], 'observed':{}, 'pending':None}
        if self.result['pending']:
            raise Unclear('prior confirmation pending; reconcile only')

    def save(self):
        atomic_json(self.path,self.result)

    def read(self):
        self.frame,self.rows=self.port.current()
        return self.rows

    def act(self,action,*args):
        self.port.perform(action,*args)
        return self.read()

    def tap(self,point):
        return self.act('tap',*point)

    def replace(self,slot,previous=None):
        if any(r['slot']==slot for r in self.result['verified']):
            raise Unclear('already replaced')
        key=unique(self.rows,'信赖值',lambda x,y:x>1150 and y<110)
        for _ in range(2):
            if ascending_arrow(self.frame):
                break
            self.tap(key)
            key=unique(self.rows,'信赖值',lambda x,y:x>1150 and y<110)
        source,items=self.frame,self.rows
        old=selected_name(self.rows)
        skipped=[]
        while True:
            option=candidate(source,items,skipped)
            if not option:
                self.act('back')
                self.result.setdefault('no_candidate',[]).append(slot)
                return
            point,score=option
            if skipped and percent(self.rows,lambda x,y:abs(x-point[0])<100 and 130<y-point[1]<192)!=score:
                raise Unclear('picker moved')
            self.tap(point)
            name,confirm=selection(self.frame,self.rows,point,score)
            if old==name:
                raise Unclear('same operator')
            if not any(r['new']==name for r in self.result['verified']):
                break
            skipped.append(point)
        change=dict(slot=slot,old=old,new=name,before=200,after=score,selected=str(self.frame))
        self.result['pending']=change
        self.save()
        self.tap(confirm)
        if previous is not None:
            after=deputies(self.rows)
            if any(after[k][0]!=(score if k==slot else previous[k][0]) for k in SLOTS):
                raise Unclear('deputy change needs readback')
        else:
            if actual_room(self.rows)==slot and not any('当前使用者信息' in t for t,*_ in self.rows):
                self.tap(unique(self.rows,'使用者',lambda x,y:x<210 and 320<y<580))
            if (actual_room(self.rows)!=slot or room_trust(self.rows)!=score or
                    not any(t.strip()==name and x>1250 and 600<y<730 for t,x,y in self.rows)):
                raise Unclear('room user change needs readback')
        change['proof']=str(self.frame)
        self.result['verified'].append(change)
        self.result['pending']=None
        self.save()

    def rotate_deputies(self,keys=SLOTS):
        data=deputies(self.read())
        for key in keys:
            score,point=data[key]
            self.result['observed'][key]=score
            if score==200:
                self.tap(point)
                self.replace(key,data)
                data=deputies(self.rows)
        self.result['deputies']={k:v[0] for k,v in data.items()}
        self.save()

    def overview(self):
        if any(word in str(t) for t,x,y in self.rows for word in (
                '待办事项','点击全部','网络连接','确认','是否','获得物资','离开罗德岛','取消')):
            raise Unclear('overlay on base overview')
        unique(self.rows,'进驻总览',lambda x,y:x<400)
        unique(self.rows,'建造模式',lambda x,y:x<400)
        unique(self.rows,'OFF',lambda x,y:x<400)

    def control_center(self):
        # During zoom the room moves down into the space between the two
        # fixed left labels. Only this compact layout needs a second frame.
        previous=None
        for attempt in range(3):
            if attempt:
                self.read()
                self.overview()
            if any(k in str(t) for t,_,_ in self.rows for k in ('确认','是否','获得物资','离开罗德岛','取消')):
                raise Unclear('overlay on base overview')
            point=unique(self.rows,'控制中枢',lambda x,y:105<y<290)
            header=unique(self.rows,'进驻总览',lambda x,y:x<400)
            mode=unique(self.rows,'建造模式',lambda x,y:x<400)
            if (point[1]<(header[1]+mode[1])/2 or
                    previous and max(abs(a-b) for a,b in zip(previous,point))<=5):
                return point
            previous=point
        raise Unclear('control center still moving')

    def grid(self):
        for n in range(5):
            self.overview()
            cards=room_cards(self.rows)
            if cards:
                return cards
            if n<4:
                self.act('swipe',1500,850,850,850)
        raise Unclear('room overview not reached')

    def rotate_rooms(self,*,resume_first=None):
        self.read()
        seen=set()
        if resume_first:
            unique(self.rows,resume_first,lambda x,y:565<x<770 and 260<y<410)
            self.replace(resume_first)
            self.result['observed'][resume_first]=200
            seen.add(resume_first)
            self.act('back')
            self.overview()
        for index in range(len(seen),8):
            self.tap(self.grid()[index])
            slot=actual_room(self.rows)
            if not slot or slot in seen:
                raise Unclear('ambiguous room identity')
            seen.add(slot)
            score=room_trust(self.rows)
            if score in (None,200):
                if not any('当前使用者信息' in t for t,*_ in self.rows):
                    self.tap(unique(self.rows,'使用者',lambda x,y:x<210 and 320<y<580))
                if actual_room(self.rows)!=slot:
                    raise Unclear('wrong room')
                unique(self.rows,'当前使用者信息',lambda x,y:x>1200)
                score=room_trust(self.rows)
                if score==200:
                    x,y=unique(self.rows,'ACTIVITY',lambda x,y:x>1350 and 500<y<710)
                    self.tap((x,y-150))
                    self.replace(slot)
            self.result['observed'][slot]=score
            self.save()
            for _ in range(2):
                if actual_room(self.rows)!=slot:
                    break
                self.act('back')
            self.overview()
        self.result['rooms_checked']=len(seen)
        self.save()

class DailyPort:
    def __init__(self,app):
        self.app=app
        self.index=0
        self.owner=app._RUN_MUTEX_HANDLE
        self.summary=getattr(app,'_RUN_SUMMARY',None)

    def ready(self):
        if (not self.owner or self.app._RUN_MUTEX_HANDLE!=self.owner
                or getattr(self.app,'_RUN_SUMMARY',None) is not self.summary
                or self.app._maa_task_queue_running() is not False):
            raise Unclear('base input not owned')

    def current(self):
        self.ready()
        self.index+=1
        path=self.app.shot('base_trust_'+str(self.index))
        return path,self.app.ocr(path)

    def perform(self,action,*args):
        self.ready()
        if action=='tap':
            self.app.tap(*args)
        elif action=='back':
            self.app.back()
        elif action=='swipe':
            self.app.swipe(*args,700)
        elif action!='observe':
            raise Unclear('unknown input')
        self.app.wait(1.65)


def _check_account(app,expected,frame,rows):
    from account_progress_v1 import uid_from_items
    from daily_home_state_v1 import home_anchors
    from navigation_text_v1 import crop_read
    if not expected or app.PKG!=expected['client'] or not home_anchors(rows):
        raise Unclear('home required')
    uid=uid_from_items(rows) or uid_from_items(crop_read(app,frame,(12,610,320,675),scale=3))
    if not uid or str(uid)!=str(expected['uid']):
        raise Unclear('account changed')

def from_home(run,app,expected,slots=None):
    return _rotate(run,app,expected,slots,enter=True)


def _rotate(run,app,expected,slots,*,enter):
    # An explicit assignment scope never falls back to the whole base.
    roles=dict(zip(('chief','B1','B2','B3','B4'),SLOTS))
    if slots is None:slots=['rooms',*roles]
    if not slots or not set(slots)<={'rooms',*roles}:
        raise Unclear('unknown trust assignment scope')
    keys=[name for role,name in roles.items() if role in slots]
    if enter:
        rows=run.read()
        _check_account(app,expected,run.frame,rows)
        run.tap(unique(rows,'基建'))
        if not any('进驻总览' in t for t,*_ in run.rows):
            run.act('observe')
    run.overview()
    if keys:
        run.tap(run.control_center())
        unique(run.rows,'控制中枢',lambda x,y:y<130)
        run.tap(unique(run.rows,'基建副手',lambda x,y:x<250))
        run.rotate_deputies(keys)
        for _ in range(2):
            if any(t=='进驻总览' for t,*_ in run.rows):
                break
            if not any(t in ('罗德岛基建副手','基建副手') for t,*_ in run.rows):
                raise Unclear('unknown deputy exit')
            run.act('back')
        run.overview()
    if 'rooms' in slots:
        run.rotate_rooms()


def collect_with_visit(collector,app,claim_tasks,directory,*,expected,slots=None):
    """One notification visit. No change to policy on a missing or unsafe hand-off."""
    from unittest.mock import patch
    import navigation_routes_v1 as routes
    lock=getattr(app,'_RUN_MUTEX_HANDLE',None)
    summary=app._RUN_SUMMARY
    checked_badge=None
    tap=getattr(app,'tap',None)
    def guarded_tap(*args,**kwargs):
        nonlocal checked_badge
        row=summary.get('base_notification_cleanup') or {}
        badge=row.get('base_badge')
        if badge and checked_badge is not badge:
            images=badge.get('evidence') or []
            if not images:
                raise Unclear('missing base entry observation')
            # Initial UID is checked once on the exact entry just observed.
            _check_account(app,expected,images[-1],app.ocr(images[-1]))
            checked_badge=badge
        if (app._RUN_MUTEX_HANDLE!=lock or app._RUN_SUMMARY is not summary
                or app._maa_task_queue_running() is not False):
            # drain_panel records its intent before calling tap. Mark only
            # this unissued tap; never clear an earlier unsettled submission.
            pending=row.get('pending_panel_action') or {}
            step=(row.get('steps') or [{}])[-1]
            action=(step.get('actions') or [()])[0]
            if (pending and pending.get('before')==step.get('evidence') and len(action)==3
                    and tuple(action[1:])==args and pending.get('label')==action[0]):
                row['unsubmitted_panel_action']=row.pop('pending_panel_action')
                step.update(planned=step['actions'],actions=[],submitted=False)
            raise Unclear('base input no longer owned')
        return tap(*args,**kwargs)

    def on_overview(row):
        badge=row.get('base_badge') or {}
        images=badge.get('evidence') or []
        if (not lock or app._RUN_MUTEX_HANDLE!=lock or app._RUN_SUMMARY is not summary
                or row is not summary.get('base_notification_cleanup')
                or badge.get('status')!='pending' or not images
                or row.get('complete') is not True or row.get('pending_panel_action')
                or row.get('one_click_collectables_cleared') is not True
                or 'base_trust_rotation' in summary
                or (summary.get('base_333') or {}).get('status')!='applied_verified'):
            return None
        # Verify the home frame from this very entry, not an account cache.
        # The next screenshot must still be the idle base after the panel.
        try:
            port=DailyPort(app)
            port.ready()
            if checked_badge is not badge:return None
            if (Path(directory)/'trust-rotation.json').exists():return None
            run=Rotation(port,directory)
            run.read()
            run.overview()
            if app._RUN_MUTEX_HANDLE!=lock:return None
            port.ready()
        except (Unclear,ValueError,TypeError,KeyError,OSError,RuntimeError,AttributeError):
            routes.record(app,'base_trust','fallback','account_or_overview_not_confirmed')
            return None
        row['trust_entry']='same_base'
        row['trust_overview']=str(run.frame)
        returned=_complete(run,app,row,directory,expected,slots)
        info=summary.get('base_trust_rotation') or {}
        status='verified' if returned and info.get('status')=='verified' else 'held'
        routes.record(app,'base_trust',status,'notification_to_overview')
        return returned

    if (not directory or not expected or not expected.get('uid') or not callable(tap)
            or getattr(app,'_evening_free_panel',False) or not lock):
        return collector(app,claim_tasks)
    try:
        with patch.object(app,'tap',guarded_tap):
            if not routes.enabled(app,'base_trust'):return collector(app,claim_tasks)
            with patch.object(app,'_base_panel_continuation',on_overview,create=True):
                return collector(app,claim_tasks)
    except Unclear as exc:
        record=summary.setdefault('base_notification_cleanup',{})
        record.update(complete=False,reason=str(exc))
        return record


def after_collect(app, row, directory, *, expected, slots=None):
    """One local full-run tail only. Never repeat a completed or pending assignment."""
    summary=app._RUN_SUMMARY
    if ('base_trust_rotation' in summary or row.get('complete') is not True
            or row.get('pending_panel_action') or getattr(app,'_evening_free_panel',False)
            or row.get('home_verified') is not True or not row.get('one_click_collectables_cleared')
            or (summary.get('base_333') or {}).get('status')!='applied_verified'):
        return
    _complete(None,app,row,directory,expected,slots)


def _complete(run,app,row,directory,expected,slots):
    summary=app._RUN_SUMMARY
    enter=run is None
    info=summary['base_trust_rotation']={'status':'checking','changes':0}
    path=Path(directory)/'trust-rotation.json'
    if path.exists():
        info.update(status='readback_only',receipt=str(path))
        return
    info['entry']='home' if enter else 'same_base'
    try:
        if enter:run=Rotation(DailyPort(app),directory)
        _rotate(run,app,expected,slots,enter=enter)
        info['status']='verified' if None not in run.result['observed'].values() else 'partial'
    except Exception as exc:
        info.update(status='needs_review',reason=str(exc))
    finally:
        if run:
            info.update(changes=len(run.result['verified']),receipt=str(path))
            try:
                run.port.ready()
                info['home_verified']=app.goto_main_menu() is True
            except Exception as exc:
                info.update(home_verified=False,return_error=str(exc))
            if not info['home_verified']:
                info['status']='needs_review'
                row.update(complete=False,home_verified=False,reason='trust_return_unverified')
            run.result['outcome']=info
            run.save()
        app.log(f"[基建信赖] {info['status']}，已核实更换 {info['changes']} 人")
    return info.get('home_verified') is True
