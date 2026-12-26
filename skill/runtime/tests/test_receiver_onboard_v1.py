"""First install must bind choices to the real planner, never start a game."""
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import ark
import receiver_setup_v1 as setup
import receiver_onboard_v1 as ob
import receiver_session_v1 as host
from test_receiver_entry_v1 import fixture,save


@pytest.fixture
def fresh(tmp_path,monkeypatch):
    fixture(tmp_path)
    from test_maa_connection_v1 import make
    # A fake onboarding survey must not accidentally use the real Windows MAA.
    pretend=make(tmp_path.parent/(tmp_path.name+'-external-maa'))
    monkeypatch.setenv('ARKNIGHTS_MAA_ROOT',str(pretend))
    # The temporary machine has no live GUI processes. Keep the real
    # conflict detector, but don't sample unrelated desktop processes.
    import maa_connection_v1 as con
    check=con.foreign_gui
    monkeypatch.setattr(con,'foreign_gui',lambda c:check(c,processes=[]))
    (tmp_path/setup.PROFILE).unlink()
    (tmp_path/ob.TARGET).unlink()
    row=dict(name='模拟器',index=0,created_timestamp=731,android_version='15.0')
    def machine(*_):
        return dict(python=sys.executable,mumu_root=str(tmp_path/'MuMu'),instances=[row],missing={})
    monkeypatch.setattr(ob,'survey',machine)
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    # The default argument of setup.configured was bound at import time.
    # Keep first-use checks isolated even when run from an installed copy.
    from functools import partial
    monkeypatch.setattr(setup,'configured',partial(setup.configured,root=tmp_path))
    monkeypatch.setattr(setup,'preflight',lambda *a,**k:{'status':'PASS','game_actions':0})
    return tmp_path


def answers(root,**kw):
    card=ob.handoff(root=root)['answers']
    return dict(card,confirmed=True,account_key='我的测试号',channel='B服',daily=['startup','recruit','award'],event_extras='off')|kw


def test_trade_first_is_a_real_choice_not_an_inferred_preference(fresh):
    data=answers(fresh)
    assert data['trade_first'] is False
    machine=ob.survey()
    assert 'trade_first' not in ob.choices(data,machine,fresh)[0]
    with pytest.raises(ValueError,match='trade_first'):
        ob.choices(dict(data,trade_first=True),machine,fresh)
    chosen=dict(data,trade_first=True,base_plan='config/user-plan.json')
    assert ob.choices(chosen,machine,fresh)[0]['trade_first'] is True


def test_inline_growth_plan_and_duplicate_keys(capsys):
    assert ark.main(['plan','roguelike','--inputs','{"theme":"BlackFlow","mode":"growth"}'])==0
    assert json.loads(capsys.readouterr().out)['task']=='roguelike.growth'
    with pytest.raises(ValueError,match='重复'):
        ark.resolved_inputs('roguelike','{"mode":"growth","mode":"rewards"}')


def test_read_only_card_has_real_goals_and_no_implicit_choices(fresh):
    before=set(fresh.rglob('*'))
    card=ob.handoff(root=fresh)
    assert card['status']=='confirm_once' and card['answers']['instance']['created_timestamp']=='731'
    assert not card['answers']['confirmed'] and card['answers']['channel'] is None
    assert {g['id'] for g in card['capabilities']}=={g.id for g in ark.BY_GOAL.values() if g.phase!='planned'}
    assert 'blackflow-resume' not in {g['id'] for g in card['capabilities']}
    assert all(g.get('callable') is False for g in card['capabilities'] if g['id'].startswith('stronghold'))
    assert set(fresh.rglob('*'))==before


