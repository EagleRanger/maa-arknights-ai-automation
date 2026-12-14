"""Independent farming operations. Return results; never advance or close a day."""
from ..orchestration import valid_proof
from ..core import Result
from ..runtime_session import blocked


def farm(session, inputs, context, previous, operation):
    event = session.event(inputs)
    if not event: return blocked('活动目录缺失，不替代为芯片')
    if session.app._configure_new_event_farm_from_live_inventory(event) is not True:
        return Result('partial', '当前库存、关卡三星或单次消耗未核验，不开战')
    selection = (session.app._RUN_SUMMARY.get('event') or {}).get('farm_selection') or {}
    if (selection.get('verified') is not True or not selection.get('evidence')
            or type(selection.get('cost')) is not int or selection['cost'] <= 0
            or selection.get('stage') != event['farm_stage']):
        return Result('partial', '活动主掉落选择缺证，不开战')
    from funded_activity_v1 import drain
    prior=dict(session.app._RUN_SUMMARY.get('stamina_observations') or {})
    raw = drain(session.app,event,session.app.mode_event)
    if raw is not True:
        return Result('partial','每日刷取未闭环；不以当前余额或结束信号代替战斗回执',
                      data={'stage':selection['stage'],'funded':session.app._RUN_SUMMARY.get('funded_activity')})
    from copy import deepcopy
    summary=session.app._RUN_SUMMARY
    balance=after_batch(summary,prior,selection['stage'],selection['cost'])
    receipt=farm_receipt(session, event['farm_stage'], selection.get('cost'), raw, balance=balance)
    return Result(receipt.status,receipt.detail,receipt.evidence,dict(receipt.data,
        event=event['name'],funded=deepcopy(summary.get('funded_activity')),
        observed_farm=deepcopy((summary.get('event') or {}).get('farm')),
        selection=deepcopy(selection)))


def after_batch(summary,prior,stage,cost):
    """Reuse only the stable game-screen proof created by this drain, never a prior module."""
    record=summary.get('funded_activity') or {}
    batches=record.get('batches') or []
    if (not batches or record.get('status')!='below_unit_cost' or record.get('stage')!=stage
            or record.get('unit_cost')!=cost):return None
    last=batches[-1]
    key='activity_funded_after_'+str(len(batches))
    row=(summary.get('stamina_observations') or {}).get(key)
    if not row or row is prior.get(key):return None
    value=row.get('value')
    if (row.get('phase')!=key or row.get('verified') is not True or not row.get('evidence')
            or not (type(value) is int and 0<=value<cost) or (row.get('samples') or [])[-2:]!=[value,value]
            or value!=last.get('after') or value!=record.get('final_balance')
            or type(last.get('actual_runs')) is not int or last['actual_runs']<=0
            or last.get('sanity_consumed')!=last['actual_runs']*cost):return None
    return dict(row)


def farm_receipt(session, stage, cost, raw, *, balance=None):
    if not session.queue_idle(): return Result('unknown', '刷取队列未结束')
    if raw is not True:
        return Result('unknown','刷取未返回已结算；先核本次战斗账，不按余额补打',
                      data={'stage':stage,'worker_return':raw,'next':'reconcile_effect'})
    if balance is None:
        balance = session.app._capture_stamina_observation('module_farm_final', navigate=True)
    if not isinstance(balance, dict):
        balance = {}
    # Report actual settlements separately. This condition only certifies
    # that no further run of the chosen stage can use remaining sanity.
    ok = (balance.get('verified') is True and bool(balance.get('evidence')) and type(cost) is int and cost > 0
          and type(balance.get('value')) is int and 0 <= balance['value'] < cost)
    return Result('succeeded' if ok else 'partial', '本关剩余理智不足一次' if ok else '理智闭合仍待核验',
                  (str(balance['evidence']),) if balance.get('evidence') else (),
                  {'stage': stage, 'unit_cost': cost, 'final_balance': balance, 'worker_return': raw,
                   'battle_effects_source': 'current_run_execution_accounting'})


def limited_resource(session, inputs):
    count=inputs.get('times')
    if type(count)!=int or not 1<=count<=999:
        raise ValueError('times 必须为明确的1到999次，不自动改成刷光理智')
    app=session.app;stage=inputs['stage']
    raw=app.mode_resource(stage_code=stage,times=count)
    data=dict(stage=stage,requested_times=count,result=raw,next='reconcile_effect',
              status='native_returned_requires_settlement')
    if raw is not True or app._maa_task_queue_running() is not False:
        return Result('unknown','本次指定场次数尚未结算，不重新提交',data=data)
    return Result('partial','指定场数已交给 MAA；须按本轮结算核实实际场数，不按剩余理智推算',
                  data=data)


def resource(session, inputs, context, previous, operation):
    if (inputs.get('policy_admitted') is not True or type(inputs.get('unit_cost')) is not int
            or inputs['unit_cost'] <= 0 or not valid_proof(inputs, session.now())):
        return blocked('资源路线或消耗未绑定当前库存决策')
    if 'times' in inputs:return limited_resource(session,inputs)
    raw = session.app.mode_resource(stage_code=inputs['stage'], times=99)
    return farm_receipt(session, inputs['stage'], inputs['unit_cost'], raw)
