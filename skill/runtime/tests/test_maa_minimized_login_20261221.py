"""No desktop, queue, devices or live game input. Win32 identities are synthetic."""
import json
import sys
from types import SimpleNamespace as Obj
from unittest.mock import Mock
import pytest

import maa_window_handle_v3 as win
from pathlib import Path
if (Path(__file__).resolve().parents[1]/'run_daily_v175.py').is_file():
    from run_daily_v175 import load
    submit=load('maa_queue_submit_v2')
else:
    import maa_queue_submit_v2 as submit
import startup_transition_v1 as startup


def row(**change):
    return dict(dict(pid=71,hwnd=85,class_name='HwndWrapper[MAA;;unit]',
        title='MAA (管理员) - vNext',visible=True,enabled=True,owner=0,width=157,height=25),**change)


def test_minimized_start_and_wrong_window(monkeypatch):
    monkeypatch.setattr(win,'minimized',lambda r:r['hwnd']==85 and r['class_name'].startswith('HwndWrapper[MAA;'))
    assert win.legacy.choose([row()]) is None
    assert win.choose([row()])['hwnd']==85
    for delta in [dict(enabled=False),dict(visible=False),dict(owner=5),dict(hwnd=86),
                  dict(title='设置'),dict(class_name='HwndWrapper[Helper]')]:
        assert win.choose([row(**delta)]) is None
    assert win.choose([row(),row(hwnd=91,width=800,height=600)]) is None
    with pytest.raises(RuntimeError):
        win.choose([row(),row(pid=99,width=800,height=600)])


@pytest.mark.parametrize('failure',['none','direct','hidden','wrong_owner','busy','invoke_lost','modal','focus'])
def test_worker(tmp_path,monkeypatch,failure):
    clicks=[]
    layout=[]
    current=row(enabled=failure!='modal')
    in_queue=[False]
    def show(hwnd,mode):
        assert hwnd==85
        layout.append(mode)
        current.update(width=800 if mode==4 else 157,height=600 if mode==4 else 25)
        if failure=='wrong_owner':current['pid']=33
        return True
    def start():
        clicks.append(1)
        in_queue[0]=True
        if failure=='invoke_lost':raise RuntimeError('no acknowledgment')
    btn=Obj(ControlTypeName='ButtonControl',Name='Link Start!',IsEnabled=True,ProcessId=71,
            BoundingRectangle=Obj(left=1,right=6,top=12,bottom=17),
            GetInvokePattern=lambda:Obj(Invoke=start),GetChildren=lambda:[])
    tab=Obj(ControlTypeName='TabItemControl',Name='TaskQueue',GetChildren=lambda:[])
    def children():
        btn.IsOffscreen=failure=='hidden' or (current['width']==157 and failure!='direct')
        return [tab,btn]
    root=Obj(ProcessId=71,NativeWindowHandle=85,ControlTypeName='WindowControl',
             GetSelectionPattern=lambda:Obj(GetSelection=lambda:[tab]),GetChildren=children)
    ua=Obj(ControlFromHandle=lambda h:root)
    monkeypatch.setitem(sys.modules,'uiautomation',ua)
    monkeypatch.setattr(win,'inventory',lambda exe:[current.copy()])
    monkeypatch.setattr(win,'minimized',lambda v:v['width']==157)
    monkeypatch.setattr(win,'_foreground',lambda:85 if failure=='focus' and layout else 100)
    monkeypatch.setattr(win,'_show',show)
    monkeypatch.setattr(win.time,'sleep',lambda n:None)
    (tmp_path/'gui.new.json').write_text('{}')
    app=Obj(MAA_PATH='MAA.exe',MAA_CONFIG=str(tmp_path),MAA_LOG=tmp_path/'missing',
            _find_real_maa_window=lambda ua:None,_maa_process_exists=lambda:True,
            _maa_task_queue_running=lambda:in_queue[0] or failure=='busy',
            _task_queue=lambda c:[],_set_enabled_tasks=lambda c,t:None,wait=lambda s:None,
            _finalize_maa_update_before_control=lambda u,m:m,_ensure_mumu_adb_connected=lambda:True,
            log=lambda *a:None,_foreground_mumu_display=lambda:True,
            _launch_maa_for_background_control=Mock(side_effect=AssertionError('relaunch')))
    ticks=iter(range(500))
    monkeypatch.setattr(submit,'time',Obj(monotonic=lambda:next(ticks)))
    if failure in ('invoke_lost','focus','wrong_owner'):
        with pytest.raises(RuntimeError):submit.submit(app,['Fight'])
    else:
        assert submit.submit(app,['Fight']) is (failure in ('none','direct'))
    assert clicks==([1] if failure in ('none','direct','invoke_lost') else [])
    assert layout==([] if failure in ('busy','modal','direct') else
                    [4] if failure in ('focus','wrong_owner') else [4,7])

