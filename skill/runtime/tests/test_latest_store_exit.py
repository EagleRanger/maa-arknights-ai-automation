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


@pytest.mark.parametrize('case',[
    'owned','preexisting','other_vm','two_roots','pid_reused','popup','small',
    'not_minimized','recycled_handle','gone','no_record'])
def test_minimized_manager_uses_restore_bounds_without_foreground(tmp_path,monkeypatch,case):
    import sys
    from pathlib import Path
    import pywintypes
    # Replay a minimized top-level root and a full-size *owned* Qt tool window.
    app=NS(BASE=tmp_path,MUMU_CLI=tmp_path/'mumu-cli.exe',MAA_CONFIG=tmp_path,MAA_PATH='maa')
    app._atomic_write_json=lambda path,value: atomic_json(Path(path),value)
    root=dict(pid=11,hwnd=71,title='MuMu模拟器',visible=True,enabled=True,owner=0,width=157,height=25)
    popup=dict(root,hwnd=72,owner=71,width=860,height=580)
    rows=[root,popup]
    if case=='popup':rows=[popup]
    if case=='two_roots':rows.append(dict(root,pid=12,hwnd=73))
    born=[100.5]
    visible=[case=='preexisting']
    procs=[NS(pid=11,create_time=lambda:born[0]),NS(pid=12,create_time=lambda:101)]
    def placement(hwnd):
        if case=='gone':raise pywintypes.error(1400,'GetWindowPlacement','closed')
        rect=(531,250,700,310) if case=='small' else (531,250,1396,833)
        return (0,2,(-16000,-16000),(-1,-1),rect)
    monkeypatch.setitem(sys.modules,'win32gui',NS(IsIconic=lambda h:case!='not_minimized',
                                                  GetWindowPlacement=placement))
    monkeypatch.setitem(sys.modules,'win32process',NS(GetWindowThreadProcessId=lambda h:
                       (1,12 if h==73 or case=='recycled_handle' else 11)))
    monkeypatch.setattr(shutdown,'windows',lambda _:rows if visible[0] else [])
    monkeypatch.setattr(shutdown,'processes',lambda _:procs[:2 if case=='two_roots' else 1] if visible[0] else [])
    calls=[]
    def cli(*args,**kw):
        calls.append(args)
        if 'launch' in args:visible[0]=True
        if args==('main','close'):visible[0]=False
        info=dict(error_code=0,is_process_started=case=='other_vm',is_android_started=False)
        return NS(returncode=0,stdout=json.dumps({'0':info}))
    app._run_mumu=cli
    t=iter([1,5])
    monkeypatch.setattr(shutdown,'time',NS(time=lambda:100,monotonic=lambda:next(t)))
    if case=='no_record':
        visible[0]=True
    else:
        with shutdown.boundary(app):
            app._run_mumu('control','--vmindex','0','launch')
    if case=='pid_reused':born[0]+=3
    result=shutdown.close_manager(app)
    assert calls.count(('main','close'))==int(case=='owned')
    assert (result=='exited')==(case=='owned')
    if case=='other_vm':assert result=='shared_in_use'
    if case in ('preexisting','no_record','pid_reused'):assert result=='not_owned'
    if case not in ('other_vm','pid_reused'):assert not shutdown.manager_record(app).exists()


def test_manager_inventory_uses_target_executable_not_a_fixed_maa_name(tmp_path,monkeypatch):
    import ctypes,psutil
    from pathlib import Path
    import maa_window_handle_v2 as native
    target=tmp_path/'MuMuNxMain.exe'
    programs=[target,tmp_path/'MAA.exe',tmp_path/'other'/'MuMuNxMain.exe']
    procs=[NS(pid=k,info={'name':p.name.lower(),'exe':str(p)}) for k,p in enumerate(programs,10)]
    procs.append(NS(pid=13,info={'name':None,'exe':None}))
    monkeypatch.setattr(psutil,'process_iter',lambda *_:procs)
    # Only mock OS calls. Exercise the actual imported inventory from the caller.
    user=Mock()
    user.EnumWindows.side_effect=lambda cb,_:[cb(i,0) for i in range(10,14)]
    user.GetWindowThreadProcessId.side_effect=lambda h,p:setattr(p._obj,'value',h)
    user.GetWindowTextW.side_effect=lambda h,p,n:setattr(p,'value','MuMu模拟器' if h!=11 else 'MAA 6')
    user.GetWindow.return_value=0
    user.IsWindowVisible.return_value=user.IsWindowEnabled.return_value=1
    monkeypatch.setattr(ctypes,'windll',NS(user32=user),raising=False)
    if not hasattr(ctypes,'WINFUNCTYPE'):monkeypatch.setattr(ctypes,'WINFUNCTYPE',ctypes.CFUNCTYPE,raising=False)
    assert [r['pid'] for r in shutdown.windows(target)]==[10]
    assert [r['pid'] for r in native.inventory(programs[1])]==[11]
