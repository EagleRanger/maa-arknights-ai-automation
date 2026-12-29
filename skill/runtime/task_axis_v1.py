"""One owner, revisioned changes at operation boundaries. No scheduler or game bootstrap."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse
from dataclasses import asdict
from errno import EACCES, EAGAIN, EDEADLK
from hashlib import sha256
import json
import os
import re
import time
from time import monotonic, sleep

from ark_modules.core import ReceiptStore

CN = timezone(timedelta(hours=8))
VERSION = 'ARK-AXIS-2.1'
STATE = 'task_axis.json'


def game_day():
    return str((datetime.now(CN) - timedelta(hours=4)).date())


@contextmanager
def exclusive(path):
    """A short, cross-process claim. The OS drops it even after a forced exit."""
    with Path(path).open('a+b') as guard:
        guard.seek(0)
        if os.name=='nt':
            import msvcrt
            until=monotonic()+10
            while True:
                try:
                    msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError as exc:
                    if exc.errno not in (EACCES,EAGAIN,EDEADLK) or monotonic()>=until:
                        raise
                    sleep(.01)
        else:
            import fcntl
            fcntl.flock(guard,fcntl.LOCK_EX)
        yield


def _sharing_retry(fn, *args):
    # Windows readers can briefly collide with an atomic replace; do not
    # make a read-only status query touch locks or create task files.
    for delay in (.004,.008,.016,.032,.064):
        try:
            return fn(*args)
        except PermissionError:
            if os.name!='nt':raise
            sleep(delay)
    return fn(*args)


@contextmanager
def transaction(path):
    # Serialize a short read/replace only. Never hold this over a game operation.
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(str(path)+'.lock'):
        store = ReceiptStore(path)
        row = _sharing_retry(store.load) or {}
        before = json.dumps(row, ensure_ascii=False)
        yield row
        if before != json.dumps(row, ensure_ascii=False):
            store.save(row)  # Only the final rename is retried; never replay a stale row.


def view(path):
    row = _sharing_retry(ReceiptStore(path).load)
    if not row:
        return None
    return dict(path=str(path), **{k:row.get(k) for k in (
        'version','run_id','controller_pid','source_run','goal','phase','revision','current','pending','paused',
        'problem','last','insert','hold_farm','priority','material','closed','unapplied','request_ack')})


def request(path, run_id, revision, message_id, action, target='', *, source):
    """The original executor translates explicit changes only. No arbitrary modules or inputs."""
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,96}', message_id) or not source.strip() or len(source)>256:
        raise ValueError('须使用原指令编号和来源')
    body = dict(action=action, target=target, source=source)
    with transaction(path) as s:
        if s.get('run_id')!=run_id or s.get('version')!=VERSION:
            raise ValueError('不是本轮任务')
        old = s['requests'].get(message_id)
        if old:
            if old['body']!=body: raise ValueError('同号内容冲突')
            return old
        if s['closed'] or s['day']!=game_day() or s['revision']!=revision:
            raise ValueError('已收口、跨日或版本已变，请重读原单')
        from tools.ark_cooperation_control import process_alive as owner_alive
        if owner_alive(s.get('controller_pid')) is not True:
            raise ValueError('原主轴未确认存活；先核原结果，不向失效宿主排队')
        if action not in ('first','material') and target:
            raise ValueError('只有 first 或 material 接受目标')
        if action=='material':
            if (s['goal']!='daily' or s['run_id']!=s['source_run'] or s['tail_started']
                    or not re.fullmatch(r'[0-9]{3,10}',target)):
                raise ValueError('只允许在当前标准日常的材料选择前调整本期材料 ID')
            previous=s.get('material') or {}
            if previous.get('id') and previous.get('status')=='requested':
                s['requests'][previous['id']]['state']='superseded'
            s['material']=dict(id=message_id,drop_id=target,status='requested')
        elif action=='first':
            # A preference is never permission to jump a dependency or a domain barrier.
            if target not in s['movable'] or target not in s['pending']:
                raise ValueError('只能提前本批尚未执行的活动关卡')
            s['priority']=target
        elif action in ('pause','resume'):
            s['paused']=action=='pause'
        elif action in ('hold-farm','unhold-farm') and not s['tail_started']:
            s['hold_farm']=action=='hold-farm'
        elif action=='cancel-insert' and (s['insert'] or {}).get('status')=='queued':
            s['requests'][s['insert']['id']]['state']='withdrawn'
            s['insert']=None
        elif action=='harvest' and not s['tail_started'] and s['insert'] is None:
            s['insert']=dict(id=message_id,status='queued')
        else:
            raise ValueError('不支持的变更、重复收取或已进入收尾')
        s['revision']+=1
        item=dict(body=body, revision=s['revision'], state='queued')
        s['requests'][message_id]=item
        return item


def choose(pending, priority, results):
    """Move only within consecutive layers of the same event; prerequisites stay first."""
    from ark_modules.core import meets_dependency
    first=pending[0]
    if not priority or first.module!='activity.stage':
        return first
    family=first.inputs.get('event')
    for step in pending:
        if (not family or step.module!='activity.stage' or step.inputs.get('event')!=family
                or step.inputs.get('kind','battle')!='battle'):
            break
        if step.key==priority and all(meets_dependency(results.get(k)) for k in step.requires):
            return step
    return first


def hint(status):
    return {'reconcile_effect':'只读核原提交，不重投',
            'recover_current_page':'保留同一宿主，复读当前页',
            'blocked':'核未提交原因和依赖，保留原授权',
            'partial':'仅核对缺项，不把末项成功当整单完成'}.get(status)


def process_alive(pid):
    """Only an explicitly absent owner may be replaced; never signal a Windows PID."""
    from tools.ark_cooperation_control import process_alive as probe
    return probe(pid) is not False


def _receipt_barrier(steps, previous):
    """Read the first unsettled durable mutation before considering new work."""
    from ark_modules.core import batch_disposition, meets_dependency
    from ark_modules.insertion_v1 import CATALOGUE
    by_key={step.key:step for step in steps}
    settled=[]
    for key,row in previous.items():
        if key not in by_key or CATALOGUE[by_key[key].module].read_only:
            continue
        status=row['status']
        disposition=batch_disposition(row)
        # Match Dispatcher reuse: a blocked result did not start, a proven
        # receipt is reused, and an unproved mutation becomes unknown.
        if status=='blocked' and disposition!='reconcile_effect':
            continue
        if disposition not in ('reconcile_effect','recover_current_page') and (
                meets_dependency(row) or status in ('failed','partial') and disposition=='continue_independent'):
            settled.append(key)
            continue
        required=set()
        def add(prerequisite):
            if prerequisite not in required:
                if not meets_dependency(previous.get(prerequisite)):
                    raise ValueError('原待核步骤的前置回执缺失；保留现场，不派发')
                required.add(prerequisite)
                for dependency in by_key[prerequisite].requires:
                    add(dependency)
        for sealed in (*settled,key):
            for prerequisite in by_key[sealed].requires:
                add(prerequisite)
        # A verified skip is a real prior outcome too. Present it before the
        # unknown, since the Dispatcher projects later skips as blocked.
        return [step for step in steps if step.key in required or step.key in settled]+[by_key[key]]
    return []


class Axis:
    def __init__(self, folder, run_id, source_run, goal, steps=(), *, deadline=None, resume=False):
        self.path=Path(folder)/STATE
        self.deadline=deadline
        self.run_id=run_id
        self.stack=[]
        self.recorded_effects=set()
        steps=tuple(steps)
        plan=sha256(json.dumps([asdict(step) for step in steps],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        with transaction(self.path) as s:
            if s:
                if not resume:
                    raise ValueError('原主轴已存在；先核上次实效，不重开旧单')
                known={step.key for step in steps}|{'base.harvest'}
                recorded={row.get('key') for row in s.get('history',())}
                persisted=(set(s.get('pending',()))|recorded|{s.get('current')})-{None}
                if (s.get('version')!=VERSION or s.get('run_id')!=run_id
                        or s.get('source_run')!=source_run or s.get('goal')!=goal
                        or s.get('closed') or s.get('day')!=game_day()
                        or not persisted <= known or s.get('axis_plan_sha256',plan)!=plan
                        or not s.get('axis_plan_sha256') and not (self.path.parent/'modules.json').is_file()):
                    raise ValueError('原主轴不是可接回的同批计划；先核原实效，不重开旧单')
                if process_alive(s.get('controller_pid')):
                    raise ValueError('原主轴控制器仍存活；不抢同一控制器')
                self.recorded_effects={r['key'] for r in s.get('history',())
                    if r.get('status') in ('succeeded','partial','failed','unknown','interrupted')
                    and r.get('key')!='base.harvest'}
                insert=s.get('insert') or {}
                if insert.get('status') not in (None,'queued','verified'):
                    if not steps or not self._read_harvest(s,insert):
                        raise ValueError('插单效果尚未核实；只读原回执，不重复派发或跳过')
                # Dispatcher persists a running mutating step before it calls the
                # worker.  On resume it will convert that receipt to unknown and
                # stop downstream dispatch, rather than replaying it.  Keep the
                # old current key as evidence; only the controller identity moves.
                s.update(controller_pid=os.getpid(),phase='recovered_boundary',
                         recovered_from=dict(pid=s.get('controller_pid'),current=s.get('current'),
                                             at=datetime.now(timezone.utc).isoformat()))
                return
            s.update(version=VERSION,run_id=run_id,source_run=source_run,day=game_day(),axis_plan_sha256=plan,
                     goal=goal,phase='ready',controller_pid=os.getpid(),current=None,
                     pending=[k.key for k in steps],revision=0,requests={},paused=False,problem=None,
                     last=None,insert=None,priority=None,hold_farm=False,closed=False,
                     tail_started=False,history=[],movable=[k.key for k in steps if k.module=='activity.stage'])

    def _read_harvest(self,state,insert):
        """Only the same module plan, after the previous owner has exited."""
        change=state['requests'].get(insert.get('id')) or {}
        if (insert.get('status')!='in_flight' or state.get('current')!='base.harvest'
                or not insert.get('visit_id') or change.get('state')!='observed'
                or (change.get('body') or {}).get('action')!='harvest'
                or insert.get('return_to') not in state['pending']):
            return False
        try:
            from evening_base_v1 import verified_axis_visit
            if not verified_axis_visit(self.path.parent/'axis_harvest',state):return False
        except (ImportError,OSError,ValueError,TypeError,AttributeError,KeyError):return False
        insert.update(status='verified',recovered=True)
        change['state']='verified'
        row=dict(key='base.harvest',status='verified',revision=insert['revision'],
                 returned_revision=state['revision'],recovered=True,evidence='axis_harvest/receipt.json')
        state['history'].append(row)
        state.update(last=row)
        return True

    @contextmanager
    def edit(self):
        with transaction(self.path) as s:
            if s.get('controller_pid')!=os.getpid() or s.get('run_id')!=self.run_id or s.get('closed'):
                raise ValueError('任务主轴身份已变化')
            yield s

    def record(self, key, status, *, reason=None, evidence=None):
        if not self.stack:raise RuntimeError('没有在途步骤，不接收迟到回报')
        current,started,revision=self.stack[-1]
        if current!=key:raise RuntimeError('当前步骤身份变化，保留现场对账')
        with self.edit() as s:
            if s.get('current')!=key:raise RuntimeError('本步已被接替，保留较新的进度')
            row=dict(key=key,status=status,elapsed_ms=round(1000*(time.monotonic()-started)),
                     revision=revision,returned_revision=s['revision'],evidence=evidence)
            s['history'].append(row)
            s.update(last=row,current=self.stack[-2][0] if len(self.stack)>1 else None,phase='boundary')
            if reason:
                s['problem']=dict(step=key,reason=reason)
            if key=='base.harvest' and (s.get('insert') or {}).get('status')=='in_flight':
                s['insert']['status']=status
                s['requests'][s['insert']['id']]['state']=status
        self.stack.pop()  # Only a matching, durably recorded return consumes the reservation.

    def enter(self, name, *, pending=None, results=None, can_visit=None, tail=False):
        """No mailbox check between a decision and its reservation: both use one lock."""
        while True:
            insert=False
            with self.edit() as s:
                if self.deadline and datetime.now(timezone.utc)>=self.deadline:
                    raise TimeoutError('原任务截止；不再派发')
                for mid,item in s['requests'].items():
                    if item['state']=='queued':
                        item.update(state='observed',at=name)
                        s['request_ack']=dict(id=mid,revision=item['revision'],at=name)
                if s['paused']:
                    s.update(phase='paused',current=None)
                    if s['day']!=game_day():raise TimeoutError('暂停已跨游戏日')
                else:
                    step=choose(pending,s['priority'],results) if pending else None
                    key=step.key if step else name
                    extra=s['insert'] or {}
                    insert=bool(can_visit and extra.get('status')=='queued')
                    if insert:
                        extra.update(status='in_flight',return_to=key,revision=s['revision'],
                                     visit_id=os.urandom(16).hex())
                        key='base.harvest'
                    else:
                        if step:
                            s['pending']=[r.key for r in pending if r.key!=key]
                            if key==s['priority']:
                                s['priority']=None
                                for change in reversed(list(s['requests'].values())):
                                    if change['body']['action']=='first' and change['body']['target']==key:
                                        change.update(state='selected',at=key)
                                        if change['revision']==s['request_ack']['revision']:
                                            s['request_ack']['selected']=key
                                        break
                        if tail or (step and step.module in ('daily.collect','daily.exit_tail')):
                            s['tail_started']=True
                    s.update(phase='executing',current=key)
                    self.stack.append((key,time.monotonic(),s['revision']))
                    if not insert:return step,s['hold_farm']
            if insert:
                try:
                    proof=can_visit(self.path.parent/'axis_harvest')
                except BaseException:
                    self.record('base.harvest','unknown',reason=hint('reconcile_effect'))
                    raise
                ok=proof.get('ok') is True and proof.get('returned_home') is True
                self.record('base.harvest','verified' if ok else 'unverified',
                            reason=None if ok else hint('recover_current_page'),
                            evidence='axis_harvest/receipt.json')
                if not ok:raise RuntimeError('插单后未核实首页，交回原执行端')
                # A change can arrive during the visit. Pick again, never resume a saved index.
            else:
                time.sleep(1)

    def choose_material(self, event, tip, select):
        """Narrow the existing, fresh candidate list. Never invent a map or cost."""
        from event_availability_v12 import exact_name
        with self.edit() as state:
            change=state.get('material')
            if change is None:return select(event,tip)
            story=[s for s in (tip or {}).get('active_side_stories',[])
                   if exact_name(s.get('name'))==exact_name(event.get('name'))]
            if len(story)==1:
                stages=[s for s in story[0].get('stages',[]) if str(s.get('drop_id'))==change['drop_id']]
                if not stages and change['drop_id']=='30012' and any(
                        s.get('display')==event.get('rock_normal_stage') and s.get('internal')
                        for s in event.get('stages',[]) if s.get('display')):
                    stages=[dict(stage=event['rock_normal_stage'],drop_id='30012',drop='固源岩',
                                 inventory=((tip.get('depot') or {}).get('counts') or {}).get('30012'))]
                scoped=dict(tip,active_side_stories=[dict(story[0],stages=stages)])
                selected=select(dict(event,rock_normal_stage=None),scoped) if stages else None
            else:selected=None
            ok=bool(selected and str(selected.get('drop_id'))==change['drop_id']
                    and selected.get('stage') and (tip.get('depot') or {}).get('fresh') is True)
            change.update(status='selected' if ok else 'unavailable',
                          event=event.get('name'),stage=selected['stage'] if ok else None)
            state['requests'][change['id']].update(state=change['status'],at='material_selection')
            if not ok:state['problem']=dict(step='material_selection',reason='本期未核实可刷的指定材料；不改刷其他关')
            return selected if ok else None

    def order(self, steps, results, can_visit):
        from ark_modules.core import batch_disposition
        pending=list(steps)
        # Dispatcher validates this journal before it opens the ordering
        # generator. Its results starts empty even when it has durable work.
        previous=(ReceiptStore(self.path.parent/'modules.json').load() or {}).get('steps',{})
        if self.recorded_effects:
            from ark_modules.insertion_v1 import CATALOGUE
            for step in steps:
                if step.key not in self.recorded_effects or CATALOGUE[step.module].read_only:continue
                # The dispatcher can reuse a durable result or reconcile a
                # running one. Missing/blocked would instead start work again.
                if (previous.get(step.key) or {}).get('status') in (None,'blocked'):
                    raise ValueError('原步骤回执缺失或冲突，只核原账，不重新执行：'+step.key)
        barrier=_receipt_barrier(pending,previous)
        if barrier:
            pending=barrier+[step for step in pending if step not in barrier]
        while pending:
            if barrier or any(batch_disposition(r) in ('reconcile_effect','recover_current_page')
                              for r in results.values()):
                # This is receipt readback / blocked projection, not a safe
                # game action boundary. Do not consume priorities, pause the
                # readback, mark tail started, or visit free collection.
                step=pending[0]
                with self.edit() as s:
                    s.update(phase='receipt_readback',current=step.key)
                    self.stack.append((step.key,time.monotonic(),s['revision']))
            else:
                step,self.hold_farm=self.enter(pending[0].key,pending=pending,results=results,
                                               can_visit=can_visit)
            pending.remove(step)
            yield step
            row=results[step.key]
            reason=None if row.data.get('blocked_by') else hint(batch_disposition(row)) or hint(row.status)
            self.record(step.key,row.status,reason=reason,
                        evidence=row.data.get('audit'))

    def finish(self, disposition, *, facts=None):
        with self.edit() as s:
            if self.stack:
                s['problem']=dict(step=self.stack[-1][0],reason=hint('reconcile_effect'))
            missed=[k for k,v in s['requests'].items() if v['state']=='queued']
            if (s['insert'] or {}).get('status')=='queued':
                missed.append(s['insert']['id'])
            if (s.get('material') or {}).get('status') not in (None,'selected'):
                missed.append(s['material']['id'])
            s.update(closed=True,phase=disposition,unapplied=sorted(set(missed)),facts=facts or {})
            return dict(version=VERSION,path=str(self.path),revision=s['revision'],phase=disposition,
                        problem=s['problem'],unapplied=s['unapplied'],insert=s['insert'])


def verified_free_collection(note):
    return (isinstance(note,dict) and note.get('complete') is True and note.get('home_verified') is True
            and not any(note.get(k) for k in ('pending_panel_action','new_queues','operator_assignment_taps','drone_taps')))


def harvest(app, run_id, folder):
    """Only the existing free-collection implementation may handle a live insertion."""
    from evening_base_v1 import visit
    attention=app._RUN_SUMMARY.get('page_attention') or {}
    if (attention and attention.get('blocks_daily') is not False) or app._maa_task_queue_running() is not False:
        return {'ok':False}
    if app.goto_main_menu() is not True:return {'ok':False}
    row=visit(app,folder,owner_id=run_id,from_rogue=False)
    seen=row.get('observed') or {}
    home=seen.get('returned_home') is True and not seen.get('pending') and verified_free_collection(row.get('collection'))
    return dict(row,returned_home=bool(home and row.get('owner')==run_id
                and row.get('status')=='verified' and row.get('harvest_verified') is True))


@contextmanager
def daily(app, engine, folder, run_id, *, visit_free=None):
    """Hook the final composed consumers, not a second copy of the daily recipe."""
    from contextlib import ExitStack
    from functools import wraps
    from unittest.mock import patch
    from daily_execution_vector_v1 import HOOKS, KEY
    original=engine.run_scope

    def run(port):
        axis=Axis(folder,run_id,run_id,'daily')
        def wrap(fn, phase):
            @wraps(fn)
            def at_boundary(*args,**kwargs):
                safe=phase in ('weekly','security','tail') and not axis.stack
                visit=(lambda dest: (visit_free or harvest)(port,run_id,dest)) if safe else None
                _,hold=axis.enter(phase,can_visit=visit,tail=phase=='tail')
                # The legacy worker is also used for one mandatory mission replay.
                # It is not a discretionary farming step.
                material_run=phase in ('activity.farm','resource.farm') and not any(
                    k=='activity.tasks' for k,_,_ in axis.stack)
                if material_run:
                    change=view(axis.path).get('material')
                    stage=kwargs.get('stage_code',args[0] if args else None)
                    if change and (phase!='activity.farm' or change['status']!='selected'
                                   or change.get('stage')!=stage):
                        port._RUN_SUMMARY['task_dispatch_restriction']=dict(
                            reason='当前材料选择已变或不可用，按原单重新选择；未提交旧关',
                            battle_dispatched=False,scope=phase,material=change)
                        axis.record(phase,'held_before_action')
                        return False
                if hold and material_run:
                    port._RUN_SUMMARY['task_dispatch_restriction']=dict(
                        reason='用户已暂停未启动的材料刷取',battle_dispatched=False,scope=phase)
                    axis.record(phase,'held_before_action')
                    return False
                try:
                    value=fn(*args,**kwargs)
                except BaseException:
                    axis.record(phase,'interrupted',reason=hint('reconcile_effect'))
                    raise
                # Only the existing execution vector may certify a daily outcome.
                axis.record(phase,'returned' if value is not False else 'incomplete')
                return value
            return at_boundary

        ok=False
        try:
            with ExitStack() as hooks:
                import event_availability_v12 as catalog
                select=catalog.choose_activity_material
                def next_material():
                    snapshot=view(axis.path)
                    if not snapshot or snapshot.get('run_id')!=run_id:raise ValueError('主轴身份变化')
                    return snapshot.get('material') or {}
                hooks.enter_context(patch.object(port,'_axis_material_change',next_material,create=True))
                hooks.enter_context(patch.object(catalog,'choose_activity_material',
                    lambda event,tip:axis.choose_material(event,tip,select)))
                for name,phase in {**HOOKS,'mode_event':'activity.farm','mode_resource':'resource.farm',
                                   'mode_event_rerun_tasks':'activity.tasks','mode_event_first_clear':'activity.tasks',
                                   'clear_event_stage':'activity.stage','mode_daily':'maa.queue'}.items():
                    fn=getattr(port,name,None)
                    if callable(fn):
                        hooks.enter_context(patch.object(port,name,wrap(fn,phase)))
                ok=original(port)
        finally:
            v=port._RUN_SUMMARY.get(KEY) or {}
            facts={k:r.get('status') for k,r in v.get('steps',{}).items()}
            end=axis.finish('returned' if ok else 'review',facts=facts)
            port._RUN_SUMMARY['task_axis']=end
        if end['unapplied'] or (end['insert'] and end['insert']['status']!='verified'):
            port._RUN_SUMMARY['task_dispatch_restriction']=dict(
                reason='插单未能在本轮安全接回，核主轴原回执',scope='task_axis')
            return False
        return ok

    with patch.object(engine,'run_scope',run):
        yield



def main():
    parser=argparse.ArgumentParser(description='只读原任务或递交边界变更，不启动游戏')
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--run-id')
    parser.add_argument('--revision',type=int)
    parser.add_argument('--id')
    parser.add_argument('--source')
    parser.add_argument('--action',choices=('pause','resume','first','material','harvest','cancel-insert','hold-farm','unhold-farm'))
    parser.add_argument('--target',default='')
    a=parser.parse_args()
    root=Path(__file__).resolve().parent/'outputs'
    path=a.state.resolve(strict=True)
    if path.name!=STATE or not path.is_relative_to(root.resolve()):
        parser.error('只接受本项目原单主轴')
    if a.action:
        if not (a.run_id and a.id and a.source and a.revision is not None):
            parser.error('缺少原任务号、原指令标识、来源或当前修订')
        result=request(path,a.run_id,a.revision,a.id,a.action,a.target,source=a.source)
    else:
        result=view(path)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    main()
