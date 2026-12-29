"""One queue is not one victory. Keep financial/attempt facts separate from clears."""
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from tempfile import TemporaryDirectory
import json
from pathlib import Path
import re
from unittest.mock import patch

from ark_modules.run_accounting import CALLBACK, account_events


def replay_complete(row):
    if not isinstance(row, dict) or row.get('status') != 'completed':
        return False
    # Existing clean ledgers remain usable. Failed earlier attempts followed by
    # a distinct confirmed clear are not a reason to repeat a stage.
    return (type(row.get('actual_runs')) is int and row['actual_runs'] > 0
            and row.get('victory_verified', True) is True
            and row.get('battle_result') not in ('failed','defeat','unknown','leaked')
            and row.get('stars', 3) == 3 and not row.get('sanity_refund'))


def read_frame(app, path, stage):
    """MAA saves its own settlement image at 720p. Reuse our 1080p slot reader."""
    from PIL import Image
    with Image.open(path) as pic:
        if pic.width*9 != pic.height*16:
            return None
        frame = pic.resize((1920,1080))
        w, h = pic.size
    rows = app.ocr(str(path))
    clean = [(re.sub(r'\s+', '', str(t)).upper(), x/w, y/h) for t,x,y in rows]
    headers = [t.removeprefix('OPERATION') for t,x,y in clean if x < .42 and y < .17]
    if (headers.count(stage) != 1 or not any(t in ('行动结束','MISSIONRESULTS')
            and x < .45 and .18 < y < .42 for t,x,y in clean)):
        return None
    with TemporaryDirectory() as tmp:
        normalized=Path(tmp)/'settlement.png'
        frame.save(normalized)
        status=app._victory_three_star_status(str(normalized))
    if len(status.get('ratios',[])) != 3:
        return None
    if any('理智返还' in t for t,x,y in clean if x < .5 and y > .6):
        return False
    return status['perfect']


def raw_verdict(app, at, stage):
    folder = Path(app.MAA_LOG).parent/'drops'
    ts = datetime.fromisoformat(at)
    matches = []
    for n in range(-4, 2):
        prefix = (ts + timedelta(seconds=n)).strftime('%Y.%m.%d-%H.%M.%S.')
        for path in folder.glob(prefix+'???_raw.png'):
            try:
                stamp = datetime.strptime(path.name,'%Y.%m.%d-%H.%M.%S.%f_raw.png')
            except ValueError:
                continue
            if -.5 <= (ts-stamp).total_seconds() <= 4:
                matches.append(path)
    if len(matches) != 1:
        return None, None
    return read_frame(app,matches[0],stage),str(matches[0])


def callbacks(log):
    seen = set()
    for line in log.splitlines():
        if 'append_callback |' not in line or '"Fight"' not in line or line in seen:
            continue
        seen.add(line)
        match = CALLBACK.match(line)
        if not match:
            continue
        at,pid,kind,body = match.groups()
        data = json.loads(body)
        if data.get('taskchain') == 'Fight' and (kind.startswith('TaskChain') or
                data.get('what') in ('FightTimes','StageDrops')):
            yield dict(at=at,pid=pid,kind=kind,payload=data,evidence={})

def verdict(app, stage, log, evidence, limit):
    """Only the bounded log returned for the just submitted Fight is admissible."""
    events = list(callbacks(log))
    def result(status,reason,**more):
        return dict(stage=stage,status=status,reason=reason,**more)
    drops = [e for e in events if e['payload'].get('what')=='StageDrops']
    if not drops and not evidence and 'StageDrops' not in log:
        return result('no_runs','no_settlement')
    if (not evidence or not drops or not events or events[0]['kind']!='TaskChainStart'
            or events[-1]['kind']!='TaskChainCompleted' or
            sum(e['kind'].startswith('TaskChain') for e in events)!=2):
        return result('unknown','incomplete_or_multiple_chains')
    head = events[0]['payload']
    if not head.get('taskid') or not head.get('uuid'):
        return result('unknown','missing_identity')
    facts,issues = account_events(events, 'current')
    count = sum(f['runs'] for f in facts)
    # Certain MAA versions report one UI action for a native multi-proxy.
    single = (len(facts)==1 and evidence['runs']==1 and 1<count<=limit and
              facts[0]['stage']==stage and facts[0]['finished_before']==0)
    if any(f['sanity_refund'] for f in facts):
        return result('not_cleared','sanity_refunded')
    if (not 0<count<=limit or (issues and not (single and
            issues==['settlements_do_not_match_finished_counter'])) or
            (count!=evidence['runs'] and not single) or len(facts)!=len(drops)
            or any(f['category']!='fight' for f in facts)):
        return result('unknown','unreconciled_batch',issues=issues)
    paths=[]
    for event in drops:
        d=event['payload']['details']
        code=d['stage']['stageCode']
        if code not in (stage,'_INVALID_'):
            return result('unknown','wrong_stage')
        if d.get('stars') == 0:
            return result('not_cleared','zero_stars')
        if code=='_INVALID_' or d.get('stars') is None:
            if len(facts)!=1 or count!=1:
                return result('unknown','unidentified_batch')
            ok,path=raw_verdict(app,event['at'],stage)
            if ok is not True:
                return result('unknown' if ok is None else 'not_cleared','raw_result',frame=path)
            paths.append(path)
        if d.get('stars',3)!=3:
            return result('not_cleared','not_three_stars')
    return result('verified','settlement',runs=count,taskid=head['taskid'],frames=paths)


