"""Public Arknights command entry. No action is the default action.

list/describe/template/init/check are distinct from run. No GUI, author Loop,
private component registry, guessed function names or generated controller.
"""
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import argparse
import json
import subprocess
import sys
import time

import receiver_setup_v1 as setup
from receiver_catalog_v1 import BY_ID, describe, validate
from receiver_goals_v1 import BY_GOAL, EXECUTABLE_CHOICES, describe as describe_goals, compile_goal, goal_steps, menu, resolve_name

ROOT = Path(__file__).resolve().parent


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def output_path(value):
    path = setup.local(ROOT, value)
    path.relative_to((ROOT / 'outputs').resolve())
    return path


def await_tool_frame(out, *, seconds=180, clock=time.monotonic, sleep=time.sleep):
    """A launcher PID is not a ready service port. Keep the same live owner."""
    from tools.ark_cooperation_control import process_alive
    end = clock() + seconds
    while clock() < end:
        identity = out / 'owner_process.json'
        if identity.is_file() and process_alive(setup.read(identity).get('pid')) is not True:
            raise ValueError('原玩法控制器不在，先核原结果，不重启或重放')
        receipt = out / 'receipt.json'
        if receipt.is_file():
            row = setup.read(receipt)
            if row.get('finished_at'):
                raise ValueError('原玩法会话已结束，先核原结果')
            if row.get('frames'):
                if row.get('home_verified') is not True:
                    raise ValueError('原环境已留图等待AI接回；不在未知页启动作战：' + str(out))
                return row
        sleep(.5)
    raise ValueError('原玩法启动尚未就绪，保留该会话供AI处理：' + str(out))


def checked_inputs(task, file=None):
    value = setup.read(file) if file else {}
    validate(task, value)
    return value


def first_use(requested):
    """Expose the same handoff at the actual unbound entry, not just in the manual."""
    from receiver_onboard_v1 import handoff
    card=handoff(root=ROOT)
    emit(dict(card,requested=requested,requested_task_started=False))
    return 2


def task_files(task):
    return {
        'operator.training': ['runtime_state/operator_training_plan.json'],
        'operator.module.inspect': ['runtime_state/operator_module_plan.json'],
        'operator.module.mission': ['runtime_state/operator_module_plan.json'],
        'operator.module.unlock': ['runtime_state/operator_module_plan.json'],
        'operator.module.upgrade': ['runtime_state/operator_module_plan.json'],
        'vouchers.red.submit': ['runtime_state/red_catalyst_plan.json'],
        'vouchers.red.verify': ['runtime_state/red_catalyst_plan.json'],
        'goal.module': ['runtime_state/operator_module_plan.json'],
        'goal.red_catalyst': ['runtime_state/red_catalyst_plan.json'],
    }.get(task, [])


def check_task(task, inputs, data, *, independent=False):
    row = validate(task, inputs)
    if task == 'daily.custom':
        selected = goal_steps(task, inputs)
        checked=[];ready=set()
        for step in selected:
            try:
                if not set(step.get('requires',()))<=ready:raise ValueError('前置项未就绪')
                item=check_task(step['task'],step.get('inputs',{}),data);ready.add(step['key'])
            except (ValueError,OSError,KeyError) as exc:
                if not independent:raise
                item={'status':'blocked_before_action','detail':str(exc)}
            checked.append(dict(task=step['task'],result=item))
        if not ready:raise ValueError('所选模块均未就绪：'+'；'.join(str(i['result'].get('detail','')) for i in checked))
        return dict(status='selected_modules_checked', modules=checked)
    missing = [p for p in task_files(task) if not (ROOT / p).is_file()]
    if task in ('base.prepare', 'base.infrast', 'daily.full', 'daily.final', 'goal.base'):
        if not data.get('base_plan') or not setup.local(ROOT, data['base_plan']).is_file():
            missing.append('receiver_profile.base_plan 指向的实际基建配置')
    if missing:
        raise ValueError('只缺本任务的配置，不必重读源码：' + ', '.join(missing))
    if task in ('base.prepare', 'base.infrast', 'daily.full', 'daily.final', 'goal.base'):
        setup.base_plan(data, ROOT)
    if row.route == 'session-tool':
        return dict(status='requires_live_session', task=task,
            next='先用observe开启/读取原会话，再由AI导航至报价页；此任务不会另开游戏')
    return dict(status='task_configuration_checked', task=task, route=row.route)


