"""V174 full-run receipts. Record the chosen steps as they return; renderers do no discovery."""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from functools import wraps
import json
from pathlib import Path
from unittest.mock import patch

KEY='daily_execution_vector'
OK={'completed','verified_skip','not_selected'}
NATIVE=('StartUp','Fight','Infrast','Recruit','Mall','Award','Reclamation')
LABEL={'weekly':'周剿灭','stamina':'理智路线','security':'保全派驻','tail':'最终日常','scope':'每日执行链',
       'queue':'MAA 队列','StartUp':'登录','Infrast':'基建','Recruit':'招募','Mall':'信用商店','Award':'领奖'}
HOOKS={'_run_full_annihilation_step':'weekly','_run_full_event_steps':'event','_run_full_mainline_step':'mainline',
       '_run_full_optional_sss_step':'security','_run_full_final_daily_step':'tail'}


def row(status,source,**facts):return dict(status=status,source=source,**facts)


def new(run_id,boundary):
    return dict(version=1,run_id=run_id,boundary=deepcopy(boundary),sealed=False,steps={
        key:row('unverified','full plan') for key in ('weekly','stamina','security','tail','scope')},route=None)


def record(v,step,value,summary,*,security_enabled=True):
    """Keep execution decisions independent from the historical GUI menu."""
    s='completed' if value is True else 'incomplete'
    if step=='weekly':
        source=(summary.get('annihilation') or {}).get('status')
        if value is True and source=='skipped_weekly_complete':s='verified_skip'
        v['steps'][step]=row(s,'annihilation',detail=source)
    elif step=='security':
        source=summary.get('security') or {}
        if value is True and not security_enabled:s='not_selected'
        elif value is True and source.get('skipped_cached') is True and source.get('status')=='completed':s='verified_skip'
        v['steps'][step]=row(s,'security',detail=source.get('reason'),period=source.get('period'))
    elif step in ('event','mainline','stamina'):
        if step in ('event','mainline'):
            ok,allow=value if isinstance(value,(tuple,list)) and len(value)==2 else (False,False)
            s='completed' if ok is True and allow is True else 'incomplete'
        v['route']=step
        v['steps']['stamina']=row(s,step,**({'event':(summary.get('event') or {}).get('name')} if step=='event' else {}))
        e=summary.get('event') or {}
        if step=='event':
            progress=e.get('progress_navigation') or {}
            if progress.get('status')=='skipped_verified_completion' and progress.get('event')==e.get('name'):
                v['steps']['event.progress']=row('verified_skip','progress_navigation',event=e['name'],cycle=progress.get('event_start'))
            f=e.get('farm') or {}
            if f.get('actual_runs'):
                v['steps']['event.farm']=row('completed' if f.get('status')=='completed' else 'incomplete',
                    'event.farm',stage=f.get('stage'),runs=f['actual_runs'],cost=f.get('sanity_consumed'))
    else:v['steps'][step]=row(s,step)


def seal_queue(v,selected,states,queue_ok,freeze=None):
    selected=list(selected) if isinstance(selected,(tuple,list)) else []
    valid=bool(selected) and all(isinstance(k,str) and k in NATIVE for k in selected) and len(selected)==len(set(selected))
    previous=v.get('selected_chains',[])
    current=selected if valid else []
    v['selected_chains']=list(dict.fromkeys([*previous,*current]))
    history=v.setdefault('queues',[])
    history.append(dict(selected=current,queue_completed=valid and queue_ok is True,
                        source='same_day_verified_queue' if freeze else 'selected_tail_queue'))
    # A later Award-only queue doesn't unselect the first queue's Recruit or
    # base. An earlier unsealed dispatch cannot be repaired by an unrelated one.
    unsealed=set();unknown=False
    for q in history:
        if not q['selected']:unknown=True
        elif q['queue_completed']:unsealed.difference_update(q['selected'])
        else:unsealed.update(q['selected'])
    v['steps']['queue']=row('completed' if not unknown and not unsealed else 'unverified','selected_tail_queue')
    for k in NATIVE:
        if k in previous and k not in current:continue
        data=states.get(k) or {}
        s='not_selected' if k not in current else 'completed' if (
            data.get('ok') is True and data.get('completed') is True and not data.get('errored')) else 'unverified'
        if s=='completed' and freeze:s='verified_skip'
        v['steps']['maa.'+k]=row(s,'daily_requested_chains' if s=='not_selected' else
                                'same_day_verified_queue' if freeze else 'selected_tail_queue')


