"""No game, device, payment or network. Check both the old and new contract."""
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import json
import pytest
import arknights_daily_runtime_v12 as runtime
import event_map_reuse_v1 as maps
import event_sections_v1 as sections
import funded_activity_v1 as farm
import activity_sanity_format_v1 as sanity
from tests.test_event_sections_v1 import replay


def test_dates_and_rollover(replay):
    run,_,_=replay
    event=run(19999)
    now=datetime.fromisoformat(sections.iso(20000))
    for field in ('opens','opens_at'):
        assert sections.timestamp_due({field:sections.iso(20000)},now)
        assert not sections.timestamp_due({field:sections.iso(20001)},now)
    app=NS(_RUN_SUMMARY={},discover_event=lambda *a,**kw:run(20000),_maa_install_root=lambda:None)
    assert sections.renew_if_due(app,event,now)
    assert event['stages'][1]['display']=='XZ-EX-1'
    assert event['phase_plan']['next_review_at']==sections.iso(40000)
    assert not sections.renew_if_due(app,event,now)


def test_optional_catalog_preserves_core_and_uses_live_tab(replay,monkeypatch):
    run,folder,_=replay
    monkeypatch.setattr(sections,'catalog',lambda *a:(None,None,{}))
    idx=folder/'overview.json'
    maps=json.loads(idx.read_bytes())
    maps.pop('d')
    for key,sid in [('b','season_ex01'),('c','season_ex01#f#')]:
        m=maps[key];m.update(stageId=sid,levelId='activities/season/level_ex01')
        (folder/m['filename']).write_text(json.dumps(dict(m,tiles=[[1]])))
    idx.write_text(json.dumps(maps))
    e=run()
    assert [v['display'] for v in e['stages']]==['XZ-1']
    hint={'status':'none','evidence':'「夜」内关卡已开放'}
    assert sections.bind_notice(hint,[e])['section']=='夜'
    assert e['stages'][1]['modes']==['normal','challenge']
    (folder/'c.json').unlink()
    failed=run()
    sections.bind_notice(hint,[failed])
    assert len(failed['stages'])==1 and failed['phase_plan']['unresolved_notice']


@pytest.mark.parametrize('samples,expected',[
    (['150/180']*2,(150,180)),(['５００／１５０']*2,(500,150)),
    (['0/130']*2,(0,130)),(['120/180','120/150','120/180'],None),
    (['99/0']*3,None),(['210/210']*2,(210,210))])
def test_verified_ratio(samples,expected):
    it=iter(samples)
    app=NS(shot=lambda _: 'detail', ocr=lambda _: [(next(it),1780,55),('10/10',1000,45)])
    import event_layout_profiles_v1 as layout
    with patch.object(layout,'inspect_live',return_value={'profile':'ok'},create=True), \
         patch.object(layout,'inspect_frame',return_value={'profile':'ok'},create=True), \
         patch('scan_retry_v1.recover',return_value=[]):
        assert farm.detail_balance(app,{},'ZZ-8',True)[0]==expected


def test_dynamic_live_receipt(tmp_path):
    from PIL import Image
    import daily_stamina_overcap_v1 as over
    import daily_stamina_live_ocr_v1 as live
    path=tmp_path/'home.png'
    Image.new('RGB',(1920,1080)).save(path)
    app=NS(_RUN_SUMMARY={},get_stamina=lambda:pytest.fail('old fallback'),shot=lambda _:str(path),
           _capture_stamina_observation=lambda *a:None,wait=Mock(),log=Mock(),
           ocr=lambda _:[('152',1220,270),('理智/180',1220,370)],
           _validate_stamina_ocr_against_event_checkpoint=lambda n:n)
    with sanity.boundary(app):
        live.install(app)
        over.install(app)
        result=app._capture_stamina_observation('final',navigate=False)
        assert result['verified'] and (result['value'],result['max'])==(152,180)