def long_packet(data, inputs, out):
    """Compile the old V9 packet from this user's explicit choices only."""
    end = datetime.fromisoformat(inputs['deadline'])
    now = datetime.now(timezone.utc)
    if end.tzinfo is None or now >= end:
        raise ValueError('肉鸽截止须带时区且尚未到达')
    for name in ('core_char', 'squad', 'roles'):
        if not isinstance(inputs[name], str) or not inputs[name].strip():
            raise ValueError('肉鸽需用户选定：' + name)
    existing = setup.read(ROOT / setup.HANDOFF)
    old = existing.get('current_roguelike_progress') or {}
    if old.get('status') == 'active':
        old_output = setup.local(ROOT, setup.read(setup.local(ROOT, old['handoff']))['output'])
        checkpoint = old_output / 'checkpoint.json'
        if not checkpoint.is_file() or not setup.read(checkpoint).get('finished_at'):
            raise ValueError('已有长期肉鸽任务，先核原owner/结果，不创建第二个')
    if out.exists() and any(out.iterdir()):
        raise ValueError('原运行目录已有记录，先核原结果')
    run_id = 'sami-' + now.strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:8]
    manifest = setup.read(ROOT / 'SOURCE_MANIFEST.json')
    packet = dict(run_id=run_id, workflow='ARK-SAMI-PROGRESS-V9', theme='Sami',
        authority='当前用户通过公共入口下达的肉鸽任务', not_before=now.isoformat(), deadline=end.isoformat(),
        daily_replay=False, recording=False, output=str(out.relative_to(ROOT)).replace('\\', '/'),
        exploration=dict(core_char=inputs['core_char'], squad=inputs['squad'], roles=inputs['roles'],
                         difficulty='highest_unlocked'),
        artifacts={r['path']: r['sha256'].upper() for r in manifest['files']})
    directory = ROOT / 'outputs/continuations'
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (run_id + '.json')
    with path.open('x', encoding='utf-8') as stream:
        json.dump(packet, stream, ensure_ascii=False, indent=2)
    existing['current_roguelike_progress'] = dict(status='active', workflow=packet['workflow'],
        handoff=str(path.relative_to(ROOT)).replace('\\', '/'), handoff_sha256=setup.sha(path))
    # Only update an unchanged binding created by init, never somebody's file.
    binding = setup.read(ROOT / setup.BINDING)
    if setup.sha(ROOT / setup.HANDOFF) != binding['managed_files'][setup.HANDOFF]:
        raise ValueError('本地任务绑定已被修改，保留并交AI合并')
    from ark_modules.core import ReceiptStore
    ReceiptStore(ROOT / setup.HANDOFF).save(existing)
    binding['managed_files'][setup.HANDOFF] = setup.sha(ROOT / setup.HANDOFF)
    ReceiptStore(ROOT / setup.BINDING).save(binding)
    return path


