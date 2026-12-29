"""Acceptance seams: actual recipient binding, isolated writer and normal upgrade defaults."""
import json
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock,patch

import pytest
import maa_connection_v1 as con
import maa_portable_runtime_v1 as port
import maa_gui_workspace_v1 as works
import daily_portable_bootstrap_v1 as boot
import receiver_setup_v1 as setup


def make(p):
    for name in ('MAA.exe','MAA.dll','MaaCore.dll','MAA.deps.json','resource/item_index.json',
                 'resource/tasks/tasks.json','config/gui.new.json','debug/asst.log','old-update.zip'):
        target=p/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps({'note':'keep','Update':{'CheckOnStartup':True},'Timers':{'active':True}}) if name.endswith('.json') else name)
    return p


@pytest.fixture
def machine(tmp_path,monkeypatch):
    root=tmp_path/'fresh';root.mkdir()
    src=make(tmp_path/'External MAA')
    monkeypatch.setenv('ARKNIGHTS_MAA_ROOT',str(src));monkeypatch.delenv(con.CONTEXT,raising=False)
    return root,src,dict(mumu_root='mumu',python='python',game_package='com.hypergryph.arknights')


def test_survey_and_fresh_binding_no_mirror(machine):
    root,src,d=machine
    assert con.binding_choice(root,d)=={'mode':'installed','source':str(src)}
    def work():
        with setup.environment(d,root,operations=['operator.paradox']):
            a=Obj();port.bind(a)
            assert Path(a.MAA_PATH)==src/'MAA.exe' and not Path(a.MAA_LOG).is_relative_to(src)
            assert not boot.preflight()['tasks_writable']
            with pytest.raises(ValueError,match='不修改玩家'): 
                with boot.resource_paths():pytest.fail('writer entered installed tree')
    before={p.relative_to(src):p.stat().st_mtime_ns for p in src.rglob('*')}
    work()
    with setup.environment(d,root,operations=['daily.full']):
        assert boot.preflight()['private_on_run']
    assert not (root/'.runtime_maa').exists()
    assert before=={p.relative_to(src):p.stat().st_mtime_ns for p in src.rglob('*')}


def test_gui_writes_private_files_no_old_logs_or_update_archive(machine,monkeypatch):
    root,src,d=machine
    g=src/'config/gui.new.json';g.write_text(json.dumps(dict(note='keep',Update={'CheckOnStartup':True},Timers={'active':True},
        Gui={'RemoteControl':{'endpoint':'private'},'PostRunScript':'player-script','StartEmulator':True})))
    (src/'achievement').mkdir();(src/'achievement/player-run.png').write_bytes(b'private')
    original=g.read_bytes();tasks=(src/'resource/tasks/tasks.json').read_bytes()
    monkeypatch.setattr(con,'foreign_gui',lambda c:None)
    with setup.environment(d,root,operations=['daily.full'],launch=True):
        a=Obj();port.bind(a);active=Path(a.MAA_ROOT)
        assert active!=src and active.is_relative_to(root) and Path(a.MAA_PATH).parent==active
        assert boot.preflight()['tasks_writable']
        assert not (active/'old-update.zip').exists() and not (active/'debug/asst.log').exists()
        private=json.loads((active/'config/gui.new.json').read_text());assert private['Update']['CheckOnStartup'] is False
        assert 'Timers' not in private
        assert not (active/'achievement').exists() and 'RemoteControl' not in private['Gui']
        assert 'PostRunScript' not in private['Gui'] and private['Gui']['StartEmulator'] is False
        (active/'config/gui.new.json').write_text('{"UseGpu": false,"local":1}')
        (active/'resource/tasks/tasks.json').write_text('{"edited":true}')
    assert (src/'config/gui.new.json').read_bytes()==original and (src/'resource/tasks/tasks.json').read_bytes()==tasks
    assert works.prepare(root,src)==active and json.loads((active/'config/gui.new.json').read_text())['local']==1
    (src/'resource/version.json').write_text('{"upstream":"new"}')
    assert works.prepare(root,src)!=active


def test_old_binding_does_not_migrate_even_with_installed_maa(machine):
    root,src,d=machine;old=make(root/con.LEGACY)
    b=root/con.BINDING;b.parent.mkdir();b.write_text('{"account_key":"unchanged"}')
    with setup.environment(d,root,operations=['daily.full'],launch=True):
        assert con.context()['route']=='legacy_portable' and port.active_root()==old
    (old/'MAA.exe').unlink()
    with setup.environment(d,root):
        with pytest.raises(RuntimeError,match='portable MAA missing'):port.preflight()
    assert b.read_text()=='{"account_key":"unchanged"}' and not (root/con.VIEW).exists()


def test_later_writer_promotes_same_session_once(machine,monkeypatch):
    root,src,d=machine;monkeypatch.setattr(con,'foreign_gui',lambda c:None)
    a=Obj(_maa_task_queue_running=lambda:False,_close_maacore_screenshot_bridge=Mock())
    with setup.environment(d,root,operations=['module.audit'],launch=True):
        port.bind(a);con.before_operation(a,'module.audit');assert Path(a.MAA_ROOT)==src
        con.before_operation(a,'daily.collect');work=Path(a.MAA_ROOT)
        assert work!=src and con.context()['route']=='isolated_gui'
        con.before_operation(a,'base.infrast');assert Path(a.MAA_ROOT)==work
        assert a._close_maacore_screenshot_bridge.call_count==1


