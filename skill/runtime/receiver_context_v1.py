"""One-install recovery. Read original receipts only; no game or inter-chat transport."""
from datetime import datetime,timedelta,timezone
import importlib.util
import os,re

import receiver_setup_v1 as setup
from ark_host.cooperation_v1 import atomic_json,read_message

DAY='runtime_state/current_daily.json'
OWNER='runtime_state/public_receiver_owner.json'
CN=timezone(timedelta(hours=8))


def integration(root):
    """Only an explicitly paired and integrity-checked local add-on can extend the CLI."""
    binding=read_message(root/setup.BINDING)
    if 'local_project' not in binding:return None
    name='receiver_project_route_v1.py'
    manifest=root/'SOURCE_MANIFEST.json'
    rows=[x for x in read_message(manifest).get('files',[]) if x['path']==name]
    path=setup.local(root,name)
    if (not binding['local_project'] or setup.sha(manifest)!=binding.get('source_manifest_sha256')
            or len(rows)!=1 or not path.is_file() or setup.sha(path)!=rows[0]['sha256'].upper()):
        raise ValueError('该目录含其他安装的配对信息。保留数据，核对原安装；新玩家请解压干净的完整包。')
    spec=importlib.util.spec_from_file_location('_local_route',path)
    adapter=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    return adapter


def day(now=None):
    return ((now or datetime.now(CN)).astimezone(CN)-timedelta(hours=4)).date().isoformat()


def remember(root,data,run):
    if not re.fullmatch(r'daily-[\w-]+',run):raise ValueError('日常编号不合法')
    record=dict(run_id=run,controller_pid=os.getpid(),account_key=data['account_key'],
                game_package=data['game_package'],game_day=day())
    atomic_json(root/DAY,record)
    data['_daily_run']=record


def free_visit(app,run_id,folder):
    """A boundary operation inside the current owner. No rotation or new queue."""
    from unittest.mock import patch
    from daily_base_notifications_v3 import collect
    from task_axis_v1 import verified_free_collection
    folder.mkdir(parents=True,exist_ok=True)
    proof=folder/'receipt.json'
    if (app._RUN_SUMMARY.get('page_attention') or {}).get('blocks_daily',False):
        return dict(ok=False)
    if app._maa_task_queue_running() is not False or not app.goto_main_menu():return dict(ok=False)
    try:(folder/'claim').open('x').close()
    except FileExistsError:
        old=read_message(proof)
        if (old.get('owner')==run_id and old.get('status')=='verified'
                and old.get('ok') is True and old.get('returned_home') is True
                and verified_free_collection(old.get('collection'))):
            return old
        return dict(ok=False,status='needs_review')
    atomic_json(proof,dict(owner=run_id,status='collecting',ok=False))
    with patch.object(app,'_evening_free_panel',True,create=True):
        note=collect(app,claim_tasks=False)
    ok=verified_free_collection(note)
    result=dict(owner=run_id,ok=ok,returned_home=note.get('home_verified') is True,
                status='verified' if ok else 'needs_review',collection=note)
    atomic_json(proof,result)
    return result


