from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import hashlib,json
import pytest
import maa_release_delta_v1 as delta
import maa_update_brief_v1 as brief
import maa_stable_features_v1 as ui

def put(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(obj),encoding='utf8')


def test_exact_official_alpha_and_old_stable():
    v='6.23.6-alpha.1.d074.ga85c4a6d2f'
    data=dict(version='v'+v,details=dict(tag_name='v'+v,body='* 基建',html_url=delta.release_url(v)))
    assert 'MaaRelease' in data['details']['html_url'] and brief._release(data,v)
    assert not brief._release(data,'6.23.5')
    for changed in ['https://github.com/fake/MaaRelease/releases/tag/v'+v,delta.release_url(v)+'?next=x']:
        assert not brief._release(dict(data,details=dict(data['details'],html_url=changed)),v)
    assert not delta.valid_release_url('https://github.com/MaaAssistantArknights/MaaRelease/releases/tag/v6.23.5','6.23.5')


def fixture(fault=''):
    def commit(i):
        return dict(sha='%040x'%i,commit=dict(tree=dict(sha='%040x'%(5000+i)),message='fix: 仓库' if i==35 else 'x'))
    def fetch(host,path):
        assert host=='api.github.com'
        if '/compare/' in path:
            page=int(path.split('page=')[-1])
            data=[commit(i) for i in range((page-1)*100+1,min(255,page*100)+1)]
            if page==2:
                if fault=='duplicate':data[0]=commit(1)
                if fault=='short':data=[]
            return dict(total_commits=255,commits=data,
                base_commit=commit(4 if fault=='base' and page==2 else 0),ahead_by=255,behind_by=0,status='ahead')
        tree=path.split('/')[-1].split('?')[0]
        count=24 if int(tree,16)==5000 else 357
        return dict(tree=[dict(path='file'+str(i),type='blob',mode='100644',sha='%040x'%i) for i in range(count)],
                    sha=tree,truncated=fault=='tree')
    return fetch


@pytest.mark.parametrize('fault',['','duplicate','short','tree','base'])
def test_paginated_comparison_and_exact_cache(tmp_path,fault):
    result=delta.analyze(tmp_path,'6.1.0','6.2.0',get=fixture(fault))
    if fault:
        assert not result['complete'] and not delta.cached(tmp_path,'6.1.0','6.2.0')
        return
    assert result['count']==255 and result['path_count']==333 and 'depot' in result['topics']
    get=Mock(side_effect=OSError)
    assert delta.analyze(tmp_path,'6.1.0','6.2.0',get=get)==result and not get.called
    assert not delta.analyze(tmp_path,'6.1.0','6.3.0',get=get)['complete']
    assert delta.analyze(tmp_path,'6.1.0','6.1.0',get=get)['status']=='unchanged'


def test_native_stage_or_custom_task_takes_priority():
    data={ui.BF:dict(template=ui.BF+'.png',maxTimes=4,next=[ui.BF+'Observe']),ui.BF+'Observe':{}}
    assert ui.reward_delay(data)=={ui.BF:{'postDelay':500}}
    data[ui.BF]['postDelay']=300
    assert ui.reward_delay(data)=={}
    assert not ui.common_tasks({ui.BASE:dict(algorithm='JustReturn',action='ClickRect',specificRect=[8,705,1,1])})

def test_official_hot_tasks_and_older_single_file_are_never_shadowed(tmp_path):
    task=dict(action='ClickRect',algorithm='JustReturn',specificRect=[0,719,1,1])
    path=tmp_path/'resource/tasks/tasks.json'
    put(path,{ui.BASE:task})
    assert ui.make(tmp_path)[0][ui.BASE]==dict(specificRect=[24,700,1,1])
    put(tmp_path/'cache/resource/tasks.json',{'other':{}})
    assert ui.make(tmp_path)==({},{})
    put(tmp_path/'cache/resource/tasks/tasks.json',{ui.BASE:{'preDelay':777}})
    assert ui.make(tmp_path)==({},{})
    assert json.loads(path.read_bytes())[ui.BASE]==task


