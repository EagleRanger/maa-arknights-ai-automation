"""Offline daily activity tests. No job launch, input, or app handles."""
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from pathlib import Path

import numpy as np
import pytest

import daily_startup_cooperation_v1 as coop
import mechanist_training_v1 as m
import task_tab_awards_v1 as tabs
from ark_host.cooperation_v1 import atomic_json,read_message


def page(name='电弧',button=True,mark=True,level=None,exp=None):
    im=np.zeros((1080,1920,3),np.uint8)
    rows=[('特勤任务',1760,50),('累计消耗500点理智',1060,485)]
    if name:rows.append((name,350,980))
    if button:
        im[940:1040,1420:1880]=(0,205,255)
        rows.append(('一键领取',1660,995))
    if level:
        rows.extend([('LV',1380,179),(level,1385,240),('EXP',1550,217),(exp,1614,245)])
    return dict(image=im,rows=rows,bar=dict(active=m.TAB,marked=[m.TAB] if mark else [],points={}))


def episode(tmp_path,frames):
    queue=iter(enumerate(frames))
    app=NS(_RUN_MUTEX_HANDLE=1,_RUN_SUMMARY={},_maa_task_queue_running=lambda:False,
        log=Mock(),tap=Mock(),wait=Mock(),back=Mock(),BASE=tmp_path,OUTPUT_DIR=tmp_path,
        _mechanist_daily=dict(folder=tmp_path,uid='12345678'))
    def read(a,tag):
        i,item=next(queue)
        if item=='home':
            return dict(image=np.zeros((1080,1920,3),np.uint8),path='home'+str(i),
                        rows=[('ID:12345678',160,643)],bar=None)
        return dict(item,path='frame'+str(i))
    def home(frame,returning=False):
        if frame['path'].startswith('home'):return dict(marked=True,point=(1134,870))
    def run():
        with patch.object(tabs,'observe',read),patch.object(m,'observe',read), \
             patch.object(tabs,'home_task',home),patch.object(m,'home_task',home):
            return tabs.after_award(app,identity='queue-one')
    return app,run


@pytest.mark.parametrize('name',['电弧','机械师','', '尚未收录的干员'])
def test_identity_not_required(tmp_path,name):
    empty=page(name,False,False)
    app,run=episode(tmp_path,['home',page(name),empty,empty,'home'])
    receipt=run()
    assert receipt['status']=='verified_claim' and receipt['returned_home']
    assert len(receipt['claims'])==1 and receipt['claims'][0]['tab']==m.TAB
    assert app.tap.call_count==2 and app.tap.call_args.args==(1660,995)
    assert run()==receipt and app.tap.call_count==2


def test_no_exp_read_needed_to_press_but_no_effect_no_retry(tmp_path):
    app,run=episode(tmp_path,['home']+[page()]*5)
    receipt=run()
    assert receipt['status']=='needs_review' and not receipt['claims']
    assert receipt['pending_claim'] and app.tap.call_count==2
    assert tabs.after_award(app,identity='second') is receipt
    assert (tmp_path/'mechanist/12345678/pending.json').exists()


@pytest.mark.parametrize('risk',['是否支付','网络异常','确认兑换','购买数量','已达当前等级上限，是否仍使用全部经验值？'])
def test_risk_overlay_is_not_free(risk):
    f=page()
    f['rows'].append((risk,948,560))
    assert not m.free_reward(f)

