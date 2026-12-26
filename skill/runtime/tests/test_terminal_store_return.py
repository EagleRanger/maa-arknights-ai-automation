"""Only simulated input. Exercise the normal non-special-cased event store."""
from types import SimpleNamespace as NS
from unittest.mock import Mock,call,patch
from PIL import Image
import pytest
import event_toolbox_gui_v1 as gui
import starlight_store_route_v1 as nav
import starlight_store_close_v1 as close
from ark_host.cooperation_v1 import atomic_json,read_message
from event_shop_settlement_v1 import store_lock

EVENT='活动甲乙'
TASK=dict(id='SS@Store@Begin',kind='event_store',finite_only=True,
          identity=dict(name='商店甲乙',currency='测试币',closes='2026-12-30T04:00:00+08:00'))
HOME=[('终端',1451,239),('公开招募',1555,790),('基建',1471,909)]
TERMINAL=[('attention',800,110),(EVENT,477,538),('<活动甲乙>活动已开放',303,827)]
LOBBY=[('商店甲乙',246,596),(EVENT,957,939)]
SHELF=[('商店甲乙',265,165),('测试币',1200,324),('售罄',355,483),('55',1825,54)]


def direct(tmp_path,frames):
    app=NS(goto_main_menu=Mock(side_effect=AssertionError),tap=Mock(),wait=Mock())
    with nav.boundary(),patch.object(gui,'observe',side_effect=[(dict(items=r),r) for r in frames]):
        result=gui.navigate(app,tmp_path,EVENT,TASK)
    return result,app.tap.call_args_list


@pytest.mark.parametrize('banner',[[],[(EVENT,1666,315)],[(EVENT,132,959)],
    [(EVENT,1666,315),(EVENT,100,933)],[('商店甲乙',1610,321),(EVENT,127,956)]])
def test_home_always_uses_terminal_once(tmp_path,banner):
    result,taps=direct(tmp_path,[HOME+banner,[],TERMINAL,LOBBY,SHELF])
    assert result['items']==SHELF and taps==[call(1451,239),call(477,538),call(246,596)]


def test_home_with_announcement_cannot_stand_in_for_terminal(tmp_path):
    mixed=HOME+TERMINAL
    result,taps=direct(tmp_path,[mixed,mixed,TERMINAL,LOBBY,SHELF])
    assert result['items']==SHELF and taps==[call(1451,239),call(477,538),call(246,596)]
    assert direct(tmp_path,[mixed,mixed,mixed,mixed])==(None,[call(1451,239)])


def test_only_a_name_on_unknown_page_cannot_trigger_a_tap(tmp_path):
    app=NS(goto_main_menu=Mock(return_value=False),tap=Mock(),wait=Mock())
    with nav.boundary(),patch.object(gui,'observe',return_value=({},[(EVENT,132,959)])):
        assert gui.navigate(app,tmp_path,EVENT,TASK) is None
    app.tap.assert_not_called()


@pytest.mark.parametrize('start',[0,1,2])
def test_reuse_current_page(tmp_path,start):
    result,taps=direct(tmp_path,[TERMINAL,LOBBY,SHELF][start:])
    assert result['items']==SHELF and taps==[call(477,538),call(246,596)][start:]


def test_return_from_other_screen_never_uses_home_banner(tmp_path):
    app=NS(goto_main_menu=Mock(return_value=True),tap=Mock(),wait=Mock())
    frames=[[],HOME+[(EVENT,1666,315)],TERMINAL,LOBBY,SHELF]
    with nav.boundary(),patch.object(gui,'observe',side_effect=[(dict(items=r),r) for r in frames]):
        result=gui.navigate(app,tmp_path,EVENT,TASK)
    app.goto_main_menu.assert_called_once()
    assert result['items']==SHELF and app.tap.call_args_list==[call(1451,239),call(477,538),call(246,596)]


