import json
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock

import pytest
import maa_mainline_index_v1 as m


TERMINAL=[('ATTENTION',891,130),('TO-DO LIST',1482,129),('MAIN THEME',871,252),
          ('相变临界',1136,321),('终端',134,1007),('DS-6',1823,869)]
GALLERY=[('主题曲',627,300),('乐章收录',1763,75),('曲谱',409,1006)]
TABS=[('默认进度',1110,62),('奖励进度',1275,62),('完成进度',1440,62)]
GRID=TABS+[('乐章',1808,62)]
TIMELINE=TABS+[('开启时间',1699,62)]
BUTTON=('前往章节',1700,925)
OVERVIEW=[('EP',1499,185),('02',1498,224),('EP01',229,940),('本章回想',177,180),BUTTON]
MAP=[('OPERATION',1200,620),('２－１',1240,653),('S2-1',1681,653),
     ('当前进度',1626,963),('EPISODE',1630,992),('02',1629,1028),('01',1476,1028)]


def test_uses_active_map_progress_and_exact_overview_badge():
    assert m.chapter_badge(OVERVIEW)==2
    assert m.chapter_badge([('EP 12',1499,220),('EP 2',1290,220)]) is None
    assert m.terminal_home(TERMINAL)
    assert not m.terminal_home([('MAIN THEME',871,252),BUTTON])
    assert m.current_map(MAP)==2
    assert m.current_map(MAP+[('1-7',1437,159)]) is None
    assert m.current_map(MAP+[BUTTON]) is None


def _app(root, frames, *, owner=True, queue=False):
    return N(_RUN_MUTEX_HANDLE=owner,_maa_task_queue_running=Mock(return_value=queue),
             _maa_install_root=lambda:root, tap=Mock(),back=Mock(),swipe=Mock(),
             wait=Mock(),shot=Mock(side_effect=iter(frames)),
             ocr=lambda f:frames[f],log=Mock(),_event_page_attention=Mock())


def test_no_motion_on_target_or_with_unowned_queue(tmp_path):
    app=_app(tmp_path,{},owner=False,queue=True)
    assert m.navigate(app,2,'already',MAP) is True
    app._maa_task_queue_running.assert_not_called()
    app.shot.assert_not_called()
    assert m.navigate(app,2,'terminal',TERMINAL) is False
    app.tap.assert_not_called()
    app.back.assert_not_called()


def test_real_consumer_takes_current_frame_directly_without_main_menu(monkeypatch,tmp_path):
    import arknights_daily_runtime_v12 as app
    hits=_app(tmp_path,{'grid': GRID, 'overview': OVERVIEW, 'map': MAP})
    hits.shot=Mock(side_effect=['gallery','grid','overview','map'])
    for k,v in vars(hits).items():
        monkeypatch.setattr(app,k,v)
    hits.ocr=lambda f: {'gallery': GALLERY, 'grid': GRID, 'overview': OVERVIEW,'map':MAP}[f]
    monkeypatch.setattr(app,'ocr',hits.ocr)
    monkeypatch.setattr(m,'grid_action',lambda *a:(('chapter_card',2),'tap',(862,233)))
    no_switch=Mock(side_effect=AssertionError('must not switch controllers or return home'))
    monkeypatch.setattr(app,'goto_main_menu',no_switch)
    import maa_utility_custom_v1
    monkeypatch.setattr(maa_utility_custom_v1,'_submit',no_switch)
    assert app.goto_chapter(2) is True
    assert [v.args for v in hits.tap.call_args_list]==[(1763,75),(862,233),(1700,925)]
    no_switch.assert_not_called()
    hits.swipe.assert_not_called()
    hits.back.assert_not_called()


def test_after_input_stale_or_unrelated_frame_is_never_reclicked(monkeypatch,tmp_path):
    app=_app(tmp_path,{str(i):GALLERY if i<2 else TERMINAL for i in range(5)})
    monkeypatch.setattr(m,'book_position',lambda *args: (.9,(407,1003)))
    assert m.navigate(app,2,'gallery',GALLERY) is False
    app.tap.assert_called_once_with(1763,75)
    app.back.assert_not_called()
    app._event_page_attention.assert_called_once()


