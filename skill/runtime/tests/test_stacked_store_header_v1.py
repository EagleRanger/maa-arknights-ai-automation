from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import json

import event_toolbox_gui_v1 as gui
from daily_event_toolbox_v1 import PROFILES

def test_shelf_identity_does_not_depend_on_artwork(tmp_path):
    shop=json.loads(PROFILES.read_bytes())['seasons']['未许之地|2026-12-16T04:00:00+08:00']['shop']
    task=dict(kind='event_store',identity=shop,id='SS@Store@Begin',finite_only=True)
    shelf=[('平流层售楼处',265,165),('平流层售楼处',309,262),
           ('关闭时间:2026/12/3003:59',1699,243),('剩余3',663,480),('1247',1806,58)]
    assert gui.page_ready(task,shelf)
    for x,y in [(265,165),(309,262),(1130,411),(1860,785)]:
        # One title, no English, no OCR count, moved footer. MAA checks stock.
        assert gui.page_ready(task,[('平流层售楼处',x,y),(shelf[2][0],270,770),shelf[-1]])
    assert not gui.page_ready(task,shelf[2:])
    assert not gui.page_ready(task,shelf[:-1])
    assert not gui.page_ready(task,[*shelf[:2],*shelf[3:]])
    assert not gui.page_ready(task,shelf+[('确认购买',1130,720)])
    assert not gui.page_ready(task,[(shop['name'],500,780),(shop['currency'],880,220),shelf[-1]])
    assert not gui.page_ready(dict(task,finite_only=False),[shelf[0],shelf[2],shelf[-1]])
    for k,v in [('name','他店'),('currency','其它币'),('closes','2026-12-31T04:00:00+08:00')]:
        assert not gui.page_ready(dict(task,identity=dict(shop,**{k:v})),shelf)
    shelf=shelf[1:]
    ambiguous=[('9',1703,55),*shelf]
    assert not gui.page_ready(task,ambiguous)
    app=SimpleNamespace(wait=Mock(),tap=Mock(),goto_main_menu=Mock())
    with patch.object(gui,'observe',side_effect=[({},ambiguous),({},ambiguous),({'items':shelf},shelf)]):
        assert gui.navigate(app,tmp_path,'未许之地',task)['items']==shelf
    with patch.object(gui,'observe',return_value=({},ambiguous)) as read:
        assert gui.navigate(app,tmp_path,'未许之地',task) is None and read.call_count==3
    app.tap.assert_not_called()
    app.goto_main_menu.assert_not_called()


def test_daily_finite_choice_not_a_second_approval(tmp_path,monkeypatch):
    import daily_event_toolbox_v1 as box
    monkeypatch.delenv('ARK_EVENT_TOOLBOX_VALIDATE',raising=False)
    shop=json.loads(PROFILES.read_bytes())['seasons']['未许之地|2026-12-16T04:00:00+08:00']['shop']
    task=dict(kind='event_store',identity=shop,id='SS@Store@Begin',finite_only=True,progress_key='stock',
              status='requires_live_validation',flow_sha256='a'*64)
    for i,(allowed,active,scope,expect) in enumerate([
        (True,task,'a'*64,1),(False,task,'a'*64,0),(True,task,'run:unbound',0),
        (True,dict(task,finite_only=False),'a'*64,0),(True,dict(task,identity=None),'a'*64,0),
        (True,dict(task,status='unlimited_guard_unverified'),'a'*64,0)]):
        rid='case-'+str(i)
        packet=dict(run_id=rid,account_scope=scope,event='未许之地',tasks=[active])
        app=SimpleNamespace(_RUN_SUMMARY={},OUTPUT_DIR=tmp_path,_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED=allowed)
        with patch.object(box,'task_packet',return_value=packet),patch.object(box,'flow_admitted',return_value=False),\
             patch.object(gui,'attempt',return_value=dict(status='no_event_currency',submitted=False,
                          before='observed.png',whole_store_empty=False)) as attempt:
            assert box.stage(app,rid) is True
            assert attempt.call_count==expect
            if expect:
                assert packet['results'][0]['status']=='verified_skip'
                assert box.stage(app,rid) is True and attempt.call_count==1


def test_daily_store_feedback_is_for_the_player(tmp_path):
    from ark_host.cooperation_v1 import atomic_json
    from receiver_context_v1 import daily_status
    run='daily-summary'
    out=tmp_path/'outputs'
    atomic_json(out/'run_manifests'/(run+'.json'),dict(run_id=run,finished_at='done',cleanup_verified=True))
    def read(feedback):
        with patch('event_store_review_v1.store_feedback',return_value=feedback):
            return daily_status(tmp_path,dict(run_id=run),lambda _:False)
    row=read(dict(status='purchase_verified',summary='实付 25，余额 10。',
                  items=[dict(item='信物',quantity=1),dict(item='信物',quantity=1)]))
    assert '信物 ×2' in row['store'] and '余额 10' in row['store']
    row=read(dict(action='readback_only'))
    assert row['next_action']=='readback_only' and '不重复购买' in row['store']
    plan=out/'daily_event_extras'/run/'plan.json'
    for state,word in [('verified_skip','余额为 0'),('account_budget_not_enabled','不花活动币')]:
        atomic_json(plan,dict(run_id=run,results=[dict(id='SS@Store@Begin',status=state,
            reason='no_event_currency',submitted=False)]))
        assert word in read({})['store']
    atomic_json(plan,dict(run_id=run,results=[dict(id='SS@Store@Begin',status='verified_skip',
        reason='no_affordable_offer',submitted=False,stop=dict(before=24,minimum_eligible_price=25))]))
    assert '24' in read({})['store'] and '25' in read({})['store']
    atomic_json(out/'run_manifests'/(run+'.json'),dict(run_id=run,status='partial_or_blocked',
        finished_at='2026-12-24T12:30:00+08:00',cleanup_verified=True))
    empty=dict(status='no_debit_verified',summary='余额 265，未扣款。')
    with patch('executor_turn_end_v1.settled',return_value=True):
        row=read(empty)
        assert row['next_action']=='report' and row['business_complete'] and row['status']=='completed'
        assert row['manifest_status']=='partial_or_blocked'
        basket=read(dict(status='purchase_verified',summary='无限池：龙门币×40。',
                         items=[dict(item='龙门币',quantity=2,pack=20)]))
        assert basket['store']=='无限池：龙门币×40。'
    with patch('executor_turn_end_v1.settled',return_value=False):
        assert not read(empty)['business_complete']
