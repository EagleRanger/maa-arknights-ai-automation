"""No network or input: resolve a rerun from current missions, not old stars."""
import json
from datetime import datetime,timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch

import pytest
import event_signin_lifecycle_v1 as life
import event_signin_discovery_v6 as discovery
import event_sections_v1 as sections
import os_reopen_route_v1 as routes
from event_availability_v12 import discover_event

HOME=[('终端',1450,250),('任务',1150,875),('基建',1450,920),
      ('采购中心',1250,735),('公开招募',1500,765),('仓库',1800,935)]


@pytest.mark.parametrize('label,home,busy,expected',[
    ('新春签到活动',True,False,1), ('周年登录奖励',True,False,1),
    ('签到活动补签',True,False,0), ('付费签到活动',True,False,0),
    ('签到活动',False,False,0), ('NEW',True,False,0),
    ('新春签到活动',True,True,0), ('签到已结束',True,False,0)])
def test_home_reuses_normal_login_ocr(label,home,busy,expected):
    rows=(HOME if home else [])+[(label,170,158)]
    app=NS(_RUN_SUMMARY={},ocr=lambda path:rows,shot=Mock(),tap=Mock(),
           _maa_task_queue_running=lambda:busy,_event_page_attention=Mock())
    app.ensure_env=lambda:bool(app.ocr('login'))
    with patch.object(discovery,'V5_INSTALL',return_value=Mock()),patch.object(life,'load_windows',return_value=[]), \
         patch.object(life,'OLD_SERVICE',return_value=dict(status='checked',home_verified=True,claimed_count=1)) as scan,life.boundary():
        discovery.install(app)
        assert app.ensure_env() and app.ensure_env()
        assert scan.call_count==expected
        app.tap.assert_not_called()
        app.shot.assert_not_called()
        app._event_page_attention.assert_not_called()


@pytest.mark.parametrize('fault',[None,'previous_season','wrong_map','no_missions','wrong_prefix'])
def test_new_rerun_current_tasks_only(tmp_path,monkeypatch,fault):
    root=tmp_path/'resource'
    m=root/'Arknights-Tile-Pos'
    m.mkdir(parents=True)
    stage=root/'tasks/Stages'
    stage.mkdir(parents=True)
    (stage/'XZ.json').write_text(json.dumps({'XZ-OpenOcr':{'text':['梦','夜']},'XZChapterToXZ':{'text':['昼']}}))
    codes=['XZ-1','XZ-EX-1','XZ-EX-1']
    ids=['a','b','b#f#']
    rows,missions,maps=[],[],{}
    for i,(sid,code) in enumerate(zip(ids,codes)):
        maps[sid]=dict(stageId=sid,filename=sid+'.json',code=code,levelId='activities/season/level_'+sid)
        if not i:(m/'a.json').write_text(json.dumps(dict(maps[sid],tiles=[[1]])))
        rows.append(dict(id=sid,code=code,cost=10,difficulty='FOUR_STAR' if i==2 else 'NORMAL',
            start=10000,end=90000,zone='rerun_zone1',label='夜' if i else '昼'))
        missions.append(dict(id=str(i),template='CompleteStageAct',sortId=i,param=['1',sid,'1','3']))
    if fault=='wrong_map':maps['b']['code']='XZ-EX-2'
    (m/'overview.json').write_text(json.dumps(maps))
    info=dict(name='梦',start=9990 if fault=='previous_season' else 10000,end=90000,stages=rows,
              reset_missions=[] if fault=='no_missions' else missions)
    cache=tmp_path/'index.json'
    cache.write_text(json.dumps(dict(revision='rev',events=dict(rerun=info))))
    monkeypatch.setattr(sections,'CACHE',cache)
    story=dict(name='梦',key='SSReopen',start_utc=sections.iso(10000),expire_utc=sections.iso(90000),
               stages=[dict(stage='SSReopen-XY' if fault=='wrong_prefix' else 'SSReopen-XZ'),dict(stage='XZ-1')])
    app=NS(discover_event=discover_event)
    at=datetime.fromtimestamp(20000,timezone.utc)
    with routes.boundary(app),patch.object(sections,'reset_plan',wraps=sections.reset_plan) as join:
        event=app.discover_event('梦',[story],tmp_path,now=at)
        if fault:
            assert not event.get('replay_stages') and event['_discovery_status']=='metadata_unverified'
            return
        assert event['replay_stages']==['XZ-1','XZ-EX-1']
        assert event['required_challenge_replays']==['XZ-EX-1']
        assert not event['first_clear_modes']
        event['replay_stages'].pop()
        assert len(app.discover_event('梦',[story],tmp_path,now=at)['replay_stages'])==2
        assert join.call_count==1
