"""Recognition recovery only: synthetic native callbacks and saved-frame I/O."""
import json
from types import SimpleNamespace as N
from unittest.mock import Mock

import pytest
import operator_named_locator_retry_v1 as retry
import module_target_flow_v1 as flow


GOAL=dict(name='示例干员',branch='ABC-X',module_title='示例模组',target_level=1)
ACCOUNT=dict(client='test.client',uid='12345678')


def miss(tmp_path, *, complete=True, name='示例干员', detail='RecognitionFailed'):
    events=[dict(msg=20003,details=dict(what='OperProgressDetail',taskchain='OperProgress',
        details=dict(name=name,role='Sniper',result='Failed',result_detail=detail)))]
    if complete:events.append(dict(msg=3,details=dict(taskchain='OperProgress',finished_tasks=[1])))
    path=tmp_path/'callbacks.json';path.write_text(json.dumps(events),encoding='utf-8')
    return dict(status='locator_unverified',evidence=str(path),summary=dict(failed=1))


def person(name='示例干员'):
    return [(name,200,800),('RANK7',1780,550),('管理+',1800,870),('ORIGINAL',1660,870)]


def roster():
    rows=[('等级',1300,50),('稀有度',1450,50),('悖论模拟',1600,50)]
    for i,x in enumerate((80,320,560)):
        rows.extend([('90',x,493),('ORIG',x+60,515),
                     ('示例干员' if i==0 else '其他干员',x+100,545)])
    return rows


def setup(tmp_path,monkeypatch,frames):
    import operator_home_labels_v1 as home
    monkeypatch.setattr(home,'observe_account',lambda app:(ACCOUNT,['home1.png','home2.png']))
    def shot(app,out,tag):return dict(items=frames.get(tag,[]),screenshot=str(tmp_path/(tag+'.png')))
    monkeypatch.setattr(flow,'_shot',shot)
    app=N(_maa_task_queue_running=lambda:False,_RUN_MUTEX_HANDLE=1,
          goto_main_menu=Mock(return_value=True),tap=Mock(),wait=lambda _:None)
    native=Mock(return_value=dict(status='operator_page_located'))
    return app,native


def test_live_target_profile_is_accepted_without_restarting_locator(tmp_path,monkeypatch):
    app,native=setup(tmp_path,monkeypatch,{'after_native_miss':person()})
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native)
    assert r['status']=='operator_page_located' and r['method']=='live_profile_readback'
    native.assert_not_called();app.goto_main_menu.assert_not_called();app.tap.assert_not_called()


def test_duplicate_same_name_on_live_profile_does_not_trigger_extra_navigation(tmp_path,monkeypatch):
    rows=[*person(),('示例干员',118,708)]
    app,native=setup(tmp_path,monkeypatch,{'after_native_miss':rows})
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native)
    assert r['status']=='operator_page_located' and r['method']=='live_profile_readback'
    native.assert_not_called();app.goto_main_menu.assert_not_called();app.tap.assert_not_called()


def test_visible_exact_roster_name_is_read_and_person_reverified(tmp_path,monkeypatch):
    app,native=setup(tmp_path,monkeypatch,{'after_native_miss':roster(),'visible_card_readback':person()})
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native)
    assert r['status']=='operator_page_located' and r['method']=='same_owner_visible_roster_name'
    app.tap.assert_called_once_with(180,545);native.assert_not_called()


def test_unknown_roster_retries_same_native_name_and_role_once_from_verified_home(tmp_path,monkeypatch):
    app,native=setup(tmp_path,monkeypatch,{'after_native_miss':[],'native_retry_identity':person()})
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native,timeout=180)
    assert r['status']=='operator_page_located' and r['retries']==1
    assert native.call_args.args[1:3]==('示例干员','Sniper')
    assert native.call_args.kwargs['timeout']==90
    assert r['development_actions_requested'] is False and r['ownership']=='not_inferred'
    app.goto_main_menu.assert_called_once();app.tap.assert_not_called()


def test_native_retry_success_cannot_substitute_wrong_person_page(tmp_path,monkeypatch):
    app,native=setup(tmp_path,monkeypatch,{'native_retry_identity':person('别的干员')})
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native)
    assert r['status']=='locator_identity_unverified' and native.call_count==1


def test_native_retry_failure_is_not_ownership_or_permission_failure(tmp_path,monkeypatch):
    app,native=setup(tmp_path,monkeypatch,{})
    native.return_value=dict(status='locator_unverified',summary=dict(failed=1))
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=miss(tmp_path),native=native)
    assert r['status']=='locator_unverified' and r['ownership']=='not_inferred' and native.call_count==1
    assert 'not_owned' not in str(r)


@pytest.mark.parametrize('change',['busy','no_owner','account','not_complete','not_recognition_miss'])
def test_unsafe_or_changed_account_never_retries(tmp_path,monkeypatch,change):
    import operator_home_labels_v1 as home
    app,native=setup(tmp_path,monkeypatch,{})
    first=miss(tmp_path,complete=change!='not_complete',detail='OtherError' if change=='not_recognition_miss' else 'RecognitionFailed')
    if change=='busy':app._maa_task_queue_running=lambda:True
    elif change=='no_owner':app._RUN_MUTEX_HANDLE=0
    elif change=='account':monkeypatch.setattr(home,'observe_account',lambda app:(dict(ACCOUNT,uid='87654321'),[]))
    r=retry.run(app,GOAL,'Sniper','Example',tmp_path/'out',expected_account=ACCOUNT,
                first_result=first,native=native)
    assert r['status']!='operator_page_located';native.assert_not_called();app.tap.assert_not_called()


def test_duplicate_visible_names_do_not_choose_a_card():
    rows=roster();rows.append(('示例干员',420,545))
    assert retry.visible_name(rows,'示例干员') is None
