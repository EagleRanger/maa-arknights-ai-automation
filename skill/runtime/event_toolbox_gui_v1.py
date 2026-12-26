"""Start a known event extra from the actual toolbox, after game-page verification."""
from pathlib import Path
import re
import time

from ark_host.cooperation_v1 import atomic_json, read_message
from daily_event_toolbox_v1 import key


def observe(app,out,tag):
    from operator_optional_inspection_v1 import frame
    row=frame(app,out,tag)
    return row,[(key(text),x,y) for text,x,y in row.get('items',[])]


def label_hits(rows,label):
    """Decorative punctuation/line wrapping are not a different navigation label."""
    decor=':：·•.。⋅｜|【】[]《》「」!！'
    wanted=key(label).strip(decor)
    if not wanted:return []
    clean=[(key(t).strip(decor),x,y) for t,x,y in rows]
    hits={(x,y) for t,x,y in clean if t==wanted}
    if not hits:
        for a,x,y in clean:
            if len(a)<2 or not wanted.startswith(a) or a==wanted:continue
            for b,u,v in clean:
                if a+b==wanted and abs(x-u)<=75 and 0<v-y<=60:hits.add(((x+u)//2,(y+v)//2))
    return sorted(hits)


def corner_balances(rows):
    return [int(key(t)) for t,x,y in rows if 1600<=x<=1920 and 0<=y<=145 and re.fullmatch(r'\+?\d{1,8}',key(t))]


def _stock(labels):
    return any(re.fullmatch(r'(?:剩余|库存|限购)[:：]?\d+(?:件|份)?',t)
               or '售罄' in t or '已售完' in t for t in labels)


def page_ready(task,rows):
    if task['kind']=='side':
        page=task.get('game_page') or {}
        ready=key(page.get('ready_label'))
        return bool(ready and page.get('ready_quadrant')=='bottom_right' and
                    any(t==ready and x>=960 and y>=540 for t,x,y in rows))
    shop=task.get('identity') or {}
    if (task['kind']!='event_store' or not shop.get('currency')
            or not label_hits(rows,shop.get('name'))):return False
    labels=[key(t) for t,_,_ in rows]
    if any(w in t for t in labels for w in ('确认购买','确认兑换','购买数量','货币不足')):return False
    # A lobby can show the store name AND currency. Require a shelf, not a
    # particular banner, repeated title, product position or English spelling.
    closing=[t for t in labels if '关闭时间' in t]
    named=any(key(shop['currency']) in t for t in labels)
    if not closing:return named and _stock(labels)
    from datetime import datetime,timedelta
    try:end=datetime.fromisoformat(shop['closes'])
    except (KeyError,ValueError,TypeError):return False
    if end.tzinfo is None:return False
    minute=(end-timedelta(seconds=1)).strftime('%Y/%m/%d%H:%M')
    if not all(minute in t for t in closing) or len(corner_balances(rows))!=1:return False
    if not named:
        from daily_event_toolbox_v1 import PROFILES
        source=shop.get('single_currency_source') or ''
        if not re.fullmatch(r'https://ak\.hypergryph\.com/news/\d+(?:\.html)?',source):return False
        # Icon-only shops: use the season's reviewed currency, not the icon's OCR.
        records=read_message(PROFILES).get('seasons',{}).values()
        matches=[r['shop'] for r in records if (r.get('shop') or {}).get('name')==shop['name']]
        if matches or task.get('id')=='SS@Store@Begin':
            if not any(all(s.get(k)==shop.get(k) for k in ('currency','closes','single_currency_source'))
                       for s in matches):return False
    # MAA's checked finite-only task owns inventory recognition and its stop
    # at the unlimited pool. Legacy calls without that contract still need stock.
    return (task.get('id')=='SS@Store@Begin' and task.get('finite_only') is True) or _stock(labels)


def _terminal_event(app,out,words,event,*,exchange=False):
    """An event title is a target only on the terminal, never on the home screen."""
    from daily_medal_home_recovery_v1 import is_home
    from event_map_reuse_v1 import _clear_navigation, _terminal, terminal_card, AmbiguousNavigation
    if is_home(words) or not _terminal(words):
        if not is_home(words):
            if app.goto_main_menu() is not True:return None
            _,words=observe(app,out,'at_home')
        points=label_hits(words,'终端')
        if not is_home(words) or len(points)!=1 or not _clear_navigation(words):return None
        app.tap(*points[0])
        words=None
    for n in range(3):
        if words is None:
            app.wait(1)
            _,words=observe(app,out,'store_terminal_'+str(n))
        if not _clear_navigation(words):return None
        if is_home(words):
            words=None
            continue
        try:point=terminal_card(words,event,strict=True,exchange=exchange)
        except AmbiguousNavigation:return None
        if point:return point
        words=None
    return None


def open_lobby(app,out,words,event,task,label):
    """Shared terminal -> lobby step for claims and shop navigation."""
    from daily_medal_home_recovery_v1 import is_home
    from event_map_reuse_v1 import _terminal
    point=_terminal_event(app,out,words,event,exchange=bool(task.get('exchange_window')))
    if not point:return None
    app.tap(*point)
    for attempt in range(3):
        app.wait(1)
        row,words=observe(app,out,'nav_'+str(len(event))+'_'+str(attempt))
        if not is_home(words) and not _terminal(words) and (page_ready(task,words) or label_hits(words,label)):
            return row,words


def navigate(app,out,event,task):
    # No guessed coordinates, gameplay input, global back loop, or currency substitution.
    label=(task.get('identity') or {}).get('name') if task['kind']=='event_store' else (task.get('game_page') or {}).get('entry_label')
    if not label:return None
    from daily_medal_home_recovery_v1 import is_home
    from event_map_reuse_v1 import _terminal, _clear_navigation
    row,words=observe(app,out,'initial')
    home=is_home(words)
    if not home and task['kind']=='event_store' and not corner_balances(words):
        from starlight_store_route_v1 import _zero_balance
        row,words=_zero_balance(app,task,row,words)
    if not home and page_ready(task,words):return row
    if not home and task['kind']=='event_store':
        labels=[t for t,_,_ in words]
        if any(any(w in t for w in ('确认购买','确认兑换','购买数量','货币不足')) for t in labels):return None
        if label_hits(words,label) and (any('关闭时间' in t for t in labels) or _stock(labels)):
            # A moving currency icon can briefly look like a second integer.
            # Never tap the shelf title or navigate away to resolve it.
            for i in range(2):
                if len(corner_balances(words))==1:break
                app.wait(1)
                row,words=observe(app,out,'balance_recheck_'+str(i))
                if page_ready(task,words):return row
            return None
    # Only the actual lobby can bypass terminal navigation.
    if home or _terminal(words) or not label_hits(words,label):
        if not home and any(label_hits(words,t) for t in
                ('喀兰贸易技术研发部','神谕谜题','圣巡之旅','变革之路')):return None
        found=open_lobby(app,out,words,event,task,label)
        if not found:return None
        row,words=found
        if page_ready(task,words):return row
    hits=label_hits(words,label)
    if len(hits)!=1 or not _clear_navigation(words):return None
    app.tap(*hits[0])
    for attempt in range(3):
        app.wait(1);row,words=observe(app,out,'nav_'+str(len(label))+'_'+str(attempt))
        if task['kind']=='event_store' and not corner_balances(words):
            from starlight_store_route_v1 import _zero_balance
            row,words=_zero_balance(app,task,row,words)
        if page_ready(task,words):return row
    return None


def click_start(app,item,before_click):
    import uiautomation as ua
    from tools.maa_gui_control_v1 import named,select,invoke
    def window():
        win=app._find_real_maa_window(ua)
        if not win:raise ValueError('MAA.exe 窗口未核实')
        return win
    if app._maa_task_queue_running() is not False:raise ValueError('队列非空或未知')
    if not app._maa_process_ids():app._launch_maa_for_background_control()
    win=None
    for _ in range(12):
        win=app._find_real_maa_window(ua)
        if win:break
        time.sleep(.5)
    if not win:raise ValueError('MAA.exe 窗口未就绪')
    pid=win.ProcessId
    def one(name,kind):
        w=window()
        if w.ProcessId!=pid:raise ValueError('MAA 窗口已更换')
        candidates=[n for n in named(w,name,kind,10) if n.IsEnabled]
        if len(candidates)!=1:raise ValueError('窗口控件未唯一确认：'+name)
        return candidates[0]
    for tab in ('MaaWpfGui.ViewModels.UI.ToolboxViewModel','牛杂'):
        select(one(tab,'TabItemControl'));time.sleep(.35)
    node=one(item,'TextControl')
    for _ in range(8):
        if node.ControlTypeName in ('ListItemControl','DataItemControl'):break
        node=node.GetParentControl()
    else:raise ValueError('未找到玩法选项')
    select(node);time.sleep(.35)
    if not node.GetSelectionItemPattern().IsSelected:raise ValueError('玩法未选中')
    btn=one('Link Start!','ButtonControl')
    if app._maa_task_queue_running() is not False:raise ValueError('队列状态已变化')
    before_click(pid)
    invoke(btn)
    return pid


def repair_progress(logical,msg):
    """Count failed completed passes in THIS area, not GUI lifetime exec_times or repeated taps."""
    if msg.get('taskchain')!='Custom' or 'MiniGame@OS@Begin' not in (msg.get('first') or []):return
    name=(msg.get('details') or {}).get('task')
    logical.setdefault('area',1);logical.setdefault('nonqualifying_passes',0)
    if name=='NextStage':
        logical.update(area=logical['area']+1,nonqualifying_passes=0,turned=False,settled=False,granted=False)
    elif name=='EndTurn':logical['turned']=True
    elif name=='ClickToContinue' and logical.get('turned'):logical['settled']=True
    elif name in ('Obtain','CheckAchieved'):logical['granted']=True
    elif name=='StartRebuild':
        if logical.get('settled') and not logical.get('granted'):logical['nonqualifying_passes']+=1
        logical.update(turned=False,settled=False,granted=False)


def consume_log(state,line,pid,node):
    import json
    if f'[Px{pid}]' not in line:return
    if 'Assistant::append_task ' in line:
        if 'append_task Custom' in line and node in line:state['appended']=True
        return
    if 'append_callback | ' not in line or not state.get('appended'):return
    kind,_,raw=line.split('append_callback | ',1)[1].partition(' ')
    try:msg=json.loads(raw)
    except ValueError:return
    if msg.get('taskchain')!='Custom' or type(msg.get('taskid')) is not int:return
    if kind=='TaskChainStart' and 'taskid' not in state:state['taskid']=msg['taskid']
    elif msg['taskid']==state.get('taskid') and kind in ('TaskChainError','TaskChainCompleted','TaskChainStopped'):
        state.setdefault('native_return',{'TaskChainCompleted':'completed','TaskChainError':'error','TaskChainStopped':'stopped'}[kind])
    elif msg['taskid']==state.get('taskid') and kind=='SubTaskCompleted' and node in (msg.get('first') or []):
        task=(msg.get('details') or {}).get('task')
        if node=='MiniGame@OS@Begin':repair_progress(state.setdefault('rebuild',{}),msg)
        if task in ('Obtain','CheckAchieved','NextStage','EndTurn','Purchase','PurchasedConfirm','Swipe'):
            state['progress_events']=state.get('progress_events',0)+1
            counts=state.setdefault('node_counts',{})
            counts[task]=counts.get(task,0)+1


def zero_currency_result(app,folder,event,task,before):
    """No order and no payment reservation. Reuse the verified DS exit."""
    result=dict(status='no_event_currency',submitted=False,before=before['screenshot'],whole_store_empty=False)
    if event=='星星不愿入睡' and (task.get('identity') or {}).get('name')=='星光集市':
        from starlight_store_close_v1 import return_from_shelf
        from event_map_reuse_v1 import standard_frame
        words=[(key(t),x,y) for t,x,y in before.get('items',[])]
        if not (page_ready(task,words) and corner_balances(words)==[0] and standard_frame(before['screenshot'])):
            return dict(result,status='balance_unverified')
        home=return_from_shelf(app,folder)
        result['return_home']=home
        if home['status']!='home_verified':
            result.update(status='needs_review',detail='活动币为零，未提交；只复核返回首页')
    return result


def attempt(app,folder,event,task):
    """At most one GUI submit per run/step, including crashes and ambiguous returns."""
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    journal=folder/'action.json'
    prior=read_message(journal)
    if journal.exists():return prior or dict(status='needs_review',detail='保留未知提交，不重试')
    if task['kind']=='event_store':
        from event_shop_settlement_v1 import store_lock
        lock,_=store_lock(folder)
        if lock.exists():return dict(status='prior_payment_needs_readback',submitted=False,original=read_message(lock))
    if task['status']!='requires_live_validation' or (task['kind']=='side' and not task.get('game_page')):
        return dict(status='needs_review',detail='本期新入口/条件需先核实')
    if app._maa_task_queue_running() is not False:return dict(status='queue_not_idle')
    before=navigate(app,folder,event,task)
    if not before:return dict(status='needs_review',detail='指定游戏起始页/货币未核实；未提交')
    if task['kind']=='event_store':
        corners=corner_balances(before.get('items',[]))
        if len(corners)!=1:return dict(status='balance_unverified',submitted=False,before=before['screenshot'])
        if corners==[0]:return zero_currency_result(app,folder,event,task,before)
    data=dict(status='prepared',item=task['gui_item'],node=task['id'],before=before['screenshot'],submitted=False)
    def reserve(pid):
        # Atomic with respect to a second caller; reserve BEFORE the external click.
        if task['kind']=='event_store':
            from event_shop_settlement_v1 import reserve as reserve_payment
            reserve_payment(folder)
        with journal.open('x',encoding='utf-8') as f:
            import json
            data.update(status='submission_unknown',gui_pid=pid,submitted=None)
            json.dump(data,f,ensure_ascii=False)
    log=Path(app._maa_install_root())/'debug/asst.log'
    offset=log.stat().st_size if log.exists() else 0
    try:pid=click_start(app,task['gui_item'],reserve)
    except Exception as exc:
        return dict(read_message(journal) or data,detail=str(exc))
    data.update(status='gui_submitted_effect_pending',submitted=True);atomic_json(journal,data)
    # Only this PID's new, named native chain may be attributed to this step.
    state={};begun=last_progress=time.monotonic()
    # A full rebuild has ten zones; a healthy batch may legitimately exceed 15 min.
    # Losing observation never means victory or permission to submit another queue.
    while time.monotonic()-begun<7200 and time.monotonic()-last_progress<900:
        if not state.get('taskid') and time.monotonic()-begun>25:break
        time.sleep(1)
        if not log.is_file() or log.stat().st_size<offset:break
        with log.open('rb') as handle:
            handle.seek(offset);chunk=handle.read(1048576)
            split=chunk.rfind(b'\n')
            if split<0:continue
            offset+=split+1
        previous=state.get('progress_events',0)
        for line in chunk[:split+1].decode('utf-8','replace').splitlines():
            consume_log(state,line,pid,task['id'])
        if state.get('progress_events',0)>previous:last_progress=time.monotonic()
        zone=state.get('rebuild') or {}
        if zone.get('nonqualifying_passes',0)>=8 and data.get('last_flagged_area')!=zone.get('area'):
            data.update(last_flagged_area=zone['area'],recovery=dict(status='needs_visual_review',**zone))
            atomic_json(journal,data)
            print('ARK_EVENT_TOOLBOX_REVIEW '+str(journal),flush=True)  # Do not restart MAA or replay earlier zones.
        if state.get('native_return'):break
    data.update(state,native_started=bool(state.get('taskid')))
    # Never manufacture a cleared stage, empty finite stock or material gain.
    if app._maa_task_queue_running() is False:
        after,_=observe(app,folder,'after');data['after']=after['screenshot']
    atomic_json(journal,data)
    return data