@pytest.mark.parametrize('fault',['','busy','unowned','external','occupied','crash'])
def test_gui_seam_cleanup_and_unchanged_source(tmp_path,monkeypatch,fault):
    root=tmp_path/('.runtime_maa/MAA-App' if fault!='external' else 'user')
    monkeypatch.setattr(ui,'__file__',str(tmp_path/'ui.py'))
    import sys
    monkeypatch.delitem(sys.modules,'maa_connection_v1',raising=False)
    path=root/'resource/tasks/tasks.json'
    put(path,{ui.BASE:dict(action='ClickRect',algorithm='JustReturn',specificRect=[0,719,1,1])})
    original=path.read_bytes()
    marker=root/'cache/resource/tasks'/ui.FILE
    if fault=='occupied':put(marker,{'custom':{}})
    def launch():
        if fault in ('','crash'):
            assert json.loads(marker.read_bytes())[ui.BASE]['specificRect']==[24,700,1,1]
            if fault:raise RuntimeError('launch failed')
        elif fault=='occupied':assert json.loads(marker.read_bytes())=={'custom':{}}
        else:assert not marker.exists()
    app=NS(_RUN_SUMMARY={},MAA_ROOT=str(root),PKG='com.hypergryph.arknights.bilibili',
           _RUN_MUTEX_HANDLE=fault!='unowned',_maa_install_root=lambda:root,_maa_process_exists=lambda:fault=='busy',
           _launch_maa_for_background_control=launch)
    try:
        with ui.gui_resources(app):app._launch_maa_for_background_control()
    except RuntimeError as exc:
        assert fault=='crash' and str(exc)=='launch failed'
    assert marker.exists()==(fault=='occupied') and path.read_bytes()==original

@pytest.mark.parametrize('invalid',['none','bad','duplicate','older','future','good'])
def test_live_tip_consumer_preserves_drop_and_does_not_invent_farm(tmp_path,invalid):
    from datetime import datetime,timezone
    import arknights_daily_runtime_v12 as app
    from poll_frames_v1 import boundary
    from event_availability_v12 import choose_activity_material
    a=tmp_path/'activities.json';d=tmp_path/'depot.json';items=tmp_path/'items.json'
    rates=[dict(Value='AB-1',OrundumEfficiency='1.55'),dict(Value='AB-2',Drop='30201',orundumEfficiency=1.3)]
    if invalid=='bad':
        rates[0]['OrundumEfficiency']='NaN'
        rates[1]['orundumEfficiency']=-5
    if invalid=='none':rates=[dict(Value='AB-2',Drop='30201')]
    if invalid=='duplicate':rates.append(dict(Value='AB-1',OrundumEfficiency=8))
    put(a,{'Official':{'sideStoryStage':{'AB':dict(MinimumRequired='v99.1.0' if invalid=='older' else 'v6.21.1',
        Activity=dict(StageName='test',UtcStartTime='2026/12/02 12:00:00',UtcExpireTime='2026/12/16 03:59:59',TimeZone=8),Stages=rates)}}})
    put(d,dict(data={'30201':19},done=True,syncTime='2026-12-13T07:59:00Z'))
    put(items,{'30201':{'name':'糖'}})
    now=datetime(2026,12,20 if invalid=='future' else 13,8,tzinfo=timezone.utc)
    with patch.object(app,'_RUN_SUMMARY',{}),patch.object(app,'_maa_version_from_deps',return_value='6.23.5'),boundary(app):
        tip=app.build_maa_daily_stage_tip(now,a,d,items)
    if invalid=='future':assert not tip['active_side_stories'];return
    row=tip['active_side_stories'][0]
    assert [i['stage'] for i in row['stages']]==['AB-2']
    assert choose_activity_material(dict(stages=[dict(display='AB-2')],name='test'),tip)['stage']=='AB-2'
    if invalid=='good':
        assert row['orundum_stages'][0]==dict(stage='AB-1',orundum_per_sanity=1.55)
        assert row['stages'][0]['orundum_per_sanity']==1.3 and '1.55' in tip['text']
    elif invalid=='duplicate':assert len(row['orundum_stages'])==1 and row['orundum_stages'][0]['stage']=='AB-2'
    else:assert not row.get('orundum_stages')



def test_same_commit_alias_and_divergence(tmp_path):
    data=dict(status='identical',total_commits=0,base_commit={'sha':'d'*40},commits=[],ahead_by=0,behind_by=0)
    assert delta.analyze(tmp_path,'6.2.0','6.3.0',get=lambda *_:data)['status']=='identical'
    assert delta.cached(tmp_path,'6.2.0','6.3.0')['count']==0
    for name in ('diverged','behind'):
        assert not delta.analyze(tmp_path,'6.3.0','6.2.0',get=lambda *_:dict(data,status=name))['complete']


def test_last_verified_range_is_tagged_offline_and_not_reusable_for_other_install(tmp_path):
    def get(h,p):
        if h=='api.maa.plus':
            return dict(version='v6.2.0',details=dict(tag_name='v6.2.0',html_url=delta.release_url('6.2.0')))
        return fixture()(h,p)
    a=delta.requested(tmp_path,'6.1.0','stable',get)
    assert a['complete'] and a['count']==255 and a['fresh']
    def offline(*a):raise TimeoutError
    b=delta.requested(tmp_path,'6.1.0','stable',offline)
    assert b['checked_at']==a['checked_at'] and not b['fresh'] and b['count']==255
    assert not delta.requested(tmp_path,'6.1.1','stable',offline)['complete']
    f=delta._path(tmp_path,'6.1.0','6.2.0')
    data=json.loads(f.read_bytes())
    for mutate in ('source','before','commits','digest'):
        row=dict(data)
        row[mutate]=([data['commits'][0]]*254+[data['commits'][-1]]) if mutate=='commits' else 'not_official'
        if mutate!='digest':row['digest']=delta._seal(row)
        put(f,row)
        assert not delta.requested(tmp_path,'6.1.0','stable',offline)['complete']