def award_status(tabs):
    """Keep the last real special decision, even if a later Award only polled home."""
    last=tabs[-1]
    special=next((r.get('special_reward') or r.get('mechanist') for r in reversed(tabs)
                  if r.get('special_reward') or r.get('mechanist')), {})
    state=special.get('status')
    claimed=[item['tab'] for r in tabs for item in r.get('claims',[])]
    status=last.get('status')
    if any(r.get('pending_claim') for r in tabs):
        return 'unverified','领取结果待核，未重复提交',claimed
    if state in ('profile_unverified','other_or_unreadable_operator','claim_control_unverified'):
        return 'unverified','特勤奖励待核，未确认领取',claimed
    if status not in ('verified_claim','no_visible_marks','deferred'):
        return 'unverified',last.get('reason') or '任务补领结果待核',claimed
    if state in ('limit_deferred','overflow_preserved','max_level','elite1_required','requires_clear'):
        return 'pending','特勤经验待领：等级或阶段条件未满足',claimed
    if state and state not in ('experience_verified','no_visible_claim'):
        return 'unverified','特勤奖励待核，未确认领取',claimed
    if status=='deferred':
        if last.get('special_disabled'):return 'verified_skip','本轮未启用特勤领取',claimed
        return 'unverified','特勤奖励待核，未确认领取',claimed
    if claimed:return 'completed',None,claimed
    if status=='verified_claim':return 'unverified','缺少实际领取凭据',claimed
    return 'verified_skip','未见可领标记',claimed


def seal_extras(v,summary):
    tail=summary.get('event_toolbox_tail') or {}
    if tail.get('evidence'):
        from pathlib import Path
        from ark_host.cooperation_v1 import read_message
        p=Path(tail['evidence'])
        if p.name=='plan.json' and p.parent.name==v.get('run_id') and p.parent.parent.name=='daily_event_extras':
            plan=read_message(p);results=plan.get('results') or [];tasks=plan.get('tasks') or []
            if (tasks and plan.get('run_id')==v['run_id'] and plan.get('event')==tail.get('event')
                    and plan.get('status') in ('effect_verified','verified_skip')
                    and [r.get('id') for r in results]==[t.get('id') for t in tasks]
                    and all(r.get('status') in ('effect_verified','verified_skip') for r in results)):
                tail['status']=plan['status']
    # These are optional account modules in this recipe, not required tail chains.
    # Keep their own outcome (including a material shortage); absence is not a failure.
    v['optional']={k:{f:x[f] for f in ('status','complete','operator','branch','target','evidence')
                      if f in x and isinstance(x[f],(bool,str,int))}
                   for k in ('operator_training','operator_modules','voucher_exchange_plan','event_signin_component','event_toolbox_tail')
                   if isinstance((x:=summary.get(k)),dict) and x.get('status')}
    base=summary.get('base_333') or {}
    if 'Infrast' in v['selected_chains'] and base:
        receipt=base.get('execution_receipt') or {}
        good=(base.get('status')=='applied_verified' and base.get('post_run_config_stable') is True
              and all(receipt.get(k) is True for k in ('config_loaded','products_verified','operator_rotation_verified','task_chain_completed')))
        v['steps']['base.333']=row('completed' if good else 'unverified','base_333.execution_receipt')
    tabs=summary.get('extra_task_awards') or []
    if tabs and 'Award' in v['selected_chains']:
        last=tabs[-1]
        status,detail,claimed=award_status(tabs)
        if last.get('mechanist'):
            v['optional']['mechanist']=dict(last['mechanist'])
        if last.get('deferred_tabs'):
            v['optional']['deferred_task_tabs']=dict(status=status,tabs=last['deferred_tabs'],detail=detail)
        v['steps']['任务页额外奖励']=row(status,'extra_task_awards',detail=detail,claimed=claimed)
    collection=summary.get('base_notification_cleanup')
    if isinstance(collection,dict) and 'complete' in collection:
        v['steps']['base.collect']=row('completed' if collection['complete'] is True else 'incomplete','base_notification_cleanup')


