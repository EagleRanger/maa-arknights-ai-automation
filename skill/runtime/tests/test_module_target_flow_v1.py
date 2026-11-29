"""Named-module offline tests: all game I/O is synthetic; no account data."""
import json
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock

import pytest
from PIL import Image

import module_target_flow_v1 as flow
import operator_module_queue_v1 as queue


GOAL = dict(name='示例干员', branch='ABC-X', module_title='示例模组')
ACCOUNT = dict(client='test.client', uid='12345678')


def _audit_card(code,title,mark):
    return [('基础数值',100,170),('特性',74,465),('基础数值变化',1610,755),
            ('分支特性更新',1610,801),(code,1360,714),(title,1640,660),(mark,1370,783)]


@pytest.mark.parametrize('start,omit_special',[(0,False),(2,False),(0,True)])
def test_public_catalogue_audit_sweeps_three_normal_and_one_mode_only_branch(tmp_path,monkeypatch,start,omit_special):
    from receiver_operations_v1 import binding
    from operator_roster_cursor_v1 import RosterCursor
    from receiver_box_v1 import __name__ as box_module
    from datetime import datetime,timedelta,timezone
    import module_inventory_v1 as inv
    import sys
    definitions=[('ABC','X','甲','STAGE 1'),('ABC','Y','乙','解锁'),('ABC','D','丙','MAX'),('ISW','A','特限证章','解锁')]
    equip={str(i):dict(type='ADVANCED',charId='1',typeName1=prefix,typeName2=kind,uniEquipName=title,
             uniEquipGetTime=1,charEquipOrder=i+1,isSpecialEquip=prefix=='ISW',
             unlockEvolvePhase='PHASE_2',unlockLevel=60) for i,(prefix,kind,title,mark) in enumerate(definitions)}
    pos=[start];pages=[_audit_card(prefix+'-'+kind,title,mark) for prefix,kind,title,mark in definitions]
    if omit_special:pages.pop()
    class Frames(dict):
        def __getitem__(self,key):return profile() if key=='profile' else pages[pos[0]]
    app,proof=setup(tmp_path,monkeypatch,Frames())
    app._RUN_MUTEX_HANDLE=1;app.PKG=ACCOUNT['client'];app.DEVICE='test'
    def swipe(x,y0,x1,y1,ms):
        pos[0]=min(len(pages)-1,max(0,pos[0]+(1 if y0>y1 else -1)))
    app.swipe=Mock(side_effect=swipe)
    box=dict(account=ACCOUNT,evidence=str(proof),identity_evidence=[str(proof)],
             own_opers=[dict(id='1',name=GOAL['name'],elite=2,level=90,own=True)])
    monkeypatch.setattr(sys.modules[box_module],'fresh_box',lambda *args,**kwargs:box)
    monkeypatch.setattr(inv,'load_table',lambda *args:({'equipDict':equip},{'commit':'fixture'}))
    monkeypatch.setattr(RosterCursor,'audit_pages',lambda self,rows,out:iter(rows))
    locate=Mock(return_value={'status':'operator_page_located'});monkeypatch.setattr(RosterCursor,'locate',locate)
    session=N(app=app,owns_control=lambda x:True,queue_idle=lambda:True,output=tmp_path/'run')
    ctx=N(owner=1,deadline=(datetime.now(timezone.utc)+timedelta(minutes=4)).isoformat())
    _,run=binding('module.audit')
    value=run(session,{},ctx,{},'module.audit')
    report=json.loads(Path(value.data['details']).read_text('utf8'));op=report['results'][0]
    assert [(b['branch'],b['verified_level']) for b in op['branches']]==[
        ('ABC-X',1),('ABC-Y',0),('ABC-D',3),('ISW-A',None if omit_special else 0)]
    assert op['branches'][-1]['special']
    assert value.status==('partial' if omit_special else 'succeeded')
    assert op['branch_survey']['missing']==(['ISW-A'] if omit_special else [])
    assert op['branch_survey']['stop']==('both_edges_seen' if omit_special else 'all_expected_verified')
    assert locate.call_count==1 and app.tap.call_args_list[0].args==(1800,865) and app.tap.call_count==1
    if start==0 and not omit_special:assert app.swipe.call_count==3
    if start>0:assert any(c.args[1]<c.args[3] for c in app.swipe.call_args_list)
    assert report['attempted']==[] and report['opened']==[]


def test_sweep_never_drags_on_confirmation_and_preserves_conflicting_results(tmp_path,monkeypatch):
    primary=dict(GOAL);sibling=dict(GOAL,branch='ISW-A',module_title='特限证章')
    cur=N(safe=lambda:True); app=N(wait=lambda _:None,swipe=Mock())
    def f(rows):return dict(items=rows,screenshot=str(tmp_path/'test.png'))
    change=f(_audit_card('ABCX','示例模组','STAGE 2'))
    modal=f(_audit_card('ISWA','特限证章','解锁')+[('是否解锁特限证章？',1660,880)])
    monkeypatch.setattr(flow,'_shot',lambda *a:modal)
    proofs,scan=flow._sweep_branch_cards(app,[primary,sibling],'Example',f(profile(1)),change,tmp_path,cur)
    assert proofs=={} and scan['conflicts']==['ABC-X'] and scan['stop']=='management_page_unverified'
    assert app.swipe.call_count==1  # only on the first real management frame


def profile(level=None, branch='ABCX'):
    result = [('示例干员', 200, 800), ('RANK 7', 1780, 550), ('管理十', 1800, 865)]
    if level:
        result += [('STAGE ' + str(level), 1790, 815), (branch, 1660, 870)]
    else:
        result += [('ORIGINAL', 1650, 825), ('STAGE -', 1800, 815)]
    return result


def branch(level=None, unlock=False, locked=False):
    rows = [('示例模组', 1540, 705), ('ABCX', 1317, 766)]
    if level:
        rows.append(('STAGE ' + str(level), 1790, 815))
    if unlock:
        rows.append(('解锁', 1394, 850))
    if locked:
        rows.append(('未解锁', 1650, 850))
    return rows


def quote(target=1, missions=True, enough=True, eligible=True):
    rows = [('是否解锁示例模组?' if target == 1 else '确认将示例模组升至' + str(target) + '级？', 1540, 882)]
    rows += [('60/60' if eligible else '1/60', 152, 1025),
             ('71/4' if enough else '1/4', 364, 1025), ('6/2', 566, 1024)]
    if target > 1:
        rows.append(('20/4', 772, 1024))
    rows.append(('80000', 976 if target > 1 else 772, 1025))
    if target == 1:
        rows += [('任务已完成' if missions else '0/1', 447, 249), ('任务已完成', 446, 528)]
    return rows


