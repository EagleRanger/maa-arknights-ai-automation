"""One owned operator's minimum promotion/level, never an implicit MAX goal.

Native OperProgress 6.23.x has elite, NOT a general level parameter. Its elite
prerequisite may max the preceding phase and synthesize missing materials.
Only the final phase uses this module's separately verified exact-level UI.
No startup, combat, farming, purchasing, stamina refill or daily entry here.
"""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time


ROLES = {'WARRIOR': 'Warrior', 'PIONEER': 'Pioneer', 'MEDIC': 'Medic',
         'TANK': 'Tank', 'SNIPER': 'Sniper', 'CASTER': 'Caster',
         'SUPPORT': 'Support', 'SPECIAL': 'Special'}
CAPS = {1: (30,), 2: (30,), 3: (40, 55), 4: (45, 60, 70),
        5: (50, 70, 80), 6: (50, 80, 90)}


def _remaining(remaining, maximum):
    seconds = float(remaining()) if remaining is not None else float(maximum)
    if not math.isfinite(seconds) or seconds <= 0:
        raise RuntimeError('shared owner deadline exhausted; no further input')
    return min(float(maximum), seconds)


def _wait(app, seconds, remaining):
    app.wait(_remaining(remaining, seconds))


def _write(path, packet):
    path = Path(path)
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


def _character(app, operator, role, required_elite, required_level):
    if not isinstance(operator, str) or not operator.strip() or role not in ROLES.values():
        raise ValueError('one explicit operator and known role required')
    if type(required_elite) is not int or required_elite not in (0, 1, 2):
        raise ValueError('required_elite must be 0, 1 or 2')
    if type(required_level) is not int or not 1 <= required_level <= 90:
        raise ValueError('one explicit required_level 1..90 required')
    root = Path(app._maa_install_root())
    chars = json.loads((root/'resource/battle_data.json').read_text('utf-8'))['chars']
    hits = [(key, row) for key, row in chars.items() if row.get('name') == operator
            and ROLES.get(row.get('profession')) == role]
    if len(hits) != 1:
        raise ValueError('operator name/role not uniquely in native character catalog')
    char_id, char = hits[0]
    caps = CAPS.get(char.get('rarity'), ())
    if required_elite >= len(caps) or required_level > caps[required_elite]:
        raise ValueError('requested threshold exceeds this operator promotion/level cap')
    return char_id, char


def _snapshot(app, out, char_id, operator, expected_account, remaining=None):
    from receiver_box_v1 import fresh_box
    box = fresh_box(app, out, timeout=_remaining(remaining, 360))
    identity = box.get('account')
    if not identity or identity != expected_account or not box.get('identity_evidence'):
        raise ValueError('fresh UID/client evidence does not match expected account')
    hits = [row for row in box.get('own_opers', [])
            if row.get('id') == char_id and row.get('name') == operator and row.get('own') is True]
    if len(hits) != 1:
        raise ValueError('one current owned operator identity required, not support/recruitment')
    row = hits[0]
    if (type(row.get('elite')) is not int or row['elite'] not in (0, 1, 2)
            or type(row.get('level')) is not int or not 1 <= row['level'] <= 90
            or not box.get('evidence')):
        raise ValueError('fresh owned operator elite/level evidence unavailable')
    return dict(account=deepcopy(identity), operator=deepcopy(row),
                identity_evidence=box['identity_evidence'], evidence=box['evidence'])


def _satisfied(actual, elite, level):
    return actual['elite'] > elite or actual['elite'] == elite and actual['level'] >= level


def _promotion_gate(app, path, snapshot, role, char, out, remaining=None):
    """Admit only an owner-reviewed fresh direct-payment promotion quote.

    A quote JSON contains account, operator_id, operator, role, from_elite,
    to_elite, owner_pid, observed_at (timezone-aware ISO), all_requirements_visible
    and direct_payment_only=true, verified_by='execution_owner', evidence entries
    {path, sha256}, and resources {kind:'lmd'|'material', id, owned, required}.
    The execution owner reviews the COMPLETE real promotion page; booleans are
    not an OCR inference. No complete fresh proof means no native elite request.
    Current phase must already be maxed, so the quote cannot be invalidated by
    unquoted EXP/LMD spend inside native prerequisite leveling.
    """
    actual = snapshot['operator']
    if actual['level'] != CAPS[char['rarity']][actual['elite']]:
        return dict(status='promotion_prerequisite_level_required',
                    required_level=CAPS[char['rarity']][actual['elite']])
    if path is None:
        panel = capture_promotion_panel(app, actual['name'], role, out, before=snapshot,
                                        remaining=remaining)
        proof = _read_promotion_quote(app, panel, snapshot, role, char, remaining=remaining)
        if proof is None:
            return dict(status='promotion_quote_unverified', navigation=panel)
        if proof.get('status') != 'ready':
            return proof
        path = Path(out)/'promotion_quote.json'
        _write(path, proof)
    else:
        proof = json.loads(Path(path).read_text('utf-8'))
    expected = dict(account=snapshot['account'], operator_id=actual['id'],
                    operator=actual['name'], role=role, from_elite=actual['elite'],
                    to_elite=actual['elite']+1, owner_pid=os.getpid(),
                    all_requirements_visible=True, direct_payment_only=True)
    if any(proof.get(key) != value for key, value in expected.items()):
        return dict(status='promotion_quote_identity_or_scope_unverified')
    if proof.get('verified_by') not in ('execution_owner', 'script_panel_reader'):
        return dict(status='promotion_quote_verifier_unverified')
    timestamp = datetime.fromisoformat(proof.get('observed_at', ''))
    if timestamp.tzinfo is None or not 0 <= (datetime.now(timezone.utc)-timestamp).total_seconds() <= 180:
        return dict(status='promotion_quote_expired')
    evidence = proof.get('evidence')
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 4:
        return dict(status='promotion_quote_evidence_unverified')
    for item in evidence:
        source = Path(item['path'])
        if (not source.is_file() or source.suffix.lower() not in ('.png', '.jpg', '.jpeg')
                or hashlib.sha256(source.read_bytes()).hexdigest().upper() != str(item['sha256']).upper()):
            return dict(status='promotion_quote_evidence_unverified')
    resources = proof.get('resources')
    if (not isinstance(resources, list) or not resources
            or sum(row.get('kind') == 'lmd' for row in resources) != 1):
        return dict(status='promotion_quote_resources_unverified')
    seen = set()
    for row in resources:
        key = (row.get('kind'), row.get('id'))
        if (key[0] not in ('lmd', 'material') or not isinstance(key[1], str) or not key[1]
                or key in seen or type(row.get('owned')) is not int
                or type(row.get('required')) is not int or row['required'] <= 0
                or row['owned'] < row['required']):
            return dict(status='promotion_quote_resources_insufficient_or_unverified')
        seen.add(key)
    if proof['verified_by'] == 'script_panel_reader':
        inventory = proof.get('inventory_evidence') or {}
        lmd_row = next(row for row in resources if row['kind'] == 'lmd')
        if (inventory.get('account') != snapshot['account'] or not inventory.get('identity_evidence')
                or inventory.get('owned') != lmd_row['owned'] or type(inventory.get('taskid')) is not int):
            return dict(status='promotion_currency_source_unverified')
        source = Path(inventory.get('evidence', ''))
        if (not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest().upper()
                != str(inventory.get('sha256')).upper()):
            return dict(status='promotion_currency_source_unverified')
        if _depot_lmd_from_callbacks(json.loads(source.read_text('utf-8')), inventory['taskid']) != lmd_row['owned']:
            return dict(status='promotion_currency_source_unverified')
    return dict(status='direct_promotion_quote_verified', proof=str(Path(path)),
                evidence=evidence, quoted_costs=resources, to_elite=actual['elite']+1)


