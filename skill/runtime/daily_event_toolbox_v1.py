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


def season_profile(registry,event_name,begin):
    """Return only the archived profile for this calendar period."""
    stamp=begin.astimezone(CN).isoformat()
    direct=registry.get(str(event_name)+'|'+stamp)
    if isinstance(direct,dict):return direct,'profile_exact'
    matches=[]
    for identity,profile in registry.items():
        try:name,recorded=identity.rsplit('|',1)
        except ValueError:continue
        if key(name)==key(event_name) and recorded==stamp and isinstance(profile,dict):
            matches.append(profile)
    return (matches[0],'profile_normalized_title') if len(matches)==1 else ({},'calendar_only')


def verified_shop(profile,end):
    """Return a usable, period-bound shop identity or ``None``.

    The calendar discovers activity windows; a profile is only archival
    evidence.  An old or malformed profile must not turn the calendar's
    retention into a daily store wake-up.
    """
    shop=profile.get('shop') if isinstance(profile,dict) else None
    if not isinstance(shop,dict) or not all(isinstance(shop.get(k),str) and shop[k].strip()
                                            for k in ('name','currency','closes')):
        return None
    try:closes=datetime.fromisoformat(shop['closes'])
    except ValueError:return None
    if closes.tzinfo is None or closes<=end:return None
    return shop


def event_archive(event_name,begin,end,stages,profile_source,profile):
    return dict(event=event_name,start=begin.isoformat(),end=end.isoformat(),
                stages=sorted(str(x) for x in stages),source='MAA StageActivityV2',
                profile_source=profile_source,store_profile=bool(profile.get('shop')))


