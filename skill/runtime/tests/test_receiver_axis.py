"""No devices, MAA control or actual timers. Exercise the installed CLI and same-owner hooks."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch

import pytest
import ark
from ark_host.cooperation_v1 import atomic_json,read_message
import receiver_context_v1 as ctx
import receiver_session_v1 as session
import task_axis_v1 as axis


def test_same_directive_at_boundary_returns_to_plan(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    monkeypatch.setattr(ctx,'integration',lambda _:None)
    run='daily-offline'
    out=tmp_path/'outputs/daily_cooperation'/run
    events=[]
    def visit(port,claim_tasks):
        assert port._evening_free_panel and not claim_tasks
        events.append('collect')
        return dict(complete=True,home_verified=True,operator_assignment_taps=0,drone_taps=0,new_queues=0)
    def event():
        events.append('event')
        args=['axis','--run-id',run,'--action','harvest','--revision','0','--request-id','abc','--source','user']
        assert ark.main(args)==ark.main(args)==0
        assert axis.view(out/axis.STATE)['revision']==1
        with pytest.raises(ValueError):ark.main([s if s!='harvest' else 'pause' for s in args])
        return True
    port=NS(_RUN_SUMMARY={},_maa_task_queue_running=lambda:False,goto_main_menu=lambda:True,
            _run_full_event_steps=event,_run_full_optional_sss_step=lambda:events.append('sss') or True,
            _run_full_final_daily_step=lambda:events.append('tail') or True)
    engine=NS(run_scope=lambda a:a._run_full_event_steps() and a._run_full_optional_sss_step() and a._run_full_final_daily_step())
    with patch('daily_base_notifications_v3.collect',side_effect=visit),axis.daily(port,engine,out,run,visit_free=ctx.free_visit):
        assert engine.run_scope(port) is True
    assert events==['event','collect','sss','tail']
    row=read_message(out/axis.STATE)
    assert row['closed'] and row['insert']['status']=='verified' and not row['unapplied']
    assert 'completion_claimed' in capsys.readouterr().out


@pytest.mark.parametrize('bad',['unverified','pending','busy','different_owner'])
def test_failed_insert_cannot_approve_tail(tmp_path,bad):
    app=NS(_RUN_SUMMARY={},_maa_task_queue_running=lambda:bad=='busy',goto_main_menu=lambda:True)
    if bad=='different_owner':
        (tmp_path/'claim').touch()
        atomic_json(tmp_path/'receipt.json',dict(owner='someone',ok=True,returned_home=True))
    result=dict(complete=True,home_verified=bad!='unverified',pending_panel_action=bad=='pending')
    with patch('daily_base_notifications_v3.collect',return_value=result) as collect:
        assert ctx.free_visit(app,'run',tmp_path)['ok'] is False
        assert collect.call_count==int(bad not in ('busy','different_owner'))


def test_serialized_receipt_submission_and_ack(tmp_path):
    atomic_json(tmp_path/'receipt.json',dict(run_id='same',controller_pid=os.getpid(),status='awaiting_ai'))
    command=dict(action='observe',request_id='test-number')
    with ThreadPoolExecutor(2) as pool:
        rows=list(pool.map(lambda _:session.submit(tmp_path,command),range(2)))
    assert sorted(r['status'] for r in rows)==['deduplicated_not_completed','submitted_not_completed']
    paths=list((tmp_path/'commands').glob('*.json'))
    assert len(paths)==1
    atomic_json(paths[0].with_suffix('.ack.json'),dict(status='returned'))
    assert session.submit(tmp_path,command)['ack']['status']=='returned'
    with pytest.raises(ValueError,match='冲突'):session.submit(tmp_path,dict(command,action='home'))


@pytest.mark.parametrize('bad',['', 'pending', 'missing', 'home', 'queue', 'unverified'])
def test_visit_reuse_requires_the_actual_collection_result(tmp_path,bad):
    app=NS(_RUN_SUMMARY={},_maa_task_queue_running=lambda:False,goto_main_menu=Mock(return_value=True))
    note=dict(complete=True,home_verified=True)
    prior=dict(owner='run',status='verified',ok=True,returned_home=True,collection=note)
    if bad=='pending':note['pending_panel_action']={'kind':'trust'}
    if bad=='missing':prior.pop('collection')
    if bad=='home':note['home_verified']=False
    if bad=='queue':note['new_queues']=1
    if bad=='unverified':prior['status']='collecting'
    (tmp_path/'claim').touch()
    atomic_json(tmp_path/'receipt.json',prior)
    with patch('daily_base_notifications_v3.collect',side_effect=AssertionError):
        result=ctx.free_visit(app,'run',tmp_path)
    assert result['ok'] is (not bad)
    assert read_message(tmp_path/'receipt.json')==prior
