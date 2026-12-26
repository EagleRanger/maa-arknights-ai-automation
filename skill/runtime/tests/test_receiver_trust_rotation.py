"""No game, production binding, accounts or custom scripts used."""
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
import ark
import receiver_setup_v1 as setup
import receiver_habits_v2 as prefs
import receiver_upgrade_v1 as up
from test_receiver_entry_v1 import fixture,save
from test_receiver_upgrade_v1 import pair


def test_new_standard_default_and_preference(tmp_path,monkeypatch,capsys):
    source,raw=fixture(tmp_path)
    info=setup.initialise(source,tmp_path)
    assert info['notice'] and info['trust_rotation']['enabled']
    assert prefs.rotation(tmp_path,setup.configured(root=tmp_path)[0])['enabled']
    assert not prefs.rotation(tmp_path,dict(raw,daily_modules=['base']))['enabled']
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    for args,enabled in [(['off'],True),(['off','--apply'],False),(['builtin','--apply'],True)]:
        assert ark.main(['preferences','--trust-rotation',*args])==0
        capsys.readouterr()
        assert ark.main(['plan','daily'])==0
        assert json.loads(capsys.readouterr().out)['trust_rotation']['enabled']==enabled
    assert setup.read(source)==raw
    with pytest.raises(ValueError):
        prefs.command(tmp_path,{'trust_rotation':True},apply=True)


def test_upgrade_retains_private_rule_and_requires_choice(pair,tmp_path):
    root,old,new=pair
    rt=root/'runtime'
    binding=setup.read(root/up.BIND)
    binding.pop('trust_rotation_default')
    save(root/up.BIND,binding)
    private=rt/'my_trust_swap.py'
    original=b'raise AssertionError("do not import private code")'
    private.write_bytes(original)
    info=up.existing_card(root)['personal']['trust_rotation']
    assert info['ask_on_upgrade'] and 'my_trust_swap.py' in info['possible_overlap']
    for apply in [False,True]:
        row=up.transfer(root,old,new,apply=apply,backup_parent=tmp_path/'saved')
        assert row['personal']['trust_rotation']['mode']=='pending'
        assert private.read_bytes()==original
    assert prefs.rotation(rt,setup.configured(root=rt)[0])['mode']=='pending'
    prefs.command(rt,{'trust_rotation':'existing'},apply=True)
    mode=up.existing_card(root)['personal']['trust_rotation']
    assert mode['mode']=='existing' and not mode.get('ask_on_upgrade') and not mode['enabled']
    prefs.command(rt,{'trust_rotation':'builtin'},apply=True)
    assert not prefs.rotation(rt,setup.configured(root=rt)[0])['enabled']  # custom chain

@pytest.mark.parametrize('old,choice,called',[(False,None,True),(True,None,False),
    (True,'builtin',True),(True,'existing',False),(False,'off',False)])
def test_receiver_tail_and_account_boundary(tmp_path,monkeypatch,old,choice,called):
    import daily_base_notifications_v2 as actions
    import base_trust_rotation_v1 as core
    profile,data=fixture(tmp_path)
    setup.initialise(profile,tmp_path)
    if old:
        b=setup.read(tmp_path/setup.BINDING)
        b.pop('trust_rotation_default')
        save(tmp_path/setup.BINDING,b)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    if choice:
        prefs.command(tmp_path,{'trust_rotation':choice},apply=True)
    before=dict(complete=True,home_verified=True,one_click_collectables_cleared=True,
                base_badge=dict(evidence=['current-base-home']))
    app=SimpleNamespace(_RUN_SUMMARY={},ocr=lambda p:[('UID12345678',125,620)])
    collector=Mock(return_value=before)
    monkeypatch.setattr(actions,'OLD_COLLECT',collector)
    change=Mock()
    monkeypatch.setattr(core,'after_collect',change)
    with setup.trust_scope(app,data,tmp_path/'daily',tmp_path):
        assert actions.OLD_COLLECT(app)==before
    assert actions.OLD_COLLECT is collector
    assert bool(change.call_count)==called
    if called:
        assert change.call_args.kwargs['expected']==dict(uid='12345678',client=data['game_package'])
        change.reset_mock()
        with setup.trust_scope(app,dict(data,game_uid='87654321'),tmp_path/'daily',tmp_path):
            actions.OLD_COLLECT(app)
        assert not change.called
    change.reset_mock()
    with setup.trust_scope(app,dict(data,daily_modules=['base']),tmp_path/'other',tmp_path):
        actions.OLD_COLLECT(app)
    assert not change.called

