"""Offline replay: cold MuMu timeout before the login screen; no live input."""
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
import daily_post_run_review_v2 as post
import owned_app_exit_v1 as shutdown
from daily_final_report_sink_v1 import write_json


def test_no_shell_in_normal_process_probe(monkeypatch):
    import daily_environment_gate_v22 as gate
    monkeypatch.setattr(gate, '_fallback_process_probe', lambda: NS(names={'MAA.exe', 'MuMuNxDevice.exe'}))
    legacy = Mock(side_effect=PermissionError)
    app = NS(_tasklist_snapshot=legacy)
    with shutdown.boundary(app):
        assert set(app._tasklist_snapshot().splitlines()) == {'MAA.exe', 'MuMuNxDevice.exe'}
    legacy.assert_not_called()
    assert app._tasklist_snapshot is legacy


@pytest.mark.parametrize('end,reason,ok', [(62, 'mumu_android_not_started', True),
    (80, 'mumu_android_not_started', False), (62, 'other', False)])
def test_slow_stop_is_one_request(end, reason, ok):
    now = [0]
    app = NS(MUMU_CLI='fake', _run_mumu=Mock(return_value=NS(returncode=0)),
             _RUN_SUMMARY={'environment_startup': dict(status='failed', reason=reason)})
    def read(_):
        return dict(index=0, is_android_started=False, is_process_started=now[0] < end)
    def sleep(seconds):
        now[0] += seconds
    def run():
        shutdown.stop_vm(app, read=read, clock=lambda: now[0], sleep=sleep)
    if ok:
        run()
        assert now[0] == end
    else:
        with pytest.raises(RuntimeError):
            run()
        assert now[0] == (75 if reason == 'mumu_android_not_started' else 35)
    app._run_mumu.assert_called_once_with('control', '-v', '0', 'shutdown', timeout=20)


@pytest.mark.parametrize('case', ['cold','wrong_run','active','nonzero','unknown','flag','home','effect','complete'])
def test_pre_game_receipt(tmp_path, monkeypatch, case):
    run = 'daily-cold'
    boot = tmp_path / 'outputs/bootstrap_receipts/daily-cold.json'
    path = tmp_path / 'outputs/run_manifests/daily-cold.json'
    gate = dict(status='failed_before_game_action', verified=True, game_actions=0,
                finalisation_policy='cleanup_and_report_only')
    summary = dict(run_evidence_boundary={'line': 1}, environment_gate=gate,
                   environment_startup=dict(status='failed', reason='mumu_android_not_started'))
    src = dict(run_id=run, status='partial_or_blocked', finished_at='12:11:44',
               cleanup_verified=False, business_complete=False)
    manifest = dict(src, run_summary=summary)
    if case == 'wrong_run': manifest['run_id'] = 'daily-other'
    if case == 'active': src.pop('finished_at')
    if case == 'nonzero': gate['game_actions'] = 1
    if case == 'unknown': gate.pop('game_actions')
    if case == 'flag': gate['verified'] = False
    if case == 'home': summary['login_visual'] = dict(home_verified=True)
    if case == 'effect': manifest['execution_accounting'] = dict(facts=[{'runs': 1}])
    if case == 'complete': src['business_complete'] = True
    boot.parent.mkdir(parents=True)
    path.parent.mkdir(parents=True)
    write_json(boot, dict(src, manifest_path=str(path)))
    write_json(path, manifest)
    monkeypatch.setattr(post.previous,'publish',lambda result,*_: result)
    if case != 'cold':
        with pytest.raises(ValueError):
            post.startup_review(boot, root=tmp_path)
        return
    out = post.startup_review(boot, root=tmp_path)
    assert out['findings'][0]['kind'] == 'environment_startup_failed'
    assert out['observations']['cleanup_verified'] is False and out['observations']['sanity'] is None
    assert out['game_actions'] == 0 and out['needs_project_review']
    assert post.startup_review(boot, root=tmp_path) == out
