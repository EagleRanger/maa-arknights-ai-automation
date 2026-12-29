"""Late chapter navigation. No live input, battles or user assets in this suite."""
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock
import pytest
import maa_mainline_index_v1 as m

GRID=[('默认进度',1110,62),('奖励进度',1275,62),('完成进度',1440,62),('乐章',1808,62)]


def _app(root, frames):
    return N(_RUN_MUTEX_HANDLE=True,_maa_task_queue_running=Mock(return_value=False),
             _maa_install_root=lambda:root, tap=Mock(),back=Mock(),swipe=Mock(),
             wait=Mock(),shot=Mock(side_effect=iter(frames)),
             ocr=lambda f:frames[f],log=Mock(),_event_page_attention=Mock())


@pytest.mark.parametrize('target',[10,11,12,13,14,15,16,17])
def test_late_chapter_grid_requires_consistent_badge_and_title(monkeypatch,target):
    app=N(_ocr_engine=Mock(),CHAPTER_NAMES={target:'测试章节',30:'其它章节'})
    app._ocr_engine.text_recognizer.return_value=([(str(target),.99)],0)
    monkeypatch.setattr(m,'_image',lambda f:__import__('numpy').zeros((1080,1920,3),dtype='uint8'))
    monkeypatch.setattr(m,'_badges',lambda _: [(344,319)])
    monkeypatch.setattr(m,'_unique_template',lambda *args:(.91,(1432,798)))
    monkeypatch.setattr(m,'_canvas',lambda _:True)
    rows=GRID+[('测试章节',232,247)]
    point=m._step(app,target,'frame',rows,Path('.'))
    assert point[1:] == ('tap',(234,209))
    assert not m._step(app,target,'frame',GRID+[('其它章节',232,247)],Path('.'))
    app._ocr_engine.text_recognizer.return_value=([('01',1.0)],0)
    assert not m._step(app,target,'frame',rows,Path('.'))
    monkeypatch.setattr(m,'_badges',lambda _: [(344,319),(659,319)])
    app._ocr_engine.text_recognizer.return_value=([(str(target),.999)]*2,0)
    assert not m._step(app,target,'frame',rows,Path('.'))


def _ep10(label='标准实战环境',menu=False):
    active=[('10-2',1126,623),('当前进度',1624,962),('EPISODE',1628,992),('10',1627,1029),
            (label,670 if menu else 276,965)]
    if menu:active.extend([('剧情',193,1040),('磨难' if label=='标准实战环境' else '标准',847,1040)])
    return active


def test_switches_only_the_current_environment(tmp_path):
    normal,menu,hard=_ep10(),_ep10(menu=True),_ep10('磨难险地环境')
    app=_app(tmp_path,{'menu':menu,'transition':menu,'hard':hard})
    new=m.switch_environment(app,10,'hard',('map',normal))
    assert new==('hard',hard)
    assert m.switch_environment(app,10,'hard',new)==new
    assert [c.args for c in app.tap.call_args_list]==[(276,965),(847,1040)]
    assert m.stage_coordinate(hard,10,'10-2','hard')==(1126,623)
    assert not m.stage_coordinate(hard,10,'10-2','normal')
    assert not m.stage_coordinate(hard,10,'H10-2','hard')


def test_never_repeats_an_unconfirmed_environment_choice(tmp_path):
    app=_app(tmp_path,{'menu':_ep10(menu=True),'stale':_ep10(),'stale2':_ep10(),'stale3':_ep10()})
    assert not m.switch_environment(app,10,'hard',('before',_ep10()))
    assert app.tap.call_count==2
    for rows in (_ep10()+[('是否确认',800,700)],_ep10(menu=True),_ep10('剧情体验环境')):
        assert not m.switch_environment(app,10,'hard',('bad',rows))
    assert not m.switch_environment(app,15,'hard',('wrong',_ep10()))
    assert not m.environment_option(_ep10(menu=True)+[('磨难',700,1040)],10,'normal','hard')
    assert app.tap.call_count==2


