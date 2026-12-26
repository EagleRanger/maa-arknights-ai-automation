"""Supervised, finite-only continuation of a paid-out or interrupted event day."""
from datetime import datetime
from pathlib import Path

from ark_modules.core import Result, meets_dependency
from ark_modules.runtime_session import blocked
from ark_host.cooperation_v1 import read_message, atomic_json
from daily_event_toolbox_v1 import CN, prepare_packet
from event_store_review_v1 import store_feedback


def reviewed_chain(root,inputs):
    try:
        return _reviewed_chain(root,inputs)
    except (KeyError,IndexError,ValueError,TypeError,AttributeError,OSError):
        return None


def _reviewed_chain(root,inputs):
    """Read an explicitly linked, closed session. Do not mutate or retry its operations."""
    import hashlib
    from account_progress_v1 import uid_from_items
    from receiver_catalog_v1 import validate
    from receiver_session_v1 import selected_result
    validate('activity.finite_store',inputs)
    p=(root/inputs['closed_source']).resolve(strict=True)
    p.relative_to((root/'outputs').resolve())
    if hashlib.sha256(p.read_bytes()).hexdigest()!=inputs['receipt_sha256'].lower():return None
    prev=read_message(p)
    rid=prev.get('run_id')
    if (not rid or not rid.startswith('receiver-') or Path(rid).name!=rid or prev.get('status')!='closed'
            or prev.get('remaining')!=[] or not prev.get('finished_at')
            or datetime.fromisoformat(prev['context']['started_at']).astimezone(CN).strftime('%Y%m%d')!=inputs['source_run_id'].split('-')[1]
            or not prev.get('controller_released') or not prev.get('cleanup_verified') or prev.get('in_flight')
            or not prev.get('frames') or uid_from_items(prev['frames'][0]['items'])!=inputs['uid']):return None
    plan=prev['requested_steps']
    if [s['task'] for s in plan[:4]]!=['activity.signin','activity.farm','activity.rewards','activity.finite_store']:
        return None
    signin,farm,rewards,store=[s['key'] for s in plan[:4]]
    results=prev['results']
    if (plan[3]['inputs']!={k:v for k,v in inputs.items() if k not in ('closed_source','receipt_sha256')}
            or plan[3].get('requires')!=[farm,rewards] or store in results
            or (prev.get('held_dependencies') or {}).get(store)!=[farm]
            or (root/'outputs/daily_event_extras'/rid).exists()
            or plan[-1]['task']!='daily.collect' or any(s['task']!='daily.collect' for s in plan[4:])):
        return None
    if any(not r['verified'] and r['key'] not in (signin,farm,store) for r in selected_result(prev)['steps']):return None
    for key,operation in ((farm,'activity.farm'),(rewards,'activity.rewards')):
        row=results[key]
        data=row['data']
        path=Path(data['audit']).resolve(strict=True)
        if path.parent!=(p.parent/'modules').resolve():return None
        audit=read_message(path)
        if (data['run_id']!=rid or audit.get('run_id')!=rid or audit.get('operation')!=operation
                or audit.get('inputs')!={'event':inputs['event']} or row['task']!=operation
                or audit.get('status')!=row['status'] or audit.get('result',{}).get('data')!={
                    k:v for k,v in data.items() if k not in ('run_id','audit')}):return None
    data=results[farm]['data'];proof=data['observed_farm'];budget=data['funded']
    batches=budget.get('batches') or []
    if (data['event']!=inputs['event'] or not batches or proof.get('status')!='completed'
            or proof['stage']!=budget['stage'] or proof['stage']!=data['stage']
            or budget.get('status')!='below_unit_cost' or data['unit_cost']!=budget['unit_cost']
            or type(budget['final_balance']) is not int or not 0<=budget['final_balance']<budget['unit_cost']
            or budget['final_balance']!=proof['sanity_remaining'] or budget['final_balance']!=batches[-1]['after']
            or proof['actual_runs']!=batches[-1]['actual_runs'] or proof['sanity_consumed']!=batches[-1]['sanity_consumed']
            or any(not 0<b['actual_runs']<=b['requested'] or b['sanity_consumed']!=b['actual_runs']*data['unit_cost']
                   or b['before']-b['sanity_consumed']!=b['after'] for b in batches)):return None
    checked=None
    if results[signin].get('task')!='activity.signin':return None
    if results[signin].get('status')!='succeeded':
        checked=review_empty_signin(root,p,prev,signin)
        if not checked:return None
    return dict(run_id=rid,client=prev['client'],farm=data,rewards=results[rewards]['detail'],signin=checked)


