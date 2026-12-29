"""MAA chapter recognition, driven directly by the current Skill controller."""
from pathlib import Path
import re
import time
import unicodedata

from navigation_text_v1 import key


def _image(path):
    import cv2
    import numpy as np
    try:
        return cv2.imdecode(np.fromfile(str(path),dtype=np.uint8),cv2.IMREAD_COLOR)
    except (OSError, ValueError, cv2.error):
        return None


def _canvas(path):
    import cv2
    frame = _image(path)
    if frame is None or frame.shape[:2] != (1080,1920):
        return None
    return cv2.resize(frame,(1280,720),interpolation=cv2.INTER_AREA)


def _unique_template(canvas, template, rect, minimum):
    import cv2
    image = _image(template)
    if canvas is None or image is None:
        return 0.0, None
    l,t,r,b = rect
    region = canvas[t:b,l:r]
    h,w = image.shape[:2]
    if not (0 < h <= b-t and 0 < w <= r-l):
        return 0.0, None
    scores = cv2.matchTemplate(region,image,cv2.TM_CCOEFF_NORMED)
    _,value,_,(x,y) = cv2.minMaxLoc(scores)
    if value < minimum:
        return value, None
    # Ignore the matching peak's immediate neighborhood, not another card.
    dx,dy = max(w//2,1),max(h//2,1)
    scores[max(0,y-dy):y+dy+1,max(0,x-dx):x+dx+1] = -1
    if cv2.minMaxLoc(scores)[1] >= max(minimum,value-.04):
        return value, None
    return value, (round((l+x+w/2)*1.5),round((t+y+h/2)*1.5))


def book_position(path, template):
    return _unique_template(_canvas(path), template, (243,598,390,720), .70)


def _points(items, label, rect):
    l,t,r,b = rect
    return {(round(x),round(y)) for s,x,y in items if key(s) == key(label)
            and l <= x <= r and t <= y <= b}


def _one(items, label, rect):
    points = _points(items,label,rect)
    return next(iter(points)) if len(points) == 1 else None


def terminal_home(items):
    labels={key(t) for t,x,y in items}
    # A chapter number, a last-battle card, or a lone English label is not
    # enough to act. Confirm this is the terminal's actual main overview.
    return ({'attention','todolist'} <= labels or
            {'maintheme','todolist'} <= labels) and key('前往章节') not in labels


def chapter_index(items):
    return index_mode(items) is not None or gallery_entry(items) is not None


def gallery_entry(items):
    if index_mode(items) is not None or not _unobstructed(items):
        return None
    titles=[key(t) for t,x,y in items if 240<=x<=960 and 110<=y<=430]
    title=key('主题曲')
    if title not in titles and not (
            any(t.endswith(title) for t in titles)
            and _one(items,'曲谱',(300,855,535,1075))):
        return None
    return _one(items,'乐章收录',(1400,0,1920,150))


def index_mode(items):
    tabs = ('默认进度','奖励进度','完成进度')
    if not all(_one(items,tab,(920,0,1520,125)) for tab in tabs):
        return None
    time_order = _one(items,'开启时间',(1540,0,1920,125))
    story_order = _one(items,'乐章',(1540,0,1920,125))
    if bool(time_order) == bool(story_order):
        return None
    return 'timeline' if time_order else 'grid'


def chapter_badge(items):
    """Use the overview's numbered badge, not Chinese names or bottom thumbnails."""
    roi=[(key(t),x,y) for t,x,y in items if 1200<=x<=1800 and 105<=y<=420]
    result={int(m.group(1)) for t,x,y in roi if (m:=re.fullmatch(r'ep(?:isode)?0*(\d{1,2})',t))}
    for t,x,y in roi:
        if t not in ('ep','episode'):continue
        for n,u,v in roi:
            if abs(x-u)<=46 and 10<=v-y<=85 and re.fullmatch(r'\d{1,2}',n):
                result.add(int(n))
    return next(iter(result)) if len(result)==1 else None


OVERVIEW_BUTTON = (1350,740,1920,1080)
BADGE_DIGITS = (1460,205,1538,247)


def _overview_identity(items):
    markers = {int(t) for s,x,y in items if 1460<=x<=1538 and 205<=y<=247
               and re.fullmatch(r'[0-9]{2}',t:=key(s))}
    parsed = chapter_badge(items)
    if parsed is not None:
        markers.add(parsed)
    return next(iter(markers)) if len(markers) == 1 else None


def _transition_rows(app, frame, expected):
    """Read only the evidence needed after a known click; full OCR is the fallback."""
    if not callable(getattr(app,'_ocr_engine',None)):
        return app.ocr(frame)
    if expected in ('gallery','timeline','chapter_grid_scroll'):
        # The toolbar becomes legible before chapter cards stop changing size.
        image=_image(frame)
        if image is not None and image.shape[:2]==(1080,1920):
            import numpy as np
            if np.percentile(image[145:975:8,45:1700:8],99)<70:return []
    from navigation_text_v1 import crop_read
    if expected == 'chapter_card':
        button = crop_read(app,frame,(1480,850,1875,1000),scale=2)
        if _one(button,'前往章节',OVERVIEW_BUTTON):
            return button + crop_read(app,frame,BADGE_DIGITS,scale=4)
        return button
    if expected == 'overview_enter':
        return crop_read(app,frame,(730,225,1850,1080),scale=1)
    return app.ocr(frame)


def current_map(items):
    """Match numbered map nodes against the selected (middle) EPISODE footer."""
    if any(key(t) == key('前往章节') for t,x,y in items):
        return None
    active = _one(items,'当前进度',(1450,890,1800,1000))
    if active is None:
        return None
    x0,y0 = active
    candidate = set()
    footer = False
    nodes = set()
    for s,x,y in items:
        number = key(s)
        if abs(x-x0) <= 65 and y0+8 <= y <= 1075:
            if number == 'episode':
                footer = True
            if (m := re.fullmatch(r'(episode)?(\d{1,2})',number)):
                footer |= bool(m[1])
                candidate.add(int(m[2]))
        if 0 < y < 930 and (m := re.fullmatch(
                r'[HS]?(\d{1,2})\s*[-‐–]\s*\d{1,2}',unicodedata.normalize('NFKC',s).strip(),re.I)):
            nodes.add(int(m[1]))
    if footer and len(candidate) == 1 and candidate == nodes:
        return next(iter(candidate))
    return None


def _chapter_template(templates, episode):
    return templates / f'{episode:02d}@EnterEpisodeNew.png'


def _map_labels(rows,area):
    x1,y1,x2,y2=area
    return [(key(t),int(x),int(y)) for t,x,y in rows if x1<=x<=x2 and y1<=y<=y2]


def _unobstructed(rows):
    return not any(fragment in key(t) for t,_,_ in rows for fragment in
                   ('首页','确认','取消','是否','网络异常','获得物资','开始行动','开始突袭','代理指挥','演习','进入活动','前往章节'))


_ENV_FULL={'标准实战环境':'normal','磨难险地环境':'hard'}
_ENV_CHOICE={'normal':'标准','hard':'磨难'}


def inspection_home(app):
    from daily_home_state_v1 import home_anchors
    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
        return False
    path=app.shot('inspect_home_recheck')
    rows=app.ocr(path)
    return home_anchors(rows) and _unobstructed(rows)


def map_layer(items,chapter):
    if not 10<=chapter<=14 or current_map(items)!=chapter or not _unobstructed(items):return None
    # Closed selector is at the lower left. When expanded its caption slides
    # to the middle and the unselected alternatives have SHORT names.
    labels=_map_labels(items,(32,850,1160,1075))
    active=[(_ENV_FULL[t],(x,y)) for t,x,y in labels if t in _ENV_FULL and x<=470 and y<1015]
    if len(active)!=1 or any(t in ('剧情','磨难','标准') and y>990 for t,x,y in labels):return None
    return active[0]


def environment_option(items,chapter,current,target):
    if (not 10<=chapter<=14 or current not in _ENV_CHOICE or target not in _ENV_CHOICE
            or current==target or current_map(items)!=chapter or not _unobstructed(items)):return None
    labels=_map_labels(items,(30,845,1320,1075))
    if [_ENV_FULL[t] for t,_,_ in labels if t in _ENV_FULL]!=[current]:return None
    if not any(t=='剧情' and y>=995 for t,_,y in labels):return None
    points=[(x,y) for t,x,y in labels if t==_ENV_CHOICE[target] and y>=995]
    return points[0] if len(points)==1 else None


def _navigation_input(app,point):
    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
        raise RuntimeError('navigation no longer owns this page')
    if app.tap(*point) is False:raise RuntimeError('navigation input not confirmed; no retry')


def _observe(app,tag,check,*,reader=None):
    for n in range(3):
        app.wait(1.35 if n==0 else .5)
        p=app.shot(f'{tag}_{n}')
        # In a transition the old label has disappeared and the new label
        # has not drawn yet. A blank strip can only defer the first read.
        if n==0 and tag=='environment_result':
            frame=_image(p)
            if frame is not None and frame.shape[:2]==(1080,1920):
                if (frame[944:985,170:380].min(axis=2)>184).sum()<32:continue
        items=(reader or app.ocr)(p)
        if check(items):return p,items
    return None


def switch_environment(app,chapter,target,observed):
    """Stay on the same verified map. Never infer the new layer from a click."""
    if target not in _ENV_CHOICE:return None
    _,items=observed
    shown=map_layer(items,chapter)
    if not shown:return None
    current,button=shown
    if current==target:return observed
    _navigation_input(app,button)
    menu=_observe(app,'environment_choices',
        lambda rr:environment_option(rr,chapter,current,target))
    if not menu:return None
    _navigation_input(app,environment_option(menu[1],chapter,current,target))
    return _observe(app,'environment_result',
        lambda rr:(map_layer(rr,chapter) or [None])[0]==target)


def inspection_chapter(stages):
    if not isinstance(stages,(list,tuple)) or not stages or not all(
            isinstance(s,str) and re.fullmatch(r'1[0-4]-[1-9][0-9]?',s) for s in stages):
        raise ValueError('only ordinary chapter 10-14 map nodes')
    if len(set(stages))!=len(stages) or len({s.split('-')[0] for s in stages})!=1:
        raise ValueError('use unique targets from one chapter')
    return int(stages[0].split('-')[0])


def episode_stage_ids(root, stages):
    """Resolve display codes against both ordinary and tough entries in this MAA."""
    import json
    chapter=inspection_chapter(stages)
    records=json.loads((Path(root)/'resource/stages.json').read_text('utf-8-sig'))
    result={}
    for code in stages:
        pair={}
        for layer,prefix in (('normal','main_'),('hard','tough_')):
            ids={r['stageId'] for r in records if r.get('code')==code
                 and re.fullmatch(fr'{prefix}{chapter}-[0-9]+',str(r.get('stageId','')))}
            if len(ids)!=1:raise ValueError(f'{code} {layer}: no unique official stage')
            pair[layer]=ids.pop()
        if pair['normal'][5:]!=pair['hard'][6:]:raise ValueError('inconsistent stage identities')
        result[code]=pair
    return result


def _detail_lines(app,frame):
    """Read the short header, layer and start label in a single recognizer call."""
    import cv2
    rec=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
    if not callable(rec):return []
    img=_image(frame)
    if img is None or img.shape[:2]!=(1080,1920):return []
    # The label area lies to the right of OPERATION. Do not concatenate
    # neighbouring map codes with the requested chapter.
    boxes=((1380,114,1560,168),
           (1277,123,1334,149),(1685,960,1858,1012))
    crops=[cv2.resize(img[y:v,x:u],None,fx=3,fy=3) for x,y,u,v in boxes]
    try:raw,_=rec(crops)
    except (RuntimeError,TypeError,ValueError,OSError):return []
    if not raw or len(raw)!=len(crops):return []
    return [(t,(x+u)//2,(y+v)//2) for (x,y,u,v),(t,conf) in zip(boxes,raw)
            if .92<=float(conf)<=1.0]


def _detail_proof(app,frame,code,layer):
    lines=_detail_lines(app,frame)
    # Navigation only. A real stage-start decision remains outside this adapter.
    if detail_identity(lines,code,layer):return lines
    return [*app.ocr(frame),*lines]


def detail_identity(items,code,layer=None):
    # Do not use a neighbouring map node behind the drawer as its identity.
    headings={unicodedata.normalize('NFKC',t).strip().replace('–','-') for t,x,y in items
              if 1240<=x<=1580 and 94<=y<=190 and re.fullmatch(r'[HS]?\d+-\d+',t.strip())}
    buttons={key(t) for t,x,y in items if 1300<=x<1920 and 785<=y<=1079}
    layers={key(t) for t,x,y in items if 1240<=x<=1370 and 105<=y<=165 and key(t) in ('标准','磨难','剧情')}
    return ((layer is None or layers=={_ENV_CHOICE[layer]}) and headings=={code}
            and '开始行动' in buttons and not (buttons & {'开始突袭','确认'})
            and not any(k in t for k in ('是否','确认','理智不足','网络异常') for t,_,_ in items))


def stage_coordinate(items,chapter,stage,layer):
    if (not re.fullmatch(fr'{chapter}-[1-9][0-9]?',stage) or
            (map_layer(items,chapter) or [None])[0]!=layer):return None
    matches=[(int(x),int(y)) for t,x,y in items if unicodedata.normalize('NFKC',t).strip().replace('–','-')==stage
             and 128<x<1795 and 165<y<802]
    return matches[0] if len(matches)==1 else None


def _badges(im):
    import cv2
    import numpy as np
    if im is None or im.shape[:2]!=(1080,1920):return []
    g=cv2.cvtColor(im,cv2.COLOR_BGR2GRAY)
    _,_,stats,_=cv2.connectedComponentsWithStats(cv2.inRange(g,180,255))
    letters=[tuple(map(int,c)) for c in stats if 9<=c[2]<=19 and 20<=c[3]<=30 and 125<=c[4]<=310 and 186<c[1]<1025]
    out=[]
    for x,y,w,h,_ in letters:
        for r,t,u,v,_ in letters:
            if not (0<=r-x-w<=6 and abs(t-y)<=2 and abs(v-h)<=2 and 26<=r+u-x<=36):continue
            # The two white EP letters sit directly above the two-digit badge.
            a=(x+r+u)//2
            b=y+round(h*1.66)
            if (a<143 or b<207 or b>1050 or a>1870 or (g[b-12:b+12,a-21:a+21]>180).sum()<=120):continue
            out.append((a,b))
    return sorted(set(out),key=lambda p:(p[1],p[0]))


def _numbered_card(app, frame, items, templates, chapter):
    """Resolve a late EP via its own badge, not cover art from Side Stories."""
    import cv2
    image=_image(frame)
    points=_badges(image)
    engine=getattr(app,'_ocr_engine',None)
    rec=getattr(engine,'text_recognizer',None)
    if not points or len(points)>24 or not callable(rec):return None
    crops=[cv2.resize(image[y-18:y+18,x-25:x+25],None,fx=3,fy=3) for x,y in points]
    rows,_=rec(crops)
    if not rows or len(rows)!=len(points):return None
    hits=[p for p,(n,c) in zip(points,rows) if float(c)>=.90 and key(n)==f'{chapter:02d}']
    if len(hits)!=1:return None
    x,y=hits[0]
    names=getattr(app,'CHAPTER_NAMES',{})
    if not names.get(chapter):return None
    labels={key(t) for t,u,v in items if x-205<=u<=x-36 and y-136<=v<=y-28}
    if any(key(t) in labels for k,t in names.items() if k!=chapter):return None
    if key(names[chapter]) not in labels:
        # Some titles are lost on decorated cards; use the local MAA art
        # inside this exact card. Never search other artwork for confirmation.
        rect=(max((x-255)*2//3,0),max((y-260)*2//3,0),x*2//3,y*2//3)
        canvas=cv2.resize(image,(1280,720),interpolation=cv2.INTER_AREA)
        if not _unique_template(canvas,_chapter_template(templates,chapter),rect,.82)[1]:return None
    return ('chapter_card',chapter),'tap',(x-110,y-110)


def inspect_layers(app,observed,stages,*,resolved=None,progress=None):
    """Visit both panels per visible stage; never select Start or change a team."""
    ids=episode_stage_ids(app._maa_install_root(),stages) if resolved is None else resolved
    chapter=int(stages[0].split('-')[0])
    initial=map_layer(observed[1],chapter)
    result=progress if progress is not None else {}
    result.update(status='unverified',restored=False,battle_started=False)
    already=result.setdefault('visited',[])
    expected=[(code,layer,ids[code][layer]) for code in stages for layer in ('normal','hard')]
    if ([(v['stage'],v['layer'],v['stage_id']) for v in already]!=expected[:len(already)]
            or not all(v.get('detail') and v.get('map') for v in already)):
        raise ValueError('inconsistent inspection evidence')
    if not initial:return result
    first=result.setdefault('original',initial[0])
    if first not in _ENV_CHOICE:raise ValueError('unknown original environment')
    result.pop('pending',None)
    verified={(v['stage'],v['layer']) for v in already}
    current=observed
    for code in stages:
        for layer in ('normal','hard'):
            if (code,layer) in verified:continue
            result['pending']=(code,layer)
            current=switch_environment(app,chapter,layer,current)
            if not current:return result
            pos=stage_coordinate(current[1],chapter,code,layer)
            if not pos:break
            _navigation_input(app,pos)
            detail=_observe(app,'layer_detail_'+code+'_'+layer,lambda rr:detail_identity(rr,code,layer),
                            reader=lambda p:_detail_proof(app,p,code,layer))
            if not detail:return result
            result['visited'].append(dict(stage=code,layer=layer,stage_id=ids[code][layer],
                                         map=str(current[0]),detail=str(detail[0])))
            if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
                return result
            if app.back() is False:return result
            current=_observe(app,'layer_map_'+code+'_'+layer,
                             lambda rr:(map_layer(rr,chapter) or [None])[0]==layer)
            if not current:return result
            result.pop('pending')
        if result.get('pending'):break
    current=switch_environment(app,chapter,first,current)
    if current:
        result.update(restored=True,last_frame=str(current[0]))
        if not result.get('pending'):result['status']='verified_navigation_only'
    return result


def grid_action(frame, templates, chapter):
    canvas = _canvas(frame)
    if canvas is None:
        return None
    rect = (20,100,1270,708)
    target = _chapter_template(templates,chapter)
    score,point = _unique_template(canvas,target,rect,.82)
    if point:
        if chapter>=10:return None  # require a separate local EP check
        return ('chapter_card',chapter), 'tap', point
    if score >= .82 or not target.is_file():
        return None                         # two plausible hits or unavailable template
    visible = tuple(number for number in range(18) if number != chapter and
                    _unique_template(canvas,_chapter_template(templates,number),rect,.82)[1])
    if len(visible) < 2 or min(visible) < chapter < max(visible):
        return None                         # do not scroll past an unresolved in-view card
    down = chapter > max(visible)
    gesture = (1290,862,1290,361,480) if down else (1290,361,1290,862,480)
    return ('chapter_grid_scroll',visible), 'swipe', gesture


def _step(app, chapter, frame, items, templates, *, from_card=False):
    here = current_map(items)
    if here is not None:
        return (('map',here), 'done' if here == chapter else 'back', ())
    go = _one(items,'前往章节',OVERVIEW_BUTTON)
    if go and (from_card or _one(items,'本章回想',(0,0,600,260))):
        from navigation_text_v1 import crop_read
        here = _overview_identity(items)
        if here is None and not from_card:
            here = _overview_identity(crop_read(app,frame,BADGE_DIGITS,scale=4))
        if here is not None:
            return ('overview',here), 'tap' if here == chapter else 'back', go if here == chapter else ()
        return None
    mode = index_mode(items)
    if mode == 'grid':
        if chapter>=10:
            confirmed=_numbered_card(app,frame,items,templates,chapter)
            if confirmed:return confirmed
        return grid_action(frame,templates,chapter)
    if mode == 'timeline':
        return ('timeline',), 'tap', _one(items,'默认进度',(920,0,1520,125))
    if (gallery := gallery_entry(items)) is not None:
        return ('gallery',), 'tap', gallery
    if terminal_home(items):
        score,point = book_position(frame,templates/'StageTheme.png')
        if point is None and score < .70:
            point = _one(items,'曲谱',(300,855,535,1075))
        if point is not None:
            return ('terminal',), 'tap', point
    return None


def _route_context(rows):
    return bool(terminal_home(rows) or chapter_index(rows) or
                _points(rows,'当前进度',(1450,890,1800,1000)) or
                _points(rows,'前往章节',OVERVIEW_BUTTON) or
                any(key(t) in (key('默认进度'),key('乐章收录')) for t,x,y in rows))


def navigate(app, chapter, frame, rows):
    """None only for unrelated starting pages; after dispatch, preserve any unknown screen."""
    if type(chapter) is not int or not 0 <= chapter <= 17:
        return False
    if not _route_context(rows):
        return None
    if current_map(rows) == chapter:
        app.log(f'章节导航 EP{chapter:02d} 已在目标图，0 次输入')
        return True
    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
        app.log('章节导航未持有空闲的原控制者；保留当前页', 'WARN')
        return False

    def stop(detail):
        app.log(f'章节导航 EP{chapter:02d} {detail}，保留 {frame}', 'WARN')
        app._event_page_attention('chapter_navigation_unverified',f'EP{chapter:02d}',
                                  observations=[{'screenshot': frame,
                                                 'ocr': '\n'.join(str(s) for s,x,y in rows),
                                                 'last_transition': detail}])
        return False

    started = time.monotonic()
    seen = set()
    try:
        templates = Path(app._maa_install_root())/'resource/template/StageNavigation/Episode'
        allowed = None
        previous = None
        scroll_direction = None
        for i in range(12):
            for reread in range(5):
                step = _step(app,chapter,frame,rows,templates,from_card=previous=='chapter_card')
                if (step is not None and step[0] not in seen and
                        (allowed is None or step[0][0] in allowed)):
                    break
                if reread == 4:
                    return stop(f'未确认新页面（上一步 {previous}）')
                app.wait(.4)
                frame = app.shot(f'chapter_{i}_reread_{reread}')
                rows = app.ocr(frame) if reread == 3 else _transition_rows(app,frame,previous)
            signature,action,args = step
            if action == 'done':
                app.log(f'章节导航 EP{chapter:02d} 到达，{i} 次输入，{time.monotonic()-started:.1f}s')
                return True
            if previous == 'chapter_card' and action == 'back':
                return stop('图签实际进入了其他章节概览')
            if previous == 'overview_enter' and signature[0] == 'map' and action == 'back':
                return stop('到达的地图不是目标章节')
            if action == 'swipe':
                direction = args[3] > args[1]
                if scroll_direction is not None and direction != scroll_direction:
                    return stop('当前图签无法唯一定位，不反复滑动')
                scroll_direction = direction
            # A verified state must advance along this route, not onto an
            # arbitrary recognizable page (or a stale copy of the same page).
            allowed = {
                'terminal': {'gallery','timeline','chapter_card','chapter_grid_scroll'},
                'gallery': {'timeline','chapter_card','chapter_grid_scroll'},
                'timeline': {'chapter_card','chapter_grid_scroll'},
                'chapter_grid_scroll': {'chapter_card','chapter_grid_scroll'},
                'chapter_card': {'overview'},
                'overview': {'map'} if action == 'tap' else {'terminal','gallery','timeline','chapter_card','chapter_grid_scroll'},
                'map': {'overview','gallery','timeline','chapter_card','chapter_grid_scroll'},
            }[signature[0]]
            app.log(f'章节导航 EP{chapter:02d} {signature}: {action} {args}')
            seen.add(signature)
            previous = 'overview_enter' if signature[0] == 'overview' and action == 'tap' else signature[0]
            if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:
                return stop('导航时控制权已变化')
            if getattr(app,action)(*args) is False:
                return stop(f'{action} 输入失败，不自动重发')
            app.wait(.75 if previous in ('chapter_card','overview_enter') else .35)
            frame = app.shot(f'chapter_{i}_{action}')
            rows = _transition_rows(app,frame,previous)
        return stop('未通过到达校验')
    except (OSError,RuntimeError,ValueError,ImportError,TypeError) as exc:
        return stop(f'识别或输入中断：{exc}')
