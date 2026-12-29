"""Rerun integration: real daily dispatch, no account/device operations."""
from contextlib import contextmanager
from unittest.mock import Mock,patch
from types import SimpleNamespace as NS

import pytest
import arknights_daily_runtime_v12 as app
import funded_activity_v1 as funded
import rerun_goals_v1 as goals


def season():
    return dict(name='样例',start='now',kind='rerun',stage_prefix='AB',
        task_keywords=['活动任务'],combat_keywords=['行动地图'],farm_stage='AB-2',
        replay_stages=['AB-2','AB-EX-4','AB-EX-5'],
        required_challenge_replays=['AB-EX-5'],task_claim_enabled=True,
        stages=[dict(display=s,internal='id:'+s,modes=['normal','challenge']) for s in
                ['AB-2','AB-EX-4','AB-EX-5']])


def board(miss=(),extra=()):
    v=[('活动任务',800,90)]
    for i,t in enumerate(['AB-2','AB-EX-4','AB-EX-5','AB-EX-5突袭模式']):
        v.extend([('通关'+t,780,210+i*155),('0/1' if t in miss else 'completed',1310,209+i*155)])
    return v+list(extra)


def medal(n=4):
    return [('样例蚀刻章套组',520,645),('共计 4 枚',1270,650),
            ('已获得%d枚'%n,1510,650),('蚀刻章列表',1450,843)]


def visit(items,owned=4,extra=()):
    lobby=[('样例',950,950),('活动任务',500,890),('查看蚀刻章套组',1710,190)]
    return [items,lobby,medal(owned),*extra,lobby]


@contextmanager
def scene(event,frames,*,result='perfect',season_id='now',claims=True):
    screen=iter(frames)
    calls=[]
    def capture(key):
        rows=next(screen)
        return rows
    def execute(ev,item,mode,force_replay):
        assert ev is event and force_replay
        calls.append((item['display'],mode))
        value=app.verify_battle()
        return True if value in ('perfect','cleared') else value
    def claim(ev):
        calls.append('claim')
        app._RUN_SUMMARY.setdefault('event',{})['task_rewards']=dict(status='completed',claimed_buttons=0)
        return claims
    def farm(stage_code,times):
        calls.append(('farm',stage_code,times))
        return True
    def proxy(ev):
        calls.append(('proxy',ev['replay_stages']))
        return True
    history=dict(event_start=season_id,stages={s:dict(status='completed',actual_runs=1)
        for s in event['replay_stages']+[s+':challenge' for s in event['required_challenge_replays']]})
    with patch.multiple(app,log=Mock(),_RUN_SUMMARY={},_block_stamina_flow=Mock(),
            _load_event_progress=lambda:dict(events={event['name']:dict(task_replay=history)}),
            shot=capture,ocr=lambda key:key,tap=Mock(),wait=Mock(),back=Mock(),swipe=Mock(),
            _event_page_attention=Mock(),_maa_task_queue_running=lambda:False,
            goto_main_menu=lambda:True,write_status=Mock(),reload_maa_after_config_switch=Mock(),
            _plan_allows=lambda action:True, _update_event_task_replay=Mock(),
            _event_task_replay_deferred_today=lambda e,k:False,claim_event_task_rewards=claim,
            verify_battle=lambda:result,mode_event=farm,clear_event_stage=execute,
            mode_event_rerun_tasks=proxy),patch.object(funded,'target',return_value=False),funded.boundary(app):
        yield calls


def run(e):
    return app._run_full_event_steps(e)


def test_wrong_ledger_ordinary_not_challenge_recheck_before_farm():
    e=season()
    frames=visit(board(['AB-EX-4','AB-EX-5']),2)+visit(board())
    with scene(e,frames) as calls:
        assert run(e)==(True,True)
        assert calls==['claim',('AB-EX-4','normal'),('AB-EX-5','normal'),'claim',('farm','AB-2',99)]
        assert app._RUN_SUMMARY['event']['rerun_goals']['status']=='verified'


def test_manual_completions_are_not_replayed():
    e=season()
    with scene(e,visit(board()),season_id='old') as calls:
        assert run(e)==(True,True)
        assert calls==['claim',('farm','AB-2',99)]


def test_challenge_only():
    e=season()
    with scene(e,visit(board(['AB-EX-5突袭模式']))+visit(board())) as calls:
        assert run(e)==(True,True)
        assert calls[1]==('AB-EX-5','challenge')


def test_stale_chapter_or_failed_job_never_farms():
    for state in ('failed','cleared','stamina','timeout'):
        e=season()
        with scene(e,visit(board(['AB-EX-4'])),result=state) as calls:
            assert run(e)[0] is False
            assert calls==['claim',('AB-EX-4','normal')]

def test_after_repair_still_missing_does_not_buy_another_attempt():
    e=season()
    with scene(e,2*visit(board(['AB-EX-4']))) as calls:
        assert run(e)[0] is False
        assert calls==['claim',('AB-EX-4','normal'),'claim']
        app._event_page_attention.assert_called_once()