@pytest.mark.parametrize('after', [
    [('EP03',1497,185)]+OVERVIEW[2:],
    [('EP01',1497,185)]+OVERVIEW[2:],
])
def test_wrong_overview_does_not_back_and_replay(monkeypatch,tmp_path,after):
    app=_app(tmp_path,{'wrong':after})
    monkeypatch.setattr(m,'grid_action',lambda *a:(('chapter_card',2),'tap',(862,233)))
    assert m.navigate(app,2,'grid',GRID) is False
    app.tap.assert_called_once_with(862,233)
    app.back.assert_not_called()
    app._event_page_attention.assert_called_once()


def test_timeline_goes_to_default_once_not_looking_for_cards_there(monkeypatch,tmp_path):
    app=_app(tmp_path,{'grid':GRID,'overview':OVERVIEW,'map':MAP})
    def action(frame, templates, chapter):
        assert frame=='grid'
        return ('chapter_card', chapter),'tap',(862,233)
    monkeypatch.setattr(m,'grid_action',action)
    assert m.navigate(app,2,'time_order',TIMELINE) is True
    assert [v.args for v in app.tap.call_args_list]==[(1110,62),(862,233),(1700,925)]
    app.swipe.assert_not_called()


@pytest.mark.parametrize('chapter',range(1,10))
def test_each_early_chapter_routes_from_grid_to_its_own_map_without_home_fallback(monkeypatch,tmp_path,chapter):
    overview=[(f'EP{chapter:02d}',1499,185),('本章回想',177,180),BUTTON]
    chapter_map=[('OPERATION',1200,620),(f'{chapter}-1',1240,653),
                 ('当前进度',1626,963),('EPISODE',1630,992),(str(chapter),1629,1028)]
    app=_app(tmp_path,{'overview':overview,'map':chapter_map})
    app.shot=Mock(side_effect=['overview','map'])
    monkeypatch.setattr(m,'grid_action',lambda *a:(('chapter_card',chapter),'tap',(862,233)))
    assert m.navigate(app,chapter,'grid',GRID) is True
    assert [call.args for call in app.tap.call_args_list]==[(862,233),(1700,925)]
    app.back.assert_not_called()
    app.swipe.assert_not_called()
    app._event_page_attention.assert_not_called()


def test_saved_ep02_route_through_real_receiver(monkeypatch):
    """Replay the real frames and official templates; no device, GUI or MAA task."""
    import arknights_daily_runtime_v12 as receiver
    relative=Path('outputs/reviews/issue-2-mainline-20261211')
    root=next((p for p in Path(__file__).resolve().parents
               if (p/relative/'direct-index-frames/receipt.json').is_file()),None)
    if root is None:
        pytest.skip('archived real-user frames are not distributed')
    monkeypatch.syspath_prepend(str(root))
    from local_ocr_v6_small_v3 import LegacyEngine, Worker
    frames = {}
    archive = root/relative
    for group in ('live-route','direct-index-frames'):
        data = json.loads((archive/group/'receipt.json').read_text(encoding='utf-8-sig'))
        frames.update({(group,row['seq']):(row['screenshot'],row['items']) for row in data['frames']})
    sequence = [frames[q] for q in [('live-route',5),('live-route',6),('direct-index-frames',3),
                                    ('live-route',8),('live-route',9)]]
    worker=Worker(root)
    try:
        app=_app(root/'.runtime_maa/MAA-App',dict(sequence))
        for k,v in vars(app).items():
            monkeypatch.setattr(receiver,k,v)
        monkeypatch.setattr(receiver,'_ocr_engine',LegacyEngine(worker))
        assert receiver.goto_chapter(2) is True
        first,gallery,tile,entry=[x.args for x in app.tap.call_args_list]
        assert abs(first[0]-407)<=2 and abs(first[1]-1003)<=2
        assert gallery == (1763,75)
        assert 785<=tile[0]<=970 and 165<=tile[1]<=275
        assert abs(entry[0]-1700)<=4 and abs(entry[1]-925)<=4
        assert app.shot.call_count==5
        app._event_page_attention.assert_not_called()
        app.swipe.assert_not_called()
        app.back.assert_not_called()
        assert m.grid_action(frames['direct-index-frames',3][0],
                             app._maa_install_root()/'resource/template/StageNavigation/Episode',17)[1]=='swipe'
        assert m.index_mode(frames['direct-index-frames',3][1])=='grid'
        assert m.index_mode(frames['direct-index-frames',4][1])=='timeline'

        # The live cross-chapter counterexample missed the whole EP01 badge.
        # Replay that exact frame, and the later verified map, with the final route.
        cross=archive/'direct-chapter-cross-live'
        resumed=archive/'direct-chapter-overview-resume'
        cross_files=[cross/'frames'/name for name in ('1-initial.png','3-chapter_1_reread_0.png',
                                                      '4-chapter_1_back.png','9-chapter_3_reread_3.png')]
        if all(f.is_file() for f in cross_files) and (resumed/'receipt.json').is_file():
            final=json.loads((resumed/'receipt.json').read_text(encoding='utf-8'))
            assert final['status']=='target_chapter_map_verified'
            paths=[str(f) for f in cross_files]+final['frames'][-1:]
            for fn in ('tap','swipe','back','_event_page_attention'):
                getattr(app,fn).reset_mock()
            app.shot.side_effect=iter(paths)
            recorded={paths[0]:json.loads((cross/'receipt.json').read_text(encoding='utf-8'))['initial_ocr'],
                      paths[1]:frames['live-route',8][1],
                      paths[2]:frames['direct-index-frames',3][1]}
            monkeypatch.setattr(receiver,'ocr',lambda f:recorded[f])
            assert receiver.goto_chapter(1) is True
            assert app.back.call_count==2
            assert app.tap.call_count==2
            app.swipe.assert_not_called()
            app._event_page_attention.assert_not_called()
    finally:
        worker.close()


