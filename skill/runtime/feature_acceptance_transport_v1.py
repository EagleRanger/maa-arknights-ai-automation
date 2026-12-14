"""Extend the verified mechanical transport with explicit feature commands."""
from contextlib import contextmanager
from unittest.mock import patch
import module_test_transport_v1 as base
import json,os,time
from pathlib import Path
from uuid import uuid4
from feature_frame_brief_v1 import current

ORIGINAL=base.admit
ACTIONS=base.ACTIONS|{'module','battle','service'}
SERVICES={'press_scan','press_solve','press_daily'}
Commands=base.Commands

def admit(command,receipt):
    if command.get('frame_ref') is not None:
        rows=receipt.get('frames') or []
        if not rows:raise ValueError('no current evidence frame')
        out=Path(rows[-1]['screenshot']).resolve().parent.parent
        _,_,ref,_=current(out,receipt)
        if ref!=command['frame_ref'] or ('seq' in command and command['seq']!=rows[-1]['seq']):
            raise ValueError('依据不是这次宿主的最新帧，不提交、不重放')
    action=command.get('action')
    if action not in {'module','battle','service'}:return ORIGINAL(command,receipt)
    row=ORIGINAL(dict(command,action='wait'),receipt);row['action']=action
    if action=='service' and row.get('service') not in SERVICES:
        raise ValueError('explicit supported feature service required')
    if action=='battle' and (not isinstance(row.get('job'),str) or not row['job'].endswith('.json')):
        raise ValueError('explicit checked local mission job required')
    return row

@contextmanager
def boundary():
    with patch.object(base,'admit',admit):yield

def submit(output,command):
    if command.get('action') in ('tap','swipe') and not command.get('frame_ref'):
        raise ValueError('坐标须绑定实际读取的当前帧')
    output=Path(output);directory=output/'commands';directory.mkdir(parents=True,exist_ok=True)
    with (directory/'.submit.lock').open('a+b') as guard:
        if os.name=='nt':
            import msvcrt
            guard.seek(0);msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for p in directory.glob('*.json'):
            if p.name.endswith('.ack.json'):continue
            ack=p.with_suffix('.ack.json')
            if not ack.exists() or json.loads(ack.read_bytes()).get('status') not in ('returned','rejected'):
                raise ValueError('上一条命令仍在途；先读结果，不再投递')
        receipt=json.loads((output/'receipt.json').read_bytes())
        if receipt.get('finished_at'):raise ValueError('acceptance session has ended')
        if 'frame_ref' in command:current(output,receipt)
        row=admit(command,receipt);path=directory/(str(time.time_ns())+'-'+uuid4().hex[:8]+'.json')
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(row,ensure_ascii=False),encoding='utf8');tmp.replace(path)
        return path
