"""Thin bindings to shipped business functions. No second game algorithm."""
from pathlib import Path
from dataclasses import asdict
import importlib
import json

from ark_modules.core import Result
from ark_modules.operations import BY_NAME as BUSINESS, Operation
from ark_modules.progress_operations_v1 import BY_NAME as PROGRESS
from ark_modules.runtime_session import RuntimeSession
from receiver_catalog_v1 import CHAINS, validate


def structured(session, task, row, *, good=()):
    """Preserve raw evidence/status; a callback alone never becomes completion."""
    if not isinstance(row, dict):
        row = dict(return_value=row)
    status = row.get('status', 'effect_requires_review')
    evidence = []
    for frame in row.get('pages', []):
        if isinstance(frame, dict) and frame.get('screenshot'):
            evidence.append(frame['screenshot'])
    evidence.append(str(session.app.shot('receiver_' + task.replace('.', '_'))))
    return Result('succeeded' if status in good else 'partial', status, tuple(evidence), row)


def chain(session, inputs, context, previous, task):
    from ark_modules.daily_tasks import PreparedDailyQueue
    from ark_modules.domains.base import base_config_current
    name = CHAINS[task]
    app = session.app
    port = PreparedDailyQueue(app, session.output / task,
        base_plan_ready=lambda: base_config_current(app._RUN_SUMMARY.get('base_333') or {}),
        base_effect_verified=lambda: ((app._RUN_SUMMARY.get('base_333') or {}).get(
            'execution_receipt') or {}).get('status') == 'applied_verified', clock=session.now)
    blocked = port.preflight((name,))
    if blocked:
        return blocked
    if app.goto_main_menu() is not True:
        return Result('partial', '当前单项尚未到首页，保留现场')
    row = port.execute_daily_chains((name,)).get(name) or {}
    ok = row.get('verified') is True and bool(row.get('evidence'))
    return Result('succeeded' if ok else 'partial', name + ('已核验' if ok else '待核验'),
                  (row['evidence'],) if row.get('evidence') else (), row)


