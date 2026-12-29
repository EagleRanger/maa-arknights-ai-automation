"""Offline negative and positive controls: attempt counts are not clear counts."""
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import pytest
import fight_outcome_v1 as f


def queue(*stages,code='A-EX-6',count=1,closed=True):
    rows=[]
    def add(kind,**fields):
        body=dict(uuid='demo',taskid=2,taskchain='Fight',**fields)
        rows.append('[2026-01-01 10:00:00.%03d][INF][Px212][Tx7] Assistant::append_callback | '%len(rows)
                    +kind+' '+json.dumps(body,separators=(',',':')))
    add('TaskChainStart')
    for index,(stars,refund) in enumerate(stages):
        add('SubTaskExtraInfo',what='FightTimes',details=dict(times_finished=index*count,sanity_cost=15*count,series=count))
        add('SubTaskExtraInfo',what='StageDrops',details=dict(stage=dict(stageCode=code),stars=stars,
            cur_times=count,drops=[dict(itemId='AP_GAMEPLAY',dropType='SANITY_DROP',quantity=refund)] if refund else []))
    add('SubTaskExtraInfo',what='FightTimes',details=dict(times_finished=count*len(stages),finished=True))
    if closed:add('TaskChainCompleted')
    return '\n'.join(rows)


def check(log,n=1,limit=10):
    return f.verdict(None,'A-EX-6',log,dict(runs=n) if n else None,limit)


@pytest.mark.parametrize('log,n,reason',[
    (queue((0,15)),1,'sanity_refunded'),(queue((3,15)),1,'sanity_refunded'),
    (queue((0,0)),1,'zero_stars'),(queue((2,0)),1,'not_three_stars'),
    (queue((3,0),code='A-EX-8'),1,'wrong_stage'),
    (queue((3,0),(0,0)),2,'zero_stars'),(queue((0,0),(3,0)),2,'zero_stars'),
    (queue((3,0),closed=False),1,'incomplete_or_multiple_chains'),
    (queue((3,0)).replace('StageDrops','other'),1,'incomplete_or_multiple_chains'),
    (queue((3,0)).replace('Px212','Px12',1),1,'unreconciled_batch'),
    (queue((3,0)).replace('"taskid":2','"taskid":9',1),1,'unreconciled_batch')])
def test_no_false_wins(log,n,reason):
    proof=check(log,n)
    assert proof['status'] not in ('verified','no_runs') and proof['reason']==reason


def test_series_and_dedup():
    log=queue((3,0),count=10)
    assert check(log+'\n'+log,10)['runs']==10
    assert check(log,1)['runs']==10
    assert check(log,1,1)['status']=='unknown'
    assert check(queue((3,0),(3,0)),2)['runs']==2
    assert check(queue(),0)['status']=='no_runs'
    assert check(queue((3,0))+'\n'+queue((0,0)).replace('10:00','10:01'))['status']=='unknown'


def test_no_drop_stage_is_not_a_result():
    with patch.object(f,'raw_verdict') as raw:
        for flag,status in [(True,'verified'),(False,'not_cleared'),(None,'unknown')]:
            raw.return_value=flag,'raw.png'
            assert check(queue((3,0),code='_INVALID_'))['status']==status
        assert raw.call_count==3

def test_integration_real_parser():
    from arknights_daily_runtime_v12 import _parse_fight_times_evidence
    from funded_activity_v1 import boundary
    submit=Mock(return_value=True)
    app=NS(_RUN_SUMMARY={},_run_full_event_steps=Mock(),_configure_fight=Mock(),
           mode_event=Mock(),run_maa_daily_tasks=submit,wait_maa_complete=lambda:True,log=Mock(),
           _get_current_maa_run_log=Mock(),_parse_fight_times_evidence=_parse_fight_times_evidence)
    def run(log):
        app._get_current_maa_run_log.return_value=log
        app._configure_fight({},'A-EX-6',1,current_stage=True)
        assert app.run_maa_daily_tasks(enabled_tasks={'Fight'})
        return app.wait_maa_complete()
    with boundary(app):
        with pytest.raises(RuntimeError,match='sanity_refunded'):run(queue((0,15)))
        assert run(queue((3,0))) is True
        assert run(queue()) is True
        assert app.run_maa_daily_tasks(enabled_tasks={'Fight'})
        assert app.wait_maa_complete() # Weekly queue without a named proxy
    assert app.run_maa_daily_tasks is submit and submit.call_count==4
    assert [x['status'] for x in app._RUN_SUMMARY['proxy_outcomes']]==['not_cleared','verified','no_runs']


