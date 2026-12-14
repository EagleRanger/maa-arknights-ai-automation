"""Final collections scoped to a business operation. Observe the base badge on every pass."""
from dataclasses import asdict
from pathlib import Path
import re


def collect(app, output, context, operation_id, *, owns_control, clock):
    from ark_modules.core import ReceiptStore
    from ark_modules.exit_tail import ExitTail
    from base_todo_signal_v1 import observe_home
    from daily_base_notifications_v3 import collect as notifications
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',operation_id):raise ValueError('invalid collection operation identity')
    out=Path(output)/'after_operation'/operation_id
    sink=ReceiptStore(out/'result.json');old=sink.load() or {};ctx=asdict(context)
    if old and old.get('context')!=ctx:raise ValueError('补领回执不属于当前任务，不复用')
    if old and not old.get('result') and (old.get('in_flight') or 'settled' not in old):
        return dict(status='unknown',needs_reconciliation=True,next='reconcile_effect',
                    settled=old.get('settled',{}),in_flight=old.get('in_flight'),reason='有未结清的补领提交，不重复派发')
    prev=old.get('result') or old.get('settled') or {};settled=dict(prev)
    if prev.get('needs_reconciliation'):return prev
    worker=ExitTail(app,out,context,owns_control=owns_control,clock=clock)
    if not worker.available():return dict(status='blocked',reason='控制权、队列或截止不允许收取')
    def journal(part):
        sink.save(dict(context=ctx,status='running',in_flight=part,settled=settled))
    def native(key,chains):
        previous=prev.get(key) or {}
        if previous.get('status')=='succeeded' and previous.get('evidence'):
            return previous
        if previous and not (previous.get('data') or {}).get('before_action'):
            return previous  # no evidence of non-submission: never repeat a collection speculatively
        if not worker.available():return dict(status='blocked',data={'before_action':True})
        journal(key)
        row=asdict(worker.collect(chains,key))
        settled[key]=row;journal(None)
        return row
    initial=native('collection',('Recruit',))
    if (initial.get('data') or {}).get('next')=='recover_current_page':
        result=dict(status='partial',collection=initial,operation_id=operation_id,
                    next='recover_current_page',before_action=True)
        sink.save(dict(context=ctx,result=result));return result
    if initial.get('status') in ('unknown','interrupted'):
        result=dict(status='unknown',collection=initial,next='reconcile_effect',needs_reconciliation=True)
        sink.save(dict(context=ctx,result=result));return result
    if not worker.available():signal=dict(status='unknown',evidence=[])
    else:signal=observe_home(app)
    before=prev.get('notifications') or {}
    if not worker.available():
        note=dict(complete=False,reason='queue_not_idle')
    elif before.get('complete') is False and any(s.get('actions') for s in before.get('steps',[])):
        note=dict(before,needs_reconciliation=True)  # uncertain game input, do not claim twice
    elif signal['status']=='clear':
        note=dict(complete=True,reason='home_badge_absent_verified',home_verified=True,actions=[])
    else:
        journal('notifications')
        if signal.get('status')=='pending' and signal.get('entry'):
            from unittest.mock import patch
            with patch.object(app,'_base_closeout_observation',signal,create=True):note=notifications(app)
        else:note=notifications(app)  # unsupported home layout: inspect the real panel
    settled['notifications']=note;journal(None)
    if note.get('needs_reconciliation') or (note.get('complete') is False and any(s.get('actions') for s in note.get('steps',[]))):
        result=dict(status='unknown',next='reconcile_effect',needs_reconciliation=True,operation_id=operation_id,
                    collection=initial,notifications=note,base_badge=signal,award=prev.get('award'))
        sink.save(dict(context=ctx,result=result));return result
    award=native('award',('Award',))
    ok=initial.get('status')==award.get('status')=='succeeded' and note.get('complete') is True
    result=dict(status='succeeded' if ok else 'partial',collection=initial,notifications=note,award=award,
                operation_id=operation_id,base_badge=signal,daily_full_replayed=False,battle_dispatched=False,drone_spent=False,environment_closed=False)
    if note.get('needs_reconciliation') or award.get('status') in ('unknown','interrupted'):
        result.update(status='unknown',needs_reconciliation=True,next='reconcile_effect')
    sink.save(dict(context=ctx,result=result))
    return sink.load()['result']
