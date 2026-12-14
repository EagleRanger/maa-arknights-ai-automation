"""Batch contract/state-machine replay: no game, network, DLL or account use."""
from datetime import datetime,timedelta,timezone
import json
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from ark_modules.core import Result
import paradox_batch_v1 as batch
import paradox_simulation_v1 as single


def target(i):return dict(stage=f'mem_test{i}_1',title=f'演练{i}',operator=f'测试{i}')


def detail(t,state):
    return [('悖论模拟',1736,130),(t['title'],1825,221),('开始模拟',1766,987),(state,177,1012)]


def setup_batch(tmp_path,monkeypatch,count=4,states=None):
    monkeypatch.setattr(batch,'retain_settlement',lambda frame,attempt:(str(frame),'fixture-frame'))
    resource=tmp_path/'resource';tile=resource/'Arknights-Tile-Pos';tile.mkdir(parents=True)
    ts=[target(i) for i in range(count)];chars={};overview={};ops=[]
    for i,t in enumerate(ts):
        ident=f'char_{100+i}_test{i}'
        chars[ident]=dict(name=t['operator'],profession='TANK')
        row=dict(stageId=t['stage'],code=t['stage'],name=t['title'],filename=f'{i}.json')
        overview[str(i)]=row;(tile/f'{i}.json').write_text('{}')
        ops.append(dict(id=ident,name=t['operator'],own=True,elite=2,level=90))
    (resource/'battle_data.json').write_text(json.dumps(dict(chars=chars)))
    (tile/'overview.json').write_text(json.dumps(overview))
    now=datetime(2026,11,28,9,tzinfo=timezone.utc)
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,
        _maa_install_root=lambda:tmp_path,_fetch_prts_json=Mock(),
        shot=lambda tag:tag,ocr=lambda frame:detail(app.current,'已完成模拟作战'),
        tap=Mock(),back=Mock(),wait=Mock(),swipe=Mock())
    session=SimpleNamespace(app=app,output=tmp_path/'out',now=lambda:now)
    ctx=SimpleNamespace(owner='test',deadline=(now+timedelta(hours=2)).isoformat())
    box=dict(account=dict(client='test',uid='12345678'),identity_evidence=['uid.png','uid2.png'],
             own_opers=ops,evidence='box.json')
    app.PKG='test';app.DEVICE='test-device'
    app._paradox_identity=(app._RUN_MUTEX_HANDLE,app.PKG,app.DEVICE,time.monotonic(),
                            dict(account=box['account'],identity_evidence=box['identity_evidence']))
    import receiver_box_v1
    monkeypatch.setattr(receiver_box_v1,'fresh_box',Mock(return_value=box))
    import module_inventory_v1
    table=dict(handbookStageData={op['id']:dict(charId=op['id'],stageId=t['stage'],stageGetTime=1608192000)
                                 for op,t in zip(ops,ts)})
    monkeypatch.setattr(module_inventory_v1,'load_game_table',Mock(return_value=(table,dict(source='test-same-client'))))
    def inspect(app,t,role,out,boundary):
        boundary.remaining();app.current=t
        return dict(state=(states or {}).get(t['stage'],'pending'),evidence=[t['stage']+'.png'])
    inspect_mock=Mock(side_effect=inspect);monkeypatch.setattr(batch,'inspect_target',inspect_mock)
    monkeypatch.setattr(batch,'fast_pending',lambda *args:dict(target=None,evidence=[]))
    monkeypatch.setattr(single,'find_job',Mock(side_effect=lambda t,*a,**kw:dict(id=1,stage=t['stage'],file='job.json')))
    native=Mock(return_value=dict(status='native_completed_effect_pending',kind='paradox',callbacks='native.json'))
    monkeypatch.setattr(single,'start_selected',native)
    return session,ctx,ts,native,inspect_mock,box


def test_three_means_three_different_real_settlements_not_all_clear(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch)
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.status=='succeeded'
    assert result.data['cleared_count']==3 and native.call_count==3
    assert len({r['target']['stage'] for r in result.data['clears']})==3
    assert result.data['all_clear_verified'] is False
    assert session.app._RUN_MUTEX_HANDLE==7
    assert 'box.json' in result.evidence and 'b' not in result.evidence
    assert all(call.kwargs['timeout']<=540 for call in native.call_args_list)


def test_all_enumerates_ownership_beyond_one_roster_page_and_skips_complete_locked(tmp_path,monkeypatch):
    states={target(0)['stage']:'completed',target(1)['stage']:'locked'}
    session,ctx,ts,native,inspect,_=setup_batch(tmp_path,monkeypatch,19,states)
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='succeeded' and result.data['all_clear_verified'] is True
    assert result.data['coverage']['expected']==19 and inspect.call_count==19
    assert native.call_count==17 and result.data['cleared_count']==17
    assert {r['reason'] for r in result.data['skipped']}=={'completed','locked'}