@pytest.mark.parametrize('change',['valid','overlay','other','busy','unknown'])
def test_terminal_handoff_once(monkeypatch,change):
    event=dict(name='本期',stages=[dict(display='ZZ-8')])
    page=[('ATTENTION',890,130),('前往上一次作战',1556,813),('ZZ-8',1822,868)]
    if change=='overlay':page.append(('确认',910,510))
    if change=='other':page[-1]=('OTHER-8',1822,868)
    if change=='unknown':page.pop(0)
    monkeypatch.setattr(maps,'standard_frame',lambda p:True)
    frames=iter([page,[('开始行动',1700,960),('ZZ-8',1550,178)],[('ZZ-8',1108,562)]])
    home=Mock(return_value=True)
    for k,v in dict(_RUN_SUMMARY={},goto_main_menu=home,log=Mock(),shot=lambda t:t,
                    ocr=lambda path:next(frames),reload_maa_after_config_switch=lambda why:True,
                    tap=Mock(),wait=Mock(),back=Mock(),_maa_task_queue_running=lambda:change=='busy').items():
        monkeypatch.setattr(runtime,k,v)
    with maps.terminal_handoff(runtime,event):
        runtime.reload_maa_after_config_switch("剿灭阶段结束，释放控制并恢复到活动导航起点")
        assert runtime.goto_main_menu()
        if change=='valid':
            home.assert_not_called()
            runtime.tap.assert_called_once_with(1822,868)
            assert runtime._RUN_SUMMARY['event']['terminal_handoff']['map_verified']
        else:
            runtime.tap.assert_not_called()
            home.assert_called_once()
        assert runtime.goto_main_menu()
        assert home.call_count==(1 if change=='valid' else 2)


def test_store_follows_capability_not_build_label(tmp_path,monkeypatch):
    import daily_event_toolbox_v1 as toolbox
    from event_store_compat_v1 import admitted
    app=tmp_path/'MAA'
    (app/'cache/gui').mkdir(parents=True)
    (app/'cache/gui/StageActivityV2.json').write_text('{}')
    raw=app/'resource/tasks/Stages/base.json'
    raw.parent.mkdir(parents=True)
    raw.write_text('{"SS@Store@CheckUnlimited":{"next":["Stop"]}}')
    folder=tmp_path/'daily_event_extras'
    accepted=folder/'accepted'
    accepted.mkdir(parents=True)
    task=dict(kind='event_store',id='SS@Store@Begin',finite_only=True,stock_epoch='test',
              window_end='2099-01-01T00:00:00+08:00',identity={'name':'Shop','currency':'Item'})
    monkeypatch.setattr(toolbox,'plan',lambda *a,**kw:[dict(task)])
    def packet(version,account='test-user'):
        return toolbox.prepare_packet(app,'abc',datetime.now().astimezone(),version,'review',account)
    def approved(p):
        return admitted(folder,p['tasks'][0],p)
    first=packet('6.23.3')['tasks'][0]
    key=first['flow_sha256']
    (accepted/(key+'.json')).write_text(json.dumps(dict(id=task['id'],status='effect_verified',flow_sha256=key)))
    assert approved(packet('6.23.4'))
    assert not approved(packet('6.23.4','other-user'))
    for field,val in [('identity',dict(name='Shop',currency='other')),('stock_epoch','B'),('finite_only',False)]:
        with patch.dict(task,{field:val}):
            assert not approved(packet('6.23.4'))
    raw.write_text('{"SS@Store@CheckUnlimited":{"next":["Purchase"]}}')
    assert not approved(packet('6.23.3'))


