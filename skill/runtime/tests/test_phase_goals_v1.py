"""Real standard daily event step with isolated UI/MAA ports and account storage."""
from contextlib import contextmanager
from copy import deepcopy
from unittest.mock import Mock, patch

import pytest
import arknights_daily_runtime_v12 as app
import activity_phase_v1 as phases
import event_sections_v1 as sections
import rerun_goals_v1 as goals
import funded_activity_v1 as funded


def make(phase=1):
    stages=[dict(display='ZX-1',internal='n',modes=['normal']),
            dict(display='ZX-EX-1',internal='x',challenge_internal='xc',modes=['normal','challenge']),
            dict(display='ZX-S-1',internal='s',modes=['normal'])]
    windows=[dict(status='open' if i<=phase else 'pending',name=k,opens_at=('2000' if i<=phase else '2099')+'-01-0'+str(i)+'T00:00:00+08:00',
                  targets=[[item['display'],m] for m in item['modes']])
             for i,(k,item) in enumerate(zip(['昼','夜','终'],stages),1)]
    e=dict(kind='new',name='样例',stage_prefix='ZX',task_keywords=['活动任务'],first_clear_modes=['normal'],
           start='2000-01-01T00:00:00',end='2100-01-01T00:00:00',farm_stage='ZX-1',
           stages=stages[:phase],phase_plan=dict(family='sample',sections=windows),pending_sections=windows[phase:])
    data=dict(stages=[dict(id=sid,code=s['display'],difficulty=mode)
        for s in stages for sid,mode in [(s['internal'],'NORMAL'),(s.get('challenge_internal'),'FOUR_STAR')] if sid],
        missions=[dict(template='CompleteAnyStage',param=['0',sid,grade]) for sid,grade in
                  [('n','2'),('x','2'),('xc','2'),('s','3')]])
    phases.attach_objectives(e,data)
    return e


def visit(e,missing=(),owned=3,details=None):
    board=[('活动任务',620,90)]
    for i,(code,mode) in enumerate(sorted(goals.required(e))):
        name=('以3星评价完成' if mode=='stars' else '通关')+code+('突袭模式' if mode=='challenge' else '')
        board.extend([(name,720,180+i*145),('0/1' if (code,mode) in missing else 'completed',1250,185+i*145)])
    lobby=[('样例',925,950),('活动任务',500,805),('查看蚀刻章套组',1700,150)]
    medals=[('样例蚀刻章套组',480,640),('共计3枚',1260,645),('已获得%d枚'%owned,1560,640),('蚀刻章列表',1430,835)]
    return [board,lobby,medals,*([details,medals] if details else []),lobby]


@contextmanager
def scenario(root,e,frames,uid='12345678',known=(),outcome=True,replay_writer=None):
    actions=[]
    shots={}
    seq=iter(frames)
    home=root/(uid+'-home.png')
    home.write_bytes(b'home-of-test-account')
    shots[str(home)]=[('ID:'+uid,140,660)]
    def shot(tag):
        path=root/f'frame_{len(shots)}.png'
        rows=next(seq)
        path.write_bytes(repr(rows).encode())
        shots[str(path)]=rows
        return str(path)
    def battle(ev,item,mode='normal',**kw):
        actions.append(('force' if kw.get('force_replay') else 'first',item['display'],mode))
        app.verify_battle()
        return outcome
    def claim(event):
        actions.append('claim')
        app._RUN_SUMMARY['event']['task_rewards']=dict(status='completed',claimed_buttons=0)
        return True
    def farm(stage_code,times):
        actions.append('farm')
        return True
    with patch.multiple(app,BASE=str(root),PKG='demo',log=Mock(),_RUN_SUMMARY=dict(development_home_evidence=[str(home)]),
            _load_event_progress=lambda:{},_load_event_checkpoint_hint=Mock(),_block_stamina_flow=Mock(),
            shot=shot,ocr=lambda p:shots[p],tap=Mock(),wait=Mock(),back=Mock(),swipe=Mock(),
            _event_page_attention=Mock(),_maa_task_queue_running=lambda:False,verify_event_navigation_ready=lambda ev:True,
            goto_main_menu=lambda:True,write_status=Mock(),reload_maa_after_config_switch=Mock(),
            _plan_allows=lambda action:True, _update_event_task_replay=replay_writer if replay_writer is not None else Mock(),
            claim_event_task_rewards=claim,
            _event_mode_has_trusted_clear_evidence=lambda n,s,m:(s,m) in known,
            verify_battle=lambda:'perfect',mode_event=farm,clear_event_stage=battle), \
            patch.object(funded,'target',return_value=False),funded.boundary(app):
        yield actions

