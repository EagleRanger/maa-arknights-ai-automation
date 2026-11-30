"""Public utility entry: one admitted Custom task, never combat or a daily run.

The private ABI transport is also used by the named ParadoxCopilot adapter;
that caller binds the live operator, stage, skill and job before submission.
"""
import ctypes
import json
import os
from pathlib import Path
import threading
import time

TASKS={'committee':'MiniGame@WartimePressCommittee@Begin'}

def _paradox_run_marker(out,chain,task,status,timeout):
    """Two small snapshots only. No GUI, screenshot or gameplay success implied."""
    if chain!='ParadoxCopilot' or not isinstance(task,int) or task<=0:return
    from ark_host.cooperation_v1 import atomic_json
    try:
        atomic_json(out/'native_task_state.json',dict(status=status,chain=chain,taskid=task,
            owner_pid=os.getpid(),transport='MaaCore.dll',updated_at=time.time(),timeout_seconds=timeout,
            game_effect_verified=False))
    except OSError:pass  # optional reporting must not cancel an active native task

def run(app,kind,output,*,timeout=180):
    if kind not in TASKS:raise ValueError('unsupported utility')
    return _submit(app,'Custom',dict(task_names=[TASKS[kind]]),kind,output,timeout=min(300,max(30,timeout)))


def _submit(app,chain,params,kind,output,*,timeout):
    """Shared transport; caller owns page identity and the interpretation of effects."""
    if chain=='Custom' and any(str(n).startswith(('GreenTicket@Store@','YellowTicket@Store@')) for n in params.get('task_names',())):
        raise ValueError('绿票、黄票自动支付未通过预算与到账实测；请使用规划或只读接口')
    if chain=='StrongholdProtocol' or (chain=='Custom' and any(str(n).startswith('StrongholdProtocol@') for n in params.get('task_names',()))):
        raise ValueError('刷角标须使用 MAA.exe 桌面版，不允许后台直接提交核心')
    if chain not in ('Custom','ParadoxCopilot','OperBox','OperProgress','Depot'):raise ValueError('unsupported native task')
    if chain in ('OperBox','Depot') and params!={}:raise ValueError('inventory scan takes no development parameters')
    if chain=='OperProgress':
        plans=params.get('plans')
        if (set(params)!={'plans'} or not isinstance(plans,list) or len(plans)!=1 or
                not isinstance(plans[0],dict) or set(plans[0])!={'name','role','elite'} or
                not plans[0]['name'] or plans[0]['role'] not in ('Warrior','Pioneer','Medic','Tank','Sniper','Caster','Support','Special')
                or type(plans[0]['elite']) is not int or plans[0]['elite'] not in (1,2)):
            raise ValueError('promotion must name one operator, role and promotion target')
    if app._maa_task_queue_running() is not False:raise ValueError('MAA queue owns device')
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    if (out/'callbacks.json').exists():raise ValueError('existing native run preserved')
    app._close_maacore_screenshot_bridge()
    app._stop_idle_maa_for_update()
    root=app._maa_install_root()
    events=[];done=threading.Event();complete=threading.Event();error=threading.Event()
    core=None;handle=None;cookie=None;timed_out=False
    try:
        cookie=os.add_dll_directory(root)
        core=ctypes.WinDLL(str(Path(root)/'MaaCore.dll'))
        callback_type=ctypes.WINFUNCTYPE(None,ctypes.c_int32,ctypes.c_char_p,ctypes.c_void_p)
        signatures={
            'AsstSetUserDir':([ctypes.c_char_p],ctypes.c_uint8),
            'AsstLoadResource':([ctypes.c_char_p],ctypes.c_uint8),
            'AsstCreateEx':([callback_type,ctypes.c_void_p],ctypes.c_void_p),
            'AsstDestroy':([ctypes.c_void_p],None),
            'AsstSetConnectionExtras':([ctypes.c_char_p,ctypes.c_char_p],None),
            'AsstConnect':([ctypes.c_void_p,ctypes.c_char_p,ctypes.c_char_p,ctypes.c_char_p],ctypes.c_uint8),
            'AsstAppendTask':([ctypes.c_void_p,ctypes.c_char_p,ctypes.c_char_p],ctypes.c_int32),
            'AsstStart':([ctypes.c_void_p],ctypes.c_uint8),
            'AsstStop':([ctypes.c_void_p],ctypes.c_uint8),
            'AsstRunning':([ctypes.c_void_p],ctypes.c_uint8)}
        for name,(args,result) in signatures.items():
            call=getattr(core,name);call.argtypes=args;call.restype=result
        def callback(msg,raw,_):
            try:detail=json.loads(raw.decode('utf-8')) if raw else {}
            except (ValueError,UnicodeError):detail={}
            events.append(dict(msg=int(msg),details=detail,at=time.time()))
            if msg==3:done.set()
            if detail.get('taskchain')==chain:
                if msg==10002:complete.set()
                if msg in (10000,10004):error.set()
        cb=callback_type(callback)
        user=out/'user';user.mkdir()
        if not core.AsstSetUserDir(os.fsencode(user)) or not core.AsstLoadResource(os.fsencode(root)):
            raise RuntimeError('native utility resources unavailable')
        handle=core.AsstCreateEx(cb,None)
        if not handle:raise RuntimeError('native utility controller unavailable')
        core.AsstSetConnectionExtras(b'MuMuEmulator12',app._maa_mumu_core_extras().encode('utf-8'))
        if not core.AsstConnect(handle,os.fsencode(app.ADB),app.DEVICE.encode('utf-8'),b'MuMuEmulator12'):
            raise RuntimeError('native utility connection failed')
        payload=json.dumps(params,ensure_ascii=False).encode('utf-8')
        task=core.AsstAppendTask(handle,chain.encode('ascii'),payload)
        if task<=0 or not core.AsstStart(handle):raise RuntimeError('native utility start failed')
        _paradox_run_marker(out,chain,task,'native_started',timeout)
        deadline=time.monotonic()+timeout
        while not done.is_set() and time.monotonic()<deadline and core.AsstRunning(handle):time.sleep(.2)
        timed_out=not done.is_set() and bool(core.AsstRunning(handle))
        return dict(status='native_completed_effect_pending' if done.is_set() and complete.is_set() and not error.is_set()
                    else 'native_unverified',taskid=task,kind=kind,timed_out=timed_out,
                    callbacks=str(out/'callbacks.json'),game_effect_verified=False)
    finally:
        if handle:
            if core.AsstRunning(handle):
                core.AsstStop(handle)
                deadline=time.monotonic()+15
                while core.AsstRunning(handle) and time.monotonic()<deadline:time.sleep(.1)
            if core.AsstRunning(handle):raise RuntimeError('native utility stop unverified; preserve controller')
            core.AsstDestroy(handle)
        (out/'callbacks.json').write_text(json.dumps(events,ensure_ascii=False,indent=2),encoding='utf-8')
        _paradox_run_marker(out,chain,locals().get('task'),'ended_check_callbacks_and_game',timeout)
        if cookie:cookie.close()
