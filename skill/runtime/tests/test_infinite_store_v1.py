"""Offline only. Never call ADB, MAA or an installed user's shop."""
from types import SimpleNamespace as NS
from datetime import datetime, timedelta
from hashlib import sha256
from unittest.mock import Mock
import pytest
from ark_host.cooperation_v1 import atomic_json,read_message
from event_shop_settlement_v1 import store_lock
import event_infinite_store_v1 as pool
import daily_event_toolbox_v1 as box
import event_store_review_v1 as review

catalog={'30103':('RMA70-12',40,960,480),'30073':('扭转醇',25,1470,480),
         '30093':('研磨石',35,960,720),'30083':('轻锰矿',30,960,960),'4001':('龙门币',1,1470,720)}
counts={'30103':94,'30073':112,'30093':100,'30083':104,'4001':3000000}
items={k:dict(name=v[0],classifyType='NORMAL' if k=='4001' else 'MATERIAL') for k,v in catalog.items()}
def shelf(balance):
    w=[(str(balance),1814,56),('商店',276,154),('售罄',410,463),('测试币',500,252)]
    for title,price,x,y in catalog.values():
        w.extend([(title,x,y-100),('剩余∞',x,y),(str(price),x+100,y+55)])
    return w

def panel(name,stock,price,balance,qty):
    return [(name,360,275),('售价',1275,297),(str(price),1440,297),('已有'+str(stock),1602,296),
        ('商品内容',1218,455),(name,1430,454),('x20' if name=='龙门币' else 'x1',1570,454),
        ('购买数量',1374,557),('最多',1602,634),(str(qty),1376,633),('剩余∞',1376,696),
        ('总计支付',1315,869),(str(qty*price),1490,870),(str(balance),1818,57)]

def calendar(end):
    return {'Official':{'sideStoryStage':{'season':{'Activity':dict(StageName='活动',
        TimeZone=8,UtcStartTime='2026/12/16 04:00:00',UtcExpireTime=end)}}}}

@pytest.mark.parametrize('d,h,expected',[(24,12,False),(25,3,False),(25,4,True),(25,12,True),
                                       (26,3,True),(26,4,False),(29,12,False)])
@pytest.mark.parametrize('ending',['03:59:59','04:00:00'])
def test_last_playable_day(d,h,expected,ending):
    assert pool.last_event_day(calendar('2026/12/26 '+ending),'活动',datetime(2026,12,d,h,tzinfo=box.CN))==expected

@pytest.mark.parametrize('balance,last,price,orders,remain',[
    (24,False,1,[],24),(25,False,1,['30073'],0),(26,False,1,['30073'],1),
    (31,True,3,['30073','4001'],0),(29,True,3,['30073','4001'],1),
    (1,True,2,[],1),(1,True,1,['4001'],0),(18,False,1,[],18)])
def test_affordability_not_literal_balance(balance,last,price,orders,remain):
    cards=pool.offers(shelf(balance),items)
    cards['4001']['price']=price
    cards={k:cards[k] for k in ['4001','30073']}
    plan=pool.allocation(cards,counts,balance,last_day=last)
    assert [i['item_id'] for i in plan['orders']]==orders and plan['remaining']==remain
    assert pool.choose({},counts,balance,last_day=last)['status']=='catalog_unknown'
    assert pool.choose(cards,{},25,last_day=True)['status']=='inventory_unknown'


def test_post_combat_cashout_before_shop_deadline():
    cal=calendar('2026/12/26 03:59:59')
    task=dict(exchange_window=True,identity=dict(closes='2026-12-30T04:00:00+08:00'))
    at=lambda d,h:datetime(2026,12,d,h,tzinfo=box.CN)
    assert pool.cashout_window(cal,'活动',task,at(26,4))
    assert pool.cashout_window(cal,'活动',task,at(29,17))
    assert not pool.cashout_window(cal,'活动',task,at(30,4))
    assert not pool.cashout_window(cal,'活动',task,at(24,15))
    assert not pool.cashout_window(cal,'其他活动',task,at(26,4))
    assert not pool.cashout_window(cal,'活动',{},at(26,4))
    assert pool.cashout_window(cal,'活动',{},at(25,4))


def test_order_and_no_limit():
    cards=pool.offers(shelf(266),items)
    assert len(cards)==5
    for last in (True,False):
        result=pool.allocation(cards,counts,266,last_day=last)
        assert [x['name'] for x in result['orders']]==['RMA70-12','扭转醇']+(['龙门币'] if last else [])
        assert result['remaining']==int(not last)
        assert pool.choose(cards,dict(counts,**{'30093':3}),266,last_day=last)['name']=='研磨石'
        assert pool.choose(cards,{},266,last_day=last)['status']=='inventory_unknown'
    assert not pool.allocation(cards,counts,24)['orders']
    assert not pool.last_event_day({},'活动',datetime.now(box.CN))

