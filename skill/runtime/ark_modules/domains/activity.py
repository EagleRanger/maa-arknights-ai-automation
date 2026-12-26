"""Independent activity operations. Return results; never advance or close a day."""
from copy import deepcopy
from ..core import Result
from ..runtime_session import blocked


def stage(session, inputs, context, previous, operation):
    if inputs.get('copilot_policy') is not None:
        return blocked('此接收入口不支持固定作业；不丢弃指定条件改打默认作业')
    event = session.event(inputs)
    if not event: return blocked('本期活动未绑定已验目录')
    name, layer = inputs['stage'], inputs['layer']
    if inputs.get('kind') == 'story':
        from event_story_audit_v1 import complete_named_story
        receipt = complete_named_story(session.app, event, name)
        ok = receipt.get('status') in ('played_and_returned_verified', 'already_read_verified')
        return Result('succeeded' if ok else 'partial', '剧情节点独立完成核验' if ok else '剧情未闭环',
                      (receipt['evidence'],) if receipt.get('evidence') else (), receipt)
    matches = [s for s in session.app._event_execution_stages(event) if s.get('display') == name]
    if len(matches) != 1 or layer not in session.app._event_stage_modes(event, matches[0]):
        return blocked('关卡或层次不在当前已验目录')
    from event_layout_cooperation_v1 import ACTIVE
    token = ACTIVE.set(event)
    from ..stage_proof import observe, retain
    try:
        with observe(session.app,event,matches[0],layer) as proof:
            raw = session.app.clear_event_stage(event, matches[0], mode=layer,
                max_attempts=getattr(session.app,'_PUBLIC_TASK_MAX_ATTEMPTS',5))
    finally:
        ACTIVE.reset(token)
    if not session.queue_idle(): return Result('unknown', '本关仍在任务内，未抢控验证')
    if raw is True and proof and session.owns_control(context.owner):
        paths=retain(proof,session.output)
        if paths:
            return Result('succeeded','本场结算与同关同层详情已核实，复用两张原图',paths,
                dict(stage=name,layer=layer,worker_return=True,
                     source='same_stage_call',internal=matches[0]['internal'],run_id=context.run_id))
    if raw in ('navigation_unverified','timeout','completed_sync_blocked','completed_dialogue_unverified'):
        return Result('unknown','战后页面待执行AI接回，未重复导航或开战',
                      data={'stage':name,'layer':layer,'worker_return':raw})
    if raw is not True:
        return Result('partial','本次作业未成功，不能用历史徽记替代结算',
                      data={'stage':name,'layer':layer,'worker_return':raw})
    if layer == 'challenge':
        clear = session.app.verify_event_challenge_cleared(event, name) is True
    else:
        result = session.app.verify_event_stage_cleared(event, name)
        clear = result == (True, True)
    return session.proof(clear, '该关该层完美完成已回读' if clear else '本关未完美完成，未自动换关',
                      {'stage': name, 'layer': layer, 'worker_return': raw}, tag='stage')


def completed_rewards(app,event):
    """Reuse the daily account/season/phase evidence, never the old stage badge."""
    if not event.get('phase_plan'):return
    import activity_phase_v1 as phase
    from rerun_goals_v1 import required,Review
    try:
        keys=required(event)
        bound=phase.binding(app,event,keys)
        receipt=phase.read_complete(bound,keys)
        if not receipt or not bound or not receipt.get('run_id'):return
        _,home,params=bound
        if receipt.get('objectives') is not None and sorted(map(tuple,receipt['objectives']))!=sorted(keys):return
    except (Review,KeyError,TypeError,ValueError,OSError):
        return
    # Both receivers consume verified reward checks as successful, not fresh claims.
    return Result('succeeded','本期任务及蚀刻章已核齐，不重复进页',(str(home),),
        dict(cache_hit=True,claimed_buttons=0,event=event['name'],
             verified_from=receipt['run_id'],revision=params['revision'],tasks=receipt['tasks'],
             medals=receipt['medals']))


class NavigationUncertain(Exception):
    """No reward interaction has taken place; keep the current owner."""