def test_first_question_never_boots_or_imports_player_hook(tmp_path,monkeypatch,capsys):
    import receiver_onboard_v1 as onboarding
    import receiver_context_v1 as ctx
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    def forbidden(*a,**k):raise AssertionError('consultation is read-only')
    monkeypatch.setattr(onboarding,'survey',forbidden)
    monkeypatch.setattr(ctx,'integration',forbidden)
    monkeypatch.setattr(setup,'environment',forbidden)
    for label,goal in [(None,'daily'),('刷信赖','trust'),('肉鸽','roguelike'),('保全','sss')]:
        assert ark.main(['onboard','--explain']+([label] if label else []))==0
        card=json.loads(capsys.readouterr().out)
        assert card['standard_daily'] and card['feature']['id']==goal
        assert card['installation']=='not_bound' and card['current'] is None and not list(tmp_path.iterdir())
    assert onboarding.explain(tmp_path,'unknown idea')['feature']['route']=='unmatched'
    with pytest.raises(ValueError):ark.main(['onboard','--explain','--apply','never.json'])


def test_merge_is_explicit_and_persistent(tmp_path,monkeypatch,capsys):
    import receiver_onboard_v1 as onboarding
    path,raw=fixture(tmp_path)
    setup.initialise(path,tmp_path)
    b=setup.read(tmp_path/setup.BINDING)
    b.pop('trust_rotation_default')
    save(tmp_path/setup.BINDING,b)
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    def policy():
        return onboarding.explain(tmp_path,'信赖')['current']['trust_rotation']
    assert policy()['mode']=='pending'
    cmd=['preferences','--trust-rotation','merge','--builtin-slots','B2','B4']
    assert ark.main(cmd)==0
    assert json.loads(capsys.readouterr().out)['effective']['trust_rotation']['builtin']==['B2','B4']
    assert policy()['mode']=='pending'
    assert ark.main(cmd+['--apply'])==0
    state=policy()
    assert state['enabled'] and state['builtin']==['B2','B4']
    assert state['untouched']==['rooms','chief','B1','B3']
    assert setup.read(path)==raw
    assert not up.rotation_offer(tmp_path,b,[]).get('ask_on_upgrade')
    assert not prefs.rotation(tmp_path,dict(raw,daily_modules=['base']))['enabled']
    assert not prefs.rotation(tmp_path,dict(raw,account_key='other'))['enabled']
    for bad in [[],['B4','B4'],['script.py'],['rooms','control'],[True],list(prefs.TRUST_SLOTS)]:
        with pytest.raises(ValueError):
            prefs.command(tmp_path,{'trust_rotation':dict(mode='merge',builtin=bad)},apply=True)
    assert policy()==state

def test_merge_leaves_private_slots_alone(tmp_path,monkeypatch):
    import base_trust_rotation_v1 as core
    import daily_base_notifications_v2 as bell
    import daily_home_state_v1 as home
    profile,data=fixture(tmp_path)
    setup.initialise(profile,tmp_path)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    prefs.command(tmp_path,{'trust_rotation':{'mode':'merge','builtin':['B2','B4']}},apply=True)
    items=[('UID12345678',125,620),('基建',1450,905)]
    actor=SimpleNamespace(PKG=data['game_package'],_RUN_SUMMARY={'base_333':{'status':'applied_verified'}},
                         log=Mock(),goto_main_menu=lambda:True,ocr=lambda p:items)
    before=dict(complete=True,home_verified=True,one_click_collectables_cleared=True,
                base_badge=dict(evidence=['home']))
    monkeypatch.setattr(bell,'OLD_COLLECT',Mock(return_value=before))
    monkeypatch.setattr(home,'home_anchors',lambda rows:True)
    board=[('罗德岛基建副手',1020,220)]
    for i,key in enumerate(core.SLOTS):
        board.extend([(key,120+i*200,480),('200%',120+i*200,517)])
    overview=[('进驻总览',120,180),('建造模式',120,310),('OFF',290,308),('控制中枢',1195,163)]
    port=Mock()
    port.current.side_effect=[('view',r) for r in [items,overview,[('控制中枢',716,55),('基建副手',101,680)],
                                                    board,board,board,board,overview]]
    monkeypatch.setattr(core,'DailyPort',lambda _:port)
    change=Mock()
    monkeypatch.setattr(core.Rotation,'replace',change)
    with setup.trust_scope(actor,data,tmp_path/'current',tmp_path):
        bell.OLD_COLLECT(actor)
        bell.OLD_COLLECT(actor)
    assert actor._RUN_SUMMARY['base_trust_rotation']['status']=='verified'
    assert [call.args[0] for call in change.call_args_list]==['B2','B4']
    assert [call.args for call in port.perform.call_args_list][-3:]==[('tap',520,365),('tap',920,365),('back',)]
