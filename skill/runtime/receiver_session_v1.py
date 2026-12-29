"""A public single owner for named modules and AI recovery, never daily full.

The existing common host installs dependencies without the daily business
bootstrap, so unrelated event maps cannot block a reward-only request.
"""
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import nullcontext
from uuid import uuid4
import json
import os
import re
import time

from receiver_catalog_v1 import BY_ID, validate
from receiver_setup_v1 import local, read


def steps(rows, prior_keys=()):
    if not isinstance(rows, list) or not rows:
        raise ValueError('需要明确的任务清单；不默认执行整日日常')
    seen = set(prior_keys)
    for row in rows:
        key, task = row.get('key'), row.get('task')
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', key) or key in seen:
            raise ValueError('步骤 key 须唯一且不是路径')
        selected = validate(task, row.get('inputs', {}))
        if selected.route not in ('session',):
            raise ValueError('该任务应使用自身明确入口，不放入模块会话：' + task)
        if not set(row.get('requires', [])) <= seen:
            raise ValueError('依赖只能指向之前的明确步骤')
        seen.add(key)
    return rows


def selected_result(state):
    """Use only the current owner's requested keys and their real returned results."""
    from receiver_resume_v1 import collection_replacements
    from ark_modules.core import meets_dependency
    resolved=collection_replacements(state);rows=[];results=state.get('results') or {}
    for step in state.get('requested_steps') or []:
        r=results.get(step['key']) or {}
        same=r.get('task')==step['task']
        status=r.get('status') if same else 'unverified'
        passed=same and meets_dependency(r)
        if same and step['key'] in resolved:
            rows.append(dict(key=step['key'],task=step['task'],status='resolved_by_later_check',verified=True,verified_by=resolved[step['key']]))
        else:rows.append(dict(key=step['key'],task=step['task'],status=status,verified=passed))
    return dict(run_id=state['run_id'],steps=rows,business_complete=bool(rows) and all(r['verified'] for r in rows))


def custom_daily_report(state, out):
    """Same Windows renderer as full daily; only this session's selected results."""
    from ark_modules.core import ReceiptStore
    from ark_window_style import launch, presentation
    from visible_window_v1 import wait_visible
    vector=state['execution_vector'];lines=[]
    for row in vector['steps']:
        spec=BY_ID.get(row['task']);label=spec.summary if spec else row['task']
        verdict=('按已验记录跳过' if row['status']=='skipped' else '已完成') if row['verified'] else '未核实'
        lines.append(f'{label}　{verdict}')
    clean=state.get('cleanup_verified') is True and state.get('controller_released') is True
    lines.append('环境已关闭' if clean else '环境退出待核')
    title='明日方舟：自选日常'+('已完成' if vector['business_complete'] and clean else '有待核项')
    from skill_update_notice_v1 import private_state_path,decorate,queued
    skill=Path(__file__).resolve().parents[1]
    cache=private_state_path(skill,skill/'runtime')
    raw,notice=decorate(dict(title=title,message='\n'.join(lines),generated_at=state['finished_at']),skill,cache)
    payload=presentation(raw)
    payload.update(headline=title.split('：',1)[1],footer_status=lines[-1])
    path=Path(out)/'result_window.json';ReceiptStore(path).save(payload)
    process=launch('report',path)
    visible=bool(wait_visible(process,title))
    if visible and notice:
        try:queued(cache,notice)
        except OSError:pass
    return dict(visible=visible,payload=str(path))


def only_safe_deferrals(state):
    """Normal auto-finish may close partial business, never an unsettled effect."""
    from ark_modules.core import batch_disposition,meets_dependency
    if state.get('in_flight') or not state.get('environment_ready'):return False
    results=state.get('results',{});held=state.get('held_dependencies',{})
    return bool(results) and all(
        (meets_dependency(results[k]) or batch_disposition(results[k])=='continue_independent')
        if k in results else bool(held.get(k)) for k in (r['key'] for r in state['requested_steps']))