def run_task(args, *, internal=False):
    if internal:
        task = args.task
        inputs = checked_inputs(task, args.inputs)
        goal = None
    else:
        goal_inputs = player_inputs(args)
        task, inputs = compile_goal(args.task, goal_inputs)
        validate(task, inputs)
        goal = dict(id=args.task, requested=goal_inputs)
    row = BY_ID[task]
    if row.route=='session-tool' and not (ROOT/setup.BINDING).is_file():
        return first_use(args.task)
    if row.route == 'offline':
        if task=='vouchers.gui.plan':
            from voucher_exchange_plan_v1 import gui_plan
            emit(gui_plan(inputs['feature']))
            return 0
        if task in ('module.list','module.add'):
            from player_module_v1 import offline
            import os
            emit(offline(Path(os.environ.get('ARKNIGHTS_AUTO_BASE') or ROOT),task,inputs))
            return 0
        if task=='vouchers.material.plan':
            import os
            from voucher_exchange_plan_v1 import POLICY,material_options
            root=Path(os.environ.get('ARKNIGHTS_AUTO_BASE') or ROOT);path=root/POLICY
            cfg=setup.read(path) if path.is_file() else {}
            emit(dict(status='material_routes_preview',game_actions=0,resource_actions=0,
                routes=material_options(root,cfg.get('account'),[inputs])))
            return 0
        from voucher_exchange_plan_v1 import service
        emit(service(ROOT))
        return 0
    if row.route == 'session-tool':
        from receiver_operations_v1 import session_tool
        if not args.output:
            raise ValueError('此任务须指向正在运行的原会话 --output')
        check_task(task, inputs, {})
        result = session_tool(task, output_path(args.output), inputs)
        emit(dict(status='helper_returned_not_business_completion', task=task, result=result))
        return 0
    try:data, target, checked = setup.configured(args.profile)
    except FileNotFoundError:
        if (ROOT/setup.BINDING).is_file():raise  # broken existing binding: not a new user
        if internal or task!='daily.full' or getattr(args,'inputs',None):return first_use(args.task)
        from receiver_onboard_v1 import standard_request
        intake=standard_request(root=ROOT,profile_path=args.profile)
        emit(intake)
        if not intake['can_start']:return 2
        data,target,checked=setup.configured(args.profile)
    data = dict(data, _source_manifest_sha256=checked['manifest_sha256'])
    if getattr(args,'keep_open',False):
        if task!='daily.custom':raise ValueError('--keep-open 仅用于自选日常；其他目标沿原收尾规则')
        data['auto_finish_custom_daily']=False
    if goal is not None:
        data = dict(data, current_goal=goal)
    if task=='daily.custom':check_task(task,inputs,data,independent=True)
    else:check_task(task, inputs, data)
    if row.route=='daily' or (task=='daily.custom' and not getattr(args,'inputs',None)):
        from receiver_context_v1 import current
        prior=current(ROOT)
        if (prior.get('kind')=='daily' or prior.get('kind')=='module' and
                (row.route=='daily' or prior.get('status')=='previous_version_review')):
            emit(prior)
            return 0 if prior.get('next_action')=='report' else 2
    if row.route == 'session' and goal is not None:
        pointer = ROOT / 'runtime_state/public_receiver_owner.json'
        if pointer.exists():
            active = setup.read(pointer)
            from tools.ark_cooperation_control import process_alive
            if process_alive(active.get('controller_pid')) is True:
                if (active.get('account_key') != data['account_key'] or
                        active.get('game_package') != data['game_package'] or
                        active.get('source_manifest_sha256') != checked['manifest_sha256']):
                    raise ValueError('现有控制器不属于当前账号/版本，不自动接管')
                if args.output and output_path(args.output) != output_path(active['output']):
                    raise ValueError('已有原会话，请使用其返回的目录，不另开或静默换目录')
                from receiver_session_v1 import submit
                receipt_path=output_path(active['output'])/'receipt.json'
                if not receipt_path.is_file():raise ValueError('原控制器没有可核实的回执，不追加或重开')
                receipt=setup.read(receipt_path)
                if receipt.get('run_id')!=active.get('run_id') or receipt.get('controller_pid')!=active.get('controller_pid'):
                    raise ValueError('控制器与回执不一致，不追加或重开')
                from receiver_resume_v1 import decision
                last=receipt.get('goal') or {}
                if last.get('id') and compile_goal(last['id'],last.get('requested') or {})==(task,inputs):
                    from receiver_resume_v1 import supervision
                    emit(dict(output=active['output'],**supervision(receipt,alive=True)));return 0
                if decision(receipt)['next'] not in ('finish',):
                    raise ValueError('原目标未结清。先看 status；用户明确改目标时才用 continue。')
                emit(submit(output_path(active['output']), dict(action='goal', goal=goal['id'], inputs=goal['requested'])))
                return 0
    default_name = ('spa-trial-' if task == 'spa.trial' else 'goal-') + datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid4().hex[:8]
    out = output_path(args.output or 'outputs/' + default_name) if row.route != 'daily' else None
    if out is not None:
        emit(dict(status='goal_started_not_completed', goal=goal, output=str(out)))
    rows=goal_steps(task,inputs)
    with setup.environment(data,ROOT,operations=rows,launch=True):
        checked.update(setup.preflight(data, target))
        if row.route == 'tool':
            path = long_packet(data, inputs, out)
            return subprocess.call([data['python'], str(ROOT / row.implementation), '--handoff', str(path)], cwd=ROOT)
        if row.route == 'daily':
            with setup.assembled(data, checked) as execute:
                result = execute()
            if data.get('_daily_run'):
                from tools.ark_cooperation_control import process_alive
                from receiver_context_v1 import daily_status
                emit(dict(daily_status(ROOT,data['_daily_run'],process_alive),exit_code=result))
            else:
                emit(dict(status='daily_returned_read_actual_manifest', exit_code=result,
                          evidence_directory=str(ROOT / 'outputs/run_manifests')))
            return int(result or 0)
        from receiver_session_v1 import serve
        with setup.assembled(data, checked, lambda app: serve(app, rows, out, data, deadline=args.deadline),
                             operations=[r['task'] for r in rows]) as execute:
            return int(execute() or 0)


