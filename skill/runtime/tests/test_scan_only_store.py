"""Scan-only MAA receipts, no live environment or UI."""
import os, shutil
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import pytest
from PIL import Image
from ark_host.cooperation_v1 import atomic_json,read_message
import event_store_review_v1 as review
import starlight_store_close_v1 as close
from event_shop_settlement_v1 import store_lock

DAY='daily-20261224-000000-test'

def sample(root):
    out=root/'outputs/daily_event_extras'/DAY/'step-0'
    task=dict(kind='event_store',id='SS@Store@Begin',finite_only=True,status='requires_live_validation',
              identity=dict(name='商店',currency='货币',closes='2026-12-30T04:00:00+08:00'))
    plan=dict(run_id=DAY,event='活动',backend='MAA.exe',account_scope='sample',tasks=[task],results=[])
    atomic_json(out.parent/'plan.json',plan)
    lock,_=store_lock(out)
    atomic_json(lock,dict(step=str(out),status='submission_unsettled'))
    out.mkdir()
    old,after,home=[out/name for name in ('before.png','after.png','after_store_home_0.png')]
    for i,path in enumerate([old,after,home]):
        Image.new('RGB',(1920,1080),(i*50,0,0)).save(path)
        os.utime(path,(900+i,900+i))
    action=dict(node=task['id'],gui_pid=4,taskid=2,submitted=True,native_started=True,appended=True,
                native_return='completed',status='gui_submitted_effect_pending',before=str(old),
                after=str(after),store_trace=[['Swipe',None]]*10,node_counts={'Swipe':10},progress_events=10)
    ret=dict(status='home_verified',panel='shelf',shelf_evidence=str(after),evidence=str(home))
    atomic_json(out/'return_after_payment.json',ret)
    return plan,task,out,action,lock

def words(path):
    return [('商店',300,209),('货币',515,113),('售罄',750,461),('265',1810,58)]

@pytest.mark.parametrize('case',['ok','purchase','debit','lock','truncated','wrong_count','no_home',
                                  'wrong_task','wrong_store','stale','unknown','bad_balance','duplicate'])
def test_scan(tmp_path,case):
    plan,task,out,a,lock=sample(tmp_path)
    if case=='purchase':a['store_trace'][4]=['PurchasedConfirm',None]
    if case=='truncated':a['trace_truncated']=True
    if case=='wrong_count':a['node_counts']['Purchase']=1
    if case=='no_home':(out/'return_after_payment.json').unlink()
    if case=='lock':atomic_json(lock,dict(step='other',status='submission_unsettled'))
    if case=='stale':os.utime(a['after'],(800,800))
    if case=='duplicate':shutil.copyfile(a['before'],a['after'])
    if case=='unknown':a['native_return']='unknown'
    def read(path):
        rows=words(path)
        if path==a['after']:
            if case=='debit':rows[-1]=('25',1810,58)
            if case=='bad_balance':rows.pop()
            if case=='wrong_store':rows.pop(0)
        return rows
    atomic_json(out/'action.json',a)
    plan['results']=[dict(a,id=task['id'],taskid=7 if case=='wrong_task' else 2)]
    atomic_json(out.parent/'plan.json',plan)
    proof=close.scan_only(out,read,apply=True)
    if case!='ok':
        assert not proof and lock.exists() and not (out/'payment_resolution.json').exists()
        return
    assert proof['before']==proof['after']==265 and not proof['whole_store_empty'] and not lock.exists()
    assert close.scan_only(out)==proof
    assert review.store_feedback(root:=tmp_path/'outputs',DAY)['status']=='no_debit_verified'
    assert review.report_addendum(out.parent/'plan.json',0).exists()
    atomic_json(out/'action.json',dict(a,gui_pid=11))
    assert review.store_feedback(root,DAY)['action']=='readback_only'

