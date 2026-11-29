import json
import os
import shutil
from pathlib import Path
from datetime import datetime,timezone,timedelta
from types import SimpleNamespace as N
from unittest.mock import Mock,patch

import pytest

from account_progress_v1 import AccountProgress
from operator_account_progress_v1 import record_box,record_module,record_mastery,read_operator_progress
from module_inventory_v1 import select_branch
from receiver_box_v1 import box_from_callbacks


WHO={'client':'com.hypergryph.arknights.bilibili','uid':'12345678'}
CID='char_215_mantic'


def files(tmp):
    out=[]
    for name in ('account.png','readback.png','callbacks.json'):
        p=tmp/name;p.write_text('verified '+name,encoding='utf8');out.append(p)
    return out


def test_account_state_remains_single_and_missing_box_fields_never_clear_old_observations(tmp_path):
    identity,readback,callback=files(tmp_path)
    primary=AccountProgress(tmp_path/'accounts',WHO)
    other=AccountProgress(tmp_path/'accounts',dict(WHO,uid='87654321'))
    complete=dict(id=CID,name='狮蝎',own=True,elite=2,level=50,potential=5)
    extra=dict(id='char_1001_amiya2',name='阿米娅',own=True)
    packet=dict(account=WHO,identity_evidence=[identity],evidence=callback,
                own_opers=[complete,extra],observed_at='2026-11-28T10:00:00+08:00')
    assert record_box(primary,packet)==str(primary.path)
    trust=dict(evidence=[readback],identity_evidence=[identity],observed_at='2026-11-28T11:00:00+08:00')
    record_mastery(primary,char_id=CID,name='狮蝎',skill=2,mastery=3,**trust)
    record_module(primary,char_id=CID,name='狮蝎',branch='AMB-X',title='尾部防护套装',level=1,**trust)
    record_module(primary,char_id=CID,name='狮蝎',branch='AMB-Y',title='另一个模组',level=0,**trust)
    record_box(primary,dict(packet,own_opers=[dict(complete,elite=None,level=None,potential=None)],
                            observed_at='2026-11-29T10:00:00+08:00'))
    record_module(primary,char_id=CID,name='狮蝎',branch='AMB-X',title='尾部防护套装',level=0,
                  **dict(trust,observed_at='2026-11-29T11:00:00+08:00'))
    record_box(primary,dict(packet,own_opers=[dict(complete,elite=1,level=80,potential=1)],
                            observed_at='2026-11-29T12:00:00+08:00'))
    found=read_operator_progress(primary)
    row=found['operators'][CID]
    assert row['growth']['value']==dict(elite=2,level=50) and row['potential']['value']==5
    assert row['growth']['observation']['observed_at']=='2026-11-28T02:00:00+00:00'
    assert found['operators'][extra['id']]['growth'] is None
    assert row['skill_mastery']['S2']['current_exact']==3 and row['skill_mastery']['S1'] is None
    assert row['modules']['AMB-X']['minimum']==1 and row['modules']['AMB-X']['current_exact'] is None
    assert row['modules']['AMB-Y']['state']=='unopened_when_observed'
    assert primary.read()['facts']=={} and not read_operator_progress(other)['operators']
    with pytest.raises(ValueError,match='account mismatch'):record_box(other,packet)
    source=row['modules']['AMB-X']['observation']['evidence'][0]['path']
    (primary.folder/source).write_bytes(b'changed')
    assert not read_operator_progress(primary)['operators'][CID]['modules']


def test_legacy_facts_attach_only_to_unique_names_and_use_original_observation(tmp_path):
    home,readback,callback=files(tmp_path)
    store=AccountProgress(tmp_path,WHO)
    ops=[dict(id=CID,name='狮蝎',own=True,elite=2,level=50),*[dict(id=cid,name='阿米娅',own=True)
        for cid in ('char_1001_amiya2','char_1037_amiya3')]]
    for name in ('阿米娅','狮蝎'):
        store.remember_verified(theme='Operators',capability=name+':skill1',revision='mastery-v1',
            progress=2,total=3,terminal_verified=False,run_id='native',evidence=[readback],identity_evidence=[home])
    record_box(store,dict(account=WHO,own_opers=ops,identity_evidence=[home],evidence=callback))
    view=read_operator_progress(store)['operators']
    assert view[CID]['skill_mastery']['S1']['minimum']==2
    assert view[CID]['skill_mastery']['S1']['observation']['source']=='AccountProgress.facts'
    assert all(view[v]['skill_mastery']['S1'] is None for v in ('char_1001_amiya2','char_1037_amiya3'))


def branch(code,title='模组',name='狮蝎'):
    return dict(branch='AMB-'+code,module_title=title,name=name,special=False)


