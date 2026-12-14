"""Recover the small START label from the same frame before state routing.

No guessed click: the existing login handler owns input, after a header and
bottom-centre OCR match. Unknown startup exits through normal cleanup.
"""
from contextlib import contextmanager
from time import monotonic
from unittest.mock import patch
import json
from pathlib import Path
import unicodedata


def sync_caption(items):
    """Only accept the current server-sync message in the modal body."""
    parts = [(x, str(t)) for t,x,y in items if 550<=x<=1370 and 395<=y<=600]
    raw = ''.join(t for x,t in sorted(parts))
    normalized = unicodedata.normalize('NFKC',raw)
    compact = ''.join(c for c in normalized if not c.isspace() and not unicodedata.category(c).startswith('P'))
    return compact == '数据已更新即将进行同步'


def sync_confirm_point(path):
    """Find the visible centre check button on the archived 1920x1080 layout."""
    import cv2
    import numpy as np
    try:
        frame = cv2.imdecode(np.fromfile(str(path),np.uint8),cv2.IMREAD_COLOR)
    except (OSError,ValueError,cv2.error):
        return None
    if frame is None or frame.shape[:2] != (1080,1920):
        return None
    left,top = 875,675
    mask = cv2.inRange(frame[top:802,left:1045],(226,226,226),(255,255,255))
    contours = cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)[0]
    hits = []
    for contour in contours:
        x,y,w,h = cv2.boundingRect(contour)
        if not (48<=w<=70 and 48<=h<=70 and abs(w-h)<=9 and
                .65<=cv2.contourArea(contour)/(w*h)<=.88):
            continue
        # The white disc has a dark check through its centre; a solid
        # loading dot or a second button is not confirmation evidence.
        interior = mask[y+h//4:y+3*h//4,x+w//4:x+3*w//4]
        if .16 <= float((interior==0).mean()) <= .56:
            hits.append((left+x+w//2,top+y+h//2))
    return hits[0] if len(hits)==1 else None


def login_header(items):
    labels = [str(t).replace(' ', '') for t, x, y in items if x < 650 and y < 180]
    return any('清除缓存' in t for t in labels) and any('网络检测' in t for t in labels)


def supplement_start(path, items, engine):
    if not login_header(items) or any(str(t).upper() == 'START' for t, _, _ in items):
        return items, None
    import cv2
    import numpy as np
    frame = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None or frame.shape[:2] != (1080, 1920):
        return items, None
    # Whole-frame shrinking loses this tiny text. Preserve the exact live ROI.
    crop = cv2.resize(frame[990:1060, 900:1020], None, fx=3, fy=3)
    rows, _ = engine(crop)
    for box, text, confidence in rows or []:
        if str(text).strip().upper() == 'START' and float(confidence) >= .8:
            x = round(900 + sum(p[0] for p in box) / len(box) / 3)
            y = round(990 + sum(p[1] for p in box) / len(box) / 3)
            if 915 <= x <= 1005 and 1000 <= y <= 1055:
                return [*items, ('START', x, y)], dict(
                    screenshot=str(path), text='START', confidence=float(confidence), x=x, y=y)
    # The diamond border can hide detection; a recognition-only inner crop
    # has no page-level text detector and keeps the current frame identity.
    inner = cv2.resize(frame[1016:1041, 932:991], None, fx=4, fy=4)
    texts, _ = engine.text_recognizer(inner)
    for text, confidence in texts:
        if str(text).strip().upper() == 'START' and float(confidence) >= .8:
            return [*items, ('START', 961, 1028)], dict(
                screenshot=str(path), text='START', confidence=float(confidence),
                x=961, y=1028, method='inner_text_recognition')
    return items, None


class StartupUnverified(BaseException):
    """Escape legacy blanket Exception handlers; consumed by our ensure wrapper."""


@contextmanager
def boundary(app, clock=monotonic):
    original_ocr, original_state = app.ocr, app.get_state
    original_ensure, original_attention = app.ensure_env, app._event_page_attention
    active = False
    unknown_since = None
    latest = {}
    items_latest = []
    sync_attempted = False

    def ocr(path):
        nonlocal items_latest
        items = original_ocr(path)
        corrected, proof = supplement_start(path, items, app._ocr_engine)
        if active:
            latest.update(screenshot=str(path), ocr=' '.join(str(t) for t, _, _ in corrected))
            items_latest = corrected
        if proof:
            app._RUN_SUMMARY.setdefault('login_visual', {})['start_label'] = proof
            app.log('[登录识别] 同一截图局部补读确认 START，交回原登录流程')
        return corrected

    def attention(*args, **kwargs):
        result = original_attention(*args, **kwargs)
        receipt = app._RUN_SUMMARY.get('page_attention') or {}
        if receipt.get('path'):
            # Executor consumes this event during its normal <=60s polling.
            # Delivery remains pending until the native send tool acknowledges.
            print('[PROJECT_ATTENTION_NOW] ' + json.dumps(receipt, ensure_ascii=False), flush=True)
        return result

    def observe():
        nonlocal items_latest
        latest.clear()
        items_latest = []
        return original_state()

    def sync_caption_current():
        if sync_caption(items_latest):
            return True
        if not latest.get('screenshot'):
            return False
        if any(('数据已更新' in t or '即将进行同步' in t)
               and 550<=x<=1370 and 395<=y<=600 for t,x,y in items_latest):
            from navigation_text_v1 import crop_read
            return sync_caption(crop_read(app,latest['screenshot'],(548,391,1373,610)))
        return False

    def idle():
        return app._maa_task_queue_running() is False

    def recover_sync():
        nonlocal sync_attempted
        if sync_attempted:
            raise StartupUnverified('startup_sync_reappeared_after_confirm')
        point = sync_confirm_point(latest.get('screenshot'))
        if point is None:
            raise StartupUnverified('startup_sync_confirmation_unverified')
        if not idle():
            raise StartupUnverified('startup_sync_queue_not_idle')
        sync_attempted = True
        record = dict(status='confirmation_submitted', evidence=latest['screenshot'], point=list(point))
        app._RUN_SUMMARY.setdefault('login_visual',{})['server_sync'] = record
        app.tap(*point)
        app.log('[登录识别] 游戏数据同步：点已核确认勾一次，等待当前会话返回首页')
        deadline = clock()+90
        started = False
        overlay_seen = set()
        for _ in range(18):
            if clock()>=deadline:
                break
            app.wait(1.5)
            value = observe()
            if sync_caption_current():
                continue  # no second click, even if OCR captures the same dialog
            if value == 'main_menu':
                # Read again after a short gap: supply and announcements can
                # arrive after one frame of the underlying home.
                app.wait(1)
                value = observe()
                if sync_caption_current():
                    continue
                if value == 'main_menu':
                    record.update(status='home_verified', after=latest.get('screenshot'))
                    return value
            if value=='login' and not started and idle() and login_header(items_latest):
                buttons={(int(x),int(y)) for t,x,y in items_latest
                         if str(t).strip().upper()=='START' and 915<=x<=1005 and 1000<=y<=1055}
                if len(buttons)==1:
                    started=True
                    record['relogin_evidence']=latest['screenshot']
                    app.tap(*buttons.pop())
                    continue
            labels = str(latest.get('ocr',''))
            supply = value in ('unknown','reward') and '今日配给' in labels
            overlay = 'daily_supply' if supply else value
            if overlay in ('daily_supply','announcement','monthly_sign_in','event_signin') and overlay not in overlay_seen and idle():
                overlay_seen.add(overlay)
                app.handle_popups()
        record.update(status='home_unverified', after=latest.get('screenshot'))
        raise StartupUnverified('startup_sync_home_unverified')

    def state():
        nonlocal unknown_since
        value = observe()
        if active:
            if sync_caption_current():
                unknown_since = None
                return recover_sync()
            if value == 'unknown':
                if unknown_since is None:
                    unknown_since = clock()
                elif clock() - unknown_since >= 120:
                    raise StartupUnverified('unknown_startup_120s')
            else:
                unknown_since = None
        return value

    def ensure(*args, **kwargs):
        nonlocal active, unknown_since, sync_attempted
        active, unknown_since, sync_attempted = True, None, False
        try:
            result = original_ensure(*args, **kwargs)
            if result is not True:
                return result
            current = state()
            if current != 'main_menu':
                if current == 'unknown' or not app.goto_main_menu():
                    raise StartupUnverified('startup_home_unverified:' + str(current))
                if state() != 'main_menu':
                    raise StartupUnverified('startup_home_readback_failed')
            app._RUN_SUMMARY.setdefault('login_visual', {})['home_verified'] = True
            app.log('[登录识别] 主页已实读，继续本轮原定业务')
            return True
        except StartupUnverified as exc:
            app._DAILY_ENVIRONMENT_READY = False
            app._RUN_SUMMARY.setdefault('login_visual', {}).update(home_verified=False, reason=str(exc))
            attention(str(exc), observations=[dict(latest)])
            app.log('登录尚未完成，停止后续导航并回传异常，仅清理本轮环境', 'ERROR')
            return False
        finally:
            active = False

    with patch.object(app, 'ocr', ocr), patch.object(app, 'get_state', state), \
         patch.object(app, 'ensure_env', ensure), patch.object(app, '_event_page_attention', attention):
        yield


def run_composed(operation, app):
    import run_daily as base
    original = base.main
    def main(*args, **kwargs):
        with boundary(app):
            return original(*args, **kwargs)
    with patch.object(base, 'main', main):
        return operation()