def test_phased_normal_ex_and_s(tmp_path):
    known=set()
    for phase,added in [(1,[('ZX-1','normal')]),(2,[('ZX-EX-1','normal'),('ZX-EX-1','challenge')]),(3,[('ZX-S-1','normal')])]:
        e=make(phase)
        with scenario(tmp_path,e,visit(e),known=known) as calls:
            assert app._run_full_event_steps(e)==(True,True)
            assert calls==[('first',*a) for a in added]+['claim','farm']
            assert app._RUN_SUMMARY['event']['activity_goals']['saved_complete']
        known.update(added)
        e['phase_plan']['revision']='client-changed'
        e['stages'].reverse()
        with scenario(tmp_path,e,[],known=known) as calls:
            assert app._run_full_event_steps(e)==(True,True)
            assert app.claim_event_task_rewards(deepcopy(e)) is True
            assert calls==['farm']
            assert app._RUN_SUMMARY['event']['activity_goals']['cache_hit']


def test_no_replay_when_this_battle_was_just_settled(tmp_path):
    e=make()
    with scenario(tmp_path,e,visit(e,{('ZX-1','normal')})) as calls:
        assert app._run_full_event_steps(e)[0] is False
        assert calls==[('first','ZX-1','normal'),'claim']
        app._event_page_attention.assert_called_once()

def as_rerun():
    return dict(make(),kind='rerun',replay_stages=['ZX-1'])


@pytest.mark.parametrize('change',['none','other_uid','season','new_goal','damage','failure','unresolved'])
def test_rerun_reuses_only_valid_complete_evidence(tmp_path,change):
    e=as_rerun()
    with scenario(tmp_path,e,visit(e)) as calls:
        assert app._run_full_event_steps(e)==(True,True)
        assert calls==['claim','farm']
        store,_,key=phases.binding(app,e,goals.required(e))
    if change=='other_uid':uid='76543210'
    else:uid='12345678'
    if change=='season':e['start']='2000-01-02T00:00:00'
    if change=='new_goal':
        e.update(task_three_star_targets=['ZX-1'])
        e['phase_plan']['mission_count']=2
    if change=='damage':
        record=store.decision(**key)['fact']
        (store.folder/record['evidence'][0]['path']).write_bytes(b'damage')
    if change=='failure':store.invalidate(**key,reason='conflict')
    if change=='unresolved':e['phase_plan']['unresolved_notice']=True
    with scenario(tmp_path,e,visit(e),uid=uid) as calls:
        result=app._run_full_event_steps(e)
        if change=='unresolved':
            assert not calls and result[0] is False
        elif change=='none':
            assert result==(True,True) and calls==['farm']
        else:
            assert result==(True,True) and calls==['claim','farm']


def test_only_pending_medals_no_early_replay_or_seal(tmp_path):
    e=make()
    rows=[('总收集数',150,270),('活动奖章',1800,340),('样例',816,236),
          ('特殊奖章',864,352),('获得方式',884,413),('通关ZX-EX-1',1133,412)]
    with scenario(tmp_path,e,visit(e,owned=2,details=rows),known={('ZX-1','normal')}) as calls:
        assert app._run_full_event_steps(e)==(True,True)
        assert calls==['claim','farm']
        assert app._RUN_SUMMARY['event']['activity_goals']['future_medals_pending']
        assert not list(tmp_path.rglob('actual_state.json'))


