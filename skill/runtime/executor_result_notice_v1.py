"""One final result window per daily run, released explicitly by its executor."""
from pathlib import Path
from datetime import datetime
import json,re
from unittest.mock import patch
from ark_host.cooperation_v1 import atomic_json,read_message

def folder(root,run):
    if not isinstance(run,str) or not re.fullmatch(r'daily-[\w-]+',run):raise ValueError('缺少准确的原日常编号')
    return Path(root)/'outputs/daily_cooperation'/run/'result_window'

def stage(root,run,report,rendered):
    usage=(report.get('run_summary') or {}).get('base_333_drone_usage') or {}
    if usage.get('planned_target') or usage.get('confirmed_room'):
        from daily_base_trade_first_v1 import station
        title,body,state=rendered
        rendered=(title,body.replace('制造站无人机：',station(usage)+'无人机：'),state)
    path=folder(root,run)
    if not (path/'claimed.json').exists():
        atomic_json(path/'pending.json',dict(run_id=run,rendered=list(rendered),report=report))
        if (path/'turn.json').is_file():
            from executor_turn_end_v1 import arm
            arm(Path(root).resolve(),run,existing=True)
    return path

def owner_active():
    import sys,ctypes
    if sys.platform!='win32':return False
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenMutexW.argtypes=[ctypes.c_uint32,ctypes.c_int,ctypes.c_wchar_p]
    kernel.OpenMutexW.restype=ctypes.c_void_p
    handle=kernel.OpenMutexW(0x100000,False,r'Local\ArknightsAutoCodex')
    if handle:
        kernel.CloseHandle(ctypes.c_void_p(handle));return True
    return ctypes.get_last_error()!=2  # missing is idle; access denied/unknown is not

def instruction(root,run):
    path=folder(root,run)
    if (path/'pending.json').is_file() and not (path/'claimed.json').exists():
        return True

def confirm(root,run,show,*,busy=owner_active,settled_all=False):
    """Called by the execution chat after its final reconciliation, never by a host exit."""
    path=folder(root,run);pending=read_message(path/'pending.json')
    if (path/'claimed.json').exists():return 'already_claimed'
    if not pending or pending.get('run_id')!=run:raise ValueError('没有本次待显示结果；不借用其他日报')
    if busy():raise ValueError('控制器仍在工作，不弹结果')
    manifest=read_message(Path(root)/'outputs/run_manifests'/(run+'.json'))
    if (manifest.get('run_id')!=run or not manifest.get('finished_at') or manifest.get('cleanup_verified') is not True
            or manifest.get('status')=='running'):raise ValueError('原日常或清理尚未结束')
    from event_store_review_v1 import store_feedback
    store=store_feedback(Path(root)/'outputs',run)
    if store and store.get('event'):raise ValueError('商店待执行或待对账，不弹结果')
    title,msg,state=pending['rendered'];report=dict(pending['report'])
    if store and store.get('status')=='purchase_verified':
        msg='\n'.join(l for l in msg.splitlines() if not l.startswith('活动商店（本次报告时）'))
        msg+='\n'+store['summary']
        if settled_all and report.get('workflow_completed') is not True:
            fresh='明日方舟：今日日常已完成'
            msg=msg.replace(title,fresh).replace('待处理：还有任务未完成，详情见同日完整报告','待处理：无已知未完成项')
            title,state=fresh,'verified'
            report.update(workflow_completed=True,all_tasks_completed=True,domain_issues=[],overall_status='completed')
    # Atomic claim before a visible side effect. A lost response cannot launch a second window.
    try:
        with (path/'claimed.json').open('x',encoding='utf8') as f:json.dump(dict(run_id=run,at=datetime.now().isoformat()),f)
    except FileExistsError:return 'already_claimed'
    observed=show(report,(title,msg,state))
    if observed is True:return 'visible'
    if observed is False:return 'visibility_unverified_no_retry'
    return 'notification_requested'

def show(report,rendered):
    from ark_window_style import presentation, launch
    from visible_window_v1 import wait_visible
    from uuid import uuid4
    title,message,_=rendered
    root=Path(__file__).resolve().parent
    path=root/'outputs/result_windows'/(uuid4().hex+'.json')
    atomic_json(path,presentation(dict(title=title,message=message,generated_at=datetime.now().isoformat())))
    return bool(wait_visible(launch('report',path),title))

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='只读查看待展示状态；结果窗由原执行轮次完成事件自动触发')
    parser.add_argument('--status',required=True,metavar='原日常run_id')
    d=folder(Path(__file__).resolve().parent,parser.parse_args().status)
    print(read_message(d/'turn_end_result.json') or {'pending':(d/'pending.json').is_file()})
