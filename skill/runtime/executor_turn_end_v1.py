"""A run-scoped observer of native Codex turn-end metadata; never sends messages or game inputs."""
import json,os,re,sqlite3,subprocess,sys,time
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from uuid import UUID,uuid4
from ark_host.cooperation_v1 import atomic_json,read_message
from executor_result_notice_v1 import (CLEANUP_ISSUES,blocking_reasons,folder,confirm,show,instruction as instruction_pending,
                                       verified_store_closeout,verified_cleanup_only)

def _native_events(stream,stop):
    # Skip oversized tool/image records without loading them. Keep incomplete lines for the next read.
    while stream.tell()<stop:
        start=stream.tell();line=stream.readline(min(262144,stop-start))
        small=True
        while not line.endswith(b'\n') and stream.tell()<stop:
            small=False;line=stream.readline(min(262144,stop-stream.tell()))
        if not line.endswith(b'\n'):stream.seek(start);return
        if not small or b'"event_msg"' not in line[:180]:continue
        try:r=json.loads(line)
        except ValueError:continue
        if r.get('type')=='event_msg':
            p=r.get('payload') or {}
            if p.get('type') in ('task_started','task_complete','turn_aborted'):
                yield p


def events(stream,stop):
    for payload in _native_events(stream,stop):
        yield payload.get('type'),payload.get('turn_id')

