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


def read_corner_amount(app,row,words):
    """Reread the entire printed amount, never infer one from price or change."""
    if gui.corner_balances(words):return
    read=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
    if not callable(read):return
    from poll_frames_v1 import image_of
    import cv2
    try:
        img=image_of(row['screenshot'])
        if img is None or img.shape[:2]!=(1080,1920):return
        # Right-aligned numeric cells. Stop at the gap before the currency
        # icon. Reject partial cells and truncated suffixes (e.g. 31 -> 1).
        strip=img[41:75,:,:3].min(axis=2)>125
        count=0
        for right in range(1848,1659,-21):
            pixels=strip[:,right-21:right].sum()
            if not pixels:break
            if pixels<65 or count==8:return
            count+=1
        if not count:return
        start=1848-count*21
        crops=[cv2.resize(img[y:b,x:r],None,fx=3,fy=3)
               for x,y,r,b in ((start-4,36,1852,80),(start-9,38,1856,76))]
        values,_=read(crops)
        if len(values)!=2:return
        digit=str(values[0][0]).strip()
        if len(digit)==count and digit.isascii() and digit.isdigit() and str(int(digit))==digit and all(
                str(t).strip()==digit and float(c)>=.94 for t,c in values):
            return (digit,1837,58)
    except (OSError,ValueError,TypeError,KeyError,IndexError,cv2.error):
        return


def _zero_balance(app,task,row,words):
    """Compatibility entry for the store shelf; validate the entire shelf too."""
    if (not any('关闭时间' in t for t,_,_ in words)
            or not gui.label_hits(words,task['identity']['name'])):
        return row,words
    hit=read_corner_amount(app,row,words)
    if not hit:return row,words
    checked=[*words,hit]
    if not gui.page_ready(task,checked):return row,words
    source='same_frame_zero_dual_read' if hit[0]=='0' else 'same_frame_digit_dual_read'
    return dict(row,items=[*row.get('items',[]),hit],balance_source=source),checked


def route(app,out,event,task,run_id=None):
    from daily_medal_home_recovery_v1 import is_home
    name=task['identity']['name']
    reread={}
    def card(words):
        from event_map_reuse_v1 import terminal_card,AmbiguousNavigation
        try:point=terminal_card(words,event,strict=True)
        except AmbiguousNavigation:return
        if point:return point
        hits=gui.label_hits(words,event)
        if len(hits)==1 and hits[0][0]<700 and 470<hits[0][1]<800:return hits[0]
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
        if is_home(words):return row,words
        if labels&{'attention','to-dolist','maintheme'} and not card(words):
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
        if any(k in t for t,_,_ in words for k in
               ('关闭时间','售罄','库存','确认','取消','购买数量','支付','网络异常','正在连接')):return 'hold',None
        if is_home(words):
            return 'home',only(hits('终端'))
        if hits(name):
            p=only(hits(name))
            if p and p[1]<900 and not (p[1]>540 and hits('白日梦集') and hits('美梦时间')):p=None
            if p and hits(event) and hits(task['identity']['currency']):
                return 'lobby',(p[0],p[1]-50)
            return 'hold',None
        if hits('白日梦集') and hits('美梦时间'):return 'lobby',None  # stay on this hub for visual review
        if {t for t,_,_ in words}&{'attention','to-dolist','maintheme'}:
            return 'terminal',card(words)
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
        if (not task.get('exchange_window') and event=='星星不愿入睡' and task.get('kind')=='event_store' and
                (task.get('identity') or {}).get('name')=='星光集市'):
            return route(app,out,event,task,run_id)
        return original(app,out,event,task)
    with patch.object(gui,'navigate',navigate),patch.object(gui,'click_start',ready):yield