HOME=[('终端',1450,230),('基建',1500,900),('仓库',1810,920),
      ('任务',1135,874),('公开招募',1560,714),('采购中心',1250,790)]
POP=['mooncake_baking_before','mooncake_choice_before','login_resource_retry_popup','popup']


def replay(home1,home2,implementation=startup):
    """The 12:07:01–12:09:00 cold path, including the outer resource and login checks."""
    app=Obj(__file__=__file__,_ocr_engine=None,_RUN_SUMMARY={},wait=lambda n:None,
            tap=Mock(),back=Mock(),_maa_task_queue_running=lambda:False)
    captured=[]
    reads=[]
    def shot(tag):
        if tag=='login_transition':return 'transition'
        captured.append(tag)
        return str(len(captured))
    def ocr(path):
        reads.append(path)
        return home1 if path=='1' else home2
    def check(tag):return app.ocr(app.shot(tag))
    def state():
        rows=check('state')
        return 'main_menu' if not any(t=='活动公告' for t,x,y in rows) else 'announcement'
    def popup():
        for tag in POP:check(tag)
        check('daily_reward_popup_recheck')
        assert state()=='main_menu'
    def ensure_env():
        app.wait(15)
        value=app.get_state()
        if value!='main_menu':return value
        app.handle_popups()
        check('login_resource_retry_probe')
        state()
        state()
        return value
    app.shot,app.ocr,app.get_state,app.handle_popups,app.ensure_env=shot,ocr,state,popup,ensure_env
    original=(app.tap,app.wait,app.get_state,app.ensure_env,app.handle_popups)
    with implementation.boundary(app):
        result=app.ensure_env()
    assert original==(app.tap,app.wait,app.get_state,app.ensure_env,app.handle_popups)
    assert not app.tap.called and app.ocr is ocr
    return result,len(captured),len(reads)


def test_final_home_and_late_notice():
    assert replay(HOME,HOME)==('main_menu',2,2)
    assert replay(HOME,[('活动公告',811,182)])==('announcement',2,2)
    assert replay(HOME,HOME+[('是否确认',920,500)])[2]>2


@pytest.mark.parametrize('action',['tap','wait','swipe','back','goto_main_menu'])
def test_no_sharing_across_effect_or_wait(action):
    app=Obj(ocr=Mock(side_effect=[HOME,[]]),shot=Mock(side_effect=['frame1','frame2']))
    setattr(app,action,Mock())
    with startup.shared_login_probe(app,popups=True):
        for name in POP:assert app.ocr(app.shot(name))==HOME
        getattr(app,action)()
        assert app.ocr(app.shot('popup'))==[]
    assert app.ocr.call_count==app.shot.call_count==2


@pytest.mark.parametrize('inner,expected',[(3,.2),(0,3)])
def test_only_duplicate_announcement_wait_removed(inner,expected,monkeypatch):
    clock=[0.]
    waits=[]
    def wait(n):
        waits.append(n)
        clock[0]+=n
    def pop():
        app.tap(1807,105)
        if inner:app.wait(inner)
        return True
    def ensure_env():
        app.wait(15)
        assert app.get_state()=='announcement'
        assert app.handle_popups()
        app.wait(3)
        return True
    app=Obj(__file__=__file__,wait=wait,tap=Mock(),shot=lambda t:'fixture',
            get_state=lambda:'announcement',ensure_env=ensure_env,handle_popups=pop,_ocr_engine=None)
    real=startup.ColdLogin
    monkeypatch.setattr(startup,'ColdLogin',lambda a,w:real(a,w,clock=lambda:clock[0],probe=lambda *_:('other',None)))
    with startup.boundary(app):assert app.ensure_env()
    assert waits[-1]==expected and waits.count(3)==1 and app.tap.call_count==1