def identity(app, frame):
    from account_progress_v1 import uid_from_items
    from navigation_text_v1 import crop_read
    from daily_home_state_v1 import home_anchors
    rows=frame.get('items') or []
    if not home_anchors(rows):return None
    return uid_from_items(rows) or uid_from_items(crop_read(app,frame['screenshot'],(12,610,320,675),scale=3))


def run(session, inputs, context, previous):
    app=session.app
    root=Path(app.OUTPUT_DIR)
    source=inputs['source_run_id']
    origin=read_message(root/'run_manifests'/(source+'.json'))
    meta=origin.get('run_summary') or {}
    event=inputs['event']
    now=datetime.now(CN)
    pool=inputs.get('include_infinite') is True and inputs.get('finite_only') is False
    if ((inputs.get('finite_only') is not True and not pool) or source!=origin.get('run_id')
            or origin.get('cleanup_verified') is not True or not origin.get('finished_at')
            or origin.get('status')!='partial_or_blocked' or origin.get('existing_sanity_only') is not True
            or (meta.get('game_runtime_target') or {}).get('package')!=app.PKG
            or (meta.get('event') or {}).get('name')!=event or source.split('-')[1]!=now.strftime('%Y%m%d')):
        return blocked('原日常、日期、客户端或本期活动不一致，未提交')
    done=[r for r in previous.values() if meets_dependency(r) and r.data.get('run_id')==context.run_id]
    def verified(operation):
        for result in done:
            audit=read_message(result.data.get('audit') or root/'missing')
            if (audit.get('run_id')==context.run_id and audit.get('operation')==operation
                    and (audit.get('inputs') or {}).get('event')==event and audit.get('status')=='succeeded'):
                return True
        return False
    linked=None
    if 'closed_source' in inputs:
        linked=reviewed_chain(root.parent,inputs)
        if not linked or linked['client']!=app.PKG or previous:
            return blocked('未核实唯一已关闭的原活动会话；未提交')
    elif not verified('activity.farm') or not verified('activity.rewards'):
        return blocked('同一会话尚未核实本期刷取及任务领奖，未提交')
    uid=identity(app,getattr(session,'start_frame',{}))
    if not uid or str(uid)!=str(inputs['uid']):
        return blocked('本轮首页 UID 未核实或不符，未提交')
    install=Path(app._maa_install_root())
    rid=context.run_id
    packet=prepare_packet(install,event,now,app._maa_version_from_deps(str(install)),rid,uid)
    tasks=(packet or {}).get('tasks') or []
    if len(tasks)!=1 or tasks[0].get('id')!='SS@Store@Begin' or tasks[0].get('finite_only') is not True:
        return blocked('没有唯一的 MAA 有限库存任务')
    task=tasks[0]
    shop=task.get('identity') or {}
    if (task.get('status')!='requires_live_validation' or shop.get('name')!=inputs['shop']
            or shop.get('currency')!=inputs['currency'] or not shop.get('closes')
            or datetime.fromisoformat(shop['closes'])<=now):
        return blocked('店名、币种或开放窗口不符，未提交')
    folder=root/'daily_event_extras'/rid
    path=folder/'plan.json'
    prior=read_message(path)
    if path.exists() and (not prior or any(prior.get(k)!=packet.get(k) for k in ('account_scope','run_id','event','tasks'))
                         or prior.get('parent_daily')!=source):
        return blocked('本轮原计划身份有变化，只核对原件')
    if not prior:
        packet['parent_daily']=source
        if linked:
            packet['closed_source']=linked['run_id']
            packet['source_receipt_sha256']=inputs['receipt_sha256']
        atomic_json(path,packet)
    else:
        packet=prior
    feedback=store_feedback(root,rid) or {}
    if feedback.get('status')=='purchase_verified':
        return Result('succeeded',feedback['summary'],(feedback['evidence'],),feedback)
    if packet.get('status')=='verified_skip' and (packet.get('results') or [{}])[0].get('status')=='verified_skip':
        return Result('skipped','本期有限库存经原图确认售罄',(str(path),),dict(skip_verified=True))
    if (folder/'step-0/action.json').exists():
        return Result('partial','只读核对原支付，绝不重复提交',(str(path),),dict(store_review_required=True))
    if linked:
        for p in folder.parent.glob('*/step-*/action.json'):
            receipt=read_message(p.parent.parent/'plan.json')
            if (receipt.get('parent_daily')==source or p.parent.parent.name==source):
                return blocked('本日已有商店提交记录，只核对原件，不再购买')
        atomic_json(folder/'verified_predecessor.json',linked)
    if not session.queue_idle() or not session.owns_control(context.owner):
        return blocked('控制权或队列已变化')
    from starlight_store_route_v1 import boundary
    import event_toolbox_gui_v1 as gui
    from starlight_store_close_v1 import collect_new
    with boundary(rid),collect_new():
        if pool:
            from event_infinite_store_v1 import dispatch
            result=dispatch(app,folder/'step-0',event,task)
            if result is None:return blocked('无限池未启用或本期有限库存未核清')
            packet.update(status=result['status'],results=[dict(result,id=task['id'])])
            atomic_json(path,packet)
            if result['status']=='verified_skip':
                return Result('skipped',result['reason'],(str(path),),dict(skip_verified=True))
            checked=store_feedback(root,rid) or {}
            if result['status']=='effect_verified' and checked.get('status')=='purchase_verified':
                return Result('succeeded',checked['summary'],(str(path),),dict(reviewed=checked))
            return Result('partial','无限池待核，不重投',(str(path),),dict(store_review_required=True))
        result=gui.attempt(app,folder/'step-0',event,task)
    packet.update(status='needs_effect_review',results=[dict(result,id=task['id'])])
    atomic_json(path,packet)
    if result.get('status')=='no_event_currency' and result.get('submitted') is False and result.get('before'):
        return Result('skipped','当期活动币为零；不等于全店售罄',(result['before'],),dict(skip_verified=True))
    if result.get('submitted') is True and result.get('native_return')=='completed':
        return Result('partial','MAA 已返回，待同轮对账，禁止再买',(str(path),),dict(store_review_required=True))
    if (folder/'step-0/action.json').exists() or result.get('status')=='prior_payment_needs_readback':
        return Result('unknown','商店提交状态未明，仅对账',(str(path),),dict(needs_reconciliation=True))
    if result.get('status')=='prepared' and result.get('submitted') is False and result.get('before'):
        return blocked('未提交：'+str(result.get('detail'))+'。保留原窗口，控件就绪后在原商店 observe 再 resume',
                       store_unsubmitted=True,plan=str(path))
    review=read_message(folder/'step-0/navigation_review.json')
    if (result.get('status')=='needs_review' and review.get('submitted') is False
            and review.get('target')==inputs['shop'] and review.get('event')==event
            and not result.get('native_started') and not result.get('submitted')):
        return blocked('请在原会话进入已绑定的商店后 resume；尚未提交，不结束会话',
                       store_unsubmitted=True,plan=str(path))
    return blocked(result.get('detail') or result['status'],plan=str(path))


