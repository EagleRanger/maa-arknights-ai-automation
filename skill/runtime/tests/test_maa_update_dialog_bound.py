from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import pytest
import maa_daily_update_policy_v1 as policy
from maa_window_handle_v2 import choose
from maa_daily_update_policy_v1 import download_prompt


def snapshot():
    # Dec 14 native log + HWND inventory, synthetic controls, no desktop interaction.
    main=dict(pid=275112,hwnd=47259132,title='MAA (管理员) - v6.23.3',class_name='HwndWrapper[MAA]',
              owner=0,enabled=False,visible=True,width=800,height=600)
    dlg=dict(main,hwnd=21498920,title='新版本下载完成',owner=main['hwnd'],enabled=True,width=335,height=172)
    nodes=[NS(ControlTypeName='TextControl',Name='是否立即更新 MAA？（重启进程）')]
    nodes.extend(NS(ControlTypeName='ButtonControl',Name=t,IsEnabled=True,IsOffscreen=False,
                    GetInvokePattern=Mock()) for t in ('确认','稍后'))
    ua=NS(ControlFromHandle=Mock(return_value=NS(Name=dlg['title'],ProcessId=main['pid'])))
    app=NS(_maa_task_queue_running=lambda:False,MAA_PATH='fixture',_uia_descendants=Mock(return_value=nodes))
    return ua,app,[main,dlg],nodes


def test_real_title_and_disabled_main():
    ua,app,rows,nodes=snapshot()
    assert choose(rows) is None
    choices=download_prompt(ua,app,rows)
    assert choices['稍后'] is nodes[2] and choices['确认'] is nodes[1]
    for node in nodes[1:]:node.GetInvokePattern.assert_not_called()
    rows[0]['enabled']=True;rows[1]['visible']=False
    assert choose(rows)==rows[0] and download_prompt(ua,app,rows) is None


@pytest.mark.parametrize('case',['wrong_pid','wrong_owner','title','content','hidden','two','disabled','changed'])
def test_no_guess(case):
    ua,app,rows,nodes=snapshot()
    if case=='wrong_pid':rows[1]['pid']+=1
    if case=='wrong_owner':rows[1]['owner']=0
    if case=='title':rows[1]['title']='资源下载完成'
    if case=='content':nodes[0].Name='是否立即退出 MAA？'
    if case=='hidden':nodes[2].IsOffscreen=True
    if case=='two':nodes.append(nodes[2])
    if case=='disabled':nodes[2].IsEnabled=False
    if case=='changed':ua.ControlFromHandle.return_value.ProcessId+=1
    assert download_prompt(ua,app,rows) is None
    for node in nodes[1:]:node.GetInvokePattern.assert_not_called()

@pytest.mark.parametrize('startup,expected',[(False,2),(True,1)])
def test_invoke_only_expected_action(startup,expected):
    ua,app,rows,nodes=snapshot()
    with patch('maa_window_handle_v2.inventory',return_value=rows):
        app._maa_task_queue_running=lambda:True
        assert not policy.update_dialog(ua,app,startup)
        app._maa_task_queue_running=lambda:False
        assert policy.update_dialog(ua,app,startup)
    nodes[expected].GetInvokePattern.return_value.Invoke.assert_called_once()
    nodes[3-expected].GetInvokePattern.assert_not_called()