def test_explicit_inspection_is_a_round_trip_without_start_or_battle(tmp_path):
    import json
    root=tmp_path/'resource'
    root.mkdir()
    table=[{'code':f'10-{i+1}','stageId':f'{prefix}10-0{i}'} for prefix in ('main_','tough_') for i in (1,2)]
    (root/'stages.json').write_text(json.dumps(table))
    normal,hard=_ep10()+[('10-3',1400,420)],_ep10('磨难险地环境')+[('10-3',1400,420)]
    screens={}
    for i in (2,3):
        detail=[(f'10-{i}',1366,134),('开始行动',1660,955)]
        for step,items in enumerate((detail+[('标准',1300,136)],normal,_ep10(menu=True),hard,detail+[('磨难',1300,136)],hard,
                                     _ep10('磨难险地环境',True),normal)):
            screens[str((i,step))]=items
    app=_app(tmp_path,screens)
    result=m.inspect_layers(app,('initial',normal),['10-2','10-3'])
    assert result['status']=='verified_navigation_only' and result['restored']
    assert [n['stage_id'] for n in result['visited']]==['main_10-01','tough_10-01','main_10-02','tough_10-02']
    assert (1660,955) not in [c.args for c in app.tap.call_args_list]
    assert app.back.call_count==4 and app.tap.call_count==12
    for target in (['H10-1'],['10-1'],['10-2','10-2'],['10-2','11-1'],['15-3']):
        with pytest.raises(ValueError):m.episode_stage_ids(tmp_path,target)
    assert not m.detail_identity([('10-2',915,452),('10-3',1366,134),('开始行动',1660,955)],'10-2')


@pytest.mark.parametrize("recover",[False,True])
def test_public_navigation_only_host_closes_without_collections(tmp_path,monkeypatch,recover):
    import json
    import ark,receiver_session_v1 as host,receiver_goals_v1 as goals
    from receiver_catalog_v1 import validate
    from unittest.mock import Mock
    from pathlib import Path
    class Owner:
        def __init__(self,*a,deadline=None,**kw): self.deadline=deadline
        def owns(self,*a):return True
        acquire=start=release=owns
    monkeypatch.setattr('ark_host.environment.EnvironmentOwner',Owner)
    monkeypatch.setattr('operator_optional_inspection_v1.frame',lambda *a:{'screenshot':'initial'})
    (tmp_path/'resource').mkdir()
    (tmp_path/'resource/stages.json').write_text(json.dumps([dict(code='10-2',stageId=p+'_10-01') for p in ('main','tough')]))
    home=[('终端',1450,270),('基建',1500,905),('采购中心',1286,726),('公开招募',1510,748),('仓库',1768,892)]
    terminal=[('ATTENTION',891,130),('TO-DO LIST',1482,129),('MAIN THEME',871,252)]
    standard,hard=_ep10(),_ep10('磨难险地环境')
    detail=[('10-2',1450,141),('开始行动',1650,955)]
    quick=[('首页',139,363),('终端',560,300),('基建',680,360),('采购中心',855,300),('档案',955,350)]
    interruption=[[],[],[],home,home,terminal,hard] if recover else []
    queue=iter([home,terminal,standard,detail+[('标准',1305,136)],standard,_ep10(menu=True),hard,
                *interruption,detail+[('磨难',1305,136)],hard,_ep10('磨难险地环境',True),standard,quick,home])
    forbid=Mock(side_effect=AssertionError('unexpected queue'))
    app=N(BASE=str(tmp_path),PKG='test',_RUN_SUMMARY={},_RUN_MUTEX_HANDLE=1,_initialize_current_run_evidence_boundary=lambda:None,
          _ensure_execution_plan=lambda _:True,_maa_task_queue_running=lambda:False,
          _running_process_images=lambda *_:[],cleanup_after_task=Mock(),_maa_install_root=lambda:str(tmp_path),
          shot=lambda tag:tag+'.png',ocr=lambda frame:next(queue),wait=Mock(),tap=Mock(),swipe=Mock(),back=Mock(),
          run_maa=forbid,run_maa_daily_tasks=forbid,mode_daily=forbid,mode_mainline=forbid)
    monkeypatch.setattr(m,'navigate',lambda port,ch,*_:ch==10)
    request=dict(inspect_stages=['10-2'])
    task,payload=goals.compile_goal('mainline',request)
    assert task=='mainline.inspect'
    from maa_connection_v1 import needs_private
    assert not needs_private(goals.goal_steps(task,payload))
    assert needs_private([dict(task='mainline.stage')])
    config=dict(account_key='test',game_package='test',current_goal=dict(id='mainline',requested=request))
    out=tmp_path/'outputs/route'
    if recover:
        app.goto_main_menu=forbid
        app._runtime_dependencies_ready=lambda:True
        (out/'commands').mkdir(parents=True)
        for i,action in enumerate(('prepare','finish_goal','resume_remaining','finish_goal')):
            (out/'commands'/f'{i}.json').write_text(json.dumps(dict(action=action)))
    assert host.serve(app,goals.goal_steps(task,payload),out,config,
                      sleep=lambda _:pytest.fail((out/'receipt.json').read_text('utf-8')[-1000:]))==0
    state=json.loads((out/'receipt.json').read_bytes())
    assert state['cleanup_verified'] and state['business_complete'] and state['controller_released']
    assert list(state['results'])==['requested']
    proof=state['results']['requested']['data']
    assert proof['restored'] and proof['home_verified'] and not proof['battle_started']
    assert len(proof['visited'])==2
    app.cleanup_after_task.assert_called_once_with(check_badges=False)
    forbid.assert_not_called()
    if recover:
        assert state['inspection_attempts'][0]['data']['pending']==['10-2','hard']
        assert len(state['inspection_attempts'][0]['data']['visited'])==1
        assert json.loads((out/'commands/1.ack.json').read_bytes())['status']=='needs_ai'
        assert proof['original']=='normal'
        assert [x['layer'] for x in proof['visited']]==['normal','hard']
    assert app.tap.call_count==(11 if recover else 9) and app.back.call_count==2
    with pytest.raises(ValueError):validate(task,dict(payload,stage='10-2',max_attempts=1))


