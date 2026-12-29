"""One final result window per daily run, released explicitly by its executor."""
from pathlib import Path
from datetime import datetime
from hashlib import sha256
import json,re
from unittest.mock import patch
from ark_host.cooperation_v1 import atomic_json,read_message

CLEANUP_ISSUES={
    '本轮清理未核验','游戏/MAA/模拟器清理尚未确认','本轮清理未核实',
}
CLEANUP_TEXT={
    '待处理：游戏或自动化窗口尚未确认关闭','关闭游戏和自动化的结果尚未核实。',
}

def folder(root,run):
    if not isinstance(run,str) or not re.fullmatch(r'daily-[\w-]+',run):raise ValueError('缺少准确的原日常编号')
    return Path(root)/'outputs/daily_cooperation'/run/'result_window'

def stage(root,run,report,rendered):
    usage=(report.get('run_summary') or {}).get('base_333_drone_usage') or {}
    if usage.get('planned_target') or usage.get('confirmed_room'):
        from daily_base_trade_first_v1 import station
        title,body,state=rendered
        rendered=(title,body.replace('制造站无人机：',station(usage)+'无人机：'),state)
    path=folder(root,run)
    if not (path/'claimed.json').exists():
        atomic_json(path/'pending.json',dict(run_id=run,rendered=list(rendered),report=report))
        if (path/'turn.json').is_file():
            from executor_turn_end_v1 import arm
            arm(Path(root).resolve(),run,existing=True)
    return path

def owner_active():
    import sys,ctypes
    if sys.platform!='win32':return False
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenMutexW.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_wchar_p]
    kernel.OpenMutexW.restype=ctypes.c_void_p
    handle=kernel.OpenMutexW(0x100000,False,r'Local\ArknightsAutoCodex')
    if handle:
        kernel.CloseHandle(ctypes.c_void_p(handle));return True
    return ctypes.get_last_error()!=2  # missing is idle; access denied/unknown is not

def instruction(root,run):
    path=folder(root,run)
    if (path/'pending.json').is_file() and not (path/'claimed.json').exists():
        return True


def _direct_store_closeout(root,manifest,step,action,proof):
    """The formal direct GUI session records its own closeout beside the plan."""
    receipt=step.parent/'continuity.json'
    closed=read_message(receipt);clean=closed.get('cleanup') or {}
    ev=closed.get('evidence') or {};native=closed.get('event_store_command') or {}
    plan=step.parent/'plan.json'
    run=manifest.get('run_id')
    original=root/'outputs/daily_event_extras'/run
    payment=read_message(proof);verified=payment.get('verified_effect') or {}
    totals=closed.get('payment') or {}
    before,after=verified.get('before'),verified.get('after')
    plan_row=read_message(plan)
    if (closed.get('schema_version')!=1 or closed.get('source_daily_run_id')!=run
            or closed.get('continuation_run_id')!=plan_row.get('run_id')
            or Path(closed.get('plan','')).resolve()!=plan
            or Path(closed.get('source_daily_plan','')).resolve()!=original/'plan.json'
            or Path(closed.get('supervised_continuation','')).resolve()!=original/'supervised_continuation.json'
            or verified.get('predecessor_run_id')!=run
            or closed.get('event')!=plan_row.get('event') or closed.get('currency')!=verified.get('currency')
            or native.get('task')!=action.get('node') or native.get('maa_pid')!=action.get('gui_pid')
            or native.get('maa_task_id')!=action.get('taskid') or native.get('native_return')!='completed'
            or totals.get('status')!='finite_purchase_verified' or totals.get('currency_before')!=before
            or totals.get('currency_after')!=after or totals.get('currency_spent')!=before-after
            or clean.get('verified') is not True or clean.get('controller_released') is not True
            or clean.get('remaining')!=[] or clean.get('adb_target_state')!='not_found_or_offline'
            or any(type(clean.get(k)) is not int or clean[k]!=0 for k in
                   ('maa_process_count','mumu_device_process_count','titled_mumu_window_count'))
            or Path(ev.get('payment_resolution','')).resolve()!=proof
            or Path(ev.get('action','')).resolve()!=step/'action.json'):
        return None
    # A readback may regenerate the same payment proof; file write time is
    # not purchase time. Cleanup must follow the original native action and
    # the actual after frame, whose path and content hashes are verified below.
    cleaned=datetime.fromisoformat(clean['cleaned_at'])
    if (cleaned.tzinfo is None or cleaned.timestamp()<max(
            (step/'action.json').stat().st_mtime,Path(action['after']).stat().st_mtime)-1):
        return None
    hashes=[]
    for key in ('before','after'):
        path=Path(action[key]).resolve(strict=True)
        if path.parent!=step or Path(ev.get(key,'')).resolve()!=path:return None
        digest=sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(256*1024),b''):digest.update(chunk)
        hashed=digest.hexdigest()
        if hashed!=ev.get(key+'_sha256','').casefold():return None
        hashes.append(hashed)
    return receipt if payment.get('evidence')==hashes else None


