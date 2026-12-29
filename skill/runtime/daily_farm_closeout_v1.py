"""Read-only evidence join for an explicitly linked activity sanity remainder."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import re
from ark_host.cooperation_v1 import read_message

CN = timezone(timedelta(hours=8))


def same_day(t):
    dt = datetime.fromisoformat(t)
    if not dt.tzinfo:
        raise ValueError("timestamp missing zone")
    return (dt.astimezone(CN) - timedelta(hours=4)).date()


def evidence_row(base, run, result):
    data = result['data']
    path = Path(data['audit']).resolve(strict=True)
    if path.parent != (base / 'modules').resolve():
        raise ValueError('foreign audit')
    audit = read_message(path)
    if (result['status'] != 'succeeded' or not result['evidence']
            or data['run_id'] != run or audit['run_id'] != run
            or audit['operation'] != result['task'] or audit['status'] != result['status']
            or audit['result']['evidence'] != result['evidence']):
        raise ValueError('unconfirmed result')
    actual = audit['result']['data']
    if any(data.get(k) != v for k,v in actual.items() if k!='audit'):
        raise ValueError('changed result')
    return actual


def verify(root, source, folder, link):
    from account_progress_v1 import uid_from_items
    from event_store_review_v1 import store_feedback
    run = source['run_id']
    proof = read_message(folder / 'receipt.json')
    rid = proof['run_id']
    def require(ok):
        if not ok:raise ValueError('incomplete or mismatched followup')
    require(link['source_daily_run_id']==run and link['followup_run_id']==rid
            and source.get('status')=='partial_or_blocked' and source.get('cleanup_verified') is True
            and source.get('existing_sanity_only') is True and not source.get('error')
            and not source.get('remaining') and not source.get('unfinished_steps')
            and proof['context']['run_id']==rid and proof['context']['owner']==rid
            and proof['controller_released'] is True and proof['business_complete'] is True
            and proof['daily_invoked'] is False and proof['in_flight'] is None)
    start=proof['context']['started_at']
    end=proof['finished_at']
    require(datetime.fromisoformat(source['finished_at']) <= datetime.fromisoformat(start) < datetime.fromisoformat(end)
            and same_day(source['started_at'])==same_day(start)==same_day(end))
    target=source['run_summary']['game_runtime_target']
    require(target['package_verified'] is True and target['package']==proof['client'])
    if source.get('account_key'):require(source['account_key']==proof.get('account_key'))
    vector=source['run_summary'].get('daily_execution_vector') or {}
    if vector:
        require(vector.get('sealed') is True and vector.get('run_id')==run
                and all(r.get('status') in ('completed','verified_skip','not_selected')
                        for k,r in vector['steps'].items() if k not in ('stamina','event.farm')))
    home=proof['frames'][0]
    require((folder/home['path']).resolve(strict=True).parent==(folder/'frames').resolve())
    uid=uid_from_items(home['items'])
    plan=read_message(root/'outputs/daily_event_extras'/run/'plan.json')
    require(uid and plan['run_id']==run and plan['account_scope']==sha256(('Official:'+str(uid)).encode()).hexdigest())
    shop=store_feedback(root/'outputs',run) or {}
    # Shop completion never proves a farm. Conversely a verified opt-out or
    # zero balance in this run may legitimately have no payment journal.
    if shop.get('status') not in ('purchase_verified','no_debit_verified'):
        require(not shop and plan.get('status')=='verified_skip' and len(plan['tasks'])==len(plan['results'])>0
                and all(t.get('id')==r.get('id') and r.get('submitted') is False
                        and r.get('status') in ('account_budget_not_enabled','verified_skip')
                        for t,r in zip(plan['tasks'],plan['results'])))
        from event_shop_settlement_v1 import store_lock
        for idx,task in enumerate(plan['tasks']):
            if task.get('kind')!='event_store':continue
            step=root/'outputs/daily_event_extras'/run/('step-'+str(idx))
            require(not (step/'action.json').exists() and not store_lock(step)[0].exists())
    event=source['run_summary']['event']
    choice=event['farm_selection']
    stage=choice['stage']
    cost=choice['cost']
    require(choice['verified'] is True and type(cost) is int and cost>0 and event['name']==plan['event'])
    issues=source['report_domain_issues']
    require(issues and any(stage in i and '理智' in i for i in issues)
            and all(i in ('本轮有阻断、待决或未结理智任务','整体流程尚未确认完成')
                    or i.startswith('理智使用仍有未完成项：') or
                    (i.startswith('剩余') and stage in i and '理智尚未闭合' in i) for i in issues))
    requests=proof['requested_steps']
    require(len(requests)==2 and len(proof['results'])==2
            and [r['task'] for r in requests]==['goal.event_farm','daily.collect'])
    results=proof['results']
    rows=[results[r['key']] for r in requests]
    require(all(row['task']==req['task'] for row,req in zip(rows,requests)))
    farm,collect=[evidence_row(folder,rid,r) for r in rows]
    if 'audit' in farm:
        nested=Path(farm['audit']).resolve(strict=True)
        require(nested.parent==(folder/'modules').resolve())
        inner=read_message(nested)
        require(inner['operation']=='activity.farm' and inner['run_id']==rid
                and inner['status']=='succeeded' and inner['result']['data']=={
                    k:v for k,v in farm.items() if k not in ('audit','run_id')})
    funded=farm['funded']
    battle=farm['observed_farm']
    balance=farm['final_balance']
    total=sum(b['actual_runs'] for b in funded['batches'])
    require(farm['stage']==battle['stage']==funded['stage']==stage and farm['event']==event['name']
            and farm['selection']['verified'] is True and farm['selection']['stage']==stage
            and farm['selection']['cost']==cost and farm['selection'].get('drop_id')==choice.get('drop_id')
            and all(b.get('stage',stage)==stage and b.get('unit_cost',cost)==cost for b in funded['batches'])
            and requests[0]['inputs']['stage']==stage and requests[0]['inputs']['event']==event['name']
            and total==requests[0]['inputs']['times'] and type(total) is int and total>0
            and cost==farm['unit_cost']==funded['unit_cost']
            and all(b['actual_runs']>0 and b['sanity_consumed']==cost*b['actual_runs'] for b in funded['batches'])
            and battle['status']=='completed' and battle['actual_runs']==funded['batches'][-1]['actual_runs']
            and battle['sanity_consumed']==battle['actual_runs']*cost
            and funded['status']=='below_unit_cost' and balance['verified'] is True
            and balance['value']==battle['sanity_remaining']==funded['final_balance']==funded['batches'][-1]['after']
            and 0<=balance['value']<cost and collect['status']=='succeeded'
            and collect['daily_full_replayed'] is False and collect['battle_dispatched'] is False)
    if not (proof.get('cleanup_verified') is True and not proof.get('remaining') and proof.get('status')=='closed'):
        clean=link['cleanup']
        info=clean['after_mumu_cli_info']
        processes=clean['after_process_check']
        require(proof['status']=='cleanup_partial' and proof['remaining']==clean['original_remaining']==['MuMuNxMain.exe']
                and clean['action_errcode']==0 and clean['official_action']=='mumu-cli main close'
                and all(processes[k] is False for k in ('MAA','MuMuNxMain','MuMuNxDevice','MuMuVMMHeadless'))
                and info['is_process_started'] is info['is_android_started'] is False
                and datetime.fromisoformat(end)<=datetime.fromisoformat(clean['verified_at'])
                and same_day(end)==same_day(clean['verified_at']))
    return dict(source_run_id=run,run_id=rid,stage=stage,actual_runs=total,spent=total*cost,
                balance=balance['value'],cleanup_verified=True,receipt=str(folder/'receipt.json'))


def link_completed(root,source_run,folder):
    """Join an already finished receipt; cannot run, retry, or alter gameplay."""
    from ark_host.cooperation_v1 import atomic_json
    root=Path(root).resolve()
    if not isinstance(source_run,str) or not re.fullmatch(r'daily-\d{8}-[\w-]+',source_run):
        raise ValueError('缺少原日常编号')
    folder=Path(folder).resolve(strict=True)
    folder.relative_to(root/'outputs')
    manifest=Path('outputs/run_manifests')/(source_run+'.json')
    if not (root/manifest).is_file():
        # A paired receiver has a separate output tree. Follow its existing
        # verified route only; the caller cannot name a filesystem destination.
        from receiver_context_v1 import integration
        bridge=integration(root)
        target=bridge.verified_target(root,'daily') if bridge else None
        if not target:raise ValueError('原日常未见有效配对')
        root=target[0]
    source=read_message(root/manifest)
    receipt=folder/'receipt.json'
    if receipt.resolve()!=receipt or source.get('run_id')!=source_run:
        raise ValueError('补刷来源不符')
    data=read_message(receipt)
    if data.get('source_daily_run_id')!=source_run or data.get('cleanup_verified') is not True:
        raise ValueError('补刷未绑定原单或清理未核')
    row=dict(source_daily_run_id=source_run,followup_run_id=data['run_id'],
             followup_output=str(folder),receipt_sha256=sha256(receipt.read_bytes()).hexdigest())
    joined=verify(root,source,folder,row)
    path=root/'outputs/daily_cooperation'/source_run/'result_window/remainder/farm_link.json'
    if path.resolve()!=path or path.exists() and read_message(path)!=row:
        raise ValueError('原单已有另一份补刷结果，保留原件')
    atomic_json(path,row)
    return joined


def followup(root,run):
    """Use explicit parent links only. Never guess a task from the most recent folder."""
    if not isinstance(run,str) or not re.fullmatch(r'daily-\d{8}-[\w-]+',run):return
    root=Path(root).resolve()
    out=root/'outputs'
    source=read_message(out/'run_manifests'/(run+'.json'))
    if source.get('run_id')!=run or source.get('status')!='partial_or_blocked':return
    link=out/'daily_cooperation'/run/'result_window/remainder/farm_link.json'
    candidates=[link] if link.exists() else []
    allowed=[out]
    # Reviewed paired-host closeouts are not a license to inspect arbitrary machines.
    runtime=Path.home()/'.workbuddy/skills/arknights-automation/runtime'
    binding={}
    if (root/'.project-reasoning/AUTOMATION_HANDOFF.json').is_file():
        binding=read_message(runtime/'config/receiver_binding_v1.json').get('local_project') or {}
    if binding.get('root') and Path(binding['root']).resolve()==root:
        allowed.append((runtime/'outputs').resolve())
        if not candidates:
            candidates=[p for p in (out/'reviews').glob('daily-'+run.split('-')[1]+'-*-followup-cleanup.json')
                        if read_message(p).get('source_daily_run_id')==run]
    if len(candidates)!=1:return
    try:
        record=read_message(candidates[0])
        folder=Path(record['followup_output']).resolve(strict=True)
        if not any(folder.is_relative_to(base) for base in allowed):return
        receipt=folder/'receipt.json'
        if not receipt.resolve().is_relative_to(folder):return
        if candidates[0]==link and (sha256(receipt.read_bytes()).hexdigest()!=record['receipt_sha256']
                or read_message(receipt).get('source_daily_run_id')!=run):return
        return verify(root,source,folder,record)
    except (KeyError,IndexError,TypeError,ValueError,OSError,AttributeError):
        return
