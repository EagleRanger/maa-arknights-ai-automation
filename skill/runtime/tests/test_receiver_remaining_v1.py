from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock
import json
import pytest
from ark_modules.core import Result
from ark_host.cooperation_v1 import atomic_json
from receiver_operations_v1 import binding
from receiver_catalog_v1 import validate
import receiver_store_followup_v1 as follow
import event_signin_discovery_v6 as discovery

HOME=[('终端',1450,250),('任务',1150,875),('基建',1450,920),
      ('采购中心',1250,735),('公开招募',1500,765),('仓库',1800,935)]


def test_credit_toast_rechecks_bell_on_new_frame_without_navigation(monkeypatch):
    import daily_base_notifications_v1 as notifications
    import base_todo_signal_v1 as detector
    from unittest.mock import call
    badge={'status':'pending','entry':(1471,909)}
    app=N(_RUN_SUMMARY={},_base_closeout_observation=badge,wait=Mock(),tap=Mock(),log=Mock(),
          shot=Mock(side_effect=['covered','clear','panel']),goto_main_menu=Mock(return_value=True),
          _maa_task_queue_running=lambda:False,ocr=lambda p:{
              'covered':[('进驻总览',150,162),('获得信用点20',1700,130)],
              'clear':[('控制中枢',1200,153)],'panel':[('干员休整',190,910)]}[p])
    monkeypatch.setattr(notifications,'bell_position',lambda p:None)
    monkeypatch.setattr(detector,'native_bell',lambda _,p:dict(x=1808,y=140) if p=='clear' else None)
    # A template hit alone cannot prove the bell isn't obscured. Supply
    # real BGR pixels to the visibility check, including a dark counterexample.
    import numpy as np
    frame=np.zeros((1080,1920,3),dtype=np.uint8)
    monkeypatch.setattr(detector,'image',lambda path,_:frame if path=='clear' else None)
    bell=dict(x=1808,y=140)
    assert not detector.visible_bell('clear',[],bell)
    frame[112:168,1776:1840]=(230,144,14)
    frame[130:150,1798:1818]=255
    assert not detector.visible_bell('clear',[('获得信用点20',1700,130)],bell)
    out=notifications.collect(app)
    assert out['before']=='clear' and out['complete']
    assert app.tap.call_args_list==[call(1471,909),call(1808,140),call(412,187)]


def test_two_verified_empty_home_views_are_not_a_claim(monkeypatch):
    app=N(_maa_task_queue_running=lambda:False,ocr=lambda _:HOME,shot=Mock(side_effect=['a','b']),
          wait=Mock(),tap=Mock())
    monkeypatch.setattr(discovery,'home_control',lambda *_:None)
    monkeypatch.setattr(discovery,'home_award_probe',lambda *_:{'icon':.23})
    result=discovery.service(app)
    assert result['status']=='checked' and result['claimed_count']==0
    assert result['observation_scope']=='visible_home_entries_only'
    assert not result['all_event_rewards_claimed']
    app.tap.assert_not_called()


def test_stage_uses_real_dynamic_import_and_does_not_duplicate_attempt(tmp_path):
    app=N(_event_execution_stages=lambda e:e['stages'],_event_stage_modes=lambda e,s:['normal'],
          clear_event_stage=Mock(return_value='timeout'),_PUBLIC_TASK_MAX_ATTEMPTS=2)
    session=N(app=app,output=tmp_path,queue_idle=lambda:True,
              event=lambda args:dict(stages=[dict(display='T-2',internal='sample_02')]))
    _,handler=binding('activity.stage')
    value=handler(session,dict(event='sample',stage='T-2',layer='normal'),N(owner='one'),{},'activity.stage')
    assert value.status=='unknown'
    assert app.clear_event_stage.call_count==1
    assert app.clear_event_stage.call_args.kwargs=={'mode':'normal','max_attempts':2}