def test_standard_daily_defaults_to_auto_exchange_but_custom_and_legacy_choices_do_not(fresh):
    card=ob.handoff(root=fresh)
    assert card['answers']['event_extras']=='auto'
    assert '普通日不换龙门币' in card['activity_exchange_boundary']
    rel='config/my-base.json'
    save(fresh/rel,{'plans':[{'rooms':{'manufacture':[{}, {}, {}],'trading':[{}, {}, {}]}} for _ in range(4)]})
    profile,_=ob.choices(answers(fresh,daily='standard',base_plan=rel,event_extras='auto'),ob.survey(),fresh)
    assert profile['auto_event_currency'] is True
    assert profile['allow_finite_event_currency'] is True
    minimal=answers(fresh,daily='standard',base_plan=rel)
    minimal.pop('event_extras')
    assert ob.choices(minimal,ob.survey(),fresh)[0]['auto_event_currency'] is True
    for old in ('free','finite','off'):
        p,_=ob.choices(answers(fresh,daily='standard',base_plan=rel,event_extras=old),ob.survey(),fresh)
        assert p['auto_event_currency'] is False
    with pytest.raises(ValueError,match='附加开关'):
        ob.choices(answers(fresh,event_extras='auto'),ob.survey(),fresh)


@pytest.mark.parametrize('cmd',[['run','daily'],['init'],['check','--task','daily'],['sequence','--plan','not-run','--output','outputs/unstarted']])
def test_clean_live_entry_hands_the_ai_a_checklist(fresh,cmd,capsys):
    before=set(fresh.rglob('*'))
    assert ark.main(cmd)==2
    card=json.loads(capsys.readouterr().out)
    if cmd==['run','daily']:
        assert card['status']=='standard_daily_selected' and card['selected']=='daily.full'
        assert card['required_from_player'] and card['other_goals'] and 'checklist' not in card and not card['can_start']
    else:
        assert card['status']=='confirm_once' and card['checklist']
    assert card['requested_task_started'] is False
    assert card['game_actions']==0 and set(fresh.rglob('*'))==before


def test_one_confirmation_used_by_plan_check_and_run(fresh,monkeypatch,capsys):
    a=answers(fresh);result=ob.handoff(root=fresh,answers=a)
    assert (result['status'],result['game_actions'],result['scheduled'])==('ready_not_started',0,False)
    profile,target,_=setup.configured(root=fresh)
    assert profile['resources']=={'medicine':0,'originium':0} and target['created_timestamp']=='731'
    assert not profile['allow_finite_event_currency']
    assert ark.main(['plan','daily'])==0 and json.loads(capsys.readouterr().out)['inputs']['modules']==a['daily']
    plan=fresh/'once.json'; save(plan,{'modules':['mall']})
    assert ark.main(['plan','daily','--inputs',str(plan)])==0 and json.loads(capsys.readouterr().out)['inputs']['modules']==['mall']
    configured=setup.configured
    monkeypatch.setattr(setup,'configured',lambda path=None:configured(path,root=fresh))
    assert ark.main(['check','--task','daily'])==0
    assert [s['task'] for s in json.loads(capsys.readouterr().out)['task']['modules']]==['daily.startup','daily.recruit','daily.award']
    called=[]
    @contextmanager
    def seam(data,checked,main=None,operations=()):
        assert data['current_goal']['id']=='daily' and main is not None
        called.extend(operations)
        yield lambda:0
    monkeypatch.setattr(setup,'assembled',seam)
    assert ark.main(['run','daily'])==0 and called==['daily.startup','daily.recruit','daily.award']


@pytest.mark.parametrize('change',[
    {'confirmed':False},{'channel':'其他服'},{'instance':{'android_version':'15.0','created_timestamp':'wrong'}},
    {'daily':[]},{'daily':'standard','base_plan':''},{'unapproved_currency':True},{'event_extras':'finite'},
    {'daily':['unknown-module']},{'base_plan':'../other/private.json'}])
def test_invalid_selection_never_creates_config_or_falls_back_to_full(fresh,change):
    with pytest.raises((KeyError,ValueError)):ob.handoff(root=fresh,answers=answers(fresh,**change))
    assert not (fresh/setup.PROFILE).exists() and not (fresh/ob.TARGET).exists()