def _module_store_closeout(root,manifest,step,action,proof):
    """A shop-only command can run under a selected host after the daily exited."""
    outs=root/'outputs';run=manifest['run_id']
    if (step.parent!=(outs/'daily_event_extras'/run).resolve() or proof!=step/'payment_resolution.json'
            or action.get('node')!='SS@Store@Begin' or not action.get('gui_pid') or not action.get('taskid')
            or not re.fullmatch(r'daily-\d{8}-[\w-]+',run)):return
    from event_shop_settlement_v1 import store_lock
    from event_store_review_v1 import _purchase
    if store_lock(step)[0].exists() or not _purchase(step.parent/'plan.json',int(step.name[5:])):return
    images=[Path(action[k]).resolve(strict=True) for k in ('before','after')]
    if (any(p.parent!=step for p in images)
            or read_message(proof).get('evidence')!=[sha256(p.read_bytes()).hexdigest() for p in images]):return
    start,after=[p.stat().st_mtime for p in images]
    submitted=(step/'action.json').stat().st_mtime
    if not datetime.fromisoformat(manifest['finished_at']).timestamp()<start<=after<=submitted:return
    # Find the one owner that actually spanned this transaction, not today's last closed process.
    matches=[]
    days={datetime.fromtimestamp(t).strftime('%Y%m%d') for t in (start-86400,start)}
    for day in days:
        for path in (outs/'run_manifests').glob(f'daily-{day}-*.json'):
            row=read_message(path)
            if row.get('source_run_id')!=run or row.get('run_id')!=path.stem:continue
            ctx=row.get('module_context') or {};owner=ctx.get('run_id')
            if not isinstance(owner,str) or not re.fullmatch(r'[\w-]+',owner):continue
            folder=(outs/'module_runs'/owner).resolve()
            if (row.get('daily_full_invoked') is not False or row.get('status')!='closed'
                    or row.get('controller_released') is not True or row.get('cleanup_verified') is not True
                    or Path(row.get('module_output','')).resolve()!=folder
                    or Path(row.get('module_receipt','')).resolve()!=folder/'receipt.json'):continue
            begin,end=[datetime.fromisoformat(row[k]) for k in ('started_at','finished_at')]
            if not (begin.tzinfo and end.tzinfo and begin.timestamp()<=start and submitted<=end.timestamp()):continue
            r=read_message(folder/'receipt.json')
            if (r.get('source_run_id')!=run or r.get('runtime_run_id')!=path.stem or r.get('context')!=ctx
                    or r.get('status')!='closed' or r.get('finished_at')!=row['finished_at']
                    or r.get('controller_released') is not True or r.get('cleanup_verified') is not True
                    or r.get('selected_plan_complete') is not True or r.get('awaiting_more_commands') is not False
                    or r.get('remaining')!=[] or r.get('unfinished_steps')!=[] or r.get('open_obligations')):continue
            # The home step and final free collection are separate command packets.
            done=set()
            for reply in (folder/'commands').glob('*.result.json'):
                if not submitted<=reply.stat().st_mtime<=end.timestamp()+1:continue
                cmd=read_message(reply)
                if cmd.get('runtime_run_id')!=path.stem or cmd.get('source_run_id')!=run:continue
                for key,module in (cmd.get('modules') or {}).items():
                    if (cmd.get('results') or {}).get(key,{}).get('status')=='succeeded':done.add(module)
            if {'navigation.home','daily.collect'}<=done:matches.append(folder/'receipt.json')
    return matches[0] if len(matches)==1 else None


