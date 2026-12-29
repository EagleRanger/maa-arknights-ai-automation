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
    if effect.get('kind')=='infinite_material':
        from event_infinite_store_v1 import payment
        if row.get('verified_effect')!=effect:return None
        return payment(path,step)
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


def _staged_skip(plan,record,folder):
    """Read a sealed zero-debit proof. Do not clear other steps or open another offer."""
    from hashlib import sha256
    from event_shop_settlement_v1 import store_lock
    folder=Path(folder).resolve()
    proof=folder/'payment_resolution.json'
    from event_shop_settlement_v1 import store_index
    if not proof.is_file() or store_index(folder,plan) is None:return None
    if (folder.parent/'supervised_continuation.json').exists():return None
    payment=json.loads(proof.read_bytes())
    if payment.get('reason')=='finite_scan_only':
        from starlight_store_close_v1 import scan_only
        if not scan_only(folder):return None
        return dict(status='no_debit_verified',summary=(
            f"{payment['identity']['name']}：本次扫描无成交，{payment['currency']}余额 {payment['after']}，未扣款。"),
            items=[],run_id=plan['run_id'],evidence=str(proof))
    if payment.get('status')!='verified_no_debit' or payment.get('reason')!='underfunded_staged_offer':return None
    lock,task=store_lock(folder)
    if lock.exists() and json.loads(lock.read_bytes()).get('step')==str(folder):return None
    raw=json.loads((folder/'action.json').read_bytes())
    if (record.get('status') not in ('verified_skip','gui_submitted_effect_pending')
        or payment.get('run_id')!=plan['run_id'] or payment.get('currency')!=task['identity']['currency']
        or payment.get('items')!=[] or payment.get('total_spent')!=0
        or payment.get('whole_store_empty') is not False or not payment.get('item')
        or not (0<=payment['before']==payment['after']<payment['price'])
        or raw.get('taskid')!=payment.get('taskid') or raw.get('gui_pid')!=payment.get('gui_pid')
        or raw.get('native_return')!='completed' or not raw.get('native_started') or not raw.get('submitted')
        or raw.get('node_counts')!={'Purchase':1} or raw.get('trace_truncated')
        or raw.get('node')!=task['id'] or any(raw.get(k)!=record.get(k) for k in ('taskid','before','after','gui_pid'))
        or [k for k,v in raw.get('store_trace',[])]!=['ClickItem','Purchase','Underfunded']):return None
    files=[Path(raw[k]).resolve() for k in ('before','after')]+[folder/'staged_offer_recheck.png']
    if (any(p.parent!=folder for p in files) or len(set(files))!=3 or
            payment.get('evidence')!=[sha256(p.read_bytes()).hexdigest() for p in files]):return None
    text=f"{task['identity']['name']}：{payment['item']}需要{payment['price']}，余额{payment['after']}，本次未成交、未扣款。"
    return dict(status='no_debit_verified',summary=text,items=[],run_id=plan['run_id'],evidence=str(proof))


def exchange_for_day(outputs,run_id,*,declared=None):
    """Read the second shop independently. Missing, mixed and unknown never become a success."""
    from ark_host.cooperation_v1 import read_message
    from event_shop_settlement_v1 import store_lock,store_index
    if not isinstance(run_id,str) or not re.fullmatch(r'[\w-]{1,120}',run_id):return
    base=Path(outputs)/'daily_event_extras'
    child=run_id+'-exchange'
    path=base/child/'plan.json'
    if not path.exists() and declared is None:return
    def pending(reason):
        return dict(event_id=child+':store:readback',event='needs_execution_ai',responsible='execution_ai',
            action='readback_only',status='exchange_pending',plan_step=0,step='上一期活动商店',exchange_run=child,
            evidence=str(path),reason=reason,next='只核上一期的任务、余额与原始付款；不要再买或重跑日常。')
    try:
        if path.resolve()!=base.resolve()/child/'plan.json':return pending('path_mismatch')
        if declared is not None and (not isinstance(declared,dict) or
                Path(declared.get('evidence','')).resolve()!=path.resolve()):
            return pending('evidence_mismatch')
        primary=read_message(base/run_id/'plan.json')
        packet=read_message(path)
        scope=packet.get('exchange') or {}
        account=primary.get('account_scope')
        if (not account or account.startswith('run:') or packet.get('account_scope')!=account
                or scope.get('account')!=account or primary.get('run_id')!=run_id
                or packet.get('parent_daily')!=run_id or packet.get('run_id')!=child
                or not packet.get('event') or scope.get('event')!=packet['event']
                or packet['event']==primary.get('event') or packet.get('backend')!='MAA.exe'):
            return pending('exchange_identity')
        folder=path.parent/'step-0'
        if store_index(folder,packet)!=0:return pending('exchange_step')
        lock,task=store_lock(folder)
        if (task.get('exchange_window') is not True or task.get('finite_only') is not True
                or not scope.get('stock') or scope['stock']!=task.get('progress_key')
                or scope.get('closes')!=task['identity']['closes'] or lock.exists()):
            return pending('exchange_stock_or_lock')
        if (packet.get('earned_rewards') or {}).get('status')!='verified':return pending('unconfirmed_rewards')
        if packet.get('status') not in ('effect_verified','verified_skip'):return pending('exchange_unsettled')
        result=_single_store(outputs,child)
        if result and result.get('status') in ('no_debit_verified','purchase_verified'):return result
        row=packet['results'][0]
        if not (folder/'action.json').exists() and row.get('submitted') is False and (
                (row.get('status')=='account_budget_not_enabled' and scope.get('spending') is False)
                or (row.get('status')=='verified_skip' and row.get('reason') in ('no_event_currency','no_affordable_offer')
                    and (row.get('return_home') or {}).get('status')=='home_verified')):
            return dict(status='verified_skip',run_id=child,summary=packet['event']+'：上期商店本轮未付款。')
        return pending('exchange_proof')
    except (ValueError,TypeError,KeyError,OSError,AttributeError,IndexError):
        return pending('unreadable_exchange')