def test_fast_pending_three_avoids_scanning_completed_hundreds(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,_=setup_batch(tmp_path,monkeypatch,110)
    wanted=[ts[89],ts[70],ts[100]]
    def choose(app,maps,excluded):
        t=next(t for t in wanted if t['stage'] not in excluded);app.current=t
        return dict(target=t,state='pending',evidence=[t['stage']+'.png'])
    monkeypatch.setattr(batch,'fast_pending',choose)
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.status=='succeeded' and result.data['cleared_count']==3
    assert inspect.call_count==0 and native.call_count==3
    assert [c['target'] for c in result.data['clears']]==wanted
    import receiver_box_v1
    assert receiver_box_v1.fresh_box.call_count==0


def test_fast_pending_no_job_is_excluded_then_other_cards_clear(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,_=setup_batch(tmp_path,monkeypatch)
    excluded_seen=[]
    def choose(app,maps,excluded):
        excluded_seen.append(set(excluded))
        t=next(t for t in ts if t['stage'] not in excluded);app.current=t
        return dict(target=t,state='pending',evidence=[t['stage']+'.png'])
    monkeypatch.setattr(batch,'fast_pending',choose)
    monkeypatch.setattr(single,'find_job',lambda t,*a:None if t==ts[0] else dict(file='job.json'))
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.status=='succeeded' and result.data['cleared_count']==3
    assert inspect.call_count==0 and native.call_count==3
    assert all(ts[0]['stage'] in excluded for excluded in excluded_seen[1:])


def test_missing_job_is_explicit_but_later_operators_still_run(tmp_path,monkeypatch):
    session,ctx,ts,native,_,_=setup_batch(tmp_path,monkeypatch)
    monkeypatch.setattr(single,'find_job',lambda t,*a:None if t==ts[0] else dict(file='job.json'))
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='partial' and result.data['cleared_count']==3
    assert native.call_count==3 and not result.data['all_clear_verified']
    assert result.data['skipped'][0]['reason']=='no_exact_job'


def test_title_mismatch_or_generic_victory_cannot_count_or_submit_next(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,_=setup_batch(tmp_path,monkeypatch)
    session.app.ocr=lambda frame:[('MISSIONACCOMPLISHED',900,500)]
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='partial' and result.data['cleared_count']==0
    assert result.data['stop_reason']=='settlement_unverified'
    assert native.call_count==1 and inspect.call_count==1


def test_wrong_detail_stops_before_job_or_combat(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,_=setup_batch(tmp_path,monkeypatch)
    inspect.side_effect=None;inspect.return_value=dict(state='wrong_detail',evidence=['wrong.png'])
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.data['stop_reason']=='detail_or_navigation_unverified'
    assert native.call_count==0 and not result.data['all_clear_verified']


def test_duplicate_inventory_and_previous_clear_not_replayed(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch)
    box['own_opers'].append(dict(box['own_opers'][0]))
    prev=Result('succeeded','old',('old.png',),dict(account=box['account'],target=ts[0],native=dict(kind='paradox',
        status='native_completed_effect_pending',callbacks='old.json')))
    result=batch.batch_module(session,dict(scope='all'),ctx,{'old':prev},None)
    assert native.call_count==3 and result.data['cleared_count']==3
    assert result.data['skipped'][0]['reason']=='previous_verified_clear'


def test_empty_or_incomplete_operbox_never_reports_all_clear(tmp_path,monkeypatch):
    session,ctx,ts,native,_,box=setup_batch(tmp_path,monkeypatch)
    box['own_opers']=[]
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='partial' and native.call_count==0 and not result.data['all_clear_verified']


def test_unmapped_resource_prevents_account_wide_claim(tmp_path,monkeypatch):
    session,ctx,ts,native,_,box=setup_batch(tmp_path,monkeypatch)
    path=tmp_path/'resource/Arknights-Tile-Pos/overview.json'
    data=json.loads(path.read_text());data['unknown']=dict(stageId='mem_missing_1');path.write_text(json.dumps(data))
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='partial' and result.data['cleared_count']==4
    assert 'catalogue_stage_unresolved:mem_missing_1' in result.data['coverage']['issues']


def test_deadline_before_inventory_or_lost_owner_never_submits(tmp_path,monkeypatch):
    session,ctx,ts,native,_,_=setup_batch(tmp_path,monkeypatch)
    ctx.deadline=session.now().isoformat()
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.data['stop_reason']=='paradox_batch_deadline' and native.call_count==0
    assert result.data['cleared_count']==0


def test_owner_checked_before_each_native_step(tmp_path,monkeypatch):
    session,ctx,ts,native,_,_=setup_batch(tmp_path,monkeypatch)
    boundary=batch.Boundary(session,ctx)
    session.app._RUN_MUTEX_HANDLE=8
    with pytest.raises(RuntimeError):boundary.remaining()


@pytest.mark.parametrize('inputs',[dict(scope='all',max_clears=True),dict(scope='all',max_clears=0),
                                   dict(scope='one',max_clears=3),dict(operator='测试0')])
def test_invalid_input_rejected(inputs):
    with pytest.raises(ValueError):batch.options(inputs)


def test_default_one_signature_is_preserved(tmp_path,monkeypatch):
    session,ctx,ts,_,_,_=setup_batch(tmp_path,monkeypatch)
    handler=Mock(return_value='one');monkeypatch.setattr(single,'one_module',handler)
    assert batch.batch_module(session,{},ctx,{},None)=='one'
    assert handler.call_args.args[1]=={}




def test_start_button_alone_or_conflicting_markers_not_pending():
    t=target(0)
    assert batch.detail_state(detail(t,''),t)=='unknown'
    assert batch.detail_state(detail(t,'已完成模拟作战')+[('可开始模拟作战',180,1012)],t)=='unknown'
    assert batch.detail_state([(t['operator'],180,750),('未解锁',1800,800)],t)=='wrong_detail'


def test_real_inspect_chain_only_requests_readonly_navigation(tmp_path,monkeypatch):
    import maa_utility_custom_v1
    import operator_readonly_locator_v1
    import operator_home_labels_v1
    session,ctx,ts,native,_,_=setup_batch(tmp_path,monkeypatch)
    app=session.app;t=ts[0]
    monkeypatch.undo()
    frames=dict(paradox_return_home_boundary=[('HOME',1,1)],paradox_batch_home=[('HOME',1,1)],
                paradox_batch_profile=[(t['operator'],180,750)],
                paradox_batch_detail=detail(t,'可开始模拟作战'))
    app.goto_main_menu=Mock(return_value=True);app.ocr=frames.__getitem__
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    loc=Mock(return_value=dict(status='operator_page_located',evidence='loc.json'))
    monkeypatch.setattr(operator_readonly_locator_v1,'run',loc)
    submit=Mock(return_value=dict(status='native_completed_effect_pending',callbacks='open.json'))
    monkeypatch.setattr(maa_utility_custom_v1,'_submit',submit)
    row=batch.inspect_target(app,t,'Tank',tmp_path/'inspect',batch.Boundary(session,ctx))
    assert row['state']=='pending'
    assert submit.call_args.args[1]=='Custom'
    assert submit.call_args.args[2]==dict(task_names=['OperParadoxBegin'])
    assert not any('Fight' in str(c) or 'ChooseSkill' in str(c) for c in submit.call_args_list)
    assert loc.call_args.args[1:3]==(t['operator'],'Tank')


def setup_named(tmp_path,monkeypatch,*,state='locked',elite=0,level=20,required_elite='2',required_level='1'):
    import module_inventory_v1
    import operator_threshold_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,1)
    owned=box['own_opers'][0];owned.update(elite=elite,level=level)
    record=dict(charId=owned['id'],stageId=ts[0]['stage'],name=ts[0]['title'],stageGetTime=1608192000,
                unlockParam=[dict(unlockType='AWAKE',unlockParam1=required_elite,unlockParam2=required_level,unlockParam3=None)])
    table=dict(handbookStageData={owned['id']:record})
    monkeypatch.setattr(module_inventory_v1,'load_game_table',Mock(return_value=(table,dict(source='public',sha256='abc'))))
    app=session.app
    def observe(app,t,*args):
        app.current=t
        return dict(state=state if inspect.call_count==1 else 'pending',evidence=['detail.png'])
    inspect.side_effect=observe
    after=dict(account=box['account'],operator=dict(owned,elite=int(required_elite),level=int(required_level)),
               identity_evidence=['after_uid.png'],evidence='after_box.json')
    ensure=Mock(return_value=dict(status='threshold_verified',after=after))
    monkeypatch.setattr(operator_threshold_v1,'ensure_threshold',ensure)
    return session,ctx,ts[0],native,inspect,box,record,ensure


def test_named_uses_paradox_e2_level1_not_module_50_or_60(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,box,record,ensure=setup_named(tmp_path,monkeypatch)
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='succeeded' and result.data['prepared'] and result.data['cleared_count']==1
    assert ensure.call_args.args[1:5]==(t['operator'],'Tank',2,1)
    assert ensure.call_args.kwargs['expected_account']==box['account']
    assert callable(ensure.call_args.kwargs['remaining'])
    permission=ensure.call_args.kwargs['spend_authorization']
    assert permission['operator_id']==box['own_opers'][0]['id']
    assert permission['purpose']=='paradox_prerequisite'
    assert permission['source']=='paradox --operator --prepare: '+t['stage']
    assert inspect.call_count==2 and native.call_count==1


def test_named_completed_never_develops_or_fights_even_if_box_would_need_levels(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch,state='completed')
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='succeeded' and result.data['already_completed']
    assert ensure.call_count==0 and native.call_count==0 and result.data['cleared_count']==0


def test_named_currently_pending_and_threshold_met_does_not_invest(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch,state='pending',elite=2,level=1)
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='succeeded' and not result.data['prepared']
    assert ensure.call_count==0 and native.call_count==1


def test_named_no_job_does_not_invest(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    monkeypatch.setattr(single,'find_job',lambda *a:None)
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.data['stop_reason']=='no_exact_job_no_development'
    assert ensure.call_count==0 and native.call_count==0


@pytest.mark.parametrize('change',[
    dict(unlockParam=[]),dict(unlockParam=[dict(unlockType='TRUST',unlockParam1='200')]),
    dict(unlockParam=[dict(unlockType='AWAKE',unlockParam1='2',unlockParam2='1'),dict(unlockType='TRUST')]),
    dict(unlockParam=[dict(unlockType='AWAKE',unlockParam1='2',unlockParam2='1',unlockParam3='extra')]),
    dict(stageGetTime=9999999999),dict(stageId='mem_other_1'),dict(stageGetTime=None)])
def test_named_unresolved_or_unreleased_requirement_never_invests(tmp_path,monkeypatch,change):
    session,ctx,t,native,inspect,_,record,ensure=setup_named(tmp_path,monkeypatch)
    record.update(change)
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='partial' and ensure.call_count==0 and native.call_count==0


def test_named_unverified_preparation_never_fights(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    ensure.return_value=dict(status='level_adapter_unverified')
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.data['stop_reason']=='threshold_preparation_not_verified' and native.call_count==0
    assert result.data['cleared_count']==0


def test_named_wrong_operator_after_preparation_never_fights(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    ensure.return_value['after']['operator']['name']='另一人'
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.data['stop_reason']=='threshold_preparation_not_verified' and native.call_count==0


def test_named_rechecks_same_map_after_threshold(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    inspect.side_effect=[dict(state='locked',evidence=['locked.png']),dict(state='wrong_detail',evidence=['wrong.png'])]
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.data['stop_reason']=='same_operator_stage_not_pending_after_preparation'
    assert ensure.call_count==1 and native.call_count==0


def test_named_below_unique_awake_and_bound_own_profile_can_prepare(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    def observe(app,t,*args):
        app.current=t
        return (dict(state='wrong_detail',scene_kind='same_operator_profile',recoverable=True,evidence=['own_profile.png'])
                if inspect.call_count==1 else dict(state='pending',evidence=['pending.png']))
    inspect.side_effect=observe
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='succeeded' and ensure.call_count==1 and native.call_count==1
    assert result.data['lock_evidence']=='fresh_box_below_unique_awake_and_same_operator_profile'


@pytest.mark.parametrize('state',['wrong_detail','unknown'])
def test_named_other_stage_or_unknown_scene_does_not_use_generic_recoverable_fallback(tmp_path,monkeypatch,state):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch)
    inspect.side_effect=None
    inspect.return_value=dict(state=state,scene_kind='detail_or_unknown',recoverable=True,evidence=['other.png'])
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.data['stop_reason']=='preparation_current_scene_or_completion_unverified'
    assert ensure.call_count==0 and native.call_count==0


@pytest.mark.parametrize('scene,expected',[
    ('own_profile','same_operator_profile'),('other_stage','detail_or_unknown'),('other_profile','detail_or_unknown')])
def test_real_inspector_distinguishes_own_locked_profile_from_real_wrong_details(tmp_path,monkeypatch,scene,expected):
    import maa_utility_custom_v1
    import operator_readonly_locator_v1
    import operator_home_labels_v1
    session,ctx,ts,_,_,_=setup_batch(tmp_path,monkeypatch,1)
    app=session.app;t=ts[0];monkeypatch.undo()
    result_rows=([(t['operator'],180,750)] if scene=='own_profile' else
                 detail(target(99),'可开始模拟作战') if scene=='other_stage' else [('另一人',180,750)])
    frames=dict(paradox_return_home_boundary=[('HOME',1,1)],paradox_batch_home=[('HOME',1,1)],paradox_batch_profile=[(t['operator'],180,750)],
                paradox_batch_detail=result_rows)
    app.goto_main_menu=Mock(return_value=True);app.ocr=frames.__getitem__
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    monkeypatch.setattr(operator_readonly_locator_v1,'run',Mock(return_value=dict(status='operator_page_located',evidence='loc.json')))
    monkeypatch.setattr(maa_utility_custom_v1,'_submit',Mock(return_value=dict(callbacks='open.json')))
    row=batch.inspect_target(app,t,'Tank',tmp_path/'inspect',batch.Boundary(session,ctx))
    assert row['scene_kind']==expected
    if scene!='own_profile':assert row['recoverable'] is False


@pytest.mark.parametrize('elite,level',[('0','30'),('1','55'),('2','1')])
def test_real_game_awake_threshold_shapes_are_not_module_requirements(elite,level):
    t=target(0)
    data=dict(handbookStageData={'char_100_test0':dict(charId='char_100_test0',stageId=t['stage'],name=t['title'],
          stageGetTime=1608192000,unlockParam=[dict(unlockType='AWAKE',unlockParam1=elite,unlockParam2=level,unlockParam3=None)])})
    req=batch.named_requirement(data,'char_100_test0',t,1700000000)
    assert (req['required_elite'],req['required_level'])==(int(elite),int(level))


# Real PP-OCRv6-small rows replayed offline from the g failure's saved images:
G_ARCHIVE=[('+',1242,291),('+',1242,526),('0',1240,678),('SUPPORTER',120,674),
    ('辅助四',162,722),('十',1242,758),('Civilight Eterna',204,801),('魔王',160,887),
    ('+',1242,990),('Chuzenji',264,1026),('季冠霖',686,1024)]
G_ROSTER=[('182',990,60),('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50),('职业≡',1861,59),
    ('口',1421,127),('★★★★★★',154,152),('口',463,129),('*',619,150),('55',1280,488),('55',1758,488),
    ('40',84,492),('50',802,492),('80',1518,492),('未通过',132,546),('未通过',372,546),('君者',444,540),
    ('0未通过',593,546),('瑟琳',684,540),('0未通过',833,546),('炎熔',924,540),('未通过',1088,546),
    ('未通过',1328,546),('收鱼',1408,540),('未解锁',1568,546),('未解锁',1806,546),('同夜',1884,542),
    ('****',382,628),('★*',1090,629),('**',1340,629),('40',84,971),('60',324,972),('50',562,970),
    ('35',800,970),('LV',1038,950),('80',1278,970),('60',1520,972),('45',1759,970),('未通过',132,1024),
    ('妮芙',208,1018),('未通过',370,1024),('松桐',452,1020),('O',551,1024),('未通过',608,1023),('空盒',682,1020),
    ('未通过',844,1023),('未通过',1088,1024),('0',1268,1024),('未解锁',1325,1024),('未解锁',1567,1024),
    ('黑键',1643,1018),('未解锁',1805,1024),('止颂',1885,1021)]
MAGIC=dict(stage='mem_cetsyr_1',title='一段未完演练',operator='魔王')


def test_real_g_settlement_archive_roster_continues_without_home(monkeypatch):
    next_target=target(9);frames=[detail(MAGIC,'已完成模拟作战'),G_ARCHIVE,G_ROSTER,detail(next_target,'可开始模拟作战')]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda frame:frame,back=Mock(),tap=Mock(),wait=Mock(),goto_main_menu=Mock())
    discover=Mock(return_value=dict(target=next_target,evidence=[]))
    monkeypatch.setattr(single,'discover_one',discover)
    found=batch.fast_pending(app,{MAGIC['stage']:MAGIC,next_target['stage']:next_target},{MAGIC['stage']})
    assert found['target']==next_target and found['state']=='pending'
    assert app.back.call_count==1 and app.tap.call_args.args==(70,60)
    assert app.goto_main_menu.call_count==0
    assert discover.call_args.kwargs['exclude']=={MAGIC['stage']}


def test_real_g_archive_cannot_return_through_another_operator(monkeypatch):
    other=dict(stage='mem_other_1',title='另一关',operator='另一人')
    archive=[('另一人' if text=='魔王' else text,x,y) for text,x,y in G_ARCHIVE]
    frames=[detail(MAGIC,'已完成模拟作战'),archive]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,back=Mock(),tap=Mock(),wait=Mock())
    discover=Mock();monkeypatch.setattr(single,'discover_one',discover)
    row=batch.fast_pending(app,{MAGIC['stage']:MAGIC,other['stage']:other},{MAGIC['stage']})
    assert row['reason']=='paradox_return_scene_unverified' and app.back.call_count==1
    assert app.tap.call_count==0 and discover.call_count==0


def test_real_g_expanded_roster_is_not_home_but_has_safe_home_exit(monkeypatch):
    import operator_home_labels_v1
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    frames=[G_ROSTER,[('HOME',1,1)]]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),wait=Mock(),goto_main_menu=Mock())
    assert single.paradox_roster(G_ROSTER)
    assert (593,546) in single.sorted_roster(G_ROSTER)['cards']  # The real 0 decoration.
    assert batch.return_home_known(app,MAGIC,{MAGIC['stage']:MAGIC}) is True
    assert app.tap.call_args.args==(70,60) and app.goto_main_menu.call_count==0


def test_partial_batch_retains_verified_person_and_limit_means_new_remaining(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,3)
    native_proof=dict(kind='paradox',status='native_completed_effect_pending',timed_out=False,callbacks='old.json')
    old=Result('partial','one done',('old.png',),dict(account=box['account'],
        clears=[dict(target=ts[0],verified=True,native=native_proof,evidence='old.png')]))
    result=batch.batch_module(session,dict(scope='all',max_clears=2),ctx,{'old':old},None)
    assert result.status=='succeeded' and result.data['cleared_count']==2
    assert result.data['retained_clear_count']==1 and result.data['retained_clear_stages']==[ts[0]['stage']]
    assert native.call_count==2 and all(c['target']!=ts[0] for c in result.data['clears'])


@pytest.mark.parametrize('bad',['unverified','missing_native','missing_evidence','wrong_account','missing_account','wrong_target','native_timeout'])
def test_partial_does_not_retain_unproven_or_other_account_rows(tmp_path,monkeypatch,bad):
    session,ctx,ts,_,_,box=setup_batch(tmp_path,monkeypatch,1)
    row=dict(target=ts[0],verified=True,evidence='old.png',native=dict(kind='paradox',
        status='native_completed_effect_pending',timed_out=False,callbacks='old.json'))
    account=box['account']
    if bad=='unverified':row['verified']=False
    if bad=='missing_native':row.pop('native')
    if bad=='missing_evidence':row.pop('evidence')
    if bad=='wrong_account':account=dict(uid='other',client='test')
    if bad=='missing_account':account=None
    if bad=='wrong_target':row['target']=dict(ts[0],operator='另一人')
    if bad=='native_timeout':row['native']['timed_out']=True
    old=Result('partial','old',('old.png',),dict(account=account,clears=[row]))
    assert batch.retained_clears({'old':old},box['account'],{ts[0]['stage']:ts[0]})==set()


def failed_native(tmp_path,serial=0):
    def event(msg,task=None,what=None,result=None):
        env=dict(taskchain='ParadoxCopilot',taskid=2)
        if task:env.update(subtask='ProcessTask',details=dict(task=task,result=result or {}))
        if what:env.update(subtask='BattleProcessTask',what=what,details=dict(action='Deploy',target='干员'))
        if msg==3:env['finished_tasks']=[2]
        return dict(msg=msg,details=env,at=serial)
    events=[event(20002,'BattleStartSimulation'),event(20003,what='CopilotAction'),
            event(20002,'FightMissionFailed-Bypass',result=dict(text='任务失败',score=.999177)),
            event(20002,'EndOfAction-Bypass'),event(10002),event(3)]
    path=tmp_path/f'failure_callbacks_{serial}.json';path.write_text(json.dumps(events))
    return dict(kind='paradox',status='native_completed_effect_pending',timed_out=False,taskid=2,callbacks=str(path))




@pytest.mark.parametrize('change',['no_battle','low_score','wrong_taskid','wrong_order','no_completion'])
def test_native_failure_requires_ordered_battle_loss_and_same_completed_task(tmp_path,change):
    native=failed_native(tmp_path);path=Path(native['callbacks']);events=json.loads(path.read_text())
    if change=='no_battle':events.pop(1)
    if change=='low_score':events[2]['details']['details']['result']['score']=.3
    if change=='wrong_taskid':native['taskid']=99
    if change=='wrong_order':events[1],events[2]=events[2],events[1]
    if change=='no_completion':events.pop()
    path.write_text(json.dumps(events))
    assert single.native_outcome(native)['status']=='native_effect_unknown'


def test_batch_retries_same_target_then_gets_three_real_clears(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,4)
    fail=failed_native(tmp_path);seen=[]
    def submit(app,t,*args,**kwargs):
        seen.append(t['stage']);app.failed=(len(seen)==1)
        return fail if app.failed else dict(kind='paradox',status='native_completed_effect_pending',callbacks='ok.json')
    native.side_effect=submit
    session.app.ocr=lambda frame:detail(session.app.current,'可开始模拟作战' if session.app.failed else '已完成模拟作战')
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.status=='succeeded' and result.data['cleared_count']==3
    assert native.call_count==4 and len(set(seen))==3 and seen[0]==seen[1]
    assert result.data['losses'][0]['reason']=='verified_native_loss' and not result.data['unknown']


def test_old_partial_is_one_loss_and_targeted_retry_only_uses_its_map(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,3)
    fail=failed_native(tmp_path)
    row=dict(target=ts[0],job=dict(stage=ts[0]['stage'],id=106719),native=fail)
    previous=Result('partial','old unknown',('old.png',),dict(account=box['account'],
        stop_reason='settlement_unverified',in_flight=row,unknown=[dict(row,reason='settlement_unverified')]))
    result=batch.batch_module(session,dict(scope='one',retry_stage=ts[0]['stage']),ctx,{'h':previous,'copy':previous},None)
    assert result.status=='succeeded' and native.call_count==1
    assert result.data['retained_native_failed_stages']==[ts[0]['stage']]
    assert [c['target'] for c in result.data['clears']]==ts[:1]
    assert result.data['retry_budget'][ts[0]['stage']]['remaining']==4
    assert len(result.data['losses'])==1 and inspect.call_count==1
    retained,_=batch.retained_attempts({'latest':result},box['account'],{t['stage']:t for t in ts})
    assert len(retained[ts[0]['stage']])==1


def test_default_single_stops_after_five_verified_losses(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,1)
    native.side_effect=[failed_native(tmp_path,i) for i in range(5)]
    session.app.ocr=lambda frame:detail(ts[0],'可开始模拟作战')
    result=single.one_module(session,{},ctx,{},None)
    assert result.status=='partial' and result.data['native_outcome']['status']=='native_failed'
    assert result.data['retry_budget'][ts[0]['stage']]['remaining']==0
    assert native.call_count==5 and len(result.data['losses'])==5


def test_unknown_after_verified_loss_never_retries_or_resets_budget(tmp_path,monkeypatch):
    session,ctx,ts,native,_,box=setup_batch(tmp_path,monkeypatch,1)
    submit=[failed_native(tmp_path),dict(kind='paradox',status='native_unverified',timed_out=True,taskid=2)]
    native.side_effect=submit;session.app.ocr=lambda frame:detail(ts[0],'可开始模拟作战')
    result=batch.batch_module(session,dict(scope='one'),ctx,{},None)
    assert result.data['stop_reason']=='settlement_unverified' and native.call_count==2
    assert result.data['retry_budget'][ts[0]['stage']]['remaining']==4
    next_result=batch.batch_module(session,dict(retry_stage=ts[0]['stage']),ctx,{'orig':result},None)
    assert next_result.data['stop_reason']=='previous_native_effect_unverified'
    assert native.call_count==2


def test_receiver_new_output_reuses_same_account_budget_without_explicit_previous(tmp_path,monkeypatch):
    session,ctx,ts,native,_,_=setup_batch(tmp_path,monkeypatch,1)
    t=ts[0];session.app.BASE=tmp_path
    session.output=tmp_path/'outputs'/'goal-first'/'modules'
    native.side_effect=[failed_native(tmp_path,i) for i in range(5)]
    session.app.ocr=lambda frame:detail(t,'可开始模拟作战')
    first=batch.batch_module(session,dict(scope='one'),ctx,{},None)
    assert first.status=='partial' and native.call_count==5
    session.output=tmp_path/'outputs'/'goal-new'/'modules'
    second=batch.batch_module(session,dict(scope='one',retry_stage=t['stage']),ctx,{},None)
    assert second.data['stop_reason']=='verified_loss_budget_exhausted' and native.call_count==5
    assert second.data['retry_budget'][t['stage']]['verified_losses']==5


def test_targeted_retry_unproven_previous_never_uses_another_target(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,2)
    fail=failed_native(tmp_path)
    row=dict(target=ts[0],job=dict(stage=ts[0]['stage'],id=106719),native=fail)
    previous=Result('partial','wrong uid',('old.png',),dict(account=dict(client='test',uid='99999999'),in_flight=row))
    result=batch.batch_module(session,dict(retry_stage=ts[0]['stage']),ctx,{'other':previous},None)
    assert result.data['stop_reason']=='retry_stage_prior_loss_unverified'
    assert native.call_count==inspect.call_count==0


def test_named_pending_uses_same_retry_policy_and_does_not_retrain(tmp_path,monkeypatch):
    session,ctx,t,native,inspect,_,_,ensure=setup_named(tmp_path,monkeypatch,state='pending',elite=2,level=1)
    native.side_effect=[failed_native(tmp_path),dict(kind='paradox',status='native_completed_effect_pending',callbacks='ok.json')]
    session.app.ocr=lambda frame:detail(t,'可开始模拟作战' if frame.endswith('_loss_return') else '已完成模拟作战')
    result=batch.named_module(session,dict(operator=t['operator'],prepare=True),ctx,{},None)
    assert result.status=='succeeded' and native.call_count==2
    assert inspect.call_count==1 and ensure.call_count==0
    assert result.data['retry_budget'][t['stage']]['remaining']==4


def test_rotation_checks_exact_candidates_prefers_unused_then_reuses(tmp_path):
    t=target(1)
    def row(i,stage=None):
        return dict(id=i,available=True,uploader='自在道爷' if i==1 else 'other',
            content=json.dumps(dict(stage_name=stage or t['stage'],actions=[dict(type='Deploy')])))
    search=[row(1),row(2),row(2),row(3)]
    downloaded={1:row(1),2:row(2),3:row(3,'mem_wrong_1')}
    def fetch(url):
        return dict(status_code=200,data=dict(data=search) if '/query?' in url else downloaded[int(url.split('/')[-1])])
    first=single.find_job(t,tmp_path,fetch);assert first['id']==1
    second=single.find_job(t,tmp_path,fetch,losses=[dict(job=first)]);assert second['id']==2
    assert single.find_job(t,tmp_path,fetch,losses=[dict(job=first),dict(job=second)])['id']==1
    search.clear()
    assert single.find_job(t,tmp_path,fetch,losses=[dict(job=first)])['id']==1

    def paged(url):
        if '/query?' not in url:return fetch(url)
        page1='page=1&' in url
        return dict(status_code=200,data=dict(has_next=page1,data=[row(1 if page1 else 2)]))
    assert single.find_job(t,tmp_path,paged,losses=[dict(job=first)])['id']==2


# Real i failure rows, replayed through the same independent v6 reader.
I_FLAME=dict(stage='mem_flamtl_1',title='黑夜中的烛火',operator='焰尾')
I_DETAIL=[('悖论模拟',1736,130),('黑夜中的烛火',1764,220),
    ('所有人都知道，焰尾骑士的倚仗是速度',1638,288),('与敏捷，没有多少人能在这方面胜过她。',1640,326),
    ('所有人都知道，焰尾骑士的招牌是思想',1637,364),('与笑容，鲜少有人不为她所动。',1592,402),
    ('这就是焰尾骑士，熊熊燃烧的焰尾骑士。',1640,440),('敌方情报',1495,758),('地图',1701,758),
    ('Flametail',136,800),('a●CCT',1796,774),('焰尾',158,886),('报酬',1496,976),('开始模拟',1766,987),
    ('可开始模拟作战',178,1013),('200',1484,1008)]
I_ARCHIVE=[('+',1242,292),('十',1242,526),('VANGUARD',116,673),('©。',1239,678),('先锋',132,720),
    ('十',1242,760),('Flametail',136,800),('焰尾',162,886),('十',1242,991),('NoriZC',264,1024),('苏婉',686,1024)]
J_PROFILE=[('口',862,49),('40',1395,211),('EXP',1504,201),('64/5069',1544,220),('190',1492,278),
    ('属性',71,381),('精英化',1521,398),('潜能',1816,400),('+1813',81,430),('慢',260,431),('MAX',1531,436),
    ('十',1828,443),('X558',72,476),('13',280,476),('348',73,519),('2',272,522),('0',72,566),('中等',290,564),
    ('RANK 7',1796,554),('信赖值',102,618),('200%',556,618),('1926403419',1533,615),('专精',1779,605),
    ('x',140,670),('Flametail',136,707),('焰尾',162,802),('STAGE -',1796,820),('尖兵',1458,852),
    ('ORIGINAL',1664,870),('管理十',1798,871),('近战位',500,911),('费用回复',499,960),('前锋剑术',1392,958),
    ('红松骑士团团长',1576,957),('生存',499,998),('攻击范围',282,1006)]


def test_real_i_discover_excluded_returns_via_archive_then_uses_new_card_coordinates():
    nxt=target(5)
    old=[('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50),('未通过',132,546),('0未通过',372,546)]
    fresh=[('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50),('未通过',138,546),('0未通过',389,547)]
    frames=[old,I_DETAIL,I_ARCHIVE,fresh,fresh,detail(nxt,'可开始模拟作战')]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    choice=single.discover_one(app,{I_FLAME['stage']:I_FLAME,nxt['stage']:nxt},exclude={I_FLAME['stage']})
    assert choice['target']==nxt and choice['point']==(389,547)
    assert [c.args for c in app.tap.call_args_list]==[(132,546),(70,60),(389,547)]
    assert app.back.call_count==1


def test_same_owner_direct_resume_from_real_i_archive_is_one_verified_back():
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:G_ROSTER,ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    row=batch.return_to_roster(app,{I_FLAME['stage']:I_FLAME},expected=I_FLAME,
                               excluded={I_FLAME['stage']},rows=I_ARCHIVE)
    assert row['status']=='roster' and row['rows']==G_ROSTER
    assert app.tap.call_args.args==(70,60) and app.back.call_count==0


def test_real_j_full_detail_archive_attribute_roster_four_layers_end_at_real_list():
    frames=[I_ARCHIVE,J_PROFILE,G_ROSTER]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    row=batch.return_to_roster(app,{I_FLAME['stage']:I_FLAME},expected=I_FLAME,
                               excluded={I_FLAME['stage']},rows=I_DETAIL)
    assert row['status']=='roster' and row['rows']==G_ROSTER and not frames
    assert app.back.call_count==1 and [c.args for c in app.tap.call_args_list]==[(70,60),(70,60)]


def test_real_j_attribute_without_trust_ocr_uses_exp_level_elite_skills():
    rows=[(t,x,y) for t,x,y in J_PROFILE if t not in ('信赖值','属性','管理十')]
    assert batch.profile_target(rows,{I_FLAME['stage']:I_FLAME})==I_FLAME
    rows=[(t,x,y) for t,x,y in rows if t!='EXP']
    assert batch.profile_target(rows,{I_FLAME['stage']:I_FLAME}) is None


def test_real_j_wrong_person_attribute_stops_before_back():
    frames=[I_ARCHIVE,[('魔王' if t=='焰尾' else t,x,y) for t,x,y in J_PROFILE]]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    row=batch.return_to_roster(app,{I_FLAME['stage']:I_FLAME,MAGIC['stage']:MAGIC},expected=I_FLAME,
                               excluded={I_FLAME['stage']},rows=I_DETAIL)
    assert row['reason']=='paradox_return_scene_unverified'
    assert app.back.call_count==1 and app.tap.call_count==1


def test_archive_back_can_leave_unambiguous_attribute_layout_with_unreadable_name_only():
    frame=[('妮关',151,804),('属性',72,381),('精英化',1520,398),('信赖值',100,617),('管理十',1798,870)]
    frames=[I_ARCHIVE,frame,G_ROSTER]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    maps={I_FLAME['stage']:I_FLAME}
    assert batch.return_to_roster(app,maps,expected=I_FLAME,excluded=set(maps),rows=I_DETAIL)['status']=='roster'
    assert app.tap.call_count==2
    assert batch.return_to_roster(app,maps,expected=I_FLAME,rows=frame)['reason']=='paradox_return_scene_unverified'


def test_real_j_discover_exclusion_four_layers_then_current_next_card():
    nxt=target(5)
    old=[('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50),('未通过',132,546),('0未通过',372,546)]
    fresh=[('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50),('未通过',137,546),('0未通过',389,547)]
    frames=[old,I_DETAIL,I_ARCHIVE,J_PROFILE,fresh,fresh,detail(nxt,'可开始模拟作战')]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    choice=single.discover_one(app,{I_FLAME['stage']:I_FLAME,nxt['stage']:nxt},exclude={I_FLAME['stage']})
    assert choice['target']==nxt and choice['point']==(389,547) and not frames
    assert [c.args for c in app.tap.call_args_list]==[(132,546),(70,60),(70,60),(389,547)]


@pytest.mark.parametrize('excluded_kind',['verified','failed','both'])
def test_full_batch_real_discovery_skips_retained_classes_then_only_fights_next(tmp_path,monkeypatch,excluded_kind):
    actual_fast=batch.fast_pending
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,3)
    monkeypatch.setattr(batch,'fast_pending',actual_fast)
    app=session.app;app.scene='roster';app.selected=None;app.tick=0;app.POS_BACK=(70,60)
    prev={};blocked=set()
    if excluded_kind in ('verified','both'):
        prev['clear']=Result('partial','one passed',('clear.png',),dict(account=box['account'],clears=[dict(
            target=ts[0],verified=True,evidence='clear.png',native=dict(kind='paradox',status='native_completed_effect_pending',
            callbacks='clear.json'))]));blocked.add(0)
    if excluded_kind in ('failed','both'):
        prev['failed']=Result('partial','five old losses',('fail.png',),dict(account=box['account'],losses=[dict(
            target=ts[1],job=dict(stage=ts[1]['stage']),native=failed_native(tmp_path,i)) for i in range(5)]));blocked.add(1)
    # Put the proven excluded targets before the fresh eligible target.
    order=sorted(blocked)+[i for i in range(3) if i not in blocked]
    def shot(tag):app.tick+=1;return (tag,app.scene,app.selected,app.tick)
    def rows(frame):
        tag,scene,selected,tick=frame
        if scene=='roster':
            return [('等级',1308,58),('稀有度',1454,57),('悖论模拟',1602,50)]+[
                ('未通过',132+240*i+(tick%3),546) for i in range(3)]
        if scene=='archive':
            return [('SUPPORTER',120,674),('Operator English',204,801),(ts[selected]['operator'],160,887),
                    ('Artist',264,1026),('声优',686,1024)]
        return detail(ts[selected],'已完成模拟作战' if tag=='paradox_batch_settlement' else '可开始模拟作战')
    def tap(x,y):
        if x==70:app.scene='roster';return
        slot=round((x-132)/240);app.selected=order[slot];app.scene='detail'
    app.shot=shot;app.ocr=rows;app.tap=Mock(side_effect=tap)
    app.back=Mock(side_effect=lambda:setattr(app,'scene','archive'))
    app.goto_main_menu=Mock(side_effect=AssertionError('must not go home'))
    result=batch.batch_module(session,dict(scope='all',max_clears=1),ctx,prev,None)
    assert result.status=='succeeded' and result.data['cleared_count']==1
    assert native.call_count==1 and inspect.call_count==0
    assert result.data['clears'][0]['target']==ts[order[len(blocked)]]
    assert app.goto_main_menu.call_count==0


def test_limit_three_live_pending_succeeds_when_full_operbox_is_broken(tmp_path,monkeypatch):
    import receiver_box_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,3)
    receiver_box_v1.fresh_box.side_effect=RuntimeError('full box must not be called')
    def choose(app,maps,excluded):
        t=next(t for t in ts if t['stage'] not in excluded);app.current=t
        return dict(target=t,state='pending',evidence=['real_pending_'+t['stage']+'.png'])
    monkeypatch.setattr(batch,'fast_pending',choose)
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.status=='succeeded' and result.data['cleared_count']==3
    assert receiver_box_v1.fresh_box.call_count==0 and inspect.call_count==0 and native.call_count==3
    assert result.data['coverage']['source']=='live_pending_cards_no_operbox'
    assert result.data['coverage']['complete'] is False and not result.data['all_clear_verified']
    import module_inventory_v1
    assert module_inventory_v1.load_game_table.call_count==0


@pytest.mark.parametrize('mismatch',['owner','client','device','expired','duplicate_frames'])
def test_sample_identity_never_borrows_invalid_cached_uid(tmp_path,monkeypatch,mismatch):
    import receiver_box_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,3)
    app=session.app
    if mismatch=='owner':app._RUN_MUTEX_HANDLE=8
    if mismatch=='client':app.PKG='other-client'
    if mismatch=='device':app.DEVICE='other-device'
    if mismatch=='expired':
        c=app._paradox_identity;app._paradox_identity=(*c[:3],time.monotonic()-1900,c[4])
    if mismatch=='duplicate_frames':app._paradox_identity[4]['identity_evidence']=['same.png','same.png']
    app.shot=lambda tag:'unknown';app.ocr=lambda frame:[('UNKNOWN',900,500)]
    app.goto_main_menu=Mock(side_effect=AssertionError('no generic long navigation'))
    result=batch.batch_module(session,dict(scope='all',max_clears=3),ctx,{},None)
    assert result.data['stop_reason']=='sample_account_identity_unverified'
    assert receiver_box_v1.fresh_box.call_count==0 and native.call_count==0
    assert app.tap.call_count==0 and app.goto_main_menu.call_count==0


def test_sample_reads_current_uid_and_does_not_dedupe_previous_other_uid(tmp_path,monkeypatch):
    import receiver_box_v1
    import operator_home_labels_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,1)
    app=session.app;del app._paradox_identity
    current_account=dict(client=app.PKG,uid='99999999')
    app.shot=lambda tag:'home';app.ocr=lambda frame:[('HOME',1,1)]
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    observer=Mock(return_value=(current_account,['new_uid_1.png','new_uid_2.png']))
    monkeypatch.setattr(operator_home_labels_v1,'observe_account',observer)
    def choose(app,maps,excluded):
        assert ts[0]['stage'] not in excluded
        app.current=ts[0]
        app.ocr=lambda frame:detail(ts[0],'已完成模拟作战')
        return dict(target=ts[0],state='pending',evidence=['new_account_pending.png'])
    monkeypatch.setattr(batch,'fast_pending',choose)
    old=Result('partial','other account',('old.png',),dict(account=box['account'],clears=[dict(target=ts[0],
        verified=True,evidence='old.png',native=dict(kind='paradox',status='native_completed_effect_pending',callbacks='old.json'))]))
    receiver_box_v1.fresh_box.side_effect=AssertionError('no full box')
    result=batch.batch_module(session,dict(scope='all',max_clears=1),ctx,{'old':old},None)
    assert result.status=='succeeded' and result.data['account']==current_account
    assert result.data['retained_clear_count']==0 and observer.call_count==1
    assert result.data['identity']['source']=='current_home_uid_two_frames'


def test_missing_identity_returns_real_archive_and_list_to_home_without_generic_chain(monkeypatch):
    import operator_home_labels_v1
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,PKG='test',DEVICE='same-device',POS_BACK=(70,60),
        _maa_task_queue_running=lambda:False,tap=Mock(),wait=Mock(),goto_main_menu=Mock())
    frames=[I_ARCHIVE,G_ROSTER,[('HOME',1,1)]]
    app.shot=lambda tag:frames.pop(0);app.ocr=lambda f:f
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    monkeypatch.setattr(operator_home_labels_v1,'observe_account',lambda app:(dict(client='test',uid='12345678'),['a.png','b.png']))
    identity=batch.sample_identity(app,{I_FLAME['stage']:I_FLAME})
    assert identity['account']['uid']=='12345678' and app.tap.call_count==2
    assert app.goto_main_menu.call_count==0


def test_limit_without_fast_candidate_really_uses_second_level_scan(tmp_path,monkeypatch):
    import receiver_box_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,1)
    result=batch.batch_module(session,dict(scope='all',max_clears=1),ctx,{},None)
    assert result.status=='succeeded' and receiver_box_v1.fresh_box.call_count==1
    assert result.data['coverage']['source']=='operbox_second_level_fallback'


def test_full_all_public_handbook_new_maps_prevent_false_account_all_clear(tmp_path,monkeypatch):
    import module_inventory_v1
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,2)
    table=module_inventory_v1.load_game_table.return_value[0]
    new=[]
    for i in range(5):
        stage=f'mem_new{i}_1';new.append(stage)
        table['handbookStageData'][stage]=dict(charId=box['own_opers'][0]['id'],stageId=stage,stageGetTime=1608192000)
    result=batch.batch_module(session,dict(scope='all'),ctx,{},None)
    assert result.status=='partial' and result.data['cleared_count']==2
    assert result.data['all_clear_verified'] is False and result.data['coverage']['complete'] is False
    public=result.data['coverage']['public_handbook']
    assert public['missing_stages']==new and public['unadapted_stages']==new


CROWN=dict(stage='mem_crow_1',title='旧日之影',operator='弑君者')
K_ARCHIVE=[('+',1242,291),('+',1242,526),('口',1812,608),('特',163,721),('SPECIALIST',124,674),
    ('十',1242,759),('Crownslayer',171,800),('弑君者',224,886),('+',1242,982),
    ('直立行走',265,1024),('陈彦亦',685,1024),('+',838,1024)]
K_PROFILE=[('口',860,50),('1',1390,212),('EXP',1504,200),('0/191',1524,220),('190',1492,278),
    ('属性',73,381),('精英化',1522,397),('潜能',1816,399),('+1322',82,430),('区',242,430),('快',280,431),
    ('MAX',1531,436),('MAX',1814,436),('X515',72,475),('273',90,519),('快',326,564),('Q',1386,561),
    ('RANK 7',1796,554),('信赖值',100,618),('171%',560,619),('专精',1779,605),('Crownslayer',176,712),
    ('轼君者',227,803),('口',1727,766),('STAGE -',1796,820),('处决者',1474,852),('ORIGINAL',1664,870),
    ('管理十',1798,870),('近战位',500,911),('吞咽苦厄',1392,958),('弑君者威名',1546,957),
    ('快速复活',500,980),('攻击范围',282,1006)]


def test_real_crown_archive_to_misread_chinese_profile_then_list_uses_exact_english_only_for_return():
    original=dict(CROWN);frames=[K_ARCHIVE,K_PROFILE,G_ROSTER]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),back=Mock(),wait=Mock())
    row=batch.return_to_roster(app,{CROWN['stage']:CROWN},expected=CROWN,
        excluded={CROWN['stage']},rows=detail(CROWN,'已完成模拟作战'))
    assert row['status']=='roster' and not frames
    assert app.back.call_count==1 and app.tap.call_count==2 and CROWN==original
    # Combat/development identity matching is deliberately NOT broadened.
    assert single.detail_target(K_PROFILE,{CROWN['stage']:CROWN}) is None


def test_official_battle_data_alias_allows_cold_return_from_current_profile(tmp_path):
    resource=tmp_path/'resource';resource.mkdir()
    (resource/'battle_data.json').write_text(json.dumps(dict(chars={
        'char_150_crown':dict(name='弑君者',name_en='Crownslayer'),
        'char_999_other':dict(name='魔王',name_en='Civilight Eterna')})))
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,POS_BACK=(70,60),
        _maa_install_root=lambda:tmp_path,shot=lambda tag:G_ROSTER,ocr=lambda f:f,tap=Mock(),wait=Mock())
    row=batch.return_to_roster(app,{CROWN['stage']:CROWN},expected=CROWN,
        excluded={CROWN['stage']},rows=K_PROFILE)
    assert row['status']=='roster' and app.tap.call_count==1
    aliases=batch.return_aliases(app,{CROWN['stage']:CROWN})
    wrong=[('魔王' if t=='轼君者' else t,x,y) for t,x,y in K_PROFILE]
    assert batch.profile_target(wrong,{CROWN['stage']:CROWN},aliases) is None
    missing=[(t,x,y) for t,x,y in K_PROFILE if t!='Crownslayer']
    assert batch.profile_target(missing,{CROWN['stage']:CROWN},aliases) is None


def test_all_return_consumers_accept_registered_english_profile_but_recheck_home_identity(tmp_path,monkeypatch):
    import operator_home_labels_v1
    resource=tmp_path/'resource';resource.mkdir()
    (resource/'battle_data.json').write_text(json.dumps(dict(chars={
        'char_150_crown':dict(name='弑君者',name_en='Crownslayer'),
        'trap_150_crown':dict(name='弑君者',name_en='test trap')})))
    monkeypatch.setattr(operator_home_labels_v1,'is_home',lambda rows:rows==[('HOME',1,1)])
    def app_for(frames):
        return SimpleNamespace(_RUN_MUTEX_HANDLE=7,PKG='test',DEVICE='device',POS_BACK=(70,60),
            _maa_task_queue_running=lambda:False,_maa_install_root=lambda:tmp_path,
            shot=lambda tag:frames.pop(0),ocr=lambda f:f,tap=Mock(),wait=Mock(),goto_main_menu=Mock())
    app=app_for([K_PROFILE,G_ROSTER,[('HOME',1,1)]])
    assert batch.return_home_known(app,CROWN,{CROWN['stage']:CROWN}) is True
    assert app.tap.call_count==2 and app.goto_main_menu.call_count==0
    app=app_for([K_PROFILE,G_ROSTER,[('HOME',1,1)]])
    monkeypatch.setattr(operator_home_labels_v1,'observe_account',lambda app:(dict(client='test',uid='12345678'),['fresh1.png','fresh2.png']))
    identity=batch.sample_identity(app,{CROWN['stage']:CROWN})
    assert identity['source']=='current_home_uid_two_frames' and app.tap.call_count==2


M_TWO=[('自动回复',684,182),('自动触发',834,182),('立即获得10点部署费用，并使当前待部署区最右边的1名干',1002,242),
    ('员部署费用-4',696,282),('▶20430',529,314),('入场安排',486,356),('自动回复',684,492),('手动触发',832,492),
    ('15秒',1000,492),('逐渐回复总共15点部署费用，攻击力+70%，每秒恢复10%',1004,553),
    ('的最大生命值；技能开启时立即使待部署区所有重装与辅',991,592),('V',1498,584),('15425',529,625),
    ('助干员费用-1，并且最大生命值+15%（生命加成最多叠加',998,630),('万手成局',484,665),('2次，持续至下次撤退)',756,670)]


def test_real_matsukiri_two_skill_slots_allow_job_skill_two():
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,tap=Mock(),wait=Mock(),
        shot=lambda tag:'after',ocr=lambda f:M_TWO+[('开始模拟',1537,613)])
    assert single.choose_job_skill(app,2,M_TWO)=='after'
    assert app.tap.call_args.args==(484,665)


@pytest.mark.parametrize('case',['missing_target','duplicate_target','gap','wrong_ready_row','zero_slots'])
def test_variable_slots_negative_cases_never_submit(case):
    rows=list(M_TWO);skill=2;fresh=M_TWO+[('开始模拟',1537,613)]
    if case=='missing_target':skill=3
    if case=='duplicate_target':rows.append(('别的技能',485,665))
    if case=='gap':rows=[r for r in rows if r[0]!='入场安排']
    if case=='wrong_ready_row':fresh=M_TWO+[('开始模拟',1537,924)]
    if case=='zero_slots':rows=[]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,tap=Mock(),wait=Mock(),
        shot=lambda tag:'after',ocr=lambda f:fresh)
    with pytest.raises(single.BeforeSubmissionError):single.choose_job_skill(app,skill,rows)


def test_one_skill_layout_is_accepted_only_when_requested_slot_exists():
    rows=[('一技能',485,355)]
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False,tap=Mock(),wait=Mock(),
        shot=lambda tag:'after',ocr=lambda f:rows+[('开始模拟',1537,303)])
    assert single.choose_job_skill(app,1,rows)=='after'
    with pytest.raises(single.BeforeSubmissionError):single.choose_job_skill(app,2,rows)