def test_replay_fallback_and_no_battle():
    app=NS(verify_battle=Mock())
    def clear(event,stage,**kw):
        if stage:app.verify_battle()
        return True  # stale badge
    app.clear_event_stage=clear
    with f.boundary(app):
        assert app.clear_event_stage({},False) is True
        for state in ('failed','timeout','cleared','maa_formation_stall','perfect'):
            app.verify_battle.return_value=state
            assert (app.clear_event_stage({},True,force_replay=True) is True)==(state=='perfect')
        assert app.clear_event_stage({},False,force_replay=True) is not True
    assert app.clear_event_stage is clear


def test_both_checkpoint_consumers_agree():
    from event_map_reuse_v1 import remaining_progress
    ev=dict(name='test',kind='rerun',start='now',replay_stages=['A-6','A-7','A-8'])
    rows={s:dict(status='completed',actual_runs=1) for s in ev['replay_stages']}
    rows['A-6']['sanity_refund']=15
    rows['A-7']['failed_runs']=1
    rows['A-8']['stars']=0
    ledger=dict(event_start='now',stages=rows)
    app=NS(_completed_event_task_replays=Mock(),_load_event_progress=lambda:{'events':{'test':dict(task_replay=ledger)}})
    with f.boundary(app):
        assert app._completed_event_task_replays(ev)=={'A-7'}
        assert remaining_progress(app,ev)==[('A-6','normal'),('A-8','normal')]
        ledger['event_start']='old'
        assert app._completed_event_task_replays(ev)==set() and remaining_progress(app,ev) is None

@pytest.mark.parametrize('stars,refund,expected',[(0,15,False),(3,15,False),(3,0,True)])
def test_runtime_does_not_checkpoint_a_refunded_attempt(stars,refund,expected,tmp_path):
    import arknights_daily_runtime_v12 as app
    from funded_activity_v1 import boundary
    from contextlib import contextmanager
    stage='A-EX-6'
    event=dict(name='example',kind='rerun',start='now',replay_stages=[stage],
               stages=[dict(display=stage)],sanity_costs={stage:15})
    @contextmanager
    def configure(change,*a):
        change({})
        yield
    submit=Mock(return_value=True)
    with patch.multiple(app,log=Mock(),write_status=Mock(),_RUN_SUMMARY={},
            _CURRENT_RUN_LAST_STAMINA_BATTLE_AT=None,
            EVENT_PROGRESS_FILE=str(tmp_path/'checkpoint.json'),
            get_active_event=lambda:event,_prepare_event_farm_stage=lambda *a:True,
            verify_event_navigation_ready=lambda ev:True, _ACTIVE_EXECUTION_PLAN={},
            reload_maa_after_config_switch=Mock(),_configure_fight=Mock(),
            _get_current_maa_run_log=lambda:queue((stars,refund)),
            temporary_maa_config=configure,run_maa_daily_tasks=submit,
            wait_maa_complete=lambda **kw:True,_update_event_progress=Mock()),boundary(app):
        assert app.mode_event_rerun_tasks(event) is expected
        assert submit.call_count==1
        assert (stage in app._completed_event_task_replays(event)) is expected
        assert (app._RUN_SUMMARY['event']['farm']['status']=='completed') is expected
        if expected:
            assert app.mode_event_rerun_tasks(event) is True
            assert submit.call_count==1
        else:
            app._get_current_maa_run_log=lambda:queue((3,0)).replace('StageDrops','Missing')
            assert app.mode_event_rerun_tasks(event) is False
            assert submit.call_count==2
            assert app.mode_event_rerun_tasks(event) is False
            assert submit.call_count==2

@pytest.mark.parametrize('selected,busy,after_same,after_checked,taps,ok',[
    (True,False,True,False,1,True),(True,True,True,False,0,False),
    (True,False,False,False,1,False),(True,False,True,True,1,False),
    (False,False,True,False,0,True)])
def test_normal_copilot_only_disables_confirmed_proxy(selected,busy,after_same,after_checked,taps,ok):
    rows=[('A-EX-6',1450,145),('代理指挥',1776,888),('开始行动',1766,986)]
    select=Mock(return_value=True)
    app=NS(log=Mock(),_select_event_stage_mode=select, tap=Mock(),wait=Mock(),shot=lambda k:'after',
           ocr=lambda path:rows if after_same else rows[1:],
           _maa_task_queue_running=lambda:busy,
           _event_proxy_command_selected=lambda p:selected if p=='before' else after_checked,
           _event_stage_detail_confirmed=lambda t,s,r:r[0][0]==s)
    with f.boundary(app):
        result=app._select_event_stage_mode('A-EX-6','normal',rows,'',detail_path='before')
        assert (result is True)==ok
        assert app.tap.call_count==taps and select.call_count==int(ok)
        app._select_event_stage_mode('A-EX-6','challenge',rows,'',detail_path='before')
        assert app.tap.call_count==taps and select.call_count==int(ok)+1


