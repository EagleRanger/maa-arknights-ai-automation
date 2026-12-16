"""Season-bound MAA GUI tasks after farming, before the daily tail. No raw Core fallback."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import unicodedata
from unittest.mock import patch

from ark_host.cooperation_v1 import atomic_json, read_message
from event_store_compat_v1 import admitted as flow_admitted, compatibility

CN=timezone(timedelta(hours=8))
# Confirmed identities, not templates for other shops. Unknown events get an
# inspection step; do not infer the payment currency from the words 活动商店.
PROFILES=Path(__file__).with_name('config')/'event_toolbox_profiles.json'


def key(value):
    return ''.join(unicodedata.normalize('NFKC',str(value or '')).split()).casefold()


def version(value):
    m=re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?',str(value or ''))
    return tuple(map(int,m.groups())) if m else ()


def window(row):
    zone=timezone(timedelta(hours=float(row['TimeZone'])))
    return tuple(datetime.strptime(row[k],'%Y/%m/%d %H:%M:%S').replace(tzinfo=zone)
                 for k in ('UtcStartTime','UtcExpireTime'))


def plan(install,calendar,event_name,now,maa_version,*,client='Official',profiles=None):
    if now.tzinfo is None:raise ValueError('timezone required')
    install=Path(install);data=calendar.get(client) or {}
    registry=(read_message(PROFILES) if profiles is None else profiles).get('seasons',{})
    matches=[];calendar_stages=[]
    for story in (data.get('sideStoryStage') or {}).values():
        a=story.get('Activity') or {}
        if not event_name or key(a.get('StageName'))!=key(event_name):continue
        begin,end=window(a)
        review=registry.get(event_name+'|'+begin.astimezone(CN).isoformat(),{})
        close=(review.get('shop') or {}).get('closes')
        if begin<=now<=end or (close and end<now<datetime.fromisoformat(close)):
            matches.append((begin,end))
            calendar_stages=story.get('Stages') or []
    if len(matches)!=1:return []
    begin,end=matches[0];tasks=[];seen=set()
    season=registry.get(event_name+'|'+begin.astimezone(CN).isoformat(),{})
    for item in data.get('miniGame',[]):
        if now>end or key(item.get('Activity'))!=key(event_name):continue
        start,stop=window(item)
        if not start<=now<=stop:continue
        node=item.get('Value','');m=re.fullmatch(r'MiniGame@([A-Za-z0-9_-]+)@Begin',node)
        if node in seen:continue
        seen.add(node)
        if not m:
            tasks.append(dict(id=node,kind='unmapped',gui_item=item.get('Display'),tip_key=item.get('TipKey'),
                status='needs_review',window_end=stop.isoformat(),spending=False))
            continue
        source=install/'resource/tasks/MiniGame'/(m[1]+'.json')
        required=version(item.get('MinimumRequired'))
        supported=bool(version(maa_version) and (not item.get('MinimumRequired') or
                       required and version(maa_version)>=required) and node in read_message(source))
        tasks.append(dict(id=node,kind='side',gui_item=item.get('Display'),tip_key=item.get('TipKey'),
            game_page=(season.get('activities') or {}).get(node),
            status='requires_live_validation' if supported else 'unsupported_on_install',
            minimum=item.get('MinimumRequired'),window_end=stop.isoformat(),spending=False))
    shop=read_message(install/'resource/tasks/Stages/base.json')
    guarded=all(k in shop for k in ('SS@Store@Begin','SS@Store@CheckUnlimited','SS@Store@Purchase')) and (
        shop.get('SS@Store@CheckUnlimited',{}).get('next')==['Stop'])
    shop_identity=season.get('shop')
    if shop_identity and now>=datetime.fromisoformat(shop_identity['closes']):return tasks
    if guarded:
        # Inventory may expand mid-event. Keep completed map rewards independent,
        # but re-open the store check when *this* activity gains a phase.
        phases=sorted((r.get('Value',''),r['UtcStartTime']) for r in data.get('miniGame',[])
                      if key(r.get('Activity'))==key(event_name) and begin<=window(r)[0]<=now)
        expansions=(shop_identity or {}).get('expansions',[])
        unlocked=[t for t in expansions if datetime.fromisoformat(t)<=now]
        stock_epoch=sha256(json.dumps([calendar_stages,phases,unlocked],
                                      sort_keys=True).encode()).hexdigest()
        tasks.append(dict(id='SS@Store@Begin',kind='event_store',gui_item='活动商店',
            identity=shop_identity,finite_only=True,status='requires_live_validation' if shop_identity else 'needs_store_identity',
            stock_epoch=stock_epoch,window_end=shop_identity['closes'] if shop_identity else end.isoformat()))
    elif 'SS@Store@Begin' in shop:
        tasks.append(dict(id='SS@Store@Begin',kind='event_store',gui_item='活动商店',status='unlimited_guard_unverified',window_end=end.isoformat()))
    return tasks


def task_packet(app,run_id,now):
    s=app._RUN_SUMMARY
    flow=s.get('flow_target') or {}; e=s.get('event') or {}
    if not run_id or not re.fullmatch(r'[\w-]{1,120}',run_id) or flow.get('type')!='event' or not e.get('name') or key(flow.get('name'))!=key(e['name']):return None
    # Avoid replaying stages or using a failed run as authority for spending.
    attention=s.get('page_attention') or {}
    optional=(isinstance(attention,dict) and attention.get('affected_scope')=='activity_signin'
              and attention.get('blocks_daily') is False
              and attention.get('status') in ('optional_activity_unverified','resolved_by_ai_recheck','resolved'))
    if ((attention and not optional) or s.get('stamina_error') or s.get('stamina_flow_blocked')
            or (s.get('stamina_flow_control') or {}).get('status')=='blocked'):return None
    farm=e.get('farm') or {}; rewards=e.get('task_rewards') or {}
    if rewards.get('status')!='completed':return None
    if farm.get('status') not in ('completed','stamina_exhausted'):
        # No material run is required to spend already earned event currency.
        # Explicitly failed farming, other seasons and stale checkpoints do not qualify.
        progress=e.get('progress_navigation') or {}
        if (farm or progress.get('event')!=e['name'] or not progress.get('event_start')
                or progress.get('status') not in ('skipped_verified_completion','verified_current_completion')
                or (s.get('event_section_plan') or {}).get('unresolved_notice')):return None
        choices=(s.get('daily_stage_tip') or {}).get('active_side_stories') or []
        current=[x for x in choices if key(x.get('name'))==key(e['name'])]
        if len(current)!=1:return None
        try:
            start=datetime.fromisoformat(progress['event_start'])
            if start.tzinfo is None:start=start.replace(tzinfo=CN)
            if not (start==datetime.fromisoformat(current[0]['start_utc'])<=now):return None
        except (TypeError,KeyError,ValueError):return None
    from account_progress_v1 import uid_from_items
    account_id=None
    # Reuse this daily owner's verified home frames. Cultivation is optional:
    # an account need not visit a training page to reuse yesterday's progress.
    frames=list(reversed(s.get('development_home_evidence') or []))
    frames.extend(r.get('evidence') for r in reversed(s.get('home_state_corrections') or [])
                  if isinstance(r,dict) and r.get('corrected')=='main_menu')
    login=s.get('login_resource_retry') or {}
    if login.get('status')=='home_verified_after_retry':frames.append(login.get('last_screenshot'))
    tried=set()
    for frame in frames:
        if not isinstance(frame,str) or not callable(getattr(app,'ocr',None)):continue
        image=Path(frame)
        if not image.is_absolute():image=Path(getattr(app,'BASE',Path(__file__).parent))/image
        if len(tried)>=3:break
        if image in tried or not image.is_file():continue
        tried.add(image)
        try:account_id=uid_from_items(app.ocr(str(image)))
        except (ValueError,OSError):continue
        if account_id:break
    # No verified UID? Allow a supervised attempt, never borrow another account's completion.
    install=Path(app._maa_install_root())
    return prepare_packet(install,e['name'],now,app._maa_version_from_deps(str(install)),run_id,account_id,
                          client=getattr(app,'_EVENT_TOOLBOX_CALENDAR_CLIENT','Official'))


def prepare_packet(install,event_name,now,maa_version,run_id,account_id=None,*,client='Official'):
    """Same compiler for a daily and a user-authorized single-event validation; no device access."""
    if not re.fullmatch(r'[\w-]{1,120}',run_id):raise ValueError('invalid event run')
    install=Path(install);path=install/'cache/gui/StageActivityV2.json'
    tasks=plan(install,read_message(path),event_name,now,maa_version,client=client)
    if not tasks:return None
    account_scope=sha256((client+':'+str(account_id)).encode()).hexdigest() if account_id else 'run:'+run_id
    for task in tasks:
        src=(install/'resource/tasks/MiniGame'/(task['id'].split('@')[1]+'.json') if task['kind']=='side'
             else install/'resource/tasks/Stages/base.json')
        digest=sha256()
        shop_task=task['kind']=='event_store'
        version_key=b'finite-store-v3' if shop_task else str(maa_version).encode()
        for content in (version_key,task['window_end'].encode(),
                        # The shop's actual calendar inputs (including stock_epoch and closing
                        # time) are already in task. News from other events isn't a new shop.
                        (json.dumps(['event-store-v2',client,event_name],ensure_ascii=False).encode()
                         if task['kind']=='event_store' else path.read_bytes()),src.read_bytes() if src.is_file() else b'',
                        json.dumps(task,sort_keys=True).encode(),Path(__file__).read_bytes(),
                        Path(__file__).with_name('event_toolbox_gui_v1.py').read_bytes(),
                Path(__file__).with_name('tools').joinpath('maa_gui_control_v1.py').read_bytes(),
                Path(__file__).with_name('event_shop_settlement_v1.py').read_bytes() if task['kind']=='event_store' else b''):
            digest.update(sha256(content).digest())
        if shop_task:
            digest.update(sha256(account_scope.encode()).digest())
            for module in ('starlight_store_route_v1.py','starlight_store_close_v1.py'):
                digest.update(sha256(Path(__file__).with_name(module).read_bytes()).digest())
        task['flow_sha256']=digest.hexdigest()
        progress=[account_scope,event_name,task['id'],task['window_end'],task.get('game_page'),task.get('identity')]
        if task['kind']=='event_store':progress.append(task.get('stock_epoch'))
        task['progress_key']=sha256(json.dumps(progress,sort_keys=True).encode()).hexdigest()
    code_root=Path(__file__).resolve().parent
    fixed_sources=('daily_event_toolbox_v1.py','event_toolbox_gui_v1.py','event_shop_settlement_v1.py','tools/maa_gui_control_v1.py','config/event_toolbox_profiles.json')
    return dict(run_id=run_id,event=event_name,backend='MAA.exe',status='pending',tasks=tasks,
                tested_sources={n:sha256((code_root/n).read_bytes()).hexdigest() for n in fixed_sources},
                account_scope=account_scope, store_compat=compatibility(install,client),
                calendar_sha256=sha256(path.read_bytes()).hexdigest(),
                next='当前 AI 在活动页核对 MAA 提示并使用官方 GUI，小游戏→补领活动奖励→活动商店；不重放关卡。')


def daily_step_result(task, result):
    """An observed zero is a skip for this run, never a season completion."""
    row = dict(result, id=task['id'])
    if (task.get('kind') == 'event_store' and row.get('status') == 'no_event_currency'
            and row.get('submitted') is False and row.get('before')
            and row.get('whole_store_empty') is False and not row.get('native_started')):
        row.update(status='verified_skip', reason='no_event_currency')
    return row


def stage(app,run_id):
    packet=task_packet(app,run_id,datetime.now(CN))
    if not packet:return True
    out=Path(app.OUTPUT_DIR)/'daily_event_extras'/run_id/'plan.json'
    for task in packet['tasks']:
        if not (task.get('game_page') or {}).get('required_scores'):continue
        book=read_message(out.parent.parent/'region_progress'/(task['progress_key']+'.json'))
        if book.get('account_scope')==packet['account_scope'] and book.get('progress_key')==task['progress_key']:
            targets=task['game_page']['required_scores'];facts=book.get('regions',{})
            task['verified_regions']=[name for name,minimum in targets.items() if facts.get(name,{}).get('reward_verified') is True and facts[name].get('minimum_met')==minimum]
            task['remaining_regions']=[name for name in targets if name not in task['verified_regions']]
    prior=read_message(out)
    if not prior:atomic_json(out,packet)
    elif prior.get('run_id')!=run_id or prior.get('event')!=packet['event']:
        raise ValueError('existing event plan belongs to another run/event')
    summary=app._RUN_SUMMARY['event_toolbox_tail']=dict(status='pending',evidence=str(out),event=packet['event'])
    print('ARK_EVENT_TOOLBOX '+json.dumps(dict(run_id=run_id,plan=str(out),event=packet['event']),
                                          ensure_ascii=False),flush=True)
    # Unknown tools still need review. A player-authorized, compiled MAA
    # finite store does not require an earlier purchase to prove permission.
    reviewing=os.environ.get('ARK_EVENT_TOOLBOX_VALIDATE')=='1'
    from event_toolbox_gui_v1 import attempt
    if prior.get('results'):return True  # interrupted/unknown submissions must be reconciled first
    packet['results']=[]
    for i,task in enumerate(packet['tasks']):
        if not reviewing and packet['account_scope'].startswith('run:'):
            packet['results'].append(dict(id=task['id'],status='account_unverified'));continue
        if task['kind']=='event_store' and getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is not True:
            packet['results'].append(dict(id=task['id'],status='account_budget_not_enabled'));continue
        completed=read_message(Path(app.OUTPUT_DIR)/'daily_event_extras'/'completed'/(task['progress_key']+'.json'))
        if completed.get('progress_key')==task['progress_key'] and completed.get('scope_complete') is True:
            packet['results'].append(dict(id=task['id'],status='verified_skip',source=completed['run_id']));continue
        known_store=(task.get('kind')=='event_store' and task.get('id')=='SS@Store@Begin'
                     and task.get('finite_only') is True and task.get('identity')
                     and task.get('status')=='requires_live_validation'
                     and getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',False) is True
                     and all(r.get('status') in ('verified_skip','effect_verified') for r in packet['results']))
        admitted=known_store or flow_admitted(out.parent.parent,task,packet)
        if not reviewing and not admitted:
            packet['results'].append(dict(id=task['id'],status='requires_supervised_first_run'));continue
        if task['kind']=='event_store' and any(r.get('submitted') is True for r in packet['results']):
            if app.claim_event_task_rewards({'name':packet['event'], **next((a for a in getattr(app,'ACTIVE_EVENTS',[])
                if key(a.get('name'))==key(packet['event'])),{})}) is not True:
                packet['results'].append(dict(id=task['id'],status='rewards_unverified'));break
        r=attempt(app,out.parent/('step-'+str(i)),packet['event'],task)
        packet['results'].append(daily_step_result(task,r));atomic_json(out,packet)
        if r.get('submitted') is not False and r.get('gui_pid') and (r.get('native_return')!='completed' or app._maa_task_queue_running() is not False):
            summary['status']='needs_owner_reconciliation'
            return False  # never launch a second MAA queue over an unresolved submission
    packet['status']=('verified_skip' if all(r['status']=='verified_skip' for r in packet['results']) else 'needs_effect_review')
    summary['status']=packet['status'];atomic_json(out,packet)
    return True


def accept_observed_effect(plan_path,step,before,after,effect):
    """Project/execution review only, after visually checking THIS run's before/after.
    A dry run, unchanged page, failed chain or unsupported module cannot enable future tasks.
    """
    plan_path=Path(plan_path).resolve();packet=read_message(plan_path)
    if (plan_path.name!='plan.json' or plan_path.parent.parent.name!='daily_event_extras' or
            packet.get('run_id')!=plan_path.parent.name or type(step) is not int or step<0):
        raise ValueError('invalid run/step')
    task=packet['tasks'][step];folder=plan_path.parent/('step-'+str(step))
    row=read_message(folder/'action.json')
    if (row.get('node')!=task['id'] or row.get('submitted') is not True or row.get('native_started') is not True
            or row.get('native_return')!='completed' or not row.get('gui_pid') or not row.get('before') or not row.get('after')):
        raise ValueError('missing same-run MAA GUI start, end or game evidence')
    from PIL import Image
    proofs=[]
    for supplied,recorded in [(before,row['before']),(after,row['after'])]:
        p=Path(supplied).resolve(strict=True);p.relative_to(folder.resolve())
        if p!=Path(recorded).resolve():raise ValueError('frame not from this GUI operation')
        with Image.open(p) as im:
            if im.format!='PNG':raise ValueError('expected captured game frame')
            im.verify()
        proofs.append(sha256(p.read_bytes()).hexdigest())
    if proofs[0]==proofs[1] or not isinstance(effect,dict):raise ValueError('no distinct evidence or reviewed effect')
    start,finish=effect.get('before'),effect.get('after')
    if type(start) is not int or type(finish) is not int or min(start,finish)<0:
        raise ValueError('需要核实的前后数量，不以文字说明代替')
    if task['kind']=='side':
        if effect.get('kind')!='repair_progress' or finish<=start:raise ValueError('未见小游戏进度增加')
    elif task['kind']=='event_store':
        basket=effect.get('items',[effect])
        if (effect.get('kind')!='finite_purchase' or not task.get('identity') or
                effect.get('currency')!=task['identity']['currency'] or not isinstance(basket,list) or not basket or
                any(not isinstance(b,dict) or not b.get('item') or b.get('limited') is not True or
                    type(b.get('quantity')) is not int or b['quantity']<=0 or type(b.get('unit_cost')) is not int or
                    b['unit_cost']<=0 for b in basket) or start-finish!=sum(b['quantity']*b['unit_cost'] for b in basket)):
            raise ValueError('有限商品、货币、数量与实际扣款不一致')
    else:raise ValueError('未登记的业务效果')
    accepted=dict(status='effect_verified',id=task['id'],flow_sha256=task['flow_sha256'],
                  run_id=packet['run_id'],evidence=proofs,reviewed_effect=effect)
    # A single purchase/progress increment must not mark the event cleared.
    accepted['scope_complete']=bool(task['kind']=='side' and effect.get('all_season_content_verified') is True
        and type(effect.get('remaining_total')) is int and effect['remaining_total']==0)
    atomic_json(plan_path.parent.parent/'accepted'/(task['flow_sha256']+'.json'),accepted)
    if task['kind']=='event_store':
        from event_shop_settlement_v1 import resolved
        resolved(folder,dict(status='finite_purchase_verified',run_id=packet['run_id'],verified_effect=effect,evidence=proofs))
    # Actual currency spend is not proof that the shelves are empty. Only the
    # separate all-finite-stock readback may suppress a future store check.
    prior={r['id']:r for r in packet.get('results',())}
    prior[task['id']]=dict(id=task['id'],status='effect_verified',verified_effect=effect)
    packet['results']=[prior.get(t['id'],dict(id=t['id'],status='pending')) for t in packet['tasks']]
    if len(packet.get('results',[]))==len(packet['tasks']) and all(r['status'] in ('verified_skip','effect_verified') for r in packet['results']):
        packet['status']='effect_verified'
    atomic_json(plan_path,packet)
    return accepted


def settle_skip(p,packet,task,review):
    results={r['id']:r for r in packet.get('results',())}
    results[task['id']]=dict(id=task['id'],status='verified_skip',progress_key=task['progress_key'],
                             source=review['run_id'])
    packet['results']=[results.get(t['id'],dict(id=t['id'],status='pending')) for t in packet['tasks']]
    if all(r['status'] in ('verified_skip','effect_verified') for r in packet['results']):
        packet['status']='verified_skip' if all(r['status']=='verified_skip' for r in packet['results']) else 'effect_verified'
    atomic_json(p,packet)


def existing_repairs(plan_path,step,observations):
    """Independent read-only path: already satisfied requires no purchase, replay or GUI start."""
    from PIL import Image
    p=Path(plan_path).resolve();packet=read_message(p)
    if p.name!='plan.json' or p.parent.parent.name!='daily_event_extras' or packet.get('run_id')!=p.parent.name or type(step) is not int or step<0:
        raise ValueError('invalid run/step')
    task=packet['tasks'][step];targets=(task.get('game_page') or {}).get('required_scores') or {}
    if task.get('kind')!='side' or not targets or set(observations)!=set(targets):raise ValueError('必须核清本期所有区域，不能以单一末页代替')
    proofs={}
    for title,needed in targets.items():
        item=observations[title]
        if type(item.get('highest')) is not int or item['highest']<needed or item.get('reward_received') is not True:
            raise ValueError('未完成或未领奖：'+title)
        shot=Path(item['frame']).resolve(strict=True);shot.relative_to(p.parent.resolve())
        with Image.open(shot) as im:
            if im.format!='PNG':raise ValueError('需游戏原图')
            im.verify()
        proofs[title]=dict(highest=item['highest'],file=str(shot),sha256=sha256(shot.read_bytes()).hexdigest())
    row=dict(id=task['id'],run_id=packet['run_id'],progress_key=task['progress_key'],scope_complete=True,
             status='verified_skip',evidence=proofs)
    atomic_json(p.parent.parent/'completed'/(task['progress_key']+'.json'),row)
    settle_skip(p,packet,task,row)
    return row


def existing_store(plan_path,step,observations):
    """Reviewed inventory across the whole shop, not 'no button' or 'balance zero'."""
    from PIL import Image
    p=Path(plan_path).resolve();packet=read_message(p)
    if p.name!='plan.json' or p.parent.parent.name!='daily_event_extras' or packet.get('run_id')!=p.parent.name or type(step) is not int or step<0:
        raise ValueError('invalid run/step')
    task=packet['tasks'][step];shop=task.get('identity') or {}
    if (task.get('kind')!='event_store' or not shop or observations.get('shop')!=shop['name']
            or observations.get('currency')!=shop['currency'] or observations.get('both_edges_seen') is not True):
        raise ValueError('未核实同商店、活动货币及全部视区')
    items=observations.get('finite_items') or {};proofs={}
    if not items:raise ValueError('没有已核实的有限库存项目，不能当成搬空')
    for title,entry in items.items():
        if not title.strip() or type(entry.get('remaining')) is not int or entry['remaining']!=0:
            raise ValueError('仍有货物或数量不明')
        shot=Path(entry['frame']).resolve(strict=True);shot.relative_to(p.parent.resolve())
        with Image.open(shot) as im:
            if im.format!='PNG':raise ValueError('需游戏原图')
            im.verify()
        proofs[title]=dict(file=str(shot),sha256=sha256(shot.read_bytes()).hexdigest())
    row=dict(id=task['id'],status='verified_skip',run_id=packet['run_id'],progress_key=task['progress_key'],
             scope_complete=True,evidence=proofs)
    atomic_json(p.parent.parent/'completed'/(task['progress_key']+'.json'),row)
    settle_skip(p,packet,task,row)
    return row


@contextmanager
def boundary(app,run_id):
    original=app._run_full_final_daily_step;called=False
    def before_tail(*a,**kw):
        nonlocal called
        if not called:
            called=True
            try:
                if stage(app,run_id) is False:return False
            except (OSError,ValueError,KeyError,TypeError) as exc:
                app._RUN_SUMMARY['event_toolbox_tail']=dict(status='needs_review',detail=str(exc))
                if app._maa_task_queue_running() is not False:return False
        return original(*a,**kw)
    with patch.object(app,'_run_full_final_daily_step',before_tail):yield
