"""Offline replay at the real event, task, section and post-store boundaries."""
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace as NS
from unittest.mock import Mock
from pathlib import Path
import pytest
import event_map_reuse_v1 as route
import starlight_store_close_v1 as shop
from ark_host.cooperation_v1 import atomic_json,read_message


def catalog(title='海面上的星光'):
    now=datetime.now(timezone.utc)
    return dict(name=title,start_utc=(now-timedelta(days=1)).isoformat(),
                expire_utc=(now+timedelta(days=1)).isoformat())


def active():
    return dict(name='海面上的星光',stage_prefix='XZ',task_keywords=['浮空舱检修单'],
                stages=[dict(display='XZ-1'),dict(display='XZ-2'),dict(display='XZ-EX-1')],
                section_keywords={'ex':['夜间开放区域'],'normal':['天空生活展会']},
                combat_keywords=['天空生活展会'],entry_keywords=['海面上的星光'],
                _discovery_status='ready_for_visual_navigation')


def terminal():
    return [('ATTENTION',902,125),('海面上的星先',864,431),
            ('<海面上的星光>活动已开放',963,611),('往日活动',751,252)]


def port():
    return NS(_RUN_SUMMARY={'daily_stage_tip':{'active_side_stories':[catalog()]}},
              _maa_task_queue_running=lambda:False)


def test_moved_terminal_calls_existing_detector_on_same_frame(monkeypatch):
    import arknights_daily_runtime_v12 as app
    with monkeypatch.context() as m:
        for k,v in dict(ACTIVE_EVENTS=[],_RUN_SUMMARY=port()._RUN_SUMMARY,log=Mock(),
                shot=Mock(return_value='terminal_limited_event_1.png'),ocr=Mock(return_value=terminal()),
                get_state=lambda:'terminal_list',goto_terminal_main=lambda:True,
                tap=Mock(side_effect=AssertionError)).items():m.setattr(app,k,v)
        with route.boundary(app):r=app.detect_terminal_limited_event()
        assert r['name']==active()['name'] and r['status']=='open'
        assert r['requires_event_map_visual_verification'] and r['source']=='current_calendar_and_card'
        assert app.shot.call_count==app.ocr.call_count==1


@pytest.mark.parametrize('reason',['expired','future','multiple','duplicate','foreign','overlay','locked','other','special','distant','no_banner'])
def test_uncertain_terminal_is_not_overwritten(reason):
    app=port()
    old=dict(status='none',evidence='original')
    rows=terminal()
    c=app._RUN_SUMMARY['daily_stage_tip']['active_side_stories']
    if reason=='expired':c[0]['expire_utc']=c[0]['start_utc']
    if reason=='future':c[0]['start_utc']=c[0]['expire_utc']
    if reason=='multiple':c.append(dict(c[0]))
    if reason=='duplicate':rows.append(('海面上的星光',952,444))
    if reason=='foreign':rows[2]=('<海面上的晨雾>活动已开放',962,610)
    if reason=='overlay':rows.append(('确认购买',1400,733))
    if reason=='locked':rows[2]=('<海面上的星光>活动未开放',962,610)
    if reason=='other':old.update(status='open',name='另一个活动')
    if reason=='special':old.update(classification='zero_sanity_special_event')
    if reason=='distant':rows[1]=('海面上的星光',1800,320)
    if reason=='no_banner':rows.pop(2)
    assert route.prefer_current_event(app,old,rows) is old


def test_moved_split_titles_are_anchored_to_screen_not_history():
    evt=active()
    a=port()
    lobby=[(evt['name'],500,740),('浮空舱检修单',798,221),('天空生',840,478),('活展会',960,483)]
    fixed=route.adapt_label(a,lobby,evt,evt['combat_keywords'],page='chapter')
    assert fixed[0]==('天空生活展会',900,480)
    assert lobby[0][0]==evt['name']
    assert route.adapt_label(a,lobby[1:],evt,evt['combat_keywords'],page='chapter')==lobby[1:]
    assert not route._labels([('天空生',210,510),('活展会',1010,510)],'天空生活展会')