@pytest.mark.parametrize('case',['both','correct','ambiguous','wrong_lobby','overlay','one_read','wrong_page'])
def test_lobby_label_requires_reconfirmed_text(case,monkeypatch):
    import numpy as np
    import poll_frames_v1 as frames
    monkeypatch.setattr(frames,'image_of',lambda path:np.zeros((1080,1920,3),np.uint8))
    ev=dict(name='本期活动',task_keywords=['白日梦集'],section_keywords={'normal':['普通分区']})
    first='白日梦集' if case=='correct' else '伯日梦集'
    rows=[('本期活动',400,932),('普通分区',1500,983),(first,1264,1019)]
    if case=='ambiguous':rows.append(('日日梦集',1500,1010))
    if case=='wrong_lobby':rows[0]=('其他活动',400,932)
    if case=='overlay':rows.append(('购买数量',1100,500))
    path='event_task_lobby_123.png' if case!='wrong_page' else 'store_123.png'
    confirm='伯日梦集' if case=='one_read' else '白日梦集'
    rec=Mock(return_value=([('白日梦集',.94),(confirm,.97)],0))
    app=NS(_ocr_engine=NS(text_recognizer=rec),log=Mock())
    result=maps.reread_task_entry(app,ev,path,rows)
    if case=='both':
        assert result[2]==('白日梦集',1264,1019)
        assert rows[2][0]=='伯日梦集'
    else:
        assert result is rows
    assert rec.call_count==int(case in ('both','one_read'))


@pytest.mark.parametrize('case,allowed',[
    ('normal',True),('signin_only',True),('clear_only',True),('clear_then_claim',True),
    ('other_event',False),('no_proof',False),('prior_season',False),('unsettled',False),
    ('unclaimed',False),('other_attention',False),('pending_map',False)])
def test_shop_eligibility_is_scoped(case,allowed,monkeypatch):
    import daily_event_toolbox_v1 as box
    event=dict(name='本期',farm=dict(status='completed'),task_rewards=dict(status='completed'))
    summary=dict(event=event,flow_target=dict(type='event',name='本期'),
                 daily_stage_tip=dict(active_side_stories=[dict(name='本期',start_utc='2026-10-01T04:00:00+00:00')]))
    if case in ('clear_only','clear_then_claim','other_event','no_proof','prior_season','pending_map'):
        event.pop('farm')
        if case!='no_proof':
            event['progress_navigation']=dict(
                status='verified_current_completion' if case=='clear_then_claim' else 'skipped_verified_completion',
                event='上期' if case=='other_event' else '本期',
                event_start='2025-10-01T12:00:00' if case=='prior_season' else '2026-10-01T12:00:00')
    if case=='pending_map':summary['event_section_plan']=dict(unresolved_notice=True)
    if case=='unsettled':event['farm']['status']='unknown'
    if case=='unclaimed':event['task_rewards']['status']='pending'
    if case in ('signin_only','other_attention'):
        summary['page_attention']=dict(blocks_daily=False,status='optional_activity_unverified',
            affected_scope='activity_signin' if case=='signin_only' else 'activity.stage')
    monkeypatch.setattr(box,'prepare_packet',lambda *a,**k:dict(status='check_only'))
    app=NS(_RUN_SUMMARY=summary,_maa_install_root=lambda:'.',_maa_version_from_deps=lambda p:'6.23.4')
    assert bool(box.task_packet(app,'sample',datetime.fromisoformat('2026-10-06T12:00:00+08:00')))==allowed


@pytest.mark.parametrize('case',['zero','blank','10','100','conflict','wrong_date','known'])
def test_store_zero_is_a_local_read_not_a_default(case):
    import numpy as np
    import starlight_store_route_v1 as shop
    task=dict(kind='event_store',identity=dict(name='活动商店',currency='活动币',
        header_aliases=['Market'],closes='2026-12-23T04:00:00+08:00',
        single_currency_source='https://ak.hypergryph.com/news/1.html'))
    day='22' if case=='wrong_date' else '23'
    words=[('活动商店',300,260),('market',1140,180),('剩余50',1550,400),
           ('关闭时间2026/12/'+day+'03:59',1670,246)]
    if case=='known':words.append(('100',1830,56))
    img=np.zeros((1080,1920,3),dtype=np.uint8)
    if case!='blank':img[46:69,1828:1847]=180
    if case in ('10','100'):img[46:69,1812:1816]=180
    rec=Mock(return_value=([('0',.99),('9' if case=='conflict' else '0',.98)],.1))
    a=NS(_ocr_engine=NS(text_recognizer=rec))
    row=dict(screenshot=img,items=words)
    result,check=shop._zero_balance(a,task,row,words)
    assert shop.gui.corner_balances(result['items'])==([0] if case=='zero' else [100] if case=='known' else [])
    assert shop.gui.corner_balances(check)==shop.gui.corner_balances(result['items'])
    if case!='zero':assert result is row


