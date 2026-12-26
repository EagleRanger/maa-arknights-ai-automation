"""First-install handoff. Survey without gameplay; apply one confirmed set of choices."""
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys

import receiver_setup_v1 as setup
from receiver_habits_v2 import trust_choice, trust_notice, TRUST_NOTICE, rotation
from daily_runtime_target_v1 import list_instances, select_instance
from mumu_install_v1 import adb_path, install_root, standard_roots
from receiver_goals_v1 import compile_goal, goal_steps, menu

CHANNELS={'官服':'com.hypergryph.arknights','B服':'com.hypergryph.arknights.bilibili'}
TARGET='config/game_runtime_target_v1.json'
EXPECTED=(OSError,ValueError,RuntimeError,KeyError,TypeError,ImportError,subprocess.SubprocessError)
STANDARD='先看本周剿灭和活动进度，已完成的不重打。按库存安排剩余理智，默认用本期活动币先换有限商品，再换无限材料。随后收基建、做公招、逛信用商店、领任务奖励。已有设置沿用原选择。默认不用药或源石，不花凭证，不做干员培养。'
EVENT_EXCHANGE_BOUNDARY=('新用户标准日常默认自动兑换本期活动代币：先处理有限库存；无限池按实时库存、货架实际单价和余额换材料。'
                         '普通日不换龙门币。关卡开放末日或作战结束后的兑换期，买完材料就用余币换龙门币，不等关店最后一天。'
                         '旧用户的 free、finite、off 选择保持原样，更新不自动扩大为自动兑换。')


def explain(root, topic='daily'):
    """Consultation only: no machine survey, scripts, account setup or side effects."""
    from receiver_goals_v1 import resolve_name,describe
    from receiver_habits_v2 import summary
    root=Path(root)
    result=dict(status='explanation_only',game_actions=0,changed_files=0,
                standard_daily=STANDARD,standard_trust=TRUST_NOTICE,activity_exchange_boundary=EVENT_EXCHANGE_BOUNDARY,
                standard_mechanist='当前特勤任务有可用的一键领取就领，不限干员。上限提示交给执行 AI，日常不切人、不确认溢出、不另开肉鸽。',
                optional='保全按独立设置；肉鸽、专精等可单独点名。',
                installation='not_bound',current=None)
    if (root/setup.BINDING).exists():
        try:
            if setup.read(root/setup.BINDING).get('local_project'):
                result['installation']='paired_project'
            else:
                data,_,_=setup.configured(root=root)
                habits=summary(root,data)
                result.update(installation='configured',current={
                    k:habits[k] for k in ('daily','trust_rotation','mechanist','periodic_sss','trade_first',
                                         'activity_extra','finite_currency','activity_exchange','max_attempts')})
        except EXPECTED:
            result['installation']='settings_unverified'
    elif (root/setup.PROFILE).exists():
        result['installation']='unbound_profile'
    if topic in ('信赖','刷信赖','活动室','基建副手','信赖轮换','trust'):
        result['feature']=dict(id='trust',route='standard_daily',logic=TRUST_NOTICE,
             options=['builtin','merge','existing','off'],
             merge='先说清想保留哪些位置，内置仅接其余指定位置。')
    else:
        goal=resolve_name(topic) or {'保全':'sss','剿灭':'annihilation','活动':'event','基建':'base','刷材料':'farm'}.get(topic)
        if goal:
            entry=describe(goal)[0]
            result['feature']={k:entry[k] for k in ('id','summary','notes','phase','parts','manual','next') if entry.get(k)}
            result['feature']['has_command']=bool(entry.get('command'))
        else:
            result['feature']=dict(route='unmatched',next='查已有近义功能和本机方案；未匹配不等于需要重写。')
    return result