def test_count_runs_are_the_material_runs_then_claim():
    e=season()
    e['task_clear_targets']=[10]
    def counts(n):
        return board(extra=[('通关活动关卡10次，不含教学关',800,900),(str(n)+'/10',1330,901)])
    cards=[('总收集数',100,450),('活动奖章',1800,340),('样例',816,236),
           ('“集合”',868,352),('获得方式',884,413),('获得3枚前置蚀刻章(2/3)',1133,412),
           ('1/100',1798,417),('做任务奖章',925,556),('获得方式',884,618),
           ('完成[活动任务]中全部内容，并领取奖励(9/10)',1220,618),('曲谱',1800,618)]
    frames=visit(counts(8),2,[cards,medal(2)])+visit(counts(10))
    def battle(stage_code,times):
        calls.append(('farm',stage_code,times))
        app._RUN_SUMMARY['event']['farm']=dict(stage=stage_code,actual_runs=times)
        return True
    with scene(e,frames) as calls,patch.object(app,'mode_event',battle), \
            patch.object(funded,'target',return_value=dict(stage='AB-2',cost=10)), \
            patch.object(funded,'allowed',return_value=True),patch.object(funded,'detail_balance',return_value=None), \
            patch.object(funded,'read_balance',side_effect=[45,25,5]), \
            patch.object(funded,'run_batch',lambda a,e,w,s,t:w(s,t)):
        assert run(e)==(True,True)
        assert calls==['claim',('farm','AB-2',2),'claim',('farm','AB-2',2)]


def test_wrong_board_or_wrong_medal_or_reward_never_opens_farm():
    for frames,claims in [([[]]*3,True), ([],False),
            (visit(board())[:2]+[[('别的蚀刻章套组',400,540),*medal()[1:]]]*3,True)]:
        e=season()
        with scene(e,frames,claims=claims) as calls:
            assert run(e)[0] is False
            assert calls==['claim']


def test_counters_on_other_rows_and_sidepanel_are_not_missions():
    e=season()
    r=goals.board([('通关AB-EX-5',755,330),('通关AB-EX-5突袭模式',755,580),
           ('通关AB-2后招募干员',303,950),('0/1',1315,583)],goals.required(e))
    assert r=={('AB-EX-5','challenge'):1}
    assert not goals.medal_set([('其他样例蚀刻章套组',510,540),*medal()[1:]],e)

@pytest.mark.parametrize('condition,direct',[
    ('通关AB-EX-4',True),('通关AB-EX-5突袭模式',True),
    ('不编入特种干员通关AB-EX-4',False),('通关其他-EX-4',False),
    ('消耗活动货币500',False),('通关AB-EX-4且无人撤退',False)])
def test_one_missing_medal_not_automatic_generic_clear(condition,direct):
    rows=[('样例',810,210),('总收集数',100,450),('活动奖章',1800,340),
          ('独立奖章',928,338),('获得方式',882,400),('-'+condition,1123,400),
          ('78/100',1800,401)]
    frames=visit(board(),3,[rows,medal(3)])+visit(board())
    e=season()
    with scene(e,frames) as calls:
        assert run(e)[0] is direct
        if direct:
            assert calls[1]==goals.objective(condition) and calls[-1][0]=='farm'
        else:
            assert calls==['claim']
            app._event_page_attention.assert_called_once()


def test_partial_board_does_not_clear_or_repeat():
    e=season()
    half=board()[:5]
    with scene(e,[half,half,*visit(board())[1:]]) as calls:
        assert run(e)[0] is False
        assert calls==['claim'] and app.swipe.call_count==1


def test_use_existing_proxy_for_fresh_mission_only():
    e=season()
    frames=visit(board(['AB-EX-4']))+visit(board())
    with scene(e,frames,season_id='old') as calls:
        assert run(e)[0] is True
        assert calls[1]==('proxy',['AB-EX-4'])


def test_single_task_not_intercepted_by_daily():
    e=season()
    with scene(e,[]) as calls:
        assert app.mode_event(stage_code='AB-2',times=1)
        assert calls==[('farm','AB-2',1)]


@pytest.mark.parametrize('first',[True,False])
def test_old_group_hint_cannot_replay_finished_or_merge_ordinary_and_ex(first):
    e=season()
    e['native_group']=dict(stage='SSReopen-AB',targets=['AB-2','AB-EX-4'])
    missing=['AB-EX-4','AB-EX-5','AB-EX-5突袭模式']
    if first:missing.insert(0,'AB-2')
    with scene(e,visit(board(missing))+visit(board()),season_id='old') as calls:
        assert run(e)==(True,True)
        assert calls==['claim',*[('proxy',[s]) for s in missing[:-1]],
                       ('AB-EX-5','challenge'),'claim',('farm','AB-2',99)]

@pytest.mark.parametrize('status,go',[('not_cleared',True),('unknown',False),('no_runs',False)])
def test_fresh_loss_requires_board_and_exact_receipt(status,go):
    e=season()
    frames=visit(board(['AB-EX-4']))*2+visit(board())
    def lost(event):
        calls.append('attempt')
        app._RUN_SUMMARY['proxy_outcomes']=[dict(stage='AB-EX-4',status=status,reason='zero_stars')]
        return False
    with scene(e,frames,season_id='old') as calls,patch.object(app,'mode_event_rerun_tasks',lost):
        assert run(e)[0] is go
        assert calls==(['claim','attempt','claim',('AB-EX-4','normal'),'claim',('farm','AB-2',99)]
                      if go else ['claim','attempt'])


def test_no_action_when_claim_fails_or_permission_changes():
    e=season()
    with scene(e,visit(board(['AB-EX-4']))) as calls,patch.object(
            app,'_plan_allows',lambda k:k!='event_task_claim'):
        assert run(e)[0] is False
        assert not calls


def test_non_rerun_unaffected():
    e=dict(season(),kind='new')
    with scene(e,[]) as calls,patch.object(app,'mode_event_first_clear',return_value=True):
        assert run(e)==(True,True)
        assert calls==['claim',('farm','AB-2',99)]