@pytest.mark.parametrize('message',['已达当前等级上限，溢出经验不会保留，是否仍使用全部经验值？','已达精英阶段上限，是否晋升？'])
def test_same_owner_limit_wait_and_cancel(tmp_path,message):
    prompt=dict(image=np.zeros((1080,1920,3),np.uint8),bar=None,rows=[(message,952,571)])
    capped=page(level='80',exp='-/-')
    app,run=episode(tmp_path,['home',capped,prompt,prompt,capped,'home'])
    base=tmp_path/'daily_cooperation'/'example'
    def respond(_):
        checkpoint=read_message(base/'checkpoint.json')
        assert checkpoint['status']=='waiting_for_ai'
        section=checkpoint['cooperation']
        assert section['phase']=='special_reward_limit'
        assert section['failure']['observation']['ok'] is False
        assert app.tap.call_count==2 and not app.back.called
        atomic_json(base/'ai_response.json',dict(action='recheck',event_id=section['event_id'],
                                              response_id='cancelled',run_id='example'))
    app._startup_ai_wait=lambda why,verify:coop.wait_for_ai(app,'example',why,verify,sleep=respond,emit=Mock())
    receipt=run()
    assert receipt['status']=='deferred' and receipt['special_reward']['status']=='limit_deferred'
    assert read_message(base/'checkpoint.json')['status']=='resumed'
    assert not receipt.get('pending_claim') and not receipt['claims']
    assert app.tap.call_count==2 and app.back.call_count==1
    assert receipt['returned_home'] and not (tmp_path/'mechanist/12345678/pending.json').exists()

@pytest.mark.parametrize('change',['same','another','positive','modal','before_only','after_only','conflict','ambiguous',
                                   'v6','wrong_pack','wrong_volume'])
def test_return_with_missing_price_and_zero_ocr(tmp_path,monkeypatch,change):
    import starlight_store_close_v1 as shop
    from event_shop_settlement_v1 import store_lock
    from PIL import Image
    step=tmp_path/'daily_event_extras/example/step-0'
    step.mkdir(parents=True)
    task=dict(kind='event_store',id='SS@Store@Begin',finite_only=True,
              identity=dict(name='测试商店',currency='测试币',closes='2026-12-30T04:00:00+08:00'))
    atomic_json(step.parent/'plan.json',dict(account_scope='bound',run_id='example',event='本期',tasks=[task]))
    lock,_=store_lock(step)
    image=step/'after.png'
    Image.new('RGB',(1920,1080)).save(image)
    picker=[('物资',390,275),('售价',1270,293),('商品内容',1210,450),('物资',1430,450),
            ('购买数量',1370,555),('总计支付',1316,885)]
    if change in ('v6','wrong_pack','wrong_volume'):
        picker[0]=('技巧概要·卷2',394,278)
        picker[3]=('技巧概要·卷2 x1',1467,453)
    fresh=list(picker)
    if change=='wrong_pack':fresh[3]=('技巧概要·卷2 x10',1467,453)
    if change=='wrong_volume':fresh[3]=('技巧概要·卷3 x1',1467,453)
    if change in ('before_only','conflict'):picker.append(('1',1840,54))
    if change in ('after_only','conflict'):fresh.append(('2',1840,54))
    if change=='ambiguous':fresh.extend([('2',1840,54),('3',1800,54)])
    if change=='another':fresh[0]=('其他',390,275)
    if change=='positive':fresh.append(('1',1376,633))
    if change=='modal':fresh.append(('是否购买',980,520))
    shelf=[('测试商店',246,591),('关闭时间',200,980),('剩余3',260,140)]
    assert not shop.gui.page_ready(task,shelf)
    assert shop.returned_shelf(task,shelf)
    assert not shop.returned_shelf(task,picker)
    shortcut=[('首页',140,364),('终端',780,410),('基建',800,470),('档案',1100,500)]
    home=[('终端',1000,600),('采购中心',1100,600),('基建',1200,920)]
    evidence={'quantity_recheck':fresh,'store_return_0':shelf,
              'after_store_shortcut_0':shortcut,'after_store_home_0':home}
    def observe(app,folder,tag):
        return dict(screenshot=str(image)),evidence[tag]
    def invoke(*args):
        evidence['after']=picker
        shop.gui.observe(args[0],step,'after')
        atomic_json(lock,dict(step=str(step)))
        raw=dict(node=task['id'],submitted=True,native_started=True,gui_pid=31,taskid=2,native_return='completed',
          store_trace=[['PurchasedConfirm',None],['ClickItem',None],['UnderfundedOCR','0']],after=str(image))
        atomic_json(step/'action.json',raw)
        return raw
    submit=Mock(side_effect=invoke)
    monkeypatch.setattr(shop.gui,'attempt',submit)
    monkeypatch.setattr(shop.gui,'observe',observe)
    app=NS(_maa_task_queue_running=lambda:False,ocr=Mock(side_effect=AssertionError('duplicate OCR')),back=Mock(),tap=Mock(),wait=Mock())
    with shop.collect_new():
        shop.gui.attempt(app,step,'本期',task)
    assert submit.call_count==1 and lock.exists() and not (step/'payment_resolution.json').exists()
    if change in ('same','before_only','after_only','v6'):
        assert app.back.call_count==1
        assert [c.args for c in app.tap.call_args_list]==[(330,55),(140,364)]
        result=read_message(step/'return_after_payment.json')
        assert (result['payment_status'],result['status'])==('readback_only','home_verified')
    else:
        assert not app.tap.called and not app.back.called

