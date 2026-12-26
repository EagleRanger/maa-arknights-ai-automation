"""Same daily entry, no VM or external calls."""
from datetime import datetime,timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
import daily_event_toolbox_v1 as box
import event_toolbox_gui_v1 as gui
import event_map_reuse_v1 as maps
from ark_host.cooperation_v1 import atomic_json,read_message

NOW=datetime(2026,12,2,12,tzinfo=box.CN)
TITLE='试验长街'
terminal=[('ATTENTION',890,120),('SideStory',870,250),('作战已结束',1100,270),(TITLE,1100,350)]


@pytest.mark.parametrize('left,updated,revisit',[(0,False,False),(1,False,True),(23,False,True),(1,True,False)])
def test_revisit_material_only_settlement(tmp_path,monkeypatch,left,updated,revisit):
    app,_=setup_case(tmp_path,monkeypatch)
    old=box.exchange_packet(app,'old',NOW)
    row=dict(kind='infinite_material',last_event_day=False,stop=dict(before=left))
    if updated:row['cashout_allowed']=True
    stamp=box.exchange_stamp(app,old['exchange'])
    atomic_json(stamp,dict(closed=True,source='old',scope=old['exchange']))
    atomic_json(stamp.parent.parent/'old/plan.json',dict(old,status='verified_skip',results=[row]))
    assert bool(box.exchange_packet(app,'new',NOW))==revisit
    app.tap.assert_not_called()


def test_new_active_event_does_not_erase_old_store(tmp_path,monkeypatch):
    app,account=setup_case(tmp_path,monkeypatch)
    monkeypatch.setattr(box,'task_packet',lambda *a:dict(event='新活动'))
    runs=[]
    def stage(port,rid,packet):
        runs.append((rid,packet['event']))
        port._RUN_SUMMARY['event_toolbox_tail']=dict(status='verified_skip',event=packet['event'])
        return True
    monkeypatch.setattr(box,'_run_packet',stage)
    assert box.stage(app,'daily-new')
    assert runs==[('daily-new','新活动'),('daily-new-exchange',TITLE)]
    summary=app._RUN_SUMMARY['event_toolbox_tail']
    assert summary['event']=='新活动' and summary['exchange_tail']['event']==TITLE


def test_expired_card_routes_only_to_store():
    assert maps.terminal_card(terminal,TITLE,strict=True) is None
    assert maps.terminal_card(terminal,TITLE,strict=True,exchange=True)==(1100,350)
    for bad in [terminal[:-1],terminal+[(TITLE,901,300)],terminal+[('购买数量',1240,640)],
                terminal[:2]+[('作战已结束',500,300),terminal[-1]],terminal[1:]]:
        assert not maps.terminal_card(bad,TITLE,exchange=True)


def setup_case(root,m):
    import activity_phase_v1
    now=NOW
    class Clock(datetime):
        @classmethod
        def now(cls,*a):return NOW
    m.setattr(box,'datetime',Clock)
    account=dict(client='demo',uid='12345678')
    m.setattr(activity_phase_v1,'account_proof',lambda app:(account,root/'home.png'))
    when='2026-11-01T04:00:00+08:00'
    shop=dict(name='活动店铺',currency='兑换券',closes='2026-12-05T04:00:00+08:00')
    path=root/'profiles.json'
    atomic_json(path,dict(seasons={TITLE+'|'+when:dict(shop=shop)}))
    m.setattr(box,'PROFILES',path)
    atomic_json(root/'cache/gui/StageActivityV2.json',{'Official':{'sideStoryStage':{
        'NEW':{'Activity':dict(StageName=TITLE,TimeZone=8,UtcStartTime='2026/11/01 04:00:00',
                               UtcExpireTime='2026/12/02 03:59:59')}}}})
    atomic_json(root/'resource/tasks/Stages/base.json',{'SS@Store@Begin':{},'SS@Store@Purchase':{},
        'SS@Store@CheckUnlimited':dict(next=['Stop'])})
    a=NS(OUTPUT_DIR=root/'outputs',BASE=root,PKG='demo',_RUN_SUMMARY={'flow_target':{'type':'mainline'}},
         _RUN_MUTEX_HANDLE=True,_maa_task_queue_running=lambda:False,_maa_install_root=lambda:root,
         _maa_version_from_deps=lambda _: '6.23.5',_plan_allows=lambda k:k=='event_task_claim',
         _drain_reward_sequence=Mock(return_value=1),tap=Mock(),back=Mock(),wait=lambda n:None,
         goto_main_menu=Mock(return_value=True),
         _EVENT_TOOLBOX_AUTO_SPEND_ALLOWED=True)
    return a,account

@pytest.mark.parametrize('case',['success','claim_unverified','wrong_tab','locked','free'])
def test_normal_tail_unclaimed_reward(tmp_path,monkeypatch,case):
    app,account=setup_case(tmp_path,monkeypatch)
    app._EVENT_TOOLBOX_AUTO_SPEND_ALLOWED=case!='free'
    if case=='claim_unverified':app._drain_reward_sequence.return_value=0
    lobby=[('活动任务',800,880),('活动店铺',220,605)]
    frames=[terminal,lobby,[('活动任务',100,100),('一键领取',1230,230)],
            [('活动任务',100,100),('已领取',1210,415)],[('活动任务',100,100),('已领取',1210,415)],lobby]
    if case=='wrong_tab':frames[2]=[('日常任务',100,100),('一键领取',1230,230)]
    def seen(port,out,tag):return dict(screenshot=tag),frames.pop(0)
    monkeypatch.setattr(gui,'observe',seen)
    buy=Mock(return_value=dict(status='no_event_currency',submitted=False,before='shelf',
                               whole_store_empty=False,return_home=dict(status='home_verified')))
    monkeypatch.setattr(gui,'attempt',buy)
    if case=='locked':
        from event_shop_settlement_v1 import store_lock
        packet=box.exchange_packet(app,'daily-new',NOW)
        step=app.OUTPUT_DIR/'daily_event_extras/daily-new/step-0'
        atomic_json(step.parent/'plan.json',packet)
        atomic_json(store_lock(step)[0],dict(step='other'))
    box.stage(app,'daily-new')
    result=app._RUN_SUMMARY['event_toolbox_tail']
    if case in ('wrong_tab','locked','claim_unverified'):
        assert result['status']=='needs_review' and not result.get('exchange_closed')
        assert app._drain_reward_sequence.call_count==int(case=='claim_unverified')
        if case=='locked':app.tap.assert_not_called()
        buy.assert_not_called()
        return
    assert result['exchange_closed'] and result['earned_rewards']['claimed_buttons']==1
    assert app.tap.call_count==3 and buy.call_count==int(case!='free')
    assert not box.exchange_packet(app,'next',NOW)
    account['uid']='12345679'
    assert box.exchange_packet(app,'another',NOW)
    assert not box.exchange_packet(app,'early',NOW-timedelta(days=1))
    assert not box.exchange_packet(app,'late',NOW+timedelta(days=4))
