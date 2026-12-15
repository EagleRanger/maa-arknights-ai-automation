"""Verified DS lobby route. Navigation only: buying and settlement stay in the GUI adapter."""
from contextlib import contextmanager
from unittest.mock import patch
import event_toolbox_gui_v1 as gui
from pathlib import Path
from ark_host.cooperation_v1 import atomic_json
import time


def _tool_window(app,ua):
    from maa_window_handle_v2 import find,inventory
    win=find(ua,app.MAA_PATH)
    if win is not None or ua is None:return win
    # Tray / minimized WPF shell: bind directly, never activate it or scan the desktop.
    rows=[r for r in inventory(app.MAA_PATH) if not r['owner'] and r['enabled']
          and r['class_name'].startswith('HwndWrapper[') and r['title'].startswith('MAA')]
    if len(rows)!=1 or app._maa_process_ids()!={rows[0]['pid']}:return None
    win=ua.ControlFromHandle(rows[0]['hwnd'])
    if win and win.ProcessId==rows[0]['pid']:return win


def wait_main_window(app,ua,*,timeout=120):
    """WPF may be loading resources while the process already exists."""
    import maa_announcement_lookup_v2 as notices
    until=time.monotonic()+timeout
    dismissed=False;phase='主窗口'
    while time.monotonic()<until:
        if not dismissed:
            notice=notices.find(app,ua)
            if notice is not None and app._maa_task_queue_running() is False:
                app._dismiss_maa_announcement(notice)
                dismissed=True
                continue
        win=_tool_window(app,ua)
        if win:
            from tools.maa_gui_control_v1 import named
            phase='小工具标签'
            if len([n for n in named(win,'MaaWpfGui.ViewModels.UI.ToolboxViewModel','TabItemControl',10) if n.IsEnabled])==1:
                return win
        time.sleep(.7)
    raise ValueError('MAA.exe 窗口未就绪：'+phase+'；未提交')


def _ds_event_label(words,event,shop):
    """Navigation-only repair after zoom. Never correct currency, prices or the shop page."""
    if event!='星星不愿入睡' or shop!='星光集市' or gui.label_hits(words,event):return words
    labels={t for t,_,_ in words}
    terminal=bool(labels&{'attention','to-dolist','maintheme'}) and any(
        '嬉闹惊梦' in t and x<700 and 740<=y<925 for t,x,y in words)
    lobby={'白日梦集','美梦时间','星光集市','小仙女的赠礼'}<=labels
    if terminal==lobby:return words
    hits=[(x,y) for t,x,y in words if t=='星星不愿人睡' and x<700 and
          (470<y<800 if terminal else 840<y<1050)]
    if not hits or any(abs(x-hits[0][0])>32 or abs(y-hits[0][1])>20 for x,y in hits):return words
    return [*words,(event,*hits[0])]


def _zero_balance(app,task,row,words):
    """Recover only a lone slashed zero. A missing digit is never a balance."""
    if (gui.corner_balances(words) or not any('关闭时间' in t for t,_,_ in words)
            or not gui.label_hits(words,task['identity']['name'])):
        return row,words
    read=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
    if not callable(read):return row,words
    from poll_frames_v1 import image_of
    import cv2
    try:
        img=image_of(row['screenshot'])
        if img is None or img.shape[:2]!=(1080,1920):return row,words
        # The preceding cell must be empty, otherwise 10/100 could end in 0.
        strip=img[41:75,1800:1852,:3].min(axis=2)>125
        if strip[:,:24].any() or strip[:,24:].sum()<65:return row,words
        crops=[cv2.resize(img[y:b,x:r],None,fx=3,fy=3)
               for x,y,r,b in ((1810,33,1859,80),(1818,38,1856,76))]
        values,_=read(crops)
        if len(values)!=2 or not all(str(t).strip()=='0' and float(c)>=.94 for t,c in values):
            return row,words
    except (OSError,ValueError,TypeError,KeyError,IndexError,cv2.error):
        return row,words
    hit=('0',1837,58)
    checked=[*words,hit]
    if not gui.page_ready(task,checked):return row,words
    return dict(row,items=[*row.get('items',[]),hit],balance_source='same_frame_zero_dual_read'),checked