def test_nonunit_final_price_in_daily(tmp_path,monkeypatch):
    monkeypatch.setitem(catalog,'4001',('龙门币',3,1470,720))
    exercise(tmp_path,monkeypatch,'variable_price')


def test_real_stage(tmp_path,monkeypatch):
    exercise(tmp_path,monkeypatch,'normal')

@pytest.mark.parametrize('case',['ordinary','uncertain','bad_total','prior_lock','wrong_account',
                                  'no_config','new_phase','stale','disabled','wrong_item','without_funds'])
def test_real_negative(tmp_path,monkeypatch,case):
    exercise(tmp_path,monkeypatch,case)

SCAN_CASES=['new_auto','finite_only','scan_short','remaining_stock','scan_changed',
            'unclear_card','capped','old_player','just_sold_out','missing_confirm','debit_conflict']


@pytest.mark.parametrize('case',SCAN_CASES)
def test_daily_continues_only_from_completed_native_scan(tmp_path,monkeypatch,case):
    if case=='capped':monkeypatch.setitem(counts,'30103',99)
    exercise(tmp_path,monkeypatch,case)


def exercise(root,m,case):
    import event_map_reuse_v1,starlight_store_close_v1
    m.setattr(event_map_reuse_v1,'standard_frame',lambda p:True)
    m.setattr(starlight_store_close_v1,'return_from_shelf',lambda *args:dict(status='home_verified'))
    now=datetime.now(box.CN)
    run='daily-demo'
    d=root/'outputs/daily_event_extras'/run/'step-0'
    key='a'*64
    task=dict(id='SS@Store@Begin',kind='event_store',finite_only=True,status='requires_live_validation',
        identity=dict(name='商店',currency='测试币',closes=(now+timedelta(days=4)).isoformat()),
        progress_key=key,stock_epoch='fresh',flow_sha256='a'*64)
    packet=dict(run_id=run,event='活动',account_scope=sha256(b'Official:12345678').hexdigest(),
                backend='MAA.exe',tasks=[task],status='pending')
    if case!='no_config' and (case not in SCAN_CASES or case=='finite_only'):
        atomic_json(root/'config/event_infinite_store.json',dict(enabled=True,package='fake',
            uid='99999999' if case=='wrong_account' else '12345678',
            not_before=(now-timedelta(days=1)).isoformat(),confirmed_finite_epochs=[] if case=='new_phase' else [key]))
    atomic_json(root/'index.json',items)
    atomic_json(root/'cache.json',dict(done=True,data=counts,syncTime=(now-timedelta(hours=2 if case=='stale' else 0)).isoformat()))
    m.setattr(pool,'last_event_day',lambda *a:case!='ordinary')
    m.setattr(box,'task_packet',lambda *a:packet)
    m.delenv('ARK_EVENT_TOOLBOX_VALIDATE',raising=False)
    state=NS(coin=0 if case=='without_funds' else 269 if case=='variable_price' else 266,selected=None,paid=[],qty=1)
    def tap(x,y):
        if x==1602:
            state.qty=state.coin//catalog[state.selected][1]
            if case=='capped' and not state.paid:state.qty=2
        elif x==1315:
            state.paid.append(state.selected)
            if case!='uncertain':state.coin-=state.qty*catalog[state.selected][1]
            state.selected=None
        else:
            state.selected=next(k for k,(_,_,u,v) in catalog.items() if (x,y)==(u+100,v+55))
            state.qty=1
    def capture(app,out,tag):
        w=shelf(state.coin)
        if tag=='after' and case=='remaining_stock':w.append(('剩余3',400,490))
        if tag=='after' and case=='unclear_card':w.append(('剩余∞',350,820))
        if state.selected:
            title,price,_,_=catalog[state.selected]
            if case=='wrong_item':title='其他材料'
            w=panel(title,counts[state.selected],price,state.coin,state.qty)
            if case=='bad_total':w[-2]=('999',1490,870)
        path=out/(tag+'.png')
        path.write_bytes(str(w).encode())
        return dict(screenshot=str(path),items=w),w
    app=NS(OUTPUT_DIR=root/'outputs',_RUN_SUMMARY={},_RUN_MUTEX_HANDLE=True,PKG='fake',
           MAA_DEPOT_CACHE=root/'cache.json',MAA_ITEM_INDEX=root/'index.json',MAA_STAGE_ACTIVITY_CACHE=root/'calendar.json',
           _EVENT_TOOLBOX_AUTO_SPEND_ALLOWED=case!='disabled',_maa_task_queue_running=lambda:False,
           wait=lambda n:None,tap=tap)
    m.setattr(pool.gui,'navigate',lambda *args:dict(items=shelf(state.coin),screenshot='shelf'))
    m.setattr(pool.gui,'observe',capture)
    finite=Mock(return_value=dict(status='verified_skip',submitted=False))
    m.setattr(pool.gui,'attempt',finite)
    if case in SCAN_CASES:
        import event_shop_settlement_v1 as payments
        app._AUTO_EVENT_CURRENCY=None if case=='old_player' else case!='finite_only'
        app._maa_install_root=lambda:root
        app.ocr=lambda _:shelf(300 if case in ('scan_changed','just_sold_out','missing_confirm') else 266)
        atomic_json(root/'resource/tasks/Stages/base.json',{'SS@Store@Swipe':{'maxTimes':7}})
        def scan(app,folder,event,task):
            folder.mkdir(exist_ok=True)
            payments.reserve(folder)
            before=folder/'before.png'
            before.write_bytes(b'finite shelf')
            import os
            os.utime(before,(1,1))
            frame,_=pool.gui.observe(app,folder,'after')
            n=6 if case=='scan_short' else 7
            raw=dict(status='gui_submitted_effect_pending',node=task['id'],before=str(before),
                after=frame['screenshot'],native_return='completed',appended=True,submitted=True,
                native_started=True,taskid=1,gui_pid=7,store_trace=[['Swipe',None]]*n,
                progress_events=n,node_counts={'Swipe':n})
            if case in ('just_sold_out','missing_confirm','debit_conflict'):
                raw['store_trace'][:0]=[['ClickItem',None],['Purchase',None],['PurchasedConfirm',None]]
                raw.update(progress_events=n+2,node_counts=dict(Swipe=n,Purchase=1,PurchasedConfirm=1))
                if case=='missing_confirm':del raw['store_trace'][2]
            atomic_json(folder/'action.json',raw)
            return raw
        finite.side_effect=scan
        with starlight_store_close_v1.collect_new(defer_basket=True):
            box.stage(app,run)
        assert finite.call_count==1
        plan=read_message(d.parent/'plan.json')
        if case in ('new_auto','capped','just_sold_out'):
            assert plan['status']=='effect_verified',plan
            receipt=read_message(d/'action.json')
            assert receipt['finite_scan']['native_return']=='completed'
            if case=='just_sold_out':
                info=review.store_feedback(root/'outputs',run)
                assert '300 → 266' in info['summary'] and '266 → 0' in info['summary']
            assert review.store_feedback(root/'outputs',run)['status']=='purchase_verified'
            assert not store_lock(d)[0].exists() and state.coin==0
            assert state.paid==(['30103','30093','4001'] if case=='capped' else ['30103','30073','4001'])
            assert read_message(d/'selection_0_30103.json')['quantity']==(2 if case=='capped' else 6)
        else:
            assert not state.paid
        paid=state.paid.copy()
        box.stage(app,run)
        assert state.paid==paid and finite.call_count==1
        return
    if case=='prior_lock':
        atomic_json(d.parent/'plan.json',packet)
        atomic_json(store_lock(d)[0],dict(step='other'))
    box.stage(app,run)
    plan=read_message(d.parent/'plan.json')
    if case=='disabled':
        assert plan['status']=='verified_skip' and plan['results'][0]['submitted'] is False
    if case in ('normal','ordinary','variable_price'):
        assert state.paid==['30103','30073']+(['4001'] if case!='ordinary' else [])
        assert state.coin==int(case!='normal')
        assert not store_lock(d)[0].exists()
        assert plan['status']=='effect_verified'
        assert review.store_feedback(root/'outputs',run)['status']=='purchase_verified'
    elif case=='uncertain':
        assert state.paid==['30103'] and store_lock(d)[0].exists()
    else:
        assert state.paid==[]
    assert finite.call_count==int(case in ('no_config','wrong_account','new_phase'))
    paid=state.paid.copy()
    box.stage(app,run)
    assert state.paid==paid
    if case in ('normal','ordinary','variable_price'):
        assert app._RUN_SUMMARY['event_toolbox_tail']['status']=='effect_verified'