def daily_status(root,record,alive):
    from executor_result_notice_v1 import folder
    from executor_turn_end_v1 import daily_outcome
    run=record['run_id']
    if not re.fullmatch(r'daily-[\w-]+',run):raise ValueError('日常编号不合法')
    out=root/'outputs'
    evidence=out/'run_manifests'/(run+'.json')
    manifest=read_message(evidence)
    d=folder(root,run)
    row=dict(kind='daily',run_id=run,game_day=record.get('game_day'),game_actions=0,
             evidence=str(evidence),business_complete=False,cleanup_verified=False)
    if manifest and manifest.get('run_id')!=run:raise ValueError('日常记录编号冲突，不重新启动')
    live=alive(record.get('controller_pid'))
    if not manifest.get('finished_at'):
        cp=d.parent/'checkpoint.json';state=read_message(cp)
        if live is not True:return dict(row,status='owner_unverified',next_action='reconcile_only')
        if state.get('status')=='waiting_for_ai':
            if state.get('run_id')!=run or state.get('controller_pid')!=record['controller_pid']:
                return dict(row,status='checkpoint_mismatch',next_action='reconcile_only')
            from tools.ark_cooperation_control import brief
            change=(state.get('cooperation') or {}).get('maa_update')
            if change:row['maa_update']=change
            return dict(row,status='waiting_for_ai',checkpoint=str(cp),
                        attention=brief(cp.parent,run,state,alive),next_action='review_current_scene')
        return dict(row,status='running',next_action='wait')
    outcome,shop=daily_outcome(root,run,manifest)
    paid=shop.get('status')=='purchase_verified'
    clean=outcome['cleanup_verified']
    complete=outcome['business_complete']
    if 'verified_supplement' in outcome:row['verified_supplement']=outcome['verified_supplement']
    notice=read_message(d/'turn_end_result.json').get('status')
    if not notice:
        notice=('claimed' if (d/'claimed.json').exists() else
                'waiting_for_turn' if (d/'observer_ready.json').exists() else 'chat_summary')
    summary=manifest.get('run_summary') or {}
    if summary.get('maa_update_notice'):row['maa_update']=summary['maa_update_notice']
    farm=(summary.get('event') or {}).get('farm') or {}
    result={k:farm[k] for k in ('stage','status','actual_runs','sanity_consumed') if k in farm}
    action=('readback_only' if shop.get('action')=='readback_only' else
            'identify_event' if shop.get('action')=='identify_event' else
            'verify_cleanup' if not clean else 'report' if complete else 'review_remaining')
    if action=='identify_event':
        row.update(required=shop['required'],event_id=shop['event_id'],plan=shop['evidence'])
    store=shop.get('summary') or shop.get('next')
    if paid and shop.get('items') and not all('pack' in x for x in shop['items']):
        # Infinite material summaries already report the actual item count.
        from collections import Counter
        counts=Counter()
        for item in shop['items']:counts[item['item']]+=item['quantity']*item.get('pack',1)
        store=(store or '')+' 已兑换：'+'、'.join(f'{k} ×{v}' for k,v in counts.items())+'。'
    elif shop.get('action')=='readback_only':
        store=f"{shop.get('step') or '活动商店'}：付款结果待核对，只查原记录，不重复购买。"
    elif not shop:
        plan=read_message(out/'daily_event_extras'/run/'plan.json')
        if plan.get('run_id')==run:
            for line in plan.get('results') or []:
                if line.get('id')!='SS@Store@Begin':continue
                if (line.get('status')=='verified_skip' and line.get('reason')=='no_event_currency'
                        and line.get('submitted') is False):
                    store='活动币余额为 0，本次未兑换，不代表商店已清空。'
                elif line.get('status')=='account_budget_not_enabled' or (
                        line.get('status')=='verified_skip' and line.get('submitted') is False
                        and line.get('reason')=='account_budget_not_enabled'):
                    store='按你的设置只领免费奖励，不花活动币。'
                elif (line.get('status')=='verified_skip' and line.get('submitted') is False
                        and line.get('reason')=='no_affordable_offer'):
                    stop=line.get('stop') or {}
                    balance,price=stop.get('before'),stop.get('minimum_eligible_price')
                    if type(balance) is int and type(price) is int and 0<=balance<price:
                        store=f"剩余 {balance} 枚活动币，当前可换商品最低 {price} 枚，已保留余额。"
                    else:
                        store='没有符合当前兑换规则且买得起的商品，已保留活动币。'
    status='completed' if complete and clean else manifest.get('status')
    if status=='completed' and not (complete and clean):status='partial_or_blocked'
    return dict(row,status=status,manifest_status=manifest.get('status'),business_complete=complete,cleanup_verified=clean,
                next_action=action,store=store,result_channel=notice,
                activity=result,remaining=manifest.get('unfinished_steps') or manifest.get('remaining') or [])


def current(root,*,alive=None):
    result=_current(root,alive=alive)
    binding=read_message(root/setup.BINDING)
    if binding.get('profile_sha256'):
        profile=setup.bound_profile(root,binding)
        if profile.is_file() and setup.sha(profile)==binding['profile_sha256']:
            from receiver_habits_v2 import summary,experience
            data=setup.read(profile)
            if data.get('account_key')==binding.get('account_key'):
                result['habits']=summary(root,data)
                if not result.get('in_flight') and result.get('status')!='running':
                    hints=experience(root,data,3 if result['habits']['report']=='detail' else 1)
                    if hints:result['history_only_not_authorization']=hints
    return result


