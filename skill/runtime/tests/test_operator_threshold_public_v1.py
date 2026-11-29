import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

RUNTIME = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('candidate_operator_threshold_v1', RUNTIME/'operator_threshold_v1.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)
ACCOUNT = {'client': 'com.hypergryph.arknights', 'uid': '123456789'}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path/'maa'
    (root/'resource').mkdir(parents=True)
    (root/'resource/battle_data.json').write_text(json.dumps({'chars': {
        'char_test': {'name': '目标', 'profession': 'WARRIOR', 'rarity': 6}}}), encoding='utf-8')
    app = SimpleNamespace(_maa_install_root=lambda: str(root), _maa_task_queue_running=lambda: False)
    fresh = Mock()
    submit = Mock(return_value={'status': 'native_completed_effect_pending'})
    monkeypatch.setitem(sys.modules, 'receiver_box_v1', SimpleNamespace(fresh_box=fresh))
    monkeypatch.setitem(sys.modules, 'maa_utility_custom_v1', SimpleNamespace(_submit=submit))
    monkeypatch.setattr(m, 'capture_level_panel', Mock(return_value={'status': 'level_panel_observed'}))
    monkeypatch.setattr(m, '_promotion_gate', Mock(return_value={
        'status': 'direct_promotion_quote_verified', 'to_elite': 2}))
    return app, fresh, submit, tmp_path/'out'


def box(elite=2, level=60, **changes):
    value = dict(account=ACCOUNT, identity_evidence=['home1.png', 'home2.png'],
                 own_opers=[dict(id='char_test', name='目标', elite=elite, level=level, own=True)],
                 evidence='callbacks.json')
    value.update(changes)
    return value


def call(parts, elite=2, level=60, expected=ACCOUNT):
    app, _, _, out = parts
    permission=m.authorization_for_goal(ACCOUNT,'char_test','Warrior',elite,level,
        purpose='module_selected',source='unit-test approved named goal')
    return m.ensure_threshold(app, '目标', 'Warrior', elite, level, out, expected_account=expected,
                              spend_authorization=permission)


def test_already_satisfied_no_mutation(setup):
    app, fresh, submit, _ = setup
    fresh.return_value = box()
    result = call(setup)
    assert result['status'] == 'already_at_threshold'
    assert result['before'] == result['after']
    assert not result['submissions'] and not submit.called


def test_higher_elite_satisfies_lower_phase_level(setup):
    setup[1].return_value = box(elite=2, level=1)
    assert call(setup, elite=1, level=80)['status'] == 'already_at_threshold'
    assert not setup[2].called


def test_elite_only_then_readback_not_native_completion(setup):
    app, fresh, submit, _ = setup
    fresh.side_effect = [box(elite=1, level=80), box(elite=2, level=1)]
    result = call(setup, level=1)
    assert result['status'] == 'threshold_verified'
    args = submit.call_args.args
    assert args[1:4] == ('OperProgress', {'plans': [{'name': '目标', 'role': 'Warrior', 'elite': 2}]}, 'operator_promotion')
    assert result['before']['operator']['elite'] == 1
    assert result['after']['operator']['elite'] == 2
    assert result['resource_costs'] is None and not result['resource_costs_verified']


def test_elite_success_does_not_claim_post_promotion_level(setup):
    setup[1].side_effect = [box(elite=1, level=80), box(elite=2, level=1)]
    result = call(setup, level=60)
    assert result['status'] == 'level_adapter_unverified'
    assert result['after']['operator']['level'] == 1
    assert setup[2].call_count == 1


def test_exact_level_does_not_call_native_max_branch(setup):
    setup[1].return_value = box(elite=2, level=30)
    result = call(setup)
    assert result['status'] == 'level_adapter_unverified'
    assert not setup[2].called


@pytest.mark.parametrize('observed,status', [(60, 'threshold_verified'),
                                          (59, 'exact_level_effect_unverified'),
                                          (90, 'exact_level_effect_unverified')])
def test_exact_level_requires_exact_fresh_effect(setup, monkeypatch, observed, status):
    setup[1].side_effect = [box(level=30), box(level=observed)]
    monkeypatch.setattr(m, '_exact_level', Mock(return_value={
        'status': 'native_completed_effect_pending', 'submitted': True}))
    result = call(setup)
    assert result['status'] == status
    assert result['after']['operator']['level'] == observed
    assert not setup[2].called


def test_exact_level_crash_does_not_resubmit(setup, monkeypatch):
    setup[1].return_value = box(level=30)
    adapter = Mock(side_effect=RuntimeError('possible spend'))
    monkeypatch.setattr(m, '_exact_level', adapter)
    assert call(setup)['status'] == 'submitted_needs_readback'
    assert call(setup)['status'] == 'prior_submission_needs_readback'
    assert adapter.call_count == 1


def test_pending_exact_level_overshoot_is_not_verified(setup,monkeypatch):
    setup[1].return_value=box(level=30)
    adapter=Mock(side_effect=RuntimeError('possible spend'))
    monkeypatch.setattr(m,'_exact_level',adapter)
    call(setup)
    setup[1].return_value=box(level=90)
    assert call(setup)['status']=='exact_level_effect_unverified'
    assert adapter.call_count==1


def test_deadline_during_reconciliation_preserves_pending_spend(setup):
    setup[1].return_value=box(elite=1,level=80)
    setup[2].side_effect=RuntimeError('possible promotion spend')
    first=call(setup)
    result=m.ensure_threshold(setup[0],'目标','Warrior',2,60,setup[3],
                              expected_account=ACCOUNT,remaining=lambda:0)
    assert result['submissions']==first['submissions']
    assert result['before']==first['before']
    assert setup[2].call_count==1


@pytest.mark.parametrize('changes', [
    {'account': {'client': ACCOUNT['client'], 'uid': '999999999'}},
    {'identity_evidence': []}, {'own_opers': []}, {'evidence': None},
    {'own_opers': [dict(id='char_test', name='目标', elite=2, level=60, own=False)]},
    {'own_opers': [dict(id='char_wrong', name='目标', elite=2, level=60, own=True)]},
    {'own_opers': [dict(id='char_test', name='目标', elite=True, level=60, own=True)]},
])
def test_identity_and_ownership_fail_closed(setup, changes):
    setup[1].return_value = box(**changes)
    assert call(setup)['status'] == 'threshold_evidence_unverified'
    assert not setup[2].called


def test_missing_expected_account_no_navigation_no_spend(setup):
    assert call(setup, expected=None)['status'] == 'expected_account_required'
    assert not setup[1].called and not setup[2].called


def level_frame(selected=50, cap=90, secondary=None):
    return dict(screenshot='level.png',size=[1920,1080],items=[
        (str(selected+1),1373,249),('MAX',1696,270),(str(cap),1787,270),
        ('LV',1382,404),(str(selected),1390,504),('TARGET',1618,479),
        (str(selected-1),1390,760),('目标等级',634,631),
        ('LV '+str(selected if secondary is None else secondary),1040,631),
        ('滑动等级',1379,895),('提升等级',1797,905),
        ('152',182,936),('3007',383,935),('3050',592,935),('2108',799,935),('267.4万',1000,934)])


def promotion_frame(chips='2/3',name='目标'):
    return dict(screenshot='promotion.png',size=[1920,1080],items=[
        ('1',231,632),('2',1188,628),('精英阶段',239,701),('精英阶段',1193,706),
        ('是否晋升'+name+'?',1484,865),('70/70',153,1009),('120000',357,1009),
        (chips,564,1008),('41/9',770,1009),('196/13',976,1009)])


def test_real_layout_promotion_short_read_not_lmd_inventory():
    before=dict(operator=dict(name='目标',elite=1,level=70))
    result=m.promotion_quote_from_rows(promotion_frame(),before,'Warrior',{'rarity':5})
    assert result['status']=='promotion_materials_short'
    assert result['lmd_required']==120000
    assert result['materials'][0]['owned']==2 and result['materials'][0]['required']==3
    assert 'owned' not in {k:v for k,v in result.items() if k=='lmd_required'}


@pytest.mark.parametrize('change',[{'chips':'3/3'},{'chips':'4/3'}])
def test_real_layout_promotion_positive_materials_only(change):
    before=dict(operator=dict(name='目标',elite=1,level=70))
    result=m.promotion_quote_from_rows(promotion_frame(**change),before,'Warrior',{'rarity':5})
    assert result['status']=='promotion_materials_ready'
    assert result['lmd_required']==120000
    assert 'lmd_owned' not in result


def test_promotion_wrong_name_and_missing_ratio_rejected():
    before=dict(operator=dict(name='目标',elite=1,level=70))
    assert m.promotion_quote_from_rows(promotion_frame(name='其他'),before,'Warrior',{'rarity':5}) is None
    frame=promotion_frame()
    frame['items']=[r for r in frame['items'] if r[0]!='196/13']
    assert m.promotion_quote_from_rows(frame,before,'Warrior',{'rarity':5}) is None


def test_short_materials_do_not_start_depot(tmp_path,monkeypatch):
    frame=promotion_frame()
    before=dict(operator=dict(name='目标',elite=1,level=70))
    scanner=Mock()
    monkeypatch.setattr(m,'_fresh_lmd',scanner)
    result=m._read_promotion_quote(SimpleNamespace(),dict(status='promotion_panel_observed',panel=frame),
                                   before,'Warrior',{'rarity':5})
    assert result['status']=='promotion_materials_short' and not scanner.called


def test_vertical_picker_double_reads_target():
    before=dict(operator=dict(level=50,elite=2))
    observed=m.level_panel_from_rows(level_frame(),before,90)
    assert observed['target']==50 and observed['adjacent']['51']==[1373,249]
    assert m.level_panel_from_rows(level_frame(50,secondary=51),before,90) is None
    overlaid=level_frame()
    overlaid['items'].append(('确定',1740,780))
    assert m.level_panel_from_rows(overlaid,before,90) is None


def test_preview_uses_visible_adjacent_number_without_confirm(tmp_path,monkeypatch):
    app=SimpleNamespace(_maa_task_queue_running=lambda:False,swipe=Mock(),wait=Mock(),tap=Mock())
    new=level_frame(51)
    new['screenshot']='after.png'
    monkeypatch.setattr(m,'_frame',Mock(return_value=new))
    before=dict(operator=dict(level=50,elite=2))
    original=dict(status='level_preview_stable',frame=level_frame(),
                  observed=m.level_panel_from_rows(level_frame(),before,90),stable_frames=['a','b'])
    changed=dict(status='level_preview_stable',frame=new,
                 observed=m.level_panel_from_rows(new,before,90),stable_frames=['c','d'])
    monkeypatch.setattr(m,'wait_level_stable',Mock(side_effect=[original,changed,changed]))
    result=m.select_level_preview(app,level_frame(),before,51,90,tmp_path)
    assert result['status']=='target_preview_verified' and result['target']==51
    assert app.tap.call_args.args==(1373,249)
    assert not app.swipe.called and not result['submitted']


def test_wheel_edit_buttons_are_not_a_payment_overlay():
    frame=level_frame()
    frame['items'].extend([('取消',1785,631),('确定',1785,735)])
    before=dict(operator=dict(level=50,elite=2))
    assert m.level_panel_from_rows(frame,before,90)['editing_mode'] is True
    frame['items'].append(('确定',1750,990))
    assert m.level_panel_from_rows(frame,before,90) is None


def test_no_movement_tap_then_bounded_moderate_swipe(tmp_path,monkeypatch):
    before=dict(operator=dict(level=50,elite=2))
    current=level_frame();new=level_frame(51);new['screenshot']='after.png'
    original=dict(status='level_preview_stable',frame=current,
                  observed=m.level_panel_from_rows(current,before,90),stable_frames=['a','b'])
    changed=dict(status='level_preview_stable',frame=new,
                 observed=m.level_panel_from_rows(new,before,90),stable_frames=['c','d'])
    monkeypatch.setattr(m,'wait_level_stable',Mock(side_effect=[original,original,original,changed,changed]))
    monkeypatch.setattr(m,'_frame',Mock(return_value=new))
    app=SimpleNamespace(_maa_task_queue_running=lambda:False,swipe=Mock(),wait=Mock(),tap=Mock())
    result=m.select_level_preview(app,current,before,51,90,tmp_path)
    assert result['status']=='target_preview_verified'
    assert app.tap.call_count==1 and app.swipe.call_count==1
    assert app.swipe.call_args.args==(1390,504,1390,674)
    assert app.swipe.call_args.kwargs=={'dur':350}


def test_waits_through_calculation_then_two_stable_targets(tmp_path,monkeypatch):
    before=dict(operator=dict(level=50,elite=2))
    busy=level_frame(54,secondary=50)
    busy['items'].append(('计算中..',1840,687))
    one=level_frame(54);one['screenshot']='stable_a.png'
    two=level_frame(54);two['screenshot']='stable_b.png'
    monkeypatch.setattr(m,'_frame',Mock(side_effect=[one,two]))
    app=SimpleNamespace(wait=Mock(),tap=Mock(),swipe=Mock())
    result=m.wait_level_stable(app,busy,before,90,tmp_path)
    assert result['status']=='level_preview_stable' and result['observed']['target']==54
    assert result['stable_frames']==['stable_a.png','stable_b.png']
    assert not app.tap.called and not app.swipe.called


@pytest.mark.parametrize('data,expected',[
    ('{"4001":2674000}',2674000),({'4001':2674000},2674000)])
def test_current_native_depot_lmd_format(data,expected):
    events=[dict(msg=20003,details=dict(taskchain='Depot',taskid=7,what='DepotInfo',
                                      details=dict(done=True,data=data)))]
    assert m._depot_lmd_from_callbacks(events,7)==expected
    with pytest.raises(ValueError):
        m._depot_lmd_from_callbacks(events,8)


def quoted_level_frame(target=60):
    frame=level_frame(target)
    frame['items'].extend([('取消',1785,631),('确定',1785,735),('+76000',689,731),
                          ('37',225,824),('1',441,824),('2',650,823),('1',856,823),
                          ('67160',1053,822)])
    return frame


def test_exact_quote_records_experience_and_currency_bound():
    before=dict(operator=dict(level=50,elite=2))
    quote=m.level_quote_from_frame(SimpleNamespace(),quoted_level_frame(),before,60,90)
    assert quote['lmd']==67160 and quote['exp']==76000
    assert [row['selected'] for row in quote['records']]==[37,1,2,1]
    assert quote['lmd_owned_lower_bound']==2673000
    assert m.level_quote_from_frame(SimpleNamespace(),quoted_level_frame(),before,61,90) is None


def test_exact_quote_rejects_record_exp_mismatch():
    before=dict(operator=dict(level=50,elite=2))
    frame=quoted_level_frame()
    frame['items']=[('+75000',x,y) if text=='+76000' else (text,x,y) for text,x,y in frame['items']]
    assert m.level_quote_from_frame(SimpleNamespace(),frame,before,60,90) is None


def test_scope_is_carried_from_business_goal_not_preview():
    before=dict(account=ACCOUNT,operator=dict(id='char_test',elite=1,level=55))
    scope=m.authorization_for_goal(ACCOUNT,'char_test','Warrior',2,1,
        purpose='paradox_prerequisite',source='approved named paradox --prepare')
    assert m._spend_allowed(scope,before,'Warrior',1,60,{'rarity':4})
    assert not m._spend_allowed(None,before,'Warrior',1,60,{'rarity':4})
    assert not m._spend_allowed(scope,before,'Warrior',2,60,{'rarity':4})


@pytest.mark.parametrize('authorized',[False,True])
def test_commit_needs_real_goal_scope_and_journals_before_input(setup,monkeypatch,authorized):
    app,fresh,submit,out=setup
    app.tap=Mock();app.wait=Mock()
    before=dict(account=ACCOUNT,operator=dict(id='char_test',name='目标',elite=2,level=50,own=True))
    frame=quoted_level_frame()
    stable=dict(status='level_preview_stable',frame=frame,stable_frames=['one.png','two.png'])
    monkeypatch.setattr(m,'_frame',Mock(side_effect=[frame,dict(screenshot='after.png',size=[1920,1080],items=[])]))
    monkeypatch.setattr(m,'wait_level_stable',Mock(return_value=stable))
    permission=m.authorization_for_goal(ACCOUNT,'char_test','Warrior',2,60,
        purpose='module_selected',source='approved selected module --prepare') if authorized else None
    result=m.commit_level_preview(app,'目标','Warrior',2,60,out,before=before,spend_authorization=permission)
    if authorized:
        assert result['status']=='level_submission_pending_confirmation_or_readback'
        assert app.tap.call_args.args==(1785,735)
        assert (out/'commit.json').exists()
        result=m.commit_level_preview(app,'目标','Warrior',2,60,out,before=before,spend_authorization=permission)
        assert result['status']=='prior_level_submission_needs_readback' and app.tap.call_count==1
    else:
        assert result['status']=='level_spend_not_authorized' and not app.tap.called
        assert not (out/'commit.json').exists()


def test_e1_55_to_60_is_prepared_before_one_phase_promotion(setup,monkeypatch):
    app,fresh,submit,out=setup
    native=Path(app._maa_install_root())/'resource/battle_data.json'
    native.write_text(json.dumps({'chars':{'char_test':{'name':'目标','profession':'WARRIOR','rarity':4}}}),encoding='utf-8')
    after_level=dict(account=ACCOUNT,operator=dict(id='char_test',name='目标',elite=1,level=60,own=True),
                     identity_evidence=['home.png'],evidence='level_after.json')
    fresh.side_effect=[box(elite=1,level=55),box(elite=2,level=1)]
    exact=Mock(return_value=dict(status='level_verified',submitted=True,after_snapshot=after_level))
    monkeypatch.setattr(m,'_exact_level',exact)
    result=call(setup,elite=2,level=1)
    assert result['status']=='threshold_verified'
    assert exact.call_args.args[3:5]==(1,60)
    assert submit.call_args.args[2]=={'plans':[{'name':'目标','role':'Warrior','elite':2}]}
    assert result['before']['operator']['level']==55 and result['after']['operator']['elite']==2


def test_pending_preparation_reconciles_without_second_level_spend(setup,monkeypatch):
    app,fresh,submit,out=setup
    native=Path(app._maa_install_root())/'resource/battle_data.json'
    native.write_text(json.dumps({'chars':{'char_test':{'name':'目标','profession':'WARRIOR','rarity':4}}}),encoding='utf-8')
    fresh.side_effect=[box(elite=1,level=55),box(elite=1,level=60),box(elite=2,level=1)]
    exact=Mock(return_value=dict(status='level_submission_pending_confirmation_or_readback',submitted=True))
    monkeypatch.setattr(m,'_exact_level',exact)
    assert call(setup,elite=2,level=1)['status']=='promotion_prerequisite_level_pending_confirmation_or_readback'
    assert call(setup,elite=2,level=1)['status']=='threshold_verified'
    assert exact.call_count==1 and submit.call_count==1


def test_native_completed_without_promotion_is_not_success(setup):
    setup[1].side_effect = [box(elite=1, level=80), box(elite=1, level=80)]
    assert call(setup)['status'] == 'promotion_effect_unverified'


def test_unknown_submission_no_repeat(setup):
    setup[1].return_value = box(elite=1, level=80)
    setup[2].side_effect = RuntimeError('transport lost after possible spend')
    assert call(setup)['status'] == 'submitted_needs_readback'
    result = call(setup)
    assert result['status'] == 'prior_submission_needs_readback'
    assert setup[2].call_count == 1


def test_pending_can_be_reconciled_without_resubmit(setup):
    setup[1].return_value = box(elite=1, level=80)
    setup[2].side_effect = RuntimeError('unknown')
    call(setup)
    setup[1].return_value = box(elite=2, level=60)
    assert call(setup)['status'] == 'threshold_verified'
    assert setup[2].call_count == 1


@pytest.mark.parametrize('elite,level', [(True, 60), (2, True), (-1, 1), (3, 1), (2, 91), (0, 51)])
def test_invalid_threshold_rejected_before_io(setup, elite, level):
    with pytest.raises(ValueError):
        call(setup, elite=elite, level=level)
    assert not setup[1].called and not setup[2].called


def test_active_queue_no_observation_or_spend(setup):
    setup[0]._maa_task_queue_running = lambda: True
    with pytest.raises(ValueError, match='queue owns'):
        call(setup)
    assert not setup[1].called and not setup[2].called


def test_output_identity_conflict_preserved(setup):
    setup[1].return_value = box()
    call(setup)
    original = (setup[3]/'receipt.json').read_bytes()
    with pytest.raises(ValueError, match='different target'):
        call(setup, level=90)
    assert (setup[3]/'receipt.json').read_bytes() == original


def test_panel_navigation_clicks_only_matched_entry(tmp_path, monkeypatch):
    app = SimpleNamespace(_maa_task_queue_running=lambda: False, tap=Mock(), wait=Mock())
    locator = Mock(return_value={'status': 'operator_page_located'})
    monkeypatch.setitem(sys.modules, 'operator_readonly_locator_v1', SimpleNamespace(run=locator))
    profile = dict(screenshot='profile.png', size=[1920,1080], items=[('目标', 250, 760)])
    panel = dict(screenshot='panel.png', size=[1920,1080], items=[])
    monkeypatch.setattr(m, '_frame', Mock(side_effect=[profile,panel]))
    matcher = Mock(side_effect=[(1800,220), (1700,250), (1750,760)])
    monkeypatch.setattr(m, '_template_point', matcher)
    monkeypatch.setattr(m, '_character', Mock(return_value=('char_test', {'rarity':6})))
    monkeypatch.setattr(m, 'level_panel_from_rows', Mock(return_value={'target':50}))
    before = dict(account=ACCOUNT, identity_evidence=['home.png'], operator=dict(name='目标',own=True,elite=2,level=50))
    result = m.capture_level_panel(app, '目标', 'Warrior', tmp_path/'panel', before=before)
    assert result['status'] == 'level_panel_observed'
    assert app.tap.call_args_list == [((1800,220),)]
    assert not result['max_clicked'] and not result['confirm_clicked']
    assert not result['submitted']


def test_panel_wrong_profile_name_no_click(tmp_path, monkeypatch):
    app = SimpleNamespace(_maa_task_queue_running=lambda: False, tap=Mock(), wait=Mock())
    monkeypatch.setitem(sys.modules, 'operator_readonly_locator_v1', SimpleNamespace(
        run=Mock(return_value={'status':'operator_page_located'})))
    monkeypatch.setattr(m, '_frame', Mock(return_value=dict(
        screenshot='wrong.png', size=[1920,1080], items=[('其他',250,760)])))
    before = dict(account=ACCOUNT, identity_evidence=['home.png'], operator=dict(name='目标',own=True))
    assert m.capture_level_panel(app,'目标','Warrior',tmp_path/'panel',before=before)['status'] == 'operator_profile_name_unverified'
    assert not app.tap.called


def test_panel_rejects_nonowned_before_navigation(tmp_path, monkeypatch):
    locator = Mock()
    monkeypatch.setitem(sys.modules,'operator_readonly_locator_v1',SimpleNamespace(run=locator))
    before = dict(account=ACCOUNT,identity_evidence=['home.png'],operator=dict(name='目标',own=False))
    with pytest.raises(ValueError, match='owned operator'):
        m.capture_level_panel(SimpleNamespace(),'目标','Warrior',tmp_path,before=before)
    assert not locator.called


@pytest.mark.parametrize('duplicate', [False, True])
def test_native_roi_template_match_and_ambiguity(tmp_path, duplicate):
    from PIL import Image, ImageDraw
    root = tmp_path/'native'
    template_dir = root/'resource/template/OperBox/OperFiles'
    template_dir.mkdir(parents=True)
    (root/'resource/tasks').mkdir()
    template = Image.new('L', (20, 20), 15)
    draw = ImageDraw.Draw(template)
    draw.rectangle((8, 1, 11, 18), fill=245)
    draw.rectangle((1, 8, 18, 11), fill=245)
    draw.point((2, 3), fill=100)
    template.save(template_dir/'plus.png')
    key = 'OperProgress@LevelUpPageEnter'
    (root/'resource/tasks/tasks.json').write_text(json.dumps({
        key: {'template': 'plus.png', 'roi': [1147, 109, 103, 70]}}), encoding='utf-8')
    screen = Image.new('L', (1280, 720), 15)
    screen.paste(template, (1150, 114))
    if duplicate:
        screen.paste(template, (1210, 150))
    path = tmp_path/'profile.png'
    screen.save(path)
    app = SimpleNamespace(_maa_install_root=lambda: str(root))
    point = m._template_point(app, dict(screenshot=str(path),size=[1280,720]), key)
    assert (point is None) if duplicate else (point == (1160, 124))


@pytest.mark.parametrize('case,expected', [
    ('ready','direct_promotion_quote_verified'),
    ('wrong_uid','promotion_quote_identity_or_scope_unverified'),
    ('expired','promotion_quote_expired'),
    ('short_material','promotion_quote_resources_insufficient_or_unverified'),
    ('forged_image','promotion_quote_evidence_unverified'),
    ('not_max','promotion_prerequisite_level_required'),
])
def test_real_promotion_gate_direct_inventory_only(tmp_path, case, expected):
    from datetime import datetime, timezone, timedelta
    import hashlib, os
    from PIL import Image
    picture = tmp_path/'promotion.png'
    Image.new('RGB',(1280,720),'gray').save(picture)
    proof = dict(account=ACCOUNT,operator_id='char_test',operator='目标',role='Warrior',
        from_elite=1,to_elite=2,owner_pid=os.getpid(),observed_at=datetime.now(timezone.utc).isoformat(),
        all_requirements_visible=True,direct_payment_only=True,verified_by='execution_owner',
        evidence=[dict(path=str(picture),sha256=hashlib.sha256(picture.read_bytes()).hexdigest())],
        resources=[dict(kind='lmd',id='4001',owned=1000000,required=180000),
                   dict(kind='material',id='chip_slot',owned=4,required=4)])
    snapshot = dict(account=ACCOUNT,operator=dict(id='char_test',name='目标',elite=1,level=80,own=True))
    if case=='wrong_uid': proof['account']={'client':ACCOUNT['client'],'uid':'999999999'}
    if case=='expired': proof['observed_at']=(datetime.now(timezone.utc)-timedelta(minutes=10)).isoformat()
    if case=='short_material': proof['resources'][1]['owned']=3
    if case=='forged_image': proof['evidence'][0]['sha256']='0'*64
    if case=='not_max': snapshot['operator']['level']=79
    path=tmp_path/'quote.json'
    path.write_text(json.dumps(proof),encoding='utf-8')
    result=m._promotion_gate(SimpleNamespace(),path,snapshot,'Warrior',{'rarity':6},tmp_path/'out')
    assert result['status']==expected


def test_automatic_promotion_quote_navigation_no_manual_packet(tmp_path, monkeypatch):
    snapshot=dict(account=ACCOUNT,operator=dict(id='char_test',name='目标',elite=1,level=80,own=True),
                  identity_evidence=['home.png'])
    navigate=Mock(return_value={'status':'promotion_panel_observed','panel':{'screenshot':'new.png'}})
    monkeypatch.setattr(m,'capture_promotion_panel',navigate)
    monkeypatch.setattr(m,'_read_promotion_quote',Mock(return_value=None))
    result=m._promotion_gate(SimpleNamespace(),None,snapshot,'Warrior',{'rarity':6},tmp_path/'out')
    assert result['status']=='promotion_quote_unverified'
    assert navigate.call_count==1


def test_promotion_only_one_phase_even_if_two_required(setup, monkeypatch):
    setup[1].side_effect=[box(elite=0,level=50),box(elite=1,level=1)]
    monkeypatch.setattr(m,'_promotion_gate',Mock(return_value={
        'status':'direct_promotion_quote_verified','to_elite':1}))
    result=call(setup,elite=2,level=60)
    assert result['status']=='promotion_step_verified_more_required'
    assert setup[2].call_args.args[2]=={'plans':[{'name':'目标','role':'Warrior','elite':1}]}


def test_shared_deadline_caps_native_and_all_scans(setup):
    setup[1].side_effect=[box(elite=1,level=80),box(elite=2,level=1)]
    result=m.ensure_threshold(setup[0],'目标','Warrior',2,1,setup[3],
                              expected_account=ACCOUNT,remaining=lambda:7.5,
                              spend_authorization=m.authorization_for_goal(ACCOUNT,'char_test','Warrior',2,1,
                              purpose='paradox_prerequisite',source='unit-test approved named goal'))
    assert result['status']=='threshold_verified'
    assert setup[2].call_args.kwargs['timeout']==7.5
    assert all(call.kwargs['timeout']==7.5 for call in setup[1].call_args_list)


def test_exhausted_deadline_no_scans_no_native(setup):
    result=m.ensure_threshold(setup[0],'目标','Warrior',2,60,setup[3],
                              expected_account=ACCOUNT,remaining=lambda:0)
    assert result['status']=='threshold_evidence_unverified'
    assert not setup[1].called and not setup[2].called
