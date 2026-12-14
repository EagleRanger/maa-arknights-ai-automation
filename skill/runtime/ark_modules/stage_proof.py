"""Reuse evidence observed inside this one stage call, not a historical progress flag."""
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch


def fingerprint(path):
    try:
        p=Path(path)
        return str(p),sha256(p.read_bytes()).digest()
    except (OSError,TypeError):return None


@contextmanager
def observe(app,event,stage,layer):
    proof={}; armed=False; settled=None
    detail_name='verify_event_challenge_cleared' if layer=='challenge' else 'verify_event_stage_cleared'
    ratio_name='_event_challenge_badge_ratio' if layer=='challenge' else '_event_normal_badges_ratio'
    names=('run_maa_copilot','verify_battle','_victory_three_star_status',detail_name,ratio_name)
    if not all(callable(getattr(app,n,None)) for n in names):
        yield proof;return
    launch,battle,stars,detail,ratio=(getattr(app,n) for n in names)
    def submit(path,*a,**kw):
        nonlocal armed,settled
        armed=False;settled=None;proof.clear()
        try:
            job=json.loads(Path(path).read_bytes());ids={stage.get('internal')}
            if layer=='challenge':ids.add(stage.get('challenge_internal'))
            exact=bool(job.get('stage_name')) and job['stage_name'] in ids
        except (OSError,ValueError,TypeError,AttributeError):exact=False
        ok=launch(path,*a,**kw);armed=bool(ok and exact);return ok
    def verify(*a,**kw):
        nonlocal armed,settled
        matched=armed;armed=False;settled=None;proof.clear();frame=None
        def capture(path,*args,**opts):
            nonlocal frame
            r=stars(path,*args,**opts)
            frame=fingerprint(path) if matched and r.get('perfect') is True else None
            return r
        with patch.object(app,'_victory_three_star_status',capture):out=battle(*a,**kw)
        if matched and out=='perfect' and frame:settled=frame
        return out
    def read(ev,name,*a,**kw):
        nonlocal settled
        before=settled;settled=None;proof.clear();frame=None
        def capture(path,*args,**opts):
            nonlocal frame
            value=ratio(path,*args,**opts);frame=fingerprint(path) if before and value>=.08 else None;return value
        with patch.object(app,ratio_name,capture):out=detail(ev,name,*a,**kw)
        ok=out is True if layer=='challenge' else out==(True,True)
        if before and frame and before!=frame and ok and ev is event and name==stage['display']:
            proof.update(settlement=before,detail=frame)
        return out
    with ExitStack() as stack:
        for n,fn in zip((names[0],names[1],detail_name),(submit,verify,read)):
            stack.enter_context(patch.object(app,n,fn))
        yield proof


def retain(proof,folder):
    """Source cache can rotate. Keep the two checked frames without taking another screenshot."""
    if set(proof)!={'settlement','detail'}:return ()
    try:
        data=[]
        for k in ('settlement','detail'):
            path,expected=proof[k];b=Path(path).read_bytes()
            if sha256(b).digest()!=expected:return ()
            data.append(b)
        if any(not b.startswith(b'\x89PNG\r\n\x1a\n') for b in data) or data[0]==data[1]:return ()
        out=Path(folder)/'verified_stage_frames';out.mkdir(parents=True,exist_ok=True)
        result=[]
        for b in data:
            path=out/(sha256(b).hexdigest()+'.png')
            if not path.exists():
                with path.open('xb') as f:f.write(b)
            if path.read_bytes()!=b:return ()
            result.append(str(path))
        return tuple(result)
    except OSError:return ()