def verified_store_closeout(root,manifest,store):
    """Verify cleanup of the precise later shop action, not just of any host."""
    if not store or store.get('status')!='purchase_verified' or not manifest.get('finished_at'):
        return None
    try:
        proof=Path(store['evidence']).resolve(strict=True);step=proof.parent
        cutoff=datetime.fromisoformat(manifest['finished_at']).timestamp()
        action=read_message(step/'action.json')
        if (action.get('submitted') is not True or action.get('native_started') is not True
                or action.get('native_return')!='completed' or not action.get('before')
                or not action.get('after') or (step/'action.json').stat().st_mtime<=cutoff):
            return None
        direct=_direct_store_closeout(root,manifest,step,action,proof)
        if direct:return direct
        reviews=(root/'outputs/reviews').resolve()
        effect=read_message(proof).get('verified_effect') or {}
        for ref in effect.get('additional_evidence',[]):
            img=(root/ref).resolve()
            if not img.is_relative_to(reviews) or not img.is_file():continue
            receipt=img.parent/'receipt.json'
            closed=read_message(receipt);clean=closed.get('cleanup') or {}
            if (closed.get('controller_released') is not True or clean.get('verified') is not True
                    or clean.get('remaining')!=[] or not closed.get('finished_at')):continue
            if datetime.fromisoformat(closed['finished_at']).timestamp()<=cutoff:continue
            for cmd in closed.get('commands',[]):
                if (cmd.get('op')!='event-store' or len(cmd.get('args',[]))!=3
                        or (root/cmd['args'][0]).resolve()!=(step.parent/'plan.json').resolve()
                        or step.name!=f"step-{cmd['args'][2]}"):continue
                observed=cmd.get('result') or {}
                if (observed.get('before')==action['before'] and observed.get('after')==action['after']
                        and observed.get('taskid')==action.get('taskid')):
                    return receipt
        return _module_store_closeout(root,manifest,step,action,proof)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError):
        return None
    return None

def verified_cleanup_only(root,manifest,report,store):
    """Join an executor's post-run cleanup, never infer business from process exit."""
    if manifest.get('cleanup_verified') is not False or manifest.get('status')!='partial_or_blocked':
        return None
    run=manifest.get('run_id')
    try:
        where=folder(root,run).parent
        proof=where/'cleanup_followup.json'
        if not proof.is_file() or proof.resolve()!=proof:return None
        c=read_message(proof)
        issues=set(report.get('domain_issues') or ())
        original=set(manifest.get('report_domain_issues') or ())
        if (not issues or not issues<=CLEANUP_ISSUES or not issues<=original
                or original-CLEANUP_ISSUES-{'整体流程尚未确认完成'}
                or report.get('final_daily_chains_ok') is not True
                or any(r.get(k) for r in (manifest,report) for k in (
                    'error','has_error','remaining','unfinished_steps','decision_requests','process_check_error'))
                or store and store.get('status') not in ('purchase_verified','no_debit_verified')):
            return None
        summary=manifest['run_summary']
        vector=summary['daily_execution_vector']
        if (vector!=report['daily_execution_vector'] or vector.get('run_id')!=run
                or vector.get('sealed') is not True or not vector.get('steps')
                or any(x.get('status') not in ('completed','verified_skip','not_selected')
                       for x in vector['steps'].values())
                or (summary.get('page_attention') or {}).get('needs_attention')
                or manifest['execution_accounting'].get('issues')):return None
        axis=read_message(where/'task_axis.json')
        if (axis.get('run_id')!=run or axis.get('closed') is not True or axis.get('current')
                or axis.get('pending')):return None
        if (c.get('run_id')!=run or c.get('scope')!='post_run_manual_cleanup_verification'
                or c.get('status')!='cleanup_verified_after_main_script_released'
                or c.get('main_manifest_status')!=manifest['status'] or c.get('main_manifest_unchanged') is not True):
            return None
        evidence=c['followup_evidence']
        engine,vm,window=evidence['maa'],evidence['mumu'],evidence['log_window']
        initial=c['observed_initial_cleanup_issue']
        original_flags=report['processes_remaining']
        if (set(initial['processes_still_visible_to_main_hook'])!={k for k,v in original_flags.items() if v is True}
                or set(original_flags)-{'MAA','MuMu主窗口','MuMu设备','实时日志窗'}
                or evidence.get('shared_services_preserved') is not True
                or set(evidence['remaining_processes'])-{'MuMuRemoteService','MuMuNxService'}):return None
        at=datetime.fromisoformat
        if not (at(manifest['started_at'])<=at(engine['gui_log_shutdown_called'])<=at(initial['at'])
                <=at(manifest['finished_at'])<=at(c['recorded_at'])
                and at(engine['gui_log_shutdown_called'])<=at(engine['gui_log_exited'])<=at(c['recorded_at'])):
            return None
        identity=summary['extra_task_awards'][-1]['identity']
        if (engine['pid']!=identity[0] or type(engine['pid']) is not int or engine['pid']<=0
                or identity[1]!='Award' or engine['process_check']!='MAA_EXITED'
                or window.get('remaining') is not False
                or type(window['pid']) is not int or window['pid']<=0
                or window.get('close_main_window_requested') is not True
                or any(vm['info_v_all_after'].get(k) is not False for k in ('is_process_started','is_android_started'))
                or any(type(vm[k]) is not int or vm[k]!=0 for k in ('control_shutdown_rc','main_close_rc'))):
            return None
        return proof
    except (KeyError,ValueError,IndexError,TypeError,OSError,AttributeError):
        return None