def extra(session, inputs, context, previous, task):
    app, out = session.app, session.output / (str(session.sequence) + '-' + task)
    if task=='goal.mechanist':
        from mechanist_training_v1 import standalone
        row=standalone(app,out,attempt=inputs.get('attempt') is True)
        ok=row['status'] in ('experience_verified','no_visible_claim') and row.get('returned_home')
        return Result('succeeded' if ok else 'partial',row['status'],tuple(row['frames']),row)
    if task == 'activity.finite_store':
        from receiver_store_followup_v1 import run
        return run(session,inputs,context,previous)
    if task in ('goal.event', 'goal.event_farm', 'goal.activity_rewards'):
        event = session.event(inputs) if inputs.get('event') else app.get_active_event()
        if task == 'goal.activity_rewards':
            from event_signin_discovery_v6 import service
            signin = service(app)
            if not event:
                return structured(session, task, dict(signin, event_tasks='no_active_event'), good=('checked',))
        elif not event:
            return Result('skipped', '当前没有有效活动，不替换为其它关卡')
        if not isinstance(event, dict) or not event.get('name'):
            return structured(session, task, dict(status='active_event_requires_ai', observed_event=event))
        session.events[event['name']] = event
        if not app.ACTIVE_EVENTS or app.ACTIVE_EVENTS[0] is not event:
            app.ACTIVE_EVENTS.insert(0, event)
        selected = dict(inputs, event=event['name'])
        if task == 'goal.event_farm':
            return session.execute('activity.farm', selected, context)
        results = []
        route_verified = task != 'goal.activity_rewards' or signin.get('status') == 'checked'
        if task == 'goal.event':
            names = set(inputs.get('stages') or [])
            candidates = list(app._event_execution_stages(event))
            from event_map_reuse_v1 import remaining_progress
            remaining=remaining_progress(app,event)
            if event.get('kind')=='rerun':
                # Reruns use the reset mission list, not the first-clear worker.
                # Keep explicit stage/mode filters; never add unrelated replays.
                normal=[s for s in event.get('replay_stages',[]) if not names or s in names]
                challenge=[s for s in event.get('required_challenge_replays',[])
                           if (not names or s in names) and inputs.get('include_challenge',True)]
                if not normal or names-set(normal):
                    return Result('partial','复刻任务范围未确认，不作首通或其它战斗')
                filtered=dict(event,replay_stages=normal,required_challenge_replays=challenge)
                needs=remaining_progress(app,filtered)
                if needs==[]:
                    results.append(dict(verified=True,source='verified_rerun_ledger',new_battles=0))
                else:
                    raw=app.mode_event_rerun_tasks(filtered)
                    left=remaining_progress(app,filtered)
                    results.append(dict(verified=raw is True and left==[],remaining=left))
                candidates=[]
            selected_names = set()
            if not candidates and event.get('kind')!='rerun':
                route_verified = False
            for stage in candidates:
                name = stage.get('display')
                if names and name not in names:
                    continue
                selected_names.add(name)
                modes = app._event_stage_modes(event, stage)
                for mode in modes:
                    if mode == 'challenge' and inputs.get('include_challenge', True) is False:
                        continue
                    if remaining is not None and (name,mode) not in remaining:
                        results.append(dict(stage=name,mode=mode,verified=True,source='verified_record',new_battles=0))
                        continue
                    if app._maa_task_queue_running() is not False:
                        return Result('unknown', '当前作战未结算，不继续操作', data={'stages': results})
                    if stage.get('kind') == 'story' or '-ST-' in str(name):
                        from event_story_audit_v1 import complete_named_story
                        row = complete_named_story(app, event, name)
                        ok = row.get('status') in ('played_and_returned_verified', 'already_read_verified')
                    else:
                        raw = app.clear_event_stage(event, stage, mode=mode,
                            max_attempts=getattr(app, '_PUBLIC_TASK_MAX_ATTEMPTS', 5))
                        if raw in ('navigation_unverified','timeout','completed_sync_blocked','completed_dialogue_unverified'):
                            return Result('unknown','战果待核，不重复操作或继续下一关',
                                data=dict(stages=results,stage=name,mode=mode,worker_return=raw))
                        ok = raw is True and (app.verify_event_challenge_cleared(event, name) is True if mode == 'challenge'
                              else app.verify_event_stage_cleared(event, name) == (True, True))
                        row = dict(worker_return=raw)
                    results.append(dict(stage=name, mode=mode, verified=ok, result=row))
            if event.get('stage_prefix') == 'TL':
                from event_press_committee_v2 import service as press, GOOD
                extra_content = press(app, out / 'extras')
                route_verified = route_verified and extra_content.get('status') in GOOD
                results.append(dict(additional_content=extra_content))
            if event.get('kind')!='rerun' and names - selected_names:
                route_verified = False
        rewards = session.execute('activity.rewards', selected, context)
        failed = [r for r in results if r.get('verified') is False]
        return Result('succeeded' if rewards.status == 'succeeded' and not failed and route_verified else 'partial',
            '活动目标已返回；未通过项目单独列出，不冒称全清', rewards.evidence,
            dict(stages=results, rewards=asdict(rewards), unfinished=failed,
                 signin=signin if task == 'goal.activity_rewards' else None))
    if task == 'goal.base':
        prepare = session.execute('base.prepare', {}, context)
        if prepare.status != 'succeeded':
            return prepare
        infrast = session.execute('base.infrast', {}, context, {'base': prepare})
        return Result(infrast.status, '按实际基建方案执行并核验；不串入整日日常',
                      infrast.evidence, dict(plan=asdict(prepare), infrastructure=asdict(infrast)))
    if task == 'goal.module':
        from operator_module_missions_v1 import inspect
        row = inspect(app, out / 'progress')
        row.update(goal='module', target_level=inputs.get('target_level', 3),
            next_action='执行AI读取当前模组进度；未完任务复用作业，报价后沿原具名辅助器推进并回读等级')
        return structured(session, task, row)
    if task == 'goal.red_catalyst':
        from recipient_beta_v1 import catalyst_plan
        from operator_optional_inspection_v1 import vouchers
        plan = catalyst_plan(app.BASE)
        row = vouchers(app, out)
        row.update(goal='one_chip_catalyst', request_id=plan['request_id'], quantity=1, maximum_red=90,
            next_action='同一执行AI核当前红票商品报价后调用内部submit/verify，不另开宿主或重买未知提交')
        return structured(session, task, row)
    if task == 'resource.farm':
        from ark_modules.domains.farming import limited_resource
        return limited_resource(session,inputs)
    if task == 'sss.formation':
        job = json.loads(Path(inputs['job']).read_text(encoding='utf-8-sig'))
        region = inputs['region']
        # The profile is recipient input, never the author's operator pool.
        from unittest.mock import patch
        with patch.dict(app.SSS_FORMATION_PROFILES, {region: inputs['profile']}):
            from receiver_sss_formation_v1 import prepare
            row = prepare(app, region, job)
        return session.proof(row.get('formation_confirmed') is True, '保全编队目标返回；未调用战斗',
                             row, tag='formation')
    if task == 'base.room.trust':
        from run_activity_room_service_v1 import service
        return structured(session, task, service(app, inputs['position'], out), good=('invited_verified',))
    if task == 'operator.training':
        from operator_training_v2 import service
        row = service(app, root=app.BASE)
        return structured(session, task, row, good=('goals_complete',))
    if task == 'operator.module.inspect':
        from operator_module_missions_v1 import inspect
        return structured(session, task, inspect(app, out))
    if task == 'operator.module.mission':
        from operator_module_missions_v2 import run
        return structured(session, task, run(app, inputs['job'], out), good=('module_missions_verified',))
    if task == 'vouchers.inspect':
        from operator_optional_inspection_v1 import vouchers
        return structured(session, task, vouchers(app, out))
    if task == 'activity.press':
        from event_press_committee_v2 import service, GOOD
        return structured(session, task, service(app, out), good=GOOD)
    if task == 'activity.signin':
        from event_signin_discovery_v6 import service
        return structured(session, task, service(app), good=('checked',))
    if task == 'navigation.home':
        ok = app.goto_main_menu() is True
        return session.proof(ok, '原首页导航/有效活动弹层处理已返回' if ok else '页面需AI接回', {}, tag='home')
    if task in ('observe', 'tutorial.ai'):
        from operator_optional_inspection_v1 import frame
        row = frame(app, out, 'current')
        return Result('succeeded', '新图已取得，不代表业务完成', (row['screenshot'],), row)
    if task == 'roguelike.explore':
        theme = inputs['theme']
        if theme not in ('Phantom', 'Mizuki', 'Sami', 'Sarkaz', 'JieGarden', 'BlackFlow'):
            raise ValueError('指定已适配主题，不自动替换')
        value = app.mode_roguelike(theme=theme)
        return structured(session, task, dict(status='native_returned_requires_settlement', result=value,
            actual_summary=app._RUN_SUMMARY.get('roguelike')))
    if task == 'reclamation.run':
        if type(inputs['cycles']) is not int or inputs['cycles'] < 1:
            raise ValueError('cycles 必须为明确的正整数')
        value = app.mode_reclamation(target_cycles=inputs['cycles'], stop_at=context.deadline)
        return structured(session, task, dict(status='native_returned_requires_settlement', result=value,
            actual_summary=app._RUN_SUMMARY.get('reclamation')))
    raise ValueError('尚未绑定的任务：' + task)