def legacy_daily(root,data,target,*,now=None):
    """Old installs have receipts but no current pointer. Never pick a run by mtime alone."""
    now=(now or datetime.now(CN)).astimezone(CN)
    start=(now-timedelta(hours=4)).replace(hour=4,minute=0,second=0,microsecond=0)
    folder=root/'outputs/run_manifests'
    for p in sorted({f for d in (start,now) for f in folder.glob('daily-'+d.strftime('%Y%m%d')+'-*.json')},reverse=True):
        m=read_message(p)
        if not m:
            raise ValueError('旧日报不可读，保留原运行先核对：'+p.name)
        if (m.get('run_id')!=p.stem or not re.fullmatch(r'run_daily_v\d+\.py --mode full',m.get('entrypoint') or '')):
            continue
        observed=(m.get('run_summary') or {}).get('game_runtime_target') or {}
        if (observed.get('package') and observed['package']!=target['package']):continue
        if m.get('account_key') and m['account_key']!=data['account_key']:continue
        began=datetime.fromisoformat(m['created_at'])
        if not began.tzinfo:raise ValueError('旧日报缺时区，不自动重开')
        if not start<=began<=now:continue
        match=all(observed.get(k) and str(observed[k])==str(target[k])
                  for k in ('created_timestamp','android_version','package'))
        return dict(run_id=p.stem,controller_pid=m.get('controller_pid'),account_key=data['account_key'],
                    game_package=target['package'],game_day=day(now),identity_verified=match)


def _current(root,*,alive=None):
    from tools.ark_cooperation_control import process_alive
    from receiver_resume_v1 import read_status
    alive=alive or process_alive
    binding=read_message(root/setup.BINDING)
    if not binding:
        if (root/setup.BINDING).exists():raise ValueError('原绑定无法读取，先核对，不重新初始化')
        return dict(status='not_configured',next_action='onboard_or_requested_task',game_actions=0)
    target=read_message(root/'config/game_runtime_target_v1.json')
    if binding.get('bound_target') and target and any(str(target.get(k))!=str(v) for k,v in binding['bound_target'].items()):
        raise ValueError('设备或服别变化，不接旧进度和偏好')
    def bound(record):
        if (not record.get('account_key') or record['account_key']!=binding.get('account_key')
                or record.get('game_package')!=(binding.get('bound_target') or target).get('package')):
            raise ValueError('账号或客户端与记录不符，保留原任务，不自动接管')
    views=[]
    if (root/OWNER).is_file():
        owner=setup.read(root/OWNER)
        bound(owner)
        out=setup.local(root,owner['output'])
        out.relative_to((root/'outputs').resolve())
        state=setup.read(out/'receipt.json')
        if (not state.get('run_id') or state.get('run_id')!=owner.get('run_id')
                or state.get('controller_pid')!=owner.get('controller_pid')
                or state.get('account_key')!=owner['account_key'] or state.get('client')!=owner['game_package']):
            raise ValueError('会话身份变化。只核原回执，不追加任务。')
        prior_version=owner.get('source_manifest_sha256')!=binding.get('source_manifest_sha256')
        if prior_version and alive(owner.get('controller_pid')) is not False:
            raise ValueError('旧版会话仍活跃或进程状态不明。只查原回执，不追加任务。')
        if prior_version:
            if not (state.get('finished_at') and state.get('controller_released') is True
                    and state.get('cleanup_verified') is True and state.get('business_complete') is True):
                views.append(dict(kind='module',output=str(out),run_id=owner['run_id'],
                    status='previous_version_review',next='owner_gone_reconcile',
                    in_flight=state.get('in_flight'),next_action=dict(kind='readback_only',
                        note='只读原目录 receipt.json 核实上次效果，不重启或重投旧任务。')))
        else:
            views.append(dict(read_status(out,process_alive=alive),kind='module',output=str(out)))
    if (root/DAY).is_file():
        daily=setup.read(root/DAY)
        bound(daily)
        result=daily_status(root,daily,alive)
        if (daily['game_day']==day() or not result['cleanup_verified']
                or result['next_action']=='readback_only'):views.append(result)
    elif target and binding.get('account_key'):
        old=legacy_daily(root,binding,target)
        if old:
            if old['identity_verified']:
                views.append(dict(daily_status(root,old,alive),source='legacy_manifest'))
            else:
                views.append(dict(kind='daily',run_id=old['run_id'],status='legacy_target_unverified',
                                  next_action='reconcile_only',business_complete=False,game_actions=0))
    if not views:return dict(status='no_active_receipt',game_actions=0,next_action='check_requested_scope')
    if len(views)==1:return dict(views[0],game_actions=0)
    return dict(views[0],daily=views[1],game_actions=0)
