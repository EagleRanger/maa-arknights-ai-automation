import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from PIL import Image,ImageDraw
import operator_roster_cursor_v1 as roster


def test_same_owner_walks_back_to_list_then_named_card_not_home(tmp_path,monkeypatch):
    who=dict(uid='12345678',client='test')
    app=NS(_RUN_MUTEX_HANDLE=13,PKG='test',DEVICE='device',_maa_task_queue_running=lambda:False,
           POS_BACK=(70,60),goto_main_menu=Mock(side_effect=AssertionError))
    cursor=roster.RosterCursor(app,who,['home1'],lambda:50)
    frames=iter(['module_requirements','module_management','profile','roster','wanted'])
    monkeypatch.setattr('module_target_flow_v1._shot',lambda *args:dict(items=[next(frames)]))
    tap=Mock();monkeypatch.setattr('module_target_flow_v1._tap',tap)
    monkeypatch.setattr(roster,'return_page',lambda items:items[0])
    monkeypatch.setattr(roster,'open_drawer',lambda items:None)
    monkeypatch.setattr(roster,'is_home',lambda items:False)
    monkeypatch.setattr(roster,'visible_name',lambda rows,name:(400,550) if rows==['roster'] else None)
    monkeypatch.setattr(roster,'cards',lambda f:{})
    monkeypatch.setattr('operator_module_queue_v1.read_profile',lambda a,f,g,s:dict(level=1) if f['items']==['wanted'] else None)
    result=cursor.locate(dict(name='甲'),'Sniper','A',tmp_path)
    assert result['status']=='operator_page_located'
    assert [v.args[1] for v in tap.call_args_list]==[app.POS_BACK]*3+[(350,450)]
    assert cursor.metrics['native_fallbacks']==0 and cursor.metrics['home_entries']==0
    app.goto_main_menu.assert_not_called()
    app.DEVICE='other';assert not cursor.safe()


def test_role_selection_keeps_drawer_open_until_explicitly_collapsed():
    items=[('等级',1308,50),('稀有度',1454,57),('收起 >',1856,53),('ALL',1850,137)]
    assert roster.open_drawer(items)==(1856,53)
    assert roster.open_drawer(items[:-1]) is None and roster.header(items) is None
    assert roster.header([('狙击▼',1840,55)])==('狙击',1840,55)


def test_plain_skill_roster_with_missing_level_digits_binds_to_box_not_tag_artwork(monkeypatch):
    c=object.__new__(roster.RosterCursor);c.owned_names={'甲','乙','丙','丁'}
    rows=[('等级',1308,50),('稀有度',1454,57),('职业≡',1861,59),
          ('甲',151,545),('乙',391,546),('丙',151,1025),('丁',390,1025)]
    monkeypatch.setattr(roster,'return_page',lambda items:None)
    assert c.page({'items':rows})=='roster'
    assert c.page({'items':rows+[('确认',970,520)]}) is None
    c.owned_names={'甲','乙'};assert c.page({'items':rows}) is None


def test_scrolled_module_card_keeps_identity_and_matches_the_lower_slot():
    from operator_training_return_v1 import return_page
    from operator_module_queue_v1 import named_branch_anchor,branch_card_state
    rows=[('基础数值',111,168),('特性',72,469),('天赋',74,654),('CHGX',1325,554),('MAX',1313,624),
          ('破城矛弹夹',1540,493),('基础数值变化',1620,984),('分支特性更新',1619,1028),
          ('“棍棒与口袋”',1661,930),('CHGY',1391,991),('解锁',1393,1060)]
    assert return_page(rows)=='module_management'
    x=named_branch_anchor(rows,{'branch':'CHG-X','module_title':'破城矛弹夹'})
    y=named_branch_anchor(rows,{'branch':'CHG-Y','module_title':'“棍棒与口袋”'})
    assert branch_card_state(rows,x)['level']==3 and branch_card_state(rows,y)['unlock']==(1393,1060)


def test_original_two_view_module_sweeps(tmp_path,monkeypatch):
    """Optional private replay; do not ship account screenshots in the Skill."""
    root=os.getenv('ARK_ROSTER_REPLAY_PROJECT')
    if not root:pytest.skip('local original module screenshots only')
    import module_target_flow_v1 as flow
    from importlib.util import module_from_spec,spec_from_file_location
    root=Path(root)
    spec=spec_from_file_location('private_module_image_replay',root/'local_ocr_v6_small_v3.py')
    ocr=module_from_spec(spec);spec.loader.exec_module(ocr)
    db=json.loads(next((root/'runtime_state/public_game_data').glob('*-uniequip_table.json')).read_text('utf8'))['equipDict']
    with ocr.reader() as eng:
        for key,name,expected in [('930cbcef69d24c1aaa04c4287c12eb4a','琴柳',{'BEA-X':0,'BEA-Y':0}),
                                 ('b0497c40fa17401587e601dcd0e7fc41','赫拉格',{'SBL-X':0,'SBL-Y':0})]:
            folder=root/'outputs/operator_training/module_named'/key
            original=json.loads((folder/'result.json').read_text('utf8'))
            char=next(v['charId'] for v in db.values() if v.get('uniEquipName')==original['module_title'])
            goals=[dict(name=name,branch=v['typeName1']+'-'+v['typeName2'],module_title=v['uniEquipName'])
                   for v in db.values() if v.get('charId')==char and v.get('type')=='ADVANCED'
                   and v['typeName1']+'-'+v['typeName2'] in expected]
            def frame(file):
                raw,_=eng(str(file))
                return dict(screenshot=str(file),items=[(s,int((q[0][0]+q[2][0])/2),int((q[0][1]+q[2][1])/2))
                            for q,s,*_ in raw])
            before=frame(folder/'branch.png');after=frame(folder/'branch_next.png')
            shot=Mock(return_value=after);monkeypatch.setattr(flow,'_shot',shot)
            app=NS(swipe=Mock(),wait=lambda _:None)
            proofs,report=flow._sweep_branch_cards(app,goals,'',dict(items=[],screenshot='unused'),
                                                  before,tmp_path,NS(safe=lambda:True))
            assert report['stop']=='all_expected_verified' and report['swipes']==1 and shot.call_count==1
            assert {k:v['verified_level'] for k,v in proofs.items()}==expected