def inspect_mainline(session,inputs,context,previous,operation):
    """A navigation-only request is not a battle, replay permission or clearance."""
    import maa_mainline_index_v1 as nav
    from account_progress_v1 import uid_from_items
    from daily_home_state_v1 import home_anchors
    from daily_fast_proxy_yw_v1 import page_kind
    from ark_modules.runtime_session import blocked
    app=session.app
    stages=inputs['inspect_stages']
    chapter=nav.inspection_chapter(stages)
    checkpoint=getattr(session,'inspection_resume',None)
    proof=dict(battle_started=False,home_verified=False,visited=[])
    if checkpoint:
        from copy import deepcopy
        proof.update(deepcopy(checkpoint))
        proof.update(home_verified=False,restored=False)
    try:
        resolved=nav.episode_stage_ids(app._maa_install_root(),stages)
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        if checkpoint:
            return Result('partial','目录变化，保留原检查和原难度',data=dict(proof,next='recover_current_page'))
        return blocked('本机目录不含所选关卡的完整层次：'+str(exc))
    def hold(reason):
        return Result('partial',reason,data=dict(proof,next='recover_current_page'))
    def home(items):
        return home_anchors(items) and nav._unobstructed(items)
    try:
        start=app.shot('inspect_home')
        items=app.ocr(start)
        if not home(items):return hold('起点不是已核实首页，留在原页')
        account=uid_from_items(items)
        terminal=nav._one(items,'终端',(1250,65,1655,440))
        if not terminal:return hold('未读到唯一终端')
        nav._navigation_input(app,terminal)
        entry=nav._observe(app,'inspect_terminal',nav.terminal_home)
        if not entry or nav.navigate(app,chapter,*entry) is not True:
            return hold('未确认目标章节地图')
        current=nav._observe(app,'inspect_map',lambda rr:nav.map_layer(rr,chapter))
        if not current:return hold('未确认当前难度')
        nav.inspect_layers(app,current,stages,resolved=resolved,progress=proof)
        if not proof['restored']:return hold('保留原页，核对当前关卡和环境；不提交战斗')
        nav._navigation_input(app,(400,55))
        quick=nav._observe(app,'inspect_shortcuts',lambda rr:page_kind(rr)[0]=='quick_nav')
        if not quick:return hold('未确认快捷菜单')
        nav._navigation_input(app,page_kind(quick[1])[1])
        final=nav._observe(app,'inspect_return',home)
        if not final or account and uid_from_items(final[1])!=account:return hold('首页未核实')
        proof['home_verified']=True
        evidence=tuple(r['detail'] for r in proof['visited'])+(str(final[0]),)
        if proof['status']!='verified_navigation_only':
            return Result('partial','部分目标不在当前视口；已恢复并返回，不替换关卡',evidence,proof)
        return Result('succeeded','已核对普通与磨难详情，原环境已恢复，未开战',evidence,proof)
    except (OSError,RuntimeError,TypeError,ValueError,AttributeError) as exc:
        return hold('主线导航待复核：'+str(exc)[:140])