def test_wrong_arrival_map_retains_scene_without_repeating_inputs(monkeypatch,tmp_path):
    other=[('当前进度',1626,963),('EPISODE',1630,992),('01',1629,1028),('1-7',1240,653)]
    app=_app(tmp_path,{'wrong-map':other})
    assert m.navigate(app,2,'overview',OVERVIEW) is False
    app.tap.assert_called_once_with(1700,925)
    app.back.assert_not_called()
    app._event_page_attention.assert_called_once()


@pytest.mark.parametrize('state', ['terminal_list','act2_select','chapter_overview','chapter_map'])
@pytest.mark.parametrize('chapter',range(1,10))
def test_named_mainline_consumer_enters_early_chapter_normal_detail_once(monkeypatch,state,chapter):
    import arknights_daily_runtime_v12 as app
    from receiver_operations_v1 import binding

    class ReachedExactSelector(Exception):
        pass

    actions = []
    stage=f'{chapter}-1'
    def goto(actual_chapter, *, from_chapter):
        assert actual_chapter == chapter and from_chapter
        actions.append(f'verified_ep{chapter:02d}')
        return True

    def select(actual_chapter, actual_stage, *, force_replay, strict_named_normal):
        assert (actual_chapter,actual_stage,force_replay,strict_named_normal) == (chapter,stage,True,True)
        actions.append(f'select_{stage}')
        raise ReachedExactSelector

    for name, value in dict(load_progress=dict, _RUN_SUMMARY={}, get_state=lambda:state,
                            log=Mock(), check_stall=lambda _:False, goto_chapter=goto,
                            _official_named_normal_stage_id=lambda _: f'main_{chapter:02d}-01',
                            verify_stage_cleared=lambda *args:(False,False),
                            _find_and_enter_stage=select).items():
        monkeypatch.setattr(app,name,value)
    back = Mock(side_effect=AssertionError('must not back out from an existing navigation page'))
    monkeypatch.setattr(app,'back',back)
    _, route = binding('mainline.stage')
    with pytest.raises(ReachedExactSelector):
        route(N(app=app),{'stage':stage,'layer':'normal','max_attempts':1},None,None,None)
    assert actions == [f'verified_ep{chapter:02d}',f'select_{stage}']
    back.assert_not_called()


def test_official_normal_lookup_never_uses_high_chapter_formula(monkeypatch,tmp_path):
    import arknights_daily_runtime_v12 as app
    resource = tmp_path/'resource'
    resource.mkdir()
    table=[dict(code='2-2',stageId='main_02-02',apCost=9),
           dict(code='9-2',stageId='main_09-01',apCost=18),
           dict(code='2-2',stageId='tough_2-01',apCost=9),
           dict(code='2-2',stageId='main_02-02#f#',apCost=9)]
    path=resource/'stages.json'
    monkeypatch.setattr(app,'_maa_install_root',lambda:tmp_path)
    path.write_text(json.dumps(table),encoding='utf8')
    assert app._official_named_normal_stage_id('2-2')=='main_02-02'
    assert app._official_named_normal_stage_id('9-2')=='main_09-01'
    assert app._official_named_normal_stage_id('DS-2') is None
    assert app._official_named_normal_stage_id('H2-2') is None
    assert app._official_named_normal_stage_id('2-3') is None
    path.write_text(json.dumps(table+[dict(code='2-2',stageId='main_02-03',apCost=9)]),encoding='utf8')
    assert app._official_named_normal_stage_id('2-2') is None