def _frame(app, out, tag):
    import shutil
    from PIL import Image
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out/(tag+'.png')
    if path.exists():
        raise ValueError('existing level-panel evidence preserved')
    source = Path(app.shot('threshold_'+tag))
    shutil.copy2(source, path)
    with Image.open(path) as image:
        if image.size not in ((1920, 1080), (1280, 720)):
            raise ValueError('unsupported level-panel screen geometry')
        size = image.size
    rows = app.ocr(str(path))
    result = dict(screenshot=str(path), size=list(size), items=rows,
                  captured_at=datetime.now(timezone.utc).isoformat())
    _write(path.with_suffix('.json'), result)
    return result


def _template_point(app, frame, key):
    """Match only native 6.23.x level controls in their declared native ROI.

    Returns real-screen coordinates. MAX can be recognized as a panel anchor
    but is never a click target of this module.
    """
    import cv2
    import numpy as np
    from PIL import Image
    root = Path(app._maa_install_root())
    tasks = json.loads((root/'resource/tasks/tasks.json').read_text('utf-8'))
    task = tasks[key]
    template = task.get('template')
    roi = task.get('roi')
    if not isinstance(template, str) or not isinstance(roi, list) or len(roi) != 4:
        raise ValueError('native level control resource unsupported')
    files = list((root/'resource/template').rglob(template))
    if len(files) != 1:
        raise ValueError('native level control template ambiguous or missing')
    with Image.open(frame['screenshot']) as image:
        native = np.array(image.convert('L').resize((1280, 720)))
    with Image.open(files[0]) as image:
        needle = np.array(image.convert('L'))
    x, y, w, h = roi
    haystack = native[y:y+h, x:x+w]
    if needle.shape[0] > h or needle.shape[1] > w:
        return None
    scores = cv2.matchTemplate(haystack, needle, cv2.TM_CCOEFF_NORMED)
    _, score, _, point = cv2.minMaxLoc(scores)
    if not np.isfinite(score) or score < .93:
        return None
    # Suppress one matched button; another separated high-confidence hit makes
    # the target ambiguous. Do not choose a random '+' from the whole page.
    px, py = point
    residual = scores.copy()
    radius_x, radius_y = max(4, needle.shape[1]//2), max(4, needle.shape[0]//2)
    residual[max(0, py-radius_y):py+radius_y+1, max(0, px-radius_x):px+radius_x+1] = -1
    if residual.size and float(residual.max()) >= .93:
        return None
    scale = frame['size'][0]/1280
    return (round((x+px+needle.shape[1]/2)*scale),
            round((y+py+needle.shape[0]/2)*scale))


def capture_level_panel(app, operator, role, out, *, before, remaining=None):
    """Open the exact owned operator's level panel, without any spend input.

    `before` is the fresh UID-bound snapshot produced by ensure_threshold.
    Kept separately so the original owner can collect a panel before the
    precise-level adapter is admitted; it never starts a second environment.
    """
    from operator_readonly_locator_v1 import run
    if (not before.get('account') or not before.get('identity_evidence')
            or before.get('operator', {}).get('name') != operator
            or before.get('operator', {}).get('own') is not True):
        raise ValueError('fresh owned operator identity required for panel navigation')
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA owns device before level-panel navigation')
    out = Path(out)
    located = run(app, operator, role, out/'readonly_locator', timeout=_remaining(remaining, 180))
    if located.get('status') != 'operator_page_located':
        return dict(status='operator_page_unverified', submitted=False, locator=located)
    profile = _frame(app, out, 'profile')
    # Name comes from the actual profile, not a card behind an overlay.
    scale = profile['size'][0]/1920
    names = {str(t).strip() for t, x, y in profile['items']
             if 0 <= x <= 625*scale and 670*scale <= y <= 865*scale}
    if operator not in names:
        return dict(status='operator_profile_name_unverified', submitted=False, profile=profile)
    plus = _template_point(app, profile, 'OperProgress@LevelUpPageEnter')
    if plus is None:
        return dict(status='level_panel_entry_unverified', submitted=False, profile=profile)
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA owns device at level-panel entry')
    _remaining(remaining, 1)
    app.tap(*plus)
    _wait(app, .8, remaining)
    panel = _frame(app, out, 'level_panel')
    char_id, char = _character(app, operator, role, before['operator']['elite'], before['operator']['level'])
    observed = level_panel_from_rows(panel, before, CAPS[char['rarity']][before['operator']['elite']])
    return dict(status='level_panel_observed' if observed else 'level_panel_unverified',
                submitted=False, locator=located, profile=profile, panel=panel,
                observed=observed, clicked_entry=list(plus),
                max_clicked=False, confirm_clicked=False)


def capture_promotion_panel(app, operator, role, out, *, before, remaining=None):
    """Open the owned operator's promotion quote, never its confirm button."""
    from operator_readonly_locator_v1 import run
    if (not before.get('account') or not before.get('identity_evidence')
            or before.get('operator', {}).get('name') != operator
            or before.get('operator', {}).get('own') is not True):
        raise ValueError('fresh owned operator identity required for promotion navigation')
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA owns device before promotion navigation')
    out = Path(out)
    located = run(app, operator, role, out/'readonly_locator', timeout=_remaining(remaining, 180))
    if located.get('status') != 'operator_page_located':
        return dict(status='operator_page_unverified', submitted=False, locator=located)
    profile = _frame(app, out, 'promotion_profile')
    scale = profile['size'][0]/1920
    names = {str(t).strip() for t, x, y in profile['items']
             if 0 <= x <= 625*scale and 670*scale <= y <= 865*scale}
    if operator not in names:
        return dict(status='operator_profile_name_unverified', submitted=False, profile=profile)
    entry = _template_point(app, profile, 'OperProgress@EliteUpPageEnter')
    if entry is None:
        return dict(status='promotion_entry_unverified', submitted=False, profile=profile)
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA owns device at promotion-panel entry')
    _remaining(remaining, 1)
    app.tap(*entry)
    _wait(app, .8, remaining)
    panel = _frame(app, out, 'promotion_panel')
    anchors = {key: _template_point(app, panel, key) for key in (
        'OperProgress@EliteUpPage', 'OperProgress@EliteUpPageConfirm')}
    return dict(status='promotion_panel_observed' if all(anchors.values()) else 'promotion_panel_unverified',
                submitted=False, locator=located, profile=profile, panel=panel,
                panel_anchors=anchors, clicked_entry=list(entry), confirm_clicked=False)


def promotion_quote_from_rows(frame, snapshot, role, char):
    """Read the real standard promotion layout; Highmore E1→E2 is the first sample.

    The leftmost ratio is LEVEL, not a material. LMD is a PRICE without an owned
    amount. The next three ratios are material owned/needed. Do not turn a
    yellow price, a missing orange warning, or an old balance into inventory.
    """
    from unicodedata import normalize
    scale = frame['size'][0]/1920
    rows = [(re.sub(r'\s+', '', normalize('NFKC', str(t))), x/scale, y/scale)
            for t, x, y in frame['items']]
    def values(rect):
        left, top, right, bottom = rect
        return {t for t, x, y in rows if left <= x <= right and top <= y <= bottom}
    actual = snapshot['operator']
    if actual['elite'] != 1 or char.get('rarity') not in (4, 5, 6):
        return None  # other resource-slot layouts need their own real sample
    prompt = '是否晋升'+actual['name']+'?'
    if prompt not in values((1230, 815, 1775, 915)):
        return None
    if ('精英阶段' not in values((100, 660, 450, 750))
            or '精英阶段' not in values((1090, 660, 1320, 750))
            or str(actual['elite']) not in values((180, 570, 290, 665))
            or str(actual['elite']+1) not in values((1130, 570, 1250, 665))):
        return None
    required_level = CAPS[char['rarity']][actual['elite']]
    level = values((95, 980, 215, 1045))
    if level != {str(required_level)+'/'+str(required_level)} or actual['level'] != required_level:
        return None
    prices = values((290, 980, 430, 1045))
    if len(prices) != 1 or not re.fullmatch(r'[1-9]\d*', next(iter(prices))):
        return None
    materials = []
    for slot, x in enumerate((564, 770, 976), 1):
        texts = values((x-78, 980, x+78, 1045))
        if len(texts) != 1:
            return None
        match = re.fullmatch(r'(\d+)/(\d+)', next(iter(texts)))
        if not match or int(match[2]) <= 0:
            return None
        materials.append(dict(kind='material', id='promotion_slot_'+str(slot),
                              owned=int(match[1]), required=int(match[2])))
    return dict(status='promotion_materials_short' if any(row['owned'] < row['required']
                for row in materials) else 'promotion_materials_ready',
                operator=actual['name'], from_elite=actual['elite'], to_elite=actual['elite']+1,
                required_level=required_level, lmd_required=int(next(iter(prices))),
                materials=materials, panel=frame['screenshot'])


def _depot_lmd_from_callbacks(events, taskid):
    values = []
    for event in events:
        envelope = event.get('details') or {}
        if (event.get('msg') != 20003 or envelope.get('taskchain') != 'Depot'
                or envelope.get('taskid', taskid) != taskid or envelope.get('what') != 'DepotInfo'):
            continue
        details = envelope.get('details') or {}
        if details.get('done') is not True:
            continue
        counts = details.get('data')
        if isinstance(counts, str):
            counts = json.loads(counts)
        lmd = counts.get('4001') if isinstance(counts, dict) else None
        if type(lmd) is int and lmd >= 0:
            values.append(lmd)
    if not values or len(set(values)) != 1:
        raise ValueError('current complete native Depot LMD balance unavailable or contradictory')
    return values[-1]


def _fresh_lmd(app, out, expected_account, remaining=None):
    from maa_utility_custom_v1 import _submit
    from operator_home_labels_v1 import observe_account
    _remaining(remaining, 1)
    if app._maa_task_queue_running() is not False or not app.goto_main_menu():
        raise ValueError('LMD inventory scan needs owned idle home')
    identity, before = observe_account(app)
    if identity != expected_account or not before:
        raise ValueError('LMD inventory account mismatch before scan')
    native = _submit(app, 'Depot', {}, 'promotion_lmd_inventory', out,
                     timeout=_remaining(remaining, 360))
    if native.get('status') != 'native_completed_effect_pending' or native.get('timed_out'):
        raise RuntimeError('current native Depot scan incomplete')
    source = Path(native['callbacks'])
    owned = _depot_lmd_from_callbacks(json.loads(source.read_text('utf-8')), native['taskid'])
    _remaining(remaining, 1)
    if app._maa_task_queue_running() is not False or not app.goto_main_menu():
        raise ValueError('LMD scan did not return to owned home')
    identity, after = observe_account(app)
    if identity != expected_account or not after:
        raise ValueError('LMD inventory account mismatch after scan')
    return dict(account=identity, owned=owned, evidence=str(source), taskid=native['taskid'],
                sha256=hashlib.sha256(source.read_bytes()).hexdigest().upper(),
                identity_evidence=[*before, *after], observed_at=datetime.now(timezone.utc).isoformat())


def _read_promotion_quote(app, navigation, snapshot, role, char, remaining=None):
    if navigation.get('status') != 'promotion_panel_observed':
        return None
    panel = navigation['panel']
    parsed = promotion_quote_from_rows(panel, snapshot, role, char)
    if parsed is None:
        from scan_retry_v1 import recover
        scale = panel['size'][0]/1920
        retry = dict(panel, items=recover(app, panel['screenshot'], panel['items'],
            roi=tuple(round(v*scale) for v in (80, 560, 1790, 1050))))
        parsed = promotion_quote_from_rows(retry, snapshot, role, char)
    if parsed is None or parsed['status'] == 'promotion_materials_short':
        return parsed
    # Direct materials are sufficient. Only now read a current currency balance;
    # the quote page itself shows price, never the available LMD.
    out = Path(panel['screenshot']).parent
    inventory = _fresh_lmd(app, out/'lmd_inventory', snapshot['account'], remaining)
    if inventory['owned'] < parsed['lmd_required']:
        return dict(parsed, status='promotion_lmd_short', lmd_inventory=inventory)
    # Depot navigation changed the screen. Reopen/re-read the real quote rather
    # than attributing a stale panel to the current input boundary.
    navigation = capture_promotion_panel(app, snapshot['operator']['name'], role,
        out/'after_inventory', before=snapshot, remaining=remaining)
    if navigation.get('status') != 'promotion_panel_observed':
        return dict(status='promotion_quote_recheck_unverified', navigation=navigation)
    panel = navigation['panel']
    parsed = promotion_quote_from_rows(panel, snapshot, role, char)
    if parsed is None or parsed['status'] != 'promotion_materials_ready':
        return parsed
    source = Path(panel['screenshot'])
    actual = snapshot['operator']
    return dict(status='ready', account=snapshot['account'], operator_id=actual['id'],
        operator=actual['name'], role=role, from_elite=actual['elite'], to_elite=actual['elite']+1,
        owner_pid=os.getpid(), observed_at=panel.get('captured_at') or datetime.fromtimestamp(
            source.stat().st_mtime, timezone.utc).isoformat(),
        all_requirements_visible=True, direct_payment_only=True, verified_by='script_panel_reader',
        evidence=[dict(path=str(source), sha256=hashlib.sha256(source.read_bytes()).hexdigest().upper())],
        inventory_evidence=inventory,
        resources=[dict(kind='lmd', id='4001', owned=inventory['owned'], required=parsed['lmd_required']),
                   *parsed['materials']])


def level_panel_from_rows(frame, before, cap):
    """Two independent live target numbers identify the vertical level picker.

    Native templates were made for a different confirm state. On the observed
    screen there is NO plus/minus control: a vertical wheel supplies the target
    and the right-bottom button opens the spending preview.
    """
    from unicodedata import normalize
    scale = frame['size'][0]/1920
    rows = [(re.sub(r'\s+', '', normalize('NFKC', str(t))).upper(), x/scale, y/scale)
            for t, x, y in frame['items']]
    def words(rect):
        l, t, r, b = rect
        return {s for s, x, y in rows if l <= x <= r and t <= y <= b}
    buttons = [(s, x, y) for s, x, y in rows if s in ('确定', '确认', '取消')
               and 350 <= x <= 1915 and 180 <= y <= 1050]
    edit_cancel = [(x, y) for s, x, y in buttons if s == '取消' and 1690 <= x <= 1915 and 590 <= y <= 680]
    edit_confirm = [(x, y) for s, x, y in buttons if s == '确定' and 1690 <= x <= 1915 and 690 <= y <= 790]
    editing = len(buttons) == 2 and len(edit_cancel) == len(edit_confirm) == 1
    if buttons and not editing:
        return None  # other/central material-confirm overlays are not a wheel
    if any('计算中' in text or '加载中' in text for text, _, _ in rows):
        return None
    if ('目标等级' not in words((540, 595, 770, 665))
            or 'TARGET' not in words((1555, 440, 1840, 515))):
        return None
    secondary = {int(match[1]) for s in words((975, 595, 1110, 665))
                 if (match := re.fullmatch(r'LV([1-9]\d?)', s))}
    if len(secondary) != 1:
        return None
    target = next(iter(secondary))
    ring = [(int(s), x, y) for s, x, y in rows if 1260 <= x <= 1510
            and 350 <= y <= 610 and s == str(target)]
    if len(ring) != 1:
        return None
    selected, x, y = ring[0]
    if not before['operator']['level'] <= selected <= cap:
        return None
    adjacent = {value: [(xx, yy) for s, xx, yy in rows if 1250 <= xx <= 1510
                       and 0 <= yy <= 850 and s == str(value)]
                for value in (selected-1, selected+1)}
    quote_signature = sorted(s for s, xx, yy in rows
                             if 60 <= xx <= 1120 and 850 <= yy <= 1045)
    if len(quote_signature) < 5:
        return None
    return dict(target=selected, cap=cap, ring_center=[round(x*scale), round(y*scale)],
                adjacent={str(value): [round(points[0][0]*scale), round(points[0][1]*scale)]
                          for value, points in adjacent.items() if len(points) == 1},
                screen_scale=scale, panel=frame['screenshot'], quote_signature=quote_signature,
                editing_mode=editing)


def wait_level_stable(app, initial, before, cap, out, *, remaining=None, tag='stable'):
    """Wait through wheel motion/calculation, then require TWO agreeing frames."""
    current = initial
    previous = None
    frames = []
    deadline = time.monotonic()+_remaining(remaining, 25)
    for index in range(20):
        observed = level_panel_from_rows(current, before, cap)
        if observed:
            fingerprint = (observed['target'], observed['quote_signature'])
            if previous == fingerprint and frames and frames[-1] != current['screenshot']:
                return dict(status='level_preview_stable', observed=observed, frame=current,
                            stable_frames=[frames[-1], current['screenshot']])
            previous = fingerprint
            frames.append(current['screenshot'])
        else:
            previous = None
        if time.monotonic() >= deadline:
            break
        _wait(app, .9, remaining)
        current = _frame(app, out, tag+'_'+str(index+1))
    return dict(status='level_preview_not_stable', submitted=False, frame=current,
                stable_frames=frames[-2:])


def select_level_preview(app, initial, before, target, cap, out, *, remaining=None):
    """Only adjust the observed wheel; this function never opens a spend dialog."""
    if type(target) is not int or not before['operator']['level'] <= target <= cap:
        raise ValueError('explicit in-phase target within current..cap required')
    out = Path(out)
    current = initial
    steps = []
    stalls = 0
    maximum_steps = min(180, 2*abs(target-before['operator']['level'])+12)
    for index in range(maximum_steps):
        stable = wait_level_stable(app, current, before, cap, out, remaining=remaining,
                                  tag='stable_'+str(index))
        if stable['status'] != 'level_preview_stable':
            return dict(stable, submitted=False, steps=steps)
        current, observed = stable['frame'], stable['observed']
        if observed['target'] == target:
            return dict(status='target_preview_verified', submitted=False, target=target,
                        observed=observed, frame=current, steps=steps,
                        stable_frames=stable['stable_frames'])
        direction = 1 if observed['target'] < target else -1
        adjacent = observed['adjacent'].get(str(observed['target']+direction))
        if adjacent is None:
            return dict(status='adjacent_level_unverified', submitted=False, frame=current, steps=steps)
        x, y = observed['ring_center']
        delta = y-adjacent[1]
        scale = observed['screen_scale']
        if not 120*scale <= abs(delta) <= 320*scale:
            return dict(status='level_wheel_geometry_unverified', submitted=False, frame=current, steps=steps)
        if app._maa_task_queue_running() is not False:
            raise ValueError('MAA owns device at level-wheel adjustment')
        _remaining(remaining, 1)
        # Try the actually visible adjacent number, never a guessed '+' and
        # never the fixed edit-confirm button. If that only enters edit mode or
        # does not move, use one moderate gesture and read back the REAL target.
        # The real 76px/1200ms gesture did not cross a cell; 255px crossed several.
        action = 'tap_adjacent' if stalls == 0 else 'swipe'
        if action == 'tap_adjacent':
            app.tap(*adjacent)
            gesture = list(adjacent)
        else:
            delta = 170*scale if delta > 0 else -170*scale
            gesture = [x, y, x, round(y+delta)]
            app.swipe(*gesture, dur=350)
        _wait(app, .5, remaining)
        new = _frame(app, out, 'step_'+str(index+1))
        settled = wait_level_stable(app, new, before, cap, out, remaining=remaining,
                                   tag='after_'+str(index+1))
        if settled['status'] != 'level_preview_stable':
            return dict(settled, submitted=False, steps=steps)
        new, after = settled['frame'], settled['observed']
        steps.append(dict(from_target=observed['target'], requested_adjacent=observed['target']+direction,
                          observed_target=after['target'] if after else None,
                          action=action, gesture=gesture, frame=new['screenshot']))
        stalls = stalls+1 if after['target'] == observed['target'] else 0
        current = new
        if stalls >= 2:
            return dict(status='level_wheel_no_progress', submitted=False, frame=current, steps=steps)
    return dict(status='level_wheel_step_limit', submitted=False, frame=current, steps=steps)


def authorization_for_goal(account, operator_id, role, required_elite, required_level, *, purpose, source):
    """Carry an ALREADY selected --prepare business goal to its payment point.

    This is an in-memory scope packet, not an authorization file, new user
    approval, or authority inferred from a successful preview. The command
    consumer constructs it from its approved named module/paradox requirement.
    """
    if (not isinstance(account, dict) or not account.get('client')
            or not re.fullmatch(r'\d{6,12}', str(account.get('uid', '')))
            or not isinstance(operator_id, str) or not operator_id
            or role not in ROLES.values() or type(required_elite) is not int
            or required_elite not in (0, 1, 2) or type(required_level) is not int
            or not 1 <= required_level <= 90
            or purpose not in ('module_selected', 'paradox_prerequisite', 'explicit_user')
            or not isinstance(source, str) or not source.strip()):
        raise ValueError('selected real business goal scope required')
    return dict(account=deepcopy(account), operator_id=operator_id, role=role,
                required_elite=required_elite, required_level=required_level,
                purpose=purpose, source=source)


def _spend_allowed(permission, snapshot, role, elite, level, char):
    """Caller supplies the actual selected business goal, not a test PASS flag."""
    if not isinstance(permission, dict):
        return False
    if (permission.get('account') != snapshot['account']
            or permission.get('operator_id') != snapshot['operator']['id']
            or permission.get('role') != role
            or permission.get('purpose') not in ('module_selected', 'paradox_prerequisite', 'explicit_user')
            or not isinstance(permission.get('source'), str) or not permission['source'].strip()
            or type(permission.get('required_elite')) is not int
            or type(permission.get('required_level')) is not int):
        return False
    approved_elite, approved_level = permission['required_elite'], permission['required_level']
    return ((elite == approved_elite and level == approved_level)
            or (elite < approved_elite and level == CAPS[char['rarity']][elite]))


def _badge_present(frame, rect):
    from PIL import Image
    scale = frame['size'][0]/1920
    box = tuple(round(value*scale) for value in rect)
    with Image.open(frame['screenshot']) as image:
        pixels = list(image.convert('RGB').crop(box).getdata())
    return sum(r >= 230 and 65 <= g <= 180 and b <= 55 for r, g, b in pixels) >= len(pixels)*.1


def level_quote_from_frame(app, frame, before, target, cap):
    """Strict selected-record counts, total EXP, price and safe inventory bound."""
    from decimal import Decimal
    from unicodedata import normalize
    observed = level_panel_from_rows(frame, before, cap)
    if not observed or observed['target'] != target or not observed['editing_mode']:
        return None
    scale = frame['size'][0]/1920
    rows = list(frame['items'])
    def texts(rect):
        l, t, r, b = rect
        return {re.sub(r'\s+', '', normalize('NFKC', str(s))).upper()
                for s, x, y in rows if l <= x/scale <= r and t <= y/scale <= b}
    slots = ((190, 792, 270, 858), (405, 792, 480, 858),
             (615, 792, 690, 858), (820, 792, 900, 858))
    records = []
    for index, (rect, x, weight) in enumerate(zip(slots, (182, 383, 592, 799), (2000, 1000, 400, 200))):
        have = texts((x-65, 905, x+65, 975))
        if len(have) != 1 or not next(iter(have)).isdigit():
            return None
        selected = texts(rect)
        if not selected and _badge_present(frame, rect):
            from scan_retry_v1 import recover
            rows = recover(app, frame['screenshot'], rows,
                           roi=tuple(round(v*scale) for v in rect))
            selected = texts(rect)
        if selected:
            if len(selected) != 1 or not next(iter(selected)).isdigit():
                return None
            quantity = int(next(iter(selected)))
        elif _badge_present(frame, rect):
            return None
        else:
            quantity = 0  # verified absence of an orange selected-quantity badge
        available = int(next(iter(have)))
        if quantity > available:
            return None
        records.append(dict(item_id=str(2004-index), selected=quantity, owned=available, exp_each=weight))
    price = texts((995, 790, 1125, 858))
    totals = texts((560, 690, 910, 775))
    experience = [int(s[1:]) for s in totals if re.fullmatch(r'\+[1-9]\d*', s)]
    if (len(price) != 1 or not next(iter(price)).isdigit() or len(experience) != 1
            or sum(row['selected']*row['exp_each'] for row in records) != experience[0]):
        return None
    balance = texts((925, 900, 1100, 980))
    if len(balance) != 1:
        return None
    display = next(iter(balance))
    match = re.fullmatch(r'(\d+(?:\.\d+)?)(万|亿)?', display)
    if not match:
        return None
    factor = 10000 if match[2] == '万' else 100000000 if match[2] == '亿' else 1
    precision = len(match[1].partition('.')[2])
    # Subtract one displayed unit for abbreviated balances: both rounding and
    # truncation are then safely below the true balance; do not claim an exact UID stock.
    lower = int(Decimal(match[1])*factor) - (int(Decimal(factor)/(10**precision)) if match[2] else 0)
    lmd = int(next(iter(price)))
    if lmd <= 0 or lower < lmd:
        return None
    return dict(target=target, records=records, exp=experience[0], lmd=lmd,
                lmd_owned_lower_bound=max(0, lower), lmd_display=display,
                confirm=[round(1785*scale), round(735*scale)], frame=frame['screenshot'])


def profile_level_from_rows(frame, operator):
    scale = frame['size'][0]/1920
    rows = [(str(t).strip(), x/scale, y/scale) for t, x, y in frame['items']]
    if not any(t == operator and 0 <= x <= 625 and 670 <= y <= 865 for t, x, y in rows):
        return None
    if not any(t.upper() == 'EXP' and 1470 <= x <= 1670 and 160 <= y <= 250 for t, x, y in rows):
        return None
    if not any(re.fullmatch(r'RANK\s*[1-7]', t.upper()) and 1690 <= x <= 1900
               and 500 <= y <= 610 for t, x, y in rows):
        return None
    levels = {int(t) for t, x, y in rows if 1310 <= x <= 1450 and 160 <= y <= 245
              and re.fullmatch(r'[1-9]\d?', t)}
    return next(iter(levels)) if len(levels) == 1 else None


def reconcile_level_commit(app, out, *, remaining=None):
    """Read a submitted level action; never accept or dismiss an unknown popup."""
    out = Path(out)
    journal = out/'commit.json'
    packet = json.loads(journal.read_text('utf-8'))
    import uuid
    frame = _frame(app, out, 'reconcile_'+uuid.uuid4().hex)
    if profile_level_from_rows(frame, packet['operator']) is None:
        return dict(status='level_submission_pending_confirmation_or_readback', submitted=True,
                    after=frame, journal=str(journal), automatic_second_confirmation=False)
    before = packet['before']
    after = _snapshot(app, out/('after_owned_'+uuid.uuid4().hex), before['operator']['id'],
                      packet['operator'], before['account'], remaining)
    actual = after['operator']
    status = 'level_verified' if actual['elite'] == packet['elite'] and actual['level'] == packet['level'] else 'level_effect_unverified'
    packet.update(status=status, after=after)
    _write(journal, packet)
    return dict(status=status, submitted=True, after_snapshot=after, quote=packet['quote'],
                journal=str(journal))


def commit_level_preview(app, operator, role, elite, level, out, *, before,
                         spend_authorization=None, remaining=None):
    """Re-read preserved preview and submit ONCE only for an authorized real goal.

    An unfamiliar secondary confirmation is preserved for review, never blindly
    accepted. The caller must reuse this output when reconciling a possible spend.
    """
    _, char = _character(app, operator, role, elite, level)
    if (before['operator']['name'] != operator or before['operator']['elite'] != elite
            or before['operator']['own'] is not True):
        raise ValueError('owned current-phase operator snapshot required')
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    journal = out/'commit.json'
    if journal.exists():
        return dict(status='prior_level_submission_needs_readback', submitted=True,
                    journal=str(journal))
    current = _frame(app, out, 'pre_commit_live')
    stable = wait_level_stable(app, current, before, CAPS[char['rarity']][elite], out,
                              remaining=remaining, tag='pre_commit_stable')
    if stable['status'] != 'level_preview_stable':
        return dict(stable, submitted=False)
    quote = level_quote_from_frame(app, stable['frame'], before, level, CAPS[char['rarity']][elite])
    if quote is None:
        return dict(status='level_quote_unverified', submitted=False, stable=stable)
    if not _spend_allowed(spend_authorization, before, role, elite, level, char):
        return dict(status='level_spend_not_authorized', submitted=False, quote=quote, stable=stable)
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA owns device at exact-level spending boundary')
    _remaining(remaining, 1)
    packet = dict(status='pending', account=before['account'], operator=operator, role=role,
                  elite=elite, level=level, before=before, quote=quote, authorization=spend_authorization,
                  stable_frames=stable['stable_frames'])
    _write(journal, packet)
    app.tap(*quote['confirm'])
    _wait(app, 1, remaining)
    after = _frame(app, out, 'after_first_confirmation')
    packet.update(status='submitted_needs_effect_or_secondary_confirmation_review', after=after)
    _write(journal, packet)
    if profile_level_from_rows(after, operator) is not None:
        return reconcile_level_commit(app, out, remaining=remaining)
    return dict(status='level_submission_pending_confirmation_or_readback', submitted=True,
                quote=quote, after=after, journal=str(journal), automatic_second_confirmation=False)


def _exact_level(app, operator, role, elite, level, out, before, remaining=None, spend_authorization=None):
    """Prepare the exact observed wheel target; admit spending separately."""
    panel = capture_level_panel(app, operator, role, out, before=before, remaining=remaining)
    if panel.get('status') != 'level_panel_observed' or not panel.get('panel'):
        return dict(status='level_adapter_unverified', submitted=False,
                    required_elite=elite, required_level=level, navigation=panel)
    _, char = _character(app, operator, role, elite, level)
    preview = select_level_preview(app, panel['panel'], before, level,
        CAPS[char['rarity']][elite], Path(out)/'selection', remaining=remaining)
    if preview['status'] != 'target_preview_verified':
        return dict(preview, navigation=panel)
    return commit_level_preview(app, operator, role, elite, level, Path(out)/'commit',
        before=before, spend_authorization=spend_authorization, remaining=remaining)


def ensure_threshold(app, operator, role, required_elite, required_level, out,
                     expected_account=None, *, promotion_quote=None, remaining=None, spend_authorization=None):
    """Meet one explicit threshold and return fresh before/after evidence.

    expected_account is mandatory for resource-consuming work. It is not
    inferred from a historical account file or borrowed from another queue.
    The caller owns the device and supplies authority for EXP/LMD/material
    spending; no medicine/originium purchase or independent farming exists.
    A persisted submission of unknown outcome is read back, never resubmitted.
    """
    char_id, char = _character(app, operator, role, required_elite, required_level)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    receipt = out/'receipt.json'
    target = dict(id=char_id, name=operator, role=role,
                  required_elite=required_elite, required_level=required_level)
    result = dict(schema_version=1, target=target, status='not_started',
                  before=None, after=None, submissions=[], resource_costs=None,
                  resource_costs_verified=False, combat_requested=False,
                  medicine_or_originium_requested=False)
    previous = json.loads(receipt.read_text('utf-8')) if receipt.exists() else None
    if previous and previous.get('target') != target:
        raise ValueError('threshold output belongs to a different target; preserve evidence')
    if expected_account is None:
        result['status'] = 'expected_account_required'
        if not previous:
            _write(receipt, result)
        return result
    if app._maa_task_queue_running() is not False:
        raise ValueError('MAA queue owns device; preserve scene')
    if previous:
        result = deepcopy(previous)  # a failed reconciliation must not erase pending spend evidence
    # Each reconciliation has a new evidence location. Existing evidence is
    # preserved; the fresh_box transport itself refuses to overwrite callbacks.
    import uuid
    try:
        previous_supply=(previous or {}).get('material_supply') or {}
        factory=previous_supply.get('factory') or {}
        from dualchip_mfg_v1 import outstanding
        factory=outstanding(app,out/'materials'/'factory',expected_account) or factory
        supply_resume=bool(previous_supply) or (previous or {}).get('status')=='promotion_materials_short'
        if factory.get('submitted') and factory.get('status')!='manufactured_verified':
            # Even if someone already promoted the operator, settle the original
            # station loan first. A resume must never submit another batch.
            from dualchip_mfg_v1 import service as reconcile_factory
            from promotion_material_supply_v1 import finish_factory
            recovered=reconcile_factory(app,out/'materials'/'factory',role=factory.get('role',role),required=factory['required'],
                                expected_account=expected_account,remaining=remaining,resume_only=True)
            recovered=finish_factory(app,out/'materials'/'factory',recovered,remaining=remaining)
            result['material_supply']=dict(previous_supply,factory=recovered,status=recovered['status'])
            if recovered['status'] not in ('manufactured_verified','no_pending_manufacturing_transaction'):
                result['status']=recovered['status'];_write(receipt,result);return result
        observation = _snapshot(app, out/('before_'+uuid.uuid4().hex), char_id,
                                operator, expected_account, remaining)
        actual = observation['operator']
        if actual['elite'] >= len(CAPS[char['rarity']]) or actual['level'] > CAPS[char['rarity']][actual['elite']]:
            raise ValueError('owned operator level inconsistent with character cap')
        preparation = (previous or {}).get('preparation') or {}
        continue_prepared = (previous and not previous.get('submissions') and preparation
            and actual['elite'] == preparation.get('elite') and actual['level'] == preparation.get('level'))
        safe_supply_resume=supply_resume and all(s.get('outcome')=='readback' for s in (previous or {}).get('submissions',[]))
        if previous and not continue_prepared and not safe_supply_resume:
            result = deepcopy(previous)
            result['after'] = observation
            exact = [row for row in previous.get('submissions', []) if row.get('kind') == 'exact_level']
            if exact and actual['elite'] == exact[-1]['elite'] and actual['level'] > exact[-1]['level']:
                result['status'] = 'exact_level_effect_unverified'
            elif _satisfied(actual, required_elite, required_level):
                result['status'] = 'threshold_verified'
            elif previous.get('submissions'):
                result['status'] = 'prior_submission_needs_readback'
            else:
                result['status'] = 'prior_attempt_no_submission'
            _write(receipt, result)
            return result
        if result['before'] is None:
            result['before'] = observation
        result['after'] = observation
        if _satisfied(actual, required_elite, required_level):
            result['status'] = 'already_at_threshold'
            _write(receipt, result)
            return result
        if actual['elite'] < required_elite:
            cap = CAPS[char['rarity']][actual['elite']]
            if actual['level'] < cap:
                # Necessary promotion prerequisite, explicitly bounded by the
                # selected final business goal. Never let native elite silently
                # MAX this phase with an unquoted resource spend.
                preparation = dict(elite=actual['elite'], level=cap, outcome='armed')
                result['preparation'] = preparation
                result['status'] = 'promotion_prerequisite_level_armed'
                _write(receipt, result)
                level_result = _exact_level(app, operator, role, actual['elite'], cap,
                    out/'promotion_level', result['after'], remaining, spend_authorization=spend_authorization)
                preparation['result'] = level_result
                if level_result.get('submitted') is not True:
                    preparation['outcome'] = 'no_submission'
                    result['status'] = level_result['status']
                    _write(receipt, result)
                    return result
                preparation['outcome'] = 'submitted'
                if level_result.get('status') == 'level_submission_pending_confirmation_or_readback':
                    result['status'] = 'promotion_prerequisite_level_pending_confirmation_or_readback'
                    _write(receipt, result)
                    return result
                after = level_result.get('after_snapshot') or _snapshot(app,
                    out/'after_promotion_level', char_id, operator, expected_account, remaining)
                if after['operator']['elite'] != actual['elite'] or after['operator']['level'] != cap:
                    result.update(status='promotion_prerequisite_level_effect_unverified', after=after)
                    _write(receipt, result)
                    return result
                preparation['outcome'] = 'readback'
                result['after'] = after
                actual = after['operator']
            elif preparation:
                preparation['outcome'] = 'readback'
                preparation['after'] = observation
            gate = _promotion_gate(app, promotion_quote, result['after'], role, char,
                                   out/'promotion_quote', remaining)
            result['promotion_gate'] = gate
            if (gate['status']=='promotion_materials_short' and gate.get('panel')
                    and _spend_allowed(spend_authorization,result['after'],role,required_elite,required_level,char)):
                from promotion_material_supply_v1 import prepare as supply
                material=supply(app,out/'materials',snapshot=result['after'],gate=gate,role=role,remaining=remaining)
                result['material_supply']=material
                if material['status']=='reread_promotion_quote':
                    # The stock and screen changed. Never submit from the previous insufficient quote.
                    gate=_promotion_gate(app,None,result['after'],role,char,out/('quote_after_craft_'+uuid.uuid4().hex),remaining)
                    result['promotion_gate']=gate
                else:
                    result.update(status=material['status'],next_options=material.get('next_options',[]))
                    _write(receipt,result);return result
            if gate['status'] != 'direct_promotion_quote_verified':
                result['status'] = gate['status']
                _write(receipt, result)
                return result
            if not _spend_allowed(spend_authorization, result['after'], role,
                                  required_elite, required_level, char):
                result['status'] = 'promotion_spend_not_authorized'
                _write(receipt, result)
                return result
            from maa_utility_custom_v1 import _submit
            next_elite = gate['to_elite']
            payload = dict(plans=[dict(name=operator, role=role, elite=next_elite)])
            budget = _remaining(remaining, 600)
            result['submissions'].append(dict(kind='native_elite_only', params=payload,
                outcome='pending', preceding_phase_maximum_is_promotion_prerequisite=True,
                native_missing_material_synthesis_possible=True,
                direct_payment_quote=gate))
            result['status'] = 'promotion_submitted_needs_readback'
            _write(receipt, result)  # record BEFORE the first possible spend
            native = _submit(app, 'OperProgress', payload, 'operator_promotion',
                             out/'native_elite', timeout=budget)
            result['submissions'][-1]['native'] = native
            result['after'] = _snapshot(app, out/'after_promotion', char_id,
                                        operator, expected_account, remaining)
            actual = result['after']['operator']
            result['submissions'][-1]['outcome'] = 'readback'
            if actual['elite'] != next_elite:
                result['status'] = 'promotion_effect_unverified'
                _write(receipt, result)
                return result
            if actual['elite'] < required_elite:
                result['status'] = 'promotion_step_verified_more_required'
                _write(receipt, result)
                return result
        if _satisfied(actual, required_elite, required_level):
            result['status'] = 'threshold_verified'
        else:
            # The precise-level adapter owns its own pre-input journal. This
            # outer armed marker additionally prevents a crash between a spend
            # and the returned receipt from opening an automatic retry window.
            armed = dict(kind='exact_level', outcome='armed', elite=required_elite,
                         level=required_level)
            result['submissions'].append(armed)
            result['status'] = 'exact_level_armed_needs_readback'
            _write(receipt, result)
            level_result = _exact_level(app, operator, role, required_elite,
                                        required_level, out/'exact_level', result['after'], remaining,
                                        spend_authorization=spend_authorization)
            result['level_result'] = level_result
            if level_result.get('submitted') is not True:
                result['submissions'].remove(armed)
                result['status'] = level_result['status']
            else:
                armed['outcome'] = 'submitted'
                _write(receipt, result)
                if level_result.get('status') == 'level_submission_pending_confirmation_or_readback':
                    result['status'] = level_result['status']
                    _write(receipt, result)
                    return result  # preserve a possible second-confirmation page, do not navigate it away
                result['after'] = level_result.get('after_snapshot') or _snapshot(
                    app, out/'after_exact_level', char_id, operator, expected_account, remaining)
                final = result['after']['operator']
                # We requested one exact final-phase level, not permission to
                # overshoot it. A higher-than-requested new level is a defect,
                # even though it technically meets the minimum requirement.
                result['status'] = ('threshold_verified' if final['elite'] == required_elite
                                    and final['level'] == required_level
                                    else 'exact_level_effect_unverified')
                armed['outcome'] = 'readback'
        _write(receipt, result)
        return result
    except (ValueError, RuntimeError, OSError) as exc:
        result.update(status='submitted_needs_readback' if result['submissions'] or
                      result.get('preparation', {}).get('outcome') in ('armed', 'submitted')
                      else 'threshold_evidence_unverified', error=str(exc))
        _write(receipt, result)
        return result
