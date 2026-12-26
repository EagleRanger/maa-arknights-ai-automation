"""Typed player choices, not prompts, credentials, game evidence or automatic permission."""
from hashlib import sha256
import json
import re
import receiver_setup_v1 as setup

ROUTINE={'startup','base','recruit','mall','award'}
TRUST_MODES=('builtin','existing','off')
TRUST_SLOTS=('rooms','chief','B1','B2','B3','B4')


def trust_choice(value):
    """A split owns a strict subset. Never import or schedule a player's script."""
    if value in TRUST_MODES:
        return value
    if not isinstance(value,dict) or set(value)!={'mode','builtin'} or value['mode']!='merge':
        raise ValueError('信赖轮换请选择内置、结合个人方案、沿用或关闭；合并须指定内置负责的位置')
    slots=value['builtin']
    if (not isinstance(slots,list) or not 0<len(slots)<len(TRUST_SLOTS)
            or any(k not in TRUST_SLOTS for k in slots) or len(slots)!=len(set(slots))):
        raise ValueError('仅列出内置接管的部分位置：rooms、chief、B1 至 B4，不重复；全部交给内置请选 builtin')
    return 'merge'

TRUST_NOTICE='标准日常收完可领信赖后，自动将活动室使用者、基建总副手和楼层副手中已达200%者换为未满干员。未满保留，不召回、不动工作排班，可关闭。'


def trust_notice(policy):
    if not policy.get('enabled'):return None
    if policy['mode']!='merge':return TRUST_NOTICE
    labels={'chief':'总副手','rooms':'活动室'}
    selected='、'.join(labels.get(k,k+'副手') for k in policy['builtin'])
    return f'收完信赖后，内置仅对{selected}执行满200%换人，其余按原安排，不动工作排班。'


def location(root,data):
    target=setup.read(setup.local(root,'config/game_runtime_target_v1.json'))
    if data['game_package']!=target['package']:raise ValueError('服别不同，不能套用偏好')
    identity=[data['account_key'],target['package'],str(target['created_timestamp']),str(target['android_version'])]
    scope=sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()
    return setup.local(root,'runtime_state/preferences/'+scope+'.json'),scope


def validate(choice,data):
    from receiver_goals_v1 import BY_GOAL,daily_steps
    if not isinstance(choice,dict) or set(choice)-{'daily','report','max_attempts','favorites','trust_rotation','mechanist'}:
        raise ValueError('偏好只接受 daily、report、max_attempts、favorites、trust_rotation、mechanist，不保存指令、账号或消费授权')
    if choice.get('mechanist','off') not in ('builtin','existing','off'):
        raise ValueError('机械师仅允许 builtin、existing 或 off，不在日常增加战斗')
    if 'trust_rotation' in choice:trust_choice(choice['trust_rotation'])
    if 'daily' in choice:
        chain=choice['daily']
        if (not isinstance(chain,list) or not chain or any(not isinstance(n,str) or n not in ROUTINE for n in chain)
                or len(set(chain))!=len(chain)):
            raise ValueError('常用日常须是非空、不重复的基础模块列表，不能保存消费、战斗或培养动作')
        daily_steps(chain)
        if 'base' in chain and not data.get('base_plan'):raise ValueError('先确认原基建方案，不替你选')
    if 'max_attempts' in choice:
        n=choice['max_attempts']
        if type(n)!=int or not 1<=n<=min(5,data.get('max_attempts',5)):
            raise ValueError('只能降低原有真实战败次数上限，不能扩大授权')
    if choice.get('report','brief') not in ('brief','detail'):raise ValueError('汇报方式为 brief 或 detail')
    favorites=choice.get('favorites',[])
    if (not isinstance(favorites,list) or len(favorites)>5 or
            any(not isinstance(n,str) or n not in BY_GOAL for n in favorites) or len(favorites)!=len(set(favorites))):
        raise ValueError('常用目标最多五个，从 list 选编号，只作推荐')
    return choice


def load(root,data):
    path,scope=location(root,data)
    if not path.is_file():return {}
    saved=setup.read(path)
    if saved.get('scope')!=scope or saved.get('schema')!=1:raise ValueError('偏好身份不一致，保留原件先核实')
    return validate(saved['preferences'],data)