@pytest.mark.parametrize('case',['normal','busy','overlay','wrong_stage','ambiguous','payment'])
def test_section_hints_are_local_only(case):
    ev=active();app=port()
    rows=[('XZ-1',300,800),('XZ-2',590,420),('夜间开',998,850),('放区域',1120,851)]
    if case=='busy':app._maa_task_queue_running=lambda:True
    if case=='payment':rows.append(('确认购买',1100,532))
    if case=='wrong_stage':rows[1]=('YX-2',590,420)
    if case=='overlay':rows.append(('开始行动',1660,932))
    if case=='ambiguous':rows.append(('夜间开放区城',1520,850))
    def run():return route.adapt_label(app,rows,ev,ev['section_keywords']['ex'],page='section')
    if case in ('ambiguous','payment'):
        with pytest.raises(route.AmbiguousNavigation):run()
    elif case=='normal':assert run()[0]==('夜间开放区域',1059,850)
    else:assert run() is rows

@pytest.mark.parametrize('case',['fixed','moved','wrong_quote','enough','changed','duplicate','missing',
                                  'confirm','unknown_offer','wrong_task','no_purchase','busy','unverified_shelf'])
def test_unaffordable_fixed_price_returns_only(tmp_path,monkeypatch,case):
    from PIL import Image
    out=tmp_path/'daily_event_extras/order/step-0'
    task=dict(kind='event_store',id='SS@Store@Begin',finite_only=True,
              identity=dict(name='新店铺',currency='活动币',closes='later'))
    atomic_json(out.parent/'plan.json',dict(account_scope='actor',event='新活动',run_id='order',tasks=[task]))
    out.mkdir()
    lock,_=shop.store_lock(out)
    shot=out/'after.png'
    Image.new('RGB',(1920,1080)).save(shot)
    raw=dict(gui_pid=123,taskid=2,node='other' if case=='wrong_task' else task['id'],
        native_started=True,submitted=True,native_return='completed',after=str(shot),
        store_trace=[['Purchase',None],['PurchasedConfirm',None],['ClickItem',None],
                     ['Purchase',None],['Underfunded',None]])
    if case=='no_purchase':raw['store_trace'].pop(-2)
    rows=[('6',1837,58),('新的家具',393,279),('售价',1275,297),('40',1447,297),('已有265',1603,296),
          ('商品内容',1375,515),('·情报凭证',1216,578),('支付',1304,823),('40',1459,823)]
    if case=='moved':rows=rows[:1]+[(t,x-180,y+65) for t,x,y in rows[1:]]
    if case=='enough':rows[0]=('40',1837,58)
    if case=='wrong_quote':rows[-1]=('41',1459,823)
    if case=='duplicate':rows.append(('40',1490,297))
    if case=='missing':rows.pop(0)
    if case=='confirm':rows.append(('是否确认购买',800,450))
    if case=='unknown_offer':rows.pop(5)
    fresh=rows if case!='changed' else [('5',1837,58),*rows[1:]]
    atomic_json(out/'action.json',raw)
    atomic_json(lock,dict(step=str(out.resolve())))
    app=NS(ocr=lambda _:rows,_maa_task_queue_running=lambda:case=='busy',
           back=Mock(),tap=Mock(side_effect=AssertionError),wait=Mock())
    monkeypatch.setattr(shop.gui,'observe',lambda *_:({'screenshot':str(shot)},fresh))
    monkeypatch.setattr(shop.gui,'page_ready',lambda *_:case!='unverified_shelf')
    home=Mock(return_value={'status':'home_verified'})
    monkeypatch.setattr(shop,'return_from_shelf',home)
    shop.leave_staged_offer(app,out,task,raw)
    assert app.back.call_count==int(case in ('fixed','moved','unverified_shelf'))
    assert home.call_count==int(case in ('fixed','moved'))
    assert lock.exists() and not (out/'payment_resolution.json').exists()
    assert shop.staged_offer(rows) is None  # never credit as a no-debit token transaction
    if home.called:assert read_message(out/'return_after_payment.json')['payment_status']=='readback_only'