def test_default_and_optional_flags_really_reach_profile(fresh):
    rel='config/my-base.json'
    save(fresh/rel,{'plans':[{'rooms':{'manufacture':[{}, {}, {}],'trading':[{}, {}, {}]}} for _ in range(4)]})
    a=answers(fresh,daily='standard',base_plan=rel,periodic_sss=True,event_extras='finite')
    r=ob.handoff(root=fresh,answers=a)
    assert r['daily']=='daily.full' and r['periodic_sss'] and r['event_extras']=='finite'
    d,_,_=setup.configured(root=fresh)
    assert d['allow_finite_event_currency'] and d['enable_event_toolbox_in_daily'] and setup.base_plan(d,fresh)==fresh/rel
    originals={n:(fresh/n).read_bytes() for n in [setup.PROFILE,setup.BINDING,ob.TARGET,'PROJECT_CONTRACT.json']}
    assert ob.handoff(root=fresh,answers=a)['status']=='ready_not_started'
    with pytest.raises(ValueError,match='保留现有设置'):ob.handoff(root=fresh,answers=dict(a,event_extras='off'))
    assert all((fresh/n).read_bytes()==v for n,v in originals.items())
    target=setup.read(fresh/ob.TARGET);save(fresh/ob.TARGET,dict(target,created_timestamp='other'))
    with pytest.raises(ValueError,match='实例或服别'):setup.configured(root=fresh)


def test_missing_dependencies_saved_once_not_ready(fresh,monkeypatch):
    a=answers(fresh);original=ob.survey
    monkeypatch.setattr(ob,'survey',lambda *v:dict(original(*v),missing={'便携 MAA':'缺资源','本地 OCR':'缺模型'}))
    r=ob.handoff(root=fresh,answers=a)
    assert r['status']=='configured_needs_setup' and not r['can_run'] and len(r['machine']['missing'])==2
    monkeypatch.setattr(ob,'survey',original)
    assert ob.handoff(root=fresh)['status']=='ready_not_started'


def test_only_first_apply_returns_current_once_only_intent(fresh):
    a=answers(fresh,after_check='run_once_if_ready')
    assert ob.handoff(root=fresh,answers=a)['next_action']=='run_once_if_still_requested'
    assert ob.handoff(root=fresh,answers=a)['next_action']=='show_plan'
    assert ob.handoff(root=fresh)['next_action']=='show_plan'


def test_plain_run_selects_standard_explains_options_then_runs_once_if_ready(fresh,monkeypatch,capsys):
    original=ob.survey
    def known(*args):
        info=original(*args);info['instances'][0]['channels']=['B服'];return info
    monkeypatch.setattr(ob,'survey',known)
    path='config/base_333_inventory_balance_v2.json'
    save(fresh/path,{'plans':[{'rooms':{'manufacture':[{}, {}, {}],'trading':[{}, {}, {}]}} for _ in range(4)]})
    conf=setup.configured
    monkeypatch.setattr(setup,'configured',lambda path=None:conf(path,root=fresh))
    calls=[]
    @contextmanager
    def seam(data,checked,main=None,operations=()):
        assert main is None and 'daily_modules' not in data and data['base_plan']==path
        assert data['enable_event_toolbox_in_daily'] is True and data['allow_finite_event_currency'] is True
        assert data['auto_event_currency'] is True
        yield lambda:calls.append('daily.full') or 0
    monkeypatch.setattr(setup,'assembled',seam)
    assert ark.main(['run','daily'])==0 and calls==['daily.full']
    raw=capsys.readouterr().out
    card,_=json.JSONDecoder().raw_decode(raw)
    assert card['required_from_player']==[] and card['logic']
    choices={row['id']:row for row in card['other_goals']}
    assert {'paradox','training','roguelike','module'} <= choices.keys()
    assert choices['activity-store']['callable'] is False and choices['training-status']['callable'] is False
    assert 'checklist' not in card and conf(root=fresh)[1]['created_timestamp']=='731'


