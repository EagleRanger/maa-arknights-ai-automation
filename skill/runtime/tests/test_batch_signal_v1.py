"""Offline pass/fail boundaries of the actual batch, finish and weekly dispatch seams."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest

from ark_modules.core import Result,Step,Dispatcher,Module
from ark_modules.orchestration import Context
from operator_batch_recovery_v1 import operator_anchor
import operation_collection_v1 as closeout
import terminal_affairs_v1 as weekly


def test_one_account_weekly_evidence_and_new_account_navigation(tmp_path,monkeypatch):
    import arknights_daily_runtime_v12 as a
    when=datetime(2026,12,2);key=a._annihilation_week_key(when);book={'weeks':{}}
    monkeypatch.setattr(a,'_load_annihilation_progress',lambda:book)
    assert a.annihilation_due(when)
    for bad in ({'status':'completed'},{'status':'completed','jade_earned':1700,'jade_max':1800}):
        book['weeks'][key]=bad;assert a.annihilation_due(when)
    book['weeks'][key]={'status':'completed','jade_earned':1800,'jade_max':1800}
    assert not a.annihilation_due(when)
    # A real path is required; only the labelled tab is clickable, no static coordinate.
    start=tmp_path/'first';start.touch()
    frames=iter([start,'detail-A','detail-B'])
    table=[('每周报酬',250,260),('合成玉',270,290),('1200',350,290),('／',380,290),('1600',413,290)]
    tap=Mock();monkeypatch.setattr(a,'goto_terminal_main',lambda:True);monkeypatch.setattr(a,'goto_main_menu',lambda:True)
    monkeypatch.setattr(a,'shot',lambda _:next(frames));monkeypatch.setattr(a,'ocr',lambda f: [('常态事务',960,1004)] if f==start else table)
    monkeypatch.setattr(a,'tap',tap);monkeypatch.setattr(a,'wait',lambda _:None);monkeypatch.setattr(a,'_maa_task_queue_running',lambda:False)
    assert a._read_terminal_annihilation_weekly_progress()==(1200,1600)
    tap.assert_called_once_with(960,1004)
    assert weekly.weekly_value([('击杀',1,1),('400/400',2,3)]) is None


def test_independent_runs_dependency_waits_and_unknown_stops_new_input():
    calls=[]
    def op(name,res):return Module(lambda _:calls.append(name) or res)
    engine=Dispatcher({'missing':op('missing',Result('blocked','前置缺项',data={'before_action':True})),
        'pass':op('pass',Result('succeeded','已验',('game.png',))),
        'uncertain':op('uncertain',Result('partial','付款回读未知',data={'next':'reconcile_effect'}))})
    r=engine.run([Step('first','missing'),Step('needs-first','pass',requires=('first',)),Step('other','pass'),
                  Step('pay','uncertain'),Step('must-not-pay-again','pass')])
    assert calls==['missing','pass','uncertain'] and r['needs-first'].status=='skipped'
    assert r['must-not-pay-again'].data['blocked_by']=='pay'


def test_wrong_profile_is_deferred_then_next_operator_runs(tmp_path,monkeypatch):
    import paradox_batch_v1 as batch
    from test_paradox_batch_v1 import setup_batch,G_ROSTER
    session,ctx,targets,native,inspect,box=setup_batch(tmp_path,monkeypatch,count=2)
    first=targets[-1]
    old=inspect.side_effect
    def read(app,t,*args):
        if t==first:return dict(state='profile_identity_unverified',evidence=['wrong-person.png'])
        return old(app,t,*args)
    inspect.side_effect=read
    read_ocr=session.app.ocr
    session.app.ocr=lambda frame:G_ROSTER if frame.startswith('operator_batch_return') else read_ocr(frame)
    result=batch.batch_module(session,{'scope':'all'},ctx,{},None)
    assert result.status=='partial' and native.call_count==1 and result.data['cleared_count']==1
    assert result.data['unknown'][0]['target']==first and result.data['unknown'][0]['anchor']['page']=='roster'
    assert result.data['next']=='continue_independent' and not result.data['all_clear_verified']


def test_confirm_overlay_blocks_batch_recovery():
    from test_paradox_batch_v1 import G_ROSTER
    a=NS(_RUN_MUTEX_HANDLE=1,_maa_task_queue_running=lambda:False,shot=lambda _:1,
         ocr=lambda _:G_ROSTER+[('确认支付',950,650)],tap=Mock(),wait=Mock())
    assert not operator_anchor(a,lambda:120)['verified']
    a.tap.assert_not_called()


def test_finish_rechecks_live_badge_even_if_same_epoch_never_replays_successful_siblings(tmp_path,monkeypatch):
    import base_todo_signal_v1 as signals
    import daily_base_notifications_v3 as notices
    from ark_modules import exit_tail
    ctx=Context('run','flow','rev','2026-12-02T12:00:00+08:00','2026-12-02T13:00:00+08:00','owner')
    worker=Mock();worker.available.return_value=True;worker.collect.return_value=Result('succeeded','已核',('receipt',))
    monkeypatch.setattr(exit_tail,'ExitTail',lambda *a,**kw:worker)
    signal=Mock(side_effect=[{'status':'pending','count':5},{'status':'pending','count':7},{'status':'clear'},
                             {'status':'pending','count':2},{'status':'unknown'}]);monkeypatch.setattr(signals,'observe_home',signal)
    inspect=Mock(side_effect=[{'complete':False,'reason':'notification_template_unverified'},
        {'complete':True,'remaining_non_one_click_notices':['干员休整']},{'complete':True},{'complete':False}])
    monkeypatch.setattr(notices,'collect',inspect)
    def run(k):return closeout.collect(object(),tmp_path,ctx,k,owns_control=lambda _:True,clock=lambda:None)
    assert run('A')['status']=='partial' and run('A')['status']=='succeeded'
    assert run('A')['notifications']['reason']=='home_badge_absent_verified' and inspect.call_count==2
    assert run('A')['base_badge']['count']==2 and inspect.call_count==3
    assert [c.args[0] for c in worker.collect.call_args_list]==[('Recruit',),('Award',)]
    assert run('B')['status']=='partial' and worker.collect.call_count==4


def test_finish_does_not_subsume_other_operations_or_uncertain_payments():
    import receiver_session_v1 as session
    def state(epoch):
        rows={'a':{'task':'daily.collect','status':'partial','data':{'operation_id':'same'}},
              'b':{'task':'daily.collect','status':'succeeded','evidence':['new'],'data':{'operation_id':epoch}}}
        return {'run_id':'sample','requested_steps':[{'key':k,'task':v['task']} for k,v in rows.items()],'results':rows}
    assert session.selected_result(state('same'))['business_complete']
    assert not session.selected_result(state('other'))['business_complete']
    s=state('same');s['results']['a']['status']='unknown'
    assert not session.selected_result(s)['business_complete']


@pytest.mark.parametrize('auto',[False,True])
def test_actual_public_host_continues_independent_step_after_local_precheck(tmp_path,monkeypatch,auto):
    import ark, receiver_session_v1 as host
    calls=[]
    app=NS(BASE=str(tmp_path),PKG='test',_RUN_SUMMARY={},_initialize_current_run_evidence_boundary=lambda:None,
           _ensure_execution_plan=lambda _:True,_maa_task_queue_running=lambda:False,
           cleanup_after_task=lambda **kw:None,_running_process_images=lambda _:[],start_log_viewer=lambda **kw:True)
    class Owner:
        def __init__(self,*args,**kw):self.deadline=kw['deadline']
        def acquire(self):return True
        def start(self):return True
        def owns(self,*a):return True
        def release(self):return True
    class Session:
        def __init__(self,*a,**kw):pass
        def execute(self,task,*args):calls.append(task);return Result('succeeded','verified',('proof',))
    def check(task,*args):
        if task=='base.prepare':raise ValueError('missing own shift plan')
    monkeypatch.setattr('ark_host.environment.EnvironmentOwner',Owner);monkeypatch.setattr('receiver_operations_v1.Session',Session)
    monkeypatch.setattr('operator_optional_inspection_v1.frame',lambda *a:{'screenshot':'sample'})
    monkeypatch.setattr(ark,'check_task',check)
    out=tmp_path/'outputs/batch'
    rows=[dict(key='base',task='base.prepare'),dict(key='dependent',task='base.infrast',requires=['base']),
          dict(key='independent',task='daily.mall')]
    (out/'commands').mkdir(parents=True)
    if not auto:(out/'commands/finish.json').write_text('{"action":"finish_goal"}')
    monkeypatch.setattr(host,'custom_daily_report',lambda *a:{'visible':True})
    config={'account_key':'test','game_package':'test','auto_finish_custom_daily':auto}
    if auto:config['current_goal']={'id':'daily'}
    assert host.serve(app,rows,out,config,sleep=lambda s:pytest.fail('unexpected wait after known safe deferral'))==2
    import json
    s=json.loads((out/'receipt.json').read_bytes())
    assert calls==['daily.mall','daily.collect'] and s['cleanup_verified'] and not s['business_complete']
    assert s['results']['base']['data']['next']=='continue_independent' and s['held_dependencies']=={'dependent':['base']}