@pytest.mark.parametrize('case',['done','missing','wrong_account','unreadable','locked','unresolved','wrong_parent','rewards_missing'])
def test_unverified_second_store_blocks_closed_primary(tmp_path,case):
    from executor_turn_end_v1 import settled,folder
    primary,t,step,a,_=sample(tmp_path)
    primary.update(results=[dict(a,id=t['id'])])
    atomic_json(step.parent/'plan.json',primary)
    atomic_json(step/'action.json',a)
    assert close.scan_only(step,words,apply=True)
    rid=DAY+'-exchange'
    path=step.parent.parent/rid/'plan.json'
    desc=dict(status='needs_effect_review',evidence=str(path))
    manifest=dict(run_id=DAY,finished_at='2099-01-01T01:00:00+08:00',status='partial_or_blocked',
                  cleanup_verified=True,run_summary=dict(event_toolbox_tail=dict(exchange_tail=desc)))
    atomic_json(tmp_path/'outputs/run_manifests'/(DAY+'.json'),manifest)
    atomic_json(folder(tmp_path,DAY)/'pending.json',dict(run_id=DAY,
        report=dict(domain_issues=['当期小游戏／有限库存商店尚待核实；不重打日常关卡'])))
    if case=='missing':
        assert not settled(tmp_path,DAY)
        return
    child_task=dict(t,exchange_window=True,progress_key='stock-old')
    link=dict(account='sample',event='上期活动',closes=t['identity']['closes'],stock='stock-old')
    child=dict(run_id=rid,event=link['event'],exchange=link,account_scope='sample',backend='MAA.exe',parent_daily=DAY,
               earned_rewards=dict(status='verified'),tasks=[child_task],status='verified_skip',
               results=[dict(id=t['id'],status='verified_skip',submitted=False,
                        reason='no_event_currency',return_home=dict(status='home_verified'))])
    if case=='wrong_account':child['account_scope']='changed'
    if case=='wrong_parent':child['parent_daily']='other'
    if case=='unresolved':child['status']='needs_effect_review'
    if case=='rewards_missing':child.pop('earned_rewards')
    atomic_json(path,{} if case=='unreadable' else child)
    if case=='locked':atomic_json(store_lock(path.parent/'step-0')[0],{'status':'submission_unsettled'})
    feedback=review.store_feedback(tmp_path/'outputs',DAY)
    if case=='done':
        assert feedback['exchange_result']['status']=='verified_skip' and settled(tmp_path,DAY)
    else:
        assert feedback['action']=='readback_only' and not settled(tmp_path,DAY)


@pytest.mark.parametrize('gap',['none','missing_shop','decision','claimed_with_remaining'])
def test_report_is_not_a_shortcut_around_obligations(tmp_path,gap):
    from executor_turn_end_v1 import daily_outcome,settled,folder
    primary,t,step,a,_=sample(tmp_path)
    primary.update(results=[dict(a,id=t['id'])])
    atomic_json(step.parent/'plan.json',primary)
    atomic_json(step/'action.json',a)
    assert close.scan_only(step,words,apply=True)
    manifest=dict(run_id=DAY,finished_at='2099-01-01T01:00:00+08:00',status='completed',
                  cleanup_verified=True,business_complete=True)
    report=dict(workflow_completed=True,domain_issues=[])
    if gap=='missing_shop':
        manifest['run_summary']=dict(event_toolbox_tail=dict(exchange_tail={'event':'previous'}))
    if gap=='decision':report['decision_requests']=['review']
    if gap=='claimed_with_remaining':manifest['remaining']=['other']
    atomic_json(tmp_path/'outputs/run_manifests'/(DAY+'.json'),manifest)
    atomic_json(folder(tmp_path,DAY)/'pending.json',dict(run_id=DAY,report=report))
    result,_=daily_outcome(tmp_path,DAY,manifest)
    assert settled(tmp_path,DAY)==result['business_complete']==(gap=='none')
    assert (result['status']=='closed')==(gap=='none')
    if gap=='missing_shop':assert result['status']=='reconcile_only'


@pytest.mark.parametrize('kind',['other','mismatched_currency','own','foreign','missing'])
def test_share_lock_reads_the_actual_source_without_mutating_older_plan(tmp_path,kind):
    plan,t,out,action,lock=sample(tmp_path)
    plan['results']=[dict(id=t['id'],status='prepared',submitted=False)]
    atomic_json(out.parent/'plan.json',plan)
    owner=out.parent.parent/'different'/'step-0'
    if kind=='own':owner=out
    elif kind=='foreign':owner=tmp_path/'different'/'step-0'
    if kind!='own':
        identity=dict(t['identity'],currency='foreign') if kind=='mismatched_currency' else t['identity']
        atomic_json(owner.parent/'plan.json',dict(plan,run_id='different',tasks=[dict(t,identity=identity)]))
        if kind!='missing':atomic_json(owner/'action.json',action)
    atomic_json(lock,dict(step=str(owner),status='submission_unsettled'))
    raw=lock.read_bytes()
    row=review.store_feedback(tmp_path/'outputs',DAY)
    assert row['action']=='readback_only' and lock.read_bytes()==raw
    assert not (out/'payment_resolution.json').exists()
    if kind=='other':
        assert row['payment_origin']['run_id']=='different'
        assert row['payment_origin']['evidence']==str(owner/'action.json')
        assert row['current_purchase_submitted'] is False
    else:assert 'payment_origin' not in row


def test_new_daily_scan_in_original_chain(tmp_path):
    plan,t,out,a,lock=sample(tmp_path)
    app=NS(ocr=words,_maa_task_queue_running=lambda:False)
    def fake(*args):
        atomic_json(out/'action.json',a)
        close.gui.observe(app,out,'after')
        return a
    with patch.object(close.gui,'attempt',fake),patch.object(close.gui,'observe',return_value=(
            {'screenshot':a['after']},words(''))),close.collect_new(defer_basket=True):
        result=close.gui.attempt(app,out,plan['event'],t)
    assert result['status']=='verified_skip' and not lock.exists()
    plan['results']=[dict(result,id=t['id'])]
    atomic_json(out.parent/'plan.json',plan)
    assert review.store_feedback(tmp_path/'outputs',DAY)['status']=='no_debit_verified'
