"""Read-only batch navigation: one account, one controller, stay in the roster."""
from pathlib import Path

from account_progress_v1 import uid_from_items
from operator_home_labels_v1 import is_home
from operator_named_locator_retry_v1 import visible_name
from operator_training_return_v1 import return_page
from scan_retry_v1 import norm
from operator_roster_page_v1 import cards,card_body,roster

LABELS=dict(Sniper='狙击',Caster='术师',Medic='医疗',Pioneer='先锋',Warrior='近卫',
            Support='辅助',Special='特种',Tank='重装')

def header(rows):
    labels={(norm(t).strip('▼▽≡三='),x,y) for t,x,y in rows if 1728<x<1920 and 0<y<100
            and norm(t).strip('▼▽≡三=') in {*LABELS.values(),'职业','職業'}}
    return next(iter(labels)) if len(labels)==1 else None


def open_drawer(rows):
    # Selecting a role changes the cards but leaves the right rail expanded.
    # This is not the sort drawer and not a confirmation dialog.
    close=[(x,y) for t,x,y in rows if norm(t).strip('＞>〉›❯')=='收起' and 1770<x<1920 and 16<y<95]
    if (len(close)==1 and any(norm(t)=='ALL' and 1780<x<1920 and 90<y<168 for t,x,y in rows)
            and any(norm(t)=='稀有度' and 1360<x<1560 and 10<y<90 for t,x,y in rows)):return close[0]
    return None


def mission_bar(frame,unlock):
    """Read two segments under this card's own Unlock button (never a payment signal)."""
    import numpy as np
    from PIL import Image
    if not unlock:return None
    try:
        x,y=map(int,unlock)
        if not (1220<x<1550 and 265<y<990):return None
        with Image.open(frame['screenshot']) as im:
            if im.size!=(1920,1080):return None
            a=np.array(im.crop((x-105,y+9,x+106,y+40)).convert('RGB')).astype('int16')
    except (OSError,ValueError,KeyError,TypeError):return None
    r,g,b=a.transpose(2,0,1)
    blue=(r<22)&(abs(g-152)<20)&(abs(b-220)<20)
    gray=(abs(r-70)<5)&(abs(g-70)<5)&(abs(b-70)<5)
    rows=np.where(blue,2,np.where(gray,1,0))
    hits=[]
    for yi,row in enumerate(rows):
        bounds=np.flatnonzero(np.r_[True,row[1:]!=row[:-1],True])
        spans=[(l,h,int(row[l])) for l,h in zip(bounds,bounds[1:]) if row[l] and 70<=h-l<=84]
        for lft,rgt in zip(spans,spans[1:]):
            if 2<=rgt[0]-lft[1]<=8 and abs((lft[0]+rgt[1])/2-105)<=16:
                hits.append((yi,(lft[2]==2,rgt[2]==2)))
    if not hits or len({v for _,v in hits})!=1 or not any(j==i+1 for (i,_),(j,_) in zip(hits,hits[1:])):return None
    marks=hits[0][1];n=sum(marks)
    return dict(lit_segments=list(marks),completed_count=n,total=2,
                task_slots=[n==2]*2 if n!=1 else None,source='named_branch_unlock_bar')