@pytest.mark.parametrize('case',['paid','after_side','pending_side','wrong_lock','wrong_goods','wrong_balance','wrong_price','no_award'])
def test_recovery_uses_original_frames_only(tmp_path,monkeypatch,case):
    import event_map_reuse_v1
    monkeypatch.setattr(event_map_reuse_v1,'standard_frame',lambda _:True)
    run='daily-offline'
    i=int(case in ('after_side','pending_side'))
    d=tmp_path/'outputs/daily_event_extras'/run/f'step-{i}'
    task=dict(id='SS@Store@Begin',kind='event_store',finite_only=True,
        identity=dict(name='商店',currency='测试币',closes=(datetime.now(box.CN)+timedelta(days=1)).isoformat()))
    pick=dict(item_id='30083',name='轻锰矿',quantity=1,price=30,total=30,before=31)
    q=d/'pool_before_pay_0_30083.png'
    action=dict(kind='infinite_material',run_id=run,node=task['id'],currency='测试币',orders=[],
        pending=dict(pick,quote=str(q)),status='submission_unknown',submitted=None)
    path=d.parent/'plan.json'
    sides=[dict(kind='side',id='mini')] if i else []
    earlier=[dict(id='mini',status='pending' if case=='pending_side' else 'verified_skip')] if i else []
    atomic_json(path,dict(run_id=run,event='活动',account_scope='test',backend='MAA.exe',tasks=sides+[task],
        results=earlier+[dict(action,id=task['id'],submitted=True,status='needs_review')]))
    atomic_json(d/'selection_0_30083.json',pick)
    atomic_json(d/'action.json',action)
    lock=store_lock(d)[0]
    atomic_json(lock,dict(step='other' if case=='wrong_lock' else str(d),status='submission_unsettled'))
    frames={q:panel('轻锰矿',105,31 if case=='wrong_price' else 30,31,1),
        d/'pool_effect_0_30083_0.png':[('获得物资',960,240),('其他' if case=='wrong_goods' else '轻锰矿',960,670)],
        d/'pool_effect_0_30083_1.png':shelf(2 if case=='wrong_balance' else 1)}
    for f in frames:
        if case!='no_award' or not f.name.endswith('_0.png'):f.write_bytes(f.name.encode())
    def engine(f):
        from pathlib import Path
        return [([(x,y)]*4,t,1) for t,x,y in frames[Path(f)]],0
    if case not in ('paid','after_side'):
        with pytest.raises(ValueError):pool.reconcile_pending(d,engine,apply=True)
        assert lock.exists() and read_message(d/'action.json')==action
        return
    assert pool.reconcile_pending(d,engine)['verified_effect']['after']==1
    assert lock.exists() and not (d/'payment_resolution.json').exists()
    pool.reconcile_pending(d,engine,apply=True)
    assert not lock.exists() and pool.payment(path,i)['items'][0]['unit_cost']==30
    assert read_message(path)['results'][:i]==earlier
    with pytest.raises(ValueError):pool.reconcile_pending(d,engine,apply=True)
    from executor_turn_end_v1 import folder,settled
    from daily_post_run_review_v1 import store_reconciled
    issue='当期小游戏／有限库存商店尚待核实；不重打日常关卡'
    summary=dict(run_id=run,findings=[dict(kind='unfinished_workflow',evidence=[issue])])
    mf=tmp_path/'outputs/run_manifests'/(run+'.json')
    data=dict(run_id=run,started_at='2020-01-01T00:00:00+08:00',
              finished_at='2099-01-01T00:00:00+08:00',cleanup_verified=True,status='partial_or_blocked')
    atomic_json(mf,data)
    atomic_json(folder(tmp_path,run)/'pending.json',dict(run_id=run,report=dict(domain_issues=[issue])))
    assert settled(tmp_path,run) and store_reconciled(summary,tmp_path)
    summary['findings'].append(dict(kind='runtime_error_recorded'))
    assert not store_reconciled(summary,tmp_path)
    atomic_json(mf,dict(data,cleanup_verified=False))
    assert not settled(tmp_path,run)
    atomic_json(mf,dict(data,finished_at='2020-01-01T01:00:00+08:00'))
    assert not settled(tmp_path,run)


