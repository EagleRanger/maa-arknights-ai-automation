"""Read the current account's displayed ratio; a natural cap is not a stock limit."""
from contextlib import contextmanager
from functools import wraps
import re
import unicodedata
from unittest.mock import patch


def text(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value)))


def header_ratios(rows):
    return [(int(m[1]), int(m[2])) for t,x,y in rows if 1600<=x<=1920 and 0<=y<=100
            and (m:=re.fullmatch(r'(\d{1,3})/([1-9]\d{1,2})', text(t)))]


def labelled(rows, width, height):
    card=[(text(t), y/height) for t,x,y in rows if .54<=x/width<=.72 and .16<=y/height<=.41]
    caps=[int(m[1]) for t,y in card if (m:=re.fullmatch(r'理智/?([1-9]\d{1,2})',t))]
    values=[int(t) for t,y in card if .18<=y<=.32 and re.fullmatch(r'\+?\d{1,3}',t)]
    if len(caps)==1 and len(values)==1:
        return values[0],caps[0]
    # A bare fraction elsewhere (progress, materials, weekly rewards) is not AP.
    if not caps and any(text(t) in ('开始行动','开始突袭','代理指挥') and x>1200 for t,x,y in rows):
        pairs=header_ratios(rows)
        if len(pairs)==1:return pairs[0]
    return None


def adapt(app):
    """Attach to the actual observation, including a reader installed late by V61."""
    old=getattr(app,'_capture_stamina_observation',None)
    if not callable(old) or getattr(old,'_live_ratio',False):return old

    @wraps(old)
    def capture(*a,**kw):
        import daily_stamina_overcap_v1 as home
        original=home.terminal_value
        observations=[]
        def terminal(items,width,height):
            pair=labelled(items,width,height)
            observations.append(pair)
            return pair[0] if pair else original(items,width,height)
        with patch.object(home,'terminal_value',terminal):
            result=old(*a,**kw)
        if isinstance(result,dict) and result.get('verified') and len(observations)>=2:
            before,after=observations[-2:]
            if before and after and before[0]==after[0]==result.get('value'):
                if before[1]==after[1]:
                    result['max']=after[1]
                else:
                    result.update(value=None,max=None,verified=False,reason='sanity_limit_disagreed')
        return result

    capture._live_ratio=True
    return capture


@contextmanager
def boundary(app):
    import daily_stamina_live_ocr_v1 as live
    install=live.install
    def attach(runtime):
        result=install(runtime)
        if runtime is app:runtime._capture_stamina_observation=adapt(runtime)
        return result
    with patch.object(live,'install',attach),patch.object(
            app,'_capture_stamina_observation',adapt(app),create=True):
        yield