def test_plain_request_multiple_instances_or_unconfirmed_base_never_autostarts(fresh,monkeypatch):
    original=ob.survey
    def two(*args):
        m=original(*args);m['instances'].append(dict(m['instances'][0],index=2,created_timestamp=999));return m
    monkeypatch.setattr(ob,'survey',two)
    s=ob.standard_request(root=fresh)
    assert not s['can_start'] and not (fresh/setup.BINDING).exists()
    assert s['answers']['daily']=='standard' and s['answers']['event_extras']=='auto'
    assert not any('保全' in text or '兑换' in text for text in s['required_from_player'])


def test_new_custom_daily_logs_collects_and_displays_one_result(fresh,monkeypatch):
    from ark_modules.core import Result
    calls=[]
    app=SimpleNamespace(BASE=str(fresh),PKG='com.hypergryph.arknights',LOG_FILE='unchanged',_RUN_SUMMARY={},
        start_log_viewer=lambda **k:calls.append('log') or True,_initialize_current_run_evidence_boundary=lambda:None,
        _ensure_execution_plan=lambda *_:True,_maa_task_queue_running=lambda:False,
        cleanup_after_task=lambda **kw:calls.append('cleanup'),_running_process_images=lambda _:[])
    class Owner:
        def __init__(self,*args,**kw):self.deadline=kw['deadline']
        def acquire(self):return True
        def start(self):return True
        def owns(self,*_):return True
        def release(self):calls.append('release');return True
    class Session:
        def __init__(self,*a,**kw):pass
        def execute(self,task,*a):
            calls.append(task)
            return Result('succeeded','已核验',('frame',))
    monkeypatch.setattr('ark_host.environment.EnvironmentOwner',Owner)
    monkeypatch.setattr('receiver_operations_v1.Session',Session)
    monkeypatch.setattr('operator_optional_inspection_v1.frame',lambda *a:{'screenshot':'initial'})
    monkeypatch.setattr(host,'custom_daily_report',lambda st,out:calls.append(('report',st['business_complete'])) or {'visible':True})
    out=fresh/'outputs/custom-first'
    assert host.serve(app,[dict(key='r',task='daily.recruit')],out,dict(account_key='tester',game_package=app.PKG,current_goal={'id':'daily'},
        auto_finish_custom_daily=True),sleep=lambda _:pytest.fail('must not wait for a second finish command'))==0
    assert calls==['log','daily.recruit','daily.collect','cleanup','release',('report',True)]
    assert setup.read(out/'receipt.json')['cleanup_verified'] is True and app.LOG_FILE=='unchanged'


def test_custom_report_uses_actual_selected_receipts_only(tmp_path,monkeypatch):
    import ark_window_style,visible_window_v1,skill_update_notice_v1 as notices
    launch=Mock();monkeypatch.setattr(ark_window_style,'launch',launch)
    queued=Mock();monkeypatch.setattr(notices,'queued',queued)
    link='https://github.com/EagleRanger/maa-arknights-ai-automation/releases/tag/v1.2.8'
    monkeypatch.setattr(notices,'check',lambda *a:{'notice':'方舟自动化 Skill 有新版本：1.2.7 → v1.2.8。\n更新说明：'+link})
    monkeypatch.setattr(visible_window_v1,'wait_visible',lambda *a:{'hwnd':123})
    state={'finished_at':'2026-12-02T12:00:00+08:00','cleanup_verified':True,'controller_released':True,
           'execution_vector':{'business_complete':False,'steps':[
              dict(task='daily.mall',status='succeeded',verified=True),dict(task='daily.award',status='partial',verified=False)]}}
    r=host.custom_daily_report(state,tmp_path)
    payload=setup.read(Path(r['payload']))
    assert r['visible'] and launch.call_args.args==('report',tmp_path/'result_window.json')
    assert '待核' in payload['headline'] and '未核实' in payload['message'] and '环境已关闭' in payload['message']
    assert '公开招募' not in payload['message']
    assert payload['update_notice']['url']==link and queued.call_count==1