def test_known_clear_but_task_missing_only_force_current_layer(tmp_path):
    e=make(2)
    known={('ZX-1','normal'),('ZX-EX-1','normal'),('ZX-EX-1','challenge')}
    writer=Mock()
    with scenario(tmp_path,e,visit(e,{('ZX-EX-1','challenge')})+visit(e),known=known,replay_writer=writer) as calls:
        assert app._run_full_event_steps(e)==(True,True)
        assert calls==['claim',('force','ZX-EX-1','challenge'),'claim','farm']
        writer.assert_not_called()


def test_selected_replay_writer_is_reachable_for_an_actual_rerun(tmp_path):
    writer=Mock()
    e=dict(make(2),kind='rerun')
    with scenario(tmp_path,e,[],replay_writer=writer):
        app._update_event_task_replay(e,'ZX-EX-1:challenge','pending_stamina','no battle')
        writer.assert_called_once_with(e,'ZX-EX-1:challenge','pending_stamina','no battle')


def test_no_new_unlock_if_due_but_unresolved(tmp_path):
    e=make()
    e['pending_sections'][0]['opens_at']='2010-01-01T00:00:00+08:00'
    with scenario(tmp_path,e,[]) as calls,patch.object(sections,'renew_if_due',return_value=False):
        assert app._run_full_event_steps(e)[0] is False
        assert not calls


def test_fresh_unknown_never_seals_or_starts_farm(tmp_path):
    e=make()
    e['phase_plan']['unsupported_missions']=['unidentified']
    with scenario(tmp_path,e,[],known={('ZX-1','normal')}) as calls:
        assert app._run_full_event_steps(e)[0] is False
        assert not calls and not list(tmp_path.rglob('actual_state.json'))

def test_projection_title_and_cumulative_join_use_ids():
    import event_sections_v1 as s
    info={'basicInfo':{'a':dict(name='样例',startTime=1,endTime=20,medalGroupId='g')},
          'missionData':[dict(missionGroup='a',id='second',template='CompleteStageAct',param=['0','n^x','10']),
                         dict(missionGroup='a',id='first',template='CompleteAnyStage',param=['0','n','2'])]}
    st=dict(stages={'n':dict(zoneId='a_zone',code='ZX-1',stageType='ACTIVITY',difficulty='NORMAL'),
                    'x':dict(zoneId='a_zone',code='ZX-EX-1',stageType='ACTIVITY',difficulty='NORMAL')},
            stageValidInfo={'n':dict(startTs=1,endTs=20),'x':dict(startTs=10,endTs=20)})
    row=s.project(info,dict(zones={}),st)['a']
    e=make()
    phases.attach_objectives(e,row)
    assert goals.required(e)=={('ZX-1','normal'),('10','count')}
    assert s.task_titles(dict(medalList=[dict(medalId='m',getMethod='完成[测试图册]中全部内容，并领取奖励')],
                              medalTypeData=dict(activityMedal=[dict(groupId='g',medalId=['m'])])))=={'g':'测试图册'}


def test_spending_medal_never_spends_or_seals_account(tmp_path):
    e=make()
    rows=[('总收集数',150,270),('活动奖章',1800,340),('样例',816,236),
          ('特殊奖章',864,352),('获得方式',884,413),('样例活动期间，在[商店]中消耗4000个代币',1133,412)]
    with scenario(tmp_path,e,visit(e,owned=2,details=rows),known={('ZX-1','normal')}) as calls:
        assert app._run_full_event_steps(e)==(True,True)
        assert calls==['claim','farm']
        assert not list(tmp_path.rglob('actual_state.json'))
        assert app._RUN_SUMMARY['event']['activity_goals']['status']=='open_tasks_verified'