def survey(root, selected=None, android=None, maa_root=None):
    from maa_connection_v1 import select, inspect
    from local_ocr_v6_small_v2 import preflight as ocr
    root=Path(root); missing={}; rows=[]; folder=None
    try:
        folder=install_root(selected or os.environ.get('ARKNIGHTS_MUMU_ROOT'))
        cli=folder/'nx_main/mumu-cli.exe'
        if not cli.is_file():raise ValueError('找不到 MuMu；非标准目录可用 --mumu-root 指定。')
        raw=list_instances(cli)
        rows=[{k:r[k] for k in ('name','index','created_timestamp','android_version') if k in r}
              for r in raw if isinstance(r,dict) and r.get('index') is not None
              and str(r.get('android_version') or '') and str(r.get('created_timestamp') or '')
              and str(r.get('error_code',0))=='0']
        if not rows:missing['实例']='没有可绑定的 MuMu 实例；请先创建或导入目标实例。'
        adb=adb_path(folder,android or (rows[0]['android_version'] if len(rows)==1 else None),validate=True)
        if len(rows)==1:
            r=select_instance(raw,rows[0]);port=r.get('adb_port')
            if r.get('is_android_started') is True and type(port) is int and 0<port<65536 and r.get('adb_host_ip','127.0.0.1') in ('127.0.0.1','localhost'):
                q=subprocess.run([adb,'-s',f'127.0.0.1:{port}','shell','pm','list','packages','com.hypergryph.arknights'],
                    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=5,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if not q.returncode:rows[0]['channels']=[k for k,v in CHANNELS.items() if 'package:'+v in q.stdout.splitlines()]
    except EXPECTED as exc:missing['MuMu/ADB']=str(exc)
    bad=[]
    for mod in ('PIL','cv2','numpy','psutil','uiautomation','requests'):
        try:importlib.import_module(mod)
        except EXPECTED:bad.append(mod)
    if bad:missing['主 Python']='缺少或不能加载：'+', '.join(bad)
    chosen=None
    try:
        chosen=select(root,explicit=maa_root)
        inspect(Path(chosen['source']))
        if chosen['mode']=='legacy_portable' and not (Path(chosen['source'])/'config/gui.new.json').is_file():
            raise ValueError('原便携 MAA 缺配置；保留原绑定，不换安装。')
    except EXPECTED as exc:missing['MAA']=str(exc)
    try:ocr(root)
    except EXPECTED as exc:missing['本地 OCR']=str(exc)
    ps=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'
    if not ps.is_file() or any(not (root/f).is_file() for f in ('ark_window_style.ps1','log_viewer.py','show_summary_popup.py')):
        missing['运行日志/结束面板']='缺少 Windows PowerShell 或随包窗口组件。'
    return dict(python=sys.executable,mumu_root=str(folder) if folder is not None else None,maa=chosen,
                installations=[str(p) for p in standard_roots() if (p/'nx_main/mumu-cli.exe').is_file()],
                instances=rows,missing=missing)


def choices(answers, machine, root):
    fields={'confirmed','instance','channel','account_key','daily','base_plan','periodic_sss','event_extras',
            'after_check','setup_help','trade_first','trust_rotation'}
    if not isinstance(answers,dict) or set(answers)-fields:
        raise ValueError('只接受模板内字段，不静默丢弃未知选择。')
    if (answers.get('after_check','report_only') not in ('report_only','run_once_if_ready') or
            answers.get('setup_help','list_only') not in ('list_only','assist')):
        raise ValueError('本次意向：仅预检或就绪后运行一次；缺项只列出或由 AI 协助。')
    identity=answers.get('instance')
    if not isinstance(identity,dict) or set(identity)!={'created_timestamp','android_version'}:
        raise ValueError('从本次候选绑定创建时间和安卓版本，不按编号或端口猜选。')
    row=select_instance(machine['instances'],identity)
    package=CHANNELS.get(answers.get('channel'));label=answers.get('account_key')
    if (not package or not isinstance(label,str) or not 1<=len(label.strip())<=64
            or label.strip() in ('.','..') or any(c in label for c in '/\\:\x00')):
        raise ValueError('请确认官服/B服和本账号的本地称呼，不需要密码。')
    daily=answers.get('daily')
    params={} if daily=='standard' else {'modules':daily}
    task,params=compile_goal('daily',params)
    steps=goal_steps(task,params) if task=='daily.custom' else []
    base=answers.get('base_plan','')
    trade=answers.get('trade_first',False)
    if type(trade) is not bool or (trade and not base):
        raise ValueError('trade_first 为布尔值；优先贸易站需要先指定动态 333 排班')
    if not isinstance(base,str):raise ValueError('基建方案须为 runtime 内的相对文件名')
    if base:setup.local(root,base)  # forbid outside paths even if the file is not ready yet
    if not base and (task=='daily.full' or any(s['task'] in ('base.prepare','base.infrast','goal.base') for s in steps)):
        raise ValueError('所选日常包含换班：指定自己的四档333方案，或明确选随包333示例；其他布局可选择不含换班的日常。')
    sss=answers.get('periodic_sss',False)
    # A new standard-daily handoff may omit this display choice entirely.  It
    # receives the published automatic-exchange default; custom daily chains
    # stay opt-in and existing bindings are compared before any write.
    extra=answers.get('event_extras','auto' if daily=='standard' else 'off')
    if type(sss) is not bool or extra not in ('off','free','finite','auto'):
        raise ValueError('保全是 true/false；活动工具箱选 auto/free/finite/off。')
    if steps and (sss or extra!='off'):
        raise ValueError('这两个附加开关只作用于标准日常；自选链保全须显式选 sss，不会附带活动商店。')
    profile=dict(schema_version=1,account_key=label.strip(),game_package=package,
        mumu_root=machine['mumu_root'],python=machine['python'],device='127.0.0.1:0',base_plan=base,
        resources={'medicine':0,'originium':0},max_attempts=5,auto_finish_custom_daily=True,
        enable_sss_in_daily=sss or any(s['task']=='periodic.sss' for s in steps),
        enable_event_toolbox_in_daily=extra!='off',allow_finite_event_currency=extra in ('finite','auto'),
        auto_event_currency=extra=='auto')
    if trade:profile['trade_first']=True
    if 'trust_rotation' in answers:
        trust_choice(answers['trust_rotation'])
        profile['trust_rotation']=answers['trust_rotation']
    if (machine.get('maa') or {}).get('mode')=='installed':profile['maa_root']=machine['maa']['source']
    if steps:profile['daily_modules']=daily
    target=dict(schema='ark-game-runtime-target/v1',created_timestamp=str(row['created_timestamp']),
                android_version=str(row['android_version']),index_hint=str(row['index']),package=package)
    return profile,target


def write_first_inputs(root, profile, target):
    files=[(Path(root)/name,data) for name,data in ((setup.PROFILE,profile),(TARGET,target))]
    for file,data in files:
        if file.exists() and setup.read(file)!=data:
            raise ValueError('已有不同配置，不覆盖：'+file.name)
    for file,data in files:
        if not file.exists():
            file.parent.mkdir(exist_ok=True,parents=True)
            with file.open('x',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2)


def handoff(*, answers=None, selected=None, maa_root=None, root=setup.ROOT):
    from ark import check_task
    root=Path(root)
    if answers is not None and (not isinstance(answers,dict) or answers.get('confirmed') is not True):
        raise ValueError('自定义接入须先得到玩家对这组选择的确认，不从示例推定同意。')
    pointer=root/'runtime_state/public_receiver_owner.json'
    if pointer.is_file():
        from tools.ark_cooperation_control import process_alive
        owner=setup.read(pointer)
        if process_alive(owner.get('controller_pid')) is True:
            return dict(status='session_active_no_changes',output=owner.get('output'),game_actions=0,
                        can_run=False,next='原模块会话仍在运行；沿原 status 查看，不另开或改绑。')
    bound=(root/setup.BINDING).exists()
    if bound:
        try:data,target,_=setup.configured(root=root)
        except EXPECTED as exc:
            if answers is not None:raise
            return dict(status='existing_install_needs_merge',can_run=False,game_actions=0,changed_files=0,
                reason=str(exc),next='已有账号绑定，不能当新用户。沿原目录参照 references/release-notices-and-local-merge.md 核对，保留配置与回执。')
        if selected and Path(selected).resolve()!=Path(data['mumu_root']).resolve():raise ValueError('本次目录与原绑定不同，不改绑')
        selected=data['mumu_root']
    args=(root,selected,target['android_version'] if bound else None)
    machine=survey(*args,maa_root) if maa_root else survey(*args)
    result=dict(game_actions=0,scheduled=False,software_changes=0,machine=machine)
    if maa_root and ('MAA' in machine['missing'] or not machine.get('maa')):
        return dict(result,status='selected_maa_unavailable',can_run=False,changed_files=0,
                    next='指定的 MAA 不可用；没有改绑或自动改选另一套。请核对该目录。')
    if not bound and answers is None:
        rows=machine['instances'];single=rows[0] if len(rows)==1 else {}
        return dict(result,status='confirm_once',can_run=False,capabilities=menu(),
            prompt='先简述标准日常、信赖轮换、自动兑换逻辑和默认不做的事，再结合本机设置说明可直接复用或合并的部分。只问会改变选择的差异，不念完整目录，不让玩家填写 JSON。',
            checklist=['确认实例、官服或B服和本地账号称呼（不收密码）',
                       '标准日常还是自选项目和顺序？包含换班才确认本人基建方案',
                       '标准日常要加保全吗？新用户默认自动兑换本期活动代币：有限库存优先；无限池按库存、实价和余额换材料，普通日不换龙门币。旧用户沿原 free／finite／off 选择。',
                       '缺软件只列清单还是请 AI 协助？本次仅配置还是通过后按此清单运行一次？'],
            standard_daily=STANDARD,standard_notice=TRUST_NOTICE,activity_exchange_boundary=EVENT_EXCHANGE_BOUNDARY,
            answers=dict(confirmed=False,channel=None,account_key=None,trust_rotation='builtin',
                instance={k:str(single[k]) if k in single else None for k in ('created_timestamp','android_version')},
                daily='standard',base_plan='',trade_first=False,periodic_sss=False,event_extras='auto',setup_help='list_only',after_check='report_only'),
            guide='../references/first-run-features.md')
    if bound and answers is not None:
        proposed,dest=choices(answers,machine,root)
        if (any(str(target[k])!=str(dest[k]) for k in ('created_timestamp','android_version','package')) or
                ('trade_first' in answers and data.get('trade_first',False)!=proposed.get('trade_first',False)) or
                any(data.get(k)!=proposed.get(k) for k in
                    ('account_key','game_package','daily_modules','base_plan','enable_sss_in_daily',
                     'enable_event_toolbox_in_daily','allow_finite_event_currency','auto_event_currency'))):
            raise ValueError('确认单与原绑定不同；保留现有设置，不重新初始化。')
    if not bound:
        data,target=choices(answers,machine,root)
        setup.integrity(root)
        conflicts=[n for n in ('PROJECT_CONTRACT.json','BUSINESS_RULES.json',setup.HANDOFF) if (root/n).exists()]
        if conflicts and not (root/'config/receiver_init_pending.json').exists():
            raise ValueError('已有工程文件但没有本机绑定；保留，不覆盖：'+', '.join(conflicts))
        write_first_inputs(root,data,target)
        setup.initialise(root=root)
    result['trust_rotation']=rotation(root,data)
    if result['trust_rotation']['enabled']:result['standard_notice']=trust_notice(result['trust_rotation'])
    params={'modules':data['daily_modules']} if 'daily_modules' in data else {}
    task,params=compile_goal('daily',params)
    missing=machine['missing']
    try:select_instance(machine['instances'],target)
    except EXPECTED as exc:missing['绑定实例']=str(exc)
    for step in (goal_steps(task,params) if task=='daily.custom' else [dict(task=task,inputs=params)]):
        try:check_task(step['task'],step.get('inputs',{}),data)
        except EXPECTED as exc:missing[step['task']]=str(exc)
    if not missing:
        try:
            with setup.environment(data,root,operations=goal_steps(task,params)):
                setup.preflight(data,target,root=root)
        except EXPECTED as exc:missing['运行预检']=str(exc)
    first=answers if answers is not None and not bound else {}
    return dict(result,status='configured_needs_setup' if missing else 'ready_not_started',can_run=not missing,
        account=data['account_key'],daily=task,selection=params,
        daily_overview=([{'task':s['task'],'inputs':s.get('inputs',{})} for s in goal_steps(task,params)] if params else
            {'default_tail':['启动/登录','基建','公招','信用商店','任务领奖及收尾'],'conditional':['未满额的周剿灭','按开放/进度和库存选关']}),
        periodic_sss=data.get('enable_sss_in_daily',False),trade_first=data.get('trade_first') is True,
        event_extras='auto' if data.get('auto_event_currency') is True else 'finite' if data.get('allow_finite_event_currency') else 'free' if data.get('enable_event_toolbox_in_daily') else 'off',
        next_action=(('assist_setup' if first.get('setup_help')=='assist' else 'list_missing') if missing else
                     'run_once_if_still_requested' if first.get('after_check')=='run_once_if_ready' else 'show_plan'),
        next='补齐列出的缺项后再运行 python ark.py onboard；已保存选择，不再询问。' if missing
             else 'python ark.py plan daily；按本次明确的开始要求才 python ark.py run daily，不把旧确认当作新派单。')


def standard_request(*, root=setup.ROOT, profile_path=None):
    """An explicit bare 'run daily' selects the published recipe, not the optional questionnaire."""
    root=Path(root);src=Path(profile_path or root/setup.PROFILE)
    t=root/TARGET;required=[];prior=None
    if (root/'runtime_state/public_receiver_owner.json').is_file():
        from tools.ark_cooperation_control import process_alive
        ptr=setup.read(root/'runtime_state/public_receiver_owner.json')
        if process_alive(ptr.get('controller_pid')) is True:
            return dict(status='session_active_no_changes',output=ptr.get('output'),can_start=False,game_actions=0)
    if src.is_file() and t.is_file():
        prior,_,target=setup.profile(src,root)
    if prior and prior.get('maa_root'):machine=survey(root,prior.get('mumu_root'),None,prior['maa_root'])
    else:machine=survey(root,prior.get('mumu_root') if prior else None)
    result=dict(status='standard_daily_selected',selected='daily.full',logic=STANDARD,standard_notice=TRUST_NOTICE,other_goals=[
        g for g in menu() if g['id']!='daily'],machine=machine,required_from_player=required,can_start=False,
                optional_features_enabled_by_this_request=False,game_actions=0,requested_task_started=False,
        next='通用模板已选，不再问要不要通用、选哪些专项或是否开始；只处理下面确有的缺项。')
    if (root/setup.BINDING).exists():raise ValueError('已有绑定，请沿原日常运行，不重新选择模板')
    if prior:
        if prior.get('daily_modules') is not None or any(prior.get(k) for k in ('periodic_sss','enable_sss_in_daily','enable_event_toolbox_in_daily','allow_finite_event_currency','auto_event_currency')):
            required.append('已有一份未绑定的个性化配置；确认是否沿用它，不由通用模板开启额外选项。')
            return result
        try:select_instance(machine['instances'],target);setup.base_plan(prior,root)
        except EXPECTED as exc:required.append(str(exc))
    elif src.exists() or t.exists() or profile_path:
        required.append('已有部分本机配置或指定了其他配置，请 AI 核对并补齐原文件，不覆盖。')
        return result
    else:
        rows=machine['instances'];one=rows[0] if len(rows)==1 else {}
        channel_list=one.get('channels') or []
        channel=channel_list[0] if len(channel_list)==1 else None
        if len(rows)>1:required.append('确认使用哪个 MuMu 实例。')
        if not rows:machine['missing'].setdefault('目标实例','先准备 MuMu 实例，再读取身份；不让玩家找端口。')
        if not channel:required.append('官服还是 B 服？没有核实到唯一渠道。')
        base='config/base_333_inventory_balance_v2.json'
        try:setup.base_plan({'base_plan':base},root)
        except EXPECTED:
            base='';required.append('本机没有可核实的换班方案：能沿用哪份排班？若是333且同意库存平衡换班，说“用随包333”即可。')
        a=dict(instance={k:str(one[k]) if k in one else None for k in ('created_timestamp','android_version')},
               channel=channel,account_key='当前账号',daily='standard',base_plan=base,
               periodic_sss=False,event_extras='auto',setup_help='list_only',after_check='run_once_if_ready')
        if required:
            result['answers']=dict(a,confirmed=False)
        elif not machine['missing']:
            d,target=choices(a,machine,root)
            if any((root/n).exists() for n in ('PROJECT_CONTRACT.json','BUSINESS_RULES.json',setup.HANDOFF)):
                raise ValueError('已有工程文件，不用通用模板覆盖；请沿原接入方式合并')
            setup.integrity(root);write_first_inputs(root,d,target)
    if not required and not machine['missing']:
        init=setup.initialise(src,root)
        result.update(trust_rotation=init['trust_rotation'],standard_notice=init['notice'])
        result.update(can_start=True,next='已选通用模板，进入原正式预检；通过后执行这次已要求的日常。')
    return result
