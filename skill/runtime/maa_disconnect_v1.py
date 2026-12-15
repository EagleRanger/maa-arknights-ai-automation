"""Wake an existing GUI queue on a confirmed offline stop. No second monitor."""
from contextlib import contextmanager
from pathlib import Path
import json
import re
import time
from datetime import datetime
from unittest.mock import patch

DAILY = frozenset(('StartUp', 'Infrast', 'Recruit', 'Mall', 'Award'))
TAIL = frozenset(('Recruit', 'Mall', 'Award'))
CALLBACK = re.compile(r'\[Px(\d+)\].*?Assistant::append_callback \| (TaskChainStart|TaskChainCompleted|TaskChainError|TaskChainStopped|SubTaskStart|AllTasksCompleted) (\{.+\})$')
GUI_START = re.compile(r'Start Task Chain: (\w+), Task ID: (\d+)\s*$')


class Cursor:
    """Mark before submission. Never read history as an event on a new queue."""
    def __init__(self, path):
        self.path = Path(path)
        self.fragment = b''
        self.identity = None
        self.offset = 0
        self.lost = False
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            return
        except OSError:
            self.lost = True
            return
        self.identity, self.offset = stat.st_ino, stat.st_size

    def lines(self):
        try:
            with self.path.open('rb') as stream:
                import os
                stat = os.fstat(stream.fileno())
                if self.identity not in (None, stat.st_ino) or stat.st_size < self.offset:
                    # A rotation is never proof that an earlier chain did not run.
                    self.fragment, self.offset, self.lost = b'', 0, True
                self.identity = stat.st_ino
                stream.seek(self.offset)
                data = stream.read(1024*1024)
                self.offset = stream.tell()
        except OSError:
            return
        if data:
            parts = (self.fragment + data).split(b'\n')
            self.fragment = parts.pop()
            for line in parts:
                yield line.decode('utf8','replace').rstrip('\r')


class Signals:
    def __init__(self, app, requested):
        self.requested = frozenset(requested or DAILY)
        self.since = datetime.now()
        self.identities = {}
        self.core, self.gui = Cursor(app.MAA_LOG), Cursor(app.MAA_GUI_LOG)
        self.current = self.gui_task = self.offline = self.stopped = None
        self.idle = self.ambiguous = False
        self.started, self.completed = set(), set()
        self.source = None
        self.gui_started=set()
        self.finished=False

    def read(self):
        for line in self.core.lines():
            if 'append_callback |' not in line or not any(
                    tag in line for tag in ('TaskChain','OfflineConfirm','AllTasksCompleted')):
                continue
            found = CALLBACK.search(line)
            if not found:continue
            pid,kind,raw = found.groups()
            try:
                data = json.loads(raw)
                chain, tid = data['taskchain'], data['taskid']
                if not isinstance(chain,str) or type(tid)!=int:raise ValueError()
            except (TypeError,ValueError,KeyError):
                self.ambiguous=True
                continue
            key=(int(pid),chain,tid)
            if kind=='TaskChainStart':
                self.finished=False
                if (chain not in self.requested or chain in self.started or self.offline
                        or self.current and self.current[0]!=key[0]):
                    self.ambiguous=True
                self.current=key
                self.identities[chain]=key
                self.started.add(chain)
            if key!=self.current:continue
            d=data.get('details') or {}
            if kind=='AllTasksCompleted' and not self.ambiguous and not self.stopped:
                self.finished=True
            if kind=='SubTaskStart' and isinstance(d,dict) and d.get('action')=='Stop' and str(d.get('task')).split('@')[-1]=='OfflineConfirm':
                self.offline,self.source=key,'OfflineConfirm'
            elif kind=='TaskChainStopped':
                self.stopped=key
                self.completed.discard(chain)
            elif kind=='TaskChainCompleted' and not self.offline and self.stopped!=key:
                self.completed.add(chain)
            elif kind=='TaskChainError':
                self.completed.discard(chain)
        for line in self.gui.lines():
            start=GUI_START.search(line)
            if start:
                self.gui_task=(start[1],int(start[2]))
                if start[1] not in self.requested:self.ambiguous=True
                self.gui_started.add(start[1])
                self.idle=False
                if self.offline and self.gui_task!=self.offline[1:]:self.ambiguous=True
            elif (self.gui_task and self.current and self.gui_task==self.current[1:]
                  and '[TaskQueueViewModel]' in line and re.search(r'游戏掉线[，,]\s*停止任务\s*$',line)):
                self.offline,self.source=self.current,self.source or 'gui_offline_stop'
            elif '[RunningState]' in line and 'Idle: false to true' in line and 'SetStopped' in line:
                self.idle=True
        if self.offline:
            self.completed.discard(self.offline[1])
        return self.offline

    def settled(self):
        return bool(self.offline and self.current==self.stopped==self.offline and
                    self.gui_task==self.offline[1:] and self.idle and not self.ambiguous)

    def remaining(self):
        if not self.settled() or self.core.lost or self.gui.lost or not self.requested<=DAILY:
            return set()
        return set((self.requested-self.started-self.gui_started)&(TAIL|{'Infrast'}))