def claim_from_map(app,event):
    """Only handle the first Back between confirmed map and reward entry."""
    import subprocess
    from unittest.mock import patch
    from event_map_reuse_v1 import standard_frame, _clear_navigation
    from scan_retry_v1 import norm
    goto=getattr(app,'goto_event_map',None)
    back=getattr(app,'back',None)
    if not callable(goto) or not callable(back):return app.claim_event_task_rewards(event)
    from contextlib import ExitStack
    tap=getattr(app,'tap',None)
    armed=False
    recovered=False
    def interacted(*a,**kw):
        nonlocal armed,recovered
        armed=recovered=False
        return tap(*a,**kw)
    def entered(*a,**kw):
        nonlocal armed
        ok=goto(*a,**kw)
        armed=ok is True
        return ok
    def leave(*args,**kw):
        nonlocal armed,recovered
        if recovered:raise NavigationUncertain("已补过返回，页面仍未到达")
        eligible=armed
        armed=False
        try:return back(*args,**kw)
        except subprocess.TimeoutExpired as exc:
            if not eligible or not isinstance(exc.cmd,(list,tuple)) or list(exc.cmd[-3:])!=['input','keyevent','4']:
                raise
            recovered=True
            last=None
            for n in range(2):
                if app._maa_task_queue_running() is not False:raise NavigationUncertain('队列非空')
                app.wait(1)
                path=app.shot('reward_back_readback')
                rows=app.ocr(path)
                if not standard_frame(path) or not _clear_navigation(rows):raise NavigationUncertain('页面遮挡或尺寸改变')
                names={norm(t) for t,_,_ in rows}
                if any(norm(t) in names for t in event.get('task_keywords',[])):return
                codes={norm(r['display']) for r in event.get('stages',[]) if r.get('display')}
                seen=codes & names
                if len(seen)<2:raise NavigationUncertain('无法核实当前活动地图')
                if n and seen!=last:raise NavigationUncertain('地图仍在过渡')
                last=seen
            if app._maa_task_queue_running() is not False:raise NavigationUncertain('队列变化')
            try:return back()
            except subprocess.TimeoutExpired as second:raise NavigationUncertain('返回未确认，禁止继续连按') from second
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'goto_event_map',entered))
        stack.enter_context(patch.object(app,'back',leave))
        if callable(tap):stack.enter_context(patch.object(app,'tap',interacted))
        return app.claim_event_task_rewards(event)

 
def rewards(session, inputs, context, previous, operation):
    event = session.event(inputs)
    if not event: return blocked('活动奖励目录未确认')
    cached=completed_rewards(session.app,event)
    if cached:return cached
    if event and event.get('_source')=='act46sre + current MAA SSReopen-OS + local tiles':
        app=session.app
        ok=app.claim_event_task_rewards(event)
        row=deepcopy((app._RUN_SUMMARY.get('event') or {}).get('task_rewards') or {})
        if not session.queue_idle():return Result('unknown','活动领奖队列未空闲，未追加操作',data=row)
        frame=app.shot('os_rerun_reward_view'); text=app.ocr_text(frame)
        visible=(ok is True and row.get('status')=='completed' and '神谕谜题' in text
                 and not any(word in text for word in ('待领取','一键领取','领取全部','全部领取')))
        return Result('succeeded' if visible else 'partial','当前任务视区已处理；未见区域不推断已领' if visible
                      else '活动任务页回读未闭环，不补写领奖', (str(frame),),row)
    if event.get('stage_prefix')=='TL':
        raw=session.app.claim_event_task_rewards(event)
        row=deepcopy((session.app._RUN_SUMMARY.get('event') or {}).get('task_rewards') or {})
        visits=row.get('tl_visits') or []
        evidence=tuple((visits[-1] if visits else {}).get('evidence') or ())
        ok=(raw is True and len(evidence)>=2 and row.get('status') in ('completed','verified_no_claimable'))
        if row.get('status')=='completed':ok=ok and row.get('tl_verified_claims',0)>0
        return Result('succeeded' if ok else 'partial',row.get('detail','本期活动奖励核验'),evidence,row)
    if event.get('stage_prefix') == 'YW':
        from ..event_rewards import claim_yw
        return claim_yw(session.app, event)
    # The native checker already reads two final visible task frames. Retain
    # these same reads rather than visiting the page again for the module.
    from pathlib import Path
    import re
    from collections import deque
    from unittest.mock import patch
    from scan_retry_v1 import norm
    frames=deque(maxlen=2)
    app=session.app
    original=app.ocr
    def observed(path,*args,**kw):
        items=original(path,*args,**kw)
        if re.match(r'^event_task_claim_\d+(?:_|\.)',Path(path).name):
            labels={norm(t).strip('*＊+·') for t,x,y in items}
            prefix=norm(event.get('stage_prefix') or '')
            known=any(norm(k) in labels for k in event.get('task_keywords',[]) if k) and (
                {'REQUIREMENT','REWARDS'}<=labels or bool(prefix and any('通关'+prefix+'-' in t for t in labels)))
            clean=known and not any('待领取' in t or t in {'领取','领取奖励','一键领取','全部领取','领取全部'} for t in labels)
            frames.append((str(path),clean))
        return items
    try:
        with patch.object(app,'ocr',observed):raw=claim_from_map(app,event)
    except NavigationUncertain as exc:
        return Result('partial',str(exc),data=dict(before_action=True,next='recover_current_page'))
    row = deepcopy((session.app._RUN_SUMMARY.get('event') or {}).get('task_rewards') or {})
    if raw is True and row.get('status')=='completed' and len({p for p,_ in frames})==2 and all(ok for _,ok in frames):
        return Result('succeeded','本次任务视区已核，不推断其他页面',tuple(p for p,_ in frames),dict(row,scope='visible_tasks'))
    ok = raw is True and row.get('status') in ('claimed_verified', 'all_claimed_verified', 'no_claimable_rewards_verified')
    proof = row.get('evidence')
    return Result('succeeded' if ok and proof else 'partial', '活动奖励领取已核验' if ok and proof else '活动奖励仍待核验',
                  (str(proof),) if proof else (), row)