def test_ambiguous_and_busy_players_are_not_controlled(machine,monkeypatch):
    root,src,d=machine
    monkeypatch.setattr(con,'discovered',lambda e:[src,src.parent/'other'])
    with pytest.raises(ValueError,match='多套'):con.select(root,env={})
    c=con.plan(root,d,['operator.paradox'])
    with pytest.raises(RuntimeError,match='保留原窗口'):con.foreign_gui(c,[{'name':'MAA.exe','exe':str(src/'MAA.exe')}])
    with pytest.raises(RuntimeError):con.foreign_gui(c,[{'name':'MAA.Updater.exe','exe':None}])
    assert not (root/con.VIEW).exists()


def test_same_volume_external_cache_is_the_only_valid_write_target(machine,monkeypatch,tmp_path):
    root,src,d=machine
    cache=tmp_path/'other-volume'/'receiver-gui'
    monkeypatch.setattr(con,'workspace_cache',lambda *_:cache)
    monkeypatch.setattr(works,'workspace_cache',lambda *_:cache)
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path))
    monkeypatch.setattr(con,'foreign_gui',lambda *_:None)
    with setup.environment(d,root,operations=['activity.farm'],launch=True):
        view=port.active_root()
        assert not view.is_relative_to(root)
        assert boot.preflight()['tasks_writable']
        with boot.resource_paths() as actual:
            assert Path(actual['root'])==view
        for bad in (src,root,view.parent/'other'):
            with pytest.raises(ValueError):con.writable_root(bad,root)
        tag=view/works.META
        tag.write_text(json.dumps({'identity':view.parent.name,'source':str(tmp_path/'wrong')}))
        with pytest.raises(ValueError):port.preflight()


def test_explicit_invalid_does_not_fall_back_or_create_a_binding(machine,monkeypatch):
    import receiver_onboard_v1 as ob
    root,src,d=machine
    monkeypatch.setattr(ob,'survey',lambda *args:dict(missing={'MAA':'错误路径'},maa=None,instances=[]))
    report=ob.handoff(root=root,maa_root=str(root/'wrong'),answers=dict(confirmed=True))
    assert report['status']=='selected_maa_unavailable' and not (root/con.BINDING).exists()


def test_module_write_policy_and_nonshared_assets():
    assert not con.needs_private([{'task':'module.one','inputs':{'target_level':1}},'activity.signin','roguelike.rewards'])
    assert con.needs_private([{'task':'module.one','inputs':{'include_missions':True}}])
    assert works.static_asset(Path('resource/Arknights-Tile-Pos/test-stage.json'))
    assert not works.static_asset(Path('resource/Arknights-Tile-Pos/overview.json'))
    assert not works.static_asset(Path('cache/resource/tasks.json'))
    assert not works.static_asset(Path('resource/template/UiTheme/foo.png'))


def test_current_gui_does_not_require_legacy_file_or_rewrite_unchanged_port(tmp_path,monkeypatch):
    import arknights_daily_runtime_v12 as app
    cfg=tmp_path/'gui.new.json'
    cfg.write_text('{"untouched":true}')
    def save(path,body):Path(path).write_text(json.dumps(body))
    write=Mock(side_effect=save)
    log=Mock()
    for k,v in dict(DEVICE='127.0.0.1:16384',MAA_CONFIG=str(tmp_path),log=log,
                    _resolve_mumu_vm_index=lambda **_:0,_atomic_write_json=write,
                    subprocess=Obj(run=Mock()),_run_mumu=lambda *a,**kw:Obj(returncode=0,stdout='{"adb_port":16384}')).items():
        monkeypatch.setattr(app,k,v)
    assert app.detect_mumu_adb_port() and app.detect_mumu_adb_port()
    write.assert_called_once()
    assert json.loads(cfg.read_text())['untouched']
    assert not (tmp_path/'gui.json').exists()
    assert 'WARN' not in str(log.call_args_list)


def test_stage_table_only_hot_update_and_damaged_private_cache(machine):
    root,src,_=machine
    sub=Path('resource/tasks/Stages/DS.json')
    (src/sub).parent.mkdir(parents=True)
    (src/sub).write_text('{"v":1}')
    v1=works.prepare(root,src)
    assert works.prepare(root,src)==v1
    (src/sub).write_text('{"v":2}')
    v2=works.prepare(root,src)
    assert v1!=v2 and (v2/sub).read_bytes()==(src/sub).read_bytes()
    assert (v1/sub).read_text()=='{"v":1}'
    assert works.prepare(root,src)==v2
    (v2/sub).write_text('{"v":3}')
    with pytest.raises(ValueError,match='隔离任务资源'):works.prepare(root,src)


def test_direct_navigation_updates_adb_but_never_writes_gui(tmp_path,monkeypatch):
    import arknights_daily_runtime_v12 as app
    import maa_connection_v1 as connection
    connect,write,log=Mock(),Mock(),Mock()
    for k,v in dict(DEVICE='127.0.0.1:16384',MAA_CONFIG=str(tmp_path),log=log,
                    _resolve_mumu_vm_index=lambda **_:0,_atomic_write_json=write,
                    subprocess=Obj(run=connect),_run_mumu=lambda *a,**kw:Obj(returncode=0,stdout='{"adb_port":16384}')).items():
        monkeypatch.setattr(app,k,v)
    monkeypatch.setattr(connection,'context',lambda:{'route':'installed'})
    assert app.detect_mumu_adb_port()
    connect.assert_called_once()
    write.assert_not_called()
    assert 'WARN' not in str(log.call_args_list)
