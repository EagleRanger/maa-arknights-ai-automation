"""Narrow backports on owned resources. No version gate, input or template distribution."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from hashlib import sha256
import json
import os
import tempfile

BF='BlackFlow@Roguelike@LastRewardConfirm'
BASE='InfrastBottomLeftTab'
SIGN=('SignInEventEnter','SignInEventEnterByIcon')
CENTERS={
    'InfrastControl': ('ControlCenter', [400,0,880,300], [400,0,880,300], (0,42,48,64), (0,42,96,64)),
    'InfrastControlMini': ('ControlCenterMini', [553,82,396,248], [180,82,770,248], (45,37,38,46), (43,37,74,46)),
}
FILE='ArkStableLocal.json'


def reward_delay(data):
    item=data.get(BF) or {}
    if ('postDelay' not in item and item.get('template')==BF+'.png' and item.get('maxTimes')==4
            and BF+'Observe' in item.get('next',[]) and BF+'Observe' in data):
        return {BF:{'postDelay':500}}
    return {}


def common_tasks(data):
    out={}
    tab=data.get(BASE,{})
    if (tab.get('action')=='ClickRect' and tab.get('algorithm')=='JustReturn' and
            tab.get('specificRect')==[0,719,1,1]):
        out[BASE]={'specificRect':[24,700,1,1]}
    back=data.get('SignInEventReturn',{})
    if (back.get('baseTask')=='CloseAnno' and back.get('template')=='CloseAnno.png'
            and back.get('next')==['Stop'] and all(k in data for k in ('Stop','CloseAnno','SignInEventInPopup'))):
        for key in SIGN:
            x=data.get(key,{})
            if (x.get('action')=='ClickSelf' and x.get('onErrorNext')==['Stop']
                    and 'SignInEventInPopup' in x.get('next',[])):
                out[key]={'onErrorNext':['SignInEventReturn','Stop']}
    return out

def centers(root,data):
    import cv2
    import numpy as np
    changes={};images={}
    for key,(stem,old,new,mask,full) in CENTERS.items():
        row=data.get(key) or {}
        if (row.get('template')!=stem+'.png' or row.get('roi')!=old or
                row.get('templThreshold')!=.95 or row.get('maskRange')!=[1,255]):
            continue
        path=root/'resource/template/InfrastPic/Facilities'/(stem+'.png')
        if not path.is_file():continue
        src=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),1)
        if src is None or src.shape[:2] != ((113,135) if stem=='ControlCenter' else (87,145)):continue
        x,y,w,h=mask
        if src[y:y+h,x:x+w].any():continue
        x,y,w,h=full
        if not src[y:y+h,x:x+w].any():continue
        src[y:y+h,x:x+w]=0
        ok,img=cv2.imencode('.png',src)
        if ok:
            name='ArkStable'+stem+'.png'
            images[name]=img.tobytes()
            changes[key]=dict(roi=new,templThreshold=.85,template=name)
    return changes,images


def make(root,*,rogue=True):
    """Private incremental resource pack; upstream task definitions always load first."""
    root=Path(root)
    data=json.loads((root/'resource/tasks/tasks.json').read_bytes().decode('utf-8-sig'))
    changes=common_tasks(data)
    center,images=centers(root,data)
    changes.update(center)
    if rogue:
        src=root/'resource/tasks/Roguelike/BlackFlow.json'
        if src.is_file():changes.update(reward_delay(json.loads(src.read_bytes().decode('utf-8-sig'))))
    hot=root/'cache/resource'
    # Do not shadow the older single-file format or duplicate a hotfix task.
    if (hot/'tasks.json').is_file() and not (hot/'tasks').is_dir():return {},{}
    for path in (hot/'tasks').rglob('*.json'):
        if path.name==FILE:continue
        if path.is_symlink() or path.resolve()!=path or path.stat().st_size>12_000_000:
            return {},{}
        live=json.loads(path.read_bytes().decode('utf-8-sig'))
        if not isinstance(live,dict):return {},{}
        for key in set(changes)&set(live):changes.pop(key)
        if set(live)&{'SignInEventReturn','CloseAnno','SignInEventInPopup'}:
            for key in SIGN:changes.pop(key,None)
    used={x.get('template') for x in changes.values()}
    return changes,{k:v for k,v in images.items() if k in used}


def _publish(path,blob):
    # Create only under a new name; never truncate an existing file or a hardlink.
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(blob)
    try:
        os.link(tmp,path)
    finally:tmp.unlink(missing_ok=True)


def _payload(tasks,images):
    return {**{'template/'+name:raw for name,raw in images.items()},
            'tasks/'+FILE:json.dumps(tasks,ensure_ascii=False).encode('utf-8')}


def isolated(root,output):
    """An explicit disposable path for the offline Core verification, not an install."""
    data,images=make(Path(root).resolve())
    for name,raw in _payload(data,images).items():_publish(Path(output)/'resource'/name,raw)
    return data

def _private(app):
    root=Path(app.MAA_ROOT).resolve(strict=True)
    if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_process_exists() is not False:return None
    if Path(app._maa_install_root()).resolve(strict=True)!=root:return None
    if getattr(app,'PKG',None) not in ('com.hypergryph.arknights','com.hypergryph.arknights.bilibili'):return None
    import sys
    conn=sys.modules.get('maa_connection_v1')
    base=Path(__file__).resolve().parent
    if conn and conn.context():
        if conn.writable_root(root,base)!=root:return None
    elif root!=base/'.runtime_maa/MAA-App':return None
    return root


def _safe(root,name):
    p=root/name
    if not p.is_relative_to(root) or p.resolve()!=p or '..' in p.parts or p.is_symlink():
        raise ValueError('unexpected overlay location')
    return p


@contextmanager
def gui_resources(app):
    """Only the idle, bound GUI gets overrides; no host or action is started here."""
    from contextlib import ExitStack
    files=[]
    def prepare():
        if files:return
        root=_private(app)
        if not root:return
        hot=root/'cache/resource'
        if hot.resolve()!=hot:return
        # Leave foreign files untouched, even when they happen to have the expected name.
        tasks,images=make(root)
        if not tasks:return
        blobs=_payload(tasks,images)
        paths=[(_safe(hot,n),b) for n,b in blobs.items()]
        if any(p.exists() for p,_ in paths):return
        for p,b in paths:
            _publish(p,b)
            files.append((p,sha256(b).digest(),p.stat().st_ino))
        app._RUN_SUMMARY['stable_resources']=dict(keys=sorted(tasks),restored=False)
    def cleanup():
        for p,h,ino in reversed(files):
            try:
                if p.is_file() and p.resolve()==p and p.stat().st_ino==ino and sha256(p.read_bytes()).digest()==h:
                    p.unlink()
            except OSError:pass  # never mask original queue results
        if files:app._RUN_SUMMARY['stable_resources']=dict(
            app._RUN_SUMMARY.get('stable_resources') or {},restored=all(not p.exists() for p,_,_ in files))
    def wrap(fn):
        def call(*args,**kwargs):
            try:prepare()
            except Exception as exc:
                app._RUN_SUMMARY['stable_resources']=dict(skipped=type(exc).__name__)
                cleanup()
            return fn(*args,**kwargs)
        return call
    with ExitStack() as stack:
        for name in ('_launch_maa_for_background_control','run_maa_daily_tasks'):
            if callable(getattr(app,name,None)):
                stack.enter_context(patch.object(app,name,wrap(getattr(app,name))))
        try:yield
        finally:cleanup()


def with_efficiency(app,original):
    """The original MAA calendar owns dates, region, drop and inventory rules."""
    from functools import wraps
    import math
    import re
    @wraps(original)
    def tip(*args,**kw):
        result=original(*args,**kw)
        try:
            url=(kw.get('activity_path') or (args[1] if len(args)>1 else None) or app.MAA_STAGE_ACTIVITY_CACHE)
            region=kw.get('client',args[4] if len(args)>4 else 'Official')
            stories=result.get('active_side_stories') or []
            if not stories:return result
            calendar=app._read_json_file(str(url),{}).get(region,{}).get('sideStoryStage',{})
            hints=[]
            for story in stories:
                entry=calendar.get(story['key']) or {}
                meta=entry.get('Activity') or {}
                if (meta.get('StageName') or story['key'])!=story.get('name'):continue
                if any(app._maa_api_time_to_utc(meta.get(field),meta.get('TimeZone',8)).isoformat()!=story[key]
                       for field,key in (('UtcStartTime','start_utc'),('UtcExpireTime','expire_utc'))):continue
                rates={};unclear=set()
                for item in entry.get('Stages',[]):
                    code=str(item.get('Value') or item.get('Display') or '')
                    rate=item.get('OrundumEfficiency',item.get('orundumEfficiency'))
                    if not re.fullmatch(r'[A-Za-z0-9]+-\d{1,3}',code) or type(rate) not in (float,int,str):continue
                    try:v=float(rate)
                    except (ValueError,OverflowError):continue
                    if not math.isfinite(v) or v<=0:continue
                    if code in rates and rates[code]!=v:unclear.add(code)
                    rates[code]=v
                if not rates:continue
                required=entry.get('MinimumRequired')
                if required:
                    current=app._maa_version_from_deps()
                    if not current or app._maa_version_key(current)<app._maa_version_key(str(required)):continue
                result_rows=[dict(stage=k,orundum_per_sanity=v) for k,v in rates.items() if k not in unclear]
                if not result_rows:continue
                result_rows.sort(key=lambda row:(-row['orundum_per_sanity'],row['stage']))
                story['orundum_stages']=result_rows
                for item in story.get('stages',[]):
                    code=item.get('stage')
                    if code in rates and code not in unclear:item['orundum_per_sanity']=rates[code]
                hints.append('搓玉效率（合成玉/理智）：'+'，'.join(
                    f"{x['stage']} {x['orundum_per_sanity']:g}" for x in result_rows))
            if hints:
                result['lines']=[*result.get('lines',[]),*hints]
                result['text']=str(result.get('text',''))+'\n'+'\n'.join(hints)
        except (TypeError,ValueError,AttributeError,KeyError,OSError,OverflowError):
            pass
        return result
    return tip