def daily_store_feedback(outputs,run_id,*,reports):
    if not any('exchange_tail' in (((r or {}).get('run_summary') or {}).get('event_toolbox_tail') or {})
               for r in reports):
        return store_feedback(outputs,run_id)
    return store_feedback(outputs,run_id,reports=reports)


def store_feedback(outputs,run_id,*,reports=()):
    """Resolve every declared obligation, even if the linked plan was lost."""
    main=_single_store(outputs,run_id)
    links=[]
    for report in reports:
        tail=((report or {}).get('run_summary') or {}).get('event_toolbox_tail') or {}
        if 'exchange_tail' in tail:
            link=tail['exchange_tail'] or {}
            if link not in links:links.append(link)
    for link in links or [None]:
        other=exchange_for_day(outputs,run_id,declared=link)
        if other and other.get('event'):break
    if not other:return main
    if other.get('event'):
        if main and main.get('event') and main.get('action')=='readback_only':return main
        return other
    if main and main.get('event'):return main
    if not main:return other if other['status']!='verified_skip' else None
    return dict(main,exchange_result=other,summary=main['summary']+' '+other['summary'])


def _other_payment_owner(lock,checked):
    """Explain a historical cross-day lock without treating it as a new order."""
    from ark_host.cooperation_v1 import read_message
    from event_shop_settlement_v1 import store_lock
    try:
        saved=read_message(lock)
        if saved.get('status')!='submission_unsettled':return None
        folder=Path(saved['step'])
        area=lock.parent.parent.resolve()
        if (not folder.is_absolute() or folder.resolve()!=folder or folder.parent.parent!=area
                or folder==checked.resolve() or not re.fullmatch(r'[\w-]{1,120}',folder.parent.name)
                or not re.fullmatch(r'step-\d+',folder.name)):return None
        for name in (folder/'action.json',folder.parent/'plan.json'):
            if not name.is_file() or name.resolve()!=name:return None
        target,task=store_lock(folder)
        if (target!=lock or task.get('id')!='SS@Store@Begin'
                or (folder/'payment_resolution.json').exists()):return None
        return dict(run_id=folder.parent.name,step=int(folder.name.split('-')[1]),
                    evidence=str(folder/'action.json'))
    except (KeyError,TypeError,ValueError,IndexError,AttributeError,OSError):
        return None


