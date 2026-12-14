"""Exercise a standalone install without an author, a model bridge or a live desktop."""
import json
import pytest
from test_receiver_entry_v1 import fixture,save
import receiver_context_v1 as hand
import receiver_setup_v1 as setup
import ark


@pytest.fixture
def plain(tmp_path,monkeypatch):
    _,data=fixture(tmp_path)
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    for k in ('CODEX_HOME','CODEX_THREAD_ID','ARKNIGHTS_PROJECT_THREAD_ID'):
        monkeypatch.delenv(k,raising=False)
    save(tmp_path/setup.BINDING,dict(account_key=data['account_key'],bound_target=dict(package=data['game_package'])))
    return tmp_path,data


def test_one_agent_help_and_current(plain,capsys):
    root,_=plain
    with pytest.raises(SystemExit):ark.main(['--help'])
    assert 'project' not in capsys.readouterr().out
    assert ark.main(['current'])==0
    assert json.loads(capsys.readouterr().out)['status']=='no_active_receipt'
    assert hand.integration(root) is None
    save(root/setup.BINDING,dict(local_project={'root':'bad'}))
    with pytest.raises(ValueError):hand.integration(root)


def test_active_module_can_be_found_without_chat_history(plain):
    root,data=plain
    ptr=dict(run_id='receiver-once',controller_pid=201,account_key=data['account_key'],game_package=data['game_package'],
             output='outputs/sample',source_manifest_sha256='M')
    save(root/setup.BINDING,dict(setup.read(root/setup.BINDING),source_manifest_sha256='M'))
    save(root/hand.OWNER,ptr)
    save(root/'outputs/sample/receipt.json',dict(ptr,client=ptr['game_package'],status='running_module',
         requested_steps=[dict(key='stage',task='activity.stage')],in_flight='stage',results={}))
    assert hand.current(root,alive=lambda _:True)['next_action']['kind']=='read_only'
    assert hand.current(root,alive=lambda _:False)['next_action']['kind']=='readback_only'
    save(root/hand.OWNER,dict(ptr,source_manifest_sha256='old'))
    old=hand.current(root,alive=lambda _:False)
    assert old['status']=='previous_version_review' and old['in_flight']=='stage'
    assert old['next_action']['kind']=='readback_only' and 'argv' not in old['next_action']
    with pytest.raises(ValueError):hand.current(root,alive=lambda _:None)
    save(root/hand.OWNER,dict(ptr,account_key='other'))
    with pytest.raises(ValueError):hand.current(root)


def test_single_daily_handoff(plain,monkeypatch,capsys):
    root,data=plain
    rid='daily-20261212-one'
    hand.remember(root,data,rid)
    record=setup.read(root/hand.DAY)
    pid=record['controller_pid']
    out=root/'outputs';proof=out/'run_manifests'/(rid+'.json')
    save(proof,dict(run_id=rid,status='running'))
    check=out/'daily_cooperation'/rid/'checkpoint.json'
    save(check,dict(run_id=rid,status='waiting_for_ai',controller_pid=pid,
        cooperation=dict(event_id='sample',failure=dict(reason='navigation',observation={'evidence':['scene.png']}))))
    r=hand.current(root,alive=lambda _:True)
    assert r['next_action']=='review_current_scene' and r['attention']['event_id']=='sample'
    assert r['attention']['next_action']=='review_current_scene'
    assert hand.current(root,alive=lambda _:False)['next_action']=='reconcile_only'
    save(proof,dict(run_id=rid,status='completed',finished_at='done',cleanup_verified=True,business_complete=True))
    assert ark.main(['current'])==0
    received=json.loads(capsys.readouterr().out)
    assert received['business_complete'] and received['result_channel']=='chat_summary'
    assert received['run_id']==rid and received['next_action']=='report'
    monkeypatch.setattr(hand,'day',lambda:'2099-01-01')
    assert hand.current(root)['status']=='no_active_receipt'
    import event_store_review_v1 as store
    monkeypatch.setattr(store,'store_feedback',lambda *_:dict(action='readback_only'))
    assert hand.current(root)['next_action']=='readback_only'
