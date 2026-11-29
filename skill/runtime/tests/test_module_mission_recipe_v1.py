"""Declarative mission recipes: synthetic tables/jobs, no live device calls."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import Mock

import pytest
import module_mission_recipe_v1 as recipes
import module_target_flow_v1 as flow


ACCOUNT = dict(client='test.client', uid='12345678')
GOAL = dict(name='示例干员', branch='ABC-X', module_title='示例模组')
CID = 'char_123_example'
EID = 'uniequip_002_example'
MID1 = EID + '_1'
MID2 = EID + '_2'
DESC1 = '由非助战示例干员累计造成1000点伤害'
DESC2 = '3星通关主题曲3-1；必须编入非助战示例干员并上场，且不编入其他重装干员'


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(tmp_path):
    chars = {CID: dict(name='示例干员', profession='SNIPER'),
             'other': dict(name='另一干员', profession='TANK')}
    missions = {MID1:dict(uniEquipMissionId=MID1, uniEquipId=EID, uniEquipMissionSort=1, desc=DESC1,
                        template='EquipmentDamageTotal', jumpStageId=None, paramList=[CID, '1000', '0']),
                MID2:dict(uniEquipMissionId=MID2, uniEquipId=EID, uniEquipMissionSort=2, desc=DESC2,
                        template='EquipmentSquadProEx', jumpStageId='main_03-01',
                        paramList=['3', 'main_03-01', CID, 'TANK'])}
    equip = dict(equipDict={EID:dict(uniEquipId=EID, charId=CID, typeName1='ABC', typeName2='X',
                                  uniEquipName='示例模组', missionList=[MID1, MID2])}, missionList=missions)
    stage = dict(stageId='main_03-01', levelId='level_main_03-01', code='3-1', difficulty='NORMAL', apCost=15)
    game_data = {}
    for name, data in [('uniequip_table', equip), ('stage_table', dict(stages={'main_03-01':stage}))]:
        rel = 'runtime_state/game_data/' + name + '.json'
        sha = write(tmp_path / rel, data)
        game_data[name] = dict(path=rel, sha256=sha,
            source='https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/' + 'a'*40 + '/zh_CN/gamedata/excel/' + name + '.json')
    job = dict(stage_name='main_03-01', opers=[dict(name='示例干员')],
               actions=[dict(type='Deploy', name='示例干员', location=[1, 2], direction='Right')])
    job_rel = 'copilot_jobs/exact.json'
    job_hash = write(tmp_path / job_rel, job)
    recipe = dict(operator='示例干员', branch='ABC-X', equip_id=EID, mission_id=MID2,
                  mission_desc=DESC2, stage_id='main_03-01', stage_code='3-1', max_battles=1,
                  job=dict(path=job_rel, sha256=job_hash, source='https://prts.maa.plus/copilot/12345'))
    config = dict(enabled=True, account=ACCOUNT, game_data=game_data, recipes=[recipe])
    write(tmp_path / recipes.CONFIG, config)
    write(tmp_path / 'resource/battle_data.json', dict(chars=chars))
    app = N(BASE=tmp_path, MAA_ROOT=tmp_path, _maa_task_queue_running=lambda:False,
            tap=Mock(), wait=lambda _:None, _enter_formation=Mock(return_value=True),
            run_maa_copilot=Mock(return_value=True), verify_battle=Mock(return_value='perfect'),
            dismiss_reward=Mock(), goto_main_menu=Mock(return_value=True))
    return app, config, missions, recipe, stage, chars, job


def task_rows(stage_done=False, damage_done=True, progress_ratio='0/1'):
    return [('任务已完成' if damage_done else '0/1000', 447, 249), (DESC1, 600, 317),
            ('任务已完成' if stage_done else progress_ratio, 446, 528), (DESC2, 600, 595),
            ('前往', 900, 560), ('是否解锁示例模组?', 1540, 882),
            ('60/60', 152, 1025), ('71/4', 364, 1025), ('6/2', 566, 1024), ('80000', 772, 1025)]


def bind(monkeypatch, app, tmp_path, after=None, balance=210, detail_code='3-1'):
    import operator_training_v1 as training
    import copilot_start_receipt_v2 as copilot
    def shot(a, output, tag):
        rows = task_rows() if tag == 'requirements_before' else [
            ('OPERATION' + detail_code, 1400, 145), ('开始行动', 1766, 986), (str(balance) + '/210', 1800, 58)]
        return dict(items=rows, screenshot=str(tmp_path / (tag + '.png')))
    monkeypatch.setattr(flow, '_shot', shot)
    monkeypatch.setattr(flow, 'inspect_named', lambda *a, **kw:dict(account=ACCOUNT, operator='示例干员',
        branch='ABC-X', requirements_frame=dict(items=task_rows(True) if after is None else after,
                                               screenshot='after.png')))
    monkeypatch.setattr(training, 'parent_receipts', lambda a:nullcontext())
    monkeypatch.setattr(copilot, 'boundary', lambda a:nullcontext())
    return dict(account=ACCOUNT, operator='示例干员', branch='ABC-X')


def test_real_schema_binds_name_branch_stage_and_source(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    root, actual, selected, stages, found, own = recipes.load(app, GOAL, ACCOUNT)
    assert own == CID and selected == [recipe]
    path, actual_stage = recipes.validate_job(recipe, missions[MID2], stages, chars, CID, root)
    assert path == (tmp_path / 'copilot_jobs/exact.json').resolve() and actual_stage['code'] == '3-1'
    assert recipes.progress(task_rows(), actual)[1]['progress'] == 0
    assert recipes.progress(task_rows(True), actual)[1]['complete'] is True


@pytest.mark.parametrize('change', ['wrong_operator', 'wrong_stage', 'forbidden_role', 'missing_deploy', 'optional_own', 'tampered_job'])
def test_wrong_job_or_conditions_never_form_a_recipe(tmp_path, change):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    if change == 'wrong_operator':
        job['opers'] = [dict(name='另一干员')]
    elif change == 'wrong_stage':
        job['stage_name'] = '3-2'
    elif change == 'forbidden_role':
        job['opers'].append(dict(name='另一干员'))
    elif change == 'missing_deploy':
        job['actions'] = [dict(type='SpeedUp')]
    elif change == 'optional_own':
        job['groups'] = [dict(name='optional', opers=[dict(name='示例干员')])]
    else:
        job['doc'] = dict(title='changed without checksum')
    sha = write(tmp_path / 'copilot_jobs/exact.json', job)
    if change != 'tampered_job':
        recipe['job']['sha256'] = sha
    with pytest.raises(ValueError):
        recipes.validate_job(recipe, missions[MID2], {'main_03-01':stage}, chars, CID, tmp_path)


def test_unknown_accumulator_no_designated_stage_is_not_generic_farming(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    with pytest.raises(ValueError, match='no designated stage'):
        recipes.validate_job(recipe, missions[MID1], {'main_03-01':stage}, chars, CID, tmp_path)
    missions[MID2]['template'] = 'EquipmentUnknownStage'
    with pytest.raises(ValueError, match='not statically supported'):
        recipes.validate_job(recipe, missions[MID2], {'main_03-01':stage}, chars, CID, tmp_path)


def test_current_task_conditions_not_old_three_star_are_required(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    assert recipes.progress([('3星通关', 600, 595), ('任务已完成', 446, 528)], list(missions.values())) is None
    mismatch = [(t.replace('不编入其他重装', '必须编入其他重装'), x, y) for t, x, y in task_rows()]
    assert recipes.progress(mismatch, list(missions.values())) is None
    assert recipes.progress(task_rows(progress_ratio=''), list(missions.values())) is None


@pytest.mark.parametrize('url', ['https://evil.example/copilot/12345', 'http://prts.maa.plus/copilot/12345',
                              'https://prts.maa.plus/copilot/12345?redirect=x'])
def test_job_source_allowlist(url):
    assert not recipes.source_url(url, 'job')


def test_one_bottle_balance_does_not_replace_pre_battle_mission_counters(tmp_path,monkeypatch):
    import module_mission_energy_v1 as supply
    app,*_=fixture(tmp_path)
    current=bind(monkeypatch,app,tmp_path,after=task_rows())
    journal=tmp_path/'one.json';app.module_mission_supply={'journal':str(journal)}
    def restore(*args):
        journal.write_text('{"gain":80}',encoding='utf8')
        return 'one_potion_submitted_verify_detail'
    monkeypatch.setattr(supply,'restore',restore)
    views=iter([dict(stamina=1,frames=['1','2']),dict(stamina=81,frames=['3','4'])])
    monkeypatch.setattr(recipes,'detail',lambda *_:next(views))
    r=recipes.run(app,GOAL,ACCOUNT,tmp_path/'out',current=current)
    assert r['status']=='mission_progress_unchanged' and r['battle_started'] is True
    assert isinstance(r['before'],list) and r['potion']['after']==81


def test_pending_counter_needs_exact_job_and_new_same_person_progress(tmp_path,monkeypatch):
    import module_inventory_v1 as inv
    root=tmp_path/'outputs'/'attempt';root.mkdir(parents=True)
    a=root/'before.png';b=root/'after.png';a.touch();b.touch()
    fresh=tmp_path/'current.png';fresh.touch()
    snapshot=root/'selected_job.json';snapshot.write_text('{}')
    intent=dict(job_snapshot=str(snapshot),job_sha256=recipes.digest(snapshot),stage_id='main_05-03',mission_id='counter')
    def progress(n):return [{'mission_id':'counter','progress':n,'total':5}]
    g=dict(name='样例',branch='EX-X',module_title='测试模组')
    record=dict(target=g,intent=intent,battle_started=True,battle_result='perfect',before=progress(3),after=progress(4),
                before_frame=str(a),after_frame=str(b))
    write(root/'receipt.json',record)
    now=dict(operator=g['name'],branch=g['branch'],account=ACCOUNT,charId='char_test',identity_evidence=['identity'],
             requirements_frame={'screenshot':str(fresh)})
    app=N(BASE=str(tmp_path),_maa_task_queue_running=lambda:False)
    pending=dict(intent,output=str(root))
    monkeypatch.setattr(inv,'load_game_table',lambda *_:({'equipDict':{'eq':dict(charId='char_test',uniEquipName=g['module_title'],
        typeName1='EX',typeName2='X')},'missionList':{'counter':dict(uniEquipId='eq')}},{}))
    monkeypatch.setattr(recipes,'read_progress',lambda *_:progress(4))
    assert recipes.reconciled_progress(app,g,ACCOUNT,pending,now)['battle_replayed'] is False
    assert not recipes.reconciled_progress(app,g,ACCOUNT,dict(pending,job_sha256='wrong'),now)
    assert not recipes.reconciled_progress(app,g,ACCOUNT,pending,dict(now,requirements_frame={'screenshot':str(b)}))
    monkeypatch.setattr(recipes,'read_progress',lambda *_:progress(3))
    assert not recipes.reconciled_progress(app,g,ACCOUNT,pending,now)


def test_full_named_recipe_rechecks_actual_missions_and_saves_job_intent(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    current = bind(monkeypatch, app, tmp_path)
    intents = []
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current, before_submit=intents.append)
    assert r['status'] == 'missions_verified_complete' and r['mission_effect_verified'] is True
    assert app.run_maa_copilot.call_count == 1
    assert app._enter_formation.call_args.kwargs['allow_expiring_potion'] is False
    assert intents[0]['mission_id'] == MID2 and Path(intents[0]['job_snapshot']).is_file()
    assert r['before'][1]['complete'] is False and r['after'][1]['complete'] is True


def test_native_perfect_without_task_progress_is_unverified(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    current = bind(monkeypatch, app, tmp_path, after=task_rows())
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current)
    assert r['battle_result'] == 'perfect' and r['status'] == 'mission_progress_unchanged'
    assert r['battle_started'] is True


@pytest.mark.parametrize('balance,code,status', [(14, '3-1', 'mission_stamina_insufficient'),
                                             (210, '3-2', 'mission_stage_or_balance_unverified')])
def test_insufficient_sanity_or_neighbour_stage_never_starts(tmp_path, monkeypatch, balance, code, status):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    current = bind(monkeypatch, app, tmp_path, balance=balance, detail_code=code)
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current)
    assert r['status'] == status and r['battle_started'] is False
    app._enter_formation.assert_not_called()
    app.run_maa_copilot.assert_not_called()


def test_unknown_native_start_keeps_outcome_unknown(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    current = bind(monkeypatch, app, tmp_path)
    app.run_maa_copilot.return_value = False
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current)
    assert r['status'] == 'mission_native_start_unverified' and r['battle_started'] is None
    app.verify_battle.assert_not_called()


def test_recipe_rejects_other_account_before_navigation(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    r = recipes.run(app, GOAL, dict(ACCOUNT, uid='87654321'), tmp_path / 'out')
    assert r['status'] == 'mission_adapter_unavailable' and r['battle_started'] is False
    app.tap.assert_not_called()


def test_squad_count_and_allowed_professions_are_checked(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    m = missions[MID2]
    m.update(template='EquipmentSquadNum', paramList=['3', 'main_03-01', CID, '0'])
    recipes.validate_job(recipe, m, {'main_03-01':stage}, chars, CID, tmp_path)
    job['opers'].append(dict(name='另一干员'))
    recipe['job']['sha256'] = write(tmp_path / 'copilot_jobs/exact.json', job)
    with pytest.raises(ValueError, match='squad count'):
        recipes.validate_job(recipe, m, {'main_03-01':stage}, chars, CID, tmp_path)
    m.update(template='EquipmentSquadPro', paramList=['3', 'main_03-01', CID, '1,TANK'])
    recipes.validate_job(recipe, m, {'main_03-01':stage}, chars, CID, tmp_path)
    m['paramList'][3] = '1,MEDIC'
    with pytest.raises(ValueError, match='allowed professions'):
        recipes.validate_job(recipe, m, {'main_03-01':stage}, chars, CID, tmp_path)


def public_tables(monkeypatch, app, config):
    import module_inventory_v1 as inventory
    def load(a, name):
        if name == 'character_table.json':
            data = json.loads((Path(app.MAA_ROOT) / 'resource/battle_data.json').read_text('utf-8'))['chars']
            return data, dict(commit='a'*40, source='public-character-table', sha256='1'*64)
        info = config['game_data'][name[:-5]]
        return json.loads((Path(app.BASE) / info['path']).read_text('utf-8')), dict(info, commit='a'*40)
    monkeypatch.setattr(inventory, 'load_game_table', load)


def search_api(job, count=1, incomplete=False):
    listing = dict(job)
    listing.pop('actions', None)  # query result is not an executable job
    rows = [dict(id=i + 100, available=True, content=json.dumps(listing)) for i in range(count)]
    def fetch(url, **kwargs):
        if '/query?' in url:
            return dict(status_code=200, data=dict(has_next=incomplete, total=1000 if incomplete else count, data=rows))
        job_id = int(url.rsplit('/', 1)[1])
        full = dict(job, doc=dict(job.get('doc') or {}, title='模组测试成品' + str(job_id)))
        return dict(status_code=200, data=dict(id=job_id, available=True, content=json.dumps(full)))
    return Mock(side_effect=fetch)


def test_no_private_recipe_needed_for_unique_public_finished_job(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    fetch = search_api(job)
    current = dict(account=ACCOUNT, operator=GOAL['name'], branch=GOAL['branch'],
                   requirements_frame=dict(items=task_rows()))
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path / 'discover', current=current, fetch=fetch)
    assert r['status'] == 'ready' and r['matching_jobs'] == 1
    selected = r['bundle'][2][0]
    assert selected['mission_id'] == MID2 and selected['job']['source'].endswith('/get/100')
    full = json.loads(Path(selected['job']['path']).read_text('utf-8'))
    assert full['actions'][0]['name'] == GOAL['name']
    assert any('/get/' in c.args[0] for c in fetch.call_args_list)
    assert json.loads((tmp_path / recipes.CONFIG).read_text('utf-8')) == config


def test_multiple_proven_same_target_jobs_are_ranked_not_called_ambiguous(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    current = dict(requirements_frame=dict(items=task_rows()))
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path / 'discover', current=current, fetch=search_api(job, 2))
    assert r['status'] == 'ready' and r['matching_jobs'] == 2
    assert [v['job_id'] for v in r['bundle'][2]] == [100, 101]
    app.run_maa_copilot.assert_not_called()


def test_qualified_job_rank_prefers_author_then_quality_usage_and_stable_id():
    def r(i, author='其他作者', level=5, ratio=.9, views=100):
        return dict(job_id=i, quality=dict(uploader=author,rating_level=level,rating_ratio=ratio,views=views))
    assert recipes.job_rank(r(99, '自在道爷', 1)) < recipes.job_rank(r(1, level=10))
    assert recipes.job_rank(r(99, level=9)) < recipes.job_rank(r(1, level=8, views=9999))
    assert recipes.job_rank(r(99, views=200)) < recipes.job_rank(r(1, views=100))
    assert recipes.job_rank(r(100)) < recipes.job_rank(r(101))


def test_discovery_preserves_quality_metadata_and_selects_preferred_author(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    base = search_api(job, 2)
    def fetch(url):
        response = base(url)
        if '/query?' in url:
            for row in response['data']['data']:
                row.update(uploader='自在道爷' if row['id']==101 else '其他作者',
                           rating_level=1 if row['id']==101 else 10, views=10)
        return response
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path/'discover',
        current=dict(requirements_frame=dict(items=task_rows())), fetch=fetch)
    assert r['status']=='ready' and r['bundle'][2][0]['job_id']==101
    assert r['ranked_jobs'][0]['quality']['uploader']=='自在道爷'


def local_sources(app, root):
    app.PKG='test.client'
    folder=root/'recipient_resources/gamedata'/app.PKG
    names=('uniequip_table.json','stage_table.json','character_table.json')
    sources=[];entries={}
    for name in names:
        path=folder/name
        sha=write(path,dict(example=name))
        sources.append(dict(commit=None,path=str(path),source=str(path),sha256=sha))
        entries[name]=dict(path=name,sha256=sha)
    return names,sources,folder,entries


def test_all_none_commits_do_not_prove_same_revision(tmp_path):
    app=N(BASE=tmp_path)
    names,sources,folder,entries=local_sources(app,tmp_path)
    r=recipes.verify_revision(app,names,sources)
    assert r['verified'] is False and r['status']=='mission_game_data_revision_unverified'


def test_local_manifest_binds_client_revision_and_every_actual_hash(tmp_path):
    app=N(BASE=tmp_path)
    names,sources,folder,entries=local_sources(app,tmp_path)
    manifest=dict(client=app.PKG,revision='recipient-cn-bundle-1',tables=entries)
    write(folder/'manifest.json',manifest)
    r=recipes.verify_revision(app,names,sources)
    assert r['verified'] is True and r['kind']=='recipient_manifest' and 'commit' not in r
    write(folder/'stage_table.json',dict(tampered=True))
    r=recipes.verify_revision(app,names,sources)
    assert r['verified'] is False and 'hash' in r['detail']


@pytest.mark.parametrize('change',['client','revision','missing_table','manifest_escape'])
def test_local_manifest_incomplete_or_wrong_identity_is_not_accepted(tmp_path,change):
    app=N(BASE=tmp_path)
    names,sources,folder,entries=local_sources(app,tmp_path)
    manifest=dict(client=app.PKG,revision='bundle',tables=entries)
    if change=='client':manifest['client']='another-client'
    elif change=='revision':manifest['revision']=''
    elif change=='missing_table':manifest['tables'].pop('stage_table.json')
    else:
        for s in sources:s['manifest']=str(tmp_path.parent/'outside-manifest.json')
    write(folder/'manifest.json',manifest)
    assert recipes.verify_revision(app,names,sources)['verified'] is False


def test_mixed_public_and_unknown_local_revision_is_rejected(tmp_path):
    app=N(BASE=tmp_path)
    names,sources,folder,entries=local_sources(app,tmp_path)
    sources[0]['commit']='a'*40
    r=recipes.verify_revision(app,names,sources)
    assert r['status']=='mission_game_data_revision_mismatch'


def test_configured_pinned_tables_cannot_mix_two_commits(tmp_path):
    app,config,missions,recipe,stage,chars,job=fixture(tmp_path)
    source=config['game_data']['stage_table']['source']
    config['game_data']['stage_table']['source']=source.replace('a'*40,'b'*40)
    write(tmp_path/recipes.CONFIG,config)
    with pytest.raises(ValueError,match='different source revisions'):
        recipes.load(app,GOAL,ACCOUNT)


def test_configured_same_target_jobs_are_strongly_checked_then_ranked(tmp_path,monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    second=json.loads(json.dumps(recipe))
    second.update(job_id=101,quality=dict(uploader='自在道爷',rating_level=1))
    second['job']['path']='copilot_jobs/preferred.json'
    second['job']['sha256']=write(tmp_path/second['job']['path'],job)
    second['job']['source']='https://prts.maa.plus/copilot/101'
    config['recipes'][0].update(job_id=100,quality=dict(uploader='其他作者',rating_level=10))
    config['recipes'].append(second)
    write(tmp_path/recipes.CONFIG,config)
    current=bind(monkeypatch,app,tmp_path)
    r=recipes.run(app,GOAL,ACCOUNT,tmp_path/'out',current=current)
    assert r['status']=='missions_verified_complete'
    assert r['intent']['job'].endswith('preferred.json') and len(r['qualified_jobs'])==2
    assert app.run_maa_copilot.call_count==1


def test_incomplete_public_search_cannot_claim_unique_job(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    fetch = search_api(job, incomplete=True)
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path / 'discover',
        current=dict(requirements_frame=dict(items=task_rows())), fetch=fetch)
    assert r['status'] == 'mission_job_search_incomplete'
    assert all('/query?' in c.args[0] for c in fetch.call_args_list)


def test_public_search_rejects_unrelated_regular_job(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    job['opers'].append(dict(name='另一干员'))  # forbidden defender, even on the correct stage
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path / 'discover',
        current=dict(requirements_frame=dict(items=task_rows())), fetch=search_api(job))
    assert r['status'] == 'mission_matching_job_unavailable' and r['matching_jobs'] == 0


def test_automatic_recipe_reaches_native_only_after_live_gates(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    (tmp_path / recipes.CONFIG).unlink()  # ordinary user did not prepare a private recipe file
    public_tables(monkeypatch, app, config)
    app._fetch_prts_json = search_api(job)
    current = bind(monkeypatch, app, tmp_path)
    current['requirements_frame'] = dict(items=task_rows())
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current)
    assert r['status'] == 'missions_verified_complete' and app.run_maa_copilot.call_count == 1
    assert not (tmp_path / recipes.CONFIG).exists()


def test_unmapped_accumulator_is_explicitly_unimplemented(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    public_tables(monkeypatch, app, config)
    fetch = search_api(job)
    r = recipes.discover(app, GOAL, ACCOUNT, tmp_path / 'discover',
        current=dict(requirements_frame=dict(items=task_rows(stage_done=True, damage_done=False))), fetch=fetch)
    assert r['status'] == 'cumulative_mission_adapter_required'
    fetch.assert_not_called()


def test_skill_stage_requires_correct_s2_and_explicit_two_casts(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    chars[CID]['skills'] = [dict(skillId='skill_one'), dict(skillId='skill_two')]
    mission = missions[MID2]
    mission.update(template='EquipmentSkillCastStage', paramList=['3', 'main_03-01', 'skill_two', '2', CID])
    job['opers'][0]['skill'] = 2
    job['actions'] += [dict(type='Skill', name='示例干员'), dict(type='Skill', name='示例干员')]
    def save():
        recipe['job']['sha256'] = write(tmp_path / 'copilot_jobs/exact.json', job)
    save()
    recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    job['opers'][0]['skill'] = 1
    save()
    with pytest.raises(ValueError, match='wrong mission skill'):
        recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    job['opers'][0]['skill'] = 2
    job['actions'].pop()
    save()
    with pytest.raises(ValueError, match='required own skill action count'):
        recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    job['opers'][0].update(skill_usage=2, skill_times=2)
    save()
    recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    own=chars[CID]['name'];suffix=recipe['branch'].rsplit('-',1)[1]
    job['opers'][0].update(skill_usage=1);job['doc']=dict(title=f'标准关：{own}{suffix}模组任务二')
    save();recipes.validate_job(recipe,mission,{'main_03-01':stage},chars,CID,tmp_path)
    other='Y' if suffix=='X' else 'X'
    job['doc']['title']+=f' / {other}模';save()
    with pytest.raises(ValueError,match='required own skill action count'):
        recipes.validate_job(recipe,mission,{'main_03-01':stage},chars,CID,tmp_path)


def test_enemy_attribution_needs_named_module_condition_in_finished_source(tmp_path):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    mission = missions[MID2]
    mission.update(template='EquipmentEventStageMore',
                   paramList=['3', 'main_03-01', CID, 'DEATHDETAIL,' + CID + ',enemy_example_target', '2'],
                   desc='3星通关主题曲3-1；必须编入非助战示例干员并上场，且示例干员歼灭至少2个指定敌人')
    recipe['mission_desc'] = mission['desc']
    recipe['module_title'] = GOAL['module_title']
    def save():
        recipe['job']['sha256'] = write(tmp_path / 'copilot_jobs/exact.json', job)
    job['doc'] = dict(title='示例干员3-1普通速通')
    save()
    with pytest.raises(ValueError, match='source must explicitly state'):
        recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    job['doc'] = dict(title='示例干员 ABC-X 模组任务', details='且示例干员歼灭至少2个指定敌人')
    save()
    recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    job['doc'].pop('details');save()
    recipes.validate_job(recipe, mission, {'main_03-01':stage}, chars, CID, tmp_path)
    # Qualification does not mark progress or guarantee kill ownership.
    assert not recipes.progress(task_rows(), list(missions.values()))


def test_named_pending_slot_go_allows_the_drawn_chevron_but_not_other_slot():
    box=(750,450,1050,800)
    for label in ('前往', '前往 >', '前往＞','前往 ›'):
        assert recipes.mission_go([('前往',910,245),(label,912,531)],box)==(912,531)
    assert not recipes.mission_go([('前往',910,245),('取消',912,531)],box)


def test_mission_transition_retries_observation_not_click(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock
    stage=dict(code='13-13',stageId='main_13-11')
    recipe=dict(normal_detail_tokens=['磨难险地环境'])
    normal=[('标准',1304,136),('13-13',1448,144),('134/210',1800,59),('开始行动',1766,986)]
    frames=iter([[],normal,normal])
    monkeypatch.setattr('module_target_flow_v1._shot',lambda app,out,tag:dict(items=next(frames),screenshot=tag))
    app=SimpleNamespace(wait=Mock(),tap=Mock())
    assert recipes.detail(app,stage,tmp_path,recipe)==dict(stamina=134,frames=['detail_1','detail_2'])
    app.tap.assert_not_called()
    assert recipes._detail_observation([('磨难',1304,136),*normal[1:]],stage,recipe) is None
    assert recipes._detail_observation([('标准',1304,136),('13-14',1448,144),*normal[2:]],stage,recipe) is None


def test_only_exact_same_branch_skill_and_stage_can_advance_remaining_battle_counter():
    a=dict(uniEquipMissionId='first',uniEquipId='m1',template='EquipmentSkillCastBattle',jumpStageId=None,
           paramList=['5','skill_3','1','char_a'])
    b=dict(uniEquipMissionId='second',uniEquipId='m1',template='EquipmentSkillCastStage',jumpStageId='main_05-03',
           paramList=['3','main_05-03','skill_3','3','char_a'])
    assert recipes.same_skill_cumulative([a,b],{'first'})==(b,a)
    for x in [dict(b,uniEquipId='other'),dict(b,jumpStageId='main_05-04'),
              dict(b,paramList=['3','main_05-03','skill_1','3','char_a']),
              dict(b,paramList=['3','main_05-03','skill_3','3','char_b'])]:
        assert recipes.same_skill_cumulative([a,x],{'first'}) is None
    assert recipes.same_skill_cumulative([a,b],set()) is None


def test_cumulative_replay_leaves_completed_trial_text_before_map_lookup(monkeypatch,tmp_path):
    seen=[]
    app=N(_maa_task_queue_running=lambda:False,goto_main_menu=lambda:seen.append('home') or True,
          goto_chapter=lambda ch:seen.append(ch) or True,_find_stage_node_text=lambda rows,name:(700,400))
    monkeypatch.setattr(flow,'_shot',lambda *a:dict(items=[('5-3',700,400),('5-2',500,300)]))
    monkeypatch.setattr(flow,'_tap',lambda app,point:seen.append(point))
    assert recipes.reopen_designated_map(app,dict(stageId='main_05-03',code='5-3',difficulty='NORMAL'),tmp_path)
    assert seen==['home',5,(700,400)]


def test_saved_black_then_real_standard_and_ex_detail(tmp_path,monkeypatch):
    import os,importlib.util
    from unittest.mock import Mock
    from types import SimpleNamespace
    root=os.getenv('ARK_ROSTER_REPLAY_PROJECT')
    if not root:pytest.skip('private original mission transitions')
    root=Path(root);folder=root/'outputs/reviews/module_stage_transition_20261129'
    spec=importlib.util.spec_from_file_location('private_stage_reader',root/'local_ocr_v6_small_v3.py')
    ocr=importlib.util.module_from_spec(spec);spec.loader.exec_module(ocr)
    with ocr.reader() as engine:
        for code,stage_id,stamps,balance in [
          ('13-13','main_13-11',('1795888165960504800','1795888167827879900','1795888170084829800'),134),
          ('GA-EX-5','act16side_ex05',('1795888292930356400','1795888294734636000','1795888297295232000'),135)]:
            files=iter(next(folder.glob('*_'+s+'.png')) for s in stamps)
            def shot(app,out,tag):
                f=next(files);raw,_=engine(str(f))
                return dict(screenshot=str(f),items=[(s,int((q[0][0]+q[2][0])/2),int((q[0][1]+q[2][1])/2)) for q,s,*_ in (raw or [])])
            monkeypatch.setattr('module_target_flow_v1._shot',shot)
            result=recipes.detail(SimpleNamespace(wait=Mock()),dict(stageId=stage_id,code=code),tmp_path,
                dict(normal_detail_tokens=['磨难险地环境'] if code=='13-13' else []))
            assert result['stamina']==balance and len(set(result['frames']))==2


def test_explicit_job_is_never_silently_replaced_with_online_candidate(tmp_path, monkeypatch):
    app, config, missions, recipe, stage, chars, job = fixture(tmp_path)
    current = bind(monkeypatch, app, tmp_path)
    discover = Mock(side_effect=AssertionError('do not replace caller job'))
    monkeypatch.setattr(recipes, 'discover', discover)
    r = recipes.run(app, GOAL, ACCOUNT, tmp_path / 'out', current=current, job_path='copilot_jobs/another.json')
    assert r['status'] == 'mission_explicit_job_needs_matching_recipe'
    app.run_maa_copilot.assert_not_called()
    discover.assert_not_called()


def known_task_shape(kind='enemy'):
    """Public task text in the observed split-line layout; no account facts."""
    if kind=='enemy':
        first=dict(uniEquipMissionId='first',uniEquipMissionSort=1,template='EquipmentCharKilled',
                   desc='由非助战蕾缪安累计造成30歼灭数',paramList=['char_example','30','char_example'],jumpStageId=None)
        second=dict(uniEquipMissionId='second',uniEquipMissionSort=2,template='EquipmentEventStageMore',
                    desc='3星通关主题曲13-13标准实战环境；必须编入非助战蕾缪安并上场，且蕾缪安歼灭至少2个萨卡兹骸骨鞭笞者',
                    jumpStageId='main_13-11')
        lines=[('由非助战蕾缪安累计造成30歼',623,317),('灭数',440,360),
               ('3星通关主题曲13-13标准实战环',626,595),('境；必须编入非助战蕾缪安并上',623,636),
               ('场，且蕾缪安歼灭至少2个萨卡兹',632,675),('骸骨鞭笞者 (0/1)',528,717)]
    else:
        first=dict(uniEquipMissionId='first',uniEquipMissionSort=1,template='EquipmentSkillCast',
                   desc='战斗中非助战新约能天使累计使用开火成瘾症8次',
                   paramList=['char_example','skill_two','8','char_example'],jumpStageId=None)
        second=dict(uniEquipMissionId='second',uniEquipMissionSort=2,template='EquipmentSkillCastStage',
                    desc='3星通关插曲吾导先路GA-EX-5；必须编入非助战新约能天使并上场，且使用2次开火成瘾症',
                    jumpStageId='act16side_ex05')
        lines=[('FOR NE战斗中非助战新约能天使累计',557,316),('使用开火成瘾症8次',548,360),
               ('PENSU',341,372),('LOGISTES',359,395),('3星通关插曲吾导先路GA-EX-5;',620,595),
               ('必须编入非助战新约能天使并上',623,635),('场，且使用2次开火成瘾症（0/1）',625,675)]
    return [first,second],[('任务已完成',447,250),('任务',400,529),('前往>',912,531),*lines]


@pytest.mark.parametrize('kind,total',[('enemy',30),('skill',8)])
def test_split_task_description_with_embedded_counter_is_read_per_slot(kind,total):
    missions,rows=known_task_shape(kind)
    result=recipes.progress(rows,missions)
    assert result[0]['complete'] is True and result[0]['progress']==result[0]['total']==total
    assert result[0]['progress_source']=='completed_flag_and_catalogue_total'
    assert result[1]['complete'] is False and (result[1]['progress'],result[1]['total'])==(0,1)


@pytest.mark.parametrize('kind',['enemy','skill'])
def test_traditional_and_punctuation_variants_preserve_task_semantics(kind):
    missions,rows=known_task_shape(kind)
    mapping=str.maketrans({'战':'戰','斗':'鬥','关':'關','题':'題','标':'標','准':'準','实':'實',
                          '环':'環','须':'須','编':'編','员':'員','场':'場','灭':'滅','数':'數',
                          '开':'開','瘾':'癮','缪':'繆','约':'約','务':'務','萨':'薩','兹':'茲'})
    result=recipes.progress([(s.translate(mapping),x,y) for s,x,y in rows],missions)
    assert result[0]['complete'] is True and result[1]['progress']==0


def test_one_noncritical_ocr_glyph_does_not_block_a_fully_anchored_task():
    missions,rows=known_task_shape()
    result=recipes.progress([(s.replace('主题曲','主题典'),x,y) for s,x,y in rows],missions)
    assert result[1]['description_match']=='anchored_ocr_tolerance' and result[1]['progress']==0


@pytest.mark.parametrize('old,new',[
    ('13-13','13-12'),('标准实战环','磨难险地环'),('至少2个','至少3个'),
    ('造成30','造成31'),('蕾缪安','蕾缪岚'),('骸骨鞭笞者','骸骨鞭挞者'),
    ('非助战','助战'),('至少2个','至多2个'),('(0/1)','(0/2)')])
def test_semantic_tolerance_never_changes_stage_mode_quota_operator_enemy_or_negation(old,new):
    missions,rows=known_task_shape()
    assert recipes.progress([(s.replace(old,new),x,y) for s,x,y in rows],missions) is None


@pytest.mark.parametrize('old,new',[('GA-EX-5','GA-EX-6'),('2次开火','3次开火'),
                                  ('开火成瘾症','开火成瘾证'),('新约能天使','能天使')])
def test_skill_task_critical_anchors_cannot_be_fuzzy_replaced(old,new):
    missions,rows=known_task_shape('skill')
    assert recipes.progress([(s.replace(old,new),x,y) for s,x,y in rows],missions) is None


def test_task_slots_do_not_borrow_progress_from_neighbours():
    missions,rows=known_task_shape()
    rows=[(s,1500 if '(0/1)' in s else x,y) for s,x,y in rows]
    assert recipes.progress(rows,missions) is None


def test_failed_progress_read_uses_same_frame_and_separate_slot_crops(monkeypatch):
    import scan_retry_v1
    missions,good=known_task_shape()
    wrong=[(s.replace('骸骨鞭笞者','骸骨鞭挞者'),x,y) for s,x,y in good]
    enlarge=Mock(side_effect=[wrong,good])
    monkeypatch.setattr(scan_retry_v1,'recover',enlarge)
    result=recipes.read_progress(N(),dict(items=wrong,screenshot='same-original.png'),missions)
    assert result[1]['progress']==0 and enlarge.call_count==2
    assert {c.kwargs['roi'] for c in enlarge.call_args_list}=={(235,170,1050,460),(235,450,1050,800)}
    assert all(c.args[1]=='same-original.png' for c in enlarge.call_args_list)


def test_exact_standard_stage_id_is_not_ambiguous_when_display_code_is_shared(tmp_path):
    app,config,missions,recipe,stage,chars,job=fixture(tmp_path)
    stages={'main_03-01':stage,'easy_03-01':dict(stage,stageId='easy_03-01',levelId='level_easy'),
            'tough_03-01':dict(stage,stageId='tough_03-01',levelId='level_tough')}
    recipes.validate_job(recipe,missions[MID2],stages,chars,CID,tmp_path)
    for wrong in ('3-1','easy_03-01','tough_03-01'):
        job['stage_name']=wrong
        recipe['job']['sha256']=write(tmp_path/'copilot_jobs/exact.json',job)
        with pytest.raises(ValueError,match='exact designated stage'):
            recipes.validate_job(recipe,missions[MID2],stages,chars,CID,tmp_path)


def test_no_death_stage_needs_specific_finished_source_and_never_static_success(tmp_path):
    app,config,missions,recipe,stage,chars,job=fixture(tmp_path)
    mission=missions[MID2]
    mission.update(template='EquipmentSquadNoAnyDead',paramList=['3','main_03-01',CID],
                   desc='3星通关主题曲3-1；必须编入非助战示例干员并上场，且所有干员不被击倒')
    recipe['mission_desc']=mission['desc'];recipe['module_title']=GOAL['module_title']
    job['doc']=dict(title='示例干员 模组 3-1',details='全员不被击倒')
    recipe['job']['sha256']=write(tmp_path/'copilot_jobs/exact.json',job)
    recipes.validate_job(recipe,mission,{'main_03-01':stage},chars,CID,tmp_path)
    assert recipes.description_match(mission,mission['desc'].replace('不被击倒','被击倒')) is None
    job['doc']=dict(title='示例干员 3-1 普通关通关')
    recipe['job']['sha256']=write(tmp_path/'copilot_jobs/exact.json',job)
    with pytest.raises(ValueError,match='no-death condition'):
        recipes.validate_job(recipe,mission,{'main_03-01':stage},chars,CID,tmp_path)
