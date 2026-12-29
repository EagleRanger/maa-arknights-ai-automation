"""Cold login only: early START evidence, one input, fresh-frame handoff."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import time
from unittest.mock import patch

from daily_login_visual_v1 import StartupUnverified
import poll_frames_v1 as frames


def _resource_attempts(summary):
    # Both dialogs belong to this one boot, even when the error number changes.
    return sum(((summary or {}).get(key) or {}).get('attempts',0)
               for key in ('resource_version_retry','login_resource_retry'))


@contextmanager
def shared_login_probe(app, *, popups=False, handoff=None):
    """Share one observation across detectors, never across an input or wait."""
    states={'event_recovery_page_identity','dp_tr1_v34_result_probe','dp_v37_result_probe',
            'dp_v45_ds_result_probe','state'}
    overlays={'mooncake_baking_before','mooncake_choice_before','login_resource_retry_popup','popup'}
    tags=overlays if popups else states
    if handoff:
        tags=states|overlays|{'login_resource_retry_probe','daily_reward_popup_recheck'}
    image,rows=handoff or (None,None)
    seen=set()
    expires=time.monotonic()+3 if handoff else None
    original_shot,original_ocr=app.shot,getattr(app,'ocr',None)
    counts=getattr(app,'_RUN_SUMMARY',None)
    login_input=None if popups or handoff else getattr(app,'_navigation_start_input',None)
    retry_frame=None
    def count(name):
        if isinstance(counts,dict):
            ledger=counts.setdefault('startup_frame_reuse',{})
            ledger[name]=ledger.get(name,0)+1
    def reset():
        nonlocal image,rows
        image=rows=None
        seen.clear()
    def capture(tag,*a,**kw):
        nonlocal image,retry_frame
        retry_frame=None
        # This is the shared 1103 reader's last step before advancing its
        # own counter. Stop here, before it records or submits a fourth try.
        if tag=='resource_1103_confirm' and _resource_attempts(counts)>=3:
            counts['login_resource_retry']['status']='retry_budget_exhausted'
            raise StartupUnverified('resource_version_failed_after_three_retries')
        if tag not in tags or a or kw or (handoff and (image is None or time.monotonic()>expires)):
            reset()
            result=original_shot(tag,*a,**kw)
            if login_input and tag=='resource_1103_confirm' and not (a or kw):
                retry_frame=result
            return result
        if tag in seen and not handoff:reset()
        seen.add(tag)
        if image is None:image=original_shot(tag)
        else:count('captures_saved')
        return image
    def read(p,*a,**kw):
        nonlocal rows
        if image is None or p!=image or a or kw:
            reset()
            return original_ocr(p,*a,**kw)
        if rows is None:
            result=original_ocr(p)
            # A nested supply/update handler may have acted while reading.
            if p!=image:return result
            rows=result
        else:count('ocr_saved')
        return list(rows)
    def snapshot():
        from daily_home_state_v1 import home_anchors
        if image is None or not rows or not home_anchors(rows):return None
        text=''.join(str(t).replace(' ','') for t,_,_ in rows)
        if any(s in text for s in ('配给','签到','公告','资讯速报','获得物资','获得奖励','资源载入','网络异常',
                                   '请重试','确认','取消','立即更新','正在连接','月饼','是否','登录','同步')):
            return None
        return image,tuple(rows)
    snapshot.observation=lambda:(image,rows)
    def invalidator(name,fn):
        def call(*a,**kw):
            nonlocal retry_frame
            frame,retry_frame=retry_frame,None
            reset()
            # Only the shared login reader can confirm this fresh retry frame.
            if name=='tap' and frame and not kw:
                proof=(counts or {}).get('login_resource_retry') or {}
                if (proof.get('status')=='retry_requested' and proof.get('first_frame')
                        and proof.get('second_frame')==str(frame)
                        and proof.get('button')==a and proof.get('first_frame')!=str(frame)):
                    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
                        raise StartupUnverified('resource_1103_not_idle')
                    result=login_input(*a)
                    if result is False:raise StartupUnverified('resource_1103_submit_unverified')
                    return result
            return fn(*a,**kw)
        return call
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'shot',capture))
        if original_ocr:stack.enter_context(patch.object(app,'ocr',read))
        for name in ('tap','swipe','back','wait','keyevent','goto_main_menu'):
            fn=getattr(app,name,None)
            if callable(fn):stack.enter_context(patch.object(app,name,invalidator(name,fn)))
        yield snapshot

def inspect_frame(path, engine, previous=None):
    """Read only the two fixed login regions. No input and no AI calls."""
    import cv2
    import numpy as np
    frame = frames.image_of(path)
    if frame is None or frame.shape != (1080, 1920, 3):
        return 'other', None
    sample = frame[::24, ::24]
    if np.percentile(sample, 98) < 28:
        return 'dark', None
    header, button = frame[:160,:625], frame[990:1060,900:1020]
    key = tuple(cv2.resize(c,(64,24),interpolation=cv2.INTER_AREA)
                for c in (header,button,frame[290:810,520:1400]))
    if previous is not None and all(cv2.absdiff(a,b).mean()<2 for a,b in zip(key,previous)):
        return 'same_login', key
    if engine is None or np.percentile(button,98)<200:
        return 'other', key
    texts, _ = engine.text_recognizer(cv2.resize(frame[1016:1041,932:991],None,fx=4,fy=4))
    if not any(str(t).strip().upper()=='START' and float(s)>=.8 for t,s in texts):
        return 'other', key
    rows, _ = engine(header)
    labels = ''.join(str(t).replace(' ','') for _,t,s in rows or [] if float(s)>=.75)
    if '清除缓存' in labels and '网络检测' in labels:
        # An overlaid white confirm control owns input. Check the same frame
        # used for OCR; let the established full handler verify ambiguous glyphs.
        mask=cv2.inRange(frame[680:790,880:1040],(225,225,225),(255,255,255))
        shapes=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
        if any(45<=w<=70 and 45<=h<=70 for _,_,w,h in map(cv2.boundingRect,shapes)):
            return 'other', key  # modal has input focus, not the START behind it
        return 'login', key
    return 'other', key


def _retry_dialog(items):
    import re
    from login_resource_retry_v1 import is_resource_version_retry_page
    center=''.join(''.join(str(s).split()) for s,x,y in items if 440<x<1490 and 340<y<640)
    if not (is_resource_version_retry_page(center) and '获取资源版本信息失败' in center
            and '重试' in center and re.findall(r'错误号[:：]?(\d+)',center)==['0']):
        return False
    return (any('正在获取更新' in str(s) and y>910 for s,x,y in items)
            and not any(k in str(s) for s,x,y in items for k in ('领取','理智恢复','确认购买','切换账号')))


def _retry_version(app, first, rows, wait):
    """The hot-update failure dialog is not an in-battle disconnect or a reward."""
    from daily_login_resource_retry_v1 import confirm_button
    if not first or not rows or not _retry_dialog(rows):return False
    status=app._RUN_SUMMARY.setdefault('resource_version_retry',dict(attempts=0,history=[]))
    def idle():
        if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
            raise StartupUnverified('resource_version_retry_not_idle')
    idle()
    if _resource_attempts(app._RUN_SUMMARY)>=3:
        status['status']='exhausted'
        raise StartupUnverified('resource_version_failed_after_three_retries')
    try:
        before=confirm_button(first)
        if not before:raise StartupUnverified('resource_version_retry_button_unverified')
        second=app.shot('version_zero_retry')
        after=app.ocr(second)
        if str(second)==str(first):raise StartupUnverified('resource_version_no_new_frame')
        if not _retry_dialog(after):return False
        point=confirm_button(second)
    except (OSError,ValueError,TypeError) as exc:
        raise StartupUnverified('resource_version_retry_readback_failed') from exc
    if not point or max(abs(a-b) for a,b in zip(point,before))>6:
        raise StartupUnverified('resource_version_retry_point_changed')
    idle()
    status['attempts']+=1
    status.update(status='retry_requested')
    status['history'].append(dict(first=str(first),second=str(second),button=point))
    app.log(f"[登录恢复] 获取资源版本失败，仅重试当前连接 {status['attempts']}/3")
    sender=getattr(app,'_navigation_start_input',app.tap)
    if sender(*point) is False:raise StartupUnverified('resource_version_retry_submit_unverified')
    wait((2,5,10)[_resource_attempts(app._RUN_SUMMARY)-1])
    return True


class LoadingScreen:
    """MAA's own post-START loading icon. Only defer a probe; never grant an action."""
    def __init__(self, app):
        self.app=app
        self.asset=None

    def load(self):
        import cv2
        import numpy as np
        import json
        resource=Path(self.app._maa_install_root())/'resource'
        task=json.loads((resource/'tasks/tasks.json').read_bytes().decode('utf-8-sig')).get('LoadingIcon',{})
        if task.get('template','LoadingIcon.png')!='LoadingIcon.png':return False
        x,y,w,h=task['roi']
        if not all(type(i) is int for i in (x,y,w,h)) or x<0 or y<0 or x+w>1280 or y+h>720:return False
        template=cv2.imdecode(np.fromfile(resource/'template/LoadingIcon.png',dtype=np.uint8),1)
        if template is None or not (8<=template.shape[0]<=h and 8<=template.shape[1]<=w) or template.std()<8:
            return False
        minimum=max(.92,float(task.get('templThreshold',.92)))
        return x,y,w,h,template,minimum

    def shown(self,frame):
        if getattr(frame,'shape',None)!=(1080,1920,3):return False
        import cv2
        try:
            if self.asset is None:self.asset=self.load()
            if not self.asset:return False
            x,y,w,h,template,minimum=self.asset
            image=cv2.resize(frame,(1280,720),interpolation=cv2.INTER_AREA)
            scores=cv2.matchTemplate(image[y:y+h,x:x+w],template,cv2.TM_CCOEFF_NORMED)
            return float(scores.max())>=minimum
        except (OSError,KeyError,ValueError,TypeError,AttributeError,cv2.error):
            self.asset=False
            return False


