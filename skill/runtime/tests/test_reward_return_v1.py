"""Offline checks for completed goal evidence and ambiguous map return."""
import subprocess
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
from ark_modules.domains import activity
import activity_phase_v1 as phase
import rerun_goals_v1 as goals

event=dict(name='Example',phase_plan={'family':'sample'},task_keywords=['任务清单'],
           stages=[dict(display='AB-1'),dict(display='AB-2')])


def test_verified_completion_is_not_a_second_claim(monkeypatch):
    keys=[('AB-1','normal')]
    monkeypatch.setattr(goals,'required',lambda e:keys)
    monkeypatch.setattr(phase,'binding',lambda *a:('cache','home',{'revision':'current'}))
    proof=dict(tasks=1,medals={'owned':2,'total':2},objectives=[list(keys[0])],run_id='source')
    monkeypatch.setattr(phase,'read_complete',lambda *a:proof)
    app=NS(claim_event_task_rewards=Mock(side_effect=AssertionError))
    out=activity.rewards(NS(event=lambda _:event,app=app),{},None,{},'activity.rewards')
    assert out.status=='succeeded' and out.data['cache_hit'] and out.data['claimed_buttons']==0
    app.claim_event_task_rewards.assert_not_called()
    proof['objectives']=[['AB-2','normal']]
    assert activity.completed_rewards(app,event) is None
    proof.clear()
    assert activity.completed_rewards(app,event) is None


def timeout(key='4'):
    return subprocess.TimeoutExpired(['adb','shell','input','keyevent',key],5)


def fixture(monkeypatch,frames,errors):
    import event_map_reuse_v1 as reuse
    monkeypatch.setattr(reuse,'standard_frame',lambda p:True)
    app=NS(back=Mock(side_effect=errors),goto_event_map=lambda e:True,wait=lambda _:None,
           shot=Mock(side_effect=map(str,range(len(frames)))),ocr=lambda i:[(t,50,50) for t in frames[int(i)]],
           _maa_task_queue_running=lambda:False)
    app.claim_event_task_rewards=lambda e:app.goto_event_map(e) and app.back() is None
    return app


board=['AB-1','AB-2']


@pytest.mark.parametrize('frames,calls',[([board,board],2),([['任务清单']],1),([board,['任务清单']],1)])
def test_readback(monkeypatch,frames,calls):
    app=fixture(monkeypatch,frames,[timeout(),None])
    assert activity.claim_from_map(app,event)
    assert app.back.call_count==calls


@pytest.mark.parametrize('frames',[[board,['AB-1']], [board+['购买数量']], [['XY-1','XY-2']]])
def test_do_not_retry_on_unverified_map(monkeypatch,frames):
    app=fixture(monkeypatch,frames,[timeout()])
    r=activity.rewards(NS(event=lambda _:event,app=app),{},None,{},'activity.rewards')
    assert r.status=='partial' and r.data['next']=='recover_current_page'
    assert app.back.call_count==1


def test_no_third_attempt_or_replay_after_tap(monkeypatch):
    app=fixture(monkeypatch,[board,board],[timeout(),timeout()])
    with pytest.raises(activity.NavigationUncertain):activity.claim_from_map(app,event)
    assert app.back.call_count==2
    app=fixture(monkeypatch,[],[None,timeout()])
    app.claim_event_task_rewards=lambda e:(app.goto_event_map(e),app.back(),app.back())
    with pytest.raises(subprocess.TimeoutExpired):activity.claim_from_map(app,event)
    app.shot.assert_not_called()
    app=fixture(monkeypatch,[board,board],[timeout(),None])
    app.claim_event_task_rewards=lambda e:(app.goto_event_map(e),app.back(),app.back())
    with pytest.raises(activity.NavigationUncertain):activity.claim_from_map(app,event)
    assert app.back.call_count==2
    app=fixture(monkeypatch,[],[timeout()])
    app.tap=Mock()
    app.claim_event_task_rewards=lambda e:(app.goto_event_map(e),app.tap(),app.back())
    with pytest.raises(subprocess.TimeoutExpired):activity.claim_from_map(app,event)
    app.shot.assert_not_called()