def setup(tmp_path, monkeypatch, frames):
    import operator_home_labels_v1 as home
    import operator_readonly_locator_v1 as locator
    import operator_optional_inspection_v1 as inspection
    (tmp_path / 'resource').mkdir()
    (tmp_path / 'resource/battle_data.json').write_text(json.dumps(dict(chars={'1': dict(
        name='示例干员', name_en='Example', profession='SNIPER')})), encoding='utf-8')
    proof = tmp_path / 'proof.png'
    Image.new('RGB', (1920, 1080), 'gray').save(proof)
    monkeypatch.setattr(home, 'observe_account', lambda _: (ACCOUNT, [str(proof)]))
    monkeypatch.setattr(locator, 'run', lambda *args: dict(status='operator_page_located'))
    monkeypatch.setattr(queue, 'evaluate', lambda app, f, judge, box: judge(f['items']))
    def frame(app, out, tag):
        return dict(screenshot=str(proof), items=frames[tag])
    monkeypatch.setattr(inspection, 'frame', frame)
    app = N(BASE=tmp_path, MAA_ROOT=tmp_path, goto_main_menu=Mock(return_value=True),
            _maa_task_queue_running=lambda: False, tap=Mock(), wait=lambda _: None)
    app.goto_main_menu._operator_domain_home=True  # This fixture already supplies a verified home stub.
    return app, proof


@pytest.mark.parametrize('level', [1, 2, 3])
def test_equipped_named_branch_reports_actual_level(tmp_path, monkeypatch, level):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(level)})
    r = flow.inspect_named(app, dict(GOAL, target_level=1), expected_account=ACCOUNT)
    assert r['status'] == 'already_at_target' and r['verified_level'] == level
    app.tap.assert_not_called()


def test_unequipped_does_not_mean_locked_or_zero(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(), 'branch': branch(2)})
    r = flow.inspect_named(app, GOAL)
    assert r['status'] == 'already_at_target' and r['verified_level'] == 2
    assert app.tap.call_count == 1  # manage only; no equip or unlock


def test_partial_profile_retries_missing_manage_on_same_frame(monkeypatch):
    rows=[r for r in profile() if not str(r[0]).startswith('管理')]
    recover=Mock(return_value=[*rows,('管理',1780,870),('+',1825,870)])
    monkeypatch.setattr(queue,'recover',recover)
    r=queue.read_profile(N(),dict(items=rows,screenshot='same-saved-frame.png'),GOAL,'Example')
    assert r['manage']==(1780,870) and r['level'] is None
    assert recover.call_count==1 and recover.call_args.kwargs['roi']==(1690,790,1910,940)


def test_manage_duplicate_reads_merge_only_one_control():
    assert queue.manage_point([('管理',1780,870),('管理+',1798,872)])==(1789,871)
    assert queue.manage_point([('管理',1740,820),('管理+',1850,905)]) is None


def test_duplicate_same_person_labels_are_identity_not_click_ambiguity():
    rows=[('Mon3tr',118,708),('Mon3tr',268,801),('RANK7',1790,550),
          ('STAGE3',1790,818),('XAHX',1660,870),('管理+',1800,870)]
    goal=dict(name='Mon3tr',branch='XAH-X',target_level=3)
    assert queue.profile(rows,goal,'Mon3tr')['level']==3
    assert queue.point(rows,['Mon3tr'],(0,670,650,865)) is None
    assert queue.profile([row for row in rows if row[0]!='RANK7'],goal,'Mon3tr') is None
    outside=[(s,900 if s=='Mon3tr' else x,y) for s,x,y in rows]
    assert queue.profile(outside,goal,'Mon3tr') is None
    wrong=dict(goal,name='Another operator')
    assert queue.profile(rows,wrong,'OtherAlias') is None


def test_threshold_profile_guard_already_accepts_duplicate_identity_labels():
    from operator_threshold_v1 import profile_level_from_rows
    rows=[('Mon3tr',118,708),('Mon3tr',268,801),('RANK7',1790,550),
          ('EXP',1510,200),('90',1394,211)]
    assert profile_level_from_rows(dict(size=(1920,1080),items=rows),'Mon3tr')==90


def test_actual_inspect_entry_recovers_completed_native_recognition_miss(tmp_path,monkeypatch):
    import operator_readonly_locator_v1 as locator
    app,_=setup(tmp_path,monkeypatch,{'after_native_miss':[], 'native_retry_identity':profile(1)})
    callback=tmp_path/'native_failed.json'
    callback.write_text(json.dumps([
        dict(msg=20003,details=dict(what='OperProgressDetail',taskchain='OperProgress',details=dict(
            name=GOAL['name'],role='Sniper',result='Failed',result_detail='RecognitionFailed'))),
        dict(msg=3,details=dict(taskchain='OperProgress'))]),encoding='utf-8')
    native=Mock(side_effect=[dict(status='locator_unverified',evidence=str(callback)),
                             dict(status='operator_page_located')])
    monkeypatch.setattr(locator,'run',native)
    r=flow.inspect_named(app,GOAL,expected_account=ACCOUNT)
    assert r['status']=='already_at_target' and r['verified_level']==1
    assert native.call_count==2 and native.call_args.args[1:3]==(GOAL['name'],'Sniper')
    app.tap.assert_not_called()


def split_title_rows():
    return [('角部“护理”',1624,718),('套组',1779,718),('AGEY',1391,780),('解锁',1394,850)]


def test_same_card_split_title_and_curly_quotes_are_joined_in_order():
    goal=dict(name='伊内丝',branch='AGE-Y',module_title='角部"护理"套组')
    found=queue.named_branch_anchor(split_title_rows(),goal)
    assert found['code']==(1391,780) and found['title_fragments']==['角部“护理”','套组']
    observed=flow._branch(split_title_rows(),goal)
    assert observed['anchor']==(1391,780) and observed['unlock']==(1394,850)


@pytest.mark.parametrize('change',['wrong_suffix','wrong_title','wrong_branch','different_row','other_card','far_apart'])
def test_split_title_never_crosses_another_card_or_wrong_neighbour(change):
    goal=dict(name='伊内丝',branch='AGE-Y',module_title='角部“护理”套组')
    rows=split_title_rows()
    if change=='wrong_suffix':rows[1]=('礼包',1779,718)
    elif change=='wrong_title':rows[0]=('角部“照护”',1624,718)
    elif change=='wrong_branch':rows[2]=('AGEX',1391,780)
    elif change=='different_row':rows[1]=('套组',1779,746)
    elif change=='other_card':rows[0]=('角部“护理”',1624,300);rows[1]=('套组',1779,300)
    else:rows[0]=('角部“护理”',1395,718);rows[1]=('套组',1800,718)
    assert queue.named_branch_anchor(rows,goal) is None
    assert flow._branch(rows,goal) is None


def two_advanced_cards(prefix='AMB',title='強弱法'):
    return [(title,1665,267),(prefix+'X',1391,329),('解锁',1394,399),
            ('另一分支模组',1548,704),(prefix+'Y',1317,766),('MAX',1319,836),
            ('基础数值变化',1547,758)]


def test_scrolled_upper_target_card_uses_its_own_title_code_and_unlock():
    goal=dict(name='示例干员',branch='AMB-X',module_title='强弱法')
    rows=two_advanced_cards()
    result=flow._branch(rows,goal)
    assert result['anchor']==(1391,329) and result['unlock']==(1394,399)
    assert result['level'] is None  # lower AMB-Y MAX is not the upper X level
    other=result['other_unlocked_branches']
    assert len(other)==1 and other[0]['branch']=='AMB-Y' and other[0]['verified_level']==3
    assert other[0]['level_indicator']=='MAX' and other[0]['card_code_anchor']==(1317,766)
    assert queue.module_navigation_page(rows)=='module_management'
    requirements=[(s.replace('示例模组','強弱法'),x,y) for s,x,y in quote()]
    assert queue.quote(requirements,goal,1)=='ready'


