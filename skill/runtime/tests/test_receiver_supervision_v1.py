"""No live device. Verify what the real receiver emits, not a promised token cost."""
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import receiver_resume_v1 as status
import receiver_session_v1 as host
import paradox_batch_v1 as batch
import paradox_simulation_v1 as single


def receipt():
    return dict(run_id='r',controller_pid=9,environment_ready=True,status='running_module',
        in_flight='p',requested_steps=[dict(key='p',task='operator.paradox')],results={})


def test_wait_only_with_live_owner_and_no_blocker(tmp_path):
    s=receipt();end=datetime.now(timezone.utc).isoformat()
    assert status.supervision(s,alive=True)['next']=='wait'
    assert status.supervision(dict(s,status='awaiting_ai'),alive=True)['next']=='wait'  # old live host
    assert status.supervision(s,alive=False)['next']=='owner_gone_reconcile'
    assert status.supervision(dict(s,context={'deadline':end}),alive=True)['next']=='expired_no_replay'
    assert status.supervision(dict(s,error='效果未知'),alive=True)['next']=='reconcile_effect'
    p=tmp_path/'receipt.json';p.write_text(json.dumps(s),encoding='utf8')
    def advance(_):
        s.update(status='closed',in_flight=None,finished_at=end,business_complete=False,cleanup_verified=True)
        p.write_text(json.dumps(s),encoding='utf8')
    v=status.read_status(tmp_path,5,sleep=advance,process_alive=lambda _:True)
    assert (v['next'],v['business_complete'],v['cleanup_verified'])==('terminal_no_replay',False,True)
    with pytest.raises(ValueError):status.read_status(tmp_path,61)


def test_return_does_not_expose_archived_frames_or_unknown_effect_as_success():
    s=receipt(); s.update(in_flight=None,status='awaiting_ai',frames=[dict(seq=8,path='one.png')])
    s['results']['p']=dict(task='operator.paradox',status='partial',detail='详情未核',
        data=dict(stop_reason='navigation_unverified',cleared_count=2,raw_ocr='TEST_RAW_OCR'*10000))
    v=status.supervision(s,alive=True)
    assert v['next']=='reconcile_effect' and v['frame']['seq']==8 and v['last']['new_clears']==2
    assert 'TEST_RAW_OCR' not in json.dumps(v) and len(json.dumps(v))<900
    s['current_frame_seq']=None
    assert 'frame' not in status.supervision(s,alive=True)
    s['results']['p'].update(status='succeeded',evidence=['settlement.png'])
    assert status.supervision(s,alive=True)['next']=='finish'
    s['execution_vector']={'business_complete':False}
    assert status.supervision(s,alive=True)['next']!='finish'


def test_nested_wait_wakes_only_for_same_run_owner(tmp_path):
    out=tmp_path/'goal';out.mkdir()
    (out/'receipt.json').write_text(json.dumps(receipt()))
    cp=tmp_path/'daily_cooperation/r/checkpoint.json';cp.parent.mkdir(parents=True)
    packet=dict(run_id='r',status='waiting_for_ai',controller_pid=7,cooperation={'event_id':'e'})
    cp.write_text(json.dumps(packet))
    assert status.read_status(out,process_alive=lambda _:True)['next']=='wait'
    cp.write_text(json.dumps(dict(packet,controller_pid=9)))
    assert status.read_status(out,45,process_alive=lambda _:True)['event_id']=='e'


def test_pending_purchase_beats_page_recovery_and_never_enqueues(tmp_path):
    s=receipt();s.update(in_flight=None,status='awaiting_ai',requested_steps=[
        dict(key='nav',task='operator.paradox'),dict(key='pay',task='shop'),dict(key='later',task='daily.collect')])
    s['results']={'nav':dict(status='blocked',data=dict(next='recover_current_page')),
                  'pay':dict(status='partial',data=dict(needs_reconciliation=True))}
    (tmp_path/'receipt.json').write_text(json.dumps(s),encoding='utf8')
    v=status.read_status(tmp_path,process_alive=lambda _:True)
    assert v['next']=='reconcile_effect' and v['next_action']['kind']=='readback_only'
    assert 'argv' not in v['next_action'] and not (tmp_path/'commands').exists()
    s['context']={'deadline':datetime.now(timezone.utc).isoformat()}
    v=status.supervision(s,alive=True)
    assert v['next']=='expired_no_replay' and v['effect_readback_required']
    s['finished_at']=s['context']['deadline']
    s['cleanup_verified']=True
    v=status.supervision(s,alive=False)
    assert v['next']=='terminal_no_replay' and v['effect_readback_required'] and v['cleanup_verified']