class _Disconnected(Exception):
    pass


def wait_once(app, original, signals, args, kwargs, *, sleep=time.sleep):
    """Interrupt only MAA's long poll. Preserve normal intervals and other sleeps."""
    normal=app.wait
    read_state=getattr(app,'get_state',None)
    woke=False
    skip_probe=False
    def state():
        nonlocal skip_probe
        if skip_probe:
            skip_probe=False
            return 'maa_terminal_pending_readback'
        return read_state()
    def wait(seconds):
        nonlocal woke,skip_probe
        if seconds!=30:
            return normal(seconds)
        for _ in range(30):
            if signals.read():raise _Disconnected()
            if signals.finished and not woke:
                # Wake once, then let the original bounded log reader and decision
                # validate the entire queue. Never substitute a synthetic success.
                woke=skip_probe=True
                return
            sleep(1)
        if signals.read():raise _Disconnected()
        # Keep installed wait hooks (runtime controls, update policy) at their normal cadence.
        normal(0)
    with patch.object(app,'wait',wait),patch.object(app,'get_state',state,create=True):
        return original(*args,**kwargs)


def reconnect_button(root, path):
    """Return only MAA's own reconnection control on the current screenshot."""
    import cv2
    import numpy as np
    resources=Path(root)/'resource'
    try:
        tasks=json.loads((resources/'tasks/tasks.json').read_text('utf-8-sig'))
        stop,click=tasks['OfflineConfirm'],tasks['OfflineConfirmImpl']
        if (stop['action']!='Stop' or click['action']!='ClickSelf'
                or click['template']!='OfflineConfirm.png' or stop['roi']!=click['roi']):return None
        x,y,w,h=click['roi']
        def load(p):return cv2.imdecode(np.fromfile(str(p),np.uint8),cv2.IMREAD_COLOR)
        screen=load(path)
        template=load(resources/'template/OfflineConfirm.png')
        if screen is None or template is None or screen.shape[:2]!=(1080,1920):return None
        region=cv2.resize(screen,(1280,720),interpolation=cv2.INTER_AREA)[y:y+h,x:x+w]
        th,tw=template.shape[:2]
        if th>h or tw>w or template.std()<5:return None
        _,score,_,(u,v)=cv2.minMaxLoc(cv2.matchTemplate(region,template,cv2.TM_CCOEFF_NORMED))
        if score>=.95:return round(1.5*(x+u+tw/2)),round(1.5*(y+v+th/2))
    except (OSError,ValueError,KeyError,TypeError,cv2.error):
        return None
    return None

def reconnect(app, signals, receipt, deadline, budget):
    """Three confirmed attempts per original queue. Loading is not another attempt."""
    if (signals.source!='OfflineConfirm' or not signals.requested<=DAILY or
            not callable(getattr(app,'_maa_install_root',None))):return False
    from daily_home_state_v1 import home_anchors
    def safe():
        signals.read()
        return (signals.settled() and time.monotonic()<deadline and
                app._maa_process_ids()=={signals.offline[0]} and app._maa_task_queue_running() is False)
    try:
        for _ in range(4):
            if signals.settled():break
            time.sleep(.2)
            signals.read()
        root=app._maa_install_root()
        attempts=receipt['attempts']=[]
        loading=0
        last=None
        while safe():
            first=app.shot('maa_disconnect_current')
            if first==last:return False
            last=first
            point=reconnect_button(root,first)
            words=app.ocr(first)
            if not point:
                if home_anchors(words):
                    receipt.update(reconnect='home_verified',home=str(first))
                    return safe()
                if words or loading>=4:return False
                loading+=1
                app.wait(1)
                continue
            if not any('与神经网络连接丢失请重新连接'==re.sub(r'[\s，,。]','',str(t)) and
                       580<x<1340 and 355<y<550 for t,x,y in words):return False
            if not safe():return False
            fresh=app.shot('maa_disconnect_before_tap')
            if first==fresh or reconnect_button(root,fresh)!=point or not safe():return False
            if len(budget)>=3:
                receipt.update(reconnect='attempts_exhausted',last_frame=str(fresh))
                return False
            last=fresh
            budget.append(str(fresh))
            attempts.append(dict(attempt=len(budget),frame=str(fresh)))
            receipt.update(reconnect='awaiting_effect')
            app.log(f'[MAA掉线] 同页确认，第 {len(budget)}/3 次重连；不重投任务','WARN')
            app.tap(*point)
            loading=0
            app.wait(2*len(budget))
    except (OSError,ValueError,TypeError,RuntimeError) as exc:
        receipt['reconnect_error']=type(exc).__name__
    return False


