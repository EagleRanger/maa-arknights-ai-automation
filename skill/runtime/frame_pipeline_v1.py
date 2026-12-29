"""One bounded, local perception scope. Never substitute a screen observation."""
from collections import OrderedDict
from contextlib import ExitStack, contextmanager, nullcontext
from copy import deepcopy
from functools import wraps
from hashlib import sha256
import os
from pathlib import Path
from threading import local
from time import perf_counter_ns
from unittest.mock import patch

_LIMIT=12*1024*1024


@contextmanager
def select_observer():
    """New graphs install boundary() after OCR setup. Do not also cache by path."""
    import daily_observation_efficiency_v1 as legacy
    with patch.object(legacy,'boundary',nullcontext):
        yield


class Timings:
    """Inclusive wall time per entry and exclusive time after nested calls."""
    def __init__(self,clock=perf_counter_ns):
        self.clock=clock
        self.scope=local()
        self.data=dict(version=1,operations={},root_ns=0,recognition_hits=0,
                       decode_hits=0,invalidations=0,frames_read=0)
        # Older report readers consume inclusive seconds; project them from the
        # same clock rather than installing a second OCR cache and timer.
        self.compat=dict(version=2,ocr_cache_hits=0,operations={})

    @contextmanager
    def measure(self,name):
        prev=getattr(self.scope,'current',None)
        self.scope.current=layer=[self.clock(),0]
        try:yield
        finally:
            elapsed=self.clock()-layer[0]
            self.scope.current=prev
            if prev is None:self.data['root_ns']+=elapsed
            else:prev[1]+=elapsed
            row=self.data['operations'].setdefault(name,dict(calls=0,inclusive_ns=0,self_ns=0,max_ns=0))
            row['calls']+=1
            row['inclusive_ns']+=elapsed
            row['self_ns']+=elapsed-layer[1]
            row['max_ns']=max(row['max_ns'],elapsed)
            if name in ('shot','ocr','ocr_text','goto_main_menu','wait_maa_complete'):
                self.compat['operations'][name]=dict(calls=row['calls'],
                    seconds=row['inclusive_ns']/1e9,max_seconds=row['max_ns']/1e9)

    def publish(self,app):
        # Legacy main replaces _RUN_SUMMARY after acquiring the instance lock.
        summary=getattr(app,'_RUN_SUMMARY',None)
        if isinstance(summary,dict) and (summary.get('frame_timing') is not self.data
                or summary.get('execution_timing') is not self.compat):
            summary.update(frame_timing=self.data,execution_timing=self.compat)

    def wrapper(self,app,name,fn):
        @wraps(fn)
        def timed(*a,**k):
            self.publish(app)
            with self.measure(name):return fn(*a,**k)
        return timed


class FrameScope:
    def __init__(self,timings):
        self.t=timings
        self.reset()

    def reset(self):
        self.image=None
        self.cache=OrderedDict()
        self.generation=getattr(self,'generation',0)+1

    def invalidate(self,fn):
        @wraps(fn)
        def action(*a,**k):
            self.reset()
            self.t.data['invalidations']+=1
            try:return fn(*a,**k)
            finally:self.reset()
        return action

    def _png(self,path):
        if not isinstance(path,(str,Path)):return None
        try:
            with self.t.measure('read_image'):
                p=Path(path)
                if p.suffix.lower()!='.png' or not 24<=p.stat().st_size<=_LIMIT:return None
                with p.open('rb') as f:
                    data=f.read(_LIMIT+1)
                    s=os.fstat(f.fileno())
                if not 24<=len(data)==s.st_size<=_LIMIT or not data.startswith(b'\x89PNG\r\n\x1a\n'):return None
                if not data.endswith(b'IEND\xaeB`\x82'):return None
                self.t.data['frames_read']+=1
                return sha256(data).digest(),data,(s.st_ino,s.st_mtime_ns,s.st_size)
        except (OSError,ValueError):return None

    def image_for_region(self,path):
        import cv2,numpy as np
        src=self._png(path)
        if not src:
            with self.t.measure('decode'):
                return cv2.imdecode(np.fromfile(str(path),dtype=np.uint8),1)
        digest,data,_=src
        if self.image is not None and self.image[0]==digest:
            self.t.data['decode_hits']+=1
            return self.image[1]
        with self.t.measure('decode'):
            frame=cv2.imdecode(np.frombuffer(data,np.uint8),1)
        if frame is not None and frame.shape==(1080,1920,3):
            frame.setflags(write=False)
            self.image=(digest,frame)
        return frame

    def scan(self,engine,image,kw):
        name='full_ocr' if isinstance(image,(str,Path)) else 'region_ocr'
        def run():
            with self.t.measure(name):return engine(image,**kw)
        if set(kw)-{'use_det','use_cls'}:return run()
        opts=(kw.get('use_det',engine.use_text_det),kw.get('use_cls',engine.use_angle_cls))
        if not all(type(v) is bool for v in opts):return run()
        mark=None
        if name=='full_ocr':
            src=self._png(image)
            if not src:return run()
            digest,_,mark=src
        else:
            import numpy as np
            if not isinstance(image,np.ndarray) or image.dtype!=np.uint8 or not image.size or image.nbytes>_LIMIT:
                return run()
            with self.t.measure('fingerprint'):
                digest=(image.shape,sha256(np.ascontiguousarray(image)).digest())
        generation=self.generation
        key=(generation,opts,name,digest)
        if key in self.cache:
            self.cache.move_to_end(key)
            self.t.data['recognition_hits']+=1
            self.t.compat['ocr_cache_hits']+=1
            return deepcopy(self.cache[key]),0.0
        rows,seconds=run()
        if mark is not None:
            try:s=Path(image).stat()
            except OSError:return rows,seconds
            if (s.st_ino,s.st_mtime_ns,s.st_size)!=mark:return rows,seconds
        # An empty read may be a transient recognition failure, not a negative.
        if rows and isinstance(rows,(list,tuple)) and generation==self.generation:
            self.cache[key]=deepcopy(rows)
            while len(self.cache)>4:self.cache.popitem(last=False)
        return rows,seconds

