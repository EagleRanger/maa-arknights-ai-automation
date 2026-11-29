"""Bounded read-only recovery from a completed native name/role recognition miss.

No ownership inference, development targets, scroll search, or battle actions.
Use the preserved live target page, or one uniquely named visible roster card;
otherwise recheck the same account home and retry native name+role once.
"""
import json
from pathlib import Path

from account_progress_v1 import account
from ark_host.cooperation_v1 import atomic_json
from scan_retry_v1 import norm, recover, roster_grid


def recognition_miss(result, name, role):
    if result.get('status') != 'locator_unverified':
        return False
    path = result.get('evidence')
    try:
        events = json.loads(Path(path).read_text('utf-8-sig'))
    except (ValueError, OSError, TypeError):
        return False
    complete = any(row.get('msg') == 3 and (row.get('details') or {}).get('taskchain') == 'OperProgress'
                   for row in events)
    misses = []
    for row in events:
        env = row.get('details') or {}
        if row.get('msg') == 20003 and env.get('what') == 'OperProgressDetail':
            misses.append(env.get('details') or {})
    return complete and len(misses) == 1 and misses[0].get('name') == name and misses[0].get('role') == role and (
        misses[0].get('result') == 'Failed' and misses[0].get('result_detail') == 'RecognitionFailed')


def visible_name(rows, name):
    if not roster_grid(rows):
        return None
    points = {(x, y) for text, x, y in rows if norm(text) == norm(name) and 35 < x < 1860
              and (500 < y < 600 or 980 < y < 1065)}
    return next(iter(points)) if len(points) == 1 else None


def run(app, goal, role, alias, output, *, expected_account, first_result,
        native=None, timeout=90):
    from module_target_flow_v1 import _shot, _tap
    from operator_module_queue_v1 import read_profile
    from operator_home_labels_v1 import observe_account
    from operator_readonly_locator_v1 import run as native_run
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    result = dict(status='locator_unverified', name=goal['name'], role=role,
                  first_result=first_result, retries=0, development_actions_requested=False,
                  ownership='not_inferred', evidence=str(out/'receipt.json'))
    def done(status, **facts):
        result.update(status=status, **facts)
        atomic_json(out/'receipt.json', result)
        return result
    def idle():
        return (app._maa_task_queue_running() is False and
                (not hasattr(app, '_RUN_MUTEX_HANDLE') or bool(app._RUN_MUTEX_HANDLE)))
    def read(tag):
        frame = _shot(app, out, tag)
        observed = read_profile(app, frame, goal, alias)
        return frame, observed
    try:
        expected = account(expected_account.get('client'), expected_account.get('uid'))
        if not idle() or not recognition_miss(first_result, goal['name'], role):
            return done('locator_recovery_not_safe')
        frame, observed = read('after_native_miss')
        if observed:
            return done('operator_page_located', method='live_profile_readback',
                        profile_frame=frame, profile_observation=observed)
        rows = frame['items']
        if roster_grid(rows):
            expanded = recover(app, frame['screenshot'], rows, target=goal['name'], roi=(30,430,1900,1070))
            point = visible_name(expanded, goal['name'])
            if point:
                if not idle():
                    return done('locator_recovery_not_safe')
                _tap(app, point)
                frame, observed = read('visible_card_readback')
                if not observed:
                    return done('locator_identity_unverified', profile_frame=frame)
                return done('operator_page_located', method='same_owner_visible_roster_name',
                            profile_frame=frame, profile_observation=observed)
        # No blind card/coordinate search. Reset only navigation from a proved
        # home, compare account again, and submit the same name+profession plan.
        if not idle() or not app.goto_main_menu():
            return done('locator_retry_home_unverified')
        actual, homes = observe_account(app)
        if actual != expected:
            return done('locator_retry_account_unverified', actual_account=actual)
        if not idle():
            return done('locator_recovery_not_safe')
        result.update(retries=1, retry_account=actual, identity_evidence=homes)
        retry = (native or native_run)(app, goal['name'], role, out/'native_retry_from_home',
                                      timeout=min(90, max(1, float(timeout))))
        result['native_retry'] = retry
        if retry.get('status') != 'operator_page_located' or not idle():
            return done('locator_unverified')
        frame, observed = read('native_retry_identity')
        if not observed:
            return done('locator_identity_unverified', profile_frame=frame)
        return done('operator_page_located', method='native_same_name_role_retry_from_verified_home',
                    profile_frame=frame, profile_observation=observed)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
        return done('locator_unverified', detail=str(exc))