def current(root,previous=None):
    contract=root/'.project-reasoning/AUTOMATION_HANDOFF.json'
    record=read_message(contract)
    thread=(record.get('current_daily_continuation') or {}).get('execution_thread_id')
    if (not thread and (not contract.exists() or record.get('origin')=='local_user_configuration')
            and read_message(root/'SOURCE_MANIFEST.json').get('kind')=='source-integrity-only'):
        thread=os.environ.get('CODEX_THREAD_ID')  # optional native end signal for this chat only
    if not thread and previous:thread=previous.get('thread')
    if not thread:return None
    if thread!=os.environ.get('CODEX_THREAD_ID'):return None
    UUID(thread)
    home=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').resolve()
    from contextlib import closing
    with closing(sqlite3.connect((home/'state_5.sqlite').as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        row=db.execute('select rollout_path from threads where id=?',(thread,)).fetchone()
    if not row:return None
    path=Path(row[0]).resolve()
    if path.suffix!='.jsonl' or not path.name.endswith(thread+'.jsonl'):return None
    with path.open('rb') as f:
        stat=os.fstat(f.fileno());end=stat.st_size
        # A long live turn may save more than 16 MB after task_started. On
        # the same original file and inode use its prior known record boundary.
        if (previous and previous.get('thread')==thread and previous.get('path')==str(path)
                and previous.get('inode')==stat.st_ino and 0<=previous.get('offset',-1)<=end):
            f.seek(previous['offset'])
        else:
            f.seek(max(0,end-16*1024*1024))
            if f.tell():f.readline(262144)
        turn=None
        for what,tid in events(f,end):
            if what=='task_started':turn=tid
            elif tid==turn:turn=None
        if turn:return dict(thread=thread,turn=str(UUID(turn)),path=str(path),offset=f.tell(),inode=stat.st_ino)

@contextmanager
def _lease(path):
    """OS closes the lock if the worker dies; unlike a stored PID it cannot go stale."""
    with path.open('a+b') as f:
        if os.name=='nt':
            import msvcrt
            f.seek(0)
            try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:yield False;return
        else:
            import fcntl
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:yield False;return
        yield True

def _ready(d,turn):
    row=read_message(d/'observer_ready.json')
    launch=read_message(d/'observer_launch.json')
    if row.get('turn')!=turn or not row.get('attempt') or row['attempt']!=launch.get('attempt'):return False
    with _lease(d/'watch.lock') as free:return not free

def desktop_session():
    if os.name!='nt':return None
    import ctypes
    value=ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(),ctypes.byref(value)):raise OSError('observer session unavailable')
    return value.value

def _launch(root,args):
    # Windows: create through the local process service in the same desktop session,
    # independent of the short-lived game command. No scheduled task or visible console.
    if os.name!='nt':
        return subprocess.Popen(args,cwd=root,start_new_session=True,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).pid
    script="""$ErrorActionPreference='Stop'
$s=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
$r=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$env:ARK_OBSERVER_LINE;CurrentDirectory=$env:ARK_OBSERVER_DIR;ProcessStartupInformation=$s}
if($r.ReturnValue -ne 0){throw "observer launch: $($r.ReturnValue)"}; $r.ProcessId"""
    ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    p=subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',script],cwd=root,timeout=12,
        env=dict(os.environ,ARK_OBSERVER_DIR=str(root),ARK_OBSERVER_LINE=subprocess.list2cmdline(args)),
        capture_output=True,text=True,errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode:raise OSError((p.stderr.strip() or 'observer launch failed')[:450])
    return int(p.stdout.strip())

def _recipient(root,thread):
    """A standalone installation has no developer chat; keep the original local binding."""
    record=read_message(root/'.project-reasoning/AUTOMATION_HANDOFF.json')
    selected=(record.get('current_daily_continuation') or {}).get('execution_thread_id')
    return bool(thread and (selected==thread or (not selected and
            (not record or record.get('origin')=='local_user_configuration') and
            read_message(root/'SOURCE_MANIFEST.json').get('kind')=='source-integrity-only')))


def _reusable(root,run,saved,end):
    """Re-open the original cursor, never the caller's turn or a past game day."""
    if (not saved or end.get('turn')!=saved.get('turn')
            or end.get('event') not in ('task_complete','task_failed')
            or not run.startswith(datetime.now().strftime('daily-%Y%m%d-'))
            or not instruction_pending(root,run)):return False
    if (not _recipient(root,saved.get('thread'))
            or saved.get('session_id')!=desktop_session()):return False
    home=Path(os.environ.get('CODEX_HOME') or Path.home()/'.codex').resolve()
    from contextlib import closing
    with closing(sqlite3.connect((home/'state_5.sqlite').as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        row=db.execute('select rollout_path from threads where id=?',(saved['thread'],)).fetchone()
    if not row:return False
    p=Path(row[0]).resolve()
    return (p==Path(saved['path']) and p.name.endswith(saved['thread']+'.jsonl')
            and p.stat().st_ino==saved['inode'] and 0<=saved['offset']<=p.stat().st_size)


def arm(root,run,*,existing=False,continuation=None):
    d=folder(root,run)
    try:
        previous=None
        if continuation is not None:
            previous=read_message(d/'turn.json')
            ended=read_message(d/'observed_end.json')
            if ((d/'claimed.json').exists() or ended.get('event')!='task_complete' or
                    not previous.get('turn') or ended.get('turn')!=previous['turn']):return False
            continuation=Path(continuation).resolve(strict=True)
            continuation.relative_to((root/'outputs').resolve())
            if continuation.name!='receipt.json':return False
            linked=any(r.get('task')=='activity.finite_store' and (r.get('inputs') or {}).get('closed_source')
                       for r in read_message(continuation).get('requested_steps',[]))
            # Each segment needs its own turn; the final claim is shared by the day.
            d=d/('store_remainder' if linked else 'remainder')
            if linked:
                import hashlib
                segment=hashlib.sha256(str(continuation).encode()).hexdigest()[:16]
                d=d/segment
        saved=read_message(d/'turn.json')
        if existing and not saved:return False
        if (folder(root,run)/'claimed.json').exists():return False
        if saved and _ready(d,saved['turn']):return True
        end=read_message(d/'observed_end.json')
        if end:
            if previous or not existing or not _reusable(root,run,saved,end):return False
            binding=saved
        else:
            binding=current(root,previous) if previous else current(root)
        if previous:
            if not binding or binding['thread']!=previous['thread'] or binding['turn']==previous['turn']:return False
            binding.update(continuation=str(continuation),source_turn=previous['turn'])
        if not binding or (saved and any(saved.get(k)!=binding.get(k) for k in ('thread','turn','path','inode'))):return False
        d.mkdir(parents=True,exist_ok=True)
        with _lease(d/'arm.lock') as acquired:
            if not acquired:return _ready(d,binding['turn'])
            if _ready(d,binding['turn']):return True
            if not saved:atomic_json(d/'turn.json',dict(binding,session_id=desktop_session()))
            atomic_json(d/'observer_launch.json',dict(turn=binding['turn'],attempt=uuid4().hex))
            pid=_launch(root,[sys.executable,'-B',str(Path(__file__).resolve()),
                        ('--observe-store' if linked else '--observe-remainder') if previous else '--observe',run,
                        *([segment] if previous and linked else [])])
            atomic_json(d/'observer.json',dict(turn=binding['turn'],pid=pid,status='created'))
            for _ in range(40):
                if _ready(d,binding['turn']):return True
                time.sleep(.1)
            raise RuntimeError('observer created without ready acknowledgement')
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError,sqlite3.Error) as e:
        if d.is_dir():atomic_json(d/'observer_start_error.json',dict(error=str(e),at=datetime.now().astimezone().isoformat()))
        return False

def blocking_page_attention(outs,run,report):
    row=(report.get('run_summary') or {}).get('page_attention') or {}
    if not row.get('needs_attention'):
        return False
    ref=row.get('path')
    if not isinstance(ref,str) or not ref:
        return True
    # Only a same-run event explicitly classified nonblocking may be ignored.
    source=outs/'event_page_attention'/Path(ref).name
    event=read_message(source)
    return not (event.get('run_id')==run and event.get('blocks_daily') is False
                and event.get('affected_scope')=='activity_signin')


def daily_outcome(root, run, manifest):
    """One business decision for the local report, receiver and AI. No UI or game commands."""
    from event_store_review_v1 import daily_store_feedback
    r=read_message(folder(root,run)/'pending.json').get('report') or {}
    m=manifest
    if m.get('run_id')!=run:raise ValueError('本轮回执身份不符')
    shop=daily_store_feedback(root/'outputs',run,reports=(m,r)) or {}
    accounted=shop.get('status') in ('purchase_verified','no_debit_verified')
    clean=m.get('cleanup_verified') is True
    ready=bool(m.get('finished_at') and m.get('status')!='running' and not m.get('error')
               and not m.get('remaining') and not m.get('unfinished_steps')
               and not r.get('decision_requests') and not r.get('has_error')
               and not m.get('decision_requests') and not (shop and not accounted)
               and not blocking_page_attention(root/'outputs',run,r))
    done=ready and m.get('business_complete') is True and not r.get('domain_issues')
    supplemental=verified_cleanup_only(root,m,r,shop) if ready and not clean else None
    if supplemental and settled(root,run):
        clean=done=True
    if ready and not done and (accounted or any('理智' in str(i) for i in m.get('report_domain_issues') or ())):
        done=settled(root,run)
        if done and not clean:clean=bool(verified_store_closeout(root,m,shop))
    action=('check_owner' if not m.get('finished_at') else
            'reconcile_only' if shop.get('action')=='readback_only' else
            'verify_cleanup' if not clean else 'closed' if done else 'resume_remaining')
    outcome=dict(status=action,business_complete=bool(done),cleanup_verified=clean,store=shop.get('status'))
    if supplemental and clean and done:outcome['cleanup_followup']=str(supplemental)
    if done and not m.get('business_complete'):
        from daily_farm_closeout_v1 import followup
        joined=followup(root,run)
        if joined:outcome['verified_supplement']=joined
    return outcome,shop


def settled(root,run):
    outs=root/'outputs';r=read_message(folder(root,run)/'pending.json').get('report') or {}
    m=read_message(outs/'run_manifests'/(run+'.json'))
    if blocking_reasons(root,run,busy=lambda:False):return False
    if r.get('decision_requests') or r.get('has_error') or m.get('remaining') or m.get('unfinished_steps'):return False
    if blocking_page_attention(outs,run,r):return False
    if m.get('error') or m.get('decision_requests'):return False
    if m.get('business_complete') is True and r.get('workflow_completed') is True and not r.get('domain_issues'):return True
    # The original segment is immutable. Resolve only the explicitly evidenced
    # shop and cleanup gaps, not any other missing work.
    from event_store_review_v1 import daily_store_feedback
    paid=daily_store_feedback(outs,run,reports=(m,r)) or {}
    issues=set(r.get('domain_issues') or [])
    if verified_cleanup_only(root,m,r,paid):return True
    if any('理智' in i for i in issues):
        from daily_farm_closeout_v1 import followup
        if not followup(root,run):return False
        issues={i for i in issues if i not in m.get('report_domain_issues',[])}
        if not issues:return True
    if paid.get('status') not in ('purchase_verified','no_debit_verified'):return False
    later_closeout=verified_store_closeout(root,m,paid)
    if later_closeout:
        issues-=CLEANUP_ISSUES
    if issues!={'当期小游戏／有限库存商店尚待核实；不重打日常关卡'}:return False
    proof=Path(paid['evidence']);step=proof.parent;plan=read_message(step.parent/'plan.json')
    if paid.get('status')!='no_debit_verified' and (plan.get('status')!='effect_verified' or not all(x.get('status') in ('effect_verified','verified_skip') for x in plan.get('results',[]))):return False
    action=read_message(step/'action.json')
    if action.get('kind')=='infinite_material':
        # Scripted store orders have no MAA GUI chain. Use the same-run,
        # hash-verified quotes and shelves, not the later bookkeeping time.
        try:
            from event_infinite_store_v1 import payment
            items=paid['items']
            start=datetime.fromisoformat(m['started_at']).timestamp()
            end=datetime.fromisoformat(m['finished_at']).timestamp()
            from event_shop_settlement_v1 import store_index
            index=store_index(step,plan)
            direct=payment(step.parent/'plan.json',index) if index is not None else None
            return (m.get('cleanup_verified') is True and step.parent.name in (run,run+'-exchange')
                    and paid['status']=='purchase_verified' and direct
                    and all(direct.get(k)==paid.get(k) for k in ('run_id','items','evidence'))
                    and not action.get('pending') and action.get('orders')==items
                    and action.get('after')==items[-1]['shelf']
                    and all(start<=Path(item[k]).stat().st_mtime<=end
                            for item in items for k in ('quote','shelf')))
        except (KeyError,ValueError,OSError,TypeError,IndexError):
            return False
    if (action.get('submitted') is not True or action.get('native_return')!='completed'
            or not action.get('native_started') or not action.get('before') or not action.get('after')):return False
    # Bookkeeping may be written later. Date the actual GUI action, not the reconciliation note.
    cutoff=datetime.fromisoformat(m['finished_at']).timestamp()
    return (m.get('cleanup_verified') is True and (step/'action.json').stat().st_mtime<=cutoff) or bool(later_closeout)

def finish(root,run,kind,turn,b,*,deliver=show,busy=None):
    if kind!='task_complete' or turn!=b['turn'] or not settled(root,run):return 'not_ready'
    return confirm(root,run,deliver,settled_all=True,**({'busy':busy} if busy else {}))

def _same_run_answer(root,run,b,payload):
    """Only trust a successful final result from the original local executor."""
    from urllib.parse import unquote
    if payload.get('error') or not payload.get('turn_id') or payload['turn_id']==b['turn']:return False
    try:
        if not _recipient(root,b['thread']):return False
        if not Path(b['path']).name.endswith(b['thread']+'.jsonl'):return False
    except (ValueError,KeyError,OSError,TypeError):return False
    answer=payload.get('last_agent_message')
    if not isinstance(answer,str):return False
    # An unrelated turn, an old run name or a tool log by itself is not a receipt.
    normalized=unquote(answer).replace('\\','/')
    return bool(re.search(r'(?<![\w-])'+re.escape(run)+r'(?![\w-])',normalized))


def _receipt_change(root,run):
    """Cheap wake-up key only. Actual authorization still comes from settled()."""
    outs=Path(root)/'outputs'
    area=outs/'daily_event_extras'/run
    paths=[folder(root,run)/'pending.json',folder(root,run).parent/'cleanup_followup.json',
           outs/'run_manifests'/(run+'.json'),
           area/'plan.json',area/'supervised_continuation.json']
    paths.extend(area.glob('step-*/payment_resolution.json'))
    def sig(p):
        try:s=p.stat();return (s.st_mtime_ns,s.st_size)
        except OSError:return None
    return tuple(sig(p) for p in paths)


def watch(root,run,*,deliver=show,busy=None,on_ready=None,remainder=False,segment=None):
    d=folder(root,run)
    if remainder:d=d/('store_remainder' if remainder=='store' else 'remainder')
    if segment:d=d/segment
    b=read_message(d/'turn.json');p=Path(b['path']);offset=b['offset']
    from executor_result_notice_v1 import owner_active
    original=folder(root,run)
    until=time.monotonic()+6*3600
    failed=ended=False
    resumed=None
    active=None
    stamp=None
    next_check=0
    is_busy=busy or owner_active
    while time.monotonic()<until:
        if (original/'claimed.json').exists():return 'already_claimed'
        with p.open('rb') as f:
            stat=os.fstat(f.fileno())
            if stat.st_ino!=b['inode'] or stat.st_size<offset:return 'source_changed'
            f.seek(offset)
            if on_ready:on_ready();on_ready=None
            for payload in _native_events(f,stat.st_size):
                kind,turn=payload['type'],payload.get('turn_id')
                if kind=='task_started':
                    if not ended and turn!=b['turn']:return 'turn_changed'
                    active=turn
                    continue
                if turn==b['turn'] and not ended:
                    failed=bool(payload.get('error'))
                    ended=True
                    active=None
                    end=dict(turn=turn,event='task_failed' if failed else kind,at=datetime.now().astimezone().isoformat())
                    if not (d/'observed_end.json').exists():
                        atomic_json(d/'observed_end.json',end)
                    if kind=='turn_aborted' or (remainder and failed):return 'not_ready'
                    if remainder:
                        from receiver_store_followup_v1 import finish_notice
                        return finish_notice(root,run,b,kind,turn,deliver,busy)
                    continue
                if ended and turn and turn==active:
                    active=None
                    if failed and kind=='task_complete' and _same_run_answer(root,run,b,payload):
                        resumed=turn
                        stamp=None
                        atomic_json(d/'recovered_turn.json',dict(run_id=run,thread=b['thread'],
                            original_turn=b['turn'],source_turn=turn,event=kind,
                            completed_at=payload.get('completed_at'),original_failed=True))
            offset=f.tell()
        if ended and (not failed or resumed) and not active:
            # A later accounting receipt can arrive after the recovery turn.
            # Keep the existing bounded observer, not another conversation or timer.
            changed=_receipt_change(root,run)
            if stamp!=changed or time.monotonic()>=next_check:
                stamp=changed
                next_check=time.monotonic()+30
                if not is_busy() and settled(root,run):
                    if p.stat().st_size!=offset: # records may have arrived while checking
                        stamp=None
                    else:
                        return finish(root,run,'task_complete',b['turn'],b,deliver=deliver,busy=is_busy)
        time.sleep(3)
    if failed and not resumed:return 'waiting_for_same_run_recovery'
    return 'turn_complete_but_work_or_cleanup_unsettled' if ended else 'expired'

def worker(root,run,*,deliver=show,busy=None,remainder=False,segment=None):
    d=folder(root,run)
    if remainder:d=d/('store_remainder' if remainder=='store' else 'remainder')
    if segment:d=d/segment
    with _lease(d/'watch.lock') as acquired:
        if not acquired:return 'already_observing'
        def ready():
            session=desktop_session()
            if os.name=='nt' and (session==0 or session!=read_message(d/'turn.json').get('session_id',session)):
                raise RuntimeError('not in executor desktop session')
            atomic_json(d/'observer_ready.json',dict(turn=read_message(d/'turn.json')['turn'],pid=os.getpid(),
                attempt=read_message(d/'observer_launch.json').get('attempt'),
                session_id=session,at=datetime.now().astimezone().isoformat()))
        try:status=watch(root,run,deliver=deliver,busy=busy,on_ready=ready,remainder=remainder,segment=segment)
        except Exception as e:status='not_shown: '+str(e)
        if status=='already_claimed':return status
        result={'run_id':run,'status':status}
        recovered=read_message(d/'recovered_turn.json')
        if recovered.get('run_id')==run:
            result.update(source_turn=recovered['source_turn'],original_turn=recovered['original_turn'])
        atomic_json(d/'turn_end_result.json',result)
        return status

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1] in ('--observe','--observe-remainder','--observe-store'):
    # The launcher sets cwd to the owning run root. A packaged / imported script
    # can live elsewhere; never look in the source tree for another run's files.
    worker(Path.cwd().resolve(),sys.argv[2],remainder='store' if sys.argv[1]=='--observe-store' else sys.argv[1]=='--observe-remainder')
elif __name__=='__main__' and len(sys.argv)==4 and sys.argv[1]=='--observe-store':
    if len(sys.argv[3])!=16 or not all(c in '0123456789abcdef' for c in sys.argv[3]):raise ValueError('invalid segment')
    worker(Path.cwd().resolve(),sys.argv[2],remainder='store',segment=sys.argv[3])