def test_lower_target_card_can_be_proven_full_without_equipping_it():
    goal=dict(name='示例干员',branch='AMB-Y',module_title='另一分支模组')
    result=flow._branch(two_advanced_cards(),goal)
    assert result['level']==3 and result['unlock'] is None
    assert result['other_unlocked_branches']==[]


def test_card_controls_and_explicit_levels_do_not_leak_between_rows():
    goal=dict(name='示例干员',branch='AMB-X',module_title='强弱法')
    rows=[row for row in two_advanced_cards() if row[0]!='解锁']
    rows.append(('解锁',1394,836))
    result=flow._branch(rows,goal)
    assert result['unlock'] is None and result['level'] is None
    assert not result['other_unlocked_branches']  # MAX + unlock on Y conflicts
    rows=[row for row in two_advanced_cards() if row[0]!='MAX']
    assert queue.other_unlocked_cards(rows,goal)==[]
    rows.append(('STAGE 3',1790,815))
    assert flow._branch(rows,goal)['level'] is None
    assert queue.other_unlocked_cards(rows,goal)[0]['verified_level']==3


def test_public_inspection_reports_sibling_full_branch_without_any_payment(tmp_path,monkeypatch):
    goal=dict(GOAL)
    app,_=setup(tmp_path,monkeypatch,{'profile':profile(),'branch':two_advanced_cards('ABC','示例模组'),
                                    'requirements':quote()})
    result=flow.inspect_named(app,goal,expected_account=ACCOUNT)
    assert result['status']=='ready' and result['verified_level']==0
    sibling=result['other_unlocked_branches'][0]
    assert sibling['branch']=='ABC-Y' and sibling['verified_level']==3 and sibling['evidence']
    assert (1394,399) in [c.args for c in app.tap.call_args_list]
    assert (1699,987) not in [c.args for c in app.tap.call_args_list]


@pytest.mark.parametrize('badge,expected', [('MAX',3),('STAGE 2',2),('未解锁',0),('解锁',None),('',None)])
def test_named_census_reads_equipped_and_visible_related_branch_without_unlock(tmp_path,monkeypatch,badge,expected):
    rows=[r for r in two_advanced_cards('ABC','示例模组') if r[0] not in {'MAX','解锁'}]
    rows += [('STAGE 1',1790,378)]
    if badge:
        rows += [(badge,1319,836)]
    app,_=setup(tmp_path,monkeypatch,{'profile':profile(1),'branch':rows})
    sibling=dict(GOAL,branch='ABC-Y',module_title='另一分支模组')
    result=flow.inspect_named(app,GOAL,expected_account=ACCOUNT,related_goals=[sibling])
    reads=result['related_branch_reads']
    assert result['status']=='already_at_target' and result['verified_level']==1
    if expected is None:assert not reads
    else:
        assert len(reads)==1 and reads[0]['verified_level']==expected
        assert reads[0]['account']==ACCOUNT and reads[0]['branch']=='ABC-Y'
    assert app.tap.call_args_list[0].args==(1800,865) and app.tap.call_count==1


def test_named_census_rejects_conflicting_related_profile_and_management_stage(tmp_path,monkeypatch):
    rows=two_advanced_cards('ABC','示例模组')
    app,_=setup(tmp_path,monkeypatch,{'profile':profile(1,'ABCY'),'branch':rows,'requirements':quote()})
    sibling=dict(GOAL,branch='ABC-Y',module_title='另一分支模组')
    result=flow.inspect_named(app,GOAL,expected_account=ACCOUNT,related_goals=[sibling])
    assert result['verified_level']==0
    assert result['related_branch_reads']==[]  # Y: profile 1 versus card MAX; inspect separately


def test_module_page_id_only_offers_the_callers_back_route():
    management=[('ORIGINAL',1391,330),('AGEY',1391,780),('基础数值变化',1600,780),('解锁',1394,850)]
    assert queue.module_navigation_page(management)=='module_management'
    assert queue.module_navigation_page([('预览STAGE 3效果',1698,160),*quote()])=='module_quote'
    assert queue.module_navigation_page(profile()) is None


def scope_app(tmp_path,page):
    home=[('UID12345678',100,642),('编队',1151,509),('干员',1494,510),('采购中心',1284,725),
          ('公开招募',1510,747),('基建',1479,875),('仓库',1766,892)]
    management=[('基础数值',113,165),('特性',75,465),('天赋',75,620),('ORIGINAL',1391,330),
                ('基础数值变化',1547,758)]
    quote=[('预览STAGE 3效果',1698,160),('任务已完成',447,250),('任务',400,529),
           ('是否解锁示例模组?',1544,882)]
    rows=[management if page=='management' else quote,home]
    index=[0];taps=[]
    def tap(*xy):
        assert xy==(80,60), 'Return must never hit module material confirmation'
        taps.append(xy);index[0]=1
    legacy=Mock(side_effect=AssertionError('known module page must use shared Back route'))
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,_RUN_SUMMARY={},POS_BACK=(80,60),
          _maa_task_queue_running=lambda:False,goto_main_menu=legacy,tap=tap,wait=lambda _:None,
          shot=lambda tag:str(index[0]),ocr=lambda path:rows[int(path)])
    return app,legacy,taps


@pytest.mark.parametrize('page',['management','quote'])
def test_direct_inspect_owns_shared_return_scope_without_a_higher_wrapper(tmp_path,monkeypatch,page):
    import operator_home_labels_v1 as home
    monkeypatch.setattr(home,'observe_account',lambda app:(None,[]))
    app,legacy,taps=scope_app(tmp_path,page)
    r=flow.inspect_named(app,GOAL)
    assert r['status']=='account_unverified' and taps==[(80,60)]
    assert app.goto_main_menu is legacy
    legacy.assert_not_called()


def test_develop_nested_inspect_and_finally_share_one_idempotent_scope(tmp_path,monkeypatch):
    import operator_home_labels_v1 as home
    import operator_training_return_v1 as navigation
    from contextlib import contextmanager
    monkeypatch.setattr(home,'observe_account',lambda app:(None,[]))
    app,legacy,taps=scope_app(tmp_path,'quote')
    original=navigation.operator_scope;entries=[]
    @contextmanager
    def counted(a):
        entries.append('enter')
        with original(a):
            yield
        entries.append('exit')
    monkeypatch.setattr(navigation,'operator_scope',counted)
    r=flow.develop_named(app,GOAL)
    assert r['home_verified'] is True and r['status']=='account_unverified'
    assert entries==['enter','exit'] and taps==[(80,60)]
    assert app.goto_main_menu is legacy