def test_one_digit_price_panel_and_previous_cell(monkeypatch):
    import numpy as np
    import poll_frames_v1
    img=np.zeros((1080,1920,3),dtype=np.uint8)
    img[46:69,1830:1840]=180
    monkeypatch.setattr(poll_frames_v1,'image_of',lambda _:img)
    rows=panel('龙门币',20000,1,1,1)[:-1]
    app=NS(_ocr_engine=NS(text_recognizer=lambda _:([('1',.99),('1',.99)],0)))
    assert pool.read_quote(app,dict(screenshot='sample'),rows,'龙门币')['balance']==1
    img[46:69,1812:1816]=180
    assert pool.read_quote(app,dict(screenshot='sample'),rows,'龙门币') is None


def test_pay_number_crops_must_agree(monkeypatch):
    import numpy as np
    import poll_frames_v1
    monkeypatch.setattr(poll_frames_v1,'image_of',lambda _:np.zeros((1080,1920,3),dtype='uint8'))
    rows=panel('RMA70-12',100,40,25,0)
    del rows[-2]
    for last,expected in [('0',0),('8',None)]:
        def read(images):
            assert [i.shape[:2] for i in images]==[(59,81),(94,148)]
            return [('0',.98),(last,.99)],None
        q=pool.read_quote(NS(_ocr_engine=NS(text_recognizer=read)),dict(screenshot='frame'),rows,'RMA70-12')
        assert q['total']==expected
