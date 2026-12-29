"""Keep the daily owner alive at an unresolved startup overlay until AI replies."""
from contextlib import contextmanager
from datetime import datetime
import json,os,sys,time,uuid
from pathlib import Path
from unittest.mock import patch
from ark_host.cooperation_v1 import atomic_json,read_message
from event_attention_identity_v1 import current_run_id
from event_page_guard_v1 import publish_page_attention
from daily_login_visual_v1 import StartupUnverified


def wait_for_ai(app,run_id,reason,verify,*,sleep=time.sleep,emit=print):
    output=Path(app.OUTPUT_DIR)/'daily_cooperation'/run_id
    output.mkdir(parents=True,exist_ok=True)
    atomic_json(output/'run.json',dict(run_id=run_id,parent_manifest=str(
        Path(app.BASE)/'outputs/run_manifests'/(run_id+'.json'))))
    # Use the same filesystem clock as the subsequent Windows screenshot.
    probe_started=(output/'run.json').stat().st_mtime_ns
    observation=verify()
    # A navigation transition can finish between the caller's last probe
    # and this same-owner verification. No decision or new input is needed.
    cause=reason.partition('::')[0]
    if (cause in {'startup_home_unverified','navigation_ocr_unverified_preserve_scene',
                  'training_return_home_unverified_preserve_scene','activity_return_unverified_preserve_scene'}
            and observation.get('ok') is True and observation.get('read_only') is True
            and observation.get('state')=='main_menu' and observation.get('evidence')
            and not observation.get('verified_by') and app._maa_task_queue_running() is False):
        try:
            latest=Path(observation['evidence'][-1])
            stamp=latest.stat()
            # The verifier must have acquired this evidence now. Never accept
            # a retained screenshot from the previous page or account.
            fresh=latest.is_file() and stamp.st_size>0 and probe_started<=stamp.st_mtime_ns<=time.time_ns()+16_000_000
        except (IndexError,KeyError,OSError,TypeError,ValueError):
            fresh=False
        if fresh:
            note=app._RUN_SUMMARY.setdefault('local_navigation_recovery',{})
            note.update(count=note.get('count',0)+1,reason=cause,evidence=str(latest))
            return 'main_menu'
    phase={'maa_offline_stop_preserve_scene':'maa_disconnect','training_return_home_unverified_preserve_scene':'operator_training_return',
           'special_reward_limit':'special_reward_limit',
           'navigation_ocr_unverified_preserve_scene':'navigation',
           'activity_return_unverified_preserve_scene':'activity_return'}.get(reason.partition('::')[0],'startup')
    path=Path(publish_page_attention(app.OUTPUT_DIR,run_id,phase,reason,[observation]))
    event=read_message(path)
    event.update(run_id=run_id,status='waiting_for_ai',controller_kept_alive=True,
        controller_pid=os.getpid(),response_path=str(output/'ai_response.json'),
        allowed_responses=['recheck','stop'],automatic_cleanup=False)
    from maa_update_brief_v1 import ai_context
    update=ai_context(app,reason)
    if update:event['maa_update']=update
    atomic_json(path,event)
    state=dict(run_id=run_id,status='waiting_for_ai',controller_pid=os.getpid(),cooperation=dict(
        status='waiting_for_ai',event_id=event['event_id'],event_path=str(path),
        phase=phase,failure=dict(reason=reason,observation=observation),
        cleanup_requested=False,deadline_guard_active=False))
    if update:state['cooperation']['maa_update']=update
    if cause=='maa_queue_start_failed_preserve_scene':
        state['cooperation']['next_check']='核对本轮 MAA 窗口、更新状态和队列是否已启动。未启动才原地 recheck；不操作游戏或另投。'
    def save():
        state['updated_at']=datetime.now().astimezone().isoformat()
        atomic_json(output/'checkpoint.json',state)
        app._RUN_SUMMARY[phase+'_ai_cooperation']=dict(state,output=str(output))
    save()
    if callable(getattr(app, 'log', None)):
        dest='进入指定商店' if reason.partition('::')[0]=='store_navigation_after_zoom' else '恢复首页'
        if phase=='maa_disconnect':dest='先核原队列停止，后台接回同账号首页；不补点战斗或打断项，检查后'
        if cause=='maa_queue_start_failed_preserve_scene':
            dest='核实本轮 MAA 窗口已就绪且原队列未启动，不操作游戏'
        if phase=='special_reward_limit':
            dest='不要确认经验溢出；取消后回原特勤任务页，保留待领，核对原干员上限'
        app.log(f"当前 AI 请核实页面：{reason}。查本次 checkpoint，{dest}后 recheck，不要另开日常。", "WARN")
    emit('ARK_NEEDS_ATTENTION '+json.dumps(dict(run_id=run_id,event_id=event['event_id'],
        event_path=str(path),checkpoint=str(output/'checkpoint.json'),controller_pid=os.getpid(),
        response_path=str(output/'ai_response.json'),keep_game_open=True,next_action='review_current_scene',
        handling='current_chat',external_dispatch=False),ensure_ascii=False),flush=True)
    from ark_host.cooperation_v1 import new_stop
    used=set()
    stop_pending=False
    heartbeat=time.monotonic()
    while True:
        reply=read_message(output/'ai_response.json')
        key=reply.get('response_id')
        valid=(reply.get('run_id')==run_id and reply.get('event_id')==event['event_id']
                and isinstance(key,str) and key and key not in used
                and reply.get('action') in ('recheck','stop'))
        if valid and reply['action']=='stop':
            stop_pending=True
        if (stop_pending or valid) and app._maa_task_queue_running() is False:
            if stop_pending:
                state.update(status='explicit_stop')
                state['cooperation'].update(status='explicit_stop',cleanup_requested=True)
                save()
                raise StartupUnverified('startup_ai_explicit_stop')
            used.add(key)
            fresh=verify()
            if new_stop(output,run_id,event['event_id'],used):
                stop_pending=True
                continue
            state['cooperation']['recheck']=fresh
            if (fresh.get('ok') is True and fresh.get('read_only') is True and fresh.get('evidence')
                    and app._maa_task_queue_running() is False):
                state.update(status='resumed')
                state['cooperation']['status']='rechecked_resume_same_step'
                save()
                event.update(status='resolved_by_ai_recheck',needs_attention=False,
                             resolved_at=state['updated_at'])
                atomic_json(path,event)
                return fresh['state']
            save()
            heartbeat=time.monotonic()
        if time.monotonic()-heartbeat>=30:
            save()
            heartbeat=time.monotonic()
        sleep(2)


@contextmanager
def boundary(app):
    import run_daily as base
    old=base.main;captured={}
    def main(*args,**kw):
        captured['argv']=list(sys.argv)
        return old(*args,**kw)
    def hold(reason,verify):
        run=current_run_id(app.BASE,captured.get('argv',[]))
        if not run:raise RuntimeError('current daily manifest identity missing for AI handoff')
        return wait_for_ai(app,run,reason,verify)
    with patch.object(base,'main',main),patch.object(app,'_startup_ai_wait',hold,create=True):yield
