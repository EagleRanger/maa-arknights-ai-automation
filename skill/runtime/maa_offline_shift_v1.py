"""Reconcile completed rooms before recovering an interrupted 333 shift."""
from pathlib import Path
import hashlib
import json
import uuid

from ark_host.cooperation_v1 import atomic_json

ROOMS={'Mfg':'manufacture','Trade':'trading','Dorm':'dormitory','Control':'control',
       'Power':'power','Reception':'meeting','Office':'hire','Recycle':'recycle'}
REQUIRED={f'{room}:{i}' for room,count in
          (('Mfg',3),('Trade',3),('Dorm',4),('Control',1),('Power',3),('Reception',1),('Office',1))
          for i in range(count)}


def check_plan(summary):
    p=Path(summary['config'])
    raw=p.read_bytes()
    if (summary.get('config_readback') is not True or not p.is_absolute()
            or hashlib.sha256(raw).hexdigest().upper()!=summary.get('config_sha256')):
        raise ValueError('基建计划或指纹变化')
    payload=json.loads(raw)
    from daily_base_333_verified_execution_v1 import expected_products
    products=expected_products(payload)
    if {f'{k}:{i}':v for (k,i),v in products.items()}!=summary['expected_products']:
        raise ValueError('原生产目标不符')
    return p,payload,products


def read_effect(app,since,expected,config,pid,tid):
    from daily_base_333_verified_execution_v5 import verify_from_files,drone_log_for_queue
    log=Path(app.MAA_LOG)
    paths=[log.with_name('asst.bak.log'),log]
    receipt=verify_from_files(paths,since,expected,config)
    src=receipt['evidence_source']
    if (src['process_id']!=str(pid) or not src.get('task_identity') or src['task_identity'][1]!=tid
            or not receipt.get('config_loaded')):
        raise ValueError('不能跨队列借用基建回执')
    return receipt,drone_log_for_queue(paths,since)


def remaining_rooms(payload,first):
    """Keep indices, never reassign rooms or use drones a second time."""
    plan,=payload['plans']
    already=set(first.get('rotation_confirmations') or [])
    if not plan.get('rooms'):raise ValueError('缺少排班房间')
    for kind,key in ROOMS.items():
        for index,room in enumerate(plan['rooms'].get(key,[])):
            label=f'{kind}:{index}'
            if label in already:
                if kind in ('Mfg','Trade') and not first['product_receipts'].get(label,{}).get('ok'):
                    raise ValueError('已轮班但产品未确认，不能重复调人')
                room['skip']=True
    for room in plan['rooms'].get('processing',[]):room['skip']=True
    plan['drones']={'enable':False}
    return REQUIRED<=already and first['products_verified'] and (
        not plan['rooms'].get('recycle') or 'Recycle:0' in already)


def combine(first,second):
    if not first.get('config_loaded') or not second.get('task_chain_completed'):
        raise ValueError('原方案或收尾未验收')
    confirmed=set(first['rotation_confirmations'])|set(second.get('rotation_confirmations',[]))
    products=dict(first['product_receipts'])
    products.update(second.get('product_receipts',{}))
    want={r for r in REQUIRED if r.startswith(('Trade:','Mfg:'))}
    if not REQUIRED<=confirmed or set(products)!=want or not all(v.get('ok') is True for v in products.values()):
        raise ValueError('仍有生产房或轮班未验收')
    return dict(status='applied_verified',reason='same_plan_shift_and_recovered_tail',
                products_verified=True,operator_rotation_verified=True,task_chain_completed=True,
                config_loaded=True,product_receipts=products,rotation_confirmations=sorted(confirmed),
                original=first,recovery=second)


class Shift:
    def __init__(self, app, signals):
        self.app=app
        self.base=app._RUN_SUMMARY['base_333']
        path,plan,self.expected=check_plan(self.base)
        self.original=path
        pid,_,tid=signals.offline
        self.first,self.drone_log=read_effect(app,signals.since,self.expected,path,pid,tid)
        self.finish_only=remaining_rooms(plan,self.first)
        self.plan=None
        if not self.finish_only:
            self.plan=Path(app.OUTPUT_DIR).resolve()/'maa_config_backups'/('remaining_'+uuid.uuid4().hex+'.json')
            atomic_json(self.plan,plan)
            self.hash=hashlib.sha256(self.plan.read_bytes()).hexdigest()

    def configure(self,cfg):
        from ark_modules.exit_tail import collection_config
        row,=[r for r in self.app._task_queue(cfg) if r.get('TaskType')=='Infrast']
        if (row.get('Mode')!='Custom' or row.get('PlanSelect')!=0
                or Path(row.get('Filename','')).resolve()!=self.original):
            raise ValueError('MAA 当前方案已变更，不覆盖')
        if self.finish_only:
            modified=collection_config(self.app,cfg,{'Infrast'})
            only,=[r for r in self.app._task_queue(modified) if r['TaskType']=='Infrast']
            row.update(only)
        else:
            if hashlib.sha256(self.plan.read_bytes()).hexdigest()!=self.hash:raise ValueError('补班方案改变')
            row.update(Filename=str(self.plan),UsesOfDrones='_NotUse',ContinueTraining=False,
                       OriginiumShardAutoReplenishment=False)
            for room in row['RoomList']:
                if room.get('Room') not in ROOMS:room['IsEnabled']=False

    def finish(self, signals):
        """After the temporary config is restored, require independent effect and final-chain evidence."""
        app=self.app
        check_plan(self.base)
        cfg=json.loads((Path(app.MAA_CONFIG)/'gui.new.json').read_text('utf-8-sig'))
        row,=[r for r in app._task_queue(cfg) if r.get('TaskType')=='Infrast']
        if (row.get('Mode')!='Custom' or row.get('PlanSelect')!=0 or
                Path(row['Filename']).resolve()!=self.original or 'Infrast' not in signals.completed):
            raise ValueError('收尾未完成或原计划未还原')
        if self.finish_only:
            second=dict(task_chain_completed=True,source='collection_only',task_identity=signals.identities['Infrast'])
        else:
            if hashlib.sha256(self.plan.read_bytes()).hexdigest()!=self.hash:raise ValueError('补班方案变化')
            pid,_,tid=signals.identities['Infrast']
            second,_=read_effect(app,signals.since,self.expected,self.plan,pid,tid)
        result=combine(self.first,second)
        self.base.update(execution_receipt=result,status='applied_verified',
                         post_run_plan_select=0,post_run_config_stable=True)
        usage=app._RUN_SUMMARY.get('base_333_drone_usage') or {}
        before=usage.get('before') or {}
        if not before.get('verified'):return
        # Only read this after the missing tasks are finished, never during a disconnect.
        from daily_base_333_drones_v1 import open_base,observe,verify_usage
        try:
            if not open_base(app):raise ValueError('无人机复核页未确认')
            after=observe(app,'offline_shift_after')
            app._RUN_SUMMARY['base_333_drone_usage']=verify_usage(before,after,self.drone_log)
        finally:
            if app.goto_main_menu() is not True:raise ValueError('收尾未返回首页')