def test_farm_final_uses_this_batches_two_consistent_readings_only():
    from ark_modules.domains.farming import after_batch,farm_receipt
    phase='activity_funded_after_1'
    row=dict(phase=phase,verified=True,samples=[0,0],value=0,evidence='final.png')
    paid=dict(stage='DS-7',unit_cost=21,status='below_unit_cost',final_balance=0,
              batches=[dict(after=0,actual_runs=10,sanity_consumed=210)])
    summary=dict(funded_activity=paid,stamina_observations={phase:row})
    capture=Mock(return_value=row)
    owner=N(queue_idle=lambda:True,app=N(_capture_stamina_observation=capture))
    balance=after_batch(summary,{},'DS-7',21)
    assert farm_receipt(owner,'DS-7',21,True,balance=balance).status=='succeeded'
    capture.assert_not_called()
    assert not after_batch(summary,{phase:row},'DS-7',21)
    assert not after_batch(summary,{},'DS-8',21)
    row['samples']=[70,0]
    assert not after_batch(summary,{},'DS-7',21)
    row['samples']=[0,0]
    paid['batches'][0]['sanity_consumed']=189
    assert not after_batch(summary,{},'DS-7',21)


def test_finite_requires_verified_same_owner_activity_and_is_not_repeated(tmp_path,monkeypatch):
    import event_toolbox_gui_v1 as gui
    rid='receiver-test'
    source='daily-'+datetime.now(follow.CN).strftime('%Y%m%d')+'-test'
    atomic_json(tmp_path/'run_manifests'/(source+'.json'),dict(run_id=source,finished_at='closed',
        existing_sanity_only=True,cleanup_verified=True,status='partial_or_blocked',
        run_summary=dict(game_runtime_target=dict(package='test'),event=dict(name='test'))))
    app=N(OUTPUT_DIR=str(tmp_path),PKG='test',_maa_install_root=lambda:tmp_path,
          _maa_version_from_deps=lambda *a:'6.23.3')
    session=N(app=app,owns_control=lambda _:True,queue_idle=lambda:True)
    monkeypatch.setattr(follow,'identity',lambda *a:'98765432')
    t=dict(id='SS@Store@Begin',kind='event_store',finite_only=True,status='requires_live_validation',
           identity=dict(name='shop',currency='only',closes='2099-01-01T12:00:00+08:00'))
    monkeypatch.setattr(follow,'prepare_packet',lambda *a:dict(tasks=[t],account_scope='test',event='test',run_id=rid))
    def buy(port,folder,*a):
        atomic_json(folder/'action.json',{'submitted':True,'native_return':'completed'})
        return dict(submitted=True,native_return='completed')
    send=Mock(side_effect=buy)
    monkeypatch.setattr(gui,'attempt',send)
    args=dict(event='test',shop='shop',currency='only',source_run_id=source,uid='98765432',finite_only=True)
    with pytest.raises(ValueError):validate('activity.finite_store',dict(args,finite_only=False))
    previous={}
    call=lambda opts:follow.run(session,opts,N(run_id=rid,owner='only'),previous)
    assert call(args).status=='blocked'
    for operation in ('activity.farm','activity.rewards'):
        path=tmp_path/(operation+'.json')
        atomic_json(path,dict(run_id=rid,status='succeeded',operation=operation,inputs={'event':'test'}))
        previous[operation]=Result('succeeded','confirmed',(str(path),),dict(run_id=rid,audit=str(path)))
    assert call(dict(args,uid='98765431')).status=='blocked'
    assert call(dict(args,currency='wrong')).status=='blocked'
    send.assert_not_called()
    assert call(args).status==call(args).status=='partial'
    send.assert_called_once()


def test_followup_requires_original_completed_turn_exact_cleanup_and_is_once(tmp_path):
    from executor_result_notice_v1 import folder
    source='daily-20261212-test'
    d=folder(tmp_path,source)
    atomic_json(d/'turn.json',dict(thread='executor',turn='morning'))
    atomic_json(d/'observed_end.json',dict(turn='morning',event='task_complete'))
    atomic_json(tmp_path/'outputs/run_manifests'/(source+'.json'),dict(run_id=source,cleanup_verified=True,finished_at='past'))
    receipt=tmp_path/'outputs/resume/receipt.json'
    steps=[dict(key=name,task=name,inputs=dict(source_run_id=source,event='sample')) for name in
           ('activity.farm','activity.rewards','activity.finite_store','daily.collect')]
    results={r['key']:dict(status='succeeded',task=r['task'],data={},detail='verified',evidence=['test']) for r in steps}
    results['activity.farm']['data']=dict(event='sample',stage='DS-6',unit_cost=21,final_balance=dict(verified=True,value=0),
        funded=dict(status='below_unit_cost',batches=[dict(actual_runs=10,sanity_consumed=210)]))
    results['activity.finite_store'].update(status='skipped',data={'skip_verified':True})
    status=dict(run_id='receiver-test',status='closed',finished_at='now',controller_released=True,
                remaining=[],requested_steps=steps,results=results)
    atomic_json(receipt,status)
    b=dict(thread='executor',turn='followup',source_turn='morning',continuation=str(receipt))
    show=Mock(return_value=True)
    def check(turn='followup'):
        return follow.finish_notice(tmp_path,source,b,'task_complete',turn,show,lambda:False)
    assert check()=='not_settled'
    atomic_json(receipt,dict(status,cleanup_verified=True))
    assert check('morning')=='unrelated_turn'
    assert check()=='visible' and check()=='already_claimed'
    show.assert_called_once()