def test_navigation_only_forbids_login_ticket_before_it_is_claimed(tmp_path):
    import startup_transition_v1 as start
    from daily_startup_rewards_v1 import boundary as gifts
    from ark_host.environment import EnvironmentOwner
    rows=[('限时登录领取',500,250),('寻访凭证',1100,325),('该物品过期时间',963,440),('点击领取',1281,729)]
    app=N(_RUN_SUMMARY={},_RUN_MUTEX_HANDLE=True,_ocr_engine=None,ocr=lambda p:rows,
          _event_page_attention=Mock(),_maa_task_queue_running=lambda:False,
          get_state=lambda:app.ocr('screen') and 'unknown',
          _runtime_dependencies_ready=lambda:True,ensure_env=lambda:app.get_state()=='main_menu',
          tap=Mock(),back=Mock(),swipe=Mock(),shot=Mock(),wait=Mock(),log=Mock(),handle_popups=Mock())
    owner=EnvironmentOwner(app,owner='mock',clock=lambda:0,deadline=99,prepare_runtime=lambda _:None)
    owner.acquired=True
    with gifts(app),start.navigation_start(app),pytest.raises(RuntimeError,match='纯导航'):
        owner.start()
    app.tap.assert_not_called()
    assert app._RUN_SUMMARY['free_login_ticket']['claimed_count']==0


def test_inspection_preview_and_login_do_not_authorize_claims():
    import startup_transition_v1 as boot
    tap=Mock()
    app=N(tap=tap,back=Mock(),goto_main_menu=Mock(),run_maa_daily_tasks=Mock())
    with boot.navigation_start(app):
        for a in ((960,960),(961,1028),(1281,729)):
            with pytest.raises(RuntimeError):app.tap(*a)
        with pytest.raises(RuntimeError):app.goto_main_menu()
        with pytest.raises(RuntimeError):app.run_maa_daily_tasks(enabled_tasks={'Award'})
    tap.assert_not_called()
    # No permanent change to the normal owner's daily actions.
    app.tap(1,2)
    tap.assert_called_once_with(1,2)


def test_gallery_title_merged_with_other_text_needs_both_page_anchors():
    rows=[('乐章收录',1763,73),('Main Stor漫步主题曲',503,296),('Story Line·RL',322,490),
          ('破碎日冕',816,706),('曲谱',408,1005)]
    assert m.gallery_entry(rows)==(1763,73)
    assert not m.gallery_entry(rows[:-1])
    assert not m.gallery_entry(rows[1:])
    assert not m.gallery_entry(rows+[('乐章收录',1820,71)])
    assert not m.gallery_entry(rows+[('首页',139,368)])
    assert not m.gallery_entry([*rows[:1],('前往主题曲玩法',570,296),*rows[2:]])
    assert not m.gallery_entry([*rows[:1],('主题曲',503,885),*rows[2:]])