def test_auto_without_gui_cache_is_project_only_and_deduplicates(tmp_path,monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(delta,'__file__',str(tmp_path/'logic.py'))
    app=NS(OUTPUT_DIR=tmp_path/'outputs')
    source=tmp_path/'maa'
    put(source/'config/gui.new.json',dict(Update=dict(CheckOnStartup=False,VersionType='Stable')))
    with patch.object(delta.threading,'Thread',lambda target,**k:NS(start=target)),patch.object(
            delta,'requested',side_effect=lambda out,v,k:dict(channel=k,complete=True)) as remote:
        delta.track(app,source,{},dict(version='6.23.5'))
        assert not remote.called
        path=Path(tmp_path/'.project-reasoning/PROJECT_LOOP.md')
        put(path,{})
        for _ in range(2):delta.track(app,source,{},dict(version='6.23.5'))
        assert [c.args[2] for c in remote.call_args_list]==['stable','alpha']
    assert not json.loads((source/'config/gui.new.json').read_bytes())['Update']['CheckOnStartup']


def test_stable_opt_out_never_applies_a_downloaded_package_or_accepts_modal(tmp_path,monkeypatch):
    import maa_daily_update_policy_v1 as policy
    import sys
    monkeypatch.setitem(sys.modules,'uiautomation',Mock())
    cfg=tmp_path/'config/gui.new.json'
    name='MAAComponent-OTA-v6.23.5_v6.23.6-alpha.1-win.zip'
    settings=dict(VersionType='Stable',UpdatePackage=name,AutoInstallUpdatePackage=False)
    put(cfg,dict(Update=settings))
    assert not policy.startup_allowed(dict(settings,AutoInstallUpdatePackage=True))
    assert policy.startup_allowed(dict(settings,UpdatePackage='official.zip',AutoInstallUpdatePackage=True))
    (tmp_path/name).touch()
    app=NS(MAA_CONFIG=cfg.parent,MAA_ROOT=tmp_path,OUTPUT_DIR=tmp_path/'out',_RUN_SUMMARY={},wait=Mock(),log=Mock(),
           _launch_maa_for_background_control=Mock(),_atomic_write_json=lambda p,d:put(type(tmp_path)(p),d),
           _maa_update_package=lambda root:dict(path=name),_maa_critical_files_healthy=lambda _:True)
    with policy.boundary(app),patch.object(policy,'update_dialog',return_value=(1,2)) as modal:
        assert not app._maa_update_package(tmp_path)
        app._launch_maa_for_background_control()
        assert not json.loads(cfg.read_bytes())['Update']['UpdatePackage']
        assert app._maa_daily_settle_initial_update()
        assert modal.call_args.args[-1] is False
    assert json.loads((app.OUTPUT_DIR/'maa_update_policy/deferred.json').read_bytes())['package']==name


def test_release_tracking_never_hides_a_fresh_target_behind_an_old_hint(tmp_path,monkeypatch):
    app=NS(OUTPUT_DIR=tmp_path)
    source=tmp_path/'maa'
    monkeypatch.setattr(delta,'__file__',str(tmp_path/'logic.py'))
    put(tmp_path/'.project-reasoning/PROJECT_LOOP.md',{})
    put(source/'cache/version/summary.json',{'alpha':dict(version='v6.2.1-alpha.1.g1111111')})
    latest='6.2.1-alpha.2.g2222222'
    previous=dict(status='complete',complete=True,base='6.2.0',target='6.2.1-alpha.1.g1111111')
    def channel(out,v,k):
        if k=='stable':
            return dict(status='unchanged',complete=True,channel=k,target=v,fresh=True)
        return dict(status='incomplete',complete=False,channel=k,base=v,target=latest,reason='http_403',fresh=True)
    with patch.object(delta.threading,'Thread',lambda target,**k:NS(start=target)),patch.object(
            delta,'requested',side_effect=channel),patch.object(delta,'analyze',return_value=previous) as fallback:
        delta.track(app,source,{},dict(version='6.2.0'))
    state=delta.read_message(tmp_path/'maa_update_policy/ranges.json')
    row=state['comparisons'][1]
    assert row['target']==latest and not row['complete'] and row['reason']=='http_403'
    assert state['retry'] and not fallback.called