def valid_for(v,summary,run_id):
    return bool(isinstance(v,dict) and v.get('version')==1 and v.get('sealed') is True and run_id
                and v.get('run_id')==run_id and v.get('boundary')
                and v['boundary']==summary.get('run_evidence_boundary') and isinstance(v.get('steps'),dict)
                and isinstance(v.get('selected_chains'),list) and all(k in NATIVE for k in v['selected_chains']))


def project(report,v,run_id):
    """Only verified current receipts prove completion; failures of independent safety checks remain failures."""
    s=report.get('run_summary') or {}; issues=list(report.get('domain_issues') or [])
    ledger=report.get('execution_accounting') or {}
    bound=valid_for(v,s,run_id) and (not ledger or (
        ledger.get('run_id')==run_id and ledger.get('boundary')==v['boundary']))
    if bound:
        # A legacy presentation placeholder is not an independent business issue.
        issues=[i for i in issues if i!='整体流程尚未确认完成']
    if not bound:issues.append('缺少同一轮已封口的每日执行清单')
    steps=v['steps'] if bound else {}
    required={'weekly','stamina','security','tail','scope','queue',*('maa.'+k for k in NATIVE)}
    for k in sorted(required|set(steps)):
        if not bound:break
        status=(steps.get(k) or {}).get('status')
        allowed=OK
        if k.startswith('maa.'):
            allowed={'completed','verified_skip'} if k[4:] in v['selected_chains'] else {'not_selected'}
        elif k=='任务页额外奖励' and status=='pending':
            # A known, cancelled level-cap prompt is an optional pending item,
            # not a claim or a reason to suppress the rest of the day's report.
            allowed={'pending'}
        elif k!='security':
            allowed={'completed','verified_skip'}
        if status not in allowed:
            label=LABEL.get(k.removeprefix('maa.'),k)
            if k=='任务页额外奖励' and steps[k].get('detail'):
                issues.append('任务页额外奖励：'+str(steps[k]['detail']))
            else:
                issues.append(label+'未完成或缺少执行回执')
    if (s.get('daily_scope_result') or {}).get('complete') is not True:issues.append('每日执行链未确认完成')
    if ledger.get('issues'):issues.append('本轮战斗账本仍有矛盾')
    flow=s.get('flow_control') or {}
    if (flow.get('status') in ('paused','decision_required') or (s.get('stamina_flow_control') or {}).get('status')=='blocked'
            or report.get('decision_requests') or s.get('decision_requests') or report.get('unspent_stamina')):
        issues.append('本轮有阻断、待决或未结理智任务')
    if report.get('has_error') or report.get('process_check_error'):issues.append('本轮有未解除的执行或进程检查错误')
    if v and v.get('route')=='mainline' and report.get('intended_stages'):issues.append('本轮主线仍有未完项')
    stamina=report.get('stamina_validation') or {}
    if (stamina.get('verified') is not True or stamina.get('conflicts') or
            (stamina.get('final') or {}).get('verified') is not True):issues.append('本轮理智核验未完成')
    if (s.get('event_toolbox_tail') or {}).get('status') in ('pending','needs_review','needs_effect_review','needs_owner_reconciliation'):
        issues.append('当期小游戏／有限库存商店尚待核实；不重打日常关卡')
    business_ok=not issues
    clean=report.get('all_cleaned') is True
    if not clean:issues.append('本轮清理未核验')
    complete=business_ok and clean
    report.update(all_tasks_completed=business_ok,workflow_completed=complete,daily_all_ok=complete,
                  overall_status='completed' if complete else 'partial',domain_issues=list(dict.fromkeys(issues)))
    if bound:
        report[KEY]=deepcopy(v)
        report['final_daily_chains_ok']=steps.get('queue',{}).get('status')=='completed' and all(
            steps.get('maa.'+k,{}).get('status') in ('completed','verified_skip') for k in v['selected_chains'])
    return report


