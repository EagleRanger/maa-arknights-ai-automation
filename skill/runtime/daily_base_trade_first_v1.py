"""Local 333: budget the whole shift, then bind ONE MAA Custom acceleration."""
from contextlib import contextmanager,ExitStack
from copy import deepcopy
from pathlib import Path
from math import ceil, floor
import json
import re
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
# A few drones can be natural recovery while a long Infrast task returns.
# Do not retarget a second station from that ambiguous tail.
CONTINUATION_MIN_REMAINING = 5

_PRODUCT_NAMES={'Money':'LMD','LMD':'LMD','PureGold':'Pure Gold','Pure Gold':'Pure Gold',
                'OriginStone':'Originium Shard','Originium Shard':'Originium Shard',
                'CombatRecord':'Battle Record','MiddleBattleRecord':'Battle Record',
                'Battle Record':'Battle Record'}
_SPEED=re.compile(r'\boptimal efficient\s+([0-9]+(?:\.[0-9]+)?)\s*,')


def effective_speed_observations(log_text, expected_products):
    """Extract only MAA's task-bound selected-efficiency readbacks.

    The callback supplies the room identity/product; MAA's following
    ``optimal efficient`` line supplies the operator combination it actually
    selected.  Neither value implies a room buffer or pending order, so this
    function deliberately returns an incomplete measurement when those other
    values are absent instead of manufacturing a forecast input.
    """
    expected=expected_products if isinstance(expected_products,dict) else {}
    required={str(key):value for key,value in expected.items()}
    rows=[];current=None
    for line in str(log_text or '').splitlines():
        marker='Assistant::append_callback | SubTaskExtraInfo '
        if marker in line:
            try:event=json.loads(line.split(marker,1)[1])
            except (ValueError,IndexError):event={}
            details=event.get('details') or {}
            if event.get('what')=='ProductOfFacility':
                # Office/training/recycle callbacks delimit the preceding room
                # too; otherwise their later efficiency line could be charged
                # to the final trading station.
                if current is not None:rows.append(current)
                current=(dict(room=f"{details['facility']}:{details.get('index')}",
                              product=_PRODUCT_NAMES.get(details.get('product')),speed=None)
                         if details.get('facility') in ('Mfg','Trade') else None)
                continue
        if current is not None:
            found=_SPEED.search(line)
            if found and current['speed'] is None:
                value=float(found.group(1))
                # ``optimal efficient`` is a percent bonus.  It is useful only
                # as a readback of this batch, never as a nominal roster rate.
                if 0 < value <= 1000:current['speed']=value
    if current is not None:rows.append(current)
    result={};errors=[]
    for row in rows:
        room=row['room']
        if room not in required or row['product']!=required[room] or row['speed'] is None:
            continue
        if room in result:
            errors.append('duplicate_room:'+room);continue
        result[room]=dict(effective_speed_percent=row['speed'],
                          effective_speed_multiplier=1+row['speed']/100,
                          evidence='maa_optimal_efficiency_after_product_callback')
    missing=sorted(set(required)-set(result))
    return dict(status='effective_speed_verified' if not missing and not errors else 'partial',
                rooms=result,missing=missing,errors=errors,
                capacity_verified=False,pending_orders_verified=False,
                reason=('room_capacity_and_pending_orders_not_in_maa_callback'
                        if result else 'no_complete_task_bound_speed_readback'))


def record_effective_speeds(app, log_text):
    """Attach post-Infrast evidence to this run summary without changing it."""
    summary=app._RUN_SUMMARY.setdefault('base_333',{})
    row=effective_speed_observations(log_text,summary.get('expected_products'))
    summary['room_effective_speed_observations']=row
    return row