def binding(task):
    spec,handler=_binding(task)
    if task in {'module.one','module.bulk','module.audit','module.resolve','operator.modules','operator.paradox.prepare'}:
        def domain(session,inputs,context,previous,operation):
            from operator_training_return_v1 import operator_scope
            with operator_scope(session.app):
                if 'mission_supply' in inputs:
                    from unittest.mock import patch
                    from pathlib import Path
                    from account_progress_v1 import AccountProgress
                    from module_mission_supply_v1 import checked_policy
                    policy=checked_policy(task,inputs)
                    book=AccountProgress(Path(session.app.BASE)/'runtime_state/accounts',policy['account'])
                    policy['journal']=str(book.folder/('mission_supply_'+policy['request_id']+'.json'))
                    with patch.object(session.app,'module_mission_supply',policy,create=True):
                        return handler(session,{k:v for k,v in inputs.items() if k!='mission_supply'},context,previous,operation)
                return handler(session,inputs,context,previous,operation)
        return spec,domain
    return spec,handler


def _binding(task):
    if task=='mainline.inspect':
        return Operation(task,'mainline','inspect',('_maa_install_root','ocr','shot','tap','back','swipe','wait')),inspect_mainline
    if task == 'spa.badges':
        from stronghold_badges_trial_v1 import run
        return Operation(task,'exploration','badges',('ocr','shot','_maa_install_root')),run
    if task in ('module.one','operator.modules'):
        from operator_module_queue_v1 import one_module
        def single_or_queue(session,inputs,context,previous,operation):
            if operation=='module.one' and inputs.get('prepare') is True:
                from module_inventory_v1 import prepared_one
                return prepared_one(session,inputs,context,previous,operation)
            return one_module(session,{k:v for k,v in inputs.items() if k!='prepare'},context,previous,operation)
        return Operation(task,'operators','modules',('ocr','shot','tap','goto_main_menu')),single_or_queue
    if task in ('module.audit','module.bulk'):
        from module_inventory_v1 import census
        return Operation(task,'operators','modules',('ocr','shot','goto_main_menu')),census
    if task=='module.resolve':
        from module_inventory_v1 import resolve_named
        return Operation(task,'operators','modules',('ocr','shot','goto_main_menu')),resolve_named
    if task=='operator.paradox.prepare':
        from paradox_batch_v1 import named_module
        return Operation(task,'operators','paradox',('_maa_install_root','ocr','shot','tap','wait')),named_module
    if task == 'operator.paradox':
        from paradox_batch_v1 import batch_module
        return Operation(task, 'operators', 'paradox', ('_maa_install_root','ocr','tap','wait','_fetch_prts_json')), batch_module
    if task in BUSINESS and task not in ('base.rooms', 'long.roguelike', 'long.reclamation', 'resource.farm'):
        spec = BUSINESS[task]
        return spec, spec.bind()
    if task in PROGRESS:
        spec = PROGRESS[task]
        return spec, spec.bind()
    if task == 'daily.collect':
        old = BUSINESS['daily.exit_tail']
        def collect(session, inputs, context, previous, operation):
            from operation_collection_v1 import collect as collect_after
            epoch=getattr(session,'collection_epoch',None) or ('collect-'+str(session.sequence))
            row=collect_after(session.app,session.output,context,epoch,owns_control=session.owns_control,clock=session.now)
            path=session.output/'after_operation'/epoch/'result.json'
            return Result(row['status'],'按本轮角标收基建待办；已核其他子项不重复，不刷关',
                          (str(path),) if path.is_file() else (),row)
        return Operation(task, 'daily', 'exit_tail', old.required), collect
    if task in CHAINS:
        return Operation(task, 'daily', 'chain', BUSINESS['daily.final'].required), chain
    allowed = {'roguelike.explore': ('mode_roguelike',), 'reclamation.run': ('mode_reclamation',),
               'goal.event_farm': ('mode_event',),
               'resource.farm': ('mode_resource',)}.get(task, ())
    return Operation(task, 'receiver', 'extra', legacy_modes=allowed,
                     read_only=task in ('observe', 'tutorial.ai')), extra


class Session(RuntimeSession):
    def execute(self, task, inputs, context, previous=None):
        validate(task, inputs)
        spec, handler = binding(task)
        return self.invoke(spec, handler, inputs, context, previous or {})


def session_tool(task, out, inputs):
    """Existing quote helpers submit to THIS owner, never start another one."""
    import json
    from pathlib import Path
    state=json.loads((Path(out)/'receipt.json').read_text(encoding='utf-8'))
    if task!='vouchers.red.verify' and 'current_frame_seq' in state and (
        state.get('in_flight') or not state.get('frames') or
        state['frames'][-1].get('seq')!=state['current_frame_seq'] or state['current_frame_seq'] is None):
        raise ValueError('报价页没有当前有效帧；先用原会话观察，不提交或生成支付意向')
    if task == 'operator.module.unlock':
        from tools.module_unlock_trial import run
        return run(out)
    if task == 'operator.module.upgrade':
        from tools.module_upgrade_trial import run
        return run(out, inputs['level'])
    if task.startswith('vouchers.red.'):
        from tools.red_catalyst_trial import run
        return run(out, task.rsplit('.', 1)[-1])
    raise ValueError('未知的当前会话报价辅助器')