def _single_store(outputs,run_id):
    if not isinstance(run_id,str) or not re.fullmatch(r'[\w-]{1,120}',run_id):return None
    p=Path(outputs)/'daily_event_extras'/run_id/'plan.json'
    if not p.is_file():return None
    try:
        packet=json.loads(p.read_bytes())
        request=packet.get('decision_request') or {}
        if (packet.get('run_id')==run_id and packet.get('backend')=='MAA.exe'
                and packet.get('status') in ('needs_identity_readback','needs_review')
                and not packet.get('results') and request.get('event')==packet.get('event')
                and request.get('kind')=='event_identity_or_board'
                and re.fullmatch('[a-f0-9]{64}',str(request.get('request_key')))
                and isinstance(request.get('required'),list) and request['required']
                and not any(p.parent.glob('step-*/action.json'))):
            return dict(event_id=run_id+':identity:'+request['request_key'][:16],
                        action='identify_event',event='needs_execution_ai',responsible='execution_ai',
                        status='readback_required',step=packet.get('event'),plan_step=0,
                        required=request['required'][:5],reason=request.get('reason'),evidence=str(p),
                        next='只核原活动缺失字段；不猜币种、不提交付款或战斗。')
        if packet.get('run_id')!=run_id or packet.get('backend')!='MAA.exe' or not packet.get('account_scope') or packet['account_scope'].startswith('run:'):return None
        for i,task in enumerate(packet.get('tasks',[])):
            if task.get('id')!='SS@Store@Begin' or task.get('kind')!='event_store' or task.get('finite_only') is not True:continue
            identity=task.get('identity') or {}
            if not identity.get('name') or not identity.get('currency'):continue
            rows=[r for r in packet.get('results',[]) if r.get('id')==task['id']]
            if len(rows)!=1:continue
            state=rows[0].get('status')
            if state in ('gui_submitted_effect_pending','verified_skip'):
                no_debit=_staged_skip(packet,rows[0],p.parent/f'step-{i}')
                if no_debit:return no_debit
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
            origin=None
            if state in ('prepared','queue_not_idle') or rows[0].get('submitted') is True:
                from event_shop_settlement_v1 import store_lock
                try:
                    lock=store_lock(journal.parent)[0]
                    locked=lock.exists()
                    if locked and not journal.exists() and rows[0].get('submitted') is False:
                        origin=_other_payment_owner(lock,journal.parent)
                except (KeyError,ValueError,OSError,TypeError,IndexError):
                    locked=True
                readback=(readback or locked or rows[0].get('submitted') is not False
                          or journal.with_name('payment_resolution.json').exists())
            if origin:
                return dict(event_id=f'{run_id}:store:{i}:readback',event='needs_execution_ai',action='readback_only',
                            responsible='execution_ai',plan_step=step,step=identity['name'],currency=identity['currency'],
                            payment_origin=origin,evidence=str(target),current_purchase_submitted=False,
                            next='本轮未付款。只核关联的原提交 '+origin['run_id']+'，不得重买。')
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
    if not receipt:
        run=packet.get('run_id')
        if not isinstance(run,str) or not re.fullmatch(r'daily-\d{8}-[\w-]+',run):return None
        receipt=store_feedback(path.parents[2],run) or {}
        if receipt.get('status')!='no_debit_verified':return None
        out=path.parents[2]/f'daily_report_{run}.store.md'
        body='## 活动商店结算\n\n'+receipt['summary']+'\n\n仅代表本次未扣款，不代表全店售罄。\n'
        if not out.exists():
            with out.open('x',encoding='utf8') as f:f.write(body)
        return out
    row=next(r for r in packet['results'] if r['id']==task['id'])
    run=row['verified_effect'].get('predecessor_run_id') or packet['run_id']
    if not isinstance(run,str) or not re.fullmatch(r'daily-\d{8}-[\w-]+',run):return None
    outputs=path.parents[2]
    if _single_store(outputs,run)!=receipt:return None  # never attach by date alone
    out=outputs/f'daily_report_{run}.store.md'
    body=('## 活动商店结算\n\n'+receipt['summary']+'\n\n'+
          '、'.join(f"{b['item']} ×{b['quantity']*b.get('pack',1)}" for b in receipt['items'])+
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
    from daily_event_toolbox_v1 import CN, task_packet, daily_step_result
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
    from event_store_compat_v1 import admitted
    if not admitted(out.parent.parent,task,current):
        return None
    progress=read_message(out.parent.parent/'completed'/(task['progress_key']+'.json'))
    from event_infinite_store_v1 import dispatch
    pool=dispatch(port,out.parent/'step-0',prior['event'],task,prior_cleared=True)
    if pool is not None:
        row=daily_step_result(task,pool)
    elif progress.get('progress_key')==task['progress_key'] and progress.get('scope_complete') is True:
        row=dict(id=task['id'],status='verified_skip',source=progress['run_id'])
    else:
        row=daily_step_result(task,gui.attempt(port,out.parent/'step-0',prior['event'],task))
    next_status=row['status'] if row['status'] in ('verified_skip','effect_verified') else 'needs_effect_review'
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
        with collect_new(defer_basket=True) as orders:
            result=resume_current_store(port,rid)
            if result is None:result=existing(port,rid)
        for folder,task,raw,observed in orders:
            try:
                settle(port,folder,task,raw,observed)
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
