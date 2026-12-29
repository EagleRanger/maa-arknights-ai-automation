"""Post-exit evidence for the original run. Synthetic only; never pops a window."""
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import psutil
import pytest
import owned_app_exit_v1 as shutdown
import executor_turn_end_v1 as end
import executor_result_notice_v1 as notice

@pytest.mark.parametrize('case',['slow','old','different','never','busy'])
def test_wait_only_for_the_same_closing_gui(tmp_path,monkeypatch,case):
    gui=tmp_path/'gui.log'
    marker=b'Shutdown called by OnClose'
    gui.write_bytes(marker)
    calls=[]
    def wait(timeout):
        calls.append(timeout)
        if timeout==20 or case=='never':raise psutil.TimeoutExpired(timeout)
    proc=NS(wait=wait)
    def closing(path,process):
        if case!='old':gui.write_bytes(marker+b'\n'+marker)
    close=Mock(side_effect=closing)
    monkeypatch.setattr(shutdown,'request_close',close)
    seen=iter([[proc],[object()] if case=='different' else [proc],[]])
    monkeypatch.setattr(shutdown,'processes',lambda _:next(seen))
    app=NS(MAA_PATH='test',MAA_GUI_LOG=gui,_maa_task_queue_running=Mock(side_effect=[False,case=='busy']))
    if case=='slow':shutdown.close_maa(app)
    else:
        with pytest.raises(RuntimeError,match='未退出'):shutdown.close_maa(app)
    assert calls==([20,160] if case in ('slow','never') else [20])
    close.assert_called_once()


def setup(root):
    run='daily-20261227-000001-case1'
    t=lambda s:'2026-12-27T12:'+s+'+08:00'
    vec=dict(run_id=run,sealed=True,steps={'maa.Award':dict(status='completed')})
    issues=sorted(notice.CLEANUP_ISSUES)
    m=dict(run_id=run,started_at=t('05:32'),finished_at=t('40:59'),cleanup_verified=False,
           status='partial_or_blocked',business_complete=False,report_domain_issues=issues,
           run_summary=dict(daily_execution_vector=vec,extra_task_awards=[dict(identity=[111,'Award',2])]),
           execution_accounting=dict(issues=[]))
    path=notice.folder(root,run)
    report=dict(final_daily_chains_ok=True,processes_remaining={'MAA':True},daily_execution_vector=vec,
                workflow_completed=False,domain_issues=issues)
    manifest=root/'outputs/run_manifests'/(run+'.json')
    def save(p,obj):
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(obj),encoding='utf8')
    save(path.parent/'task_axis.json',dict(run_id=run,closed=True,pending=[],current=None))
    save(manifest,m)
    save(path/'pending.json',dict(run_id=run,report=report,rendered=['test','test','partial']))
    return run,path,manifest,save,dict(run_id=run,recorded_at=t('43:48'),main_manifest_unchanged=True,
        main_manifest_status=m['status'],status='cleanup_verified_after_main_script_released',
        scope='post_run_manual_cleanup_verification',
        observed_initial_cleanup_issue=dict(at=t('40:22'),processes_still_visible_to_main_hook=['MAA']),
        followup_evidence=dict(maa=dict(pid=111,gui_log_shutdown_called=t('40:19'),gui_log_exited=t('40:48'),
                    process_check='MAA_EXITED'),mumu=dict(control_shutdown_rc=0,main_close_rc=0,
                    info_v_all_after=dict(is_process_started=False,is_android_started=False)),
                    log_window=dict(pid=123,close_main_window_requested=True,remaining=False),
                    remaining_processes=[],shared_services_preserved=True))


@pytest.mark.parametrize('case',['ok','missing','pid','other','clock','vm','log','queue','partial','unknown','accounting'])
def test_only_closed_cleanup_gap_accepts_and_claims_once(tmp_path,case):
    run,path,source,save,follow=setup(tmp_path)
    m=json.loads(source.read_bytes())
    assert not end.settled(tmp_path,run)
    key=end._receipt_change(tmp_path,run)
    after=follow['followup_evidence']
    if case=='pid':after['maa']['pid']=999
    if case=='other':follow['run_id']='another'
    if case=='clock':follow['recorded_at']=m['started_at']
    if case=='vm':after['mumu']['info_v_all_after']['is_process_started']=True
    if case=='log':after['log_window']['remaining']=True
    if case=='queue':save(path.parent/'task_axis.json',dict(run_id=run,closed=False))
    if case=='partial':m['report_domain_issues'].append('理智足够1次')
    if case=='unknown':m['run_summary']['daily_execution_vector']['steps']['maa.Award']['status']='unknown'
    if case=='accounting':m['execution_accounting']['issues']=['err']
    save(source,m)
    raw=source.read_bytes()
    if case!='missing':save(path.parent/'cleanup_followup.json',follow)
    ok=case=='ok'
    assert end.settled(tmp_path,run) is ok
    assert end.daily_outcome(tmp_path,run,m)[0]['business_complete'] is ok
    window=Mock(return_value=True)
    if ok:
        assert key!=end._receipt_change(tmp_path,run)
        assert notice.confirm(tmp_path,run,window,busy=lambda:False,settled_all=True)=='visible'
        assert notice.confirm(tmp_path,run,window,busy=lambda:False,settled_all=True)=='already_claimed'
        assert window.call_count==1 and window.call_args.args[0]['all_cleaned'] is True
    else:
        with pytest.raises(ValueError):notice.confirm(tmp_path,run,window,busy=lambda:False,settled_all=True)
        window.assert_not_called()
    assert raw==source.read_bytes()