def route(app,out,event,task,run_id=None):
    name=task['identity']['name']
    reread={}
    def zoom(row,words,label,roi):
        from scan_retry_v1 import recover
        enlarged=recover(app,row['screenshot'],words,target=label,roi=roi)
        result=[(gui.key(t),x,y) for t,x,y in enlarged]
        if label==event:result=_ds_event_label(result,event,name)
        reread.update(target=label,roi=roi,screenshot=row['screenshot'],matched=bool(gui.label_hits(result,label)))
        return result
    def screen(tag):
        row,words=gui.observe(app,out,tag)
        if gui.page_ready(task,words):return row,words
        labels={t for t,_,_ in words}
        if '干员' in labels and '基建' in labels and not gui.label_hits(words,event):
            # A bad home banner isn't evidence for or against an event. Re-read it,
            # then use the neutral Terminal and identify the actual event card there.
            words=zoom(row,words,event,(1530,270,1910,386))
        elif labels&{'attention','to-dolist','maintheme'} and len(
                [(x,y) for x,y in gui.label_hits(words,event) if x<700 and 470<y<800])!=1:
            words=zoom(row,words,event,(0,465,710,815))
        elif '白日梦集' in labels and not gui.label_hits(words,name):
            words=zoom(row,words,name,(620,860,1220,1080))
        elif '白日梦集' in labels and not gui.label_hits(words,event):
            words=zoom(row,words,event,(0,690,690,1060))
        elif any('关闭时间' in t for t in labels) and not gui.label_hits(words,name):
            words=zoom(row,words,name,(0,115,650,335))
        return _zero_balance(app,task,row,words)
    def handoff(row):
        # The receiver may recognise the originals and navigate once under this owner.
        # The game page, currency and stock still have to pass the same check before purchase.
        note=dict(target=name,event=event,screenshot=row['screenshot'],local_reread=dict(reread),submitted=False,
                  next='看原图确认活动和入口。能确定就在原宿主进入该商店后 recheck；不能确定就停，不试买。')
        atomic_json(Path(out)/'navigation_review.json',note)
        if not run_id or not callable(getattr(app,'_startup_ai_wait',None)):return None
        first=True;accepted=[]
        def verify():
            nonlocal first
            if first:current=row;ok=False;first=False
            else:
                current,words=screen('shop_ai_readback')
                ok=gui.page_ready(task,words) and len(gui.corner_balances(words))==1
                if ok:accepted.append(current)
            return dict(ok=ok,read_only=True,state='event_store' if ok else 'store_navigation_unverified',
                        evidence=[current['screenshot']],target=name,next=note['next'])
        app._startup_ai_wait('store_navigation_after_zoom',verify)
        return accepted[-1] if accepted else None
    def locate(words):
        hits=lambda label:gui.label_hits(words,label)
        def only(points):
            return points[0] if len(points)==1 else None
        # Never click a shop tab or leave a partially recognised payment screen.
        if any('关闭时间' in t or '售罄' in t or '库存' in t for t,_,_ in words):return 'hold',None
        if hits(name):
            p=only([(x,y) for x,y in hits(name) if y>=900])
            if p and hits(event) and hits(task['identity']['currency']):
                return 'lobby',(p[0],p[1]-50)
            return 'hold',None
        if hits('白日梦集') and hits('美梦时间'):return 'lobby',None  # stay on this hub for visual review
        if {t for t,_,_ in words}&{'attention','to-dolist','maintheme'}:
            return 'terminal',only([(x,y) for x,y in hits(event) if x<700 and 470<y<800])
        if hits('干员') and hits('基建'):
            return 'home',only([(x,y) for x,y in hits('终端') if x>900 and y<470])
        return 'unknown',None
    row,words=screen('initial');advanced=-1
    if gui.page_ready(task,words):return row
    if locate(words)[0]=='unknown':
        if app.goto_main_menu() is not True:return handoff(row)
        row,words=screen('at_home')
    for _ in range(3):
        if gui.page_ready(task,words):return row
        page,point=locate(words)
        order={'home':0,'terminal':1,'lobby':2}.get(page,-1)
        if not point or order<=advanced:return handoff(row)
        app.tap(*point);advanced=order
        for n in range(5):
            app.wait(1);row,words=screen(f'shop_{page}_{n}')
            if gui.page_ready(task,words):return row
            next_page,next_point=locate(words)
            # The lobby labels arrive before the bottom row and balance.
            if next_point and {'home':0,'terminal':1,'lobby':2}.get(next_page,-1)>advanced:break
    return handoff(row)

@contextmanager
def boundary(run_id=None):
    original=gui.navigate
    start=gui.click_start
    def ready(app,item,reserve):
        # This only prepares the WPF tool. Keep the official store selection,
        # reservation, purchase rules and settlement code unchanged.
        import uiautomation as ua
        if app._maa_task_queue_running() is not False:raise ValueError('队列非空或未知')
        if not app._maa_process_ids():app._launch_maa_for_background_control()
        win=wait_main_window(app,ua)
        pid,hwnd=win.ProcessId,win.NativeWindowHandle
        def pinned(provider):
            current=_tool_window(app,provider)
            if (not hwnd or current is None or current.NativeWindowHandle!=hwnd
                    or current.ProcessId!=pid or app._maa_process_ids()!={pid}):
                raise ValueError('窗口归属变化，未提交')
            return current
        def once(actual):
            pinned(ua)
            if actual!=pid or app._maa_task_queue_running() is not False:raise ValueError('队列归属变化，未提交')
            reserve(actual)
        pinned(ua)
        with patch.object(app,'_find_real_maa_window',pinned):
            return start(app,item,once)
    def navigate(app,out,event,task):
        if (event=='星星不愿入睡' and task.get('kind')=='event_store' and
                (task.get('identity') or {}).get('name')=='星光集市'):
            return route(app,out,event,task,run_id)
        return original(app,out,event,task)
    with patch.object(gui,'navigate',navigate),patch.object(gui,'click_start',ready):yield