def decision_request(packet,tasks,reason):
    """A de-duplicable, read-only request for missing current-period evidence."""
    needs_store=any(task.get('status')=='needs_store_identity' for task in tasks)
    needs_board=reason=='task_or_medal_evidence_unverified' or any(
                    task.get('kind') in ('unmapped','side') and task.get('status')=='needs_review'
                    for task in tasks)
    required=['current_event_lobby_identity']
    if needs_store:required.extend(['store_name_and_currency_if_spending','store_close_time_if_known'])
    if needs_board:required.extend(['task_board_terminal_page','medal_set_counts'])
    if any(task.get('status')=='unlimited_guard_unverified' for task in tasks):
        required.append('maa_store_task_scope')
    request=dict(kind='event_identity_or_board',reason=reason,event=packet['event'],
                 archive=packet.get('archive'),required=required)
    request['request_key']=sha256(json.dumps(request,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return request


def plan(install,calendar,event_name,now,maa_version,*,client='Official',profiles=None):
    if now.tzinfo is None:raise ValueError('timezone required')
    install=Path(install);data=calendar.get(client) or {}
    registry=(read_message(PROFILES) if profiles is None else profiles).get('seasons',{})
    matches=[];calendar_stages=[];season={};archive=None
    for story in (data.get('sideStoryStage') or {}).values():
        a=story.get('Activity') or {}
        if not event_name or key(a.get('StageName'))!=key(event_name):continue
        begin,end=window(a)
        review,profile_source=season_profile(registry,event_name,begin)
        shop_identity=verified_shop(review,end)
        # After the event, only a same-period archive with an explicit close
        # can revive its store.  Never infer a generic fourteen-day window.
        if begin<=now<=end or (shop_identity and end<now<datetime.fromisoformat(shop_identity['closes'])):
            matches.append((begin,end,review,profile_source))
            calendar_stages=story.get('Stages') or []
    if len(matches)!=1:return []
    begin,end,season,profile_source=matches[0];tasks=[];seen=set()
    archive=event_archive(event_name,begin,end,calendar_stages,profile_source,season)
    for item in data.get('miniGame',[]):
        if now>end or key(item.get('Activity'))!=key(event_name):continue
        start,stop=window(item)
        if not start<=now<=stop:continue
        node=item.get('Value','');m=re.fullmatch(r'MiniGame@([A-Za-z0-9_-]+)@Begin',node)
        if node in seen:continue
        seen.add(node)
        if not m:
            tasks.append(dict(id=node,kind='unmapped',gui_item=item.get('Display'),tip_key=item.get('TipKey'),
                status='needs_review',window_end=stop.isoformat(),spending=False,archive=archive))
            continue
        source=install/'resource/tasks/MiniGame'/(m[1]+'.json')
        required=version(item.get('MinimumRequired'))
        supported=bool(version(maa_version) and (not item.get('MinimumRequired') or
                       required and version(maa_version)>=required) and node in read_message(source))
        tasks.append(dict(id=node,kind='side',gui_item=item.get('Display'),tip_key=item.get('TipKey'),
            game_page=(season.get('activities') or {}).get(node),
            status='requires_live_validation' if supported else 'unsupported_on_install',
            minimum=item.get('MinimumRequired'),window_end=stop.isoformat(),spending=False,
            archive=archive))
    shop=read_message(install/'resource/tasks/Stages/base.json')
    guarded=all(k in shop for k in ('SS@Store@Begin','SS@Store@CheckUnlimited','SS@Store@Purchase')) and (
        shop.get('SS@Store@CheckUnlimited',{}).get('next')==['Stop'])
    shop_identity=verified_shop(season,end)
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
            stock_epoch=stock_epoch,window_end=shop_identity['closes'] if shop_identity else end.isoformat(),
            archive=archive))
    elif 'SS@Store@Begin' in shop:
        tasks.append(dict(id='SS@Store@Begin',kind='event_store',gui_item='活动商店',status='unlimited_guard_unverified',window_end=end.isoformat(),archive=archive))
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
    # ``archive`` is a human/AI hand-off description, not a business input.
    # Keep it once on the packet so a wording/source change cannot invalidate
    # a previously compiled task's condition or store flow identity.
    archives=[]
    for task in tasks:
        archive=task.pop('archive',None)
        if archive and archive not in archives:archives.append(archive)
    archive=archives[0] if len(archives)==1 else None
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
    return dict(run_id=run_id,event=event_name,backend='MAA.exe',status='pending',tasks=tasks,archive=archive,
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


def exchange_packet(app,run_id,now):
    """After combat ends only the original shop and earned rewards remain eligible."""
    from activity_phase_v1 import account_proof
    s=app._RUN_SUMMARY
    if (not isinstance(run_id,str) or not re.fullmatch(r'[\w-]{1,120}',run_id)
            or not callable(getattr(app,'_maa_install_root',None))
            or not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False
            or s.get('stamina_error') or s.get('stamina_flow_blocked')
            or (s.get('stamina_flow_control') or {}).get('status')=='blocked'
            or (s.get('page_attention') or {}).get('needs_attention')):return
    install=Path(app._maa_install_root())
    client=getattr(app,'_EVENT_TOOLBOX_CALENDAR_CLIENT','Official')
    calendar=read_message(install/'cache/gui/StageActivityV2.json').get(client,{})
    seasons=read_message(PROFILES).get('seasons',{})
    candidates=[]
    for story in (calendar.get('sideStoryStage') or {}).values():
        a=story.get('Activity') or {}
        name=a.get('StageName')
        if not name:continue
        start,end=window(a)
        season,_=season_profile(seasons,name,start)
        shop=verified_shop(season,end)
        closes=shop and shop['closes']
        if closes and end<now<datetime.fromisoformat(closes):
            candidates.append((closes,name,start,end))
    if not candidates:return
    proof=account_proof(app)
    if not proof and app.goto_main_menu() is True:proof=account_proof(app)
    if not proof:raise ValueError('商店兑换期账号未核实')
    account,home=proof
    for closes,name,start,end in sorted(candidates):
        packet=prepare_packet(install,name,now,app._maa_version_from_deps(str(install)),
                              run_id,account['uid'],client=client)
        tasks=(packet or {}).get('tasks') or []
        if len(tasks)!=1:continue
        task=tasks[0]
        if task.get('kind')!='event_store':continue
        if task.get('status')!='requires_live_validation' or not task.get('identity'):continue
        scope=dict(account=packet['account_scope'],package=app.PKG,event=name,
                   start=start.isoformat(),closes=closes,stock=task['progress_key'],
                   spending=getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is True,
                   exchange=getattr(app,'_AUTO_EVENT_CURRENCY',None))
        stamp=exchange_stamp(app,scope)
        done=read_message(stamp)
        if done.get('scope')==scope and done.get('closed') is True:
            source=done.get('source','')
            if re.fullmatch(r'[\w-]{1,120}',source):
                prior=read_message(stamp.parent.parent/source/'plan.json')
                if (prior.get('run_id')==source and prior.get('exchange')==scope
                        and prior.get('status') in ('verified_skip','effect_verified')):
                    # Revisit only an older, verified materials-only closeout
                    # with change left. Never use its balance to place an order.
                    rows=prior.get('results') or []
                    row=rows[0] if len(rows)==1 else {}
                    left=(row.get('stop') or {}).get('before')
                    if not (scope['spending'] and scope['exchange'] is not False
                            and row.get('kind')=='infinite_material'
                            and row.get('cashout_allowed') is not True
                            and row.get('last_event_day') is False
                            and type(left) is int and left>0):continue
        task['exchange_window']=True
        packet.update(exchange=scope,home_evidence=str(home))
        return packet


def exchange_stamp(app,scope):
    return Path(app.OUTPUT_DIR)/'daily_event_extras'/'exchange_closed'/(scope['stock']+'.json')


def earned_rewards(app,packet,folder,now):
    """Only on the already-authorized daily path, never reopen a stage."""
    from account_progress_v1 import AccountProgress
    from activity_phase_v1 import read_complete
    import event_toolbox_gui_v1 as gui
    from event_map_reuse_v1 import _clear_navigation
    scope=packet['exchange']
    task=packet['tasks'][0]
    name=packet['event']
    def idle():
        if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
            raise ValueError('控制权或队列改变')
    def check(ok,message):
        if not ok:raise ValueError(message)
    from event_shop_settlement_v1 import store_lock
    idle()
    check(not store_lock(folder)[0].exists() and not (folder/'action.json').exists(),'原商店支付待对账')
    check(now<datetime.fromisoformat(scope['closes']),'商店已关闭')
    from activity_phase_v1 import account_proof
    proof=account_proof(app)
    check(proof and sha256((getattr(app,'_EVENT_TOOLBOX_CALENDAR_CLIENT','Official')+':'+proof[0]['uid']).encode()).hexdigest()==scope['account'],'兑换账号变化')
    store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',proof[0])
    for fact in store.read()['facts'].values():
        if fact.get('theme')!=name or fact.get('capability')!='event_tasks_medals':continue
        if not datetime.fromisoformat(scope['start'])<=datetime.fromisoformat(fact['observed_at'])<=now:continue
        params=dict(theme=name,capability='event_tasks_medals',revision=fact['revision'])
        if fact.get('status')!='verified_complete' or not fact.get('evidence'):continue
        source=read_message(store.folder/fact['evidence'][0]['path'])
        cached=read_complete((store,proof[1],params),source.get('objectives') or [])
        if cached:
            return dict(status='verified',source='tasks_medals',tasks=cached['tasks'],
                        medals=cached['medals'],verified_from=cached['run_id'],claimed_buttons=0)
    check(app._plan_allows('event_task_claim'),'本次未启用活动任务领取')
    labels=read_message(Path(__file__).with_name('event_ui_history.json')).get(name,{}).get('tasks') or []
    label=task['identity']['name']
    _,words=gui.observe(app,folder,'reward_start')
    lobby=gui.open_lobby(app,folder,words,name,task,label)
    check(lobby and _clear_navigation(lobby[1]),'未到本期活动大厅')
    if not labels:
        labels=[t for t,x,y in lobby[1] if re.fullmatch(r'活动任务|任务列表|任务奖励|活动任务奖励|[\u4e00-\u9fff]{2,7}任务单',t)]
    hits={p for text in labels for p in gui.label_hits(lobby[1],text)}
    check(len(hits)==1,'未确认唯一活动任务入口')
    idle()
    app.tap(*hits.pop());app.wait(2)
    count=empty=changed_pages=0
    board_frames=[];previous=None;claimed_all=False;single_page=False;last_claim=None
    for n in range(20):
        idle()
        frame,rows=gui.observe(app,folder,'reward_check_'+str(n))
        board_frames.append(frame['screenshot'])
        check(any(gui.label_hits(rows,t) for t in labels) and _clear_navigation(rows),'任务页面未确认')
        buttons=[(x,y) for t,x,y in rows if t in ('一键领取','领取全部','全部领取')]
        is_global=bool(buttons)
        signature=tuple(sorted((key(t),round(y/30)) for t,x,y in rows if 100<y<1000 and key(t)))
        if not buttons:buttons=[(x,y) for t,x,y in rows if t in ('领取','领取奖励') and 900<x<1880]
        if not buttons:
            check(not any('待领取' in t for t,x,y in rows),'有待领取但未定位到按钮')
            check(signature,'任务页内容未识别')
            # An attested "claim all" transition may have no second page.
            # A blank screen, or a single card's claim, cannot establish this.
            single_page=claimed_all and any(t in ('已领取','全部已领取','奖励已领取') for t,x,y in rows)
            if previous is not None and signature==previous:
                empty+=1
                if (changed_pages or single_page) and empty==1:break
                raise ValueError('任务列表未证实翻页终点')
            empty=0
            if previous is not None:changed_pages+=1
            previous=signature
            if single_page and not callable(getattr(app,'swipe',None)):
                app.wait(1)
                continue
            check(callable(getattr(app,'swipe',None)),'任务列表需要翻页核验')
            idle();app.swipe(1270,885,1270,420,850);app.wait(2)
            continue
        check(last_claim!=signature,'同一领取页面未变化；只复核，不重复点击')
        last_claim=signature
        previous=None
        empty=0
        idle();app.tap(*buttons[0]);app.wait(2)
        check(app._drain_reward_sequence(),'领取后未确认到账，不能重复领取')
        claimed_all=is_global
        count+=1
    check((changed_pages or single_page) and empty==1,'活动任务仍待核实')
    idle();app.back();app.wait(2)
    _,words=gui.observe(app,folder,'reward_lobby')
    check(len(gui.label_hits(words,label))==1 and _clear_navigation(words),'领奖后未回大厅')
    return dict(status='verified',source='task_page',claimed_buttons=count,evidence=frame['screenshot'],
                task_board_pages=changed_pages+1,task_board_evidence=board_frames)


def stage(app,run_id):
    packet=task_packet(app,run_id,datetime.now(CN))
    if packet:
        if not _run_packet(app,run_id,packet):return False
        current=app._RUN_SUMMARY.get('event_toolbox_tail') or {}
        if current.get('status') not in ('verified_skip','effect_verified'):return True
    # A new playable event can coexist with a previous shop. Keep both
    # payment records separate without launching another game or daily.
    closing_id=run_id+'-exchange' if packet else run_id
    closing=exchange_packet(app,closing_id,datetime.now(CN))
    if not closing:return True
    if packet:closing['parent_daily']=run_id
    ok=_run_packet(app,closing_id,closing)
    if packet:
        tail=app._RUN_SUMMARY['event_toolbox_tail']
        current['exchange_tail']=tail
        if tail.get('status') not in ('verified_skip','effect_verified'):
            current['status']='needs_effect_review'
        app._RUN_SUMMARY['event_toolbox_tail']=current
    return ok


def _run_packet(app,run_id,packet):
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
    if prior and prior.get('account_scope')!=packet.get('account_scope'):
        raise ValueError('existing event plan belongs to another account')
    if prior.get('results'):
        # Never replace a prior effect with a newly compiled discovery request.
        summary['status']=prior.get('status','pending')
        return True
    unknown=[task for task in packet['tasks'] if task.get('status') in
             ('needs_store_identity','unlimited_guard_unverified','needs_review')]
    unknown=[task for task in unknown if task.get('kind')!='event_store'
             or getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is True]
    if unknown:
        request=decision_request(packet,unknown,'calendar_identity_needs_live_readback')
        prior_request=prior.get('decision_request') or {}
        reused=prior_request.get('request_key')==request['request_key']
        packet.update(status='needs_identity_readback',decision_request=request,results=[])
        atomic_json(out,packet)
        summary.update(status='needs_identity_readback',decision_request=request,
                       decision_request_reused=reused)
        # Missing identity never licenses a GUI probe, task claim or purchase.
        # A later same-period verified profile recompiles a normal packet.
        return True
    print('ARK_EVENT_TOOLBOX '+json.dumps(dict(run_id=run_id,plan=str(out),event=packet['event']),
                                          ensure_ascii=False),flush=True)
    # Unknown tools still need review. A player-authorized, compiled MAA
    # finite store does not require an earlier purchase to prove permission.
    reviewing=os.environ.get('ARK_EVENT_TOOLBOX_VALIDATE')=='1'
    from event_toolbox_gui_v1 import attempt
    if prior.get('status')=='needs_identity_readback':
        old=prior.get('archive') or {}
        new=packet.get('archive') or {}
        if not old.get('start') or any(old.get(k)!=new.get(k) for k in ('event','start','end')):
            raise ValueError('待核活动已换期，不借用旧单')
        atomic_json(out,packet)
    if packet.get('exchange'):
        try:
            rewards=earned_rewards(app,packet,out.parent/'step-0',datetime.now(CN))
        except (OSError,KeyError,ValueError,TypeError) as exc:
            packet.update(status='needs_review',reward_problem=str(exc))
            summary.update(status='needs_review',detail=str(exc))
            summary['decision_request']=decision_request(packet,packet['tasks'],
                'task_or_medal_evidence_unverified')
            packet['decision_request']=summary['decision_request']
            atomic_json(out,packet)
            return app._maa_task_queue_running() is False
        packet['earned_rewards']=summary['earned_rewards']=rewards
        atomic_json(out,packet)
    packet['results']=[]
    for i,task in enumerate(packet['tasks']):
        if i>0 and task.get('kind')=='event_store':atomic_json(out,packet)
        # A player who selected free activities has no purchase to reconcile.
        # This is a per-run opt-out, never a sold-out or season-complete flag.
        if task['kind']=='event_store' and getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is not True:
            packet['results'].append(dict(id=task['id'],status='account_budget_not_enabled',
                submitted=False,whole_store_empty=False))
            continue
        if not reviewing and packet['account_scope'].startswith('run:'):
            packet['results'].append(dict(id=task['id'],status='account_unverified'));continue
        completed=read_message(Path(app.OUTPUT_DIR)/'daily_event_extras'/'completed'/(task['progress_key']+'.json'))
        from event_infinite_store_v1 import policy,dispatch
        folder=out.parent/('step-'+str(i))
        pool=(not reviewing and task.get('kind')=='event_store' and policy(folder,task,datetime.now(CN),app=app))
        if not pool and completed.get('progress_key')==task['progress_key'] and completed.get('scope_complete') is True:
            packet['results'].append(dict(id=task['id'],status='verified_skip',source=completed['run_id']));continue
        known_store=(task.get('kind')=='event_store' and task.get('id')=='SS@Store@Begin'
                     and task.get('finite_only') is True and task.get('identity')
                     and task.get('status')=='requires_live_validation'
                     and getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',False) is True
                     and all(r.get('status') in ('verified_skip','effect_verified') for r in packet['results']))
        admitted=known_store or bool(pool and packet.get('exchange')) or flow_admitted(out.parent.parent,task,packet)
        if not reviewing and not admitted:
            packet['results'].append(dict(id=task['id'],status='requires_supervised_first_run'));continue
        if task['kind']=='event_store' and any(r.get('submitted') is True for r in packet['results']):
            if app.claim_event_task_rewards({'name':packet['event'], **next((a for a in getattr(app,'ACTIVE_EVENTS',[])
                if key(a.get('name'))==key(packet['event'])),{})}) is not True:
                packet['results'].append(dict(id=task['id'],status='rewards_unverified'));break
        if pool:
            r=dispatch(app,folder,packet['event'],task)
            if r is None:r=dict(status='needs_review',submitted=False,detail='兑换范围变化')
        else:
            # Only a real daily store may continue a verified finite scan.
            with patch.object(app,'_DAILY_POOL_STEP',str(folder.resolve()) if
                              not reviewing and task['kind']=='event_store' and all(
                              x['status'] in ('verified_skip','effect_verified') for x in packet['results'])
                              else None,create=True):
                r=attempt(app,folder,packet['event'],task)
        packet['results'].append(daily_step_result(task,r));atomic_json(out,packet)
        if r.get('submitted') is not False and r.get('gui_pid') and (r.get('native_return')!='completed' or app._maa_task_queue_running() is not False):
            summary['status']='needs_owner_reconciliation'
            return False  # never launch a second MAA queue over an unresolved submission
    states={'verified_skip' if r['status']=='account_budget_not_enabled'
            and r.get('submitted') is False else r['status'] for r in packet['results']}
    packet['status']=('verified_skip' if states=={'verified_skip'} else
                      'effect_verified' if states and states<={'verified_skip','effect_verified'} else 'needs_effect_review')
    summary['status']=packet['status'];atomic_json(out,packet)
    if packet.get('exchange') and packet['status'] in ('verified_skip','effect_verified'):
        result=packet['results'][0]
        if (result.get('status')=='account_budget_not_enabled'
                and packet['earned_rewards']['source']=='task_page' and app.goto_main_menu() is not True):
            summary['status']='needs_review'
            return False
        if (result.get('status') in ('verified_skip','account_budget_not_enabled')
                or (result.get('stop') or {}).get('status')=='no_affordable_offer'):
            atomic_json(exchange_stamp(app,packet['exchange']),dict(scope=packet['exchange'],
                        source=run_id,closed=True))
            summary['exchange_closed']=True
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
