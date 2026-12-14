import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from event_availability_v12 import discover_event


ACTIVITY = '星星不愿入睡'
AT = datetime(2026,12,12,4,tzinfo=timezone.utc)


def active_story():
    return dict(key='DS',name=ACTIVITY,start_utc='2026-12-02T04:00:00+00:00',
                expire_utc='2026-12-15T20:00:00+00:00',stages=[{'stage':x} for x in ('DS-6','DS-7','DS-8')])


def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False),encoding='utf8')


def test_missing_static_route_uses_hot_metadata_and_keeps_current_event_family(tmp_path):
    save(tmp_path/'cache/resource/tasks/tasks.json',{'DS-OpenOcr':{'text':[ACTIVITY]},
         'DSChapterToDS':{'text':['嬉闹惊梦']}})
    tiles=tmp_path/'resource/Arknights-Tile-Pos'
    rows={}
    for code,family in [('DS-1','act1dp'),('DS-TR-1','act56side'),('DS-1','act56side'),
                        ('DS-6','act56side'),('DS-7','act56side'),('DS-8','act56side')]:
        identity=family+'_'+code.lower()
        name=identity+'.json'
        rows[identity]=dict(code=code,stageId=identity,levelId=f'activities/{family}/{code}',filename=name)
        save(tiles/name,{})
    save(tiles/'overview.json',rows)
    row=discover_event(ACTIVITY,[active_story()],tmp_path,now=AT)
    assert row['_discovery_status']=='ready_for_visual_navigation'
    assert row['stages'][0]['internal']=='act56side_ds-1'
    assert row['task_keywords']==['白日梦集']
    assert row['tutorial_stages'][0]['display']=='DS-TR-1'
    # The hot file alone is not proof this activity is currently open.
    assert discover_event(ACTIVITY,[active_story()],tmp_path,now=datetime(2026,12,16,tzinfo=timezone.utc))[
        '_discovery_status']=='metadata_unverified'


def test_real_scheduled_receiver_stale_tiles_are_not_mistaken_for_old_ds():
    root=os.getenv('ARK_STALE_ROUTE_REPLAY')
    if not root:
        pytest.skip('local scheduled MAA resource tree not distributed')
    row=discover_event(ACTIVITY,[active_story()],Path(root),now=AT)
    assert row['_discovery_status']=='metadata_unverified' and not row['stages']
    assert '地图资源未同步' in row['_discovery_reason'] and 'DS-6' in row['_discovery_reason']


def test_real_updated_maa_workspace():
    root=os.getenv('ARK_HOT_ROUTE_REPLAY')
    if not root:
        pytest.skip('local MAA resource tree not distributed')
    row=discover_event(ACTIVITY,[active_story()],Path(root),now=AT)
    assert row['_discovery_status']=='ready_for_visual_navigation',row
    assert [s['display'] for s in row['stages'] if s['display'] in ('DS-6','DS-7','DS-8')]==['DS-6','DS-7','DS-8']
    assert all(s['internal'].startswith('act56side_') for s in row['stages'])
