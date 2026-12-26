"""Bounded reward reveal transitions, shared by theme-specific reward services."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
import re


def outfit_layer(items, text):
    compact = re.sub(r'\s+', '', str(text)).upper()
    if any(word in compact for word in ('购买', '至纯源石', '商店', '时装回廊', '支付', '兑换',
                                        '衣橱', '试穿', '是否', '请选择', '确认穿戴')):
        return None
    # After a free claim the brand name itself may be new, animated or OCR noise.
    # Use the final outfit layout, never the operator, collection or a guessed Skip.
    rows = [(''.join(str(t).split()).upper(), x, y) for t,x,y in items]
    wear = [(x,y) for t,x,y in rows if t == '穿戴']
    if (len(wear) == 1 and 1500 < wear[0][0] < 1920 and 800 < wear[0][1] < 1050
            and any(t == 'BRAND' and x < 620 and 120 < y < 620 for t,x,y in rows)
            and any(t == 'FLOT' and 700 < x < 1600 and 260 < y < 780 for t,x,y in rows)
            and not any(t in ('SKIP','SKIP>','跳过') for t,x,y in rows)):
        return dict(kind='outfit_ready', position=None)  # dismiss only; never wear
    brand = any(word in compact for word in ('CORALCOAST', 'VITAFIELD', 'MARTHE'))
    reveal = 'FLOT' in compact or 'BRANDNEWOUTFIT' in compact
    if not (brand and reveal):
        return None
    skip = next(((int(x), int(y)) for label,x,y in items
        if re.sub(r'\s+','',str(label)).upper() in ('SKIP','SKIP>','跳过')
        and 1550 <= x < 1920 and 0 <= y <= 170), None)
    if skip or 'BRANDNEWOUTFIT' in compact:
        return dict(kind='outfit_reveal', position=skip or (1830,55))
    if '穿戴' in compact:
        return dict(kind='outfit_ready', position=None)
    return None


def advance(app, observe, first, *, limit=3):
    """Only confirmed free reward reveals; every input consumes a fresh frame."""
    current, actions = first, []
    for index in range(limit):
        path, items, text = current
        layer = outfit_layer(items,text)
        if layer is None:
            return current, dict(ok=True, actions=actions)
        if app._maa_task_queue_running() is not False:
            return current, dict(ok=False,reason='reward_queue_not_idle',actions=actions)
        from PIL import Image
        with Image.open(path) as image:
            if image.size != (1920,1080):
                return current, dict(ok=False,reason='reward_frame_size_unverified',actions=actions)
        position = layer['position'] or app.POS_DISMISS
        app.tap(*position)
        actions.append(dict(kind=layer['kind'],position=position,before=str(path)))
        app.wait(2)
        current = observe(index)
    return current, dict(ok=outfit_layer(current[1],current[2]) is None,
        reason='reward_transition_budget',actions=actions)


@contextmanager
def boundary(sami, app):
    original = sami.page
    def page(tag):
        first = original(tag)
        # A reveal is handled only inside the owner's reward transition chain.
        # Ordinary shops, battles, recruitment and manual pages remain untouched.
        if not str(tag).startswith(('sami_records_claim_','sami_records_before_back',
                                    'sami_records_home_after')):
            return first
        result, receipt = advance(app,lambda n:original(str(tag)+'_reveal_'+str(n)),first)
        if receipt['actions']:
            app._RUN_SUMMARY.setdefault('reward_transitions',[]).append(receipt)
        return result
    with patch.object(sami,'page',page):
        yield
