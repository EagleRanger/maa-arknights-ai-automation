"""One player goal, with an explicit distinction between one-off and saved goals."""
import json
from pathlib import Path
import importlib.util
from functools import lru_cache

ROOT=Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def selector():
    path=ROOT.parent/'scripts/select_module_presets.py'
    spec=importlib.util.spec_from_file_location('local_module_presets',path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    return m

def resolve(v):
    name=v.get('operator');branch=v.get('module') or v.get('branch')
    level=v.get('target_level',1)
    if not isinstance(name,str) or not name.strip() or type(level)!=int or not 1<=level<=3:
        raise ValueError('需指定干员；不写目标等级默认为一阶')
    hits=[g for g in selector().library() if g['name']==name and (not branch or g['branch']==branch)]
    if len(hits)==1:
        g=hits[0]
        if v.get('module_title') not in (None,g['module_title']):raise ValueError('模组名称与分支不一致')
        return dict(name=name,branch=g['branch'],module_title=g['module_title'],target_level=level)
    import re
    if not isinstance(branch,str) or not re.fullmatch(r'[A-Z0-9]{2,6}-[A-ZΔ]',branch) or not v.get('module_title'):
        raise ValueError('无法唯一确定模组；请给出干员、具名分支和游戏中的模组名')
    return dict(name=name,branch=branch,module_title=v['module_title'],target_level=level)

def route(v):
    if 'mission_supply' in v:
        task,values=route({k:x for k,x in v.items() if k!='mission_supply'})
        from module_mission_supply_v1 import checked_policy
        values=dict(values,mission_supply=v['mission_supply']);checked_policy(task,values)
        return task,values
    if v.get('action')=='inspect' or v.get('scope')=='all' or 'operators' in v or 'targets' in v:
        allowed={'operator','operators','targets','action','scope','target_level','max_operators','prepare','include_missions','preset'}
        if 'targets' in v and ('operators' in v or 'operator' in v or 'scope' in v or v.get('action')=='inspect'):
            raise ValueError('逐人模组目标不能与全账号、另一份名单或只读盘点混用')
        if 'operators' in v and ('scope' in v or 'operator' in v):
            raise ValueError('点名批量不能和全账号或单人混用')
        if set(v)-allowed or ('scope' in v and v['scope']!='all') or ('operator' in v and 'scope' in v):
            raise ValueError('账号盘点或批量需要清楚的目标范围')
        audit=v.get('action')=='inspect'
        if (not audit and v.get('action','develop')!='develop' or
                audit and any(k in v for k in ('prepare','include_missions','target_level','max_operators'))):
            raise ValueError('盘点只读，不附带培养、数量、战斗或消费')
        data={k:val for k,val in v.items() if k not in ('action','scope')}
        return ('module.audit' if audit else 'module.bulk'),data
    if set(v)-{'action','operator','module','branch','module_title','target_level','client','uid','include_missions','mission_job','prepare','char_id'}:
        raise ValueError('未知模组参数')
    if 'module' in v and 'branch' in v and v['module']!=v['branch']:raise ValueError('分支冲突')
    action=v.get('action','develop' if 'operator' in v else 'list')
    if action in ('list','inspect','next'):
        if action=='list':
            from operator_account_progress_v1 import CHAR
            if (set(v)-{'action','operator','client','uid','char_id'} or ('client' in v)!=('uid' in v)
                    or any(not isinstance(v[k],str) or not v[k].strip() for k in ('operator','client','uid','char_id') if k in v)
                    or 'char_id' in v and not CHAR.fullmatch(v['char_id'])):
                raise ValueError('查询只接受干员名，或成对提供客户端与账号 UID')
            return 'module.list',{k:val for k,val in v.items() if k!='action'}
        if set(v)-{'action'}:raise ValueError('队列下一项不接收点名参数')
        return ('operator.modules' if action=='next' else 'module.list'),{}
    if action not in ('add','develop'):raise ValueError('模组动作：list、add、next、develop')
    if 'char_id' in v:raise ValueError('char_id 仅供只读账号数据库查询')
    if action=='develop':
        name=v.get('operator');branch=v.get('module') or v.get('branch')
        if not isinstance(name,str) or not name.strip():raise ValueError('请指定干员')
        if 'client' in v or 'uid' in v:raise ValueError('点名培养只使用实际账号')
        hits=[g for g in selector().library() if g['name']==name and (not branch or g['branch']==branch)
              and (not v.get('module_title') or g['module_title']==v['module_title'])]
        # A no-branch request requires account-aware choice and a sibling check;
        # it must not turn the public example directly into spending authority.
        if (not branch and not v.get('module_title')) or (len(hits)!=1 and not (branch and v.get('module_title'))):
            return 'module.resolve',{'operator':name,'target_level':v.get('target_level',1),
                    **({'branch':branch} if branch else {}),
                    **{k:v[k] for k in ('module_title','prepare','include_missions','mission_job') if k in v}}
    goal=resolve(v)
    if action=='develop':
        if 'client' in v or 'uid' in v:raise ValueError('单项执行按当前实测账号，不使用传入账号')
        for k in ('include_missions','mission_job','prepare'):
            if k in v:goal[k]=v[k]
        return 'module.one',goal
    if any(k in v for k in ('include_missions','mission_job','prepare')):raise ValueError('加入清单不执行任务或培养')
    return 'module.add',dict(goal=goal,client=v.get('client'),uid=v.get('uid'))

def offline(root,task,v):
    from operator_module_queue_v1 import overview
    if task=='module.list':
        from account_progress_v1 import AccountProgress,account
        from operator_account_progress_v1 import read_operator_progress
        profile=root/'runtime_state/operator_development_plan.json'
        cfg=json.loads(profile.read_text('utf-8-sig')) if profile.exists() else {}
        identity=account(v['client'],v['uid']) if 'client' in v else cfg.get('account')
        progress=(read_operator_progress(AccountProgress(root/'runtime_state/accounts',identity),
                                         name=v.get('operator'),char_id=v.get('char_id'))
                  if identity else dict(status='account_required',detail='指定 --inputs 的 client 和 uid，或先绑定本人培养计划'))
        return dict(queue=overview(root) if identity==cfg.get('account') else [],
                    available=[dict(operator=g['name'],branch=g['branch'],title=g['module_title'],
                                    source_jobs=g.get('source_jobs',[]))
                               for g in selector().library() if not v.get('operator') or v['operator']==g['name']],
                    operator_progress=progress,game_actions=0)
    path=root/'runtime_state/operator_development_plan.json'
    account=json.loads(path.read_text('utf-8-sig')).get('account',{}) if path.exists() else {}
    g=v['goal']
    added=selector().merge(root,[g],v.get('client') or account.get('client'),v.get('uid') or account.get('uid'))
    return dict(status='added' if added else 'already_listed',goal=g,game_actions=0)
