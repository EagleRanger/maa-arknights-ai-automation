from contextlib import contextmanager
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import json
import pytest
import maa_disconnect_v1 as d
import maa_queue_recovery_v1 as queue
import arknights_daily_runtime_v12 as runtime

HOME=[('终端',1440,200),('基建',1500,930),('任务',1200,930),('采购中心',1200,710),('仓库',1800,920)]
GUI='[2026-12-14 13:09:28.524][ERR][TaskQueueViewModel] <2> 游戏掉线，停止任务\n'
IDLE='[2026-12-14 13:09:28.999][INF][RunningState] <2> Idle: false to true (called from SetStopped)\n'


def core(kind,chain='Infrast',tid=2,details=None,pid=297508):
    return ('[2026-12-14 13:09:28.497][INF][Px%d][Tx1] Assistant::append_callback | '%pid+kind+' '+
            json.dumps(dict(taskchain=chain,taskid=tid,details=details or {}),separators=(',',':'))+'\n')


def start(chain='Infrast',tid=2):
    return f'[2026-12-14 13:00:55.712][INF][AsstProxy] <2> Start Task Chain: {chain}, Task ID: {tid}\n'


def add(p,s):
    with p.open('ab') as f:f.write(s.encode())


def port(tmp_path):
    return NS(MAA_GUI_LOG=tmp_path/'gui.log',MAA_LOG=tmp_path/'asst.log')


def test_whole_queue_wakes_original_decision_but_one_chain_does_not(tmp_path):
    app=port(tmp_path)
    signals=d.Signals(app,d.DAILY)
    app.wait=Mock()
    app.get_state=Mock(return_value='normal')
    add(app.MAA_LOG,core('TaskChainStart')+core('TaskChainCompleted'))
    ticks=[]
    def sleep(secs):
        ticks.append(secs)
        if len(ticks)==1:add(app.MAA_LOG,core('AllTasksCompleted',pid=12))
        if len(ticks)==2:add(app.MAA_LOG,core('AllTasksCompleted'))
    def wait():
        app.wait(30)
        assert app.get_state()=='maa_terminal_pending_readback'
        assert app.get_state()=='normal'
        return 'not_success_without_legacy_verification'
    assert d.wait_once(app,wait,signals,(),{},sleep=sleep)=='not_success_without_legacy_verification'
    assert ticks==[1,1]
    app.get_state.assert_called_once()


def stop(chain='Infrast',tid=2):
    return (core('SubTaskStart',chain,tid,dict(action='Stop',task='OfflineConfirm'))+
            core('TaskChainCompleted',chain,tid)+core('TaskChainStopped',chain,tid))


def test_does_not_match_old_lines_or_template_candidates(tmp_path):
    app=port(tmp_path)
    add(app.MAA_LOG,core('TaskChainStart')+stop())
    add(app.MAA_GUI_LOG,start()+GUI+IDLE)
    seen=d.Signals(app,d.DAILY)
    assert seen.read() is None
    add(app.MAA_LOG,core('TaskChainStart')+core('SubTaskStart',details=dict(to_be_recognized=['OfflineConfirm']))+
        core('SubTaskStart',details=dict(action='Stop',task='OfflineConfirm'),pid=76)+core('TaskChainStopped'))
    add(app.MAA_GUI_LOG,start()+GUI.replace('停止任务','重新连接')+IDLE)
    assert not seen.read() and not seen.remaining()


def test_wait_for_complete_line_and_idle(tmp_path):
    app=port(tmp_path);seen=d.Signals(app,d.DAILY)
    add(app.MAA_GUI_LOG,start()+GUI[:-1])
    add(app.MAA_LOG,core('TaskChainStart'))
    assert not seen.read()
    add(app.MAA_GUI_LOG,'\n')
    assert seen.read() and not seen.settled()
    add(app.MAA_LOG,core('TaskChainCompleted')+core('TaskChainStopped'))
    add(app.MAA_GUI_LOG,IDLE)
    assert seen.read() and seen.remaining()==d.TAIL
    add(app.MAA_LOG,core('TaskChainStart','Recruit',3))
    assert seen.read() and not seen.remaining()