def test_zero_balance_is_one_run_only(tmp_path,monkeypatch):
    import daily_event_toolbox_v1 as box
    import event_toolbox_gui_v1 as gui
    app=NS(_RUN_SUMMARY={},OUTPUT_DIR=tmp_path)
    task=dict(kind='event_store',id='SS@Store@Begin',progress_key='shop')
    zero=dict(status='no_event_currency',submitted=False,before='store.png',whole_store_empty=False)
    packet=dict(tasks=[task],event='test',account_scope='fixture',run_id='dry')
    monkeypatch.setattr(box,'task_packet',lambda *a:packet)
    monkeypatch.setattr(box,'flow_admitted',lambda *a:True)
    monkeypatch.setattr(gui,'attempt',lambda *a:zero)
    assert box.stage(app,'dry')
    assert app._RUN_SUMMARY['event_toolbox_tail']['status']=='verified_skip'
    assert packet['results']==[dict(zero,id=task['id'],status='verified_skip',reason='no_event_currency')]
    assert not (tmp_path/'daily_event_extras/completed/shop.json').exists()
    for invalid in (dict(submitted=True),dict(before=None),dict(native_started=True),
                    dict(status='prior_payment_needs_readback'),dict(status='balance_unverified')):
        assert box.daily_step_result(task,dict(zero,**invalid))['status']!='verified_skip'


@pytest.mark.parametrize('case',['ok','nonzero','busy','unknown','overlay','duplicate'])
def test_zero_store_exit_never_uses_purchase(tmp_path,monkeypatch,case):
    import event_toolbox_gui_v1 as gui
    import event_map_reuse_v1 as maps
    task=dict(kind='event_store',identity=dict(name='星光集市',currency='活动币'))
    before=dict(screenshot='fixture.png',items=[('星光集市',300,260),('活动币',800,400),
        ('剩余1',350,380),('10' if case=='nonzero' else '0',1834,57)])
    menu=[('首页',108,339),('终端',450,345),('基建',670,339),('档案',737,355)]
    if case=='duplicate':menu.append(('首页',90,386))
    home=[('终端',1520,255),('任务',1300,700),('基建',1620,789)]
    def observe(app,out,tag):
        return dict(screenshot=tag),([] if case=='unknown' else
            menu if 'shortcut' in tag or case=='overlay' else home)
    monkeypatch.setattr(gui,'observe',observe)
    monkeypatch.setattr(maps,'standard_frame',lambda p:True)
    app=NS(_maa_task_queue_running=lambda:case=='busy',tap=Mock(),wait=Mock())
    result=gui.zero_currency_result(app,tmp_path,'星星不愿入睡',task,before)
    assert result['submitted'] is False and result['whole_store_empty'] is False
    assert (result['status']=='no_event_currency')==(case=='ok')
    expected=[] if case in ('nonzero','busy') else [(330,55)]
    if case in ('ok','overlay'):expected.append((108,339))
    assert [c.args for c in app.tap.call_args_list]==expected


