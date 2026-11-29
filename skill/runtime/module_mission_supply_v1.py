"""Optional one-bottle restore, bound to one account, operator, branch and exact mission.

No global medicine setting is modified. A submitted or uncertain intent spends the budget.
"""
from pathlib import Path
import json,re

def checked_policy(task,inputs):
    from account_progress_v1 import account
    policy=inputs.get('mission_supply')
    if (task not in ('module.bulk','module.one','module.resolve') or inputs.get('include_missions') is not True
            or not isinstance(policy,dict) or set(policy)!={'account','operator','branch','stage','max_potions','request_id'}
            or type(policy['max_potions']) is not int or policy['max_potions']!=1
            or not isinstance(policy['account'],dict) or set(policy['account'])!={'client','uid'}
            or not isinstance(policy['request_id'],str) or not re.fullmatch('[A-Za-z0-9_-]{8,80}',policy['request_id'])
            or not isinstance(policy['stage'],str) or not re.fullmatch('[A-Z0-9]+(?:-[A-Z0-9]+)*-[0-9]+',policy['stage'])):
        raise ValueError('一瓶理智药须明确本次授权编号、本人账号、具名干员分支和任务关卡')
    names=inputs.get('targets') if task=='module.bulk' else [dict(operator=inputs.get('operator') or inputs.get('name'),
                                                                  branch=inputs.get('branch') or inputs.get('module'))]
    if not isinstance(names,list) or not any(isinstance(r,dict) and r.get('operator')==policy['operator']
            and r.get('branch')==policy['branch'] and r.get('branch') for r in names):
        raise ValueError('单瓶预算只适用于清单中显式点名的干员与分支')
    return dict(policy,account=account(**policy['account']),allow_originium=False)

