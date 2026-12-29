"""Read stock and recovery limit together. A limit is never a spending allowance."""
from contextlib import ExitStack, contextmanager
from datetime import datetime
import re
import unicodedata
from unittest.mock import patch


def text(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(value)))


def header_ratios(rows):
    # The stage owner checks the page. Never use a fraction elsewhere on it.
    if any(y<=100 and x>=1380 and any(key in text(t) for key in ('合成玉','每周报酬','作战进度'))
           for t,x,y in rows):
        return []
    return [(int(m[1]), int(m[2])) for t,x,y in rows if 1600<=x<=1920 and 0<=y<=100
            and (m:=re.fullmatch(r'([0-9]+)/([1-9][0-9]*)', text(t)))]


def labelled(rows, width, height, *, include_missing=False):
    """Pure decision shared by home, detail and offline replay. No implied limit."""
    rows=[(text(t),x*1920/width,y*1080/height) for t,x,y in rows]
    if any((t=='首页' and x<330 and 240<=y<=530)
           or t in ('恢复理智','理智恢复','使用源石','确认购买','确认恢复')
           for t,x,y in rows):
        return None
    # Join a split label and divisor only on the same visual line.
    amounts=[]
    limits=[]
    previous=None
    for x,y,t in sorted((x,y,t) for t,x,y in rows if 1036<=x<=1383 and 194<=y<=443):
        if y<=346:
            if re.fullmatch(r'\+?[0-9]+',t):
                amounts.append(int(t))
            continue
        if previous and abs(previous[0]-y)<=18 and previous[1] in ('理智','当前理智','理智/','当前理智/'):
            t=previous[1]+t
        m=re.fullmatch(r'(?:当前)?理智/?([1-9][0-9]*)',t)
        if m:
            limits.append(int(m[1]))
        previous=y,t
    if limits:
        if len(limits)==1:
            if len(amounts)==1:return amounts[0],limits[0]
            if not amounts and include_missing:return None,limits[0]
        return None
    if any(t in ('开始行动','开始突袭','代理指挥','开始作战','剿灭委托') and x>1200 for t,x,y in rows):
        pairs=header_ratios(rows)
        if len(pairs)==1:return pairs[0]
    return None


