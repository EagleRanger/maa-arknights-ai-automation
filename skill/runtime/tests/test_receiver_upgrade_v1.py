"""Upgrade is a local diff; player data and original execution history do not move."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile
import pytest
import receiver_setup_v1 as setup
import receiver_upgrade_v1 as up
from test_receiver_entry_v1 import fixture,save


def zipped(path,files):
    with ZipFile(path,'w') as z:
        for n,v in files.items():z.writestr(up.PREFIX+n,v)
    return path


@pytest.fixture
def pair(tmp_path,monkeypatch):
    root=tmp_path/'installed';rt=root/'runtime';rt.mkdir(parents=True)
    profile,data=fixture(rt)
    save(profile,dict(data,daily_modules=['recruit','mall'],enable_sss_in_daily=False))
    setup.initialise(profile,rt)
    (root/'SKILL.md').write_text('old');save(root/'release.json',dict(repository=up.REPOSITORY,version='1.2.7'))
    names=[r['path'] for r in setup.read(rt/'SOURCE_MANIFEST.json')['files']]
    old={n:(root/n).read_bytes() for n in ['release.json','SKILL.md',up.MANIFEST]+['runtime/'+n for n in names]}
    new=dict(old);new['SKILL.md']=b'new handoff';new['runtime/ark.py']=b'# new implementation\n'
    new['release.json']=json.dumps(dict(repository=up.REPOSITORY,version='1.2.8')).encode()
    m=setup.read(rt/'SOURCE_MANIFEST.json')
    for row in m['files']:row['sha256']=up.HASH(new['runtime/'+row['path']])
    new[up.MANIFEST]=json.dumps(m).encode()
    release=tmp_path/'new';release.mkdir();(release/'SOURCE_MANIFEST.json').write_bytes(new[up.MANIFEST])
    monkeypatch.setattr(setup,'ROOT',release)
    monkeypatch.setattr(up,'maintenance_lock',nullcontext)
    return root,zipped(tmp_path/'old.zip',old),zipped(tmp_path/'new.zip',new)


def test_preview_apply_and_repeat_keep_original_data_and_binding(pair,tmp_path):
    root,old,new=pair;rt=root/'runtime'
    for n in ('runtime_state/accounts/player/progress.json','outputs/old_run/receipt.json','config/my-room.json','notes.local.json'):
        save(rt/n,{'private':'keep'})
    private={p:p.read_bytes() for p in rt.rglob('*.json') if p.name not in ('SOURCE_MANIFEST.json','receiver_binding_v1.json')}
    b=setup.read(root/up.BIND);before=(rt/'ark.py').read_bytes()
    preview=up.transfer(root,old,new)
    assert preview['status']=='review_before_apply' and (rt/'ark.py').read_bytes()==before
    result=up.transfer(root,old,new,apply=True,backup_parent=tmp_path/'backups')
    assert result['status']=='updated_preserving_local_data' and (Path(result['backup'])/'runtime/ark.py').read_bytes()==before
    assert all(p.read_bytes()==raw for p,raw in private.items())
    b2=setup.read(root/up.BIND)
    assert {k:v for k,v in b2.items() if k!='source_manifest_sha256'}=={k:v for k,v in b.items() if k!='source_manifest_sha256'}
    assert up.existing_card(root)['daily']==['recruit','mall']
    assert up.transfer(root,old,new,apply=True,backup_parent=tmp_path/'backups')['status']=='already_current'


def test_same_version_different_source_reports_baseline_without_touching_install(pair,tmp_path):
    root,old,new=pair
    _,files=up.bundle(old)
    different=dict(files)
    manifest=json.loads(files[up.MANIFEST])
    different[up.MANIFEST]=json.dumps(manifest,indent=4).encode()  # same version and source files, distinct accepted baseline identity
    other=zipped(tmp_path/'another-same-version.zip',different)
    before=(root/up.BIND).read_bytes()
    view=up.existing_card(root)
    row=up.transfer(root,other,new,apply=True,backup_parent=tmp_path/'backups')
    assert row['status']=='baseline_needs_review' and row['changed_files']==row['game_actions']==0
    assert row['bound_source_manifest_sha256']==view['bound_source_manifest_sha256']==up.HASH(files[up.MANIFEST])
    assert row['supplied_old_manifest_sha256']!=view['bound_source_manifest_sha256']
    assert (root/up.BIND).read_bytes()==before and not (tmp_path/'backups').exists()


def test_local_edit_or_live_owner_never_mutated(pair,tmp_path,monkeypatch):
    root,old,new=pair;rt=root/'runtime';(rt/'ark.py').write_text('# local')
    b=(root/up.BIND).read_bytes()
    r=up.transfer(root,old,new,apply=True,backup_parent=tmp_path/'backups')
    assert r['status']=='local_edits_need_merge' and r['conflicts']==['runtime/ark.py']
    assert r['review'][0]['route']=='private_code_review' and len({r['review'][0][k] for k in ('local','prior','incoming')})==3
    assert (root/up.BIND).read_bytes()==b and not (tmp_path/'backups').exists()
    save(rt/'runtime_state/public_receiver_owner.json',{'controller_pid':123,'run_id':'original'})
    monkeypatch.setattr('tools.ark_cooperation_control.process_alive',lambda _:True)
    assert up.existing_card(root)['status']=='wait_for_current_owner'
    with pytest.raises(ValueError,match='不热换'):up.transfer(root,old,new,apply=True)
    assert (rt/'ark.py').read_text()=='# local'


def test_private_pair_and_notes_survive_upgrade_preview(pair):
    root,old,new=pair
    save(root/'runtime/config/custom.local.json',{'private':'dont-print'})
    save(root/up.BIND,dict(setup.read(root/up.BIND),local_project={'root':'dont-print'}))
    prior=(root/up.BIND).read_bytes()
    card=up.existing_card(root)
    assert card['personal']['paired'] and 'config/custom.local.json' in card['personal']['review_only']
    r=up.transfer(root,old,new,apply=True)
    assert r['status']=='paired_install_review' and 'dont-print' not in str(r)
    assert (root/up.BIND).read_bytes()==prior


def test_fixed_data_location_and_legacy_absolute_binding(pair,tmp_path):
    import shutil
    root,_,_=pair;rt=root/'runtime';b=setup.read(root/up.BIND)
    assert b['profile']==setup.PROFILE
    save(root/up.BIND,dict(b,profile=str(rt/setup.PROFILE)))  # existing pre-relative version
    copied=tmp_path/'copy';shutil.copytree(root,copied)
    here=copied/'runtime'
    assert setup.bound_profile(here,setup.read(copied/up.BIND))==here/setup.PROFILE
    assert up.existing_card(copied)['data_locations']['逐账号进度与培养队列']=='runtime/runtime_state'
    changed=setup.read(here/setup.PROFILE);save(here/setup.PROFILE,dict(changed,account_key='other'))
    with pytest.raises(ValueError):setup.configured(root=here)


def test_failed_write_restores_only_release_files(pair,tmp_path,monkeypatch):
    root,old,new=pair;orig=up.replace;b=(root/up.BIND).read_bytes()
    def fail(path,raw):
        if path==root/up.BIND:raise OSError('simulated disk failure')
        return orig(path,raw)
    monkeypatch.setattr(up,'replace',fail)
    with pytest.raises(OSError,match='disk failure'):up.transfer(root,old,new,apply=True,backup_parent=tmp_path/'backup')
    assert (root/'SKILL.md').read_text()=='old' and (root/up.BIND).read_bytes()==b
    assert up.transfer(root,old,new)['status']=='review_before_apply'


@pytest.mark.parametrize('name',['runtime/config/receiver_profile.json','runtime/outputs/receipt.json','runtime/first-run.local.json',
                                 'runtime/.runtime_maa/MAA.exe','runtime/../outside.txt','runtime/Config/receiver_profile.json',
                                 'runtime/OUTPUTS/evidence.py','runtime/CON.py'])
def test_private_paths_never_accepted_in_zip(tmp_path,name):
    p=zipped(tmp_path/'bad.zip',{name:b'no'})
    with pytest.raises(ValueError):up.bundle(p)