def review_empty_signin(root, receipt, state, key):
    """Re-read only two original home frames from this read-only observation.

    Never infer a claim, hidden inventory, or the effect of a prior tap.
    The first receipt remains immutable.
    """
    import hashlib
    from types import SimpleNamespace
    row=state['results'][key]
    data=row.get('data') or {}
    if (row.get('task')!='activity.signin' or row.get('status')!='partial'
            or data.get('run_id')!=state.get('run_id') or not data.get('audit')
            or data.get('reason')!='expanded_activity_inventory_unverified'
            or not data.get('home_verified') or data.get('actions')!=[] or data.get('entries')!=[]
            or data.get('claimed_count')!=0):return None
    audit=Path(data['audit']).resolve()
    if audit.parent!=(receipt.parent/'modules').resolve():return None
    doc=read_message(audit)
    observed=doc.get('result') or {}
    if (doc.get('operation')!='activity.signin' or doc.get('run_id')!=state['run_id']
            or doc.get('status')!='partial' or observed.get('status')!='partial'
            or observed.get('data')!={k:v for k,v in data.items() if k not in ('audit','run_id')}
            or observed.get('evidence')!=row.get('evidence') or len(row.get('evidence') or [])!=2):
        return None
    paths=[Path(p).resolve() for p in row['evidence']]
    if len(set(paths))!=2:return None
    stamps=[datetime.fromisoformat(doc[k]).timestamp() for k in ('started_at','finished_at')]
    for p,prefix in zip(paths,('receiver_activity_signin_','signin_discovery_initial_')):
        if (not p.name.startswith(prefix) or p.suffix!='.png' or p.parent!=(root/'runtime_screenshots').resolve()
                or not p.is_file() or not stamps[0]-.1<=p.stat().st_mtime<=stamps[1]+.1):return None
    from event_signin_discovery_v6 import home_award_probe,home_control
    from maa_connection_v1 import select
    from local_ocr_v6_small_v2 import reader
    source=select(root)['source']
    app=SimpleNamespace(_maa_install_root=lambda:source)
    proofs=[]
    with reader() as ocr:
        for p in paths:
            tokens=ocr(str(p))[0] or []
            items=[(str(t),round((a[0][0]+a[2][0])/2),round((a[0][1]+a[2][1])/2)) for a,t,*_ in tokens]
            check=home_award_probe(app,p,items)
            if not check or home_control(p,items):return None
            proofs.append(dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),scores=check))
    if proofs[0]['sha256']==proofs[1]['sha256']:return None
    return dict(run_id=state['run_id'],key=key,status='no_visible_signin_entry',claimed_count=0,
                observation_scope='visible_home_entries_only',evidence=proofs)