def copilot_mode(app, select):
    """Only called from the Copilot entry. Fight farming must retain its proxy."""
    def mode(display_name,mode,detail_items,detail_text,detail_path=None):
        if mode!='normal' or not detail_path or not app._event_proxy_command_selected(detail_path):
            return select(display_name,mode,detail_items,detail_text,detail_path=detail_path)
        from scan_retry_v1 import norm
        def points(rows):
            return [(x,y) for t,x,y in rows if 1550<=x<=1900 and 840<=y<=930
                    and norm(t) in ('代理指挥','代理指挥+')]
        candidates=points(detail_items)
        if (len(candidates)!=1 or not app._event_stage_detail_confirmed(detail_text,display_name,detail_items)
                or app._maa_task_queue_running() is not False):
            return 'navigation_unverified'
        app.tap(*candidates[0])
        app.wait(1)
        after=app.shot('event_copilot_proxy_off_'+display_name)
        rows=app.ocr(after) if after else []
        text=' '.join(str(t) for t,_,_ in rows)
        if (len(points(rows))!=1 or not app._event_stage_detail_confirmed(text,display_name,rows)
                or app._event_proxy_command_selected(after)):
            return 'navigation_unverified'
        app.log(f'[活动作业] {display_name} 已取消游戏代理，按作业进入编队')
        return select(display_name,mode,rows,text,detail_path=after)
    return mode


def replay_period(data,event):
    """Scope the existing ledger to this opening. Only the original writer persists it."""
    name,start=event.get('name'),event.get('start')
    if not name or not start:return data
    events=data.get('events') or {}
    row=events.get(name) or {}
    prior=row.get('task_replay') or {}
    if prior.get('event_start')==start:return data
    current=dict(event_start=start,stages={})
    updated=dict(row,task_replay=current)
    if prior:
        history=list(row.get('task_replay_history') or [])
        history.append(prior)
        updated['task_replay_history']=history
    return dict(data,events={**events,name:updated})