def test_no_duplicate_after_limit_in_same_run(tmp_path):
    app,run=episode(tmp_path,['home',page(),'home'])
    app._RUN_SUMMARY['extra_task_awards']=[dict(special_reward=dict(status='limit_deferred'))]
    receipt=run()
    assert receipt['status']=='deferred' and app.tap.call_count==1


def test_yellow_button_survives_lost_ocr_and_tab_mark(tmp_path):
    blurred=page(mark=False)
    blurred['rows']=[r for r in blurred['rows'] if r[0]!='一键领取']
    app,run=episode(tmp_path,['home',page()]+[blurred]*4)
    row=run()
    assert row['status']=='needs_review' and row['pending_claim']
    assert row['claims']==[] and app.tap.call_count==2
    assert tabs.after_award(app,identity='changed') is row
    assert (tmp_path/'mechanist/12345678/pending.json').is_file()


@pytest.mark.parametrize('special,status',[
    ('profile_unverified','unverified'),('claim_control_unverified','unverified'),
    ('limit_deferred','pending'),('requires_clear','pending')])
def test_claim_history_is_not_a_skip(special,status):
    import daily_execution_vector_v1 as vec
    item=dict(status='deferred',mechanist=dict(status=special),deferred_tabs=['特勤任务'],claims=[])
    v=vec.new('current',{'start':'today'})
    v['selected_chains']=['Award']
    vec.seal_extras(v,dict(extra_task_awards=[item,dict(status='no_visible_marks')]))
    step=v['steps']['任务页额外奖励']
    assert step['status']==status and not step['claimed'] and step['detail']

def test_mixed_claim_and_unknown_and_explicit_off():
    from daily_execution_vector_v1 import award_status
    main=dict(status='verified_claim',claims=[dict(tab='主线任务')],
              special_reward=dict(status='claim_control_unverified'))
    result=award_status([main])
    assert result[0]=='unverified' and result[2]==['主线任务']
    assert award_status([dict(status='deferred',special_disabled=True)])[0]=='verified_skip'
    assert award_status([dict(status='no_visible_marks')])[0]=='verified_skip'
    assert award_status([dict(status='verified_claim',claims=[])])[0]=='unverified'


@pytest.mark.parametrize('special_proved',[True,False])
def test_same_visit_requires_independent_main_and_special_evidence(tmp_path,special_proved):
    def main_frame(mark):
        img=np.zeros((1080,1920,3),np.uint8)
        img[136:218,1550:1820]=(220,155,0)
        return dict(image=img,rows=[('领取全部',1690,177)] if mark else [],
                    bar=dict(active='主线任务',marked=(['主线任务'] if mark else [])+[m.TAB],
                             points={m.TAB:(1760,50)}))
    empty=page(button=False,mark=False)
    after=[empty,empty,'home'] if special_proved else [page()]*4
    app,run=episode(tmp_path,['home',main_frame(True),main_frame(False),page(),*after])
    receipt=run()
    assert receipt['status']==('verified_claim' if special_proved else 'needs_review')
    assert receipt['claims'][0]==dict(tab='主线任务',before='frame1',after='frame2')
    if special_proved:
        second=receipt['claims'][1]
        assert (second['tab'],second['before'],second['after'])==(m.TAB,'frame3','frame5')
    else:
        assert receipt['pending_claim']['tab']==m.TAB and len(receipt['claims'])==1
    assert run() is receipt
    assert [c.args for c in app.tap.call_args_list]==[(1134,870),(1690,177),(1760,50),(1660,995)]