@pytest.mark.parametrize('case',['moved','split','duplicate','conflict','overlay'])
def test_actual_terminal_lobby_map_join(case,monkeypatch):
    import arknights_daily_runtime_v12 as app
    ev=active()
    entries=terminal()
    if case=='split':entries[1:2]=[('海面上',784,428),('的星光',920,430)]
    if case=='duplicate':entries.append((ev['name'],943,412))
    if case=='conflict':entries[2]=('<别的活动>活动已开放',936,658)
    if case=='overlay':entries.append(('确认购买',1200,450))
    lobby=[(ev['name'],504,731),('浮空舱检修单',797,234),('天空生',840,478),('活展会',960,482)]
    frames=iter([[],entries,lobby,[('XZ-1',390,730),('XZ-2',710,530)]])
    taps=[]
    for k,v in dict(ACTIVE_EVENTS=[ev],_RUN_SUMMARY=port()._RUN_SUMMARY,
            _dismiss_event_tarot_reward=lambda:None,_enter_event_map_from_terminal_last_battle=lambda *_:None,
            log=Mock(),wait=Mock(),goto_terminal_main=lambda:True,get_state=lambda:'event_lobby',
            _visible_event_story_stages=lambda *_:{},_maa_task_queue_running=lambda:False,
            tap=lambda x,y:taps.append((x,y)),shot=lambda tag:tag+'_1.png',ocr=lambda _:next(frames)).items():
        monkeypatch.setattr(app,k,v)
    with route.boundary(app):ok=app.goto_event_map(ev)
    if case in ('moved','split'):
        assert ok is True
        assert taps==[(864,431) if case=='moved' else (852,429),(900,480)]
    else:assert not ok and taps==[]


def test_actual_tab_selection_reuses_current_card(monkeypatch):
    import arknights_daily_runtime_v12 as app
    evt=active()
    before=[('XZ-1',320,566),('XZ-2',950,700),('天空生活展会',870,847),('夜间开放区城',1266,856)]
    after=[('OPERATION',377,124),('XZ-EX-1',376,154),('天空生活展会',870,847),('夜间开放区域',1266,856)]
    frames=iter([before,after])
    monkeypatch.setattr(route,'standard_frame',lambda _:True)
    for k,v in dict(ACTIVE_EVENTS=[evt],_RUN_SUMMARY={},shot=lambda tag:tag+'_1.png',
            ocr=lambda _:next(frames),log=Mock(),tap=Mock(),wait=Mock(),_maa_task_queue_running=lambda:False,
            swipe=Mock(side_effect=AssertionError)).items():monkeypatch.setattr(app,k,v)
    with route.boundary(app):
        path,_,point=app._locate_event_stage('XZ-EX-1',event=evt)
    assert point==(376,154) and 'verify' in path
    app.tap.assert_called_once_with(1266,856)


@pytest.mark.parametrize('case',['shifted','overlay','ambiguous'])
def test_store_moved_hub_or_blocked(monkeypatch,tmp_path,case):
    import starlight_store_route_v1 as bridge
    event='星星不愿入睡'
    task=dict(kind='event_store',identity=dict(name='星光集市',currency='小仙女的赠礼'))
    rows=[('attention',952,125),('星星不愿人睡',996,480),('<星星不愿入睡>活动已开放',990,690)]
    if case=='overlay':rows.append(('确认购买',800,640))
    if case=='ambiguous':rows.append((event,240,664))
    lobby=[(event,483,871),('美梦时间',1294,810),('白日梦集',750,774),
           ('小仙女的赠礼',580,786),('星光集市',811,827)]
    shelf=[('星光集市',253,277),('小仙女的赠礼',366,84),('库存3',673,506)]
    scenes=iter([rows,lobby,shelf])
    def screen(*args):
        w=next(scenes);return dict(screenshot='local.png',items=w),w
    monkeypatch.setattr(bridge.gui,'observe',screen)
    monkeypatch.setattr('scan_retry_v1.recover',lambda a,p,w,**kw:w)
    app=NS(tap=Mock(),wait=Mock(),goto_main_menu=Mock(side_effect=AssertionError))
    actual=bridge.route(app,tmp_path,event,task)
    if case=='shifted':
        assert actual['items']==shelf
        assert [c.args for c in app.tap.call_args_list]==[(996,480),(811,777)]
    else:
        assert actual is None
        app.tap.assert_not_called()
