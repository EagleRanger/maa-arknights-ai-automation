"""No device input. Render the tab marker geometry, exercise actual Award completion."""
from types import SimpleNamespace as NS
from unittest.mock import Mock, call, patch
from pathlib import Path
import json

import cv2
import numpy as np
import pytest
import task_tab_awards_v1 as tabs
import maa_disconnect_v1 as native


def page(active=1,marks=(),button='',stamp=False,blue=True):
    img=np.zeros((1080,1920,3),np.uint8)
    xs=(895,1194,1488,1760)
    labels=[(name,x,50) for name,x in zip(tabs.TABS,xs)]
    c=tabs.CENTERS[active]
    img[91:94,c-130:c+130]=(221,156,0)
    for i in marks:
        x=tabs.CENTERS[i]+109
        cv2.fillConvexPoly(img,np.array([[x,5],[x+12,17],[x,29],[x-12,17]]),(0,108,255))
    if button:
        labels.append((button,1690,177))
        if blue:img[136:218,1550:1820]=(220,155,0)
    if stamp:labels.append(('报酬已领取',1630,196))
    return img,labels


def runner(states):
    queue=iter(states)
    app=NS(_RUN_MUTEX_HANDLE=73,_RUN_SUMMARY={},log=Mock(),wait=Mock(),tap=Mock(),POS_DISMISS=(101,101),
           _maa_task_queue_running=lambda:False,shot=Mock(),ocr=Mock())
    def observe(app,tag):
        i,rows=next(queue)
        return dict(path=tag+str(app.tap.call_count),bar=tabs.task_bar(i,rows),rows=rows,image=i)
    return app,observe


def test_weekly_mark_and_no_replay():
    a,read=runner([page(marks=[2]),page(2,[2],'收集全部'),page(2)])
    with patch.object(tabs,'observe',read):
        r=tabs.after_award(a,identity='once')
        assert r is tabs.after_award(a,identity='once')
    assert r['status']=='verified_claim' and r['claims'][0]['tab']=='主线任务'
    assert a.tap.call_args_list==[call(1488,50),call(1690,177)]


@pytest.mark.parametrize('bad',[page(2,[2],'前往'),page(2,[2],'领取全部',True),
                                 page(2,[2],'领取全部',False,False),page(1,[2],'收集全部')])
def test_never_claim_unconfirmed(bad):
    a,read=runner([page(marks=[2]),bad])
    with patch.object(tabs,'observe',read):
        assert tabs.after_award(a)['status']=='needs_review'
    a.tap.assert_called_once_with(1488,50)


def test_ambiguous_result_preserves_claim():
    a,read=runner([page(marks=[2]),page(2,[2],'全部领取'),page(2,[2],'全部领取')])
    with patch.object(tabs,'observe',read):
        r=tabs.after_award(a)
        assert r.get('pending_claim') and not r['claims']
        assert tabs.after_award(a,identity='new') is r
    assert a.tap.call_count==2


@pytest.mark.parametrize('event', ['award','unrequested','failed','busy','old','no_owner'])
def test_real_wait_boundary(tmp_path,event):
    app,read=runner([page(marks=[])])
    app.MAA_LOG=tmp_path/'asst.log'
    app.MAA_GUI_LOG=tmp_path/'gui.log'
    app._taskchain_status=Mock()
    app.run_maa_daily_tasks=Mock(return_value=True)
    chain='Recruit' if event=='unrequested' else 'Award'
    if event=='no_owner':app._RUN_MUTEX_HANDLE=None
    if event=='busy':app._maa_task_queue_running=lambda:True
    def complete():
        with app.MAA_LOG.open('a',encoding='utf8') as f:
            msg=json.dumps(dict(taskchain=chain,taskid=1))
            for kind in ('TaskChainStart','TaskChainCompleted','AllTasksCompleted'):
                f.write(f'[INF][Px1234][Tx23] Assistant::append_callback | {kind} {msg}\n')
    def wait(**kwargs):
        if event!='old':complete()
        return event!='failed'
    if event=='old':complete()
    app.wait_maa_complete=wait
    with native.boundary(app),patch.object(tabs,'observe',read):
        assert app.run_maa_daily_tasks(enabled_tasks={chain})
        assert app.wait_maa_complete(prestarted_boundary=True)==(event!='failed')
    results=app._RUN_SUMMARY.get('extra_task_awards',[])
    assert [r['status'] for r in results]==(['no_visible_marks'] if event=='award' else
           ['needs_review'] if event=='busy' else [])
    app.tap.assert_not_called()


def test_special_mark_is_observed_only_even_when_mainline_is_claimable():
    reward=np.zeros((1080,1920,3),np.uint8),[('获得物资',960,150)]
    a,read=runner([page(marks=[2,3]),page(2,[2,3],'收集全部'),reward,page(2,[3])])
    with patch.object(tabs,'observe',read):
        result=tabs.after_award(a)
    assert [r['tab'] for r in result['claims']]==['主线任务']
    assert result['deferred_tabs']==['特勤任务']
    assert a.tap.call_args_list==[call(1488,50),call(1690,177),call(101,101)]


def test_special_only_never_visits_or_claims():
    a,read=runner([page(marks=[3])])
    with patch.object(tabs,'observe',read):
        result=tabs.after_award(a)
    assert result['status']=='deferred' and result['deferred_tabs']==['特勤任务']
    assert not result['claims'] and not result['actions']
    a.tap.assert_not_called()


def home(marked=True):
    image=np.full((1080,1920,3),230,dtype=np.uint8)
    colour=(0,94,255)
    cv2.line(image,(1100,820),(1330,833),colour,7)
    if marked:
        cv2.circle(image,(1325,852),36,colour,-1)
        cv2.circle(image,(1325,852),29,(230,230,230),-1)
        cv2.circle(image,(1325,852),24,colour,-1)
    rows=[('任务',1133,873),('基建',1470,909),('仓库',1791,930),('采购中心',1200,737),
          ('终端',1460,222),('公开招募',1510,756)]
    if marked:rows.append(('3',1325,852))
    return image,rows


@pytest.mark.parametrize('case',['clean','special','normal','transition','busy','dialog','wrong_page'])
def test_after_award_home_is_not_a_task_page_or_permission_to_claim(case):
    first=home(case!='clean')
    if case=='dialog':first[1].append(('确认购买',960,590))
    screens=[first, page(1,[3]) if case!='normal' else page(1,[2])]
    if case=='transition':screens.insert(1,home())
    if case=='wrong_page':screens=[first,home(),home()]
    if case=='normal':screens.extend([page(2,[2],'收集全部'),page(2)])
    screens.append(home(False))
    a,read=runner(screens)
    a.back=Mock()
    if case=='busy':a._maa_task_queue_running=Mock(side_effect=[False,False,True])
    if case=='dialog':a,read=runner([first,first]);a.back=Mock()
    with patch.object(tabs,'observe',read):
        r=tabs.after_award(a,identity='one')
        assert tabs.after_award(a,identity='one') is r
    if case=='clean':
        assert r['status']=='no_visible_marks' and not r['actions']
    elif case in ('busy','dialog','wrong_page'):
        assert r['status']=='needs_review' and not r['claims']
        assert a.tap.call_count==int(case=='wrong_page')
        a.back.assert_not_called()
    else:
        assert r['returned_home'] and a.tap.call_args_list[0]==call(1133,873)
        a.back.assert_called_once_with()
        if case=='normal':
            assert r['status']=='verified_claim' and a.tap.call_count==3
        else:
            assert r['status']=='deferred' and a.tap.call_count==1 and not r['claims']
