"""Startup sync recovery: old session, guarded checkmark, no second submission."""
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import daily_login_visual_v1 as login
import daily_login_supply_v1 as supply


SYNC=[('数据已更新，即将进行同步',960,501)]
START=[('清除缓存',96,20),('网络检测',265,20),('START',961,1028)]
HOME=[('终端',1450,242),('编队',1110,501),('仓库',1792,930)]


def fake_runtime(states):
    iterator=iter(states)
    data={}
    app=SimpleNamespace(_RUN_SUMMARY={},_ocr_engine=Mock(),
        log=Mock(), wait=Mock(), tap=Mock(), handle_popups=Mock(),
        ensure_env=Mock(return_value=True), ocr=lambda path:data[path],
        goto_main_menu=Mock(return_value=True),_event_page_attention=Mock(return_value=False),
        _maa_task_queue_running=lambda:False)
    last=states[-1]
    def get_state():
        state,path,rows=next(iterator,last)
        data[path]=rows
        app.ocr(path)
        return state
    app.get_state=get_state
    return app


def test_sync_is_exact_modal_text_not_post_battle_sync_or_background():
    assert login.sync_caption(SYNC)
    assert login.sync_caption([('数据已更新 ，',800,497),('即将进行同步。',1100,499)])
    assert not login.sync_caption([('数据已更新，即将进行同步',960,850)])
    assert not login.sync_caption([('战斗记录未能成功同步，是否重试',955,520)])
    assert not login.sync_caption([('数据已更新',960,500)])


def test_warm_postflight_recovers_sync_once_and_uses_original_supply_handler(monkeypatch):
    app=fake_runtime([('unknown','sync',SYNC),('unknown','sync',SYNC),('login','login',START),
                     ('login','login',START),('unknown','supply',[('今日配给',951,240),('家具零件',960,610)]),
                     ('main_menu','home1',HOME),('main_menu','home2',HOME)])
    monkeypatch.setattr(login,'sync_confirm_point',lambda path:(960,736) if path=='sync' else None)
    with supply.boundary(app):
        assert app.ensure_env()
    assert [c.args for c in app.tap.call_args_list]==[(960,736),(961,1028)]
    app.handle_popups.assert_called_once()
    app.goto_main_menu.assert_not_called()
    summary=app._RUN_SUMMARY['login_visual']
    assert summary['home_verified'] is True and summary['server_sync']['after']=='home2'


@pytest.mark.parametrize('detected,queue,reason', [
    (False,False,'startup_sync_confirmation_unverified'),
    (True,True,'startup_sync_queue_not_idle'),
    (True,False,'startup_sync_home_unverified'),
])
def test_missing_control_busy_queue_or_same_dialog_stops_without_repeat(monkeypatch,detected,queue,reason):
    app=fake_runtime([('unknown','sync',SYNC)])
    app._maa_task_queue_running=lambda:queue
    monkeypatch.setattr(login,'sync_confirm_point',lambda _: (960,736) if detected else None)
    with login.boundary(app):
        assert app.ensure_env() is False
    assert app.tap.call_count==int(detected and not queue)
    assert app._RUN_SUMMARY['login_visual']['reason']==reason
    app.goto_main_menu.assert_not_called()
    app._event_page_attention.assert_called_once()


def test_original_sync_image_locates_button_in_the_actual_startup_consumer():
    fixture=os.getenv('ARK_STARTUP_SYNC_REPLAY')
    if not fixture:
        pytest.skip('private original game screenshot not distributed')
    path=str(Path(fixture).resolve(strict=True))
    app=fake_runtime([('unknown',path,SYNC),('main_menu','home1',HOME),('main_menu','home2',HOME)])
    with supply.boundary(app):
        assert app.ensure_env() is True
    assert app.tap.call_count==1
    x,y=app.tap.call_args.args
    assert abs(x-960)<=4 and abs(y-737)<=4
    assert app._RUN_SUMMARY['login_visual']['server_sync']['evidence']==path