def hold(app, signals):
    """No automatic navigation over sync errors. Only acknowledge a fresh, safe home."""
    from daily_home_state_v1 import home_anchors
    first=True
    def verify():
        nonlocal first
        signals.read()
        stop_ok=signals.settled() and app._maa_task_queue_running() is False
        info=dict(ok=False,read_only=True,state='maa_offline_stop',evidence=[],
                  interrupted=signals.offline[1],queue_stop_verified=stop_ok,
                  unstarted=sorted(signals.remaining()))
        if first:
            # Publish immediately, without waiting for ADB/OCR. Recheck requires a new frame.
            first=False
            return info
        if not stop_ok:return info
        try:
            path=app.shot('maa_offline_recheck')
            info['evidence']=[str(path)]
            if home_anchors(app.ocr(path)) and app._maa_task_queue_running() is False:
                info.update(ok=True,state='main_menu')
        except (RuntimeError,OSError,ValueError,TypeError) as exc:
            info['error']=type(exc).__name__
        return info
    handoff=getattr(app,'_startup_ai_wait',None)
    if not callable(handoff):return False
    accepted=handoff('maa_offline_stop_preserve_scene',verify)
    signals.read()
    return accepted=='main_menu' and signals.settled() and app._maa_task_queue_running() is False


def chain_status(original, text, chain):
    result=original(text,chain)
    if 'TaskChainStopped' in (text or ''):
        terminal=re.findall(r'TaskChain(Completed|Stopped|Error)\s+\{[^\n]*?"taskchain"\s*:\s*"'
                            +re.escape(chain)+r'"',text)
        if terminal and terminal[-1]=='Stopped':
            return dict(result,ok=False,completed=False,stopped=True)
    return result