def test_default_only_uses_precise_job_branches_and_account_personal_override(tmp_path):
    app=N(BASE=tmp_path)
    x,y=branch('X','甲'),branch('Y','乙')
    library=N(library=lambda:[dict(y,source_jobs=[101],sample_stages=7),
                              dict(x,source_jobs=[102],sample_stages=4)])
    with patch('player_module_v1.selector',return_value=library):
        assert select_branch(app,'狮蝎',[x,y],WHO)==(y,'zizai_verified_branch')
        assert select_branch(app,'狮蝎',[x,y],WHO,branch='AMB-X')==(x,'explicit')
        config=tmp_path/'runtime_state/operator_development_plan.json';config.parent.mkdir()
        config.write_text(json.dumps(dict(account=WHO,module_order=[x],module_queue_enabled=False)),encoding='utf8')
        assert select_branch(app,'狮蝎',[x,y],WHO)==(x,'account_selected')
        assert select_branch(app,'狮蝎',[x,y],dict(WHO,uid='87654321'))==(y,'zizai_verified_branch')
        assert json.loads(config.read_text())['module_queue_enabled'] is False
    with patch('player_module_v1.selector',return_value=N(library=lambda:[
            dict(x,source_jobs=[101],sample_stages=7),dict(y,source_jobs=[102],sample_stages=7)])):
        assert select_branch(app,'狮蝎',[x,y])==(None,'choose_branch')
    with patch('player_module_v1.selector',return_value=N(library=lambda:[dict(x,sample_stages=123)])):
        assert select_branch(app,'狮蝎',[x,y])==(None,'choose_branch')