def _checked(app,stock,limit):
    # A refill can legitimately put the stock above the passive cap.
    if stock>limit:
        return stock
    if not all(callable(getattr(app,k,None)) for k in ('get_active_event','_load_event_progress','_game_day_key')):
        check=getattr(app,'_validate_stamina_ocr_against_event_checkpoint',None)
        return check(stock) if callable(check) else stock
    now=datetime.now()
    try:
        event=app.get_active_event(now)
        if not event:return stock
        farm=app._load_event_progress()['events'][event['name']]['farm']
        anchor=farm['sanity_remaining']
        updated=datetime.fromisoformat(farm['updated_at'])
        today=app._game_day_key(now)
        if (type(anchor) is not int or anchor<0 or farm['game_day']!=today
                or app._game_day_key(updated)!=today):return stock
        elapsed=max(0,(now-updated).total_seconds())
    except (KeyError,ValueError,TypeError,OSError,AttributeError):
        return stock
    maximum=min(limit,anchor+int(elapsed//360)+2)
    if anchor<=stock<=maximum:return stock
    # Keep the existing leading-digit repair only for a unique plausible suffix.
    digits=str(stock)
    options={int(digits[i:]) for i in range(1,len(digits)) if anchor<=int(digits[i:])<=maximum}
    if len(options)==1:
        corrected=options.pop()
        app.log(f'[理智] 实读 {stock}/{limit} 与本期结算冲突，去掉多读的前导位后为 {corrected}','WARN')
        return corrected
    app.log(f'[理智] {stock}/{limit} 与本期结算 {anchor} 冲突，暂不采用','WARN')
    return None

def _sample(app,tag):
    from daily_environment_final_boundary_v1 import unavailable
    if unavailable(app):return None,None
    from PIL import Image
    path=app.shot(tag)
    if not path:return None,None
    rows=app.ocr(path)
    if not rows:return None,path
    try:
        with Image.open(path) as im:
            size=im.size
    except (TypeError,OSError,AttributeError):
        size=(1920,1080)  # in-memory OCR already uses the reference frame
    pair=labelled(rows,*size,include_missing=True)
    if pair is None:return None,path
    if pair[0] is None:
        engine=getattr(app,'_ocr_engine',None)
        recognize=getattr(engine,'text_recognizer',None)
        if not callable(recognize):return None,path
        from daily_stamina_terminal_digits_v1 import read_frame
        proof=read_frame(path,rows,lambda image:recognize([image]))
        if not proof:
            from daily_home_state_v1 import home_anchors
            from ocr_tolerance_v1 import line_items
            if not home_anchors(rows):return None,path
            crops=[line_items(app,path,box) for box in ((1137,214,1332,312),(1140,216,1336,315))]
            if not all(len(c)==1 and re.fullmatch(r'[0-9]+',text(c[0][0])) for c in crops):
                return None,path
            numbers={int(text(c[0][0])) for c in crops}
            if len(numbers)!=1:return None,path
            proof=dict(value=numbers.pop(),source='live_home_digit_pair',
                       source_screenshot=str(path),refill_actions=0)
        app._RUN_SUMMARY.setdefault('stamina_digit_readings',[]).append(proof)
        pair=(proof['value'],pair[1])
    value=_checked(app,*pair)
    if value is None:return None,path
    app.log(f'  [实时理智] 当前 {value}/{pair[1]}')
    return (value,pair[1]),path

def _home(app):
    from daily_environment_final_boundary_v1 import unavailable
    if unavailable(app):return False
    goto=getattr(app,'goto_main_menu',None)
    idle=getattr(app,'_maa_task_queue_running',None)
    return callable(goto) and callable(idle) and idle() is False and goto() is True


def _reader(app):
    def read():
        pair,_=_sample(app,'stamina_labelled_current')
        if pair is None and _home(app):
            pair,_=_sample(app,'stamina_after_home')
        return pair[0] if pair else None
    return read


def _capture(app):
    def capture(phase,navigate=True):
        result=dict(phase=str(phase),source='game_screen_ocr_current_then_home',
                    value=None,verified=False,samples=[])
        try:
            for page in ('current_screen','main_menu_fallback'):
                if page=='main_menu_fallback' and not (navigate and _home(app)):
                    break
                result.update(source_page=page,samples=[])
                prior=None
                for i in range(3):
                    if i:app.wait(1)
                    pair,path=_sample(app,'stamina_'+str(phase)+'_sample')
                    result['samples'].append(pair[0] if pair else None)
                    if pair and prior==pair:
                        result.update(verified=True,value=pair[0],max=pair[1],evidence=str(path),
                                      captured_at=datetime.now().isoformat(timespec='seconds'))
                        return result
                    if not pair and page=='current_screen' and navigate and not prior:
                        break
                    prior=pair
            result['reason']='stamina_ocr_failed_or_disagreed'
        except Exception as exc:
            result['reason']=f'{type(exc).__name__}: {exc}'
        finally:
            if not result['verified']:
                result['captured_at']=datetime.now().isoformat(timespec='seconds')
                app.log(f"[日报理智实证] {phase}: {result.get('reason','未确认')}",'WARN')
            app._RUN_SUMMARY.setdefault('stamina_observations',{})[str(phase)]=result
        return result
    return capture


@contextmanager
def boundary(app):
    """Both V175 and the standalone Skill enter here. Leave frozen readers intact."""
    import daily_stamina_overcap_v1 as over
    import daily_stamina_live_ocr_v1 as live
    import daily_stamina_terminal_digits_v1 as digits
    if not all(callable(getattr(app,k,None)) for k in ('get_stamina','shot','ocr')):
        yield
        return
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'get_stamina',_reader(app)))
        stack.enter_context(patch.object(app,'_capture_stamina_observation',_capture(app),create=True))
        # The old installers can also run late. Do not re-wrap this reader
        # or peel off another observer's scope / ownership checks.
        def scoped(install):
            def apply(runtime,*a,**kw):
                return runtime if runtime is app else install(runtime,*a,**kw)
            return apply
        for adapter in (over,live,digits):
            stack.enter_context(patch.object(adapter,'install',scoped(adapter.install)))
        yield