def prepare_inspection(app,state,session):
    """A home observation is a return point, not proof of restored difficulty."""
    from maa_mainline_index_v1 import inspection_home
    from ark_modules.core import batch_disposition
    step,=state['requested_steps']
    result=state['results'].get(step['key'])
    if state.get('in_flight') or result and batch_disposition(result)=='reconcile_effect':
        raise ValueError('原检查步骤仍在途或未决')
    if not inspection_home(app):raise ValueError('请先回到原账号首页，未领取或确认')
    if result and result.get('status')=='partial' and result.get('task')=='mainline.inspect':
        data=result.get('data',{})
        if data.get('battle_started') is not False:raise ValueError('原检查范围未确认')
        session.inspection_resume={k:data[k] for k in ('original','visited') if k in data}
        state.setdefault('inspection_attempts',[]).append(state['results'].pop(step['key']))
        state['execution_vector']=selected_result(state)


def serve(app, rows, out, data, *, deadline=None, clock=time.time, sleep=time.sleep):
    from ark_host.environment import EnvironmentOwner
    from ark_modules.core import ReceiptStore
    from ark_modules.orchestration import Context
    from receiver_operations_v1 import Session
    from operator_optional_inspection_v1 import frame
    out = Path(out)
    steps(rows)
    sink = ReceiptStore(out / 'receipt.json')
    if sink.load() is not None:
        raise ValueError('原运行结果保留；先读 status，不换目录盲目重放未知动作')
    now = datetime.now(timezone.utc)
    end = datetime.fromisoformat(deadline) if deadline else now + timedelta(hours=4)
    if end.tzinfo is None or end <= now:
        raise ValueError('截止时间须带时区且晚于当前时间')
    run_id = 'receiver-' + now.strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:8]
    context = Context(run_id, 'ARK-PUBLIC-MODULES-V1', 'receiver-v1', now.isoformat(), end.isoformat(), run_id)
    owner = EnvironmentOwner(app, owner=run_id, clock=clock, deadline=end.timestamp())
    state = dict(schema_version=1, run_id=run_id, status='preparing', context=asdict(context),
        goal=data.get('current_goal'),
        controller_pid=os.getpid(), account_key=data['account_key'], client=app.PKG,
        requested_steps=list(rows),in_flight=None,frames=[],current_frame_seq=None,actions=[],results={},daily_invoked=False,
        cleanup_verified=False, finished_at=None)
    sink.save(state)
    daily_ui=(data.get('current_goal') or {}).get('id')=='daily'
    inspecting=len(rows)==1 and rows[0]['task']=='mainline.inspect'
    auto_finish=daily_ui and data.get('auto_finish_custom_daily') is True
    old_log=getattr(app,'LOG_FILE',None)
    commands = out / 'commands'
    commands.mkdir(exist_ok=True)
    events = []
    session = Session(app, out / 'modules', owns_control=owner.owns, events=events)

    def capture(tag, observed=None):
        row = dict(observed) if observed is not None else frame(app, out / 'frames', str(len(state['frames']) + 1) + '-' + tag)
        row.update(seq=len(state['frames']) + 1, path=row['screenshot'])
        state['frames'].append(row)
        state['current_frame_seq']=row['seq']
        sink.save(state)
        if os.environ.get('ARK_CONSOLE_DETAIL')=='full':
            print('ARK_FRAME '+json.dumps({'seq':row['seq'],'screenshot':row['path']},ensure_ascii=False),flush=True)
        return row

    def perform(selected, *, finishing=False):
        from receiver_resume_v1 import supervision
        steps(selected, state['results'])
        keys={r['key']:r for r in state['requested_steps']}
        for row in selected:
            if row['key'] in keys and keys[row['key']]!=row:raise ValueError('已有步骤不可换成另一目标')
            if row['key'] not in keys:state['requested_steps'].append(row)
        sink.save(state)
        from ark_modules.core import Result,batch_disposition,meets_dependency
        prior = {k:Result(v['status'],v['detail'],tuple(v.get('evidence',())),v.get('data') or {})
                 for k,v in state['results'].items()}
        for row in selected:
            key, task, inputs = row['key'], row['task'], row.get('inputs', {})
            if key in state['results']:
                raise ValueError('该步骤已有结果，请核原效果后只提交新步骤：' + key)
            missing=[dep for dep in row.get('requires',[]) if not meets_dependency(state['results'].get(dep))]
            if missing:
                state.setdefault('held_dependencies',{})[key]=missing
                continue
            state.get('held_dependencies',{}).pop(key,None)
            if clock() >= owner.deadline or not owner.owns() or app._maa_task_queue_running() is not False:
                raise ValueError('控制权/截止/队列不允许开始下一模块')
            from ark import check_task
            try:
                from maa_connection_v1 import before_operation
                before_operation(app,task,inputs)
                if inputs.get('event') and inputs['event'] not in session.events:
                    tip=app.save_maa_daily_stage_tip()
                    event=app.discover_event(inputs['event'],tip.get('active_side_stories'),app.MAA_ROOT)
                    if (not event or event.get('_discovery_status')!='ready_for_visual_navigation'
                            or event.get('name')!=inputs['event'] or not event.get('stages')):
                        raise ValueError((event or {}).get('_discovery_reason') or '当前活动未核实')
                    session.events[event['name']]=event
                    # Raw operations and player goals must see the same event
                    # when the old farm worker rechecks get_active_event().
                    app.ACTIVE_EVENTS.insert(0,event)
                check_task(task, inputs, data)
            except (OSError,ValueError,KeyError) as exc:
                result=Result('blocked',str(exc),data={'before_action':True,'next':'continue_independent'})
                prior[key]=result;state['results'][key]=dict(asdict(result),task=task)
                state['execution_vector']=selected_result(state);sink.save(state);continue
            scope = nullcontext()
            if task.startswith('base.') or task == 'goal.base':
                from receiver_setup_v1 import base_scope
                use_trade=task in ('goal.base','base.prepare','base.infrast') and inputs.get('trade_first',data.get('trade_first')) is True
                scope = base_scope(app,trade_first=True) if use_trade else base_scope(app)
            with scope:
                if task=='daily.collect':
                    # Every finish call has its own receipt, but repeated finishes after the
                    # same business steps share the expensive substeps. The badge is always fresh.
                    from hashlib import sha256
                    business=[k for k,v in state['results'].items() if v['task'] not in ('daily.collect','observe','navigation.home')]
                    session.collection_epoch='epoch-'+sha256(json.dumps(business).encode()).hexdigest()[:24]
                state.update(in_flight=key,current_frame_seq=None,status='running_module')
                state.pop('error',None);sink.save(state)
                result = session.execute(task, inputs, context, prior)
            if (task=='activity.finite_store' and result.status=='blocked'
                    and result.data.get('store_unsubmitted') is True):
                # No UI submission: leave the original key pending. A later
                # explicit resume will re-check the live page, wallet and lock.
                state.update(in_flight=None,status='awaiting_ai',
                             store_navigation=dict(key=key,detail=result.detail,plan=result.data['plan']))
                state['execution_vector']=selected_result(state)
                capture('store_navigation')
                state['store_navigation']['seq']=state['current_frame_seq']
                sink.save(state)
                print('ARK_NEEDS_AI '+json.dumps(state['store_navigation'],ensure_ascii=False),flush=True)
                return
            if task=='activity.finite_store':state.pop('store_navigation',None)
            prior[key] = result
            state['results'][key] = dict(asdict(result), task=task)
            if task in ('observe','tutorial.ai') and result.status=='succeeded' and result.data.get('screenshot'):
                capture('observed',result.data)
            state['in_flight']=None
            state['execution_vector']=selected_result(state)
            sink.save(state)
            if batch_disposition(result)=='reconcile_effect':
                raise ValueError('本模块效果未知，请AI先对账，不继续依赖动作')
            if batch_disposition(result)=='recover_current_page':
                raise ValueError('安全返回页未核实：先接回原现场并 prepare，不盲进下一项')
        state['status'] = 'finishing_daily' if finishing and state['execution_vector']['business_complete'] else 'awaiting_ai'
        state.pop('error', None)
        # Keep a current hand-off frame for manual quote helpers, not for every verified module.
        quote_page=selected[-1]['task'] in ('goal.module','goal.red_catalyst','vouchers.inspect','operator.module.inspect')
        needs_review=any((r:=state['results'].get(item['key'],{})).get('status') in ('partial','failed') and
                         not (r.get('data') or {}).get('before_action') for item in selected)
        if (quote_page or (needs_review and not only_safe_deferrals(state))) and state['current_frame_seq'] is None:
            capture('returned')
        sink.save(state)
        print('ARK_MODULE_RETURN ' + json.dumps(supervision(state,alive=True),ensure_ascii=False,separators=(',',':')),flush=True)

    def close_only():
        if not owner.owns() or app._maa_task_queue_running() is not False:raise ValueError('队列未空，不关闭')
        app.cleanup_after_task(check_badges=False)
        remaining=app._running_process_images(('MAA.exe','MuMuNxMain.exe','MuMuNxDevice.exe','MuMuVMMHeadless.exe'))
        state.update(status='cleanup_partial' if remaining else 'closed',cleanup_verified=not remaining,remaining=remaining)

    def finish(action,key=None):
        if state.get('store_navigation') and action!='end':
            raise ValueError('商店导航待核；原会话核实页面后 resume，不重跑日常')
        if not owner.owns() or app._maa_task_queue_running() is not False:
            raise ValueError('控制权或 MAA 队列变化，保留现场')
        plan=state['requested_steps']
        if len(plan)==1 and plan[0]['task']=='mainline.inspect':
            # Never start Recruit/Award/Infrast to close a navigation test.
            key=plan[0]['key']
            result=state['results'].get(key) or {}
            checked=result.get('data') or {}
            if (action=='end' and not result and not state.get('inspection_attempts')
                    and not state.get('in_flight') and not state.get('environment_ready')):
                return close_only()  # explicit exit before navigation, zero new tasks
            if not (result.get('task')=='mainline.inspect' and not state.get('in_flight') and (
                    checked.get('home_verified') is True and checked.get('restored') is True
                    or checked.get('before_action') is True and not state.get('inspection_attempts'))):
                raise ValueError('主线导航需要先核当前页并恢复，不运行补领')
            return close_only()
        for entry in state['results'].values():
            if entry.get('task')!='activity.finite_store' or not (entry.get('data') or {}).get('store_review_required'):
                continue
            from event_store_review_v1 import store_feedback
            effect=store_feedback(Path(app.OUTPUT_DIR),run_id) or {}
            if effect.get('status')!='purchase_verified':
                raise ValueError('该次商店提交仍须按同一计划核价对账；不能重复购买或收口')
            entry.update(status='succeeded',detail=effect['summary'],evidence=[effect['evidence']])
            entry['data'].update(store_review_required=False,reviewed=effect)
            state['execution_vector']=selected_result(state)
            sink.save(state)
        if action=='finish_goal':
            key='finish_collect_'+uuid4().hex[:8]
            shop_only=(len(state['requested_steps'])==1 and
                       state['requested_steps'][0]['task']=='activity.finite_store' and
                       state['requested_steps'][0].get('inputs',{}).get('closed_source'))
            if shop_only:
                # Prior checked, closed collection receipt. The only new
                # operation was the shop. No job creation, recruit or combat.
                from receiver_store_followup_v1 import close_shop_only
                row=close_shop_only(session,state,context)
                if row is None:raise ValueError('原会话核实支付并回首页再 finish；不重开领取队列')
                state['requested_steps'].append(dict(key=key,task='daily.collect'))
                state['results'][key]=row
                state['execution_vector']=selected_result(state)
                sink.save(state)
            else:perform([dict(key=key,task='daily.collect')],finishing=True)
        row=state['results'].get(key,{})
        if row.get('task')!='daily.collect' or row.get('status')!='succeeded':
            raise ValueError('新增待办未核验，保留游戏；修复后再次finish，不重跑日常')
        after=False
        for name,result in state['results'].items():
            if name==key:after=True
            elif after and result.get('task') not in ('observe','navigation.home'):
                raise ValueError('补领之后又执行了新任务，请重新daily.collect，不重用旧收尾结果')
        close_only()

    try:
        owner.acquire()
        if daily_ui:
            app.LOG_FILE=str(out/'runtime.log')
            try:state['log_window_visible']=bool(app.start_log_viewer(log_file=app.LOG_FILE,status_text='自选日常'))
            except (OSError,RuntimeError,ValueError) as exc:
                state.update(log_window_visible=False,log_window_error=str(exc))
        pointer = ReceiptStore(Path(app.BASE) / 'runtime_state/public_receiver_owner.json')
        pointer.save(dict(run_id=run_id, controller_pid=os.getpid(), output=str(out),
            account_key=data['account_key'], game_package=data['game_package'],
            source_manifest_sha256=data.get('_source_manifest_sha256')))
        app._initialize_current_run_evidence_boundary()
        app._DAILY_EXISTING_SANITY_ONLY = True
        from maa_update_brief_v1 import observe,compact
        observe(app,tasks=[row.get('task','') for row in rows])
        updates=compact(getattr(app,'_RUN_SUMMARY',{}).get('maa_update_brief'))
        if updates:state['maa_update']=updates
        try:
            from startup_transition_v1 import navigation_start
            with navigation_start(app) if inspecting else nullcontext():
                if not owner.start():
                    raise RuntimeError('环境未就绪，保留现场交AI')
            if app._ensure_execution_plan('full') is None:
                raise RuntimeError('本机任务/资源计划未通过')
            state['environment_ready']=True
            session.start_frame=capture('start')  # Same-owner home identity for one authorized transaction.
            perform(rows,finishing=auto_finish)
            if (len(rows)==1 and rows[0]['task']=='mainline.inspect'
                    and state['execution_vector']['business_complete']):
                finish('finish_goal')
            elif auto_finish and (state['execution_vector']['business_complete'] or only_safe_deferrals(state)):
                finish('finish_goal')
        except Exception as exc:
            state.update(status='awaiting_ai', error=str(exc))
            try:
                capture('needs_ai')
            except Exception as frame_error:
                state['capture_error'] = str(frame_error)
            sink.save(state)
            print('ARK_NEEDS_AI ' + json.dumps(dict(run_id=run_id, error=str(exc), receipt=str(sink.path)), ensure_ascii=False), flush=True)
        while state['status'] not in ('closed','cleanup_partial') and clock() < owner.deadline:
            pending = [p for p in sorted(commands.glob('*.json'))
                       if not p.name.endswith(('.ack.json', '.result.json')) and not p.with_suffix('.ack.json').exists()]
            if not pending:
                sleep(.25)
                continue
            path = pending[0]
            ack = ReceiptStore(path.with_suffix('.ack.json'))
            ack.save(dict(status='dispatched'))
            try:
                command = read(path)
                action = command.get('action')
                if command.get('run_id', run_id) != run_id:
                    raise ValueError('命令不属于本次会话')
                if app._maa_task_queue_running() is not False:
                    raise ValueError('MAA仍在操作，不抢控制')
                if inspecting and action in ('goal','run','tap','swipe'):
                    raise ValueError('纯导航会话不追加业务或任意坐标，核原页面后 prepare 接续')
                from ark_modules.core import batch_disposition
                from receiver_resume_v1 import mismatched_steps
                if action in ('goal','run','resume_remaining','finish','finish_goal','end') and mismatched_steps(state):
                    raise ValueError('步骤和任务回执不一致，核原结果，不续派')
                if action in ('goal','run','resume_remaining','finish','finish_goal','end') and any(
                        batch_disposition(v)=='reconcile_effect' for v in state['results'].values()):
                    raise ValueError('已提交效果未核实；先对账，不新增派发或收尾')
                if action in ('goal','run','resume_remaining','finish','finish_goal','end') and any(
                        batch_disposition(v)=='recover_current_page' and k not in state.get('navigation_recovered',[])
                        for k,v in state['results'].items()):
                    raise ValueError('当前先接回首页并 prepare；原待核项不会计为完成')
                if action in ('finish_goal', 'finish', 'end'):
                    finish(action,command.get('collection_key'))
                    if command.get('source_daily_run_id') and action!='end':
                        state['source_daily_run_id']=command['source_daily_run_id']
                    ack.save(dict(status='returned', result=state['status']))
                    break
                if action == 'resume_remaining':
                    from receiver_resume_v1 import decision
                    advice=decision(state)
                    if not owner.ready or advice['next']!='continue_remaining':
                        raise ValueError('当前回执不允许续跑：'+advice['next'])
                    while advice['next']=='continue_remaining':
                        perform(advice['steps'])
                        if state.get('store_navigation'):break
                        advice=decision(state)
                elif action == 'goal':
                    if state.get('in_flight') or any(v.get('status') in ('unknown','interrupted') for v in state['results'].values()):
                        raise ValueError('原步骤效果未知，先核对原回执，不另提交目标')
                    from receiver_goals_v1 import compile_goal, goal_steps
                    goal_inputs = command.get('inputs', {})
                    task, params = compile_goal(command['goal'], goal_inputs)
                    if BY_ID[task].route != 'session':
                        raise ValueError('该目标使用独立已有宿主；先结束本会话，再用run，不抢控制')
                    if not owner.ready:
                        raise ValueError('当前环境尚未恢复，先由AI处理页面后prepare')
                    state['goal'] = dict(id=command['goal'], requested=goal_inputs)
                    state.setdefault('goals', []).append(state['goal'])
                    perform(goal_steps(task, params, prefix='goal_' + uuid4().hex[:12]))
                elif action == 'run':
                    if not owner.ready:
                        raise ValueError('先完成环境恢复并发送 prepare；不重新启动另一控制器')
                    perform(command['steps'])
                elif action == 'prepare':
                    state['current_frame_seq']=None
                    sink.save(state)
                    if not app._runtime_dependencies_ready():
                        raise ValueError('运行环境未核实')
                    if inspecting:
                        prepare_inspection(app,state,session)
                    elif app.goto_main_menu() is not True:
                        raise ValueError('当前环境/首页仍未核验')
                    owner.ready = True
                    state['environment_ready']=True
                    state['navigation_recovered']=[k for k,v in state['results'].items() if batch_disposition(v)=='recover_current_page']
                    state.pop('error',None)
                    capture('prepared')
                elif action in ('observe', 'tap', 'back', 'swipe', 'home', 'wait'):
                    if action in ('tap', 'swipe'):
                        current = state['current_frame_seq']
                        if type(command.get('seq')) is not int or current is None or command['seq'] != current:
                            raise ValueError('截图已变化，重新看新图后操作，不用旧截图序号')
                    state['current_frame_seq']=None
                    sink.save(state)
                    if action == 'tap':
                        point = command['point']
                        if len(point) != 2 or any(type(n) is not int for n in point) or not (0 <= point[0] < 1920 and 0 <= point[1] < 1080):
                            raise ValueError('点击坐标必须在1920x1080原图内')
                        app.tap(*point)
                    elif action == 'back':
                        app.back()
                    elif action == 'swipe':
                        a, b = command['start'], command['end']
                        if any(len(p) != 2 or any(type(n) is not int for n in p) or not (0 <= p[0] < 1920 and 0 <= p[1] < 1080) for p in (a, b)):
                            raise ValueError('拖动坐标必须在原图内')
                        app.swipe(*a, *b, 700)
                    elif action == 'home':
                        if inspecting:
                            from maa_mainline_index_v1 import inspection_home
                            if not inspection_home(app):raise ValueError('首页未核实，不调用通用领奖回程')
                        else:app.goto_main_menu()
                    app.wait(min(10, max(.5, float(command.get('wait', 1)))))
                    capture(action)
                else:
                    raise ValueError('未知会话动作，不回退到整日日常')
                state['actions'].append(dict(command=command, status='returned'))
                ack.save(dict(status='returned', latest_seq=state['current_frame_seq']))
            except Exception as exc:
                state.update(status='awaiting_ai', error=str(exc))
                ack.save(dict(status='needs_ai', error=str(exc)))
            sink.save(state)
        if state['status'] not in ('closed', 'cleanup_partial'):
            state['status'] = 'deadline_reached_environment_preserved'
    finally:
        state['controller_released'] = owner.release()
        if inspecting:
            report=getattr(app,'_RUN_SUMMARY',{})
            for name in ('manager_lifecycle','startup_frame_reuse','frame_timing'):
                if report.get(name):state[name]=report[name]
        state['finished_at'] = datetime.now(timezone.utc).isoformat()
        state['execution_vector']=selected_result(state)
        state['business_complete']=state['execution_vector']['business_complete']
        sink.save(state)
        parent=state.get('source_daily_run_id')
        if parent and state['business_complete'] and state['controller_released'] and state['cleanup_verified']:
            from daily_farm_closeout_v1 import link_completed
            try:
                joined=link_completed(app.BASE,parent,out)
                print('ARK_FARM_LINK '+json.dumps(joined,ensure_ascii=False))
            except (ValueError,KeyError,TypeError,AttributeError,OSError,IndexError):
                print('ARK_FARM_LINK unverified: check original receipts; do not repeat')
        sources={row['inputs']['source_run_id'] for row in state['requested_steps']
                 if row['task']=='activity.finite_store'}
        if not daily_ui and len(sources)==1 and state['cleanup_verified'] and state['controller_released']:
            from executor_turn_end_v1 import arm
            state['result_observer_armed']=arm(Path(app.BASE).resolve(),sources.pop(),continuation=sink.path)
            sink.save(state)
        pointer_path = Path(app.BASE) / 'runtime_state/public_receiver_owner.json'
        if state['controller_released'] and pointer_path.exists() and read(pointer_path).get('run_id') == run_id:
            pointer_path.unlink()
        if daily_ui:
            if old_log is not None:app.LOG_FILE=old_log
            if state['status'] in ('closed','cleanup_partial'):
                try:state['result_window']=custom_daily_report(state,out)
                except (OSError,ValueError,RuntimeError) as exc:state['result_window']={'visible':False,'error':str(exc)}
                sink.save(state)
    return 0 if state.get('cleanup_verified') and state.get('business_complete') else 2