class ColdLogin:
    def __init__(self, app, wait, clock=time.monotonic, probe=inspect_frame):
        self.app, self.wait, self.clock, self.probe = app, wait, clock, probe
        self.sent = None
        self.login_key = None
        self.unknown_key = None
        self.home_checked = False
        self.home_frame = None
        self.loading=LoadingScreen(app)

    def read(self, full_state):
        # Transition frames are cheap; updates, reward actions and ambiguous
        # pages still belong to the existing dispatchers, with fresh evidence.
        until = self.clock()+15
        loading_count=0
        while True:
            try:
                pair=getattr(self.app,'_startup_poll_pair',None)
                img=pair.grab(self.app) if pair is not None else None
                try:
                    # A known loading screen authorizes no input. Bound even
                    # this skip so an overlay on a stuck scene still reaches
                    # the ordinary full-state and recovery handlers.
                    if (self.sent is not None and loading_count<4 and self.clock()<until
                            and self.loading.shown(img)):
                        loading_count+=1
                        stats=self.app._RUN_SUMMARY.setdefault('startup_frame_reuse',{})
                        stats['loading_waits']=stats.get('loading_waits',0)+1
                        kind,key='loading',None
                    else:
                        kind,key=self.probe(img if img is not None else self.app.shot('login_transition'),
                                            self.app._ocr_engine,self.login_key)
                finally:
                    del img  # do not keep a full BGR frame through sleep/legacy dispatch
            except (OSError, ValueError, RuntimeError):
                kind,key='other',None
            if kind in ('login','same_login'):
                self.login_key=key
                if self.sent is None:
                    return 'login'
                # Same screen after input: never convert it to a second tap.
            elif (kind=='other' or self.clock()>=until and self.sent is None):
                if kind=='other' and self.unknown_key is not None and key is not None and self.clock()<until:
                    import numpy as np
                    if all(np.abs(a.astype('int16')-b).mean()<2 for a,b in zip(self.unknown_key,key)):
                        self.wait(1)
                        continue
                with shared_login_probe(self.app) as current:
                    value=full_state()
                    first=current() if value=='main_menu' else None
                    captured,items=current.observation()
                if value=='unknown' and _retry_version(self.app,captured,items,self.wait):
                    self.unknown_key=None
                    if self.sent is not None and self.clock()-self.sent>=120:
                        raise StartupUnverified('startup_after_start_unverified_120s')
                    continue
                self.unknown_key=key if value=='unknown' else None
                if value=='login' and self.sent is not None:
                    pass
                elif value=='main_menu' and not self.home_checked:
                    self.wait(1)
                    with shared_login_probe(self.app) as confirm:
                        value=full_state()  # late supply/announcement must take priority
                        second=confirm() if value=='main_menu' else None
                    self.home_checked=value=='main_menu'
                    retry=getattr(self.app,'_RUN_SUMMARY',{}).get('resource_version_retry')
                    if self.home_checked and retry and first and second and first[0]!=second[0]:
                        retry['status']='verified_home_after_retry'
                    if first and second and first[0]!=second[0]:
                        self.home_frame=second
                    return value
                else:
                    return value
            if self.sent is not None and self.clock()-self.sent >= 120:
                raise StartupUnverified('startup_after_start_unverified_120s')
            self.wait(1)