def test_catalogue_delta_code_matches_client_drawn_delta_not_another_branch():
    from operator_module_queue_v1 import branch_code
    assert branch_code('LOR-D')==branch_code('LOR Δ')==branch_code('LOR∆')
    assert branch_code('LOR-D')!=branch_code('LOR-X')


def test_special_badge_ocr_suffix_needs_both_exact_title_and_mode_marker():
    from operator_module_queue_v1 import named_branch_anchor
    g=dict(branch='ISW-A',module_title='特限证章',audit_special=True)
    rows=[('ISWαL',1390,765),('特限证章',1641,704),('适配限定模式',1621,758)]
    assert named_branch_anchor(rows,g)['code']==(1390,765)
    assert not named_branch_anchor(rows[:-1],g) and not named_branch_anchor(rows,dict(g,branch='ISW-B'))
    assert not named_branch_anchor(rows,dict(g,module_title='第二张证章'))


def test_real_visual_stage_needs_active_upgrade_control_as_well_as_grade():
    from operator_module_queue_v1 import visual_management_grade
    source=os.getenv('ARK_ROSTER_REPLAY_PROJECT')
    if not source:pytest.skip('private operator original frames')
    root=Path(source);frames=root/'outputs/feature_acceptance_20261103_red_i/frames'
    cases=[(frames/'34-tap.png',(1317,766),1),(frames/'67-tap.png',(1317,766),2),
           (frames/'69-tap.png',(1317,766),None),
           (root/'outputs/operator_training/module_named/29a9d72b9de942e4b9024e9541b4f92c/branch_view_3.png',(1391,766),2),
           (root/'outputs/operator_training/module_named/61fc0d1f04124fd28731048055b93d48/branch_view_3.png',(1390,765),None)]
    for file,code,want in cases:
        assert file.is_file()
        assert visual_management_grade({'screenshot':file},{'code':code})==want


def test_audit_visits_current_page_before_swiping_and_without_native_per_operator(tmp_path,monkeypatch):
    from operator_roster_page_v1 import cards
    a=NS(PKG='test',DEVICE='device',_RUN_MUTEX_HANDLE=1,_maa_task_queue_running=lambda:False,wait=lambda _:None)
    pages=[[('甲',200,545),('乙',400,1024)],[('丙',240,545)]];index=[0]
    a.swipe=Mock(side_effect=lambda *args:index.__setitem__(0,1))
    c=roster.RosterCursor(a,{'client':'test','uid':'1234567'},['uid'],lambda:30)
    monkeypatch.setattr('module_target_flow_v1._shot',lambda *args:{'items':[('等级',1308,50),
        ('稀有度',1450,55),('职业≡',1860,54),*pages[index[0]]]})
    monkeypatch.setattr(roster,'return_page',lambda items:'roster')
    got=[r['name'] for r in c.audit_pages([{'name':x} for x in ['丙','乙','甲']],tmp_path)]
    assert got==['甲','乙','丙'] and a.swipe.call_count==1 and c.metrics['native_fallbacks']==0
    assert '甲' not in cards({'items':[('甲',200,545),('甲',400,1024)]})


@pytest.mark.parametrize('colors,expected',[(('blue','gray'),1),(('gray','gray'),0),(('blue','blue'),2),(('blue','wrong'),None)])
def test_bar_bound_to_one_card_and_two_separated_segments(tmp_path,colors,expected):
    im=Image.new('RGB',(1920,1080),'black');draw=ImageDraw.Draw(im)
    for x,c in zip((1314,1395),colors):
        draw.rectangle((x,871,x+77,873),fill={'blue':(0,152,220),'gray':(70,70,70),'wrong':'red'}[c])
    f=tmp_path/'card.png';im.save(f);frame=dict(screenshot=str(f))
    row=roster.mission_bar(frame,(1394,850))
    assert (row['completed_count'] if row else None)==expected
    if expected==1:assert row['task_slots'] is None
    assert roster.mission_bar(frame,(1394,395)) is None


def test_original_card_bars_match_both_task_rows_without_payment():
    base=os.getenv('ARK_ROSTER_REPLAY_PROJECT')
    if not base:pytest.skip('private original branch/task paired screenshots')
    folder=Path(base)/'outputs/operator_training/module_named'
    for key,y,n in [('586d9034d5ed4a51bae1f881ed467694',850,1),
                    ('039ea6e96ac3483c85cd3887bfb3a4f2',850,1),
                    ('e25da81857424b6289f3bf69ffc98d67',399,1),
                    ('7e01d9fdc8954522bd86a895bf1aa6a6',850,2),
                    ('cb0da6cae9c945db8182cae42a91fd9f',850,0)]:
        record=json.loads((folder/key/'result.json').read_text('utf8'))
        flags=[str(t).strip() for t,x,y0 in record['requirements_frame']['items']
               if 300<x<600 and (175<y0<290 or 450<y0<580) and str(t).strip() in ('任务','任务已完成','任务己完成')]
        assert len(flags)==2 and sum(t!='任务' for t in flags)==n
        assert roster.mission_bar({'screenshot':folder/key/'branch.png'},(1394,y))['completed_count']==n
