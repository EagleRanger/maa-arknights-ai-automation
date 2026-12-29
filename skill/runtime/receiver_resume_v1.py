"""Decide from this owner's persisted business plan, never from conversation text."""
from datetime import datetime,timezone
from pathlib import Path
import re
import time

def collection_replacements(state):
    """A later verified check can settle only an earlier partial check of the same operation."""
    from ark_modules.core import batch_disposition,meets_dependency
    later={};resolved={}
    for k,v in reversed(list((state.get('results') or {}).items())):
        d=v.get('data') or {};epoch=d.get('operation_id')
        if v.get('task')!='daily.collect' or not epoch:continue
        if batch_disposition(v)=='reconcile_effect':continue
        if v.get('status')=='succeeded' and meets_dependency(v):later[epoch]=k
        elif v.get('status') in ('partial','blocked') and epoch in later:resolved[k]=later[epoch]
    return resolved


def _unsettled(result):
    from ark_modules.core import batch_disposition
    disposition=batch_disposition(result)
    return disposition=='reconcile_effect' or (
        result.get('status') in ('partial','failed') and disposition=='record_result')


def mismatched_steps(state):
    results=state.get('results') or {}
    return [row['key'] for row in state.get('requested_steps') or []
            if row['key'] in results and row.get('task') and results[row['key']].get('task')
            and results[row['key']]['task']!=row['task']]


def decision(state,*,alive=True,now=None):
    from ark_modules.core import batch_disposition,meets_dependency
    results=state.get('results') or {};plan=state.get('requested_steps') or []
    resolved=collection_replacements(state)
    mismatched=mismatched_steps(state)
    done=[k for k,v in results.items() if k not in mismatched and (meets_dependency(v) or k in resolved)]
    pending=[r for r in plan if r['key'] not in results]
    issues=[k for k,v in results.items() if k not in done]
    out=dict(run_id=state.get('run_id'),status=state.get('status'),done=done,
             pending=[r['key'] for r in pending],unresolved=issues,
             evidence='receipt.json',next=None,steps=[])
    if state.get('finished_at') or state.get('status') in ('closed','cleanup_partial'):
        return dict(out,next='terminal_no_replay')
    if not alive:return dict(out,next='owner_gone_reconcile')
    end=(state.get('context') or {}).get('deadline')
    if end and datetime.fromisoformat(end)<=(now or datetime.now(timezone.utc)):
        return dict(out,next='expired_no_replay')
    inflight=state.get('in_flight')
    if mismatched:return dict(out,next='reconcile_effect',mismatched=mismatched)
    if inflight or any(_unsettled(v) for k,v in results.items() if k not in resolved):
        return dict(out,next='reconcile_effect',in_flight=inflight)
    if any(batch_disposition(v)=='recover_current_page' and k not in state.get('navigation_recovered',[])
           for k,v in results.items() if k not in resolved):
        return dict(out,next='recover_current_page')
    if not plan:return dict(out,next='read_legacy_receipt')
    navigation=state.get('store_navigation') or {}
    if navigation and (not state.get('current_frame_seq') or navigation.get('seq')==state['current_frame_seq']):
        return dict(out,next='recover_current_page',detail=navigation.get('detail'))
    if state.get('environment_ready') is not True:return dict(out,next='recover_current_page')
    ready=[r for r in pending if all(meets_dependency(results.get(k)) for k in r.get('requires',[]))]
    if ready:return dict(out,next='continue_remaining',steps=[ready[0]])
    return dict(out,next='review_unfinished' if issues or pending else 'finish')


