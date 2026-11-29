from pathlib import Path
from types import SimpleNamespace
from PIL import Image
import daily_execution_vector_v1 as vector
import pytest
from paradox_batch_v1 import retain_settlement
from receiver_session_v1 import selected_result
from module_mission_energy_v1 import restore

def test_current_named_steps_only_and_cleanup_is_not_effect():
    s={'run_id':'run-a','requested_steps':[{'key':'m','task':'module.bulk'}],
       'results':{'unselected':{'status':'failed'},'m':{'task':'module.bulk','status':'partial'}},'cleanup_verified':True}
    assert not selected_result(s)['business_complete']
    s['results']['m']=dict(task='module.bulk',status='succeeded',evidence=['same-run.json'])
    assert selected_result(s)['business_complete']
    s['results']['m']['task']='operator.paradox'
    assert not selected_result(s)['business_complete']

def test_refreshed_cache_does_not_destroy_settlement(tmp_path):
    frame=tmp_path/'cache.png';dst=tmp_path/'attempt';Image.new('RGB',(640,360),'blue').save(frame)
    path,digest=retain_settlement(frame,dst);original=Path(path).read_bytes()
    Image.new('RGB',(640,360),'white').save(frame)
    assert retain_settlement(frame,dst) is None and Path(path).read_bytes()==original and len(digest)==64
    assert not retain_settlement(tmp_path/'not-present.png',dst)

def test_unauthorized_medicine_never_opens_a_screen(tmp_path):
    app=SimpleNamespace(module_mission_supply=dict(account={'uid':'other'},max_potions=1))
    assert restore(app,{'name':'甲','branch':'XYZ-X'},{'uid':'a'},dict(code='5-3'),{},tmp_path)=='mission_stamina_insufficient'

def test_medicine_tab_can_be_cancelled_but_stone_prompt_does_not_match():
    from operator_training_return_v1 import return_page
    from module_mission_energy_v1 import medicine_gain
    rows=[('使用药剂恢复',1200,156),('使用至纯源石恢复',1714,156),('清空选择',1742,598),
          ('是否花费以上理智合剂提升80理智?',1407,762)]
    assert medicine_gain(dict(items=rows))==80 and return_page(rows)=='medicine_preview'
    rows[-1]=('是否花费1至纯源石恢复理智?',1407,762)
    assert medicine_gain(dict(items=rows)) is None and return_page(rows)!='medicine_preview'

def test_tail_menu_is_not_activity_fight_or_an_omitted_requirement():
    v=vector.new('a',{'id':1});vector.seal_queue(v,['Award'],{'Award':dict(ok=True,completed=True)},True)
    assert v['steps']['maa.Fight']['status']=='not_selected' and v['steps']['maa.Award']['status']=='completed'

def test_one_bottle_policy_is_exact_and_survives_public_routing():
    from receiver_goals_v1 import compile_goal
    from receiver_catalog_v1 import validate
    rule=dict(account=dict(client='com.hypergryph.arknights',uid='12345678'),operator='测试',branch='ABC-X',
              stage='5-3',max_potions=1,request_id='once-12345')
    args=dict(targets=[dict(operator='测试',branch='ABC-X',target_level=1)],include_missions=True,mission_supply=rule)
    task,params=compile_goal('module',args);validate(task,params);assert params['mission_supply']==rule
    for wrong in (dict(max_potions=2),dict(branch='ABC-Y'),dict(allow_originium=True),dict(request_id='../bad')):
        with pytest.raises(ValueError):compile_goal('module',dict(args,mission_supply=dict(rule,**wrong)))
    with pytest.raises(ValueError):compile_goal('module',dict(args,include_missions=False))


def test_trial_quote_can_ignore_an_art_glyph_but_not_a_different_printed_name():
    from module_mission_recipe_v1 import named_trial_panel
    rows=[('是否解锁',1425,882),('当“吹尽狂沙”？',1615,882),('任务已完成',444,250),('任务',393,527)]
    assert named_trial_panel(rows,dict(module_title='“吹尽狂沙”'))
    assert not named_trial_panel(rows,dict(module_title='“狂沙”'))
    assert not named_trial_panel(rows[:-1],dict(module_title='“吹尽狂沙”'))


