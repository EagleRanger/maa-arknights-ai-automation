"""A run-scoped observer of native Codex turn-end metadata; never sends messages or game inputs."""
import json,os,sqlite3,subprocess,sys,time
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime
from uuid import UUID,uuid4
from ark_host.cooperation_v1 import atomic_json,read_message
from executor_result_notice_v1 import folder,confirm,show

def events(stream,stop):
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
                yield p.get('type'),p.get('turn_id')

def current(root,previous_thread=None):
    contract=root/'.project-reasoning/AUTOMATION_HANDOFF.json'
    record=read_message(contract)
    thread=(record.get('current_daily_continuation') or {}).get('execution_thread_id')
    if (not thread and (not contract.exists() or record.get('origin')=='local_user_configuration')
            and read_message(root/'SOURCE_MANIFEST.json').get('kind')=='source-integrity-only'):
        thread=os.environ.get('CODEX_THREAD_ID')  # optional native end signal for this chat only
    if not thread:thread=previous_thread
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
        stat=os.fstat(f.fileno());end=stat.st_size;f.seek(max(0,end-16*1024*1024))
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
        if (d/'claimed.json').exists() or (d/'observed_end.json').is_file():return False
        if saved and _ready(d,saved['turn']):return True
        binding=current(root,previous['thread']) if previous else current(root)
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

def settled(root,run):
    outs=root/'outputs';r=read_message(folder(root,run)/'pending.json').get('report') or {}
    m=read_message(outs/'run_manifests'/(run+'.json'))
    if not m.get('finished_at') or not m.get('cleanup_verified') or m.get('run_id')!=run:return False
    if r.get('decision_requests') or r.get('has_error') or m.get('remaining') or m.get('unfinished_steps'):return False
    if (m.get('business_complete') is True and r.get('workflow_completed') is True and not r.get('domain_issues')
            and not ((r.get('run_summary') or {}).get('page_attention') or {}).get('needs_attention')):return True
    # The original segment is immutable. Resolve only its specific shop issue, not other missing work.
    if set(r.get('domain_issues') or [])!={'当期小游戏／有限库存商店尚待核实；不重打日常关卡'}:return False
    from event_store_review_v1 import store_feedback
    paid=store_feedback(outs,run) or {}
    if paid.get('status')!='purchase_verified':return False
    proof=Path(paid['evidence']);step=proof.parent;plan=read_message(step.parent/'plan.json')
    if plan.get('status')!='effect_verified' or not all(x.get('status') in ('effect_verified','verified_skip') for x in plan.get('results',[])):return False
    action=read_message(step/'action.json')
    if (action.get('submitted') is not True or action.get('native_return')!='completed'
            or not action.get('native_started') or not action.get('before') or not action.get('after')):return False
    # Bookkeeping may be written later. Date the actual GUI action, not the reconciliation note.
    cutoff=datetime.fromisoformat(m['finished_at']).timestamp()
    if (step/'action.json').stat().st_mtime<=cutoff:return True
    # A later shop session needs its own cleanup, not the earlier full host's.
    info=read_message(proof).get('verified_effect') or {}
    for ref in info.get('additional_evidence',[]):
        img=(root/ref).resolve()
        if not img.is_relative_to((outs/'reviews').resolve()) or not img.is_file():continue
        closed=read_message(img.parent/'receipt.json');clean=closed.get('cleanup') or {}
        if closed.get('controller_released') is not True or clean.get('verified') is not True or clean.get('remaining')!=[]:continue
        if any(c.get('op')=='event-store' and (c.get('result') or {}).get('before')==read_message(step/'action.json').get('before')
               and (c.get('result') or {}).get('before') and (root/c['args'][0]).resolve()==(step.parent/'plan.json').resolve()
               for c in closed.get('commands',[]) if c.get('args')):return True
    return False

def finish(root,run,kind,turn,b,*,deliver=show,busy=None):
    if kind!='task_complete' or turn!=b['turn'] or not settled(root,run):return 'not_ready'
    return confirm(root,run,deliver,settled_all=True,**({'busy':busy} if busy else {}))

def watch(root,run,*,deliver=show,busy=None,on_ready=None,remainder=False,segment=None):
    d=folder(root,run)
    if remainder:d=d/('store_remainder' if remainder=='store' else 'remainder')
    if segment:d=d/segment
    b=read_message(d/'turn.json');p=Path(b['path']);offset=b['offset']
    until=time.monotonic()+6*3600
    while time.monotonic()<until:
        with p.open('rb') as f:
            stat=os.fstat(f.fileno())
            if stat.st_ino!=b['inode'] or stat.st_size<offset:return 'source_changed'
            f.seek(offset)
            if on_ready:on_ready();on_ready=None
            for kind,turn in events(f,stat.st_size):
                if kind=='task_started' and turn!=b['turn']:return 'turn_changed'
                if turn==b['turn'] and kind in ('task_complete','turn_aborted'):
                    atomic_json(d/'observed_end.json',dict(turn=turn,event=kind,at=datetime.now().astimezone().isoformat()))
                    if remainder:
                        from receiver_store_followup_v1 import finish_notice
                        return finish_notice(root,run,b,kind,turn,deliver,busy)
                    if kind=='task_complete':
                        from executor_result_notice_v1 import owner_active
                        is_busy=busy or owner_active
                        for _ in range(15):
                            if (d/'claimed.json').exists():return 'already_claimed'
                            if settled(root,run) and not is_busy():break
                            if any(k=='task_started' and other!=turn for k,other in events(f,os.fstat(f.fileno()).st_size)):
                                return 'turn_changed'
                            time.sleep(1)
                        else:return 'turn_complete_but_work_or_cleanup_unsettled'
                    return finish(root,run,kind,turn,b,deliver=deliver,busy=busy)
            offset=f.tell()
        time.sleep(3)
    return 'expired'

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
        atomic_json(d/'turn_end_result.json',{'run_id':run,'status':status})
        return status

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1] in ('--observe','--observe-remainder','--observe-store'):
    # The launcher sets cwd to the owning run root. A packaged / imported script
    # can live elsewhere; never look in the source tree for another run's files.
    worker(Path.cwd().resolve(),sys.argv[2],remainder='store' if sys.argv[1]=='--observe-store' else sys.argv[1]=='--observe-remainder')
elif __name__=='__main__' and len(sys.argv)==4 and sys.argv[1]=='--observe-store':
    if len(sys.argv[3])!=16 or not all(c in '0123456789abcdef' for c in sys.argv[3]):raise ValueError('invalid segment')
    worker(Path.cwd().resolve(),sys.argv[2],remainder='store',segment=sys.argv[3])