def resolved_inputs(goal, file=None, profile=None, data=None):
    if isinstance(file,str) and file.lstrip().startswith('{'):
        def unique(pairs):
            obj=dict(pairs)
            if len(obj)!=len(pairs):raise ValueError('参数字段重复；请核对后只填一次')
            return obj
        return json.loads(file,object_pairs_hook=unique)
    if file:return setup.read(file)  # explicit one-run choice wins
    if goal=='daily':
        if data is None and (ROOT/setup.BINDING).is_file():
            from receiver_habits_v2 import effective
            data=effective(ROOT,setup.read(Path(profile) if profile else setup.bound_profile(ROOT,setup.read(ROOT/setup.BINDING))))
        if data and 'daily_modules' in data:return {'modules':data['daily_modules']}
    return {}


def player_inputs(args):
    v=resolved_inputs(args.task,args.inputs,getattr(args,'profile',None))
    for attr,key in [('operator','operator'),('operators','operators'),('branch','branch'),('level','target_level'),('action','action')]:
        value=getattr(args,attr,None)
        if value is not None:
            if (args.task!='module' and not (args.task=='paradox' and key=='operator')) or key in v:
                raise ValueError('目标参数不能重复或用于其他目标')
            v[key]=value
    for flag,key in [('all','scope'),('limit','max_clears' if args.task=='paradox' else 'max_operators'),
                     ('missions','include_missions'),('prepare','prepare'),('preset','preset')]:
        val=getattr(args,flag,None)
        if val is None:continue
        if args.task not in ('paradox','module') or key in v:raise ValueError('参数不适用于该目标或重复')
        v[key]='all' if flag=='all' else val
    return v