def test_preexisting_operator_scope_is_not_wrapped_again(tmp_path,monkeypatch):
    import operator_home_labels_v1 as home
    import operator_training_return_v1 as navigation
    monkeypatch.setattr(home,'observe_account',lambda app:(None,[]))
    app,legacy,taps=scope_app(tmp_path,'management')
    scope=navigation.operator_scope
    with scope(app):
        active=app.goto_main_menu
        monkeypatch.setattr(navigation,'operator_scope',Mock(side_effect=AssertionError('duplicate scope')))
        flow.inspect_named(app,GOAL)
        assert app.goto_main_menu is active
    assert app.goto_main_menu is legacy and taps==[(80,60)]


def test_business_wrappers_preserve_public_signatures_and_wrapped_functions():
    from inspect import signature
    for fn in (flow.inspect_named,flow.develop_named):
        assert fn.__wrapped__.__name__==fn.__name__
        assert signature(fn)==signature(fn.__wrapped__)
        assert signature(fn).parameters['expected_account'].kind.name=='KEYWORD_ONLY'


def ready_session(tmp_path,monkeypatch):
    import operator_optional_inspection_v1 as inspection
    import operator_readonly_locator_v1 as locator
    frames={'profile':profile(),'branch':branch(unlock=True),'requirements':quote(),
            'ready_handoff_recheck':quote()}
    app,proof=setup(tmp_path,monkeypatch,frames)
    app.PKG=ACCOUNT['client'];app.DEVICE='synthetic-device';app._RUN_MUTEX_HANDLE=44
    app._RUN_SUMMARY=dict(run_id='same-test-owner')
    native=Mock(return_value=dict(status='operator_page_located'))
    monkeypatch.setattr(locator,'run',native)
    def frame(a,out,tag):
        out=Path(out);out.mkdir(parents=True,exist_ok=True)
        source=out/(tag+'.png');Image.new('RGB',(1920,1080),'gray').save(source)
        return dict(items=frames[tag],screenshot=str(source))
    monkeypatch.setattr(inspection,'frame',frame)
    tap=app.tap
    def effect(*xy):
        if xy==(1699,987):
            queue_path=next((tmp_path/'runtime_state/accounts').glob('*/module_queue.json'))
            saved=json.loads(queue_path.read_text('utf-8'))
            assert saved[queue.key(GOAL)]['pending']['level']==1
            frames['profile']=profile(1)
    tap.side_effect=effect
    observed=flow.inspect_named(app,GOAL,expected_account=ACCOUNT)
    return app,tap,native,frames,observed