@contextmanager
def navigation_start(app):
    """Login-only bootstrap for an explicitly non-collecting screen check."""
    def deny(*a,**kw):
        raise RuntimeError('纯导航启动遇到需要操作的页面，未领取或确认，请核实原页')
    with ExitStack() as stack:
        if callable(getattr(app,'tap',None)):
            stack.enter_context(patch.object(app,'_navigation_start_input',app.tap,create=True))
        for name in ('tap','back','swipe','goto_main_menu','run_maa','run_maa_copilot','run_maa_daily_tasks'):
            if callable(getattr(app,name,None)):stack.enter_context(patch.object(app,name,deny))
        yield


@contextmanager
def boundary(app):
    # Only the frozen bootstrap's direct wait(15)/get_state/tap call sites
    # belong to us. Nested update/overlay handlers and warm business calls
    # keep their original timing, and other modules keep their input owners.
    if not all(hasattr(app,k) for k in ('ensure_env','wait','tap','get_state','__file__')):
        yield
        return
    old_ensure=app.ensure_env
    def ensure(*args,**kwargs):
        old_wait,old_tap,old_state=app.wait,app.tap,app.get_state
        cold=ColdLogin(app,old_wait)
        enabled=False
        last_unknown=False;login_recheck=False
        announcement=False
        popup_input_at=None
        path=Path(app.__file__).resolve()
        def bootstrap(frame):
            return frame.f_code.co_name=='ensure_env' and Path(frame.f_code.co_filename).resolve()==path
        def wait(seconds,*a,**kw):
            nonlocal enabled,login_recheck
            if login_recheck and seconds==3 and bootstrap(sys._getframe(1)):
                login_recheck=False
                return old_wait(.2)
            if seconds==15 and bootstrap(sys._getframe(1)):
                enabled=True
                # The old post-click sleep is immediately followed by another
                # loop sleep. Keep slow-device budgets inside the observation.
                return old_wait(.5)
            return old_wait(seconds,*a,**kw)
        def state(*a,**kw):
            nonlocal last_unknown,announcement
            if enabled and bootstrap(sys._getframe(1)):
                value=cold.read(lambda:old_state(*a,**kw))
                if cold.home_frame:
                    tail.enter_context(shared_login_probe(app,handoff=cold.home_frame))
                    cold.home_frame=None
                last_unknown=value=='unknown'
                announcement=value=='announcement'
                return value
            return old_state(*a,**kw)
        def tap(x,y,*a,**kw):
            nonlocal popup_input_at
            if enabled and announcement:
                popup_input_at=cold.clock()
            if enabled and (x,y)==(961,1028) and bootstrap(sys._getframe(1)):
                if cold.sent is not None:
                    return
                if app._maa_task_queue_running() is not False:
                    raise StartupUnverified('startup_queue_not_idle')
                cold.sent=cold.clock()
                pair.before_input()
                app.log('[启动转场] START 已确认，发送一次，随后只观察页面变化')
                login=getattr(app,'_navigation_start_input',None)
                if login is not None:return login(x,y,*a,**kw)
            return old_tap(x,y,*a,**kw)
        with frames.startup(app) as pair, patch.object(app,'wait',wait),patch.object(app,'get_state',state),patch.object(app,'tap',tap), ExitStack() as tail:
            old_pop=getattr(app,'handle_popups',None)
            if not callable(old_pop):return old_ensure(*args,**kwargs)
            def pop(*a,**kw):
                nonlocal login_recheck,popup_input_at
                if enabled and last_unknown and cold.sent is None and bootstrap(sys._getframe(1)):
                    try:
                        img=pair.grab(app)
                        kind,_=inspect_frame(img if img is not None else app.shot('startup_popup_check'),app._ocr_engine)
                    except (ValueError,OSError,RuntimeError):kind='other'
                    if kind=='login':
                        login_recheck=True
                        return True  # login appeared during slower legacy checks; no popup or input
                if enabled and bootstrap(sys._getframe(1)):
                    popup_input_at=None
                    with shared_login_probe(app,popups=True):
                        result=old_pop(*a,**kw)
                    # The announcement handler already waited for the close.
                    # Remove only the bootstrap's second wait; re-read a fresh screen.
                    if result and announcement and popup_input_at is not None and cold.clock()-popup_input_at>=2.9:
                        login_recheck=True
                    return result
                return old_pop(*a,**kw)
            with patch.object(app,'handle_popups',pop):
                result=old_ensure(*args,**kwargs)
            saved=(getattr(app,'_RUN_SUMMARY',None) or {}).get('startup_frame_reuse',{})
            if enabled and saved and callable(getattr(app,'log',None)):
                app.log(f"[启动复用] 同帧减少截图 {saved.get('captures_saved',0)} 次，OCR {saved.get('ocr_saved',0)} 次")
            return result
    with patch.object(app,'ensure_env',ensure):
        yield
