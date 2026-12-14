"""Expose first-use review as an execution step, without authorising a purchase."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
from unittest.mock import patch


def continuation(folder,source,i,task):
    """Read only an explicitly linked attempt. Same account, season, stock epoch and exact shop required."""
    link=folder/'supervised_continuation.json'
    if not link.is_file():return None
    spec=json.loads(link.read_bytes());rid=spec.get('run_id')
    if (spec.get('source_run_id')!=source['run_id'] or type(spec.get('source_step')) is not int or
            spec['source_step']!=i or not isinstance(rid,str) or not re.fullmatch(r'[\w-]{1,120}',rid) or rid==source['run_id']):return None
    path=folder.parent/rid/'plan.json'
    if not path.is_file():return None
    target=json.loads(path.read_bytes());step=spec.get('step')
    if (target.get('run_id')!=rid or target.get('account_scope')!=source['account_scope'] or
            target.get('event')!=source.get('event') or type(step) is not int or not 0<=step<len(target.get('tasks',[]))):
        return None
    other=target['tasks'][step];a=task['identity'];b=other.get('identity') or {}
    if (other.get('id')!=task['id'] or other.get('finite_only') is not True or not task.get('stock_epoch') or
            other.get('stock_epoch')!=task['stock_epoch'] or any(not a.get(k) or a[k]!=b.get(k) for k in ('name','currency','closes'))):return None
    rows=[r for r in target.get('results',[]) if r.get('id')==task['id']]
    settled=len(rows)==1 and rows[0].get('status') in ('effect_verified','verified_skip')
    return path,step,settled


def _purchase(path,step):
    """A GUI return isn't a receipt. Read the same step's audited basket and debit."""
    packet=json.loads(path.read_bytes());task=packet['tasks'][step]
    records=[r for r in packet.get('results',[]) if r.get('id')==task['id']]
    if len(records)!=1 or records[0].get('status')!='effect_verified':return None
    folder=path.parent/f'step-{step}';proof=folder/'payment_resolution.json'
    if not proof.is_file():return None
    row=json.loads(proof.read_bytes());effect=records[0].get('verified_effect') or {}
    if (packet.get('run_id')!=path.parent.name or row.get('run_id')!=packet['run_id'] or
            row.get('status')!='finite_purchase_verified' or row.get('verified_effect')!=effect or
            effect.get('kind')!='finite_purchase' or effect.get('currency')!=task['identity']['currency']):return None
    before,after=effect.get('before'),effect.get('after')
    items=effect.get('items',[effect])
    if (type(before)!=int or type(after)!=int or not 0<=after<before or not isinstance(items,list) or
            not all(isinstance(b,dict) and b.get('limited') is True and b.get('item') and
                    all(type(b.get(k))==int and b[k]>0 for k in ('quantity','unit_cost')) for b in items) or
            sum(b['quantity']*b['unit_cost'] for b in items)!=before-after):return None
    text=f"{task['identity']['name']}：已兑有限商品，{effect['currency']} {before} → {after}（实付 {before-after}）。"
    return dict(status='purchase_verified',summary=text,items=[dict(item=b['item'],quantity=b['quantity']) for b in items],
                evidence=str(proof),run_id=packet['run_id'])


def cleared_prior_payment(folder, packet, step, task, record):
    """A prior debit is settled; this distinct current purchase is still pending."""
    if record.get('status')!='prior_payment_needs_readback' or record.get('submitted') is not False:
        return None
    original=record.get('original') or {}
    if original.get('status')!='submission_unsettled' or not original.get('step'):
        return None
    from event_shop_settlement_v1 import store_lock
    try:
        current=folder/f'step-{step}'
        if (current/'action.json').exists() or (current/'payment_resolution.json').exists():
            return None
        source=Path(original['step']).resolve(strict=True)
        if source.parent.parent!=folder.parent.resolve() or source.parent==folder.resolve():
            return None
        index=re.fullmatch(r'step-(\d+)',source.name)
        if not index:
            return None
        path=source.parent/'plan.json'
        prior=json.loads(path.read_bytes())
        other=prior['tasks'][int(index[1])]
        if (prior.get('backend')!='MAA.exe' or prior.get('account_scope')!=packet['account_scope']
                or prior.get('event')!=packet['event'] or other.get('kind')!='event_store'
                or other.get('id')!=task['id'] or other.get('finite_only') is not True
                or not task.get('stock_epoch') or other.get('stock_epoch')!=task['stock_epoch']
                or any(not task['identity'].get(k) or other['identity'].get(k)!=task['identity'][k]
                       for k in ('name','currency','closes'))):
            return None
        lock,_=store_lock(current)
        old_lock,_=store_lock(source)
        if old_lock!=lock or lock.exists():
            return None
        return _purchase(path,int(index[1]))
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError):
        return None


def store_feedback(outputs,run_id):
    if not isinstance(run_id,str) or not re.fullmatch(r'[\w-]{1,120}',run_id):return None
    p=Path(outputs)/'daily_event_extras'/run_id/'plan.json'
    if not p.is_file():return None
    try:
        packet=json.loads(p.read_bytes())
        if packet.get('run_id')!=run_id or packet.get('backend')!='MAA.exe' or not packet.get('account_scope') or packet['account_scope'].startswith('run:'):return None
        for i,task in enumerate(packet.get('tasks',[])):
            if task.get('id')!='SS@Store@Begin' or task.get('kind')!='event_store' or task.get('finite_only') is not True:continue
            identity=task.get('identity') or {}
            if not identity.get('name') or not identity.get('currency'):continue
            rows=[r for r in packet.get('results',[]) if r.get('id')==task['id']]
            if len(rows)!=1:continue
            state=rows[0].get('status')
            if state not in ('prepared','queue_not_idle','effect_verified','requires_supervised_first_run','needs_review','balance_unverified',
                             'gui_submitted_effect_pending','prior_payment_needs_readback','submission_unknown'):continue
            cleared=cleared_prior_payment(p.parent,packet,i,task,rows[0])
            if cleared and not (p.parent/'supervised_continuation.json').exists():
                return dict(event_id=f'{run_id}:store:{i}:current_pending',event='needs_execution_ai',
                            responsible='execution_ai',action='verify_store',plan_step=i,step=identity['name'],
                            status='prior_payment_verified_current_store_pending',prior_purchase=cleared,
                            current_purchase_submitted=False,evidence=str(p),currency=identity['currency'],
                            next='原付款已对账；本次仍未购买。只用已授权的当前商店入口实读余额和有限库存，不重提原单、不重开已结束的日常。')
            linked=continuation(p.parent,packet,i,task)
            if linked is None and (p.parent/'supervised_continuation.json').exists():
                return dict(event_id=f'{run_id}:store:{i}:link',event='needs_execution_ai',responsible='execution_ai',action='readback_only',plan_step=i,step=identity['name'],
                            evidence=str(p),currency=identity['currency'],next='续办记录与原计划不符，先核对原回执，不重新提交购买')
            target,step,settled=linked or (p,i,False)
            if settled or state=='effect_verified':
                paid=_purchase(target,step)
                if paid:return paid
                if settled and any(r.get('status')=='verified_skip' and r.get('id')==task['id'] for r in json.loads(target.read_bytes()).get('results',[])):continue
            journal=target.parent/f'step-{step}'/'action.json'
            if (linked and cleared and not journal.exists()
                    and not journal.with_name('payment_resolution.json').exists()):
                # A reconciled old debit is not evidence of a new submission.
                # A linked attempt may itself carry an unresolved state, so keep that protection.
                current=[r.get('status') for r in json.loads(target.read_bytes()).get('results',[]) if r.get('id')==task['id']]
                if not current or (len(current)==1 and current[0] in ('pending','needs_review','requires_supervised_first_run','balance_unverified')):
                    return dict(event_id=f'{run_id}:store:{i}:current_pending',event='needs_execution_ai',
                                responsible='execution_ai',action='verify_store',plan_step=step,step=identity['name'],
                                status='prior_payment_verified_current_store_pending',prior_purchase=cleared,
                                current_purchase_submitted=False,evidence=str(target),currency=identity['currency'],
                                next='前次付款已对账；本轮商店尚未提交。继续当前已关联的有限库存步骤，不重复支付、不重跑日常。')
            readback=settled or journal.exists() or state in ('effect_verified','prior_payment_needs_readback','submission_unknown','gui_submitted_effect_pending')
            if state in ('prepared','queue_not_idle') or rows[0].get('submitted') is True:
                from event_shop_settlement_v1 import store_lock
                try:
                    locked=store_lock(journal.parent)[0].exists()
                except (KeyError,ValueError,OSError,TypeError,IndexError):
                    locked=True
                readback=(readback or locked or rows[0].get('submitted') is not False
                          or journal.with_name('payment_resolution.json').exists())
            return dict(event_id=f'{run_id}:store:{i}'+(':readback' if readback else ''),event='needs_execution_ai',
                        responsible='execution_ai',action='readback_only' if readback else 'verify_store',plan_step=step,step=identity['name'],evidence=str(target),
                        currency=identity['currency'],next=('只对原计划、支付记录和库存核账，不重发' if readback
                        else '由原执行对话在安全点核同一账号、商店、币种和有限库存，再按本期计划办理。不可与在跑的 MAA 队列并开；不重打关卡。'))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return None  # malformed plans never authorise a store action
    return None


def review_notice(outputs,run_id):
    result=store_feedback(outputs,run_id)
    return result if result and result.get('event') else None


def report_addendum(plan_path,step):
    """Write a derived note beside the daily reports, never mutate the original daily."""
    path=Path(plan_path).resolve()
    if path.name!='plan.json' or path.parent.parent.name!='daily_event_extras':return None
    packet=json.loads(path.read_bytes())
    if type(step)!=int or not 0<=step<len(packet['tasks']):return None
    task=packet['tasks'][step]
    if task.get('kind')!='event_store':return None
    receipt=_purchase(path,step)
    if not receipt:return None
    row=next(r for r in packet['results'] if r['id']==task['id'])
    run=row['verified_effect'].get('predecessor_run_id') or packet['run_id']
    if not isinstance(run,str) or not re.fullmatch(r'daily-\d{8}-[\w-]+',run):return None
    outputs=path.parents[2]
    if store_feedback(outputs,run)!=receipt:return None  # never attach by date alone
    out=outputs/f'daily_report_{run}.store.md'
    body=('## 活动商店结算\n\n'+receipt['summary']+'\n\n'+
          '、'.join(f"{b['item']} ×{b['quantity']}" for b in receipt['items'])+
          '。\n\n仅确认上述兑换，不代表全店售罄或整日日常完成。\n')
    if not out.is_file() or out.read_text(encoding='utf8')!=body:
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(mode='w',dir=outputs,encoding='utf8',delete=False) as f:
            f.write(body)
        Path(f.name).replace(out)
    return out


def resume_current_store(port,run):
    """Only the active one-store plan may re-enter after a prior day's debit clears."""
    from datetime import datetime
    from daily_event_toolbox_v1 import CN, task_packet
    from ark_host.cooperation_v1 import atomic_json,read_message
    import event_toolbox_gui_v1 as gui
    if not getattr(port,'OUTPUT_DIR',None) or not isinstance(run,str) or not re.fullmatch(r'[0-9A-Za-z_-]{1,120}',run):
        return None
    outs=Path(port.OUTPUT_DIR)
    out=outs/'daily_event_extras'/run/'plan.json'
    prior=read_message(out)
    tasks,results=prior.get('tasks',[]),prior.get('results',[])
    if (prior.get('run_id')!=run or prior.get('backend')!='MAA.exe' or len(tasks)!=1 or len(results)!=1
            or (out.parent/'supervised_continuation.json').exists()):
        return None
    m=read_message(outs/'run_manifests'/(run+'.json'))
    if (m.get('run_id')!=run or m.get('status')!='running' or m.get('finished_at')
            or getattr(port,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is not True):
        return None
    task,old=tasks[0],results[0]
    if (task.get('id')!='SS@Store@Begin' or task.get('kind')!='event_store'
            or task.get('finite_only') is not True or old.get('id')!=task['id']
            or not cleared_prior_payment(out.parent,prior,0,task,old)):
        return None
    current=task_packet(port,run,datetime.now(CN))
    if (not current or current.get('event')!=prior.get('event') or current.get('tasks')!=tasks
            or current.get('account_scope')!=prior.get('account_scope')):
        return None
    approved=read_message(out.parent.parent/'accepted'/(task['flow_sha256']+'.json'))
    if (approved.get('status')!='effect_verified' or approved.get('id')!=task['id']
            or approved.get('flow_sha256')!=task['flow_sha256']):
        return None
    progress=read_message(out.parent.parent/'completed'/(task['progress_key']+'.json'))
    if progress.get('progress_key')==task['progress_key'] and progress.get('scope_complete') is True:
        row=dict(id=task['id'],status='verified_skip',source=progress['run_id'])
    else:
        row=dict(gui.attempt(port,out.parent/'step-0',prior['event'],task),id=task['id'])
    next_status='verified_skip' if row['status']=='verified_skip' else 'needs_effect_review'
    atomic_json(out,dict(prior,results=[row],status=next_status))
    summary=port._RUN_SUMMARY['event_toolbox_tail']=dict(status=next_status,evidence=str(out),event=prior['event'])
    if (row.get('submitted') is not False and row.get('gui_pid')
            and (row.get('native_return')!='completed' or port._maa_task_queue_running() is not False)):
        summary['status']='needs_owner_reconciliation'
        return False
    return True


@contextmanager
def boundary(app,run_id):
    import daily_event_toolbox_v1 as box
    existing=box.stage
    def stage(port,rid):
        from starlight_store_close_v1 import collect_new,settle
        with collect_new() as orders:
            result=resume_current_store(port,rid)
            if result is None:result=existing(port,rid)
        for folder,task,raw in orders:
            try:
                settle(port,folder,task,raw)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                port.log('商店收尾需核对原回执：'+str(exc)+'；不重新提交','WARN')
            if json.loads((folder.parent/'plan.json').read_bytes()).get('status')=='effect_verified':
                port._RUN_SUMMARY['event_toolbox_tail']['status']='effect_verified'
        if getattr(port,'OUTPUT_DIR',None):
            note=review_notice(port.OUTPUT_DIR,rid)
            if note:
                port._RUN_SUMMARY.setdefault('event_toolbox_tail',{})['execution_notice']=note
                print('ARK_NEEDS_ATTENTION '+json.dumps(note,ensure_ascii=False),flush=True)
        return result
    from starlight_store_route_v1 import boundary as store_route
    with patch.object(box,'stage',stage),box.boundary(app,run_id),store_route(run_id):yield