def blocking_reasons(root,run,*,busy=owner_active):
    """Current evidence, not a guess from the last observer's exit status."""
    root=Path(root);path=folder(root,run);outs=root/'outputs'
    pending=read_message(path/'pending.json')
    manifest=read_message(outs/'run_manifests'/(run+'.json'))
    from event_store_review_v1 import daily_store_feedback
    report=pending.get('report') or {}
    store=daily_store_feedback(outs,run,reports=(manifest,report)) or {}
    blocked=[]
    if not pending or pending.get('run_id')!=run:
        blocked.append('同轮结果尚未写入')
    if (manifest.get('run_id')!=run or not manifest.get('finished_at')
            or manifest.get('status')=='running'):
        blocked.append('原日常未收尾')
    elif (manifest.get('cleanup_verified') is not True and not verified_store_closeout(root,manifest,store)
          and not verified_cleanup_only(root,manifest,report,store)):
        blocked.append('原轮程序清理未正式核验')
    if busy():
        blocked.append('设备控制器仍在工作或锁状态未知')
    if manifest.get('remaining') or manifest.get('unfinished_steps') or report.get('decision_requests'):
        blocked.append('还有未结清的执行项或决策')
    if store.get('event'):
        if store.get('status')=='prior_payment_verified_current_store_pending':
            blocked.append('原付款已结清，本轮活动商店尚未办理')
        elif store.get('action')=='readback_only':
            blocked.append('活动商店付款尚待对账')
        else:
            blocked.append('本轮活动商店尚待核验')
    return blocked


def status(root,run,*,busy=owner_active):
    path=folder(root,run)
    result=read_message(path/'turn_end_result.json')
    turn=read_message(path/'turn.json')
    end=read_message(path/'observed_end.json')
    resume=read_message(path/'recovered_turn.json')
    recovered=bool(resume.get('run_id')==run and resume.get('event')=='task_complete'
                   and resume.get('original_turn')==turn.get('turn') and resume.get('thread')==turn.get('thread')
                   and resume.get('source_turn') and resume['source_turn']!=turn.get('turn'))
    finished=recovered or bool(turn.get('turn') and end.get('turn')==turn['turn'] and end.get('event')=='task_complete')
    pending=instruction(root,run) is True
    return dict(result,run_id=run,pending=pending,native_turn_complete=finished,
                blockers=blocking_reasons(root,run,busy=busy) if pending else [])