@pytest.mark.parametrize('chain,tail',[('Infrast',d.TAIL),('Recruit',{'Mall','Award'}),('Fight',set())])
@pytest.mark.parametrize('again',[False,True])
def test_same_owner_immediate_handoff_and_only_unstarted(tmp_path,chain,tail,again):
    app=port(tmp_path)
    app.wait=Mock(side_effect=AssertionError('never wait a full polling period'))
    app._RUN_SUMMARY={}
    app._maa_process_ids=lambda:{297508}
    app._maa_task_queue_running=lambda:False
    app._taskchain_status=runtime._taskchain_status
    app.log=Mock()
    app.ocr=Mock(side_effect=[[],HOME,[],HOME])
    app.shot=Mock(return_value='fresh.png')
    app.reload_maa_after_config_switch=Mock()
    app._LAST_MAA_RUN_START_LINE=0
    app._read_bounded_maa_log=lambda _:dict(evidence_text=app.MAA_LOG.read_text())
    app._get_current_maa_run_log=lambda:app._LAST_MAA_RUN_LOG
    calls=[];seconds=[]
    selected=d.DAILY if chain!='Fight' else {'Fight'}
    app._base333_active_maa_scope=set(selected)
    app._RUN_SUMMARY['daily_requested_chains']=sorted(selected)
    def submit(enabled_tasks=None):
        calls.append(set(enabled_tasks))
        if len(calls)==1:
            if chain!='Fight':
                add(app.MAA_LOG,core('TaskChainStart','StartUp',1)+core('TaskChainCompleted','StartUp',1))
            add(app.MAA_LOG,core('TaskChainStart',chain,2))
            add(app.MAA_GUI_LOG,start(chain,2))
        elif again:
            c=sorted(enabled_tasks)[0]
            add(app.MAA_LOG,core('TaskChainStart',c,1)+stop(c,1))
            add(app.MAA_GUI_LOG,start(c,1)+GUI+IDLE)
        return True
    def wait(**kwargs):
        if len(calls)==1 or again:app.wait(30)
        app._LAST_MAA_RUN_LOG=''.join(core('TaskChainCompleted',c,i) for i,c in enumerate(tail))
        return True
    def sleep(s):
        seconds.append(s)
        add(app.MAA_LOG,stop(chain,2))
        add(app.MAA_GUI_LOG,GUI+IDLE)
    def recheck(reason,verify):
        assert reason=='maa_offline_stop_preserve_scene' and seconds==[1]
        reads=app.shot.call_count
        assert not verify()['ok'] and app.shot.call_count==reads
        assert not verify()['ok'] and len(calls)<=2
        result=verify()
        assert result['ok'] and result['evidence']
        return result['state']
    app.run_maa_daily_tasks=submit
    app.wait_maa_complete=wait
    app._startup_ai_wait=recheck
    @contextmanager
    def temporary(fn,label):
        yield
    app.temporary_maa_config=temporary
    once=d.wait_once
    with patch.object(queue,'BASE',lambda a:temporary(None,None)), \
         patch.object(d,'wait_once',lambda *a:once(*a,sleep=sleep)),queue.boundary(app):
        assert app.run_maa_daily_tasks(enabled_tasks=selected)
        assert app.wait_maa_complete(prestarted_boundary=True)=='maa_offline_partial'
        assert calls==([set(selected),set(tail)] if tail else [set(selected)])
        assert not app._taskchain_status(app._LAST_MAA_RUN_LOG,chain)['ok']
        assert app._RUN_SUMMARY['daily_requested_chains']==sorted(selected)
        if chain=='Infrast':assert 'Infrast' not in app._base333_active_maa_scope
        if again and tail:
            assert len(app._RUN_SUMMARY['maa_disconnects'])==2
            assert app._RUN_SUMMARY['maa_disconnects'][-1]['resume_only']==[]
        else:assert all(app._taskchain_status(app._LAST_MAA_RUN_LOG,c)['ok'] for c in tail)
    assert app.run_maa_daily_tasks is submit and app.wait_maa_complete is wait


def test_three_reconnects_then_complete_original_scope_before_reporting(tmp_path,monkeypatch):
    from maa_offline_shift_v1 import Shift
    app=port(tmp_path)
    app.wait=Mock()
    app._maa_task_queue_running=lambda:False
    app._maa_process_ids=lambda:{297508}
    app._taskchain_status=runtime._taskchain_status
    app._maa_install_root=lambda:'fixture'
    app._LAST_MAA_RUN_START_LINE=0
    app._read_bounded_maa_log=lambda _:dict(evidence_text=app.MAA_LOG.read_text())
    app._get_current_maa_run_log=lambda:app._LAST_MAA_RUN_LOG
    app._RUN_SUMMARY={'base_333':dict(config_readback=True)}
    app._base333_active_maa_scope=set(d.DAILY)
    app.log=Mock()
    app._startup_ai_wait=Mock(side_effect=AssertionError('do not request manual takeover on success'))
    app.tap=Mock()
    app.shot=Mock(side_effect=['offline1','offline2','offline3','offline4','offline5','offline6','home'])
    app.ocr=lambda p:HOME if p=='home' else [('与神经网络连接丢失，请重新连接',960,462)]
    monkeypatch.setattr(d,'reconnect_button',lambda root,path:(951,737) if path.startswith('offline') else None)
    app.reload_maa_after_config_switch=Mock()
    calls=[]
    @contextmanager
    def temporary(fn,label):
        fn({})
        yield
    app._set_enabled_tasks=Mock()
    app.temporary_maa_config=temporary
    def submit(enabled_tasks=None):
        calls.append(set(enabled_tasks))
        if len(calls)==1:
            add(app.MAA_GUI_LOG,start()+GUI+IDLE)
            add(app.MAA_LOG,core('TaskChainStart','StartUp',1)+core('TaskChainCompleted','StartUp',1)+
                core('TaskChainStart')+stop())
        else:
            text=''
            for i,c in enumerate(('Infrast','Recruit','Mall','Award'),1):
                text+=core('TaskChainStart',c,i)+core('TaskChainCompleted',c,i)
            text+=core('AllTasksCompleted','Award',4)
            add(app.MAA_LOG,text)
            app._LAST_MAA_RUN_LOG=text
        return True
    def wait(**kw):
        app.wait(30)
        return True
    app.wait_maa_complete=wait
    app.run_maa_daily_tasks=submit
    with patch.object(queue,'BASE',lambda a:temporary(lambda _:None,None)), \
         patch('maa_offline_shift_v1.Shift',autospec=Shift) as recovery,queue.boundary(app):
        recovery.return_value.finish_only=True
        assert app.run_maa_daily_tasks(enabled_tasks=d.DAILY)
        assert app.wait_maa_complete(prestarted_boundary=True) is True
        assert app.tap.call_count==3
        assert calls==[d.DAILY,{'Infrast','Recruit','Mall','Award'}]
        recovery.return_value.configure.assert_called_once()
        recovery.return_value.finish.assert_called_once()
        assert all(app._taskchain_status(app._LAST_MAA_RUN_LOG,c)['ok'] for c in d.DAILY)
        assert app._RUN_SUMMARY['maa_disconnects'][-1]['status']=='recovered'