def test_ready_handoff_skips_redundant_navigation_but_keeps_pending_and_readback(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    assert observed['ready_handoff_available'] is True and native.call_count==1
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='level_verified' and result['verified_level']==1
    assert result['ready_handoff_used'] is True and native.call_count==2  # initial inspect + post-spend readback
    assert [c.args for c in tap.call_args_list].count((1699,987))==1
    assert app.tap is tap and getattr(app,flow._READY_ATTR) is None
    saved=json.loads(next((tmp_path/'runtime_state/accounts').glob('*/module_queue.json')).read_text('utf-8'))
    assert 'pending' not in saved[queue.key(GOAL)]


@pytest.mark.parametrize('change',['owner','expired','wrong_page','intervening_input'])
def test_stale_or_changed_ready_handoff_returns_to_full_verified_route(tmp_path,monkeypatch,change):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    if change=='owner':app._RUN_MUTEX_HANDLE=45
    elif change=='expired':
        created=getattr(app,flow._READY_ATTR)['created']
        monkeypatch.setattr(flow.time,'monotonic',lambda:created+121)
    elif change=='wrong_page':frames['ready_handoff_recheck']=profile()
    else:app.tap(80,60)
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='level_verified' and result['ready_handoff_used'] is False
    assert native.call_count==3  # original inspect + normal fresh inspect + readback
    assert [c.args for c in tap.call_args_list].count((1699,987))==1


def test_ready_handoff_changed_expected_account_never_spends(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    result=flow.develop_named(app,GOAL,expected_account=dict(ACCOUNT,uid='87654321'))
    assert result['status']=='account_unverified' and result['ready_handoff_used'] is False
    assert native.call_count==1
    assert (1699,987) not in [c.args for c in tap.call_args_list]


def test_ready_handoff_rechecks_resource_shortage_in_new_frame_without_spending(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    frames['ready_handoff_recheck']=quote(enough=False)
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='materials_short' and result['ready_handoff_used'] is True
    assert result['inspection']['material_shortages'][0]['missing']==3
    assert native.call_count==1 and (1699,987) not in [c.args for c in tap.call_args_list]


def test_unverified_workshop_quote_is_not_reported_as_a_request_to_buy_materials(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    frames['ready_handoff_recheck']=quote(enough=False)
    monkeypatch.setattr(flow,'_workshop_for_named_module',lambda *args:dict(
        status='blocked_before_crafting',reason='workshop_live_recipe_input_or_fee_conflict'))
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='blocked_before_crafting' and result['reason']=='workshop_live_recipe_input_or_fee_conflict'
    assert 'next_options' not in result and not result['spending_submitted']


def test_ready_handoff_cannot_bypass_an_unresolved_material_submission(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    from account_progress_v1 import AccountProgress
    store=AccountProgress(tmp_path/'runtime_state/accounts',ACCOUNT)
    store.folder.mkdir(parents=True)
    pending=dict(level=1,frame='original-unresolved.png')
    (store.folder/'module_queue.json').write_text(json.dumps({queue.key(GOAL):dict(pending=pending)}),encoding='utf-8')
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='prior_submission_needs_readback'
    assert (1699,987) not in [c.args for c in tap.call_args_list]
    assert json.loads((store.folder/'module_queue.json').read_text('utf-8'))[queue.key(GOAL)]['pending']==pending


def test_ready_handoff_is_not_a_disk_capability_and_hooks_are_not_overwritten(tmp_path,monkeypatch):
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    replacement=Mock()
    app.tap=replacement  # another control boundary replaced the captured input method
    assert flow._consume_ready_handoff(app,GOAL,tmp_path/'recheck',ACCOUNT) is None
    assert app.tap is replacement and getattr(app,flow._READY_ATTR) is None
    # A persisted result alone does not create a credential in a new host.
    other=N(BASE=tmp_path,PKG=app.PKG,DEVICE=app.DEVICE,_RUN_MUTEX_HANDLE=44)
    assert flow._consume_ready_handoff(other,GOAL,tmp_path/'other',ACCOUNT) is None


def authorization_rows():
    return [('CUSTOMIZE MODULE AUTHORIZED',1675,227),('示例模组',1580,281),('ABC X',1170,300),
            ('基础信息',1189,365),('EXAMPLE',490,805)]


def authorization_fixture(path,*,tick=True,center=(960,973)):
    from PIL import ImageDraw
    image=Image.new('RGB',(1920,1080),(150,150,150));draw=ImageDraw.Draw(image)
    x,y=center;draw.ellipse((x-42,y-42,x+42,y+42),fill=(15,15,15))
    if tick:draw.line([(x-20,y-2),(x-6,y+13),(x+20,y-16)],fill=(130,130,110),width=9)
    path.parent.mkdir(parents=True,exist_ok=True);image.save(path)
    return dict(items=authorization_rows(),screenshot=str(path))


def test_authorization_result_uses_target_and_graphical_central_check_not_payment(tmp_path):
    frame=authorization_fixture(tmp_path/'authorized.png')
    result=flow.authorization_result(frame,GOAL,'Example')
    assert result['point']==(960,973) and result['point']!=(1699,987)
    assert flow.authorization_result(frame,dict(GOAL,branch='ABC-Y'),'Example') is None
    assert flow.authorization_result(frame,dict(GOAL,module_title='另一模组'),'Example') is None
    assert flow.authorization_result(frame,GOAL,'Other operator') is None
    assert flow.authorization_result(frame,GOAL,'Other operator',catalogue_owner='错误人名') is None
    assert flow.authorization_result(frame,GOAL,'Other operator',catalogue_owner=GOAL['name'])['point']==(960,973)
    assert flow.authorization_result(frame,dict(GOAL,branch='ABC-Y'),'Other operator',catalogue_owner=GOAL['name']) is None
    assert flow.authorization_result(authorization_fixture(tmp_path/'empty.png',tick=False),GOAL,'Example') is None
    assert flow.authorization_result(authorization_fixture(tmp_path/'payment.png',center=(1699,987)),GOAL,'Example') is None


def authorized_session(tmp_path,monkeypatch):
    import operator_optional_inspection_v1 as inspection
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    ordinary=inspection.frame
    def capture(a,out,tag):
        if tag=='pending_result':return authorization_fixture(Path(out)/(tag+'.png'))
        return ordinary(a,out,tag)
    monkeypatch.setattr(inspection,'frame',capture)
    frames['after_authorization_0']=profile(1)
    return app,tap,native,frames,observed


def write_pending(tmp_path,observed,**extra):
    from account_progress_v1 import AccountProgress
    store=AccountProgress(tmp_path/'runtime_state/accounts',ACCOUNT)
    store.folder.mkdir(parents=True,exist_ok=True)
    pending=dict(level=1,frame=observed['evidence'])|extra
    (store.folder/'module_queue.json').write_text(json.dumps({queue.key(GOAL):dict(pending=pending)}),encoding='utf-8')
    return store,pending


@pytest.mark.parametrize('grade',[2,3])
def test_current_paid_upgrade_returns_from_named_card_only_and_rechecks_requested_stage(tmp_path,monkeypatch,grade):
    import operator_optional_inspection_v1 as inspection
    app,tap,native,frames,observed=ready_session(tmp_path,monkeypatch)
    app.POS_BACK=(80,60);frames['pending_result']=branch(level=grade)+[
        ('基础数值',100,170),('特性',70,465),('基础数值变化',1610,755),('分支特性更新',1600,810)]
    frames['after_upgrade_management']=profile(grade)
    store,_=write_pending(tmp_path,observed,level=grade,owner=list(flow._ready_owner(app)))
    res=flow.settle_pending_result(app,dict(GOAL,target_level=grade),expected_account=ACCOUNT,inspection=observed)
    assert res['status']=='level_verified' and res['verified_level']==grade
    assert tap.call_args.args==(80,60) and (1699,987) not in [c.args for c in tap.call_args_list]


def test_existing_paid_result_closes_once_verifies_stage_and_never_pays_again(tmp_path,monkeypatch):
    app,tap,native,frames,observed=authorized_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,observed)
    result=flow.settle_pending_result(app,GOAL,expected_account=ACCOUNT,inspection=observed)
    assert result['status']=='level_verified' and result['verified_level']==1
    assert result['payment_submitted'] is False and result['pending_preserved'] is False
    assert [c.args for c in tap.call_args_list].count((960,973))==1
    assert (1699,987) not in [c.args for c in tap.call_args_list]
    assert 'pending' not in json.loads((store.folder/'module_queue.json').read_text('utf-8'))[queue.key(GOAL)]
    again=flow.settle_pending_result(app,GOAL,expected_account=ACCOUNT,inspection=observed)
    assert again['status']=='pending_result_not_applicable'
    assert [c.args for c in tap.call_args_list].count((960,973))==1


def test_public_develop_fast_quote_payment_then_result_and_actual_stage_are_one_chain(tmp_path,monkeypatch):
    app,tap,native,frames,observed=authorized_session(tmp_path,monkeypatch)
    result=flow.develop_named(app,GOAL,expected_account=ACCOUNT)
    assert result['status']=='level_verified' and result['ready_handoff_used'] is True
    assert result['settlements'][-1]['acknowledged'] is True
    assert native.call_count==1  # initial person identification; final current-page readback is direct
    assert [c.args for c in tap.call_args_list].count((1699,987))==1
    assert [c.args for c in tap.call_args_list].count((960,973))==1


def test_acknowledgement_without_person_stage_readback_preserves_original_pending(tmp_path,monkeypatch):
    app,tap,native,frames,observed=authorized_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,observed)
    frames['after_authorization_0']=[]
    result=flow.settle_pending_result(app,GOAL,expected_account=ACCOUNT,inspection=observed)
    assert result['status']=='submitted_needs_readback' and result['acknowledged'] is True
    assert json.loads((store.folder/'module_queue.json').read_text('utf-8'))[queue.key(GOAL)]['pending']==pending
    assert (1699,987) not in [c.args for c in tap.call_args_list]


def test_authorized_result_can_back_once_from_known_management_before_stage_readback(tmp_path,monkeypatch):
    app,tap,native,frames,observed=authorized_session(tmp_path,monkeypatch)
    app.POS_BACK=(80,60)
    frames['after_authorization_0']=[('基础数值',113,165),('特性',75,465),('天赋',75,620),
                                     ('ORIGINAL',1391,330),('基础数值变化',1547,758)]
    frames['after_authorization_1']=profile(1)
    write_pending(tmp_path,observed)
    result=flow.settle_pending_result(app,GOAL,expected_account=ACCOUNT,inspection=observed)
    assert result['status']=='level_verified'
    assert [c.args for c in tap.call_args_list][-2:]==[(960,973),(80,60)]
    assert (1699,987) not in [c.args for c in tap.call_args_list]


@pytest.mark.parametrize('change',['owner','source','level_two','wrong_target'])
def test_pending_result_unknown_owner_source_or_variant_does_not_click(tmp_path,monkeypatch,change):
    import operator_optional_inspection_v1 as inspection
    app,tap,native,frames,observed=authorized_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,observed,owner=list(flow._ready_owner(app)))
    if change=='owner':app._RUN_MUTEX_HANDLE=999
    elif change=='source':observed=dict(observed,account=dict(ACCOUNT,uid='87654321'))
    elif change=='level_two':
        data=json.loads((store.folder/'module_queue.json').read_text('utf-8'))
        data[queue.key(GOAL)]['pending']['level']=2
        (store.folder/'module_queue.json').write_text(json.dumps(data),encoding='utf-8')
    else:
        def wrong(a,out,tag):
            f=authorization_fixture(Path(out)/(tag+'.png'))
            f['items']=[('另一模组' if s=='示例模组' else s,x,y) for s,x,y in f['items']]
            return f
        monkeypatch.setattr(inspection,'frame',wrong)
    result=flow.settle_pending_result(app,GOAL,expected_account=ACCOUNT,inspection=observed)
    assert result['status']!='level_verified' and result['acknowledged'] is False
    assert (960,973) not in [c.args for c in tap.call_args_list]
    assert (1699,987) not in [c.args for c in tap.call_args_list]


def test_fresh_public_inspect_settles_only_reached_same_branch_pending_and_records_fact(tmp_path,monkeypatch):
    from account_progress_v1 import AccountProgress
    app,tap,native,frames,original=ready_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,original)
    queue_path=store.folder/'module_queue.json'
    state=json.loads(queue_path.read_text('utf-8'))
    other=dict(pending=dict(level=3,frame='unrelated-original.png'),local_note='preserve')
    state['另一干员:ZZZX']=other
    queue_path.write_text(json.dumps(state),encoding='utf-8')
    frames['profile']=profile(1)
    before=tap.call_count
    readback=flow.inspect_named(app,GOAL,expected_account=ACCOUNT)
    assert readback['status']=='already_at_target' and readback['verified_level']==1
    assert readback['reconciliation']['status']=='pending_settled_from_verified_inspection'
    state=json.loads(queue_path.read_text('utf-8'))
    assert 'pending' not in state[queue.key(GOAL)] and state['另一干员:ZZZX']==other
    assert state[queue.key(GOAL)]['last_settlement']['pending']==pending
    assert queue.known(store,GOAL)==1
    assert readback['verified_inspection']['files'][0]['sha256']
    assert tap.call_count==before  # settlement itself adds no game input
    homes=app.goto_main_menu.call_count
    again=flow.settle_from_verified_inspection(app,GOAL,readback,ACCOUNT)
    assert again['status']=='already_reconciled' and app.goto_main_menu.call_count==homes
    assert tap.call_count==before


def test_fresh_lower_level_fact_does_not_clear_a_higher_level_pending(tmp_path,monkeypatch):
    app,tap,native,frames,original=ready_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,original)
    path=store.folder/'module_queue.json';state=json.loads(path.read_text('utf-8'))
    state[queue.key(GOAL)]['pending']['level']=2
    path.write_text(json.dumps(state),encoding='utf-8')
    frames['profile']=profile(1)
    readback=flow.inspect_named(app,GOAL,expected_account=ACCOUNT)
    assert readback['reconciliation']['status']=='verified_level_recorded_pending_preserved'
    assert readback['reconciliation']['reason']=='pending_target_not_reached'
    assert json.loads(path.read_text('utf-8'))[queue.key(GOAL)]['pending']['level']==2
    assert queue.known(store,GOAL)==1