def confirm(root,run,show,*,busy=owner_active,settled_all=False):
    """Called by the execution chat after its final reconciliation, never by a host exit."""
    path=folder(root,run);pending=read_message(path/'pending.json')
    if (path/'claimed.json').exists():return 'already_claimed'
    if not pending or pending.get('run_id')!=run:raise ValueError('没有本次待显示结果；不借用其他日报')
    if busy():raise ValueError('控制器仍在工作，不弹结果')
    root=Path(root)
    manifest=read_message(root/'outputs/run_manifests'/(run+'.json'))
    if (manifest.get('run_id')!=run or not manifest.get('finished_at')
            or manifest.get('status')=='running'):raise ValueError('原日常或清理尚未结束')
    from event_store_review_v1 import daily_store_feedback
    store=daily_store_feedback(Path(root)/'outputs',run,reports=(manifest,pending.get('report')))
    if store and store.get('event'):raise ValueError('商店待执行或待对账，不弹结果')
    closeout=verified_store_closeout(root,manifest,store) if manifest.get('cleanup_verified') is not True else None
    if not closeout and settled_all:
        closeout=verified_cleanup_only(root,manifest,pending['report'],store)
    if manifest.get('cleanup_verified') is not True and not (settled_all and closeout):
        raise ValueError('原日常或清理尚未结束')
    title,msg,state=pending['rendered'];report=dict(pending['report'])
    from daily_farm_closeout_v1 import followup
    extra=followup(root,run) if settled_all and report.get('workflow_completed') is not True else None
    paid=store and store.get('status') in ('purchase_verified','no_debit_verified')
    if paid or extra or closeout:
        if paid:
            msg='\n'.join(l for l in msg.splitlines() if not l.startswith('活动商店（本次报告时）'))
            msg+='\n'+store['summary']
        if settled_all and report.get('workflow_completed') is not True:
            fresh='明日方舟：今日日常已完成'
            msg=msg.replace(title,fresh).replace('待处理：还有任务未完成，详情见同日完整报告','待处理：无已知未完成项')
            title,state=fresh,'verified'
            if extra:
                msg='\n'.join(l for l in msg.splitlines() if not (l.startswith('待处理：') and '理智' in l))
                msg+=f"\n同单补刷：{extra['stage']} ×{extra['actual_runs']}，消耗 {extra['spent']} 理智，补刷后剩余 {extra['balance']}。"
                report.update(verified_supplement=extra,final_stamina=extra['balance'])
            report.update(workflow_completed=True,all_tasks_completed=True,domain_issues=[],overall_status='completed')
            if closeout:
                msg='\n'.join(l for l in msg.splitlines() if l not in CLEANUP_TEXT)
                msg+='\n游戏、MAA 和模拟器已核实关闭。'
                report.update(all_cleaned=True,cleanup_verified=True,process_remaining={},processes_remaining={})
    # Atomic claim before a visible side effect. A lost response cannot launch a second window.
    try:
        with (path/'claimed.json').open('x',encoding='utf8') as f:json.dump(dict(run_id=run,at=datetime.now().isoformat()),f)
    except FileExistsError:return 'already_claimed'
    observed=show(report,(title,msg,state))
    if observed is True:return 'visible'
    if observed is False:return 'visibility_unverified_no_retry'
    return 'notification_requested'

def show(report,rendered):
    from ark_window_style import presentation, launch
    from visible_window_v1 import wait_visible
    from uuid import uuid4
    title,message,_=rendered
    root=Path(__file__).resolve().parent
    path=root/'outputs/result_windows'/(uuid4().hex+'.json')
    atomic_json(path,presentation(dict(title=title,message=message,generated_at=datetime.now().isoformat())))
    return bool(wait_visible(launch('report',path),title))

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='只读查看待展示状态；结果窗由原执行轮次完成事件自动触发')
    parser.add_argument('--status',required=True,metavar='原日常run_id')
    d=folder(Path(__file__).resolve().parent,parser.parse_args().status)
    print(read_message(d/'turn_end_result.json') or {'pending':(d/'pending.json').is_file()})
