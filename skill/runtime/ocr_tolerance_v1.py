"""Read-only OCR recovery; known actions and original-owner AI handoff remain."""
from contextlib import contextmanager, nullcontext
from unittest.mock import patch
from ark_modules import vision


def navigation_home(items):
    """Navigation does not require a perfect account-ID label or terminal font."""
    regions={'采购中心':(1080,600,1420,825),'公开招募':(1380,650,1660,840),
             '基建':(1320,780,1680,1040),'仓库':(1650,800,1910,1060),
             '干员':(1330,410,1650,610),'编队':(1000,410,1320,620)}
    hits=set();terminal=False
    for t,x,y in items:
        label=str(t).replace(' ','').replace('編隊','编队').replace('終端','终端')
        if label in ('首页','首頁') and 40<=x<=280 and 250<=y<=500:
            return False  # A shortcut overlay can expose the home controls behind it.
        if 450<x<1500 and 150<y<920 and any(k in label for k in (
                '确认退出','确定退出','离开罗德岛','确认升级','获得物资','配给',
                '签到','许愿墙','活动公告','系统公告','确定','取消')):
            return False
        if label=='终端' and 1300<x<1600 and 100<y<420:terminal=True
        if label in regions:
            a,b,c,d=regions[label]
            if a<=x<=c and b<=y<=d:hits.add(label)
    return len(hits)>=5 or (terminal and len(hits)>=4)


def line_items(app,path,rect,scale=2):
    """Known one-line ROI only: reuse the selected recognizer, not a new model."""
    import cv2,numpy as np
    source=cv2.imdecode(np.fromfile(str(path),dtype=np.uint8),1)
    a,b,c,d=rect
    if source is None or source.shape[:2]!=(1080,1920) or not (0<=a<c<=1920 and 0<=b<d<=1080):
        return []
    engine=getattr(app,'_ocr_engine',None)
    recognize=getattr(engine,'text_recognizer',None)
    if not callable(recognize):return []
    crop=cv2.resize(source[b:d,a:c],None,fx=scale,fy=scale)
    rows,_seconds=recognize([crop])
    return [(str(text),(a+c)/2,(b+d)/2) for text,score in rows if float(score)>=.5]


def credit_return(port,path,items):
    """Only the credit shelf and a real MAA QuickSwitch control, never a purchase."""
    tabs={'信用交易所','凭证交易所','家具商店','源石交易所'}
    if not tabs<={str(t).strip() for t,x,y in items if 105<y<205}:return None
    if not any(t=='已领取' and x>1250 and y<110 for t,x,y in items):return None
    if any(any(s in str(t) for s in ('确认购买','取消','确认兑换','确定','获得物资','是否购买'))
           for t,x,y in items if 220<y<1040):return None
    root=getattr(getattr(port,'runtime',None),'_maa_install_root',None)
    if not callable(root):return None
    from pathlib import Path
    import cv2,numpy as np
    try:
        src=cv2.imdecode(np.fromfile(str(path),np.uint8),1)
        dst=Path(root())/'resource/template/QuickSwitch/Menu.png'
        tmpl=cv2.imdecode(np.fromfile(str(dst),np.uint8),1)
        if src is None or src.shape[:2]!=(1080,1920) or tmpl is None or tmpl.std()<5:return None
        roi=cv2.resize(src,(1280,720),interpolation=cv2.INTER_AREA)[:95,180:385]
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(roi,tmpl,cv2.TM_CCOEFF_NORMED))
        if score>=.94:return round((180+x+tmpl.shape[1]/2)*1.5),round((y+tmpl.shape[0]/2)*1.5)
    except (cv2.error,OSError,ValueError,TypeError):return None


def tolerant_read(self,tag):
    """Unknown is re-observed, not an immediate terminal signal or new click."""
    paths=[];unknown=0
    for n in range(self.max_frames):
        path,at=self.port.capture(f'{tag}_{n}')
        if at.tzinfo is None or not 0<=(self.port.now()-at).total_seconds()<=5:
            raise ValueError('stale capture')
        values=tuple(self.port.ocr(path));kind,positions=self.classify(values)
        if kind=='unknown' and any(t.source=='credit_shelf' for t in getattr(self,'transitions',())):
            menu=credit_return(self.port,path,values)
            if menu:kind,positions='credit_shelf',{'menu':menu}
        paths.append(str(path));frame=vision.Frame(str(path),at,values,kind,positions or {})
        if kind not in ('unknown','transition'):return frame,tuple(paths)
        if kind=='unknown':
            unknown+=1
            if unknown>=3:return frame,tuple(paths)
        if n+1<self.max_frames:self.port.wait(.5)
    return frame,tuple(paths)