@contextmanager
def boundary(app,engine,run_id):
    """Installed after the other V174 decorators; no changes to input, native tasks, or their return values."""
    active=None;in_scope=False
    def capture_queue(port,returned):
        names=port._RUN_SUMMARY.get('daily_requested_chains')
        try:
            log=getattr(port,'_LAST_MAA_RUN_LOG','') or port._get_current_maa_run_log() or ''
            states={k:port._taskchain_status(log,k) for k in NATIVE}
        except (OSError,ValueError,RuntimeError,TypeError,AttributeError):
            log='';states={}  # reporting failure is not a reason to repeat the queue
        freeze=port._RUN_SUMMARY.get('daily_goal_freeze') or {}
        seal_queue(active,names,states,returned is True and 'AllTasksCompleted' in log,
                   freeze.get('status')=='frozen_same_day_complete' and freeze.get('receipt'))
    def observe(original,step):
        @wraps(original)
        def wrapped(*a,**kw):
            value=original(*a,**kw)
            if in_scope and step=='queue_return':
                capture_queue(app,value)
            elif in_scope and not (step=='stamina' and value==engine.USE_STANDARD_FULL):
                record(active,step,value,app._RUN_SUMMARY,security_enabled=getattr(app,'ENABLE_SSS_IN_FULL',True))
                if step=='tail' and 'queue' not in active['steps']:capture_queue(app,value)
            return value
        return wrapped
    scope,generate=engine.run_scope,app.generate_daily_report
    def run(port):
        nonlocal active,in_scope
        active=new(run_id,port._RUN_SUMMARY.get('run_evidence_boundary'));in_scope=True;ok=False
        try:
            with ExitStack() as hooks:
                for name,step in {**HOOKS,'mode_daily':'queue_return'}.items():
                    fn=getattr(port,name,None)
                    if callable(fn):hooks.enter_context(patch.object(port,name,observe(fn,step)))
                hooks.enter_context(patch.object(engine,'run_stamina_scope',observe(engine.run_stamina_scope,'stamina')))
                ok=scope(port)
            return ok
        finally:
            in_scope=False;s=port._RUN_SUMMARY
            record(active,'scope',ok,s)
            if 'queue' not in active['steps']:seal_queue(active,[],{},False)
            seal_extras(active,s)
            active['sealed']=True;s[KEY]=deepcopy(active)
    def render(*a,**kw):
        report=generate(*a,**kw)
        if not isinstance(report,dict) or report.get('mode')!='full':return report
        if valid_for(active,report.get('run_summary') or {},run_id) and report.get('has_error') is True:
            # V12's raw has_error is any(gui_chain.errored). Translate only
            # errors which are explicitly attributable to unselected GUI chains
            # at this producer seam. Later operation/cleanup errors stay errors.
            raw=report.get('maa_chain_status') or report.get('chain_status') or {}
            errors=[k for k,d in raw.items() if isinstance(d,dict) and d.get('errored') is True]
            if errors and all(k in NATIVE and k not in active['selected_chains'] for k in errors) and not report.get('domain_issues'):
                report['unselected_gui_errors']=errors;report['has_error']=False
        project(report,active,run_id)
        # Some legacy writers persist before returning; update only the file
        # they just wrote for this very run, never a prior day's final report.
        path=Path(app.BASE)/'outputs'/('daily_report_'+str(report['date'])+'.json')
        if path.is_file():
            stored=json.loads(path.read_text(encoding='utf-8-sig'))
            b=(stored.get('run_summary') or {}).get('run_evidence_boundary')
            if b and b==(report.get('run_summary') or {}).get('run_evidence_boundary'):
                from daily_final_report_sink_v1 import write_json
                write_json(path,report)
        return report
    with ExitStack() as stack:
        stack.enter_context(patch.object(engine,'run_scope',run))
        stack.enter_context(patch.object(app,'generate_daily_report',render))
        yield