def test_upgrade_quote_keeps_distinct_profile_level_proof_for_pending_reconciliation(tmp_path,monkeypatch):
    app,tap,native,frames,original=ready_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,original)
    frames.update(profile=profile(1),branch=branch(1),requirements=quote(target=2))
    readback=flow.inspect_named(app,dict(GOAL,target_level=3),expected_account=ACCOUNT)
    assert readback['status']=='ready' and readback['verified_level']==1 and readback['next_level']==2
    assert readback['verified_level_evidence'].endswith(('profile.png','branch.png'))
    assert readback['verified_level_evidence']!=readback['evidence']
    assert readback['evidence'].endswith('requirements.png')
    assert readback['reconciliation']['pending_changed'] is True
    assert 'pending' not in json.loads((store.folder/'module_queue.json').read_text('utf-8'))[queue.key(GOAL)]


@pytest.mark.parametrize('change',['disk_only','owner','account','branch','fingerprint','expired'])
def test_offline_reconciliation_requires_same_live_witness_and_unchanged_files(tmp_path,monkeypatch,change):
    app,tap,native,frames,original=ready_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,original)
    path=store.folder/'module_queue.json'
    level_file=tmp_path/'new-level.png';Image.new('RGB',(1920,1080),'gray').save(level_file)
    readback=dict(operator=GOAL['name'],branch=GOAL['branch'],account=ACCOUNT,verified_level=1,
                  identity_evidence=original['identity_evidence'],output=str(tmp_path/'new-readback'))
    assert flow._attest_verified_inspection(app,GOAL,readback,dict(screenshot=str(level_file)),'identified_profile_stage')
    goal=GOAL;expected=ACCOUNT
    if change=='disk_only':setattr(app,flow._LEVEL_ATTR,{})
    elif change=='owner':app._RUN_MUTEX_HANDLE=999
    elif change=='account':expected=dict(ACCOUNT,uid='87654321')
    elif change=='branch':goal=dict(GOAL,branch='ABC-Y')
    elif change=='fingerprint':level_file.write_bytes(b'changed')
    else:
        created=readback['verified_inspection']['created']
        monkeypatch.setattr(flow.time,'monotonic',lambda:created+121)
    before=tap.call_count;homes=app.goto_main_menu.call_count
    result=flow.settle_from_verified_inspection(app,goal,readback,expected)
    assert result['pending_changed'] is False
    assert json.loads(path.read_text('utf-8'))[queue.key(GOAL)]['pending']==pending
    assert tap.call_count==before and app.goto_main_menu.call_count==homes


def test_readback_before_pending_time_never_clears_the_newer_submission(tmp_path,monkeypatch):
    app,tap,native,frames,original=ready_session(tmp_path,monkeypatch)
    store,pending=write_pending(tmp_path,original,submitted_at_ns=flow.time.time_ns()+10**9)
    frames['profile']=profile(1)
    readback=flow.inspect_named(app,GOAL,expected_account=ACCOUNT)
    assert readback['reconciliation']['reason']=='readback_not_after_pending'
    assert json.loads((store.folder/'module_queue.json').read_text('utf-8'))[queue.key(GOAL)]['pending']==pending


def test_original_without_named_level_is_unknown_not_locked(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(), 'branch': branch()})
    r = flow.inspect_named(app, GOAL)
    assert r['status'] == 'branch_level_unverified' and r['verified_level'] is None
    assert r['state'] == 'unknown'


def test_actual_locked_card_stays_locked_without_spend(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(), 'branch': branch(locked=True)})
    r = flow.inspect_named(app, GOAL)
    assert r['status'] == 'locked' and r['verified_level'] == 0
    assert (1699, 987) not in [c.args for c in app.tap.call_args_list]


@pytest.mark.parametrize('missions,enough,eligible,state', [
    (True, True, True, 'ready'), (False, True, True, 'missions_pending'),
    (True, False, True, 'materials_short'), (False, False, True, 'missions_and_materials_short'),
    (True, True, False, 'locked')])
def test_exact_unlock_quote_distinguishes_requirements(tmp_path, monkeypatch, missions, enough, eligible, state):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(), 'branch': branch(unlock=True),
                                        'requirements': quote(missions=missions, enough=enough, eligible=eligible)})
    r = flow.inspect_named(app, GOAL)
    assert r['status'] == state and r['verified_level'] == 0 and r['next_level'] == 1
    assert r['spending_submitted'] is False
    assert (1699, 987) not in [c.args for c in app.tap.call_args_list]