@pytest.mark.parametrize('case', ['target','wrong','challenge','absent'])
def test_real_named_selector_requires_selected_details_and_never_changes_stage(monkeypatch,case):
    import arknights_daily_runtime_v12 as app
    selected = Mock(return_value=True)
    tap=Mock()
    rows={'map':[('2-1',590,570)]}
    if case!='absent':
        rows['map'].append(('２－２',875,570))
    rows['detail']=[('2-2',950,155),  # Wrong drawer leaves the underlying target visible.
                    ('２－１' if case=='wrong' else '２－２',1420,148),
                    ('开始突袭' if case=='challenge' else '开始行动',1690,966)]
    notify=Mock(return_value=False)
    for name,value in dict(shot=lambda tag:'detail' if tag.startswith('named_mainline_detail') else 'map',
                            ocr=lambda f:rows[f],wait=Mock(),tap=tap,swipe=Mock(),log=Mock(),
                            ocr_text=lambda f:'地图 2-1',handle_popups=Mock(),
                            _event_page_attention=notify,_enter_formation=selected,
                            _RUN_SUMMARY={}).items():
        monkeypatch.setattr(app,name,value)
    result=app._find_and_enter_stage(2,'2-2',strict_named_normal=True)
    if case=='target':
        tap.assert_called_once_with(875,570)
        selected.assert_called_once_with(2,'2-2',verified_start=(1690,966))
        assert result=='2-2' and app._RUN_SUMMARY['mainline']['selected_detail']['stage']=='2-2'
    elif case=='absent':
        tap.assert_not_called()
        selected.assert_not_called()
        assert result is False
    else:
        tap.assert_called_once_with(875,570)
        selected.assert_not_called()
        notify.assert_called_once()
        assert result is False


def test_terminal_is_reused_and_unknown_home_never_taps(monkeypatch):
    import arknights_daily_runtime_v12 as app
    import navigation_text_v1 as text
    shot=Mock(return_value='saved-frame')
    monkeypatch.setattr(app,'shot',shot)
    tap=Mock()
    monkeypatch.setattr(app,'tap',tap)
    origin=Mock(side_effect=AssertionError('cannot leave a verified page'))
    monkeypatch.setattr(app,'goto_main_menu',origin)
    monkeypatch.setattr(app,'ocr',lambda _:TERMINAL)
    assert app.goto_terminal_main()
    assert shot.call_count==1
    home=[('编队',1111,504),('仓库',1792,932),('公开招募',1505,768)]
    monkeypatch.setattr(app,'ocr',lambda _:home)
    monkeypatch.setattr(text,'crop_read',lambda *_:[])
    assert not app.goto_terminal_main()
    tap.assert_not_called()
    origin.assert_not_called()


def test_terminal_clicks_once_when_arrival_is_unknown(monkeypatch):
    import arknights_daily_runtime_v12 as app
    home=[('编队',1111,504),('仓库',1792,932),('公开招募',1505,768),('终端',1449,241)]
    monkeypatch.setattr(app,'shot',lambda tag:tag)
    monkeypatch.setattr(app,'ocr',lambda img:home if img=='terminal_current' else [('主线',80,72)])
    monkeypatch.setattr(app,'wait',lambda *_:None)
    click=Mock()
    monkeypatch.setattr(app,'tap',click)
    assert not app.goto_terminal_main()
    click.assert_called_once_with(1449,241)


def test_reclamation_uses_same_theme_navigator_and_preserves_save(monkeypatch,tmp_path):
    import arknights_daily_runtime_v12 as app
    import permanent_progress_modules_v1 as modules
    row=[('沙洲遗闻',470,477),('继续演算',1687,952)]
    monkeypatch.setattr(app,'OUTPUT_DIR',str(tmp_path))
    monkeypatch.setattr(app,'shot',lambda _: 'terminal.png')
    monkeypatch.setattr(app,'ocr',lambda _:TERMINAL)
    click=Mock(side_effect=AssertionError('should not start or abandon any save'))
    monkeypatch.setattr(app,'tap',click)
    nav=Mock(return_value=dict(items=row))
    monkeypatch.setattr(modules,'ProgressUI',lambda actual,theme,out: N(navigate=nav))
    assert not app.goto_reclamation_tales_main()
    nav.assert_called_once_with(initial=dict(items=TERMINAL,screenshot='terminal.png'))
    click.assert_not_called()