@contextmanager
def boundary(app):
    """Observe only submissions belonging to this controller. Resume one unstarted tail at most."""
    if not all(hasattr(app,k) for k in ('MAA_LOG','MAA_GUI_LOG','wait_maa_complete','wait','_taskchain_status')):
        yield
        return
    submit,original,status=app.run_maa_daily_tasks,app.wait_maa_complete,app._taskchain_status
    active=None
    def start(enabled_tasks=None):
        nonlocal active
        active=None
        signals=Signals(app,enabled_tasks)
        result=submit(enabled_tasks=enabled_tasks)
        if result is True:active=signals
        return result

    def wait(*args,**kwargs):
        nonlocal active
        signals,active=active,None
        if not signals or kwargs.get('resume_existing') or not kwargs.get('prestarted_boundary'):
            return original(*args,**kwargs)
        deadline=time.monotonic()+kwargs.get('timeout',args[0] if args else 900)
        budget=[]
        def run(signals,prefix):
            try:
                result=wait_once(app,original,signals,args,kwargs)
            except _Disconnected:
                pass
            else:
                if not signals.read():
                    if prefix:
                        app._LAST_MAA_RUN_LOG=prefix+app._get_current_maa_run_log()
                    if (result is True and signals.finished and not signals.ambiguous
                            and 'Award' in signals.completed and signals.current
                            and signals.current[1]=='Award' and not signals.core.lost):
                        from task_tab_awards_v1 import after_award
                        after_award(app,identity=[*signals.current,signals.since.isoformat()])
                    return result
            first_queue=not prefix
            pid,chain,tid=signals.offline
            receipt=dict(source=signals.source,pid=pid,taskid=tid,interrupted=chain,
                         completed_before=sorted(signals.completed),status='waiting_for_ai')
            app._RUN_SUMMARY.setdefault('maa_disconnects',[]).append(receipt)
            if chain=='Infrast':
                # A stopped shift has no normal "after" probe. Keep the requested
                # scope in the report; only disarm its extra trip to the base.
                scope=getattr(app,'_base333_active_maa_scope',None)
                if scope and 'Infrast' in scope:
                    app._base333_active_maa_scope=set(scope)-{'Infrast'}
                    receipt['base_readback']='interrupted_verify_separately'
            app.log(f'[MAA掉线] {chain} #{tid} 已请求停止；保留原现场，按实际进度接续。','WARN')
            accepted=reconnect(app,signals,receipt,deadline,budget)
            exhausted=receipt.get('reconnect')=='attempts_exhausted'
            if not accepted and not exhausted:accepted=hold(app,signals)
            if exhausted:
                app.log('[MAA掉线] 三次重连后仍为掉线框，停止本次队列，保留已完成和未完成清单。','WARN')
            window=app._read_bounded_maa_log(app._LAST_MAA_RUN_START_LINE)
            prefix+=window['evidence_text']+'\n# MAA OFFLINE BOUNDARY\n'
            app._LAST_MAA_RUN_LOG=prefix
            remaining=signals.remaining() if accepted and first_queue else set()
            shift=None
            safe_daily=(accepted and first_queue and signals.requested<=DAILY and
                        not signals.core.lost and not signals.gui.lost)
            if safe_daily and chain=='Infrast' and app._RUN_SUMMARY.get('base_333'):
                from maa_offline_shift_v1 import Shift
                try:
                    shift=Shift(app,signals)
                    remaining.add(chain)
                    receipt['base_readback']='collect_only' if shift.finish_only else 'missing_rooms'
                except (OSError,ValueError,TypeError,KeyError) as exc:
                    receipt['base_hold']=str(exc)
            if safe_daily and chain in ('StartUp','Award'):
                # Home has already been checked and Award scans current claimable cards.
                remaining.add(chain)
            if 'Infrast' in remaining and not shift:
                from maa_offline_shift_v1 import check_plan
                try:check_plan(app._RUN_SUMMARY.get('base_333') or {})
                except (OSError,ValueError,KeyError,TypeError):
                    remaining.remove('Infrast')
            receipt.update(status='rechecked' if accepted else 'attempts_exhausted' if exhausted else 'needs_reconciliation',
                           resume_only=sorted(remaining))
            if not remaining:return 'maa_offline_partial'
            if (time.monotonic()>=deadline or app._maa_process_ids()!={pid}
                    or app._maa_task_queue_running() is not False):
                receipt.update(status='owner_or_time_changed',resume_only=[])
                return 'maa_offline_partial'
            def select(cfg):
                if shift:shift.configure(cfg)
                app._set_enabled_tasks(cfg,remaining)
            tail=Signals(app,remaining)
            with app.temporary_maa_config(select,'掉线接回：只做未完成的日常项'):
                app.reload_maa_after_config_switch('掉线后同一宿主接续')
                if submit(enabled_tasks=remaining) is not True:
                    receipt['status']='tail_not_started'
                    app._LAST_MAA_RUN_LOG=prefix
                    return 'maa_offline_partial'
                receipt['status']='tail_started'
                returned=run(tail,prefix)
            receipt['tail_completed']=sorted(tail.completed)
            if (returned is not True or not tail.finished or not remaining<=tail.completed or
                    tail.ambiguous or tail.core.lost or tail.gui.lost):
                receipt['status']='tail_needs_review'
                return 'maa_offline_partial'
            if shift:
                try:
                    shift.finish(tail)
                except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
                    receipt.update(status='shift_readback_pending',detail=str(exc))
                    return 'maa_offline_partial'
            complete=signals.requested <= (signals.completed|tail.completed)
            receipt.update(status='recovered' if complete else 'remaining_reconciled_partial',
                           remaining=sorted(signals.requested-signals.completed-tail.completed))
            return True if complete else 'maa_offline_partial'
        return run(signals,'')
    with patch.object(app,'run_maa_daily_tasks',start),patch.object(app,'wait_maa_complete',wait), \
         patch.object(app,'_taskchain_status',lambda text,chain:chain_status(status,text,chain)):
        yield
