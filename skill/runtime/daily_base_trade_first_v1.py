"""Local 333: budget the whole shift, then bind ONE MAA Custom acceleration."""
from contextlib import contextmanager,ExitStack
from pathlib import Path
from math import ceil, floor
import json
from unittest.mock import patch

import base_333_inventory_forecast_v1 as recipe
import daily_base_333_cycle_balance_v2 as cycle
import daily_base_333_verified_execution_v1 as base
import daily_orundum_priority_v1 as priority

# A conservative planning envelope for unmeasured autofill rosters. Not account rates.
SHIFT_HOURS = 24
SPEED_BUDGET = 2
GOLD_BUFFER = 20
SHARD_ID = '3141'


def budget(decision, *, hours=SHIFT_HOURS):
    if decision.get('status') != 'selected':
        return decision
    if not 0 < hours <= SHIFT_HOURS:
        raise ValueError('invalid production horizon')
    # Only free Depot stock. Never count prepaid jobs or hoped-for rock drops.
    jobs = ceil(hours * SPEED_BUDGET / recipe.SHARD_HOURS)
    free = min(decision['rock'] // 2, decision['lmd'] // 1600)
    ceiling = decision['orundum_lines']
    lines = min(ceiling, free // jobs)
    trades = 3 - lines
    demand = ceil(trades * hours * SPEED_BUDGET * recipe.GOLD_PER_ORDER / recipe.GOLD_ORDER_HOURS)
    production = max(1, floor(hours * SPEED_BUDGET / recipe.GOLD_HOURS))
    needed = max(0, demand + GOLD_BUFFER - decision['pure_gold'])
    gold = min(trades, ceil(needed / production))
    decision.update(plan_index=lines, orundum_lines=lines, lmd_lines=trades,
                    base_mode=f'orundum_priority_{lines}' if lines else 'orundum_inputs_recovery',
                    pure_gold_manufacture_rooms=gold, record_manufacture_rooms=trades-gold,
                    gold_production_paused=not gold)
    decision['cycle_balance'].update(
        plan_basis='recipe_envelope_not_measured', eligibility_ceiling=ceiling,
        speed_budget=SPEED_BUDGET, shift_hours=hours, jobs_per_line=jobs,
        free_shard_jobs=free, gold_demand_budget=demand, gold_buffer=GOLD_BUFFER,
        planned_gold_per_factory=production, shortage_risk=max(0,needed-gold*production),
        idle_risks=['actual_capacity_unknown','staff_speed_unknown','old_orders_unmeasured'],
        # The full shift is budgeted even if the evening visit is skipped.
        shard_fill_hours_example=18 * recipe.SHARD_HOURS / SPEED_BUDGET if lines else None)
    decision['reason'] = (f'{hours}小时排班预算：空闲原料可排{free}份碎片，每线预留{jobs}份；'
                          f'{lines}条搓玉、{gold}间赤金，{trades}间龙门币贸易。未计未收产物。')
    return decision


def allocate(payload, decision):
    """Use product identities from the final plan, never a fixed facility number."""
    plan = payload['plans'][0]
    if plan['drones'].get('enable') is not True:
        return dict(enabled=False,reason='reserved')
    products = base.expected_products(payload)
    pending = decision['cycle_balance'].get('selected_budget',{}).get('pending_gold_demand',0)
    gold = max(0, decision['pure_gold'] - pending)
    shards = decision.get('available_shards')
    jade = any(p=='Orundum' for p in plan_products(plan,'trading'))
    if gold >= 2:
        room, product, reason = 'trading', 'LMD', 'sell_gold_first'
    elif jade and type(shards) is int and shards >= 2:
        room, product, reason = 'trading', 'Orundum', 'shards_available'
    elif jade and (type(shards) is not int or shards < 0):
        # Missing is not zero. Let MAA inspect the order, never guess a shortage.
        room, product, reason = 'trading', 'Orundum', 'check_trade_shard_stock_unknown'
    else:
        room, product, reason = 'manufacture', 'Pure Gold', 'insufficient_goods'
        if product not in plan_products(plan,room):
            product = 'Originium Shard' if jade else 'Battle Record'
    kind = 'Trade' if room=='trading' else 'Mfg'
    index = next((i for (k,i),p in products.items() if k==kind and p==product
                  and not plan['rooms'][room][i].get('skip')),None)
    if index is None:
        plan['drones']['enable']=False
        return dict(enabled=False,reason='target_not_available')
    plan['drones']=dict(enable=True,room=room,index=index+1,order='post')
    return dict(enabled=True,room=room,index=index+1,product=product,reason=reason)


def plan_products(plan,room):
    return [r['product'] for r in plan['rooms'][room]]


def confirmed_room(text):
    """Input is the existing PID/UUID/task-bound Infrast evidence, not the GUI setting."""
    for line in reversed(text.splitlines()):
        if 'Assistant::append_callback | SubTaskCompleted ' not in line or 'DroneConfirm' not in line:
            continue
        try:
            event=json.loads(line.split(' | SubTaskCompleted ',1)[1])
        except (ValueError,IndexError):
            continue
        if event.get('taskchain')=='Infrast' and event.get('details',{}).get('task')=='DroneConfirm':
            return {'DroneAssistTrade':'trading','DroneAssistMfg':'manufacture'}.get(
                (event.get('first') or [None])[0])


def station(usage):
    return {'trading':'贸易站','manufacture':'制造站'}.get(usage.get('confirmed_room'),'基建')


@contextmanager
def boundary(app):
    import activity_room_drone_policy_v3 as rooms
    import daily_base_333_flow_report_v1 as report
    import daily_base_333_flow_report_v2 as summary
    select,decorate,build=priority.choose_orundum_priority_333_plan,cycle.decorate_decision,cycle.balance_payload
    verify,lines=rooms.NORMAL_VERIFY,summary.ORIGINAL_LINES
    selected=base._selected_config
    roi=ExitStack()

    def choose(tip):
        row=select(tip)
        if row.get('status')=='selected':
            row['available_shards']=tip['depot']['counts'].get(SHARD_ID)
        return row

    def layout(payload,decision,**kwargs):
        result=build(payload,decision,**kwargs)  # matched measured budgets still outrank the envelope
        target=allocate(result,decision)
        decision['drone_plan']=target
        if target['enabled']:
            result['activity_room_drone_policy']='trade_first_with_verified_shortage_fallback'
        decision['reason']+='；无人机：'+target['reason']
        return result

    def config(runtime,decision):
        payload=selected(runtime,decision)
        actual=payload['plans'][0]['drones']
        if actual.get('enable') is not True:
            decision['drone_plan']=dict(enabled=False,reason='reserved')
            return payload
        # Use the existing, reversible order-row fix only in the private MAA workspace.
        # It extends the search rectangle, not the click target or the queue.
        if actual['room']=='trading' and getattr(runtime,'_RUN_MUTEX_HANDLE',None):
            from daily_trade_drone_roi_v1 import resource_boundary,OLD_ROI
            root=Path(runtime.MAA_ROOT).resolve()
            if root==(base.ROOT/'.runtime_maa/MAA-App').resolve():
                tasks=runtime._read_json_file(str(root/'resource/tasks/tasks.json'),{})
                if tasks.get('DroneAssistTrade',{}).get('roi')==OLD_ROI:
                    if runtime._maa_task_queue_running() is not False:raise RuntimeError('MAA queue not idle')
                    folder=Path(runtime.OUTPUT_DIR)/'trade_drone_roi'/cycle.now().strftime('%Y%m%d-%H%M%S-%f')
                    runtime._RUN_SUMMARY['trade_drone_roi']=roi.enter_context(resource_boundary(runtime,folder))
        return payload

    def usage(before,after,text):
        roi.close()
        row=verify(before,after,text)
        requested=(app._RUN_SUMMARY.get('base_333',{}).get('decision') or {}).get('drone_plan')
        if not requested:return row
        actual=confirmed_room(text)
        row.update(planned_target=requested,confirmed_room=actual)
        if row['usage_verified'] and (not actual or actual!=requested.get('room')):
            row.update(status='station_unverified',usage_verified=False,used_up_verified=False)
        app._RUN_SUMMARY.setdefault('base_333_policy',{})['drones']=requested
        return row

    def display(value):
        usage=(value.get('run_summary') or {}).get('base_333_drone_usage') or {}
        return [s.replace('制造站无人机：',station(usage)+'无人机：') for s in lines(value)]

    with roi,patch.object(base,'_selected_config',config),patch.object(priority,'choose_orundum_priority_333_plan',choose), \
         patch.object(cycle,'decorate_decision',lambda d,**kw:budget(decorate(d,**kw))), \
         patch.object(cycle,'balance_payload',layout),patch.object(rooms,'NORMAL_VERIFY',usage), \
         patch.object(summary,'ORIGINAL_LINES',display), \
         patch.object(report,'ISSUE','无人机加速目标或实际扣除未核实（不影响已完成作战/日常记录）'):
        yield