@pytest.mark.parametrize('bad',[TERMINAL+[(EVENT,311,645)],TERMINAL[:-1],
    TERMINAL[:-1]+[('<其他活动>活动已开放',300,850)],TERMINAL+[('是否确认',600,310)],[]])
def test_terminal_missing_conflicting_or_overlay(tmp_path,bad):
    assert direct(tmp_path,[HOME,bad,bad,bad])==(None,[call(1451,239)])


@pytest.mark.parametrize('bad',[('终端',1550,150),('购买数量',700,410),('网络异常',900,500)])
def test_blocked_home_no_taps(tmp_path,bad):
    assert direct(tmp_path,[HOME+[bad]])==(None,[])


@pytest.mark.parametrize('case',['swipe','last_confirm','wrong_shop','dialog','busy','wrong_lock',
    'unknown','incomplete','truncated','not_submitted','shortcut_only','missing_home'])
def test_live_wrapper_exits_without_clearing_payment(tmp_path,case):
    folder=tmp_path/'daily_event_extras/test/step-0'
    atomic_json(folder.parent/'plan.json',dict(account_scope='sample',run_id='test',event=EVENT,tasks=[TASK]))
    lock,_=store_lock(folder)
    path=folder/'after.png'
    def fake(app,out,event,task):
        if (folder/'action.json').exists():return read_message(folder/'action.json')
        atomic_json(lock,dict(step='other' if case=='wrong_lock' else str(folder)))
        raw=dict(node=task['id'],submitted=case!='not_submitted',native_started=True,taskid=9,gui_pid=17,
                 native_return='error' if case=='incomplete' else 'completed',after=str(path),
                 store_trace=[['PurchasedConfirm',None]],trace_truncated=case=='truncated')
        if case!='last_confirm':raw['store_trace'].append(['Swipe',None])
        atomic_json(folder/'action.json',raw)
        Image.new('RGB',(1920,1080)).save(path)
        gui.observe(app,out,'after')
        return raw
    menu=[('首页',139,363),('终端',792,161),('基建',1029,162),('档案',670,353),('公开招募',1438,363)]
    def read(app,out,tag):
        if tag=='after':
            rows={'wrong_shop':SHELF[1:],'dialog':SHELF+[('确认购买',1500,700)],'unknown':[]}.get(case,SHELF)
        elif 'shortcut' in tag:
            rows=[] if case=='missing_home' else menu
        else:rows=menu if case=='shortcut_only' else HOME
        return {'screenshot':str(path)},rows
    app=NS(_maa_task_queue_running=lambda:case=='busy',tap=Mock(),wait=Mock(),
           ocr=Mock(side_effect=AssertionError('same frame read twice')))
    with patch.object(gui,'attempt',fake),patch.object(gui,'observe',read),close.collect_new():
        for _ in range(2):gui.attempt(app,folder,EVENT,TASK)
    ret=read_message(folder/'return_after_payment.json')
    assert lock.exists() and not (folder/'payment_resolution.json').exists()
    if case in ('swipe','last_confirm','shortcut_only','missing_home'):
        assert app.tap.call_args_list==[call(330,55)]+([] if case=='missing_home' else [call(139,363)])
        assert ret['payment_status']=='readback_only'
        assert ret['status']==('home_verified' if case in ('swipe','last_confirm') else 'home_unverified')
    else:
        assert not ret and not app.tap.called


@pytest.mark.parametrize('daily',[True,False])
def test_one_exit_owner_for_special_basket(tmp_path,daily):
    task=dict(TASK,identity=dict(TASK['identity'],name='星光集市'))
    done=dict(submitted=True,store_trace=[['PurchasedConfirm',None]])
    with patch.object(gui,'attempt',return_value=done),patch.object(close,'leave_staged_offer') as leave, \
            close.collect_new(defer_basket=daily) as orders:
        gui.attempt(NS(),tmp_path,'星星不愿入睡',task)
    assert len(orders)==int(daily) and leave.call_count==int(not daily)