def rotation(root,data,prefs=None):
    """Only initialisation stamps the default. An upgraded binding is not new."""
    if prefs is None:prefs=load(root,data)
    path=root/setup.BINDING
    binding=setup.read(path) if path.is_file() else {}
    if binding.get('local_project'):
        return dict(mode='paired',enabled=False,source='project')
    choice=prefs.get('trust_rotation',binding.get('trust_rotation_default','pending'))
    mode=trust_choice(choice) if choice!='pending' else 'pending'
    slots=choice['builtin'] if mode=='merge' else TRUST_SLOTS if mode=='builtin' else ()
    custom='daily' in prefs or 'daily_modules' in data
    return dict(mode=mode,enabled=bool(slots) and not custom,
                builtin=[k for k in TRUST_SLOTS if k in slots],
                untouched=[k for k in TRUST_SLOTS if k not in slots],
                source='preference' if 'trust_rotation' in prefs else 'first_use' if mode!='pending' else 'legacy',
                scope='standard_only',custom_daily=custom)


def mechanist(root,data,prefs=None):
    if prefs is None:prefs=load(root,data)
    path=root/setup.BINDING
    binding=setup.read(path) if path.is_file() else {}
    mode='paired' if binding.get('local_project') else prefs.get('mechanist',binding.get('mechanist_default','pending'))
    return dict(mode=mode,enabled=mode=='builtin' and 'daily' not in prefs and 'daily_modules' not in data,
                battle=False,ask_on_upgrade=mode=='pending')


def effective(root,data):
    prefs=load(root,data)
    result=dict(data)
    if 'daily' in prefs:result['daily_modules']=prefs['daily']
    if 'max_attempts' in prefs:result['max_attempts']=prefs['max_attempts']
    return result


def summary(root,data,prefs=None):
    if prefs is None:prefs=load(root,data)
    return dict(daily=prefs.get('daily',data.get('daily_modules','standard')),
                trust_rotation=rotation(root,data,prefs),
                mechanist=mechanist(root,data,prefs),
                base_plan=data.get('base_plan') or None,max_attempts=prefs.get('max_attempts',data.get('max_attempts',5)),
                trade_first=data.get('trade_first') is True,
                report=prefs.get('report','brief'),favorites=prefs.get('favorites',[]),
                activity_extra=bool(data.get('enable_event_toolbox_in_daily')),
                finite_currency=bool(data.get('enable_event_toolbox_in_daily') and data.get('allow_finite_event_currency')),
                activity_exchange=('auto' if data.get('auto_event_currency') is True else
                                   'finite' if data.get('allow_finite_event_currency') else
                                   'free' if data.get('enable_event_toolbox_in_daily') else 'off'),
                periodic_sss=bool(data.get('enable_sss_in_daily')),resources=data.get('resources',{}))


def experience(root,data,limit=3):
    """Read recent verified facts from this installation, never use them as execution inputs."""
    from ark_host.cooperation_v1 import read_message
    target=setup.read(root/'config/game_runtime_target_v1.json')
    folder=setup.local(root,'outputs/run_manifests')
    found=[]
    for p in sorted(folder.glob('daily-*.json'),reverse=True)[:12]:
        if p.resolve().parent!=folder:continue
        m=read_message(p)
        if (m.get('run_id')!=p.stem or not m.get('finished_at')
                or not re.fullmatch(r'run_daily_v\d+\.py --mode full',m.get('entrypoint') or '')):continue
        s=m.get('run_summary') or {}
        actual=s.get('game_runtime_target') or {}
        if (m.get('account_key')!=data['account_key'] or actual.get('package_verified') is not True or
                any(str(actual.get(k))!=str(target[k]) for k in ('package','created_timestamp','android_version'))):
            continue
        record=dict(run_id=p.stem,completed=m.get('business_complete') is True,
                    cleanup=m.get('cleanup_verified') is True)
        farm=(s.get('event') or {}).get('farm') or {}
        if (farm.get('status')=='completed' and type(farm.get('actual_runs')) is int and farm['actual_runs']>0
                and re.fullmatch(r'[A-Za-z0-9-]{2,18}',str(farm.get('stage') or ''))):
            record['farm']={'stage':farm['stage'],'runs':farm['actual_runs']}
        if (s.get('annihilation') or {}).get('status')=='skipped_weekly_complete':
            record['annihilation']='previously_verified_skip'
        if (s.get('event_signin_discovery') or {}).get('status')=='pending':
            record['signin']='previously_unverified'
        found.append(record)
        if len(found)>=limit:break
    return found


