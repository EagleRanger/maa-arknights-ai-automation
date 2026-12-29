from types import SimpleNamespace
from unittest.mock import Mock
from contextlib import contextmanager
from daily_home_state_v1 import home_anchors,boundary as home
from poll_frames_v1 import state_frame

@contextmanager
def boundary(app):
    with home(app),state_frame(app):yield

ITEMS=[('终端',1450,230),('基建',1490,910),('任务',1180,890),
    ('采购中心',1240,750),('公开招募',1510,760),('仓库',1770,940)]


def test_home_spatial_not_generic_keywords():
    assert home_anchors(ITEMS)
    assert not home_anchors([(t,100,200) for t,_,_ in ITEMS])


def test_only_wrong_terminal_route_is_corrected_same_frame():
    app=SimpleNamespace(shot=lambda tag:'original_state.png',ocr=lambda p:ITEMS,_RUN_SUMMARY={})
    def state():app.shot('state');return 'terminal_list'
    app.get_state=state
    with boundary(app):assert app.get_state()=='main_menu'
    assert app.get_state is state
    assert app._RUN_SUMMARY['home_state_corrections'][0]['evidence']=='original_state.png'


def test_terminal_correction_reuses_ocr_from_its_current_state_frame():
    recognize=Mock(return_value=ITEMS)
    app=SimpleNamespace(shot=lambda tag:'current_state.png',ocr=recognize,_RUN_SUMMARY={})
    def state():
        frame=app.shot('state')
        app.ocr(frame)
        return 'terminal_list'
    app.get_state=state
    with boundary(app):assert app.get_state()=='main_menu'
    recognize.assert_called_once_with('current_state.png')
    assert app._RUN_SUMMARY['home_state_frame_reuse']=={'ocr_saved':1}


def test_terminal_correction_does_not_reuse_when_original_state_did_not_ocr_frame():
    recognize=Mock(return_value=ITEMS)
    app=SimpleNamespace(shot=lambda tag:'current_state.png',ocr=recognize,_RUN_SUMMARY={})
    def state():
        app.shot('state')
        return 'terminal_list'
    app.get_state=state
    with boundary(app):assert app.get_state()=='main_menu'
    recognize.assert_called_once_with('current_state.png')
    assert 'home_state_frame_reuse' not in app._RUN_SUMMARY


def test_second_capture_with_same_name_is_not_cached():
    recognize=Mock(side_effect=[ITEMS,[]])
    app=SimpleNamespace(shot=lambda _: 'rolling.png',ocr=recognize,_RUN_SUMMARY={})
    def state():
        app.ocr(app.shot('state'))
        app.ocr(app.shot('state'))
        return 'terminal_list'
    app.get_state=state
    with boundary(app):assert app.get_state()=='terminal_list'
    assert recognize.call_count==2


def test_overlays_and_battle_preserved():
    for state in ('quick_nav_overlay','reward','battle','unknown'):
        app=SimpleNamespace(shot=lambda t:'x',ocr=lambda p:ITEMS,_RUN_SUMMARY={},get_state=lambda:state)
        with boundary(app):assert app.get_state()==state
