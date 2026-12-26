"""Zero-quantity readback: never clear a debit or confirm another order."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from ark_host.cooperation_v1 import atomic_json, read_message
import starlight_store_close_v1 as shop
from event_shop_settlement_v1 import store_lock

PICKER=[('136',1816,57),('寻访凭证',355,278),('售价',1275,297),('150',1461,297),
        ('商品内容',1218,455),('寻访凭证',1430,453),('购买数量',1374,557),('0',1376,633),
        ('总计支付',1315,869),('0',1490,871)]

@pytest.mark.parametrize('case',['ok','nonzero','changed','unknown','running','confirm','truncated','unbound','other_store'])
def test_zero_quantity_from_real_gui_boundary(tmp_path,monkeypatch,case):
    from PIL import Image
    folder=tmp_path/'daily_event_extras/day/step-0'
    task=dict(kind='event_store',id='SS@Store@Begin',finite_only=True,
              identity=dict(name='平流层售楼处',currency='天空氧气瓶',closes='2026-12-30'))
    atomic_json(folder.parent/'plan.json',dict(account_scope='bound',run_id='day',event='未许之地',tasks=[task]))
    lock,_=store_lock(folder)
    path=folder/'after.png'
    def attempt(*args):
        atomic_json(lock,dict(step='other' if case=='unbound' else str(folder)))
        raw=dict(node=task['id'],submitted=True,native_started=True,gui_pid=31,taskid=1,native_return='completed',
            store_trace=[['PurchasedConfirm',None],['UnderfundedOCR','1' if case=='nonzero' else '0']],
            after=str(path),trace_truncated=case=='truncated')
        atomic_json(folder/'action.json',raw)
        Image.new('RGB',(1920,1080)).save(path)
        return raw
    def observe(app,out,tag):
        w=list(PICKER)
        if case=='changed':w[0]=('120',1816,57)
        if case=='unknown':w[7]=('1',1376,633)
        if case=='confirm':w.append(('是否确认',300,200))
        return {'screenshot':str(path)},w
    monkeypatch.setattr(shop.gui,'attempt',attempt)
    monkeypatch.setattr(shop.gui,'observe',observe)
    monkeypatch.setattr(shop.gui,'page_ready',lambda *a:case!='other_store')
    home=Mock(return_value=dict(status='home_verified'))
    monkeypatch.setattr(shop,'return_from_shelf',home)
    app=SimpleNamespace(back=Mock(),wait=Mock(),ocr=lambda _:PICKER,_maa_task_queue_running=lambda:case=='running')
    with shop.collect_new():
        res=shop.gui.attempt(app,folder,'未许之地',task)
    assert res['submitted'] and lock.exists() and not (folder/'payment_resolution.json').exists()
    assert app.back.call_count==int(case in ('ok','other_store'))
    assert home.call_count==int(case=='ok')
    if case=='ok':assert read_message(folder/'return_after_payment.json')['payment_status']=='readback_only'