def test_actual_display_path_without_ui(monkeypatch,tmp_path):
    import executor_result_notice_v1 as notice
    import ark_window_style as display
    import visible_window_v1 as window
    launch=Mock(return_value=N(pid=321))
    monkeypatch.setattr(display,'launch',launch)
    monkeypatch.setattr(window,'wait_visible',lambda p,t:p.pid==321 and t=='result')
    monkeypatch.setattr(notice,'__file__',str(tmp_path/'notifier.py'))
    assert notice.show({},('result','已完成','verified'))
    launch.assert_called_once()
    assert json.loads(launch.call_args.args[1].read_text('utf-8'))['title']=='result'


def test_signin_pending_after_an_input_or_foreign_audit_is_not_read_as_empty(tmp_path):
    p=tmp_path/'receipt.json'
    data=dict(run_id='mine',audit=str(tmp_path/'modules/a.json'),reason='expanded_activity_inventory_unverified',
              home_verified=True,actions=[],entries=[],claimed_count=0)
    state=dict(run_id='mine',results=dict(s=dict(task='activity.signin',status='partial',data=data)))
    atomic_json(Path(data['audit']),dict(operation='activity.signin',run_id='other',status='partial'))
    assert follow.review_empty_signin(tmp_path,p,state,'s') is None
    data['actions']=['tap']
    assert follow.review_empty_signin(tmp_path,p,state,'s') is None


def test_reconcile_uses_packaged_reader(tmp_path,monkeypatch):
    import local_ocr_v6_small_v2 as installed
    from tools.reconcile_event_gui_receipt_v1 import file_ocr
    from contextlib import nullcontext
    monkeypatch.setattr(installed,'reader',lambda:nullcontext(lambda path:([([(0,0),(2,0),(2,4)],'日',1)],0)))
    assert file_ocr(tmp_path/'test.png')==[('日',1,2)]