def close_shop_only(session,state,context):
    """Keep the previous completed tail. Only inspect newly visible base signals."""
    from base_todo_signal_v1 import observe_home
    from daily_home_state_v1 import home_anchors
    step=state['requested_steps'][0];shop=state['results'].get(step['key']) or {}
    if not meets_dependency(shop) or not session.owns_control(context.owner) or not session.queue_idle():return None
    app=session.app
    root=Path(app.OUTPUT_DIR)
    prior=read_message(root/'daily_event_extras'/context.run_id/'verified_predecessor.json')
    if not prior or prior.get('client')!=app.PKG:return None
    p=app.shot('store_closeout_home')
    items=app.ocr(p)
    if not home_anchors(items) or identity(app,dict(items=items,screenshot=p))!=step['inputs']['uid']:return None
    check=observe_home(app,first=(p,items))
    if check['status']!='clear':
        from daily_base_notifications_v3 import collect
        from unittest.mock import patch
        record=root/'daily_event_extras'/context.run_id/'store_notifications.json'
        if record.exists():return None
        with patch.object(app,'_base_closeout_observation',check,create=True):
            atomic_json(record,dict(status='started',evidence=check['evidence']))
            note=collect(app)
        atomic_json(record,note)
        if not note.get('complete') or not note.get('home_verified'):return None
        check=dict(check,verified=note)
    return dict(task='daily.collect',status='succeeded',detail='复用原补领结果，商店后已复核基建通知',
                evidence=check['evidence'],data=dict(prior_collection_run_id=prior['run_id'],
                collection_reused=True,new_queues=0,base_badge=check))


def window_readback(root,state,source):
    """A GUI that became ready after an initial pre-submit timeout.

    Derive a reconciled display only. Do not rewrite the initial blocked result.
    """
    from copy import deepcopy
    steps=state.get('requested_steps') or []
    if not steps or steps[0]['task']!='activity.finite_store' or steps[0]['inputs']['source_run_id']!=source:
        return state
    rid=state['run_id'];key=steps[0]['key']
    row=state['results'].get(key) or {}
    if (row.get('status')!='blocked' or row.get('detail')!='MAA.exe 窗口未就绪'
            or (row.get('data') or {}).get('before_action') is not True):return state
    folder=root/'outputs/daily_event_extras'/rid
    action=read_message(folder/'step-0/action.json')
    resumed=read_message(folder/'step-0/window_resume.json')
    payment=store_feedback(root/'outputs',rid) or {}
    if (resumed.get('run_id')!=rid or (resumed.get('prior') or {}).get('submitted') is not False
            or not action.get('taskid') or not action.get('native_started') or not action.get('submitted')
            or action.get('native_return')!='completed' or resumed.get('result')!=action
            or payment.get('status')!='purchase_verified' or not action.get('after')):return state
    merged=deepcopy(state)
    merged['results'][key].update(status='succeeded',detail=payment['summary'],
         evidence=[payment['evidence']],data=dict(reviewed=payment,source='verified_window_resume'))
    return merged