def test_quantified_gaps_keep_level_and_materials_separate():
    r=flow._requirements(quote(enough=False,eligible=False),GOAL,1)
    assert r['prerequisite']==dict(have=1,need=60,missing=59,sufficient=False,
                                  kind='operator_level',label='干员等级')
    assert r['materials'][0]['have']==1 and r['materials'][0]['need']==4
    assert r['materials'][0]['missing']==3 and len(r['material_shortages'])==1
    assert r['materials'][1]['missing']==0
    assert r['currency']['have'] is None and r['currency']['missing'] is None
    assert r['currency']['need']==80000 and r['currency']['item_name'] is None
    assert '干员等级 1/60（缺59）' in r['requirements_summary']
    assert '材料槽1 1/4（缺3）' in r['requirements_summary']
    only_level=flow._requirements(quote(eligible=False),GOAL,1)
    assert only_level['state']=='locked' and only_level['materials_sufficient'] is True
    assert not only_level['material_shortages']


def test_upgrade_first_slot_is_trust_not_material():
    rows=[('80/100' if s=='60/60' else s,x,y) for s,x,y in quote(target=2,enough=False)]
    r=flow._requirements(rows,dict(GOAL,target_level=2),2)
    assert r['prerequisite']['kind']=='trust' and r['prerequisite']['missing']==20
    assert len(r['materials'])==3 and r['material_shortages'][0]['missing']==3


def test_zero_or_ambiguous_quote_amounts_are_not_reported_ready():
    zero=[('71/0' if s=='71/4' else s,x,y) for s,x,y in quote()]
    assert flow._requirements(zero,GOAL,1) is None
    overlap=[(s,152 if s=='71/4' else x,y) for s,x,y in quote()]
    assert flow._requirements(overlap,GOAL,1) is None


def local_item_data(app,tmp_path,target=1,duplicate=False):
    app.PKG='test.client'
    folder=tmp_path/'recipient_resources/gamedata'/app.PKG
    folder.mkdir(parents=True)
    costs=[dict(id='mod',count=4,type='MATERIAL'),dict(id='rare',count=2,type='MATERIAL')]
    if duplicate:costs.append(dict(id='other',count=4,type='MATERIAL'))
    costs.append(dict(id='coin',count=80000,type='GOLD'))
    equip=dict(equipDict={'module':dict(charId='1',typeName1='ABC',typeName2='X',uniEquipName='示例模组',
                                     itemCost={str(target):costs})})
    (folder/'uniequip_table.json').write_text(json.dumps(equip),encoding='utf-8')
    (folder/'item_table.json').write_text(json.dumps(dict(items={
        'mod':dict(name='已映射模组数据块'),'rare':dict(name='已映射材料'),
        'other':dict(name='另一个材料'),'coin':dict(name='龙门币')})),encoding='utf-8')


def test_inspect_returns_names_only_when_exact_item_mapping_is_unique(tmp_path,monkeypatch):
    app,_=setup(tmp_path,monkeypatch,{'profile':profile(),'branch':branch(unlock=True),
                                    'requirements':quote(enough=False)})
    local_item_data(app,tmp_path)
    r=flow.inspect_named(app,GOAL)
    assert r['material_shortages'][0]['item_name']=='已映射模组数据块'
    assert r['material_shortages'][0]['missing']==3
    assert r['currency']['label']=='龙门币' and r['currency']['have'] is None


def test_duplicate_item_quantities_do_not_guess_slot_names(tmp_path,monkeypatch):
    app,_=setup(tmp_path,monkeypatch,{})
    local_item_data(app,tmp_path,target=2,duplicate=True)
    r=flow._label_requirement_items(app,GOAL,2,flow._requirements(quote(target=2),GOAL,2))
    assert r['materials'][0]['item_id'] is None and r['materials'][2]['item_name'] is None
    assert r['materials'][1]['item_name']=='已映射材料'


def test_wrong_branch_or_title_cannot_be_interpreted_as_zero(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {'profile': profile(3, 'ZZZX'),
        'branch': [('另一个模组', 1540, 705), ('ABCX', 1317, 766), ('解锁', 1394, 850)]})
    r = flow.inspect_named(app, GOAL)
    assert r['status'] == 'named_branch_needs_review' and r['verified_level'] is None


def test_account_mismatch_stops_before_locator(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {})
    r = flow.inspect_named(app, GOAL, expected_account=dict(ACCOUNT, uid='87654321'))
    assert r['status'] == 'account_unverified'
    app.tap.assert_not_called()


def test_invalid_expected_account_and_reused_output_do_not_touch_device(tmp_path, monkeypatch):
    app, _ = setup(tmp_path, monkeypatch, {})
    r = flow.inspect_named(app, GOAL, expected_account='not-an-account')
    assert r['status'] == 'account_unverified'
    app.goto_main_menu.assert_not_called()
    out = tmp_path / 'existing'
    out.mkdir()
    receipt = out / 'result.json'
    receipt.write_text('{"pending":"original"}', encoding='utf-8')
    with pytest.raises(ValueError, match='preserved'):
        flow.inspect_named(app, GOAL, out)
    assert receipt.read_text('utf-8') == '{"pending":"original"}'
    app.goto_main_menu.assert_not_called()


def observed(level, proof, target=3, status='ready', **facts):
    return dict(status='already_at_target' if level >= target else status,
                operator=GOAL['name'], branch=GOAL['branch'],
                state='unlocked' if level >= target else status, verified_level=level,
                next_level=level + 1, account=ACCOUNT, identity_evidence=[str(proof)],
                evidence=str(proof), missions_complete=level > 0, **facts)


def mock_observations(monkeypatch, values):
    fn = Mock(side_effect=values)
    monkeypatch.setattr(flow, 'inspect_named', fn)
    return fn


