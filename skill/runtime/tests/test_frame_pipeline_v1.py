"""Observation-only integration. A new file is always captured; OCR may share bytes."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
import numpy as np
import cv2,pytest
import frame_pipeline_v1 as pipe
from navigation_text_v1 import crop_read
from poll_frames_v1 import boundary


class Engine:
    use_text_det=use_angle_cls=True
    def __init__(self):
        self.worker=NS(config={'model':'PP-OCRv6-small'})
        self.calls=0
        self.no_text=False
    def __call__(self,image,**opts):
        self.calls+=1
        rows=[] if self.no_text else [[[[0,0],[30,0],[30,10],[0,10]],'label',.97]]
        return rows,.23
    def text_recognizer(self,images):return [('123',.97)],.08


def picture(p,blue=80):
    frame=np.full((1080,1920,3),80,np.uint8)
    frame[0,0,0]=blue
    p.write_bytes(cv2.imencode('.png',frame)[1].tobytes())
    return p

def port():
    app=NS(_RUN_SUMMARY={},_ocr_engine=Engine(),tap=Mock(),back=Mock(),swipe=Mock())
    app.ocr=lambda path:app._ocr_engine(path)[0]
    return app

@pytest.mark.parametrize('name',['tap','swipe','back'])
def test_distinct_observations_same_pixels_only_until_input(tmp_path,name):
    a,b=picture(tmp_path/'one.png'),picture(tmp_path/'two.png')
    app=port();real=app._ocr_engine
    with boundary(app):
        rows=app.ocr(a)
        rows[0][1]='changed'
        assert app.ocr(b)[0][1]=='label' and real.calls==1
        getattr(app,name)()
        app.ocr(a)
        assert real.calls==2
        picture(a,81)
        app.ocr(a)
        app._ocr_engine.use_angle_cls=False
        app.ocr(a)
        assert real.calls==4
    assert real is app._ocr_engine and not hasattr(app,'_frame_pipeline')
    assert app._RUN_SUMMARY['frame_timing']['recognition_hits']==1

def test_never_cache_empty_or_changed_roi(tmp_path):
    a=picture(tmp_path/'a.png')
    app=port();real=app._ocr_engine
    with pipe.boundary(app) as scope:
        real.no_text=True
        assert not app.ocr(a)
        real.no_text=False
        assert app.ocr(a) and real.calls==2
        assert crop_read(app,a,(0,0,100,100))==crop_read(app,a,(0,0,100,100))
        assert real.calls==3 and scope.t.data['decode_hits']==1
        assert crop_read(app,picture(a,82),(0,0,100,100)) and real.calls==4
        assert scope.t.data['decode_hits']==1
        assert app._ocr_engine.text_recognizer([1])[0][0][0]=='123'
    assert sum(r['self_ns'] for r in scope.t.data['operations'].values())==scope.t.data['root_ns']


def test_single_cache_after_real_summary_reset_and_no_blank_reuse(tmp_path):
    import daily_observation_efficiency_v1 as legacy
    p=picture(tmp_path/'bound.png')
    app=port()
    original=legacy.boundary
    model=app._ocr_engine
    with pipe.select_observer(),legacy.boundary(app),boundary(app):
        app._RUN_SUMMARY={} # legacy main rebinds this after obtaining the mutex
        model.no_text=True
        assert not app.ocr(p)
        timing=app._RUN_SUMMARY['frame_timing']
        model.no_text=False
        assert app.ocr(p) and app.ocr(p)
        assert model.calls==2 and timing['recognition_hits']==1
        app.back()
        assert app.ocr(p) and model.calls==3
        model.use_angle_cls=False
        assert app.ocr(p) and model.calls==4
        old=app._RUN_SUMMARY['execution_timing']
        assert old['ocr_cache_hits']==1 and old['operations']['ocr']['calls']==5
        assert old['operations']['ocr']['seconds']==timing['operations']['ocr']['inclusive_ns']/1e9
    assert legacy.boundary is original and app._ocr_engine is model


def test_no_state_reuse_after_execution_or_empty_read(tmp_path):
    app=port()
    app.shot=lambda tag: picture(tmp_path/'bound.png')
    model=app._ocr_engine
    def read_state():
        p=app.shot('state')
        model.no_text=True
        assert app.ocr(p)==[]
        model.no_text=False
        assert app.ocr(p)
        app.swipe()
        assert app.ocr(p) and model.calls==3
    app.get_state=read_state
    with boundary(app):
        app.get_state()

def test_nested_exclusive_and_fault():
    values=iter([0,2,6,12])
    times=pipe.Timings(lambda:next(values))
    with pytest.raises(ValueError):
        with times.measure('home'):
            with times.measure('ocr'):raise ValueError('actual error')
    assert times.data['root_ns']==12
    assert times.data['operations']['home']['self_ns']==8
    assert times.data['operations']['ocr']['self_ns']==4

def test_memory_capture_proves_real_transport_and_decode_and_rejects_truncated(monkeypatch):
    import poll_frames_v1 as frames
    raw=cv2.imencode('.png',np.full((1080,1920,3),19,np.uint8))[1].tobytes()
    app=port()
    app.SCRIPT_SCREENSHOT_BACKEND='adb'
    app.ADB='configured'
    app.DEVICE='only-allowed'
    mock=Mock(side_effect=[NS(returncode=0,stdout=raw),NS(returncode=0,stdout=raw[:-8])])
    monkeypatch.setattr(frames.subprocess,'run',mock)
    with pipe.boundary(app) as scope:
        assert frames.capture(app).shape==(1080,1920,3)
        assert frames.capture(app) is None
        ops=scope.t.data['operations']
        assert ops['adb_capture']['calls']==2 and ops['decode']['calls']==1
    assert mock.call_count==2
    assert mock.call_args.args[0][2]=='only-allowed'

@pytest.mark.parametrize('claimed,ok,expected',[(1,True,True),(0,True,False),(1,False,False)])
def test_persist_only_observed_claim_pair_and_never_repeat(tmp_path,claimed,ok,expected):
    import poll_frames_v1 as frames
    app=port()
    app.SCREEN_DIR=tmp_path
    app.OUTPUT_DIR=tmp_path/'outputs'
    app.shot=Mock(side_effect=lambda tag:picture(tmp_path/(tag+'.png')))
    row=app._RUN_SUMMARY['event']=dict(task_rewards=dict(status='completed',claimed_buttons=claimed))
    def claim():
        for name in ('lobby','event_task_claim_0','event_task_claim_after_0','event_task_claim_1','event_task_claim_2'):
            app.shot(name)
        return ok
    action=Mock(side_effect=claim)
    assert frames.record_activity_claim(app,action)() is ok
    assert action.call_count==1 and app.shot.call_count==5
    refs=row['task_rewards'].get('retained_board_frames',[])
    assert bool(refs) is expected
    if expected:
        assert [r['tag'] for r in refs]==['event_task_claim_1','event_task_claim_2']
        assert refs[0]['source']!=refs[1]['source'] and refs[0]['archive']==refs[1]['archive']
    assert len(list(app.OUTPUT_DIR.rglob('*.png')))==int(expected)


HOME_PROBES=['dp_v46_startup_result_probe','dp_v45_main_escape_probe',
    'dp_v37_main_escape_probe','dp_v35_main_escape_probe','event_lobby_startup_probe']
TERMINAL=[('TO-DO LIST',85,41),('前往上一次作战',1152,702)]


def home_port(tmp_path,first=TERMINAL):
    app=port()
    app.wait=Mock()
    app.keyevent=Mock()
    tags=[];seen=[]
    def shot(tag):
        tags.append(tag)
        return picture(tmp_path/f'{len(tags)}.png',blue=30+len(tags))
    def ocr(p):
        app._ocr_engine(p)
        seen.append((tags[-1],p.name))
        return first if p.name=='1.png' else [('获得物资',900,200)]
    app.shot=shot
    app.ocr=ocr
    return app,tags,seen


def test_only_ordered_home_classifiers_share_not_late_rewards(tmp_path):
    app,tags,seen=home_port(tmp_path)
    def home():
        for tag in HOME_PROBES:assert app.ocr(app.shot(tag))==TERMINAL
        for tag in ['sss_delegate_settlement_before','state','daily_reward_popup_recheck','verify_main']:
            assert app.ocr(app.shot(tag))==[('获得物资',900,200)]
    app.goto_main_menu=home
    with boundary(app):app.goto_main_menu()
    assert len(seen)==9 and tags==[HOME_PROBES[0],'sss_delegate_settlement_before','state',
                                  'daily_reward_popup_recheck','verify_main']
    timing=app._RUN_SUMMARY['frame_timing']
    assert timing['home_probe_shots_saved']==4 and timing['operations']['full_ocr']['calls']==5


@pytest.mark.parametrize('effect',['wait','tap','swipe','back','keyevent','new','rewrite','out_of_order','retry','delay'])
def test_no_reuse_when_home_observation_was_interrupted(tmp_path,effect,monkeypatch):
    app,tags,seen=home_port(tmp_path)
    def home():
        p=app.shot(HOME_PROBES[0]);app.ocr(p)
        next_tag=HOME_PROBES[1]
        if effect=='new':app.shot('actual_next_frame')
        elif effect=='rewrite':picture(p,blue=218)
        elif effect=='out_of_order':next_tag=HOME_PROBES[2]
        elif effect=='retry':next_tag=HOME_PROBES[0]
        elif effect=='delay':monkeypatch.setattr(pipe,'perf_counter_ns',lambda:2**63-1)
        else:getattr(app,effect)(1)
        assert app.ocr(app.shot(next_tag))[0][0]=='获得物资'
    app.goto_main_menu=home
    with boundary(app):app.goto_main_menu()
    assert len(seen)==2 and seen[0][1]!=seen[1][1]


@pytest.mark.parametrize('rows',[[],[('unknown',0,1)],TERMINAL+[('DP－1',5,1)],
    TERMINAL+[('校园',1,2),('商店',3,4)],TERMINAL+[('获得物资',1100,20)]])
def test_home_partial_target_or_unreadable_keeps_original_probes(tmp_path,rows):
    app,tags,seen=home_port(tmp_path,rows)
    app.goto_main_menu=lambda:[app.ocr(app.shot(tag)) for tag in HOME_PROBES]
    with boundary(app):app.goto_main_menu()
    assert tags==HOME_PROBES
    assert len({p for _,p in seen})==5


def test_probe_scope_ends_even_after_a_failure(tmp_path):
    app,tags,seen=home_port(tmp_path)
    def home():
        app.ocr(app.shot(HOME_PROBES[0]))
        raise RuntimeError('stop')
    app.goto_main_menu=home
    with boundary(app):
        with pytest.raises(RuntimeError):app.goto_main_menu()
        app.ocr(app.shot(HOME_PROBES[1]))
    assert tags==HOME_PROBES[:2]