def _state_home_rows(app,read_state):
    """Observe the current state read, not a previous page or an extra capture."""
    scope=getattr(app,'_frame_pipeline',None)
    generation=getattr(scope,'generation',None)
    if generation is None:return read_state(),()
    shot,ocr=app.shot,app.ocr
    path,rows,captures=None,(),0
    def capture(*a,**kw):
        nonlocal path,rows,captures
        captures+=1
        path,rows=None,()
        value=shot(*a,**kw)
        if captures==1 and (a[0] if a else kw.get('name'))=='state':path=value
        return value
    def locate(source,*a,**kw):
        nonlocal rows
        result=ocr(source,*a,**kw)
        if path and source==path and not a and not kw and isinstance(result,(list,tuple)):
            rows=tuple(result)
        return result
    with patch.object(app,'shot',capture),patch.object(app,'ocr',locate):
        state=read_state()
    if getattr(app,'_frame_pipeline',None) is not scope or scope.generation!=generation:
        return state,()
    return state,rows


@contextmanager
def boundary(app):
    import navigation_routes_v1 as routes
    original_state=app.get_state;original_home=app.goto_main_menu
    original_recover=app._wait_unknown_navigation_page
    original_classify=vision.classify_existing
    def classify(items):
        if navigation_home(items):return 'home',{}
        return original_classify(items)
    def state():
        # Re-run the real consumer; never replay its previous OCR array.
        for attempt in range(3):
            metrics=app._RUN_SUMMARY.setdefault('ocr_tolerance',{})
            metrics['state_reads']=metrics.get('state_reads',0)+1
            value=original_state()
            if value!='unknown':return value
            app._RUN_SUMMARY.setdefault('ocr_tolerance',{}).setdefault('unknown_state_reads',0)
            app._RUN_SUMMARY['ocr_tolerance']['unknown_state_reads']+=1
            if attempt<2:app.wait(.5)
        return value
    def home():
        current,rows=_state_home_rows(app,original_state)
        if current not in ('unknown','main_menu','terminal_list'):
            return original_home()
        if current=='main_menu' and navigation_home(rows):
            metrics=app._RUN_SUMMARY.setdefault('home_state_frame_reuse',{})
            metrics['navigation_checks_saved']=metrics.get('navigation_checks_saved',0)+1
            return True
        if current=='terminal_list' and routes.enabled(app,'terminal_home') and routes.terminal_overview(rows):
            return routes.home_from_terminal(app,original_home,original_state,_state_home_rows,navigation_home)
        p=app.shot('navigation_home_shape')
        if navigation_home(app.ocr(p)):return True
        return original_home()
    def recover():
        if app._maa_task_queue_running() is not False:return original_recover()
        port=vision.RuntimeVisionPort(app,lambda:bool(app._RUN_MUTEX_HANDLE))
        credit=vision.Transition('credit_shelf','quick_nav',lambda p,f:p.tap(*f.positions['menu']),
                                 lambda f:'menu' in f.positions)
        reader=vision.Vision(port,classify,vision.existing_home_transitions()+(credit,),max_frames=3)
        proof=reader.reach('home')
        if proof.status=='succeeded':return True
        wait=getattr(app,'_startup_ai_wait',None)
        if not callable(wait):return original_recover()
        def verify():
            p=app.shot('navigation_ai_recheck')
            ready=navigation_home(app.ocr(p)) and app._maa_task_queue_running() is False
            return dict(ok=ready,read_only=True,state='main_menu' if ready else 'unknown',evidence=[str(p)])
        wait('navigation_ocr_unverified_preserve_scene',verify)
        return verify()['ok']
    target=getattr(app,'goto_terminal_main',None)
    terminal=(patch.object(app,'goto_terminal_main',lambda:routes.go_terminal(app,target,original_state,_state_home_rows,navigation_home))
              if callable(target) else nullcontext())
    with terminal,patch.object(app,'get_state',state),patch.object(app,'goto_main_menu',home), \
         patch.object(app,'_wait_unknown_navigation_page',recover), \
         patch.object(vision.Vision,'read',tolerant_read), \
         patch.object(vision,'classify_existing',classify):
        yield


def run_composed(operation,app):
    # Install after the legacy installers, at the actual daily-engine seam.
    import run_daily as engine
    original=engine.main
    def main(*args,**kwargs):
        with boundary(app):return original(*args,**kwargs)
    with patch.object(engine,'main',main):return operation()