@contextmanager
def boundary(app):
    """Observe only named proxy queues. Weekly annihilation has separate accounting."""
    if getattr(app,'_outcome_active',None) is True:
        yield
        return
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'_outcome_active',True,create=True))
        def hook(name,fn):
            stack.enter_context(patch.object(app,name,fn))

        if all(callable(getattr(app,k,None)) for k in ('_configure_fight','wait_maa_complete',
                'run_maa_daily_tasks','_get_current_maa_run_log','_parse_fight_times_evidence')):
            configure,submit,wait=app._configure_fight,app.run_maa_daily_tasks,app.wait_maa_complete
            pending=active=None
            def named(cfg,stage_code,times,*args,**kw):
                nonlocal pending
                value=configure(cfg,stage_code,times,*args,**kw)
                pending=(stage_code,times)
                return value
            def start(enabled_tasks=None):
                nonlocal pending,active
                request,pending,active=pending,None,None
                result=submit(enabled_tasks=enabled_tasks)
                if result and request and set(enabled_tasks or ())=={'Fight'}:
                    active=request
                return result
            def checked(*args,**kw):
                nonlocal active
                request,active=active,None
                if not request or request[0].startswith('SSReopen-'):
                    return wait(*args,**kw)
                stage,limit=request
                try:
                    value=wait(*args,**kw)
                except Exception:
                    app._RUN_SUMMARY.setdefault('proxy_outcomes',[]).append(
                        dict(status='unknown',stage=stage,reason='wait_error'))
                    raise
                if value is not True:
                    app._RUN_SUMMARY.setdefault('proxy_outcomes',[]).append(
                        dict(status='unknown',stage=stage,reason='wait_not_confirmed'))
                    return value
                try:
                    log=app._get_current_maa_run_log() or ''
                    proof=verdict(app,stage,log,app._parse_fight_times_evidence(log),limit)
                except Exception as exc:
                    proof=dict(status='unknown',stage=stage,reason='unreadable_result',error=str(exc))
                app._RUN_SUMMARY.setdefault('proxy_outcomes',[]).append(proof)
                if proof['status'] in ('verified','no_runs'):
                    return value
                app.log(f"[作战核验] {stage} {proof['status']}: {proof['reason']}，不计通关、不重投")
                raise RuntimeError(f"{stage}: {proof['reason']}，本场不计通关")
            hook('_configure_fight',named)
            hook('run_maa_daily_tasks',start)
            hook('wait_maa_complete',checked)
        if all(callable(getattr(app,name,None)) for name in (
                'mode_event_rerun_tasks','_update_event_task_replay','_load_event_progress')):
            load=app._load_event_progress
            def for_period(fn):
                def scoped(event,*a,**kw):
                    with patch.object(app,'_load_event_progress',lambda:replay_period(load(),event)):
                        return fn(event,*a,**kw)
                return scoped
            worker=for_period(app.mode_event_rerun_tasks)
            # The mission-board repair path can also write a challenge directly.
            save=for_period(app._update_event_task_replay)
            def write(event,stage,status,detail=''):
                if event.get('start'):
                    summary=app._RUN_SUMMARY.setdefault('event',{})
                    view=summary.get('task_replay') or {}
                    if view.get('event_start')!=event['start']:
                        summary['task_replay']=dict(event_start=event['start'],stages={})
                return save(event,stage,status,detail)
            hook('_update_event_task_replay',write)
            if callable(getattr(app,'_event_task_replay_deferred_today',None)):
                hook('_event_task_replay_deferred_today',for_period(app._event_task_replay_deferred_today))
            record=app._update_event_task_replay
            def rerun(event):
                table=((app._load_event_progress().get('events') or {}).get(
                    event['name'],{}).get('task_replay') or {})
                targets=set(event.get('replay_stages') or [])
                targets.update(s+':challenge' for s in event.get('required_challenge_replays',[]))
                if event.get('start') and table.get('event_start')==event['start']:
                    for name,row in (table.get('stages') or {}).items():
                        if name in targets and (row or {}).get('status')=='result_unknown':
                            app.log(f'[复刻] {name} 上次未核清，先核检修单，不重投')
                            return False
                offset=len(app._RUN_SUMMARY.get('proxy_outcomes',[]))
                def checkpoint(ev,name,status,detail=''):
                    nonlocal offset
                    rows=app._RUN_SUMMARY.get('proxy_outcomes',[])
                    fresh=rows[offset:]
                    offset=len(rows)
                    if status=='failed' and fresh and fresh[-1]['stage']==name:
                        outcome=fresh[-1]
                        if outcome['status'] in ('unknown','no_runs'):
                            status='result_unknown'
                        detail+='; '+outcome['reason']
                    if status=='technical_error' and 'completed_sync_blocked' in detail:
                        status='result_unknown'
                    return record(ev,name,status,detail)
                with patch.object(app,'_update_event_task_replay',checkpoint):
                    return worker(event)
            hook('mode_event_rerun_tasks',rerun)

        if callable(getattr(app,'_completed_event_task_replays',None)):
            def completed(event):
                replay=((app._load_event_progress().get('events') or {}).get(
                    event['name'],{}).get('task_replay') or {})
                if not event.get('start') or replay.get('event_start')!=event['start']:
                    return set()
                return {k for k,v in (replay.get('stages') or {}).items() if replay_complete(v)}
            hook('_completed_event_task_replays',completed)

        if callable(getattr(app,'_select_event_stage_mode',None)):
            hook('_select_event_stage_mode',copilot_mode(app,app._select_event_stage_mode))

        if callable(getattr(app,'clear_event_stage',None)) and callable(getattr(app,'verify_battle',None)):
            clear=app.clear_event_stage
            def guarded(event,stage,*args,**kwargs):
                forced=kwargs.get('force_replay',len(args)>2 and args[2])
                seen=[]
                verify=app.verify_battle
                def watch(*a,**kw):
                    value=verify(*a,**kw)
                    # "cleared" also means a map transition or unreadable stars.
                    if forced and value=='cleared':
                        value='completed_sync_blocked'
                    seen.append(value)
                    return value
                with patch.object(app,'verify_battle',watch):
                    raw=clear(event,stage,*args,**kwargs)
                if raw is True and (forced or seen) and (not seen or seen[-1] not in ('perfect','cleared')):
                    return 'completed_sync_blocked'
                return raw
            hook('clear_event_stage',guarded)
        yield