def budget(decision, *, hours=SHIFT_HOURS):
    if decision.get('status') != 'selected':
        return decision
    if not 0 < hours <= SHIFT_HOURS:
        raise ValueError('invalid production horizon')
    cycle=decision.get('cycle_balance') or {}
    # A fully matched cycle projection has already selected the production
    # layout.  Re-applying the nominal envelope here used to overwrite that
    # measured selection before it reached the single-plan config.
    if (cycle.get('basis')=='measured_cycle_projection'
            or isinstance(cycle.get('selected_budget'),dict)):
        decision['reason']+='；保留同批次实测周期排班，不用名义配方覆盖。'
        return decision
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
    # Trading remains first.  Walk the actual configured stations in order so
    # an unavailable gold order falls through to a shard order before touching
    # manufacture.  Unknown shard evidence is not a shortage and cannot cause
    # a speculative manufacturing acceleration.
    trade_rows=[((kind,index),product) for (kind,index),product in products.items()
                if kind=='Trade' and not plan['rooms']['trading'][index].get('skip')]
    target=None
    trade_unknown=False
    for (_,index),product in trade_rows:
        if product=='LMD' and gold>=2:
            target=('trading',product,'sell_gold_first',index);break
        if product=='Orundum':
            if type(shards) is int and shards>=2:
                target=('trading',product,'shards_available',index);break
            if type(shards) is not int or shards<0:trade_unknown=True
    if target:
        room,product,reason,preferred_index=target
    elif trade_unknown:
        plan['drones']['enable']=False
        return dict(enabled=False,reason='trade_input_unverified')
    else:
        room, product, reason = 'manufacture', 'Pure Gold', 'insufficient_goods'
        preferred_index=None
        if product not in plan_products(plan,room):
            product = 'Originium Shard' if jade else 'Battle Record'
    kind = 'Trade' if room=='trading' else 'Mfg'
    index = preferred_index if room=='trading' else next((i for (k,i),p in products.items() if k==kind and p==product
                  and not plan['rooms'][room][i].get('skip')),None)
    if index is None:
        plan['drones']['enable']=False
        return dict(enabled=False,reason='target_not_available')
    plan['drones']=dict(enable=True,room=room,index=index+1,order='post')
    return dict(enabled=True,room=room,index=index+1,product=product,reason=reason,
                input_basis='depot_stock_and_configured_products',head_order_verified=False)


def plan_products(plan,room):
    return [r['product'] for r in plan['rooms'][room]]


def next_trade_continuation(payload, decision, usage):
    """Report where a residual could be checked, not a second queue proposal.

    Depot stock was sampled before the first trade. That order may have used
    the stock; old orders can require a different item from the configured
    product. Only a fresh head order and inventory could establish eligibility,
    not a calculation over the earlier plan. Do not prepare or submit anything.
    """
    result = dict(status='not_prepared', execution='not_started', next_target=None,
                  remaining=usage.get('remaining') if isinstance(usage,dict) else None)
    if not isinstance(payload,dict) or not isinstance(decision,dict) or not isinstance(usage,dict):
        result['reason']='continuation_inputs_unverified'
        return result
    if usage.get('usage_verified') is not True:
        result['reason']='first_station_usage_unverified'
        return result
    if usage.get('confirmed_room') != 'trading':
        result['reason']='first_station_wrong_or_unverified'
        return result
    remaining=usage.get('remaining')
    if type(remaining) is not int or remaining < CONTINUATION_MIN_REMAINING:
        result.update(reason='remaining_not_actionable_or_natural_recovery_possible',remaining=remaining)
        return result
    if decision.get('status') != 'selected':
        result['reason']='inventory_decision_not_current'
        return result
    plans=payload.get('plans') or []
    if len(plans)!=1:
        result['reason']='selected_plan_unverified'
        return result
    plan=plans[0]
    rooms=plan.get('rooms') or {}
    trading=rooms.get('trading') or []
    planned=usage.get('planned_target') or {}
    current=planned.get('index')
    configured=(plan.get('drones') or {})
    if (planned.get('room')!='trading' or type(current) is not int
            or not 1 <= current <= len(trading)
            or configured.get('enable') is not True
            or configured.get('room')!='trading' or configured.get('index')!=current):
        result['reason']='first_station_configuration_unverified'
        return result
    candidates=[]
    for index in range(current+1,len(trading)+1):
        room=trading[index-1]
        if (isinstance(room,dict) and room.get('skip') is not True
                and room.get('product') in ('LMD','Orundum')):
            candidates.append(index)
    if candidates:
        result.update(status='needs_readback',reason='post_acceleration_stock_and_head_order_unverified',
                      candidate_station_indices=candidates,room_effect_unverified=True,
                      requires='same_controller_idle_boundary_and_current_inventory_and_head_order',
                      safeguards=['no_new_maa_queue','no_maa_reload','no_staff_rotation',
                                  'no_reuse_of_first_station'])
    else:
        result['reason']='no_later_eligible_trade_station'
    return result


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
    state={}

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
        # Keep the exact selected payload only for post-queue policy
        # evaluation.  Calling _selected_config again would write the MAA
        # config after the queue has completed.
        state['selected_payload']=deepcopy(result)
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
        record_effective_speeds(app,text)
        decision=(app._RUN_SUMMARY.get('base_333',{}).get('decision') or {})
        requested=decision.get('drone_plan')
        if not requested:return row
        actual=confirmed_room(text)
        row.update(planned_target=requested,confirmed_room=actual)
        if row['usage_verified'] and (not actual or actual!=requested.get('room')):
            row.update(status='station_unverified',usage_verified=False,used_up_verified=False)
        # Remaining balance is a diagnostic, never authority to configure
        # or restart MAA merely to consume it.
        try:
            payload=state.get('selected_payload')
            row['continuation']=next_trade_continuation(payload,decision,row)
        except Exception as exc:
            row['continuation']=dict(status='not_prepared',execution='not_started',
                                     reason='continuation_preparation_failed:'+str(exc)[:160])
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
