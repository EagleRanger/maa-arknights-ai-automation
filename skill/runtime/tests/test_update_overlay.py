"""Replay the Dec 19 popup without launching MAA or submitting any real queue."""
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from contextlib import contextmanager
import pytest
import maa_daily_update_policy_v1 as policy
from test_maa_update_dialog_bound import snapshot
import json
import maa_queue_recovery_v1 as recovery


def app_for_policy(tmp_path):
    path = tmp_path / 'config'; path.mkdir()
    (path/'gui.new.json').write_text(json.dumps({'Update': {
        'CheckOnStartup': True, 'AutoDownloadUpdatePackage': True,
        'AutoInstallUpdatePackage': False, 'DoNotShowUpdate': False}}))
    def write(p, data):
        from pathlib import Path
        Path(p).write_text(json.dumps(data))
    return NS(MAA_CONFIG=str(path), MAA_ROOT=str(tmp_path), OUTPUT_DIR=str(tmp_path/'outputs'),
        _RUN_SUMMARY={}, _atomic_write_json=write, _launch_maa_for_background_control=Mock(), wait=Mock(), log=Mock())


@contextmanager
def fake_queue(app, **kwargs):
    yield


def layout():
    ua,app,rows,nodes=snapshot()
    main,dialog=rows
    main.update(pid=180452,hwnd=40189972,width=1600,height=1200)
    dialog.update(pid=180452,hwnd=40372272,owner=40189972,width=670,height=344)
    ua.ControlFromHandle.return_value.ProcessId=main['pid']
    nodes[0].Name='新版本下载完成'
    nodes[1].AutomationId='Confirm'
    nodes[2].AutomationId='Cancel'
    nodes.extend([NS(ControlTypeName='PaneControl',Name=''),
        NS(ControlTypeName='ButtonControl',Name='',AutomationId='PART_ButtonClose',
           IsEnabled=True,IsOffscreen=False,GetInvokePattern=Mock()),
        NS(ControlTypeName='ButtonControl',Name='',AutomationId='ButtonIcon',
           IsEnabled=True,IsOffscreen=True,GetInvokePattern=Mock())])
    return ua,app,rows,nodes


@pytest.mark.parametrize('case',['ownership','other_action','extra','mislabel','busy','double','hidden','changed','no_id'])
def test_never_confirm_a_partial_dialog(case):
    ua,app,rows,nodes=layout()
    if case=='ownership':rows[1]['owner']=0
    if case=='other_action':nodes[0].Name='是否立即退出 MAA？'
    if case=='extra':nodes[4].AutomationId='Other'
    if case=='mislabel':nodes[1].AutomationId='Cancel'
    if case=='busy':app._maa_task_queue_running=lambda:True
    if case=='double':nodes.append(nodes[2])
    if case=='hidden':nodes[2].IsOffscreen=True
    if case=='changed':nodes[2].ProcessId=2020
    if case=='no_id':nodes[2].AutomationId=''
    with patch('maa_window_handle_v2.inventory',return_value=rows):
        assert not policy.update_dialog(ua,app,True)
    for btn in (nodes[1],nodes[2],nodes[4]):btn.GetInvokePattern.assert_not_called()

def test_first_window_policy_through_real_queue_wrapper(tmp_path,monkeypatch):
    import sys
    ua,fixture,rows,nodes=layout()
    monkeypatch.setitem(sys.modules,'uiautomation',ua)
    app=app_for_policy(tmp_path)
    app._maa_task_queue_running=lambda:False
    app._maa_process_exists=lambda:True
    app.MAA_PATH='fixture'
    app.MAA_GUI_LOG=tmp_path/'gui.log'
    app.MAA_GUI_LOG.touch()
    app._uia_descendants=fixture._uia_descendants
    app._startup_ai_wait=Mock(side_effect=AssertionError('unnecessary manual intervention'))
    times=[]
    app.wait=lambda n:times.append(n)
    def current(_):
        if nodes[2].GetInvokePattern.return_value.Invoke.called:return [dict(rows[0],enabled=True)]
        return rows
    app.run_maa_daily_tasks=Mock(return_value=True)
    old=app.run_maa_daily_tasks
    with patch('maa_window_handle_v2.inventory',side_effect=current), \
         patch.object(recovery,'BASE',fake_queue),policy.boundary(app),recovery.boundary(app):
        assert app.run_maa_daily_tasks(enabled_tasks={'UserDataUpdate'})
        assert app.run_maa_daily_tasks(enabled_tasks={'Fight'})
    assert [c.kwargs['enabled_tasks'] for c in old.call_args_list]==[{'UserDataUpdate'},{'Fight'}]
    assert app._RUN_SUMMARY['maa_update_policy']['deferred'] is True
    assert not app._RUN_SUMMARY['maa_update_policy'].get('accepted_at_initial_startup')
    nodes[2].GetInvokePattern.return_value.Invoke.assert_called_once()
    for n in (1,4,5):nodes[n].GetInvokePattern.assert_not_called()
    app._launch_maa_for_background_control.assert_not_called()
    assert sum(times)<10


@pytest.mark.parametrize('target',[(None,None),(180453,40189972),(180452,123)])
def test_must_restore_same_enabled_window(target):
    if not hasattr(policy,'settle_gui'):pytest.skip('standalone queue has a separate bounded window reader')
    clock=[0]
    choose=Mock(return_value=(180452,40189972))
    def step(n):clock[0]+=n
    assert not policy.settle_gui(lambda:(*target,''),choose,step,lambda:clock[0],timeout=12)
    choose.assert_called_once()


def test_a_real_defer_does_not_become_approval_on_a_later_probe():
    ua,app,rows,nodes=layout()
    with patch('maa_window_handle_v2.inventory',return_value=rows):
        assert policy.update_dialog(ua,app,True)==(180452,40189972)
        nodes[4].IsOffscreen=True
        nodes[0].Name='是否立即更新 MAA？（重启进程）'
        assert not policy.update_dialog(ua,app,True)
    nodes[1].GetInvokePattern.assert_not_called()
    nodes[2].GetInvokePattern.return_value.Invoke.assert_called_once()


def test_same_owner_readback_before_submit():
    order=[]
    ready=Mock(side_effect=[False,True])
    app=NS(_maa_daily_settle_initial_update=ready,_maa_process_exists=lambda:True,
           run_maa_daily_tasks=lambda enabled_tasks:order.append('submit') or True,
           _startup_ai_wait=lambda *_:order.append('recheck'),_RUN_SUMMARY={})
    with patch.object(recovery,'BASE',fake_queue),recovery.boundary(app):
        assert app.run_maa_daily_tasks(enabled_tasks={'UserDataUpdate'})
    assert order==['recheck','submit']