def test_batch_skill_gate_failure_is_before_submission_not_unknown(tmp_path,monkeypatch):
    session,ctx,ts,native,inspect,box=setup_batch(tmp_path,monkeypatch,1)
    native.side_effect=single.BeforeSubmissionError('技能未确认')
    result=batch.batch_module(session,dict(scope='all',max_clears=1),ctx,{},None)
    assert result.status=='partial' and result.data['stop_reason']=='before_submission'
    assert result.data['before_submission']['target']==ts[0]
    assert 'in_flight' not in result.data and result.data['unknown']==[]


def test_resume_current_two_skill_page_calls_native_once_without_reopening_detail(tmp_path,monkeypatch):
    import maa_utility_custom_v1
    session,ctx,ts,_,_,_=setup_batch(tmp_path,monkeypatch,1)
    monkeypatch.undo();app=session.app;t=ts[0]
    job=tmp_path/'bound_job.json';job.write_text(json.dumps(dict(stage_name=t['stage'],opers=[dict(name=t['operator'],skill=2)],actions=[dict(type='Deploy')])))
    original=tmp_path/'original_detail.png';original.write_bytes(b'original evidence')
    app.ocr=lambda f:detail(t,'可开始模拟作战') if str(f)==str(original) else M_TWO+([('开始模拟',1537,613)] if f=='paradox_skill_ready' else [])
    app.shot=lambda tag:tag
    native=Mock(return_value=dict(status='native_completed_effect_pending'))
    monkeypatch.setattr(maa_utility_custom_v1,'_submit',native)
    result=single.resume_selected(app,t,job,tmp_path/'native',detail_evidence=original,expected_owner=7)
    assert result['status']=='native_completed_effect_pending' and native.call_count==1
    assert app.tap.call_args_list[0].args==(484,665) and app.tap.call_count==1
    assert native.call_args.args[1]=='ParadoxCopilot'
    with pytest.raises(single.BeforeSubmissionError):
        single.resume_selected(app,t,job,tmp_path/'other',detail_evidence=original,expected_owner=99)
    assert native.call_count==1


def test_low_star_no_skill_flow_stops_before_any_start_tap(tmp_path,monkeypatch):
    session,ctx,ts,_,_,_=setup_batch(tmp_path,monkeypatch,1);t=ts[0]
    path=tmp_path/'resource/battle_data.json';chars=json.loads(path.read_text());next(iter(chars['chars'].values()))['rarity']=2
    path.write_text(json.dumps(chars))
    job=tmp_path/'job.json';job.write_text(json.dumps(dict(stage_name=t['stage'],actions=[dict(type='Deploy')])))
    with pytest.raises(single.BeforeSubmissionError,match='低星无技能'):
        single._prepare_selected(session.app,t,job)
    assert session.app.tap.call_count==0