def role_tile(app,frame,role):
    """Match a role icon only inside the native list's declared role rail."""
    import json
    import cv2
    import numpy as np
    from PIL import Image
    if role not in LABELS and role!='__collapse__':return None
    root=Path(app._maa_install_root())/'resource'
    rules=json.loads((root/'tasks/tasks.json').read_text('utf-8'))
    if role=='__collapse__':
        roi=rules['BattleQuickFormationCollapseRole'].get('roi')
        fn=rules['OperProgress@OperBoxRoleBarOpened'].get('template')
    else:
        key='BattleQuickFormationRole-'+role
        task=rules[key];base=rules['BattleQuickFormationRole']
        if task.get('baseTask')!='BattleQuickFormationRole':return None
        roi=task.get('roi',base.get('roi'));fn=task.get('template',key+'.png')
    if not isinstance(fn,str) or not roi:return None
    files=list((root/'template').rglob(fn))
    if len(files)!=1:return None
    x,y,w,h=roi
    with Image.open(frame['screenshot']) as im:
        if im.size!=(1920,1080):return None
        plane=np.array(im.convert('L').resize((1280,720)))
    with Image.open(files[0]) as im:tile=np.array(im.convert('L'))
    if tile.std()<2 or tile.shape[0]>h or tile.shape[1]>w:return None
    scores=cv2.matchTemplate(plane[y:y+h,x:x+w],tile,cv2.TM_CCOEFF_NORMED)
    _,score,_,(px,py)=cv2.minMaxLoc(scores)
    if not np.isfinite(score) or score<.93:return None
    th,tw=tile.shape
    scores[max(0,py-th//2):py+th//2+1,max(0,px-tw//2):px+tw//2+1]=-1
    if cv2.minMaxLoc(scores)[1]>=.90:return None
    return (round(1.5*(x+px+tw/2)),round(1.5*(y+py+th/2)))


class RosterCursor:
    def __init__(self,app,who,proof,remaining,owned_names=()):
        self.app=app;self.who=dict(who);self.proof=list(proof);self.remaining=remaining
        self.owned_names=set(owned_names)
        self.owner=(getattr(app,'_RUN_MUTEX_HANDLE',None),getattr(app,'PKG',None),getattr(app,'DEVICE',None))
        self.metrics=dict(home_entries=0,roster_returns=0,role_changes=0,card_hits=0,native_fallbacks=0)

    def safe(self):
        a=self.app
        return (all(self.owner) and self.owner==(a._RUN_MUTEX_HANDLE,a.PKG,a.DEVICE)
                and self.owner[1]==self.who.get('client') and bool(self.proof)
                and self.remaining()>0 and a._maa_task_queue_running() is False)

    def page(self,frame):
        page=return_page(frame['items'])
        if page or not roster(frame) or not self.owned_names:return page
        # The same mastery roster can display skills rather than module tags,
        # or level digits can vanish in OCR. Two rows of actual owned names
        # distinguish the roster without either of those incidental details.
        if any('确认' in norm(t) or '是否' in norm(t) for t,_,_ in frame['items']):return None
        hits=[p for name,p in cards(frame).items() if name in self.owned_names]
        if all(len({x//100 for x,y in hits if (y<800)==top})>=2 for top in (True,False)):
            return 'roster'
        return None

    def audit_pages(self, targets, output):
        """One walk, not one find per name. Never start native development here."""
        if getattr(self,'named_remainder',False):
            self.metrics['audit_tail']='previous_full_sweep_only_unresolved'
            for row in targets:
                if not self.safe():break
                yield row
            return
        from module_target_flow_v1 import _shot,_tap
        a=self.app;out=Path(output);out.mkdir(parents=True,exist_ok=True)
        pending={row['name']:row for row in targets};direction=1;previous=None;flipped=False
        sample=0;scrolls=0;stalls=0;unknown=0;stop='not_at_verified_roster'
        while pending and self.safe() and scrolls<100:
            sample+=1;f=_shot(a,out,'page_'+str(sample%2));items=f['items'];page=self.page(f)
            close=open_drawer(items)
            if close or is_home(items) or page in ('profile','dossier','module_management','module_requirements'):
                stalls+=1
                if stalls>6:break
                if close:
                    _tap(a,close)
                elif is_home(items):
                    if uid_from_items(items)!=self.who['uid']:break
                    pts=[(x,y) for t,x,y in items if norm(t)=='干员' and 1330<x<1650 and 410<y<610]
                    if len(pts)!=1:break
                    _tap(a,pts[0]);self.metrics['home_entries']+=1
                else:
                    _tap(a,getattr(a,'POS_BACK',(70,60)));self.metrics['roster_returns']+=1
                continue
            if page!='roster':
                unknown+=1
                if unknown<=2:a.wait(.65);continue
                stop='scene_unverified_after_three_frames';break
            unknown=0
            active=header(items)
            if active and active[0] in LABELS.values():
                _tap(a,active[1:]);drawer=_shot(a,out,'unfilter')
                pts=[(x,y) for t,x,y in drawer['items'] if norm(t)=='ALL' and 1770<x<1920 and 90<y<168]
                if len(pts)!=1 or not open_drawer(drawer['items']):break
                _tap(a,pts[0]);stalls+=1
                if stalls>6:break
                continue
            stalls=0;visible=cards(f);key=tuple(sorted(visible))
            if not key:stop='card_labels_unreadable';break
            candidates=[name for name in visible if name in pending]
            if candidates:
                # Re-read the same viewport after the caller returns; no stale tap.
                yield pending.pop(candidates[0]);continue
            if key==previous:
                if flipped:stop='both_scroll_edges_seen';break
                direction=-1;flipped=True
            previous=key
            start,end=(1450,740) if direction==1 else (740,1450)
            if not self.safe():break
            a.swipe(start,700,end,700,600);a.wait(.9);scrolls+=1
        self.metrics['audit_scrolls']=scrolls
        self.metrics['audit_stop']='all_required_names_visited' if not pending else stop

    def locate(self,goal,role,alias,out):
        from module_target_flow_v1 import _shot,_tap
        from operator_readonly_locator_v1 import run as native
        from operator_module_queue_v1 import read_profile
        from operator_threshold_v1 import _template_point
        a=self.app;out=Path(out);out.mkdir(parents=True,exist_ok=True)
        sample=0
        def read():
            nonlocal sample
            if not self.safe():raise ValueError('批量盘点控制权已变化')
            sample+=1
            return _shot(a,out,'roster_view_'+str(sample%2))
        def tap(point):
            if not self.safe():raise ValueError('批量盘点控制权已变化')
            _tap(a,point)
        def fail(reason):return dict(status='roster_lookup_unverified',reason=reason)
        def proof_native():
            if not self.safe():return fail('设备不空闲')
            self.metrics['native_fallbacks']+=1
            return native(a,goal['name'],role,out/'locator')
        def profile(f):
            found=read_profile(a,f,goal,alias)
            if not found:return fail('卡片与本人详情不一致')
            return dict(status='operator_page_located',method='roster_cursor',
                        profile_frame=f,profile_observation=found)
        def point_for_label(rows,label):
            pts={(x,y) for t,x,y in rows if 1728<x<1920 and 100<y<1060 and norm(t)==label}
            return pts.pop() if len(pts)==1 else None
        if getattr(self,'named_remainder',False):
            # Reuse the native name/role-only lookup for the small tail, never
            # initialize another whole-warehouse swipe for these missing names.
            current=read()
            if is_home(current['items']) and str(uid_from_items(current['items']))!=self.who['uid']:
                return fail('首页账号已变化')
            if self.page(current) not in ('roster','profile','dossier','module_management','module_requirements') and not (
                    is_home(current['items']) or open_drawer(current['items'])):return fail('尾项只读定位前页面未核实')
            result=proof_native()
            if result.get('status')!='operator_page_located':
                observed=profile(read())
                if observed.get('status')=='operator_page_located':return observed
            return result
        frame=read()
        for _ in range(6):
            rows=frame['items']
            close=open_drawer(rows)
            if close:
                tap(close);frame=read();continue
            if is_home(rows):
                if str(uid_from_items(rows))!=self.who['uid']:return fail('首页账号已变化')
                buttons=[(x,y) for t,x,y in rows if norm(t)=='干员' and 1330<=x<=1650 and 410<=y<=610]
                if len(buttons)!=1:return proof_native()  # on confirmed home only
                tap(buttons[0]);self.metrics['home_entries']+=1;frame=read();continue
            page=self.page(frame)
            if page=='roster':break
            if page=='medicine_preview':
                # There is no roster to resume from a previous unpaid mission
                # supply overlay. The shared return cancels it before navigation.
                from operator_training_return_v1 import operator_scope
                with operator_scope(a):
                    if not a.goto_main_menu():return fail('未核实退出上次未支付的理智药预览')
                frame=read();continue
            if page=='profile' and read_profile(a,frame,goal,alias):return profile(frame)
            if page not in ('module_management','module_requirements','profile','dossier','workshop_formula'):
                return fail('未知层，未点击确认或盲退首页')
            tap(getattr(a,'POS_BACK',(70,60)));self.metrics['roster_returns']+=1;frame=read()
        else:return fail('未回到干员列表')

        label=LABELS[role];seen=set();direction=1
        for _ in range(18):
            rows=frame['items']
            if self.page(frame)!='roster':return fail('列表转场未确认')
            point=cards(frame).get(goal['name']) or visible_name(rows,goal['name'])
            if point:
                tap(card_body(point));next_frame=read()
                if self.page(next_frame)=='roster':
                    retry=cards(next_frame).get(goal['name'])
                    if retry:tap(card_body(retry,True));next_frame=read()
                found=profile(next_frame)
                if found['status']=='operator_page_located':self.metrics['card_hits']+=1
                return found
            active=header(rows)
            if active is None or active[0]!=label:
                # Use the known role header, or the native unfiltered-role anchor.
                try:opener=(active[1:] if active else _template_point(a,frame,'OperProgress@OperBoxRoleNoFilter'))
                except (OSError,KeyError,ValueError,AttributeError):opener=None
                if not opener:return proof_native()
                tap(opener);drawer=read()
                target=point_for_label(drawer['items'],label)
                if not target:
                    try:target=role_tile(a,drawer,role)
                    except (OSError,KeyError,ValueError,AttributeError):target=None
                if not target:
                    # Only collapse a visibly open drawer; never click a hidden role.
                    try:close=role_tile(a,drawer,'__collapse__')
                    except (OSError,KeyError,ValueError,AttributeError):close=None
                    if close:
                        tap(close)
                        if self.page(read())=='roster':return proof_native()
                    return fail('职业筛选已展开，目标按钮未核实')
                tap(target);frame=read()
                close=open_drawer(frame['items'])
                if close:
                    tap(close);frame=read()
                active=header(frame['items'])
                if not active or active[0]!=label:return fail('职业筛选未核实')
                self.metrics['role_changes']+=1;continue
            labels=tuple(sorted((norm(t),round(x/20),round(y/20)) for t,x,y in rows
                         if (500<y<600 or 980<y<1065) and 30<x<1880))
            if not labels:return proof_native()
            if labels in seen:
                if direction==-1:return proof_native()
                direction=-1;seen.clear()
            seen.add(labels)
            if not self.safe():return fail('设备不空闲')
            start,end=(1450,620) if direction==1 else (620,1450)
            a.swipe(start,742,end,742,550);a.wait(.65);frame=read()
        return proof_native() if self.page(frame)=='roster' else fail('列表已变化')