def test_named_mainline_consumer_enters_selector_once_from_existing_page(monkeypatch):
    """The existing map can go straight through the real selector, not through home."""
    from receiver_operations_v1 import binding
    import arknights_daily_runtime_v12 as app
    entered=[]
    class AtFormation(Exception):pass
    def inspect(ch,stage,*,verified_start):
        entered.append((ch,stage,verified_start))
        raise AtFormation()
    tap=Mock()
    deny=Mock(side_effect=AssertionError('no home, team or other action'))
    frames={'map':MAP+[('2-2',837,522)],'detail':[('2-2',1425,143),('开始行动',1663,965)]}
    for k,v in dict(load_progress=dict,_RUN_SUMMARY={},get_state=lambda:'chapter_map',
                    shot=lambda tag:'detail' if tag.startswith('named_mainline_detail') else 'map',
                    ocr=lambda f:frames[f],ocr_text=lambda f:'地图 2-2',handle_popups=Mock(),
                    _official_named_normal_stage_id=lambda _: 'main_02-01',
                    verify_stage_cleared=lambda *a:(False,False),check_stall=lambda _:False,
                    tap=tap,back=deny,swipe=deny,goto_main_menu=deny,wait=Mock(),log=Mock(),
                    _enter_formation=inspect,run_maa_copilot=deny,_event_page_attention=deny).items():
        monkeypatch.setattr(app,k,v)
    _,route=binding('mainline.stage')
    with pytest.raises(AtFormation):
        route(N(app=app),dict(stage='2-2',layer='normal',max_attempts=1),None,None,None)
    tap.assert_called_once_with(837,522)
    assert entered==[(2,'2-2',(1663,965))]
    deny.assert_not_called()


def test_late_chapter_grid_requires_consistent_badge_and_title(tmp_path,monkeypatch):
    """End-to-end grid route, including geometry, not a preselected coordinate."""
    import cv2,numpy as np
    image=np.zeros((1080,1920,3),np.uint8)
    for x,y,w,h in ((329,279,12,24),(345,279,14,24),(327,306,11,24),(345,306,14,24)):
        image[y:y+h,x:x+w]=255
    image[291:303,352:359]=0  # P's lower stem
    grid=tmp_path/'grid.png'
    cv2.imencode('.png',image)[1].tofile(str(grid))
    app=_app(tmp_path,{'overview':[('EP10',1498,222),BUTTON],
                         'map':[('10-2',1062,421),('当前进度',1624,962),('EPISODE',1626,990),('10',1625,1023)]})
    app.CHAPTER_NAMES={10:'破碎日冕',12:'惊霆无声'}
    app._ocr_engine=N(text_recognizer=lambda crops:([('10',.999)]*len(crops),0))
    assert m._badges(image)==[(344,319)]
    assert m.navigate(app,10,str(grid),GRID+[('破碎日冕',232,247)])
    assert app.tap.call_count==2 and app.tap.call_args_list[0].args[0]<400
    assert not m._numbered_card(app,str(grid),GRID+[('惊霆无声',232,247)],tmp_path,10)


def test_switches_only_the_current_environment(tmp_path):
    """Already-selected layer at the actual route entry must require no input."""
    app=_app(tmp_path,{})
    rows=[('10-3',1331,457),('当前进度',1625,963),('EPISODE',1629,991),('10',1627,1026),('标准实战环境',277,965)]
    assert m.switch_environment(app,10,'normal',('map',rows))==('map',rows)
    assert not m.switch_environment(app,11,'normal',('map',rows))
    assert not m.switch_environment(app,10,'normal',('map',rows+[('开始行动',1720,973)]))
    app.shot.assert_not_called()
    app.tap.assert_not_called()


def test_never_repeats_an_unconfirmed_environment_choice(tmp_path):
    """The engine may take control as the menu opens. Don't touch the new owner."""
    labels=[('10-3',1331,457),('当前进度',1625,963),('EPISODE',1629,991),('10',1627,1026)]
    app=_app(tmp_path,{'menu':labels+[('标准实战环境',670,965),('剧情',193,1040),('磨难',847,1040)]})
    app._maa_task_queue_running.side_effect=[False,True]
    with pytest.raises(RuntimeError,match='owns'):
        m.switch_environment(app,10,'hard',('map',labels+[('标准实战环境',277,965)]))
    app.tap.assert_called_once_with(277,965)