def supervision(state, *, alive, now=None):
    """Read-only view. It grants no input, retry, or completion permission."""
    now=now or datetime.now(timezone.utc)
    advice=decision(state,alive=alive,now=now)
    results=state.get('results') or {}
    active=state.get('in_flight')
    error=state.get('error')
    expiry=(state.get('context') or {}).get('deadline')
    terminal=bool(state.get('finished_at')) or advice['next']=='terminal_no_replay'
    expired=bool(expiry and datetime.fromisoformat(expiry)<=now)
    resolved=collection_replacements(state)
    has_unsettled=bool(advice.get('mismatched') or mismatched_steps(state)) or any(
        _unsettled(r) for k,r in results.items() if k not in resolved)
    nxt=advice['next']
    if alive and not terminal:
        if expired:nxt='expired_no_replay'
        elif has_unsettled:nxt='reconcile_effect'
        elif not error and (active or state.get('status') in ('preparing','finishing_daily')):nxt='wait'
        elif error:nxt='reconcile_effect' if active else 'recover_current_page'
    vector=state.get('execution_vector') or {}
    if nxt=='finish' and vector.get('business_complete') is False:nxt='review_unfinished'
    out=dict(run_id=state.get('run_id'),status=state.get('status'),next=nxt,image='not_needed',receipt='receipt.json')
    if state.get('maa_update') and nxt!='wait':
        out['maa_update']=state['maa_update']
    if state.get('store_navigation') and not terminal:
        out['store_navigation']=state['store_navigation']
    if active:out['in_flight']=active
    holds=[k for k,r in results.items() if (r.get('data') or {}).get('next')=='continue_independent']
    if holds:out['deferred']={'count':len(holds),'first':holds[0],'next':'fix_or_resume_only_unfinished'}
    if state.get('held_dependencies'):out['blocked_dependencies']=len(state['held_dependencies'])
    if error:out['error']=str(error)[:220]
    if results:
        key=next(reversed(results))
        result=results[key];data=result.get('data') or {}
        out['last']=dict(key=key,task=result.get('task'),status=result.get('status'),
                         detail=str(result.get('detail',''))[:160])
        if data.get('stop_reason'):out['last']['reason']=str(data['stop_reason'])[:120]
        if data.get('next') in ('continue_independent','reconcile_effect','recover_current_page'):
            out['last']['handling']=data['next']
        deferred=[r for group in ('unknown','deferred_before_submission') for r in (data.get(group) or [])
                  if isinstance(r,dict) and r.get('next')=='continue_independent']
        if deferred:out['last']['deferred_before_battle']=len(deferred)
        if isinstance(data.get('cleared_count'),int):out['last']['new_clears']=data['cleared_count']
    before_only=bool(results) and all((r.get('data') or {}).get('before_action') is True
        for r in results.values() if r.get('status') not in ('skipped','succeeded'))
    if (nxt in ('recover_current_page','reconcile_effect','review_unfinished','read_legacy_receipt') and alive
            and not terminal and (not before_only or error or active)):
        frames=state.get('frames') or []
        frame=frames[-1] if frames else {}
        if frame and frame.get('seq')==state.get('current_frame_seq',frame.get('seq')):
            out['frame']={k:frame[k] for k in ('seq','path') if k in frame}
            out['image']='only_if_local_evidence_inconclusive'
        else:out['image']='observe_once_if_page_unresolved'
    if terminal:
        out.update(business_complete=state.get('business_complete'),cleanup_verified=state.get('cleanup_verified'))
    if has_unsettled or (active and (terminal or not alive or expired)):
        out['effect_readback_required']=True
    return out


def next_action(view, out):
    """Only advertise commands permitted by this particular receipt state."""
    tail=['--output',str(Path(out))]
    signal=view['next']
    if signal=='wait':
        return dict(kind='read_only',argv=['ark.py','status',*tail,'--wait','45'])
    if signal=='continue_remaining':
        return dict(kind='same_owner',argv=['ark.py','resume',*tail])
    if signal=='finish':
        return dict(kind='same_owner_finish',argv=['ark.py','finish',*tail])
    if signal=='reconcile_effect' or view.get('effect_readback_required'):
        return dict(kind='readback_only',note='只核原动作结算、支付或进度；未核实不再提交。')
    if signal=='recover_current_page':
        if view.get('store_navigation'):
            return dict(kind='current_page',note=view['store_navigation']['detail']+'。仅用原宿主看新图，店名、库存、币种和余额必须重新核实。')
        return dict(kind='current_page',note='核当前帧和原宿主，按现有恢复入口接回；不能用旧坐标。')
    if signal in ('terminal_no_replay','expired_no_replay','owner_gone_reconcile'):
        return dict(kind='no_replay',note='只读原回执；不新开或重放原任务。')
    return dict(kind='review_receipt',note='只定位原回执中的剩余项，不扩大目标或回退整日日常。')


def read_status(out, seconds=0, *, clock=time.monotonic, sleep=time.sleep, process_alive=None):
    """One bounded wait for a decision. Never capture, poll the game or submit."""
    from receiver_setup_v1 import read
    if process_alive is None:
        from tools.ark_cooperation_control import process_alive
    if not 0<=seconds<=60:raise ValueError('status --wait 仅支持 0 至 60 秒')
    path=Path(out)/'receipt.json';end=clock()+seconds
    stamp=None
    while True:
        st=path.stat();version=(st.st_mtime_ns,st.st_size)
        if version!=stamp:
            state=read(path);stamp=version
        alive=not state.get('finished_at') and process_alive(state.get('controller_pid')) is True
        view=supervision(state,alive=alive)
        if view['next']=='wait' and re.fullmatch(r'[A-Za-z0-9_-]+',str(state.get('run_id') or '')):
            # A nested navigation wait is actionable, even if the outer module hasn't returned.
            cp=path.parent.parent/'daily_cooperation'/state['run_id']/'checkpoint.json'
            if cp.is_file():
                packet=read(cp)
                if (packet.get('run_id')==state['run_id'] and packet.get('status')=='waiting_for_ai'
                        and packet.get('controller_pid')==state.get('controller_pid')):
                    view.update(next='recover_current_page',image='only_if_local_evidence_inconclusive',
                        checkpoint=str(cp),event_id=(packet.get('cooperation') or {}).get('event_id'))
        remain=end-clock()
        if view['next']!='wait' or remain<=0:return dict(view,next_action=next_action(view,out))
        sleep(min(1,remain))