@contextmanager
def presentation():
    """Scope existing final validators, Markdown, and popup to the same sealed MAA selection."""
    import daily_final_report_sink_v1 as fmt
    import daily_final_report_sink_v2 as sink
    import daily_plain_popup_v1 as popup
    base_reconcile=sink.reconcile_manifest
    def reconcile(path,report,run_id):
        v=report.get(KEY)
        if v:
            # The accounting decorator calls here AFTER attaching the final
            # same-run ledger. Don't let a stale aggregate win on this last hop.
            manifest=json.loads(Path(path).read_text(encoding='utf-8-sig'))
            if (manifest.get('run_id')!=run_id or (manifest.get('run_summary') or {}).get(KEY)!=v):
                raise ValueError('final daily execution vector does not match its owner manifest')
            issues=report.setdefault('domain_issues',[])
            if manifest.get('business_complete') is not True and not issues:
                issues.append('本轮仍有业务项未核实')
            if manifest.get('cleanup_verified') is not True and '本轮清理未核实' not in issues:
                issues.append('本轮清理未核实')
            if manifest.get('error') and '宿主报告运行异常' not in issues:issues.append('宿主报告运行异常')
            project(report,v,run_id)
            ledger=report.get('execution_accounting') or {}
            if ledger and ledger.get('run_id')==run_id:
                ledger['workflow_completed']=report['workflow_completed']
            state=report.get('final_report_sink')
            if isinstance(state,dict):
                state['presentation_status']='completed' if report['workflow_completed'] else 'partial'
        return base_reconcile(path,report,run_id)
    def wrap(fn):
        @wraps(fn)
        def read(report,*args,**kw):
            v=report.get(KEY) or {};summary=report.get('run_summary') or {}
            run_id=(report.get('execution_accounting') or {}).get('run_id',v.get('run_id'))
            if not valid_for(v,summary,run_id):return fn(report,*args,**kw)
            names=v['selected_chains']; states=dict(report.get('chain_status') or {})
            for k in names:
                status=v['steps'].get('maa.'+k,{}).get('status','unverified')
                ok=status in ('completed','verified_skip')
                states[k]=dict(completed=ok,ok=ok,errored=status=='incomplete')
            with patch.object(fmt,'CHAINS',{k:label for k,label in fmt.CHAINS.items() if k in names}):
                value=fn(dict(report,chain_status=states),*args,**kw)
            extra=v['steps'].get('任务页额外奖励') or {}
            if extra.get('status') in ('pending','unverified') and fn in (old_markdown,old_popup):
                detail=extra.get('detail') or '结果待核'
                if fn is old_markdown:
                    if detail not in value:value=value.rstrip()+'\n\n任务页额外奖励：'+detail+'\n'
                else:
                    title,body,status=value
                    if status=='verified' and extra['status']=='pending':
                        title=title.replace('今日已完成','常规日常已完成，特勤待领')
                    if detail not in body:body+='\n任务页额外奖励：'+detail
                    value=title,body,status
            notice=(summary.get('event_toolbox_tail') or {}).get('execution_notice') or {}
            if notice.get('responsible')=='execution_ai' and notice.get('step') and fn in (old_markdown,old_popup):
                action='等核对实际扣款，不会重复购买' if notice.get('action')=='readback_only' else '待当前 AI 核实商店'
                line=f"活动商店（本次报告时）：{notice['step']}，{action}；无需玩家操作。"
                if fn is old_markdown:value=value.rstrip()+'\n\n'+line+'\n'
                else:
                    title,body,status=value;value=(title,body+'\n'+line,status)
            if fn is old_problems and 'Infrast' not in names:
                value=[s for s in value if s!=sink.BASE_ISSUE]
            return value
        return read
    old_problems=sink.problems
    old_markdown,old_popup=fmt.markdown,popup.summary
    with patch.object(sink,'reconcile_manifest',reconcile),patch.object(sink,'problems',wrap(old_problems)),patch.object(sink,'OLD_PROBLEMS',wrap(sink.OLD_PROBLEMS)), \
         patch.object(fmt,'completion_summary',wrap(fmt.completion_summary)),patch.object(fmt,'markdown',wrap(fmt.markdown)), \
         patch.object(popup,'summary',wrap(popup.summary)):
        yield