def reviewed_exit(root,receipt,state):
    """Independent supervisor evidence for a terminated idle receiver; never edit its receipt."""
    import hashlib,psutil
    from account_progress_v1 import uid_from_items
    from daily_home_state_v1 import home_anchors
    source=receipt.parent/'verified_exit.json'
    if not source.is_file():return None
    proof=read_message(source)
    if (proof.get('run_id')!=state['run_id'] or proof.get('receipt_sha256')!=hashlib.sha256(receipt.read_bytes()).hexdigest()
            or state.get('status')!='awaiting_ai' or state.get('in_flight') or state.get('finished_at')
            or psutil.pid_exists(state['controller_pid']) or proof.get('owner')!=state['controller_pid']
            or proof.get('remaining')!=[] or proof.get('vm_offline') is not True
            or not proof.get('checked_at')):return None
    steps=state['requested_steps']
    if [s['task'] for s in steps]!=['activity.finite_store','daily.collect']:return None
    if not steps[0]['inputs'].get('closed_source'):return None
    key=steps[-1]['key'];tail=state['results'][key];data=tail['data']
    if (tail['status']!='partial' or (data.get('notifications') or {}).get('complete') is not True
            or data.get('needs_reconciliation')):return None
    for label,chain in (('collection','Recruit'),('award','Award')):
        item=data.get(label) or {}
        worker=(root/proof['not_started'][label]).resolve()
        worker.relative_to((root/'outputs/maa_queue_workers').resolve())
        result=read_message(worker)
        if (worker.name!='parent_result.json' or result.get('status')!='not_started' or result.get('timed_out') is not False
                or result.get('enabled')!=[chain] or item.get('detail')!='退出领取队列未确认启动'):return None
        audit=read_message(Path(data['audit']))
        if (audit.get('run_id')!=state['run_id'] or audit.get('operation')!='daily.collect'
                or not datetime.fromisoformat(audit['started_at'])<=datetime.fromisoformat(result['at'])<=datetime.fromisoformat(audit['finished_at'])):return None
    d,w,home=state['frames'][-3:]
    if not home_anchors(home['items']) or uid_from_items(home['items'])!=steps[0]['inputs']['uid']:return None
    for f in (d,w):
        if not any(t=='报酬已领取' and 1020<x<1440 and 600<y<760 for t,x,y in f['items']):return None
    for f,digest in zip((d,w,home),proof['frames'],strict=True):
        p=Path(f['path']).resolve();p.relative_to((receipt.parent/'frames').resolve())
        if hashlib.sha256(p.read_bytes()).hexdigest()!=digest:return None
    return proof


