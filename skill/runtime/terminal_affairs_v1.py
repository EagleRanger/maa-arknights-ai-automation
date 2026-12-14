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