class Recognizer:
    """Pass worker configuration and non-image APIs through to the real instance."""
    def __init__(self,engine,scope):
        object.__setattr__(self,'_origin',engine)
        object.__setattr__(self,'_scope',scope)
    def __getattr__(self,name):return getattr(self._origin,name)
    def __setattr__(self,name,value):setattr(self._origin,name,value)
    def __call__(self,image,**kwargs):return self._scope.scan(self._origin,image,kwargs)
    def text_recognizer(self,images):
        with self._scope.t.measure('digits_ocr'):
            return self._origin.text_recognizer(images)


# The five adapters are consecutive at the legacy Home seam. A positive
# result may tap/back or update progress: only fan out an unrelated, readable
# observation. Do not share SSS settlement, late popups, state or verification.
_HOME_PROBES=('dp_v46_startup_result_probe','dp_v45_main_escape_probe',
              'dp_v37_main_escape_probe','dp_v35_main_escape_probe','event_lobby_startup_probe')


def _ordinary_screen(rows):
    from scan_retry_v1 import norm
    labels=[norm(t) for t,_,_ in rows]
    words=set(labels)
    if not any(a in words and b in words for a,b in (
            ('TO-DOLIST','前往上一次作战'),('基础物品','消耗物品'),('进驻总览','建造模式'),
            ('剿灭委托','每周报酬合成玉'),('代理指挥','开始行动'),('日常任务','周常任务'))):
        return False
    text=''.join(labels)
    return not any(mark in text for mark in (
        'DP-','DS-','DOLL','BREEZY','MISSION','挑战成功','游玩结束','旅行计划','校园商店',
        '通学路','月行水上','SURLUN','获得物资','获得奖励','签到','公告','确认','是否','网络异常'))


def _home_probes(app,scope,fn):
    @wraps(fn)
    def home(*a,**kw):
        shot,ocr=app.shot,app.ocr
        path=identity=None
        index=0
        def cancel():
            nonlocal path,identity,index
            path=identity=None
            index=0
        def interrupt(call):
            @wraps(call)
            def run(*args,**opts):
                cancel()
                return call(*args,**opts)
            return run
        def capture(*args,**opts):
            nonlocal path,index,identity
            tag=args[0] if len(args)==1 and not opts else None
            if identity and identity[2] and index<len(_HOME_PROBES) and tag==_HOME_PROBES[index]:
                generation,mark,until=identity
                image=scope._png(path)
                if generation==scope.generation and perf_counter_ns()<until and image and image[0]==mark:
                    index+=1
                    data=scope.t.data
                    data['home_probe_shots_saved']=data.get('home_probe_shots_saved',0)+1
                    return path
            cancel()
            result=shot(*args,**opts)
            if tag==_HOME_PROBES[0]:
                image=scope._png(result)
                if image:
                    path=result
                    identity=(scope.generation,image[0],0)
                    index=1
            return result
        def read(p,*args,**opts):
            nonlocal identity
            generation=scope.generation
            rows=ocr(p,*args,**opts)
            if not path:return rows
            if (p!=path or generation!=identity[0] or args or opts or generation!=scope.generation
                    or not rows or not _ordinary_screen(rows)):
                cancel()
            elif index==1 and not identity[2]:
                # Measure the handoff gap, not inference time. This frame
                # cannot authorize input: all candidate screens fall back.
                identity=(generation,identity[1],perf_counter_ns()+1_000_000_000)
            return rows
        with ExitStack() as stack:
            stack.enter_context(patch.object(app,'shot',capture))
            stack.enter_context(patch.object(app,'ocr',read))
            for name in ('wait','keyevent'):
                call=getattr(app,name,None)
                if callable(call):stack.enter_context(patch.object(app,name,interrupt(call)))
            return fn(*a,**kw)
    return home


@contextmanager
def boundary(app):
    existing=getattr(app,'_frame_pipeline',None)
    if isinstance(existing,FrameScope):
        yield existing
        return
    scope=FrameScope(Timings())
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'_frame_pipeline',scope,create=True))
        scope.t.publish(app)
        for name in ('shot','ocr','ocr_text','goto_main_menu','wait_maa_complete','get_state'):
            fn=getattr(app,name,None)
            if callable(fn):stack.enter_context(patch.object(app,name,scope.t.wrapper(app,name,fn)))
        for name in ('tap','swipe','back'):
            fn=getattr(app,name,None)
            if callable(fn):stack.enter_context(patch.object(app,name,scope.invalidate(fn)))
        engine=getattr(app,'_ocr_engine',None)
        cfg=getattr(getattr(engine,'worker',None),'config',None)
        if (callable(engine) and isinstance(cfg,dict) and cfg.get('model')=='PP-OCRv6-small'
                and hasattr(engine,'use_text_det') and hasattr(engine,'use_angle_cls')
                and callable(getattr(engine,'text_recognizer',None))):
            stack.enter_context(patch.object(app,'_ocr_engine',Recognizer(engine,scope)))
            fn=getattr(app,'goto_main_menu',None)
            if callable(fn) and callable(getattr(app,'shot',None)) and callable(getattr(app,'ocr',None)):
                stack.enter_context(patch.object(app,'goto_main_menu',_home_probes(app,scope,fn)))
        try:yield scope
        finally:
            scope.reset()
            scope.t.publish(app)