@pytest.mark.parametrize('previous',[False,True])
@pytest.mark.parametrize('case,expected',[
    ('clear','completed'),('timeout','result_unknown'),('wait_error','result_unknown'),
    ('empty','result_unknown'),('wrong','result_unknown'),('loss','failed'),
    ('stamina','pending_stamina'),('not_started','failed')])
def test_rerun_ack_survives_restart_and_season_change(tmp_path,case,expected,previous):
    """Re-enter the real replay worker after a controller returns without a result."""
    from contextlib import contextmanager
    import arknights_daily_runtime_v12 as app
    from funded_activity_v1 import boundary
    stage='A-EX-6'
    event=dict(name='example',kind='rerun',start='this-year',replay_stages=[stage],
               stages=[dict(display=stage)],sanity_costs={stage:15})
    path=tmp_path/'ledger.json'
    old=dict(event_start='last-year',stages={'A-EX-5':dict(status='completed',actual_runs=1),
        stage:dict(status='result_unknown')})
    if previous:
        path.write_text(json.dumps({'events':{'example':{'task_replay':old},'other':{'keep':True}}}))
    @contextmanager
    def configure(change,*args):
        change({})
        yield
    submit=Mock(return_value=case!='not_started')
    wait=Mock(return_value=case!='timeout',side_effect=TimeoutError('read') if case=='wait_error' else None)
    log=queue((0 if case=='loss' else 3,0),code='XX-6' if case=='wrong' else stage)
    restore=Mock(return_value='stamina' if case=='stamina' else False)
    with patch.multiple(app,log=Mock(),write_status=Mock(),_RUN_SUMMARY={},
            _CURRENT_RUN_LAST_STAMINA_BATTLE_AT=None,EVENT_PROGRESS_FILE=str(path),
            get_active_event=lambda:event,_prepare_event_farm_stage=lambda *a:True,
            verify_event_navigation_ready=lambda ev:True,_ACTIVE_EXECUTION_PLAN={},
            reload_maa_after_config_switch=Mock(),_configure_fight=Mock(),
            _get_current_maa_run_log=lambda:queue() if case in ('empty','stamina') else log,
            shot=Mock(return_value='empty'),_open_restore_and_consume_expiring_potion_after_zero_fight=restore,
            temporary_maa_config=configure,run_maa_daily_tasks=submit,
            wait_maa_complete=wait,_update_event_progress=Mock()):
        with boundary(app):
            result=app.mode_event_rerun_tasks(event)
            assert result==('stamina_exhausted' if case=='stamina' else case=='clear')
            assert submit.call_count==1
            data=app._load_event_progress()['events']
            current=data['example']['task_replay']
            assert current['event_start']==event['start']
            assert set(current['stages'])=={stage}
            assert current['stages'][stage]['status']==expected
            assert app._RUN_SUMMARY['event']['task_replay']['event_start']==event['start']
            if previous:
                assert data['other']=={'keep':True}
                assert old in data['example']['task_replay_history']
        if expected in ('completed','result_unknown'):
            with patch.object(app,'_RUN_SUMMARY',{}),boundary(app):
                assert app.mode_event_rerun_tasks(event) is (expected=='completed')
                assert submit.call_count==wait.call_count==1


def test_direct_challenge_writes_only_current_season_and_keeps_prior_receipt(tmp_path):
    import arknights_daily_runtime_v12 as app
    from datetime import datetime
    p=tmp_path/'progress.json'
    key='A-EX-8:challenge'
    event=dict(name='repeat',start='season-2',kind='rerun',sanity_costs={'A-EX-8':18})
    prior=dict(event_start='season-1',stages={key:dict(status='deferred',updated_at=datetime.now().isoformat())})
    p.write_text(json.dumps({'events':{'repeat':{'task_replay':prior}}}))
    raw=p.read_bytes()
    with patch.multiple(app,EVENT_PROGRESS_FILE=str(p),_RUN_SUMMARY={},_update_event_progress=Mock()),f.boundary(app):
        assert not app._event_task_replay_deferred_today(event,key)
        assert p.read_bytes()==raw
        app._update_event_task_replay(event,key,'completed','fresh result')
        assert app._completed_event_task_replays(event)=={key}
        assert app._RUN_SUMMARY['event']['task_replay']['event_start']==event['start']
        assert app._load_event_progress()['events']['repeat']['task_replay_history']==[prior]