@pytest.mark.parametrize('value,limit',[(0,88),(326,210),(450,210),(301,256),(260,260),(1012,160)])
def test_recovered_home_and_receipt_read_the_same_live_limit(value,limit,tmp_path):
    from PIL import Image
    import daily_stamina_overcap_v1 as over
    import daily_stamina_live_ocr_v1 as live
    import daily_stamina_terminal_digits_v1 as digits
    from daily_run_accounting_v1 import balance_lines
    page=['terminal']
    frames=[]
    def shot(name):
        p=tmp_path/(str(len(frames))+'.png')
        frames.append(str(p))
        Image.new('RGB',(960,540)).save(p)
        return str(p)
    def ocr(_):
        if page[0]=='terminal':return [('0/1800',900,102),('合成玉',804,104)]
        return [(str(value),601,132),('理智／'+str(limit),623,185),('2026/12/28',670,24)]
    def home():
        page[0]='home'
        return True
    original=Mock(side_effect=AssertionError('legacy bounds reached'))
    port=NS(_RUN_SUMMARY={},shot=shot,ocr=ocr,log=Mock(),wait=Mock(),
           get_stamina=original,_capture_stamina_observation=original,
           _run_full_event_steps=Mock(),goto_main_menu=Mock(side_effect=home),
           _maa_task_queue_running=lambda:False)
    with farm.boundary(port):
        live.install(port);over.install(port);digits.install(port)
        assert port.get_stamina()==value
        port.goto_main_menu.assert_called_once()
        assert len(frames)==2
        rec=port._capture_stamina_observation('final')
        assert rec['verified'] and (rec['value'],rec['max'])==(value,limit)
        assert rec['evidence']==frames[-1] and len(frames)==4
        report={'stamina_validation':{'start':rec,'final':rec}}
        assert f"{value}/{limit}" in balance_lines(report)[0]
    assert port.get_stamina is original and port._capture_stamina_observation is original
    original.assert_not_called()


@pytest.mark.parametrize('extra',[
    [('首页',190,350)], [('确认购买',950,610)], [('理智/240',1280,370)],
    [('75',1222,255)], [('恢复理智',960,321)]])
def test_no_assumed_cap_or_balance_under_overlay(extra):
    rows=[('450',1200,267),('理智/180',1244,370)]
    assert sanity.labelled(rows+extra,1920,1080) is None


def test_keep_current_balance_distinct_from_jade_and_cost():
    rows=[('每周报酬合成玉',1430,660),('1800/1800',1630,653),('开始行动',1665,938),('-25',1775,950)]
    assert sanity.labelled(rows,1920,1080) is None
    assert sanity.labelled([('326/210',1760,55)]+rows,1920,1080)==(326,210)
    assert sanity.labelled([('326/210',1760,55)],1920,1080) is None
    assert sanity.labelled([('326',1220,266),('理智/0',1200,380)],1920,1080) is None


def test_two_distinct_limits_not_one_receipt_and_busy_never_navigates(tmp_path):
    from PIL import Image
    p=tmp_path/'image.png'
    Image.new('RGB',(1920,1080)).save(p)
    caps=iter((140,190,140))
    app=NS(_RUN_SUMMARY={},get_stamina=Mock(),_capture_stamina_observation=Mock(),log=Mock(),wait=Mock(),
           goto_main_menu=Mock(),_maa_task_queue_running=lambda:True,shot=lambda name:str(p),
           ocr=lambda path:[('52',1222,277),(f'理智/{next(caps)}',1223,375)])
    with sanity.boundary(app):
        result=app._capture_stamina_observation('start')
    assert not result['verified'] and result['value'] is None
    app.goto_main_menu.assert_not_called()


def test_event_checkpoint_uses_live_limit_and_keeps_leading_digit_protection():
    def validate(anchor,stock,cap):
        farm=dict(sanity_remaining=anchor,updated_at=datetime.now().isoformat(),game_day='today')
        app=NS(get_active_event=lambda now:{'name':'x'},log=Mock(),_game_day_key=lambda now:'today',
               _load_event_progress=lambda:{'events':{'x':{'farm':farm}}})
        return sanity._checked(app,stock,cap)
    assert validate(14,114,175)==14
    assert validate(14,130,175) is None
    assert validate(277,278,320)==278
    assert validate(50,326,150)==326


