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