def test_store_from_closed_verified_activity_only(tmp_path):
    import hashlib
    p=tmp_path/'outputs/prev/receipt.json'
    args=dict(source_run_id='daily-20261212-x',event='test',uid='12345678',shop='shop',currency='coins',finite_only=True)
    steps=[dict(key=k,task=t,inputs={}) for k,t in [('s','activity.signin'),('f','activity.farm'),
            ('r','activity.rewards'),('x','activity.finite_store'),('c','daily.collect')]]
    steps[3].update(requires=['f','r'],inputs=args)
    results={s['key']:dict(task=s['task'],status='succeeded',data={},evidence=['test'],detail='verified')
             for s in steps if s['key']!='x'}
    results['f'].update(status='partial',data=dict(stage='DS-7',event='test',unit_cost=21,
        funded=dict(stage='DS-7',unit_cost=21,status='below_unit_cost',final_balance=0,
            batches=[dict(before=210,after=0,sanity_consumed=210,requested=10,actual_runs=10)]),
        observed_farm=dict(stage='DS-7',status='completed',actual_runs=10,sanity_consumed=210,sanity_remaining=0)))
    for k in ('f','r'):
        row=results[k];audit=p.parent/'modules'/(k+'.json')
        atomic_json(audit,dict(run_id='receiver-test',operation=row['task'],inputs=dict(event='test'),status=row['status'],result=row))
        row['data'].update(audit=str(audit),run_id='receiver-test')
    doc=dict(context=dict(started_at='2026-12-12T09:00:00+00:00'),run_id='receiver-test',client='test',
             status='closed',remaining=[],controller_released=True,cleanup_verified=True,finished_at='now',
             frames=[dict(items=[['UID:12345678',150,625]])],requested_steps=steps,results=results,
             held_dependencies={'x':['f']})
    def check(**kw):
        atomic_json(p,dict(doc,**kw))
        ref=dict(args,closed_source='outputs/prev/receipt.json',receipt_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
        return follow.reviewed_chain(tmp_path,ref)
    assert check()['run_id']=='receiver-test'
    assert check(cleanup_verified=False) is None
    assert check(controller_released=False) is None
    assert check(held_dependencies={}) is None
    assert check(frames=[dict(items=[['UID:99999999',150,625]])]) is None
    results['f']['data']['funded']['final_balance']=1
    assert check() is None


def test_partial_lobby_keeps_observing_same_transition(tmp_path,monkeypatch):
    import starlight_store_route_v1 as route
    app=N(tap=Mock(),wait=Mock())
    name='星光集市';event='星星不愿入睡';currency='小仙女的赠礼'
    task=dict(kind='event_store',identity=dict(name=name,currency=currency))
    frames=iter([[('attention',81,50),(event,425,640)],
                 [('白日梦集',1208,1032),('美梦时间',1549,1022),(currency,740,1059)],
                 [(event,400,933),(name,973,1021),(currency,817,988)],
                 [('ready',1200,600)]])
    monkeypatch.setattr(route.gui,'observe',lambda a,o,t:({'screenshot':t},next(frames)))
    monkeypatch.setattr(route.gui,'page_ready',lambda t,w:w[0][0]=='ready')
    import scan_retry_v1
    monkeypatch.setattr(scan_retry_v1,'recover',lambda a,p,w,**kw:w)
    assert route.route(app,tmp_path,event,task)['screenshot']=='shop_lobby_0'
    assert [c.args for c in app.tap.call_args_list]==[(425,640),(973,971)]


def test_paused_store_resume_requires_fresh_frame():
    from receiver_resume_v1 import decision
    row=dict(run_id='test',status='awaiting_ai',environment_ready=True,
             requested_steps=[dict(key='store',task='activity.finite_store')],
             store_navigation=dict(key='store',seq=2),current_frame_seq=2)
    assert decision(row)['next']=='recover_current_page'
    assert decision(dict(row,current_frame_seq=3))['next']=='continue_remaining'
    assert decision(dict(row,current_frame_seq=3,results={'store':dict(status='unknown')}))['next']=='reconcile_effect'


def test_wait_for_actual_toolbox_late_window(monkeypatch):
    import starlight_store_route_v1 as route,maa_announcement_lookup_v2 as notices,maa_window_handle_v2 as handles
    import tools.maa_gui_control_v1 as control
    clock=Mock(side_effect=[0,1,70,80])
    win=object();dialog=object()
    app=N(MAA_PATH='MAA.exe',_maa_task_queue_running=lambda:False,_dismiss_maa_announcement=Mock())
    monkeypatch.setattr(route,'time',N(monotonic=clock,sleep=Mock()))
    monkeypatch.setattr(handles,'find',Mock(side_effect=[None,win]))
    monkeypatch.setattr(notices,'find',Mock(side_effect=[None,dialog]))
    monkeypatch.setattr(control,'named',lambda *_:[N(IsEnabled=True)])
    assert route.wait_main_window(app,None) is win
    app._dismiss_maa_announcement.assert_called_once_with(dialog)


def test_window_readback_is_same_receipt_only(monkeypatch,tmp_path):
    state=dict(run_id='receiver-test',requested_steps=[dict(key='shop',task='activity.finite_store',
        inputs=dict(source_run_id='daily-test'))],results=dict(shop=dict(status='blocked',detail='MAA.exe 窗口未就绪',
        data=dict(before_action=True))))
    action=dict(taskid=1,native_started=True,submitted=True,native_return='completed',after='test.png')
    folder=tmp_path/'outputs/daily_event_extras/receiver-test/step-0'
    atomic_json(folder/'action.json',action)
    monkeypatch.setattr(follow,'store_feedback',lambda *_:dict(status='purchase_verified',summary='verified',evidence='test'))
    assert follow.window_readback(tmp_path,state,'daily-test') is state
    atomic_json(folder/'window_resume.json',dict(run_id='receiver-test',prior=dict(submitted=False),result=action))
    assert follow.window_readback(tmp_path,state,'daily-test')['results']['shop']['status']=='succeeded'
    assert state['results']['shop']['status']=='blocked'
    atomic_json(folder/'action.json',dict(action,taskid=2))
    assert follow.window_readback(tmp_path,state,'daily-test') is state