def test_only_verified_completion_allows_resume_of_dependent_step(tmp_path):
    s=receipt();s.update(status='awaiting_ai',in_flight=None)
    s['requested_steps'].append(dict(key='later',task='daily.collect',requires=['p']))
    s['results']={'p':dict(status='skipped',evidence=['original.png'],data=dict(skip_verified=False))}
    p=tmp_path/'receipt.json'
    p.write_text(json.dumps(s),encoding='utf8')
    assert status.decision(s)['done']==[]
    assert status.read_status(tmp_path,process_alive=lambda _:True)['next']=='review_unfinished'
    s['results']['p']['data']['skip_verified']=True
    p.write_text(json.dumps(s),encoding='utf8')
    v=status.read_status(tmp_path,process_alive=lambda _:True)
    assert v['next_action']==dict(kind='same_owner',argv=['ark.py','resume','--output',str(tmp_path)])
    assert status.decision(s)['steps']==[s['requested_steps'][1]]
    assert not (tmp_path/'commands').exists()

def test_old_sequence_rejected_before_enqueue(tmp_path,monkeypatch):
    (tmp_path/'receipt.json').write_text(json.dumps(dict(receipt(),frames=[{'seq':2}],current_frame_seq=None)))
    monkeypatch.setattr('tools.ark_cooperation_control.process_alive',lambda _:True)
    for seq in (2,None,True):
        with pytest.raises(ValueError,match='seq'):host.submit(tmp_path,{'action':'tap','seq':seq,'point':[50,20]})
    assert not (tmp_path/'commands').exists()


def test_actual_batch_sort_flow_reuses_ocr_and_advances_on_fresh_views():
    # Same anchors as the Dec 2 saved seq 6,9,10,11,12,13,14; no GUI/ADB.
    head=[('等级',1307,51),('稀有度',1454,57)]
    caster=[('术师',1857,60)]
    first=head+caster+[('自定义排序',1604,58),('…',1696,58)]
    drawer=head+[('悖论模拟',1629,135),('获取时间',1628,224)]
    active=head+[('悖论模拟',1602,50)]
    role=active+[('收起',1851,55),('ALL',1857,135)]
    mark=[('未通过',129,545),('0未通过',352,544)]
    detail=[('悖论模拟',1500,112),('精确关名',1600,208),('可开始模拟作战',1450,268)]
    target={'operator':'干员甲','stage':'mem_test_1','title':'精确关名'}
    screens=[first,drawer,drawer+[('X',1857,40)],active+caster,role,role+mark,
             active+mark+[('职业≡',1861,59)],detail]
    app=NS(shot=Mock(side_effect=range(len(screens))),ocr=lambda idx:screens[idx],
           tap=Mock(),wait=Mock(),_RUN_MUTEX_HANDLE=7,_maa_task_queue_running=lambda:False)
    found=batch.fast_pending(app,{target['stage']:target},set())
    assert found['target']==target and found['state']=='pending'
    assert [c.args for c in app.tap.call_args_list]==[(1604,58),(1629,135),(1857,40),(1857,60),
        (1857,135),(1851,55),(129,545)]
    assert app.shot.call_count==8  # initial frame + one per input; no same-scene reread
    app.tap.reset_mock()
    single.discover_one(app,{},initial_rows=first+[('确认',960,760)])
    app.tap.assert_not_called()


def test_box_uses_playable_id_not_same_named_trap(tmp_path):
    r=tmp_path/'resource';tile=r/'Arknights-Tile-Pos';tile.mkdir(parents=True)
    char=dict(name='图耶',profession='MEDIC',name_en='Tuye')
    (r/'battle_data.json').write_text(json.dumps({'chars':{'char_402_tuye':char,
        'trap_467_ttuye':dict(char,profession='TRAP')}}))
    t=dict(stage='mem_tuye_1',operator='图耶',title='伞下荫蔽');maps={t['stage']:t}
    (tile/'overview.json').write_text(json.dumps({'stage':{'stageId':t['stage']}}))
    box=dict(account={'uid':'1'},identity_evidence=['home'],evidence='box',
             own_opers=[dict(id='char_402_tuye',name='图耶',own=True)])
    candidates,issues=batch.owned_targets(tmp_path,maps,box)
    assert not issues and candidates==[dict(target=t,role='Medic')]
    box['own_opers'][0]['id']='trap_467_ttuye'
    candidates,issues=batch.owned_targets(tmp_path,maps,box)
    assert not candidates and issues