def submit(out, command):
    """Serialize producer checks and publish a complete command atomically."""
    out = Path(out)
    if not (out/'receipt.json').is_file():raise ValueError('原会话回执缺失')
    from task_axis_v1 import exclusive
    with exclusive(out/'.submit.lock'):
        return _submit_locked(out,command)


def _submit_locked(out,command):
    from ark_host.cooperation_v1 import atomic_json
    state = read(out / 'receipt.json')
    if command.get('run_id',state['run_id'])!=state['run_id']:
        raise ValueError('指令不属于本次会话')
    command = dict(command, run_id=state['run_id'])
    directory = out / 'commands'
    request_id=command.get('request_id')
    if request_id is not None:
        if type(request_id) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{1,96}',request_id):
            raise ValueError('request_id须为本次原指令的安全唯一标识')
        comparable=dict(command)
        for existing_path in directory.glob('*.json'):
            if existing_path.name.endswith(('.ack.json','.result.json')):
                continue
            existing=read(existing_path)
            if existing.get('request_id')!=request_id:
                continue
            if existing!=comparable:
                raise ValueError('同一request_id内容冲突；先核原命令，不重投')
            ack_path=existing_path.with_suffix('.ack.json')
            ack=read(ack_path) if ack_path.exists() else None
            if ack is not None and (not isinstance(ack,dict)
                    or ack.get('run_id',state['run_id'])!=state['run_id']
                    or ack.get('request_id',request_id)!=request_id):
                # The command still exists. A foreign ack cannot make it
                # complete, nor is it permission to submit a second command.
                return dict(status='deduplicated_not_completed',command=str(existing_path),
                            run_id=state['run_id'],ack=None,ack_conflict=True)
            return dict(status='deduplicated_not_completed',command=str(existing_path),
                        run_id=state['run_id'],ack=ack)
    if state.get('finished_at') or state.get('status') in ('closed', 'cleanup_partial'):
        raise ValueError('该会话已结束，不能向旧控制器提交')
    from tools.ark_cooperation_control import process_alive
    if process_alive(state.get('controller_pid')) is not True:
        raise ValueError('原控制器不在；先核已有业务效果，不盲目重跑')
    if command.get('action') == 'run':
        steps(command['steps'], state.get('results', {}))
    if command.get('action') == 'goal':
        from receiver_goals_v1 import compile_goal
        task, params = compile_goal(command['goal'], command.get('inputs', {}))
        validate(task, params)
        if BY_ID[task].route != 'session':
            raise ValueError('该目标需要独立宿主；先正常结束原会话再run')
    if command.get('action') in ('tap','swipe'):
        seq=command.get('seq')
        if type(seq) is not int or ('current_frame_seq' in state and seq!=state['current_frame_seq']):
            raise ValueError('点按/拖动须绑定当前有效截图 seq；没有有效帧先 observe')
    directory.mkdir(exist_ok=True)
    for ack in directory.glob('*.ack.json'):
        if read(ack).get('status') == 'dispatched':
            raise ValueError('前一动作尚未返回，先检查结果')
    name = directory / (str(time.time_ns()) + '-' + uuid4().hex[:8] + '.json')
    atomic_json(name,command)
    return dict(status='submitted_not_completed', command=str(name), run_id=state['run_id'])
