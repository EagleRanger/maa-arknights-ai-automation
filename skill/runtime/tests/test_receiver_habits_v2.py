import json
from contextlib import nullcontext
from datetime import datetime,timedelta
import pytest
import ark
import receiver_context_v1 as context
import receiver_habits_v2 as prefs
import receiver_setup_v1 as setup
import receiver_upgrade_v1 as up
from test_receiver_entry_v1 import fixture,save


@pytest.fixture
def machine(tmp_path,monkeypatch):
    profile,d=fixture(tmp_path)
    save(profile,dict(d,max_attempts=3,daily_modules=['recruit','mall']))
    setup.initialise(profile,tmp_path)
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    return tmp_path,setup.read(profile)


def test_saved_preferences_reach_real_planner_without_rebinding(machine,capsys):
    root,d=machine
    old=(root/setup.PROFILE).read_bytes();binding=(root/setup.BINDING).read_bytes()
    path,scope=prefs.location(root,d)
    request={'daily':['startup','award'],'report':'detail','max_attempts':2,'favorites':['module']}
    assert prefs.command(root,request)['status']=='preview' and not path.exists()
    assert prefs.command(root,request,apply=True)['status']=='saved'
    assert setup.configured(root=root)[0]['max_attempts']==2
    assert ark.main(['plan','daily'])==0
    assert json.loads(capsys.readouterr().out)['inputs']=={'modules':['startup','award']}
    once=root/'temp.json';save(once,{'modules':['mall']})
    assert ark.main(['plan','daily','--inputs',str(once)])==0
    assert json.loads(capsys.readouterr().out)['inputs']=={'modules':['mall']}
    assert context.current(root)['habits']['daily']==request['daily']
    assert prefs.load(root,dict(d,account_key='other'))=={}
    assert prefs.command(root,{'daily':None},apply=True)['effective']['daily']==['recruit','mall']
    assert (root/setup.PROFILE).read_bytes()==old and (root/setup.BINDING).read_bytes()==binding


@pytest.mark.parametrize('choice',[{'resources':{'medicine':1}},{'daily':['training']},{'daily':['farm']},
    {'daily':['mall','mall']},{'max_attempts':4},{'max_attempts':True},{'daily':[]},{'notes':'run full'},
    {'allow_finite_event_currency':True},{'favorites':['bad']}])
def test_no_inferred_permission(machine,choice):
    root,d=machine
    with pytest.raises(ValueError):prefs.command(root,choice,apply=True)
    assert not prefs.location(root,d)[0].exists()


def test_activity_exchange_summary_distinguishes_new_auto_from_preserved_legacy_modes(machine):
    root,data=machine
    assert prefs.summary(root,dict(data,enable_event_toolbox_in_daily=True,
                                   allow_finite_event_currency=True,
                                   auto_event_currency=True))['activity_exchange']=='auto'
    assert prefs.summary(root,dict(data,enable_event_toolbox_in_daily=True,
                                   allow_finite_event_currency=True))['activity_exchange']=='finite'
    assert prefs.summary(root,dict(data,enable_event_toolbox_in_daily=True,
                                   allow_finite_event_currency=False))['activity_exchange']=='free'


def test_recent_context_is_never_a_new_order(machine):
    root,d=machine
    target=dict(setup.read(root/'config/game_runtime_target_v1.json'),package_verified=True)
    folder=root/'outputs/run_manifests'
    for i in range(5):
        run='daily-20261001-case-'+str(i)
        save(folder/(run+'.json'),dict(run_id=run,finished_at='then',account_key='other' if i==4 else d['account_key'],
             entrypoint=setup.ENTRY,run_summary=dict(game_runtime_target=target,event=dict(farm=dict(
                stage='TEST-2',actual_runs=3,status='completed')))))
    assert prefs.experience(root,d)[0]['run_id'].endswith('3')
    assert len(context.current(root)['history_only_not_authorization'])==1
    assert context.current(root)['status']=='no_active_receipt'


def test_stage_advice_is_per_scope_and_never_execution_input(machine,capsys):
    root,data=machine
    path=root/'idea.json';idea={'squad':['芬'],'idea':'先放先锋'}
    save(path,idea)
    args=['preferences','--stage','１-７','--set',str(path)]
    assert ark.main(args)==0 and json.loads(capsys.readouterr().out)['status']=='preview'
    assert prefs.stage_card(root,'1-7')['candidate'] is None
    for state in ('saved','unchanged'):
        assert ark.main(args+['--apply'])==0 and json.loads(capsys.readouterr().out)['status']==state
    inputs=dict(stage='1-7',layer='normal',max_attempts=3)
    save(root/'stage.json',inputs)
    assert ark.main(['plan','mainline','--inputs',str(root/'stage.json')])==0
    plan=json.loads(capsys.readouterr().out)
    assert plan['inputs']==inputs and plan['personal_advice_not_instructions']['candidate']==idea
    assert prefs.stage_card(root,'1-7','hard')['candidate'] is None
    assert prefs.stage_card(root,'1-8')['candidate'] is None
    assert prefs.load(root,data)=={}
    assert prefs.location(root,dict(data,account_key='other'))[1]!=prefs.location(root,data)[1]
    for invalid in (dict(idea,command='run'),dict(idea,medicine=3),dict(idea,squad='x'),{'idea':'a\nb'}):
        with pytest.raises(ValueError):prefs.stage_card(root,'1-7',change=invalid,apply=True)
    with pytest.raises(ValueError):prefs.stage_card(root,'../1-7',change=idea,apply=True)
    assert prefs.stage_card(root,'1-7')['candidate']==idea