def finish_notice(root, source, binding, event, turn, deliver, busy=None):
    """Only the original executor's completed follow-up can claim this day's window."""
    from executor_result_notice_v1 import folder, owner_active
    from receiver_session_v1 import selected_result
    import json
    d=folder(root,source)
    prior=read_message(d/'turn.json')
    end=read_message(d/'observed_end.json')
    if (event!='task_complete' or binding.get('turn')!=turn or turn==prior.get('turn')
            or not prior.get('thread') or prior['thread']!=binding.get('thread')
            or end.get('turn')!=prior.get('turn') or end.get('event')!='task_complete'
            or prior.get('turn')!=binding.get('source_turn')):return 'unrelated_turn'
    if (d/'claimed.json').exists():return 'already_claimed'
    receipt=Path(binding['continuation']).resolve(strict=True)
    receipt.relative_to((root/'outputs').resolve())
    state=read_message(receipt)
    rid=state.get('run_id')
    manifest=read_message(root/'outputs/run_manifests'/(source+'.json'))
    review=reviewed_exit(root,receipt,state)
    clean=(state.get('finished_at') and state.get('status')=='closed' and state.get('remaining')==[]
           and state.get('controller_released') and state.get('cleanup_verified'))
    if (not rid or state.get('in_flight') or not (clean or review)
            or manifest.get('run_id')!=source or not manifest.get('cleanup_verified') or not manifest.get('finished_at')
            or (busy or owner_active)()):return 'not_settled'
    state=window_readback(root,state,source)
    if review:
        if state['results'][state['requested_steps'][0]['key']].get('data',{}).get('source')!='verified_window_resume':
            return 'payment_not_verified'
        last=state['results'][state['requested_steps'][-1]['key']]
        last.update(status='succeeded',detail='基建收取已核，日常和周常报酬已领取',
                    evidence=[str(receipt.parent/'verified_exit.json')],data=dict(collection_reused=True))
    pending=[r['key'] for r in selected_result(state)['steps'] if not r['verified']]
    checked=None
    if pending:
        if len(pending)!=1 or pending[0] not in state['results']:return 'not_settled'
        step=next(s for s in state['requested_steps'] if s['key']==pending[0])
        if step['task']!='activity.signin':return 'not_settled'
        checked=review_empty_signin(root,receipt,state,pending[0])
        if not checked:return 'not_settled'
        atomic_json(d/'remainder'/'signin_readback.json',checked)
    steps=state['requested_steps']
    shop=[s for s in steps if s['task']=='activity.finite_store']
    if len(shop)!=1 or shop[0]['inputs']['source_run_id']!=source or steps[-1]['task']!='daily.collect':
        return 'wrong_scope'
    results=state['results']
    store=results[shop[0]['key']]
    if store['status']=='succeeded':
        paid=store_feedback(root/'outputs',rid) or {}
        if paid.get('status')!='purchase_verified' or paid!=store['data'].get('reviewed'):
            return 'payment_not_verified'
    elif store['status']!='skipped' or not store['data'].get('skip_verified'):return 'payment_not_verified'
    rows={r['task']:r for r in results.values()}
    if 'closed_source' in shop[0]['inputs']:
        if set(rows)!={'activity.finite_store','daily.collect'}:return 'wrong_scope'
        linked=read_message(root/'outputs/daily_event_extras'/rid/'verified_predecessor.json')
        if not linked or linked!=reviewed_chain(root,shop[0]['inputs']):return 'unverified_predecessor'
        checked=linked.get('signin')
        farm=linked['farm']
        balance=farm['funded']['final_balance']
        reward_detail=linked['rewards']
    else:
        if not {'activity.farm','activity.rewards','daily.collect'} <= rows.keys():return 'wrong_scope'
        farm=rows['activity.farm']['data']
        if (farm.get('final_balance') or {}).get('verified') is not True:return 'missing_farm_evidence'
        balance=farm['final_balance']['value']
        reward_detail=rows['activity.rewards']['detail']
    if (farm.get('event')!=shop[0]['inputs']['event']
            or (farm.get('funded') or {}).get('status')!='below_unit_cost'):return 'missing_farm_evidence'
    batches=farm['funded']['batches']
    count=sum(b.get('actual_runs',0) for b in batches)
    total=sum(b.get('sanity_consumed',0) for b in batches)
    if not count or total!=count*farm['unit_cost']:return 'farm_amount_unverified'
    message='\n'.join(['活动续办　'+farm['event'],f"作战　{farm['stage']} × {count}，消耗 {total} 理智",
        f"刷后理智　{balance}",reward_detail,store['detail'],
        *(['两帧首页未见签到入口，未领取'] if checked else []),
        rows['daily.collect']['detail'] if rows['daily.collect']['data'].get('collection_reused') else '新增待办已收取',
        '游戏、MAA 和模拟器已关闭。'])
    title='明日方舟：本轮活动续办完成'
    note=dict(source_run=source,run_id=rid,receipt=str(receipt),title=title,message=message)
    atomic_json(d/'remainder'/'verified_result.json',note)
    try:
        with (d/'claimed.json').open('x',encoding='utf8') as f:json.dump(dict(run_id=source,continuation=rid,turn=turn),f)
    except FileExistsError:return 'already_claimed'
    return 'visible' if deliver(note,(title,message,'verified')) else 'visibility_unverified_no_retry'