def stage_card(root,stage,layer='normal',change=None,*,apply=False):
    """One local suggestion per exact stage and layer. Never compiled into task inputs."""
    from contextlib import nullcontext
    from ark_host.cooperation_v1 import atomic_json
    from receiver_upgrade_v1 import maintenance_lock
    from unicodedata import normalize
    stage=normalize('NFKC',stage).upper().strip()
    if not re.fullmatch(r'[A-Z0-9]{1,12}(?:-[A-Z0-9]{1,12}){1,4}',stage) or layer not in ('normal','challenge','hard'):
        raise ValueError('请给出精确关号和 normal、challenge 或 hard 层')
    if apply and change is None:raise ValueError('未指定个人打法')
    with maintenance_lock() if apply else nullcontext():
        data,_,_=setup.configured(root=root)
        _,scope=location(root,data)
        file=setup.local(root,f'runtime_state/preferences/{scope}/stages/{stage}.{layer}.json')
        identity=dict(scope=scope,stage=stage,layer=layer,schema=1)
        def checked(value):
            if not isinstance(value,dict) or set(value)-{'idea','squad'}:
                raise ValueError('个人打法只收 idea 和可选 squad；不接受命令、授权或作业脚本')
            def valid(t,n):return isinstance(t,str) and t.isprintable() and t.strip() and len(t)<=n
            squad=value.get('squad',[])
            if (not valid(value.get('idea'),300) or not isinstance(squad,list) or len(squad)>12
                    or any(not valid(name,32) for name in squad) or len(set(squad))!=len(squad)):
                raise ValueError('idea 为 1–300 字单行说明，squad 最多 12 个不同的干员名')
            return value
        previous=None
        if file.exists():
            saved=setup.read(file)
            if any(saved.get(k)!=v for k,v in identity.items()):raise ValueError('个人打法归属不符，保留待核')
            previous=checked(saved['candidate'])
        result=dict(status='read_only',game_actions=0,stage=stage,layer=layer,
                    advisory_only=True,phase='candidate',candidate=previous)
        if change is None:return result
        result.update(status='preview',before=previous,candidate=checked(change))
        if apply and previous!=change:
            saved=dict(identity,candidate=change)
            atomic_json(file,saved)
            if setup.read(file)!=saved:raise ValueError('个人打法写后不一致，先核原件')
            result.update(status='saved')
        elif apply:result.update(status='unchanged')
        return result


def command(root,change=None,*,apply=False):
    from receiver_upgrade_v1 import maintenance_lock
    from ark_host.cooperation_v1 import atomic_json
    from contextlib import nullcontext
    if apply and change is None:raise ValueError('先提供要预览的修改')
    if change is not None and (not isinstance(change,dict) or not change):
        raise ValueError('偏好修改必须是非空对象')
    with maintenance_lock() if apply else nullcontext():
        setup.configured(root=root)
        original=setup.read(setup.bound_profile(root,setup.read(root/setup.BINDING)))
        previous=load(root,original)
        plan=dict(previous)
        if change is not None:
            validate({k:v for k,v in change.items() if v is not None},original)
            for k,v in change.items():
                if k not in ('daily','report','favorites','max_attempts','trust_rotation','mechanist'):raise ValueError('不支持的设置项')
                if v is None:plan.pop(k,None)
                else:plan[k]=v
            validate(plan,original)
        result=dict(status='read_only' if change is None else 'preview',game_actions=0,
                    before=summary(root,original,previous),effective=summary(root,original,plan))
        if apply and previous!=plan:
            path,scope=location(root,original)
            atomic_json(path,dict(scope=scope,schema=1,preferences=plan))
            if load(root,original)!=plan:raise ValueError('写后读取不一致，请核对偏好')
            result.update(status='saved')
        elif apply:result.update(status='unchanged')
        return result
