"""Offline only: no foreground input, real CLI, task submission or window."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
import json
import pytest
from ark_host.cooperation_v1 import atomic_json
from event_store_review_v1 import store_feedback
from event_shop_settlement_v1 import store_lock
import owned_app_exit_v1 as shutdown
import executor_result_notice_v1 as notice
import starlight_store_route_v1 as route


def test_prepared_is_pending_and_lock_means_read_only(tmp_path):
    run='daily-test';out=tmp_path/'outputs';p=out/'daily_event_extras'/run
    task=dict(id='SS@Store@Begin',kind='event_store',finite_only=True,
              identity=dict(name='星光集市',currency='小仙女的赠礼',closes='sample'))
    row=dict(status='prepared',id=task['id'],submitted=False,detail='MAA.exe 窗口未就绪')
    plan=dict(run_id=run,backend='MAA.exe',account_scope='test',event='星星不愿入睡',tasks=[task],results=[row])
    atomic_json(p/'plan.json',plan)
    assert store_feedback(out,run)['action']=='verify_store'
    lock,_=store_lock(p/'step-0')
    atomic_json(lock,dict(submitted=None))
    assert store_feedback(out,run)['action']=='readback_only'
    lock.unlink()
    action=p/'step-0/action.json';atomic_json(action,dict(submitted=None))
    assert store_feedback(out,run)['action']=='readback_only'
    action.unlink()
    # The daily entry has ended, but payment/cleanup may still be unresolved.
    notify=Mock(return_value=True)
    notice.stage(tmp_path,run,{},('test','message','pending'))
    manifest=dict(run_id=run,finished_at='test',status='completed',cleanup_verified=False)
    def release():
        atomic_json(out/'run_manifests'/(run+'.json'),manifest)
        return notice.confirm(tmp_path,run,notify,busy=lambda:False)
    with pytest.raises(ValueError):release()
    manifest['cleanup_verified']=True
    with pytest.raises(ValueError):release()
    notify.assert_not_called()
    row.update(status='verified_skip')
    atomic_json(p/'plan.json',plan)
    assert release()=='visible' and release()=='already_claimed'
    notify.assert_called_once()


@pytest.mark.parametrize('other', ['none','second','reused','active'])
def test_hidden_manager(tmp_path,monkeypatch,other):
    app=NS(BASE=tmp_path,MUMU_CLI=tmp_path/'mumu-cli.exe')
    procs=[NS(pid=11,create_time=lambda:2 if other=='reused' else 1)]
    if other=='second':procs.append(NS(pid=22,parents=lambda:[]))
    monkeypatch.setattr(shutdown,'windows',lambda _:[])
    monkeypatch.setattr(shutdown,'processes',lambda _:procs)
    atomic_json(shutdown.manager_record(app),dict(exe=str(tmp_path/'MuMuNxMain.exe'),pid=11,born=1))
    def cli(*args,**kw):
        if args==('main','close'):
            assert other=='none'
            procs.clear()
        return NS(returncode=0,stdout=json.dumps([dict(error_code=0,is_process_started=other=='active',is_android_started=False)]))
    app._run_mumu=cli
    result=shutdown.close_manager(app)
    assert (result=='exited')==(other=='none')
    assert shutdown.manager_record(app).exists()==(other!='none')


@pytest.mark.parametrize('changed',[False,True])
def test_real_click_path_window_pinned_until_reservation(monkeypatch,changed):
    import maa_window_handle_v2 as hw, maa_announcement_lookup_v2 as announcements
    import tools.maa_gui_control_v1 as controls, uiautomation as ua
    app=NS(MAA_PATH='MAA.exe',_maa_task_queue_running=lambda:False,
           _maa_process_ids=lambda:{8},_find_real_maa_window=Mock(return_value=None))
    main=NS(ProcessId=8,NativeWindowHandle=7)
    row=dict(pid=8,hwnd=7,title='MAA',owner=0,enabled=True,visible=False,class_name='HwndWrapper[MAA]')
    monkeypatch.setattr(hw,'inventory',lambda _:[row])
    monkeypatch.setattr(announcements,'find',lambda *_:None)
    monkeypatch.setattr(ua,'ControlFromHandle',lambda hwnd:main)
    button=NS(IsEnabled=True,ControlTypeName='ListItemControl',GetSelectionItemPattern=lambda:NS(IsSelected=True))
    def named(win,name,*args):
        if changed and name=='Link Start!':row['pid']=9
        return [button]
    reserve=Mock();invoke=Mock()
    monkeypatch.setattr(controls,'named',named)
    monkeypatch.setattr(controls,'select',Mock())
    monkeypatch.setattr(controls,'invoke',invoke)
    monkeypatch.setattr(route.gui,'time',NS(sleep=Mock()))
    with route.boundary():
        if changed:
            with pytest.raises(ValueError):route.gui.click_start(app,'活动商店',reserve)
        else:assert route.gui.click_start(app,'活动商店',reserve)==8
    app._find_real_maa_window.assert_not_called()
    assert reserve.call_count==invoke.call_count==int(not changed)