def test_public_default_uses_same_account_and_never_adds_second_branch(tmp_path):
    from receiver_goals_v1 import compile_goal
    from receiver_operations_v1 import binding
    home,readback,callback=files(tmp_path)
    cards={'x':dict(type='ADVANCED',charId=CID,typeName1='AMB',typeName2='X',uniEquipName='甲',
                    unlockEvolvePhase='PHASE_2',unlockLevel=50,uniEquipGetTime=1)}
    cards['y']=dict(cards['x'],typeName2='Y',uniEquipName='乙')
    root=tmp_path/'resource';root.mkdir()
    (root/'battle_data.json').write_text(json.dumps(dict(chars={CID:dict(name='狮蝎')})),encoding='utf8')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True))
    app.goto_main_menu._operator_domain_home=True
    ctx=N(owner='lease',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    session=N(app=app,owns_control=lambda _:True,queue_idle=lambda:True,output=tmp_path/'out')
    box=dict(account=WHO,identity_evidence=[home],evidence=callback,
             own_opers=[dict(id=CID,name='狮蝎',own=True,elite=2,level=50)])
    record_box(AccountProgress(tmp_path/'runtime_state/accounts',WHO),box)
    task,inputs=compile_goal('module',dict(operator='狮蝎'))
    assert task=='module.resolve'
    _,execute=binding(task)
    source=N(library=lambda:[dict(branch('X','甲'),source_jobs=[101])])
    with patch('player_module_v1.selector',return_value=source),\
         patch('receiver_box_v1.fresh_box',return_value=box),\
         patch('module_inventory_v1.load_table',return_value=(dict(equipDict=cards),{})),\
         patch('module_target_flow_v1.inspect_named',side_effect=[
             dict(account=WHO,identity_evidence=[home],evidence=readback,verified_level=0,status='ready'),
             dict(account=WHO,identity_evidence=[home],evidence=readback,verified_level=1,status='already_at_target')]),\
         patch('module_target_flow_v1.develop_named') as spend:
        result=execute(session,inputs,ctx,{},task)
    assert result.status=='skipped' and result.data['selection']=='zizai_verified_branch'
    spend.assert_not_called()
    assert not (tmp_path/'runtime_state/operator_development_plan.json').exists()


def test_real_offline_cli_reads_only_selected_account(tmp_path,monkeypatch,capsys):
    import ark
    home,readback,callback=files(tmp_path)
    store=AccountProgress(tmp_path/'runtime_state/accounts',WHO)
    record_box(store,dict(account=WHO,identity_evidence=[home],evidence=callback,
        own_opers=[dict(id=CID,name='狮蝎',own=True,elite=2,level=50)]))
    inputs=tmp_path/'params.json';inputs.write_text(json.dumps(WHO))
    monkeypatch.setenv('ARKNIGHTS_AUTO_BASE',str(tmp_path))
    assert ark.main(['run','module','--action','list','--operator','狮蝎','--inputs',str(inputs)])==0
    result=json.loads(capsys.readouterr().out)
    assert result['game_actions']==0 and list(result['operator_progress']['operators'])==[CID]
    inputs.write_text(json.dumps(dict(WHO,uid='87654321')))
    assert ark.main(['run','module','--action','list','--inputs',str(inputs)])==0
    assert not json.loads(capsys.readouterr().out)['operator_progress']['operators']


def test_readonly_local_operbox_and_module_evidence(tmp_path):
    source=os.environ.get('ARK_ROSTER_REPLAY_PROJECT')
    if not source:pytest.skip('only run against the private host evidence explicitly')
    project=Path(source)
    # The C callback is retained, but its transient home frames were rotated.
    # K retains all four actual same-scan identity frames; use it for ingestion.
    out=project/'outputs/reviews/box_three_20261129_k'
    receipt=json.loads((out/'receipt.json').read_text('utf8'))
    scan=receipt['box']
    def retained_identity(source):
        return [str(out/'retained_identity'/Path(f).name) for f in source]
    scan=dict(scan,identity_evidence=retained_identity(scan['identity_evidence']))
    callbacks=json.loads(Path(scan['evidence']).read_text('utf8'))
    native_id=next(x['details']['taskid'] for x in callbacks if x.get('details',{}).get('what')=='OperBoxInfo')
    rows=box_from_callbacks(callbacks,native_id)
    assert len(rows)==431 and sum(type(row['elite']) is int for row in rows)==428
    store=AccountProgress(tmp_path,scan['account'])
    # Replay legacy mastery via the real native evidence and original account-state
    # mapping into the same compatible DB, without altering either original.
    train=project/'outputs/operator_training/55533d2bf777493da894b2e177357525'
    tr=json.loads((train/'receipt.json').read_text('utf8'))
    from operator_training_v1 import evaluate
    native=evaluate([tr['targets'][0]],(train/'queue.log').read_text('utf8'))
    assert native['targets'][0]['observed_completed_level']==3
    prior=Path(tr['account_fact'])
    data=json.loads(prior.read_text('utf8'))
    fact=next(x for x in data['facts'].values() if x.get('source_run_id')==train.name)
    assert data['account']==scan['account'] and fact['capability']=='可露希尔:skill3'
    store.folder.mkdir()
    (store.folder/'evidence').mkdir()
    for ref in [*fact['evidence'],*(fact.get('identity_evidence') or data['identity_evidence'])]:
        shutil.copy2(prior.parent/ref['path'],store.folder/ref['path'])
    store.write(dict(schema_version=1,account=data['account'],identity_evidence=data['identity_evidence'],
                     facts={store.key(fact['theme'],fact['capability'],fact['revision']):fact}))
    record_box(store,dict(scan,own_opers=rows),observed_at=datetime.fromtimestamp(
        Path(scan['evidence']).stat().st_mtime,timezone.utc).isoformat())
    # K independently verified the same branch. Its exact identity frames,
    # unlike J's transient screenshots, are retained with the K receipt.
    module=project/'outputs/operator_training/module_named/768a0b70b00a4ecaac5e69e2ca42717b/result.json'
    observed=json.loads(module.read_text('utf8'))
    assert observed['account']==scan['account'] and observed['verified_level']==1
    assert observed['status']=='already_at_target' and Path(observed['evidence']).is_file()
    record_module(store,char_id=next(x['id'] for x in rows if x['name']=='狮蝎'),name=observed['operator'],
        branch=observed['branch'],title='训练用尾部防护套装',level=observed['verified_level'],
        evidence=[observed['evidence']],identity_evidence=retained_identity(observed['identity_evidence']),
        observed_at=datetime.fromtimestamp(module.stat().st_mtime,timezone.utc).isoformat())
    p=read_operator_progress(store)
    assert set(p['operators'])=={x['id'] for x in rows}
    for cid in ('char_1001_amiya2','char_1037_amiya3','char_512_aprot'):
        assert p['operators'][cid]['growth'] is None
    assert read_operator_progress(store,name='狮蝎')['operators'][CID]['modules']['AMB-X']['minimum']==1
    assert next(v for v in p['operators'].values() if v['name']=='可露希尔')['skill_mastery']['S3']['current_exact']==3
    assert p['game_actions']==0


def test_real_upstream_named_recommendations_bind_to_catalogue_not_production_job_sanitization(tmp_path):
    source=os.environ.get('ARK_ROSTER_REPLAY_PROJECT')
    if not source:pytest.skip('only run against the private host evidence explicitly')
    project=Path(source)
    from module_inventory_v1 import inventory
    from player_module_v1 import selector
    from account_progress_v1 import digest
    full=project/'outputs/copilot_ops_full/auto_TL_S_3_v110246.json'
    provenance=json.loads((project/'outputs/copilot_training_ignored/auto_TL_S_3_v110246.provenance.json').read_text('utf8'))
    assert digest(full)==provenance['source_sha256']
    job=json.loads(full.read_text('utf8'))
    assert '原作者：自在道爷' in job['doc']['details']
    choices={'怒潮凛冬':('char_1051_headb2','HAM-X',1),'圣聆初雪':('char_1046_sbell2','PLX-Y',2),
             '遥':('char_4202_haruka','BLS-Y',2)}
    game_table=project/'runtime_state/public_game_data/7e560050b03c34661db1d322d008733072352b2a-uniequip_table.json'
    catalogue=json.loads(game_table.read_text('utf8'))
    for name,(cid,code,selector_id) in choices.items():
        op=next(x for x in job['opers'] if x['name']==name)
        assert op['requirements']['module']==selector_id
        pick=next(g for g in selector().library() if g['name']==name and g['branch']==code)
        assert 110246 in pick['source_jobs']
        branches=inventory(catalogue,dict(own_opers=[dict(name=name,id=cid)]),
                           now=datetime(2026,11,29,tzinfo=timezone.utc).timestamp())['owned'][0]['branches']
        selected,reason=select_branch(N(BASE=tmp_path),name,branches,WHO)
        assert selected['branch']==code and selected['module_title']==pick['module_title']
        assert reason=='zizai_verified_branch'
