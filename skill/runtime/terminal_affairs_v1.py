def service_icon(path):
    """Find the building glyph (aligned narrow windows), not a fixed tab index."""
    import cv2
    import numpy as np
    from pathlib import Path
    image = cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), 0)
    if image is None or image.shape != (1080, 1920):
        return None
    contours, tree = cv2.findContours((image[975:1035] < 115).astype('uint8'),
                                     cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    points = []
    for i, c in enumerate(contours):
        x, y, w, h = cv2.boundingRect(c)
        if not (400 < x < 1550 and 36 <= w <= 55 and 42 <= h <= 58):
            continue
        holes = [cv2.boundingRect(k) for j, k in enumerate(contours) if tree[0, j, 3] == i]
        windows = [(a,b) for a,b,cw,ch in holes if 5 <= cw <= 10 and 18 <= ch <= 26]
        if 3 <= len(windows) <= 4 and max(b for a,b in windows)-min(b for a,b in windows) <= 2:
            points.append((x+w//2, 975+y+h//2))
    return points[0] if len(points) == 1 else None


def routine_tab(path, rows):
    """Bottom tab label when exposed; otherwise recognize the building glyph."""
    import unicodedata
    points = {(int(x),int(y)) for t,x,y in rows if 925 <= y <= 1079 and
              ''.join(unicodedata.normalize('NFKC', str(t)).split()).upper()
              in {'常态事务','常态化事务','常態事務','常態化事務','AFFAIRRECORD'}}
    if points:
        return next(iter(points)) if len(points) == 1 else None
    return service_icon(path) if path else None

def weekly_value(rows, *, card=False):
    """Read the displayed cap, not an account assumption. Kill-counts and stamina aren't jade."""
    import re,unicodedata
    cells=[(unicodedata.normalize('NFKC',str(t)).replace(' ','').replace('報酬','报酬'),x,y)
           for t,x,y in rows if not card or 1380<=x<=1910 and 100<=y<=360]
    labels=[(x,y) for t,x,y in cells if '合成玉' in t or '每周报酬' in t]
    if not labels:return None
    pairs=set();lines=[]
    for t,x,y in sorted(cells,key=lambda r:r[2]):
        if not card and not any(abs(x-a)<510 and abs(y-b)<180 for a,b in labels):continue
        if not lines or abs(lines[-1][0][2]-y)>20:lines.append([])
        lines[-1].append((t,x,y))
    for line in lines:
        t=' '.join(r[0] for r in sorted(line,key=lambda r:r[1]))
        for a,b in re.findall(r'(?<![\dOo])([\dOo]{1,4})\s*/\s*([\dOo]{4})(?![\dOo])',t):
            a,b=(int(v.upper().replace('O','0')) for v in (a,b))
            if not 1000<=b<=9999 or not 0<=a<=b:return None
            pairs.add((a,b))
    return next(iter(pairs)) if len(pairs)==1 else None


def verified_week(record):
    return (isinstance(record,dict) and record.get('status')=='completed'
            and type(record.get('jade_earned')) is int and type(record.get('jade_max')) is int
            and 1000<=record['jade_max']<=9999 and record['jade_earned']==record['jade_max'])


def affair_progress(app, path, rows):
    from pathlib import Path
    if not path or not Path(path).is_file() or app._maa_task_queue_running() is not False:return None
    tab=routine_tab(path,rows)
    if not tab:return None
    app.tap(*tab);app.wait(1.5)
    previous=None;prev_frame=None
    for i in range(3):
        if app._maa_task_queue_running() is not False:return None
        frame=app.shot('annihilation_affair_read_'+str(i)); current=weekly_value(app.ocr(frame))
        if current is not None and previous==current and str(frame)!=prev_frame:return current
        previous=current;prev_frame=str(frame)
        if i<2:app.wait(.65)
    return None


def weekly_chain(log):
    """Use only one native Fight. A completed queue is never weekly progress."""
    import json
    from ark_modules.run_accounting import CALLBACK
    owner = None
    info = None
    for line in (log or '').splitlines():
        if 'append_callback |' not in line:
            continue
        match = CALLBACK.match(line)
        if not match:
            if info is not None and ('Error' in line or 'TaskChainStart' in line):
                info['uncertain'] = True
            continue
        _, pid, kind, body = match.groups()
        try:
            entry = json.loads(body)
        except ValueError:
            if info is not None:
                info['uncertain'] = True
            continue
        if not isinstance(entry,dict) or entry.get('taskchain') != 'Fight':
            continue
        key = (pid,entry.get('taskid'),entry.get('uuid'))
        if kind == 'TaskChainStart':
            owner = key
            info = dict(pid=pid, taskid=key[1], complete=False, errors=[], readings=[],
                        uncertain=type(key[1]) is not int or not key[2])
            continue
        if info is None or owner != key:
            continue
        if kind in ('TaskChainError', 'TaskChainStopped', 'SubTaskError'):
            first = entry.get('first')
            probe = (kind=='SubTaskError' and entry.get('subtask')=='ProcessTask'
                     and first==['LastBattleStageName'] and not info['readings'])
            info['errors'].append('LastBattleStageName' if probe else kind)
            if kind!='SubTaskError':
                info['uncertain'] = True
        elif kind == 'TaskChainCompleted':
            info['complete'] = True
        elif kind == 'SubTaskExtraInfo' and entry.get('what')=='StageDrops':
            details=entry.get('details')
            pair=details.get('annihilation_weekly_process') if isinstance(details,dict) else None
            if pair is None:
                continue
            prior = info['readings']
            if (not isinstance(pair,list) or len(pair)!=2 or any(type(x) is not int for x in pair)
                    or not (0<=pair[0]<=pair[1] and 1000<=pair[1]<=9999)
                    or info['complete'] or (prior and (pair[1]!=prior[-1][1] or pair[0]<prior[-1][0]))):
                info['uncertain'] = True
                continue
            prior.append(pair)
    if not info:
        return None, {}
    readings=info['readings']
    pair=tuple(readings[-1]) if readings and not info['uncertain'] else None
    info['probe_recovered']=bool(pair and pair[0]==pair[1] and info['complete']
                                 and set(info['errors'])=={'LastBattleStageName'})
    return pair, info


from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def weekly_feedback(app):
    """Localize the legacy substring warning; keep native errors and the visual fallback."""
    run=getattr(app,'mode_annihilation',None)
    if not callable(run) or not callable(getattr(app,'_parse_annihilation_weekly_progress',None)):
        yield
        return
    log = app.log

    def parse(raw):
        pair, info = weekly_chain(raw)
        result = app._RUN_SUMMARY.get('annihilation')
        if isinstance(result,dict):
            result['weekly_chain'] = info
            if pair:
                result['evidence'] = 'MAA本轮同一Fight的合成玉周进度'
        return pair

    def report(message,*args,**kwargs):
        if isinstance(message,str) and 'MAA剿灭链内部出现导航/子任务错误' in message:
            result = app._RUN_SUMMARY.get('annihilation') or {}
            chain = result.get('weekly_chain') or {}
            if chain.get('probe_recovered'):
                result.pop('maa_navigation_error',None)
                earned,cap = chain['readings'][-1]
                return log(f'[剿灭] 上次关卡名称未读到，同队列后续确认周报酬 {earned}/{cap}，无需重试')
        return log(message,*args,**kwargs)

    def scoped(*args,**kwargs):
        with patch.object(app,'_parse_annihilation_weekly_progress',parse),patch.object(app,'log',report):
            return run(*args,**kwargs)
    with patch.object(app,'mode_annihilation',scoped):
        yield