def _native(kind, *, task=7, pid=41, uuid='same', **fields):
    payload=dict(taskchain='Fight',taskid=task,uuid=uuid,**fields)
    return f'[2026-01-01 12:00:00][INF][Px{pid}] x append_callback | {kind} '+json.dumps(payload)


@pytest.mark.parametrize('fault', ['none','other_error','wrong_pid','wrong_id','uuid_change','decline',
                                      'stop','error','changed_limit','stale','no_progress','late','unconfirmed','partial'])
def test_weekly_recovery_needs_direct_current_fight_proof(fault):
    from terminal_affairs_v1 import weekly_chain
    start=_native('TaskChainStart')
    name=_native('SubTaskError',first=['LastBattleStageName'],subtask='ProcessTask')
    def drop(n,cap=1800,**fields):
        return _native('SubTaskExtraInfo',what='StageDrops',details=dict(annihilation_weekly_process=[n,cap]),**fields)
    confirm=_native('TaskChainCompleted')
    log=[start,name,drop(370),drop(1800),confirm]
    if fault=='wrong_pid':log[3]=drop(1800,pid=99)
    if fault=='wrong_id':log[3]=drop(1800,task=6)
    if fault=='uuid_change':log[3]=drop(1800,uuid='other')
    if fault=='decline':log.insert(-1,drop(200))
    if fault=='stop':log[-1]=_native('TaskChainStopped')
    if fault=='error':log[-1]=_native('TaskChainError')
    if fault=='other_error':log.insert(-1,_native('SubTaskError',first=['BattleStartPre']))
    if fault=='changed_limit':log[3]=drop(1900,1900)
    if fault=='stale':log.extend([start,name,confirm])
    if fault=='no_progress':log=[start,name,confirm]
    if fault=='late':log=[start,drop(1800),name,confirm]
    if fault=='unconfirmed':log.pop()
    if fault=='partial':log[3]=drop(740)
    pair,details=weekly_chain('\n'.join(log))
    assert details['probe_recovered'] is (fault=='none')
    if fault=='none':assert pair==(1800,1800)
    if fault in ('stop','error','changed_limit','stale','no_progress','decline'):assert pair is None
    if fault in ('wrong_id','wrong_pid','uuid_change'):assert pair==(370,1800)
    if fault=='partial':assert pair==(740,1800)


def test_parse_split_limit_without_reusing_dates_or_rewards():
    assert sanity.labelled([('３２６',1210,264),('理智',1210,368),('／１８０',1260,371)],1920,1080)==(326,180)
    assert sanity.labelled([('326',1210,264),('理智',1210,368),('/180',1260,411)],1920,1080) is None
    assert not sanity.header_ratios([('合成玉',1570,41),('1800/1800',1740,45)])


@pytest.mark.parametrize('second,expected',[('77',77),('78',None)])
def test_home_digits_when_limit_changes(tmp_path,monkeypatch,second,expected):
    from PIL import Image
    import ocr_tolerance_v1
    path=tmp_path/'skin.png'
    Image.new('RGB',(1920,1080)).save(path)
    rows=[('理智/128',1223,369),('终端',1456,220),('任务',1294,888),
          ('仓库',1710,902),('基建',1510,882),('公开招募',1460,693)]
    app=NS(_RUN_SUMMARY={},shot=Mock(return_value=str(path)),ocr=lambda _:rows,
           get_stamina=lambda:None,log=Mock(),_ocr_engine=NS(text_recognizer=Mock()))
    replay=Mock(side_effect=[[('77',1210,261)],[(second,1210,261)]])
    monkeypatch.setattr(ocr_tolerance_v1,'line_items',replay)
    with sanity.boundary(app):
        assert app.get_stamina()==expected
        app.shot.assert_called_once()
        app._DAILY_ENVIRONMENT_READY=False
        assert app.get_stamina() is None
        app.shot.assert_called_once()

