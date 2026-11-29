"""Account-bound complete MAA roster. No module or paradox state is implied by OperBox."""
import json
import time
from pathlib import Path
from uuid import uuid4


def box_from_callbacks(events,taskid):
    valid=[]
    for msg in events:
        env=msg.get('details') or {}
        if (msg.get('msg')!=20003 or env.get('what')!='OperBoxInfo' or env.get('taskchain')!='OperBox'
                or env.get('taskid',taskid)!=taskid):continue
        row=env.get('details') or {}
        if row.get('done') is True:valid.append(row)
    if not valid:raise ValueError('没有 OperBox 完整识别回调；不使用旧账号缓存')
    final=valid[-1];ops=final.get('own_opers')
    if not isinstance(ops,list) or not ops:raise ValueError('干员名单缺失或为空')
    if any(not isinstance(x,dict) or x.get('own') is not True or not x.get('id') or not x.get('name') or
           type(x.get('elite')) is not int or not 0<=x['elite']<=2 or
           type(x.get('level')) is not int or not 1<=x['level']<=90 for x in ops):
        raise ValueError('干员识别存在无效练度，不能按全名单处理')
    ids={x['id'] for x in ops}
    if len(ids)!=len(ops):raise ValueError('干员名单身份重复')
    all_ops=final.get('all_opers')
    if all_ops:
        details=[x for x in all_ops if x.get('own') is True]
        owned={x['id']:x for x in details}
        if len(owned)!=len(details):raise ValueError('持有标记身份重复')
        if not ids<=owned.keys():raise ValueError('练度明细与持有标记冲突')
        # Some alternate forms and robots appear only in all_opers. Ownership
        # is still known; their elite/level is NOT zero or their base form's.
        return [*ops,*(dict(id=k,name=x['name'],own=True,elite=None,level=None,
                     rarity=x.get('rarity'),detail_status='missing_native_level')
                     for k,x in owned.items() if k not in ids)]
    return ops


def remember_for_discovery(app,box):
    """Same-owner shortlist only, never a resource, level, or completion check."""
    if (getattr(app,'_RUN_MUTEX_HANDLE',None) and box.get('account',{}).get('client')==getattr(app,'PKG',None)
            and box.get('identity_evidence')
            and box.get('own_opers') and box.get('evidence')):
        app._receiver_box_shortlist=(app._RUN_MUTEX_HANDLE,app.PKG,getattr(app,'DEVICE',None),time.monotonic(),box)
    return box


def discovery_box(app,out,*,timeout=360):
    cached=getattr(app,'_receiver_box_shortlist',None)
    if cached and cached[:3]==(app._RUN_MUTEX_HANDLE,app.PKG,getattr(app,'DEVICE',None)) and 0<=time.monotonic()-cached[3]<1800:
        # Only to identify map candidates; selection/clearance always uses live UI.
        if app._maa_task_queue_running() is not False:raise ValueError('设备仍有在运行的队列')
        return dict(cached[4],source='same_owner_verified_shortlist')
    return fresh_box(app,out,timeout=timeout)


def fresh_box(app,out,*,timeout=360):
    from maa_utility_custom_v1 import _submit
    from operator_home_labels_v1 import observe_account
    from operator_training_return_v1 import return_home
    def home():
        return app.goto_main_menu() if getattr(app.goto_main_menu,'_operator_domain_home',False) is True else return_home(app,app.goto_main_menu)
    if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False or not home():
        raise ValueError('本次账号或设备未就绪')
    identity,before=observe_account(app)
    if not identity:raise ValueError('未确认扫描前的账号')
    out=Path(out)/('box_'+uuid4().hex)
    if not 0<float(timeout)<=3600:raise ValueError('扫描时间无效')
    native=_submit(app,'OperBox',{},'owned_operator_inventory',out,timeout=min(360,timeout))
    if native.get('status')!='native_completed_effect_pending' or native.get('timed_out'):
        raise RuntimeError('MAA 干员扫描未完成')
    path=Path(native['callbacks'])
    ops=box_from_callbacks(json.loads(path.read_text('utf8')),native['taskid'])
    # OperBox normally ends on its scrolled roster, not on the home page.
    if app._maa_task_queue_running() is not False or not home():
        raise ValueError('扫描结束后未返回账号首页')
    after,frames=observe_account(app)
    if identity!=after:raise ValueError('扫描前后账号不一致')
    from operator_account_progress_v1 import record_box,store_for
    box=dict(account=identity,identity_evidence=[*before,*frames],own_opers=ops,evidence=str(path))
    try:box['operator_progress']=record_box(store_for(app,identity),box)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        # A persistence failure is not a failed live scan, and must not make
        # threshold effect readback re-submit. Keep the real Box and report it.
        box['operator_progress_error']=str(exc)
    return remember_for_discovery(app,box)