def test_target_three_continues_only_after_each_readback(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    inspect = mock_observations(monkeypatch, [observed(i, proof) for i in range(4)])
    r = flow.develop_named(app, dict(GOAL, target_level=3), expected_account=ACCOUNT)
    assert r['status'] == 'level_verified' and r['verified_level'] == 3
    assert [c.args for c in app.tap.call_args_list] == [(1699, 987)] * 3
    assert inspect.call_count == 4
    state = json.loads(next((tmp_path / 'runtime_state/accounts').glob('*/module_queue.json')).read_text('utf-8'))
    assert 'pending' not in state[queue.key(GOAL)]
    assert inspect.call_args.kwargs['expected_account'] == ACCOUNT


def test_default_target_is_one_and_does_not_upgrade_further(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    inspect = mock_observations(monkeypatch, [observed(0, proof, 1), observed(1, proof, 1)])
    r = flow.develop_named(app, GOAL)
    assert r['verified_level'] == 1 and inspect.call_count == 2 and app.tap.call_count == 1


def test_unconfirmed_submission_stops_and_preserves_pending(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    inspect = mock_observations(monkeypatch, [observed(0, proof), observed(0, proof)])
    r = flow.develop_named(app, dict(GOAL, target_level=3))
    assert r['status'] == 'prior_submission_needs_readback' and app.tap.call_count == 1
    path = next((tmp_path / 'runtime_state/accounts').glob('*/module_queue.json'))
    state = json.loads(path.read_text('utf-8'))
    assert state[queue.key(GOAL)]['pending']['level'] == 1
    inspect.side_effect = [observed(0, proof)]
    flow.develop_named(app, dict(GOAL, target_level=3))
    assert app.tap.call_count == 1


def test_other_people_pending_and_jobs_are_preserved(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    from account_progress_v1 import AccountProgress
    store = AccountProgress(tmp_path / 'runtime_state/accounts', ACCOUNT)
    store.folder.mkdir(parents=True)
    other = dict(pending=dict(level=2), pending_mission=dict(job='original.json'), arbitrary=[1, 2])
    (store.folder / 'module_queue.json').write_text(json.dumps({'另一干员:ZZZX': other}), encoding='utf-8')
    mock_observations(monkeypatch, [observed(1, proof, 1)])
    flow.develop_named(app, GOAL)
    assert json.loads((store.folder / 'module_queue.json').read_text('utf-8'))['另一干员:ZZZX'] == other


def test_missing_mission_is_opt_in_and_unadapted_target_is_honest(tmp_path, monkeypatch):
    import module_mission_recipe_v1 as recipes
    monkeypatch.setattr(recipes, 'discover', lambda *a, **kw:dict(status='mission_matching_job_unavailable'))
    app, proof = setup(tmp_path, monkeypatch, {})
    mock_observations(monkeypatch, [observed(0, proof, status='missions_pending')])
    r = flow.develop_named(app, GOAL)
    assert r['status'] == 'missions_pending' and not r['mission_results']
    mock_observations(monkeypatch, [observed(0, proof, status='missions_pending')])
    r = flow.develop_named(app, GOAL, include_missions=True)
    assert r['status'] == 'mission_matching_job_unavailable'
    app.tap.assert_not_called()


def test_mission_effect_pending_is_never_resubmitted(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    mock_observations(monkeypatch, [observed(0, proof, status='missions_pending')])
    mission = Mock(return_value=dict(status='battle_finished_progress_pending'))
    monkeypatch.setattr(flow, '_mission', mission)
    r = flow.develop_named(app, GOAL, include_missions=True, mission_job='copilot_jobs/original.json')
    assert r['status'] == 'battle_finished_progress_pending'
    mock_observations(monkeypatch, [observed(0, proof, status='missions_pending')])
    r = flow.develop_named(app, GOAL, include_missions=True, mission_job='copilot_jobs/new.json')
    assert r['status'] == 'prior_mission_needs_readback' and mission.call_count == 1
    assert r['pending_mission']['job'] == 'copilot_jobs/original.json'


def test_missions_rechecked_before_unlock_and_no_generic_copilot(tmp_path, monkeypatch):
    app, proof = setup(tmp_path, monkeypatch, {})
    mock_observations(monkeypatch, [observed(0, proof, 1, status='missions_pending'),
                                  observed(0, proof, 1), observed(1, proof, 1)])
    monkeypatch.setattr(flow, '_mission', Mock(return_value=dict(status='missions_verified_complete')))
    r = flow.develop_named(app, GOAL, include_missions=True)
    assert r['status'] == 'level_verified' and app.tap.call_count == 1


def test_only_route_never_reads_or_rewrites_wide_plan(tmp_path, monkeypatch):
    app = N(BASE=tmp_path)
    monkeypatch.setattr(queue, 'plan', Mock(side_effect=AssertionError('single request must not read plan')))
    develop = Mock(return_value=dict(status='already_at_target'))
    monkeypatch.setattr(queue, 'develop_named', develop)
    queue.service(app, only=GOAL, expected_account=ACCOUNT)
    assert develop.call_args.kwargs['include_missions'] is False
    assert develop.call_args.kwargs['expected_account'] == ACCOUNT


def test_single_module_strips_control_fields_and_requires_final_target_home(monkeypatch):
    develop = Mock(return_value=dict(status='level_verified', verified_level=3, home_verified=True, output='proof'))
    monkeypatch.setattr(queue, 'develop_named', develop)
    request = dict(GOAL, target_level=3, include_missions=True, mission_job='copilot_jobs/exact.json')
    session = N(app=N())
    r = queue.one_module(session, request, None, {}, 'module.one')
    assert r.status == 'succeeded'
    assert develop.call_args.args[1] == dict(GOAL, target_level=3)
    assert develop.call_args.kwargs == dict(include_missions=True, mission_job='copilot_jobs/exact.json')
    assert request['include_missions'] is True  # caller input untouched
    develop.return_value = dict(status='level_verified', verified_level=3, home_verified=False)
    assert queue.one_module(session, request, None, {}, 'module.one').status == 'partial'
    develop.return_value = dict(status='level_verified', verified_level=2, home_verified=True)
    assert queue.one_module(session, request, None, {}, 'module.one').status == 'partial'


def test_exact_winter_mission_reuses_existing_runner_with_same_job(tmp_path, monkeypatch):
    import operator_module_missions_v2 as missions
    root = tmp_path
    (root / 'runtime_state').mkdir()
    (root / 'copilot_jobs').mkdir()
    (root / 'resource').mkdir()
    plan = dict(enabled=True, account=ACCOUNT, operator='怒潮凛冬', character_id='char_1051_headb2',
                module='HAM-X', actions=['inspect', 'mission_battle'], mission_job='copilot_jobs/exact.json')
    (root / 'runtime_state/operator_module_plan.json').write_text(json.dumps(plan), encoding='utf-8')
    data = dict(stage_name='main_16-05', actions=[dict(type='Deploy', name='怒潮凛冬')],
                opers=[dict(name='怒潮凛冬')])
    (root / 'copilot_jobs/exact.json').write_text(json.dumps(data), encoding='utf-8')
    (root / 'resource/battle_data.json').write_text(json.dumps(dict(chars={'1':dict(name='怒潮凛冬', profession='WARRIOR')})), encoding='utf-8')
    runner = Mock(return_value=dict(status='missions_verified_complete'))
    monkeypatch.setattr(missions, 'run', runner)
    app = N(BASE=root, MAA_ROOT=root, goto_main_menu=lambda:True)
    goal = dict(name='怒潮凛冬', branch='HAM-X', module_title='迟到的勋章')
    intents = []
    r = flow._mission(app, goal, ACCOUNT, None, root / 'out', before_submit=intents.append)
    assert r['status'] == 'missions_verified_complete'
    assert Path(runner.call_args.args[1]) == (root / 'copilot_jobs/exact.json').resolve()
    assert intents[0]['job'] == str((root / 'copilot_jobs/exact.json').resolve())
    assert len(intents[0]['job_sha256']) == 64
    assert Path(intents[0]['job_snapshot']).read_bytes() == (root / 'copilot_jobs/exact.json').read_bytes()
    assert json.loads((root / 'runtime_state/operator_module_plan.json').read_text('utf-8')) == plan
    other = dict(ACCOUNT, uid='87654321')
    assert flow._mission(app, goal, other, None, root / 'out')['status'] == 'mission_account_mismatch'
    assert runner.call_count == 1


@pytest.mark.parametrize('goal', [dict(GOAL, target_level=0), dict(GOAL, target_level=4),
                                dict(GOAL, target_level=True), dict(GOAL, branch=''), dict(GOAL, name='')])
def test_invalid_targets_rejected_before_device(goal):
    with pytest.raises(ValueError):
        flow.inspect_named(N(), goal)