def main(argv=None):
    from receiver_context_v1 import integration, current
    tokens=sys.argv[1:] if argv is None else argv
    extension=None if tokens and tokens[0]=='onboard' and any(s.split('=')[0]=='--explain' for s in tokens) else integration(ROOT)
    parser = argparse.ArgumentParser(description='明日方舟公共接口；不带子命令只显示帮助，不启动游戏')
    subs = parser.add_subparsers(dest='command')
    subs.add_parser('current',help='只读当前安装的进度、原会话及下一步；不启动游戏')
    p=subs.add_parser('maa-update',help='按已绑定的 MAA 读取本版变更与任务影响，不启动或安装')
    p.add_argument('--task',help='例如 daily、base、store、sss、roguelike')
    p.add_argument('--channel',choices=('stable','beta','alpha'),help='对比官方目标通道，只读版本资料，不切换通道')
    p=subs.add_parser('axis',help='查看原日常，或在下一安全边界调整后续步骤，不重开')
    p.add_argument('--run-id',required=True)
    p.add_argument('--action',choices=('pause','resume','hold-farm','unhold-farm','harvest','cancel-insert','material'))
    p.add_argument('--target',default='',help='material 的本期目标材料 ID')
    p.add_argument('--revision',type=int)
    p.add_argument('--request-id')
    p.add_argument('--source')
    p=subs.add_parser('locate',help='在已打开的空闲 MAA 定位工具；不启动任务、不修改模式')
    p.add_argument('task',choices=('stronghold','stronghold-badges'))
    p=subs.add_parser('preferences',help='查看个人习惯；提供修改文件默认只预览')
    p.add_argument('--stage',help='查本账号指定关的私人打法；仅建议，不执行')
    p.add_argument('--layer',choices=('normal','challenge','hard'))
    p.add_argument('--set',dest='changes')
    p.add_argument('--trust-rotation',choices=('builtin','merge','existing','off'),help='信赖轮换：内置、结合个人方案、沿用、关闭')
    p.add_argument('--mechanist',choices=('builtin','existing','off'),help='当前特勤干员免费领奖：内置、沿用、关闭；不增加日常战斗')
    p.add_argument('--builtin-slots',nargs='+',help='结合个人方案时仅接管指定位置：rooms chief B1 B2 B3 B4')
    p.add_argument('--apply',action='store_true')
    if extension:extension.register(subs)
    p=subs.add_parser('list', help='列出玩家目标；参数和示例按需 describe')
    p.add_argument('--details',action='store_true',help='展开原完整功能表')
    p = subs.add_parser('describe', help='按目标编号或常用中文查正式入口；不执行')
    p.add_argument('task')
    p = subs.add_parser('template', help='输出目标参数模板；不会执行')
    p.add_argument('task', choices=EXECUTABLE_CHOICES)
    p = subs.add_parser('init', help='按本机配置生成可运行绑定；不覆盖用户修改、不启动游戏')
    p.add_argument('--profile')
    p = subs.add_parser('onboard', help='首次接入：只读盘点、一次确认；不启动游戏')
    p.add_argument('--explain',nargs='?',const='daily',metavar='目标',help='仅说明默认逻辑、本机选择及相关功能；不探测设备')
    p.add_argument('--mumu-root',help='仅非标准目录或多套 MuMu 时填写')
    p.add_argument('--maa-root',help='仅未找到或有多套 MAA 时，指定已有 MAA.exe 或安装目录；不用复制')
    p.add_argument('--apply',metavar='确认单.json',help='只应用玩家已确认的选择；不覆盖已有账号')
    p=subs.add_parser('upgrade',help='旧用户交接/本地合并：默认只核对，不下载')
    p.add_argument('--installed',required=True,help='原安装中含 SKILL.md 的目录')
    p.add_argument('--old-zip');p.add_argument('--new-zip')
    p.add_argument('--apply',action='store_true',help='仅明确要求更新时应用无冲突差异')
    p = subs.add_parser('check', help='只检查配置/源码；--probe附加本机环境检查，不开游戏')
    p.add_argument('--profile'); p.add_argument('--task', choices=EXECUTABLE_CHOICES)
    p.add_argument('--inputs'); p.add_argument('--probe', action='store_true')
    p = subs.add_parser('run', help='执行用户业务目标；内部步骤由脚本安排')
    p.add_argument('--keep-open',action='store_true',help='明确要观察或接手时，自选日常不自动补领关机')
    p.add_argument('task', choices=EXECUTABLE_CHOICES); p.add_argument('--profile')
    p.add_argument('--inputs'); p.add_argument('--output'); p.add_argument('--deadline')
    p = subs.add_parser('sequence', help='高级配套：内部步骤清单，不是正常调用必经步骤')
    p.add_argument('--plan', required=True); p.add_argument('--profile'); p.add_argument('--output', required=True)
    p.add_argument('--deadline')
    p = subs.add_parser('status', help='读原会话结果、截图和待处理动作，不重复启动')
    p.add_argument('--wait',type=int,default=0,metavar='秒',help='正在执行时等待状态变化，最多60秒；不读取游戏画面')
    p.add_argument('--details',action='store_true',help='展开原步骤清单；原始证据在 receipt.json')
    p.add_argument('--output', required=True)
    p = subs.add_parser('action', help='向原会话提交AI按实图决定的操作，不开第二个控制器')
    p.add_argument('--output', required=True); p.add_argument('--json', required=True, help='命令JSON文件')
    p = subs.add_parser('append', help='向原会话添加明确模块，只补未完/新增项')
    p.add_argument('--output', required=True); p.add_argument('--plan', required=True)
    p = subs.add_parser('finish', help='结束本次任务：内部补收新待办后关闭，不重跑日常')
    p.add_argument('--output', required=True); p.add_argument('--collection-key')
    p.add_argument('--source-run-id',help='本次确为原日常理智补刷时，仅关联已结算的同活动同关结果')
    p = subs.add_parser('continue', help='在原会话继续一个业务目标，不手工拼内部步骤')
    p.add_argument('task', choices=EXECUTABLE_CHOICES); p.add_argument('--output', required=True); p.add_argument('--inputs')
    p = subs.add_parser('debug', help='异常接回/研发配套，不是用户业务目标')
    p.add_argument('operation', choices=('list', 'describe', 'run'))
    p.add_argument('task', nargs='?', choices=tuple(BY_ID)); p.add_argument('--profile')
    p.add_argument('--inputs'); p.add_argument('--output'); p.add_argument('--deadline')
    p=subs.add_parser('plan',help='预览玩家请求将执行的目标；不配置账号、不操作游戏')
    p.add_argument('task',choices=EXECUTABLE_CHOICES);p.add_argument('--inputs')
    for n in ('plan','run','continue'):
        cmd=subs.choices[n]
        cmd.add_argument('--operator');cmd.add_argument('--branch');cmd.add_argument('--level',type=int)
        cmd.add_argument('--operators',nargs='+',help='只处理点名的这批干员，按列出的顺序')
        cmd.add_argument('--action',choices=('list','add','next','develop','inspect'))
        cmd.add_argument('--all',action='store_true',default=None)
        cmd.add_argument('--limit',type=int);cmd.add_argument('--missions',action='store_true',default=None)
        cmd.add_argument('--prepare',action='store_true',default=None);cmd.add_argument('--preset',choices=('zizai',))
    p=subs.add_parser('resume',help='按原会话回执续一个未执行的步骤；不重放已完成或不明操作')
    p.add_argument('--output',required=True);p.add_argument('--check-only',action='store_true')
    for name in ('resume','append','continue','finish','action'):
        subs.choices[name].add_argument('--request-id',help='原指令编号；重发沿用同号以免重复提交')
    args = parser.parse_args(argv)
    if extension:
        result=extension.route(ROOT,args)
        if result is not None:return result
    if args.command=='current':
        emit(current(ROOT));return 0
    if args.command=='maa-update':
        from maa_update_brief_v1 import preview
        info=preview(ROOT,args.task)
        if args.channel and info.get('version'):
            from maa_release_delta_v1 import requested
            info['comparison']=requested(ROOT/'outputs',info['version'],args.channel)
        emit(info);return 0
    if args.command=='axis':
        from task_axis_v1 import view,request
        import re
        if not re.fullmatch(r'daily-[A-Za-z0-9_-]{1,112}',args.run_id):
            raise ValueError('须用目标日常原编号')
        base=extension.verified_target(ROOT,'daily')[0] if extension else ROOT
        folder=base/'outputs/daily_cooperation'/args.run_id
        path=folder/'task_axis.json'
        if not path.is_file() or path.resolve()!=path:raise ValueError('原主轴不存在，不重开')
        row=view(path)
        if not row or row.get('run_id')!=args.run_id:raise ValueError('原主轴身份不符')
        if args.action:
            if args.revision is None or not args.request_id or not args.source:
                raise ValueError('需要当前修订、原指令编号和来源')
            ack=request(path,args.run_id,args.revision,args.request_id,args.action,args.target,source=args.source)
            row=dict(run_id=args.run_id,request_id=args.request_id,ack=ack,completion_claimed=False)
        emit(row);return 0
    if args.command=='locate':
        if not (ROOT/setup.BINDING).is_file():return first_use(args.task)
        from receiver_gui_location_v1 import locate
        data,_,_=setup.configured(root=ROOT)
        with setup.environment(data,ROOT,operations=(),launch=False):
            result=locate(args.task)
        emit(result)
        return 0 if result.get('location_confirmed') is True else 2
    if args.command=='preferences':
        if not (ROOT/setup.BINDING).is_file():return first_use('preferences')
        from receiver_habits_v2 import command,stage_card
        if args.layer and not args.stage:raise ValueError('请同时指定 --stage')
        change=setup.read(args.changes) if args.changes else None
        if args.mechanist:
            if args.changes or args.stage or args.trust_rotation:raise ValueError('请单独确认机械师的处理方式')
            change={'mechanist':args.mechanist}
        if bool(args.builtin_slots)!=(args.trust_rotation=='merge'):
            raise ValueError('结合个人方案时用 --builtin-slots 明确内置负责的位置，其他模式不传')
        if args.trust_rotation:
            if args.changes or args.stage:raise ValueError('轮换方式请与其他偏好分开确认')
            choice=dict(mode='merge',builtin=args.builtin_slots) if args.builtin_slots else args.trust_rotation
            change={'trust_rotation':choice}
        if args.changes and not isinstance(change,dict):raise ValueError('修改必须是 JSON 对象')
        emit(stage_card(ROOT,args.stage,args.layer or 'normal',change,apply=args.apply)
             if args.stage else command(ROOT,change,apply=args.apply))
        return 0
    if args.command=='plan':
        task,v=compile_goal(args.task,player_inputs(args));validate(task,v)
        result=dict(task=task,inputs=v,game_actions=0)
        if task=='daily.full' and (ROOT/setup.BINDING).is_file():
            from receiver_habits_v2 import rotation
            raw=setup.read(setup.bound_profile(ROOT,setup.read(ROOT/setup.BINDING)))
            result['trust_rotation']=rotation(ROOT,raw)
            from receiver_habits_v2 import mechanist
            result['mechanist']=mechanist(ROOT,raw)
        if task in ('mainline.stage','resource.farm','activity.stage') and v.get('stage') and (ROOT/setup.BINDING).is_file():
            from receiver_habits_v2 import stage_card
            card=stage_card(ROOT,v['stage'],v.get('layer','normal'))
            if card['candidate']:result['personal_advice_not_instructions']=card
        emit(result);return 0
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == 'list':
        rows=describe_goals() if args.details else menu()
        emit(extension.describe(ROOT,rows) if extension else rows);return 0
    if args.command == 'describe':
        goal=resolve_name(args.task)
        if goal is None:
            emit(dict(status='no_exact_goal',next=['ark.py','list'],game_actions=0));return 2
        rows=describe_goals(goal)
        if goal=='roguelike' and args.task.strip(' ?!。！？，,') in ('黑流加点','黑流树海加点'):
            rows[0].update(template=dict(theme='BlackFlow',mode='growth'),
                           notes='只加点，不开探索。先用 plan roguelike --inputs 和此模板预览。')
        emit((extension.describe(ROOT,rows) if extension else rows)[0]);return 0
    if args.command == 'template':
        emit(BY_GOAL[args.task].template); return 0
    if args.command == 'debug':
        if args.operation == 'list':
            emit(describe()); return 0
        if not args.task:
            raise ValueError('调试配套须明确内部操作，不自动选择业务')
        if args.operation == 'describe':
            emit(describe(args.task)[0]); return 0
        return run_task(args, internal=True)
    if args.command=='upgrade':
        from receiver_upgrade_v1 import existing_card,transfer
        if not args.old_zip and not args.new_zip and not args.apply:
            emit(existing_card(args.installed));return 0
        if not args.new_zip:raise ValueError('用 --new-zip 指定完整的新 ZIP；默认仅预览')
        value=transfer(args.installed,args.old_zip,args.new_zip,apply=args.apply)
        emit(value);return 0 if value['status'] in ('review_before_apply','already_current','updated_preserving_local_data') else 2
    if args.command == 'onboard':
        if args.explain is not None:
            if args.apply or args.maa_root or args.mumu_root:raise ValueError('说明模式不接受配置或应用参数')
            from receiver_onboard_v1 import explain
            emit(explain(ROOT,args.explain));return 0
        from receiver_onboard_v1 import handoff
        answers=setup.read(args.apply) if args.apply else None
        if args.apply and not isinstance(answers,dict):raise ValueError('确认单须为 JSON 对象')
        emit(handoff(answers=answers,selected=args.mumu_root,maa_root=args.maa_root,root=ROOT));return 0
    if args.command == 'init':
        if (not (ROOT/setup.BINDING).exists() and
                (not Path(args.profile or ROOT/setup.PROFILE).is_file() or not (ROOT/'config/game_runtime_target_v1.json').is_file())):
            return first_use('init')
        emit(setup.initialise(args.profile)); return 0
    if args.command == 'check':
        if not (ROOT/setup.BINDING).is_file():return first_use(args.task or 'check')
        data, target, checked = setup.configured(args.profile)
        if args.task:
            task, inputs = compile_goal(args.task, resolved_inputs(args.task,args.inputs,data=data))
            checked['goal'] = args.task
            checked['task'] = check_task(task, inputs, data)
        if args.probe:
            requested=goal_steps(task,inputs) if args.task else []
            with setup.environment(data,ROOT,operations=requested):
                checked.update(setup.preflight(data, target))
        emit(dict(checked, game_actions=0)); return 0
    if args.command == 'run':
        return run_task(args)
    out = output_path(args.output)
    if args.command=='status' and args.details and args.wait:
        raise ValueError('等待用 status --wait；展开步骤用 status --details。')
    if args.command=='status' and not args.details:
        from receiver_resume_v1 import read_status
        emit(read_status(out,args.wait));return 0
    if args.command in ('status','resume'):
        receipt = setup.read(out / 'receipt.json')
        from receiver_resume_v1 import decision
        from tools.ark_cooperation_control import process_alive
        preview=args.command=='resume' and args.check_only
        # A portable dry run only interprets this saved receipt. No OS
        # process query is needed. Real dispatch still checks PID and owner.
        if preview:
            advice=decision(receipt,alive=True)
            advice.update(owner_check='not_performed_preview_only',game_actions=0,
                          dispatch='须在实际续跑时匹配原控制器；预览不会提交')
        else:
            advice=decision(receipt,alive=process_alive(receipt.get('controller_pid')) is True)
        if args.command=='resume' and not args.check_only and advice['next']=='continue_remaining':
            from receiver_session_v1 import submit
            active=setup.read(ROOT/'runtime_state/public_receiver_owner.json')
            if active.get('run_id')!=receipt.get('run_id') or output_path(active['output'])!=out:
                raise ValueError('归属变化，不续跑')
            command=dict(action='resume_remaining')
            if args.request_id is not None:command['request_id']=args.request_id
            emit(submit(out,command));return 0
        emit(dict(advice,goal=receipt.get('goal'),error=receipt.get('error'),cleanup_verified=receipt.get('cleanup_verified')))
        return 0
    if args.command == 'sequence':
        if not (ROOT/setup.BINDING).is_file():return first_use('sequence')
        from receiver_session_v1 import steps, serve
        rows = steps(setup.read(args.plan))
        data, target, checked = setup.configured(args.profile)
        data=dict(data,_source_manifest_sha256=checked['manifest_sha256'])
        for row in rows:
            check_task(row['task'], row.get('inputs', {}), data)
        with setup.environment(data,ROOT,operations=rows,launch=True):
            checked.update(setup.preflight(data, target))
            with setup.assembled(data, checked, lambda app: serve(app, rows, out, data, deadline=args.deadline),
                                 operations=[r['task'] for r in rows]) as execute:
                return int(execute() or 0)
    from receiver_session_v1 import submit
    def send(command):
        if args.request_id is not None:
            if command.get('request_id',args.request_id)!=args.request_id:raise ValueError('指令编号冲突')
            command=dict(command,request_id=args.request_id)
        emit(submit(out,command))
    if args.command == 'continue':
        send(dict(action='goal', goal=args.task, inputs=player_inputs(args)))
    elif args.command == 'action':
        send(setup.read(args.json))
    elif args.command == 'append':
        send(dict(action='run', steps=setup.read(args.plan)))
    elif args.command == 'finish':
        command=(dict(action='finish', collection_key=args.collection_key) if args.collection_key
                 else dict(action='finish_goal'))
        if args.source_run_id:command['source_daily_run_id']=args.source_run_id
        send(command)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        emit(dict(status='needs_configuration_or_ai', error=str(exc), game_completion_claimed=False))
        raise SystemExit(2)
