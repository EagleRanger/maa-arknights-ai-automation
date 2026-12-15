"""Offline replay: an unknown event key and a calendar with only one farm."""
from datetime import datetime, timezone
import json

import pytest
import event_sections_v1 as sections
from event_availability_v12 import discover_event
from event_map_reuse_v1 import remaining_progress

@pytest.fixture
def replay(tmp_path, monkeypatch):
    p = tmp_path/'resource/tasks/Stages'
    p.mkdir(parents=True)
    (p/'XZ.json').write_text(json.dumps({'XZ-OpenOcr':{'text':['梦','夜']},'XZChapterToXZ':{'text':['昼']}}))
    folder = tmp_path/'resource/Arknights-Tile-Pos'
    folder.mkdir()
    story = dict(name='梦',key='XZ',start_utc=sections.iso(10000),expire_utc=sections.iso(90000),stages=[dict(stage='XZ-1')])
    maps, rows = {}, []
    for sid, code, level in [('a','XZ-1','NORMAL'),('b','XZ-EX-1','NORMAL'),('c','XZ-EX-1','FOUR_STAR'),('d','XZ-S-1','NORMAL')]:
        row = dict(code=code, stageId=sid, filename=sid+'.json',levelId='activities/season/level_'+sid)
        maps[sid] = row
        (folder/row['filename']).write_text(json.dumps(dict(row,tiles=[[1]])))
        rows.append(dict(id=sid, code=code, difficulty=level, cost=10, start=10000 if sid=='a' else 40000 if sid=='d' else 20000,
                         end=90000, zone=code,label='昼' if sid=='a' else '终' if sid=='d' else '夜'))
    (folder/'overview.json').write_text(json.dumps(maps))
    data=dict(name='梦',start=10000,end=90000,stages=rows)
    monkeypatch.setattr(sections,'catalog',lambda *a:(data,'revision',{'update_notice':'梦'}))
    def run(t=20000):
        return discover_event('梦',[story],tmp_path,datetime.fromtimestamp(t,timezone.utc))
    return run,folder,data

def test_intervals(replay):
    run,_,_=replay
    before=run(19999)
    assert len(before['stages'])==1 and len(before['pending_sections'])==2
    assert before['phase_plan']['next_review_at']==sections.iso(20000)
    live=run()
    assert live['stages'][-1]['modes']==['normal','challenge']
    assert live['stages'][-1]['challenge_internal']=='c'
    assert live['section_keywords']['ex']==['夜']
    assert run(40000)['stages'][-1]['modes']==['normal']
    assert not run(90000)['stages']

def test_terminal_matches_only_open(replay):
    run,_,_=replay
    hint=dict(status='none',evidence='「夜」内关卡已开放')
    assert sections.bind_notice(hint,[run()])['name']=='梦'
    future=run(19999)
    sections.bind_notice(hint,[future])
    assert future['phase_plan']['unresolved_notice']
    assert [s['display'] for s in future['stages']]==['XZ-1']

@pytest.mark.parametrize('case',['missing','wrong','unknown','date','period'])
def test_cannot_claim_done(replay,case):
    run,folder,data=replay
    if case=='missing': (folder/'c.json').unlink()
    if case=='wrong': (folder/'c.json').write_text('{"tiles":[1]}')
    if case=='unknown': data['stages'][1]['code']='XZ-Q-2'
    if case=='date': data['stages'][1]['start']=None
    if case=='period': data['end']=89900
    result=run()
    if case=='period':
        assert result['_discovery_status']=='metadata_unverified' and not result['stages']
    else:
        assert result['phase_plan']['unresolved_notice'] and result['phase_plan']['review']
        assert result['stages'][0]['display']=='XZ-1'
        assert not any('challenge' in s['modes'] for s in result['stages'])


def test_real_selector_accepts_upper_operation_card_only_with_verified_map(monkeypatch,replay):
    import arknights_daily_runtime_v12 as app
    from event_map_reuse_v1 import boundary
    run,_,_ = replay
    event=run()
    code='XZ-EX-1'
    rows=[('OPERATION',323,124),(code,322,154),('昼',1432,1031),('夜',1676,1030)]
    monkeypatch.setattr(app,'ACTIVE_EVENTS',[event])
    with boundary(app):
        assert app._event_stage_position(rows,code)==(322,154)
        for wrong in (rows[1:],rows[:2],rows+[(code,500,150)],rows+[('开始行动',1590,971)],
                      [('OPERATION',540,123)]+rows[1:]):
            assert app._event_stage_position(wrong,code) is None
        assert app._event_stage_position(rows,'XZ-EX-10') is None

def test_template_needs_same_season_and_area(replay,tmp_path):
    run,folder,data=replay
    stages=tmp_path/'resource/tasks/Stages/XZ.json'
    stages.write_text(json.dumps({'XZ-OpenOcr':{'text':['梦']},
                     'XZChapterToXZ':{'template':['label.png']}}))
    assert run()['_discovery_status']=='metadata_unverified'
    template=tmp_path/'resource/template/label.png'
    template.parent.mkdir()
    template.touch()
    assert run()['section_keywords']['normal']==['昼']
    data['name']='非本期'
    assert run()['_discovery_status']=='metadata_unverified'