def test_native_episode_only_never_submits_fight_or_restarts_from_home(tmp_path,monkeypatch):
    import json
    import module_mission_recipe_v1 as r,module_target_flow_v1 as flow,maa_utility_custom_v1 as native
    from unittest.mock import Mock
    resources=tmp_path/'resource/tasks';resources.mkdir(parents=True)
    (resources/'tasks.json').write_text(json.dumps({'Episode5':{'baseTask':'05@EpisodeNew','sub':['ToChapterNew@StageTheme']}}))
    app=SimpleNamespace(_maa_task_queue_running=lambda:False,_maa_install_root=lambda:tmp_path,goto_terminal_main=Mock(return_value=True),
                       goto_main_menu=Mock(),goto_chapter=Mock(),_find_stage_node_text=lambda *_:(700,400))
    nav=Mock(return_value={'status':'native_completed_effect_pending','timed_out':False});monkeypatch.setattr(native,'_submit',nav)
    monkeypatch.setattr(flow,'_shot',lambda *_:dict(items=[('5-3',700,400),('5-2',500,300)]))
    tap=Mock();monkeypatch.setattr(flow,'_tap',tap)
    assert r.reopen_designated_map(app,dict(stageId='main_05-03',code='5-3',difficulty='NORMAL'),tmp_path)
    assert nav.call_args.args[1:3]==('Custom',{'task_names':['Episode5']}) and tap.call_args.args==(app,(700,400))
    app.goto_main_menu.assert_not_called();app.goto_chapter.assert_not_called()

@pytest.mark.parametrize('left,right',[('其他条件（０／','１）'),('其他条件 ( 0','/ 1 )')])
def test_same_slot_wrapped_counter_ignores_width_and_punctuation(left,right):
    from module_mission_recipe_v1 import visual_lines,slot_ratios
    assert slot_ratios(visual_lines([(left,600,641),(right,400,683)]))=={(0,1)}
    assert not slot_ratios(visual_lines([(left,600,318),(right,400,595)]))

@pytest.mark.parametrize('name,printed',[('示例套件','「示例套件」？'),('「石之证」','◆“石之证”？')])
def test_title_layout_is_not_specific_to_one_operator(name,printed):
    from module_mission_recipe_v1 import named_trial_panel
    rows=[('任務已完成',420,246),('任務',400,526),('是否解鎖',1473,882),(printed,1650,882)]
    assert named_trial_panel(rows,{'module_title':name})
    assert not named_trial_panel(rows,{'module_title':name+'乙'})

def test_paid_footer_reuses_exact_recovered_line_but_not_two_conflicting_offers():
    from operator_module_queue_v1 import module_prompt
    g=dict(module_title='同名道具')
    rows=[('确认将',1375,882),('同名道具',1530,879),('升至3级？',1726,881)]
    assert module_prompt(rows,g,3) and not module_prompt(rows,g,2)
    fused=rows+[('确认将同名道具升至3级？',1540,882)]
    assert module_prompt(fused,g,3)
    assert not module_prompt(fused+[('确认将别的道具升至3级？',1540,882)],g,3)

def test_dossier_return_uses_the_shared_layout_even_when_skin_hides_role_text():
    import paradox_batch_v1 as batch
    from operator_training_return_v1 import return_page
    t=dict(stage='mem_example_1',title='样例关',operator='样例人');maps={t['stage']:t}
    rows=[('+',1242,291),('+',1242,526),('十',1242,759),('Example',115,802),
          ('+',1242,990),('画师',264,1024),('配音',686,1024)]
    assert return_page(rows)=='dossier' and batch.archive_target(rows,maps,{t['stage']:{'example'}})==t
    assert batch.archive_target(rows,maps,{t['stage']:{'different'}}) is None
    assert return_page(rows[2:])!='dossier'

def test_profile_return_does_not_require_a_released_module_for_this_operator():
    from operator_training_return_v1 import return_page
    rows=[('属性',70,381),('信赖值',100,617),('精英化',1520,398),('潜能',1816,400),
          ('RANK 7',1797,554),('模组',1795,842)]
    assert return_page(rows)=='profile'
    assert return_page([r for r in rows if r[0]!='潜能']) is None

def test_paradox_title_width_is_consistent_for_both_discovery_and_effect():
    import paradox_batch_v1 as batch,paradox_simulation_v1 as single
    target=dict(stage='mem_example_1',title='哎呀，人呢？',operator='样例')
    rows=[('悖论模拟',1736,130),('哎呀，人呢?',1756,220),('开始模拟',1766,987),('可开始模拟作战',178,1013)]
    assert single.detail_target(rows,{target['stage']:target})==target and batch.detail_state(rows,target)=='pending'
    assert batch.detail_state([*rows[:-1],('已完成模拟作战',178,1013)],target)=='completed'
    assert not single.detail_target(rows,{target['stage']:dict(target,title='哎呀，人呢2？')})

def test_common_width_lookup_keeps_raw_evidence_and_refuses_ambiguous_coordinates():
    from scan_retry_v1 import display_key,width_lookup
    def exact(rows,label):return next(((x,y) for s,x,y in rows if s==label),None)
    raw=[('ＯＳ－７',50,80),('０／１',60,120)]
    assert width_lookup(exact,raw,'OS-7')==(50,80) and width_lookup(exact,raw,'0/1')==(60,120)
    assert width_lookup(exact,[('？',1,2)],'?')==(1,2) and width_lookup(exact,[('?',1,2)],'？')==(1,2)
    assert width_lookup(exact,raw+[('OS-7',100,80)],'OS-7') is None
    assert raw[0][0]=='ＯＳ－７' and display_key('①')!='1' and display_key('ｶﾞ')=='ガ'
