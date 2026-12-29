"""Resource-only infinite event exchanges. No MAA patch, no global spending default."""
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
import json,re
from ark_host.cooperation_v1 import read_message,atomic_json
from daily_event_toolbox_v1 import key,CN
import event_toolbox_gui_v1 as gui


def offers(rows,index):
    """Join the infinity badge to the name above it and price on the same card."""
    names={}
    for item,data in index.items():
        if (data.get('classifyType')=='MATERIAL' or item=='4001') and data.get('name'):
            names.setdefault(key(data['name']),[]).append(str(item))
    visible=[(key(t),x,y) for t,x,y in rows]
    found={}
    for text,x,y in visible:
        if text not in ('剩余∞','库存∞','限购∞') or y<310:continue
        titles=[t for t,u,v in visible if -60<u-x<210 and 53<y-v<145 and t in names]
        prices=[(int(t),u,v) for t,u,v in visible if 25<u-x<205 and 20<v-y<93
                and re.fullmatch('[1-9][0-9]{0,4}',t)]
        if len(titles)!=1 or len(prices)!=1 or len(names[titles[0]])!=1:continue
        item=names[titles[0]][0]
        if item in found:raise ValueError('duplicate unlimited item')
        price,u,v=prices[0]
        found[item]=dict(item_id=item,name=index[item]['name'],price=price,point=[u,v])
    return found


def last_event_day(calendar,event,now,client='Official'):
    """The last playable 04:00-to-04:00 day, not the later shop deadline."""
    from daily_event_toolbox_v1 import window
    matches=set()
    for story in calendar.get(client,{}).get('sideStoryStage',{}).values():
        activity=story.get('Activity') or {}
        if key(activity.get('StageName'))!=key(event):continue
        try:start,end=window(activity)
        except (KeyError,TypeError,ValueError,OverflowError):return False
        if start<=now<=end:matches.add((start,end))
    if len(matches)!=1:return False
    end=next(iter(matches))[1].astimezone(CN)
    if end.time()==datetime.min.time().replace(hour=4):end-=timedelta(microseconds=1)
    return (now.astimezone(CN)-timedelta(hours=4)).date()==(end-timedelta(hours=4)).date()


def cashout_window(calendar,event,task,now):
    """Materials first; allow the change on the last playable day or during exchange."""
    if not task.get('exchange_window'):
        return last_event_day(calendar,event,now)
    from daily_event_toolbox_v1 import window
    try:
        close=datetime.fromisoformat(task['identity']['closes'])
        if not now<close:return False
        matches=[window(a) for story in calendar['Official']['sideStoryStage'].values()
                 if (a:=story.get('Activity')) and key(a.get('StageName'))==key(event)]
        return len(matches)==1 and matches[0][0]<matches[0][1]<now
    except (AttributeError,TypeError,KeyError,ValueError):
        return False


def complete_catalog(cards,rows):
    return bool(cards) and len(cards)==sum(key(t) in ('剩余∞','库存∞','限购∞') for t,x,y in rows)


def choose(cards,counts,balance,targets=None,*,last_day=False):
    """The caller supplies cashout eligibility. LMD always ranks after materials."""
    from fractions import Fraction
    targets=targets or {}
    ranked=[]
    minimum=None
    if type(balance) is not int or balance<0:raise ValueError('invalid balance')
    if not cards:return dict(status='catalog_unknown',before=balance)
    for item,card in cards.items():
        if type(card['price']) is not int or card['price']<=0:raise ValueError('invalid price')
        if item=='4001' and not last_day:continue
        minimum=min(minimum or card['price'],card['price'])
        if card['price']>balance:continue
        stock=counts.get(item)
        target=targets.get(item,100)
        if item!='4001' and (type(stock) is not int or stock<0 or type(target) is not int or target<1):
            return dict(status='inventory_unknown',item_id=item)
        ranked.append(dict(card,stock=stock,target=target))
    if not ranked:return dict(status='no_affordable_offer',before=balance,minimum_eligible_price=minimum)
    ranked.sort(key=lambda c:(c['item_id']=='4001',Fraction(c['stock'],c['target']) if c['item_id']!='4001' else 0,
                              c['item_id']!='30012',c['price'],c['item_id']))
    pick=ranked[0]
    qty=balance//pick['price']
    return dict(pick,comparison=ranked,before=balance,quantity=qty,total=qty*pick['price'],status='ready')


def allocation(cards,counts,balance,targets=None,*,last_day=False):
    """Read-only projection; no coordinates or cached balance are reused to pay."""
    orders=[];stock=dict(counts)
    while balance:
        pick=choose(cards,stock,balance,targets,last_day=last_day)
        if pick['status']!='ready':break
        orders.append(pick)
        balance-=pick['total']
        if pick['item_id']!='4001':stock[pick['item_id']]+=pick['quantity']
    return dict(orders=orders,remaining=balance)

def policy(folder,task,now,*,app=None,scanned=False):
    folder=Path(folder).resolve()
    packet=read_message(folder.parent/'plan.json')
    root=folder.parents[3]
    config=read_message(root/'config/event_infinite_store.json')
    mode=getattr(app,'_AUTO_EVENT_CURRENCY',None)
    if mode is False or getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is not True:return
    if not config:
        if (mode is not True or getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',None) is not True
                or (root/'config/event_infinite_store.json').exists()
                or not re.fullmatch('[a-f0-9]{64}',packet.get('account_scope',''))):return
        config=dict(enabled=True,package=app.PKG,account_scope=packet['account_scope'])
    if config.get('enabled') is not True:return
    account=str(config.get('uid',''))
    shop=task.get('identity') or {}
    profile_scope=config.get('account_scope') if mode is True and not account else None
    if (task.get('kind')!='event_store' or task.get('finite_only') is not True
            or task.get('id')!='SS@Store@Begin' or task.get('status')!='requires_live_validation'
            or packet.get('backend')!='MAA.exe' or not shop.get('currency') or not shop.get('name')
            or not re.fullmatch('[a-f0-9]{64}',task.get('progress_key','')) or not task.get('stock_epoch')
            or not (profile_scope and profile_scope==packet.get('account_scope') or account.isdigit()
                    and packet.get('account_scope')==sha256(('Official:'+account).encode()).hexdigest())
            or packet.get('run_id')!=folder.parent.name or not packet.get('event')
            or folder.parent.parent!=root/'outputs/daily_event_extras'
            or not now<datetime.fromisoformat(shop['closes'])
            or (not profile_scope and not datetime.fromisoformat(config['not_before'])<=now)):
        return
    done=read_message(folder.parent.parent/'completed'/(task['progress_key']+'.json'))
    if (scanned or task['progress_key'] in config.get('confirmed_finite_epochs',[])
            or (done.get('progress_key')==task['progress_key'] and done.get('scope_complete') is True
                and done.get('evidence'))):return config


def quote(rows,name):
    """One-item offer only. Buttons are anchored to the selected product panel."""
    rows=[(key(t),x,y) for t,x,y in rows]
    if any(k in t for t,x,y in rows if x>1000 for k in ('是否','确认','取消','充值','网络异常','正在连接','源石','理智')):return
    def one(predicate):
        hits=[(t,x,y) for t,x,y in rows if predicate(t,x,y)]
        return hits[0] if len(hits)==1 else ('',0,0)
    def button(s):
        return one(lambda t,x,y:t==s and x>1000)
    title=key(name)
    if not one(lambda t,x,y:t==title and x<940 and 160<y<400)[0]:return
    content=[t for t,x,y in rows if x>1310 and 390<y<515]
    match=re.fullmatch(re.escape(title)+r'x([1-9][0-9]*)',''.join(content).replace('×','x'))
    if not match or (name!='龙门币' and match[1]!='1'):return
    sale,qty,pay=button('售价'),button('购买数量'),button('总计支付')
    most=button('最多')
    if (not all(p[0] for p in (sale,qty,pay,most,button('商品内容')))
            or not (sale[2]<qty[2]<most[2]<pay[2]) or most[1]-qty[1]<140):return
    def numeric(region):
        v=one(lambda t,x,y:t.isdigit() and region(x,y))[0]
        return int(v) if v else None
    price=numeric(lambda x,y:0<x-sale[1]<260 and abs(y-sale[2])<32)
    number=numeric(lambda x,y:abs(x-qty[1])<65 and abs(y-most[2])<34)
    total=numeric(lambda x,y:0<x-pay[1]<265 and abs(y-pay[2])<35)
    owned=one(lambda t,x,y:re.fullmatch('已有[0-9]+',t) and x>1500 and abs(y-sale[2])<40)[0]
    balance=gui.corner_balances(rows)
    if not one(lambda t,x,y:t=='剩余∞' and abs(x-qty[1])<140 and most[2]<y<pay[2])[0]:return
    if not price or (not owned and name!="龙门币") or number is None or len(balance)!=1:return
    return dict(price=price,balance=balance[0],stock=int(owned[2:]) if owned else None,pack=int(match[1]),qty=number,total=total,
                most=list(most[1:]),pay=list(pay[1:]))


def read_quote(app,frame,rows,name):
    if not gui.corner_balances(rows):
        from starlight_store_route_v1 import read_corner_amount
        hit=read_corner_amount(app,frame,rows)
        if hit:rows=[*rows,hit]
    q=quote(rows,name)
    if not q or q['total'] is not None:return q
    # Some readers drop the amount beside the coin. Two scales must agree.
    from poll_frames_v1 import image_of
    import cv2
    rec=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
    if not callable(rec):return q
    x,y=q['pay']
    if not (1260<x<1350 and 810<y<920):return q
    img=image_of(frame['screenshot'])
    roi=img[y-29:y+30,x+140:x+221]
    inner=img[y-22:y+25,x+145:x+219]
    vals,_=rec([roi,cv2.resize(inner,None,fx=2,fy=2)])
    if len(vals)==2 and vals[0][0]==vals[1][0] and all(t.isdigit() and c>=.90 for t,c in vals):
        q['total']=int(vals[0][0])
    return q


def inventory(app,now):
    data=read_message(Path(app.MAA_DEPOT_CACHE))
    synced=datetime.fromisoformat(data['syncTime'])
    if (data.get('done') is not True or not isinstance(data.get('data'),dict)
            or not timedelta(0)<=now-synced<=timedelta(hours=1)):
        raise ValueError('需要本轮新鲜仓库，不采用旧库存')
    return data['data'],data['syncTime']


def finite_pass(raw,limit):
    """A completed rightward pass contains only swipes and fully confirmed purchases."""
    if type(limit) is not int or limit<=0 or raw.get('trace_truncated'):return
    trace=[name for name,_ in raw.get('store_trace',[])]
    if not trace or trace[-1]!='Swipe' or trace.count('Swipe')!=limit:return
    paid=trace.count('PurchasedConfirm')
    counts={'Swipe':limit}
    if paid:counts.update(Purchase=paid,PurchasedConfirm=paid)
    actions=[name for name in trace if name!='Swipe']
    if (actions==['ClickItem','Purchase','PurchasedConfirm']*paid
            and raw.get('node_counts')==counts and raw.get('progress_events')==sum(counts.values())):
        return paid


def after_scan(app,folder,event,task,raw,observed):
    """Continue once on the same shelf and lease after MAA exhausted its finite pass."""
    from event_shop_settlement_v1 import store_lock
    from event_map_reuse_v1 import standard_frame
    from starlight_store_route_v1 import _zero_balance
    folder=Path(folder).resolve()
    if getattr(app,'_DAILY_POOL_STEP',None)!=str(folder) or not observed:return
    try:
        config=policy(folder,task,datetime.now(CN),app=app,scanned=True)
        if not config or app.PKG!=config['package'] or not getattr(app,'_RUN_MUTEX_HANDLE',None):return
        lock,bound=store_lock(folder)
        if (bound!=task or read_message(lock)!=dict(step=str(folder),status='submission_unsettled')
                or read_message(folder/'action.json')!=raw or (folder/'payment_resolution.json').exists()
                or app._maa_task_queue_running() is not False):return
        rules=read_message(Path(app._maa_install_root())/'resource/tasks/Stages/base.json')
        limit=rules['SS@Store@Swipe']['maxTimes']
        purchases=finite_pass(raw,limit)
        if (purchases is None
                or raw.get('node')!=task['id'] or raw.get('trace_truncated')
                or raw.get('native_return')!='completed' or not raw.get('taskid') or not raw.get('gui_pid')
                or not all(raw.get(k) is True for k in ('submitted','appended','native_started'))):return
        path,digest,rows=observed
        start=Path(raw['before']).resolve(strict=True)
        if (path!=folder/'after.png' or str(path)!=raw.get('after') or start.parent!=folder
                or path.stat().st_mtime_ns<=start.stat().st_mtime_ns or sha256(path.read_bytes()).digest()!=digest
                or not standard_frame(path) or not standard_frame(start)):return
        frame,rows=_zero_balance(app,task,dict(screenshot=str(path),items=rows),rows)
        balance=gui.corner_balances(rows)
        if not gui.page_ready(task,rows) or len(balance)!=1 or balance[0]<=0:return
        before=app.ocr(str(start))
        _,before=_zero_balance(app,task,dict(screenshot=str(start),items=before),before)
        initial=gui.corner_balances(before)
        if not gui.page_ready(task,before) or len(initial)!=1:return
        spent=initial[0]-balance[0]
        if (not purchases and spent!=0) or (purchases and spent<purchases):return
        if any(re.fullmatch(r'(?:剩余|库存|限购)[:：]?[1-9]\d*(?:件|份)?',key(t))
               for t,x,y in (rows if purchases else [*before,*rows]) if y>=310):return
        cards=offers(rows,read_message(Path(app.MAA_ITEM_INDEX)))
        if not complete_catalog(cards,rows):return
        last=cashout_window(read_message(Path(app.MAA_STAGE_ACTIVITY_CACHE)),event,task,datetime.now(CN))
        if not any(v['price']<=balance[0] and (k!='4001' or last) for k,v in cards.items()):return
        ledger=dict(before=initial[0],after=balance[0],total_spent=spent,confirmed=purchases,
                    limit=limit,frames=[sha256(start.read_bytes()).hexdigest(),digest.hex()])
    except (ValueError,TypeError,AttributeError,KeyError,OSError,IndexError):
        return
    return automatic(app,folder,event,task,config,scan=dict(native=raw,shelf=frame,ledger=ledger))


def automatic(app,folder,event,task,config,*,scan=None):
    """Buy in shortage order until no affordable resource remains. Never dispatch a second native task."""
    from event_shop_settlement_v1 import store_lock,reserve,resolved
    from starlight_store_close_v1 import return_from_shelf
    from event_map_reuse_v1 import standard_frame
    folder=Path(folder).resolve()
    journal=folder/'action.json'
    lock,bound=store_lock(folder)
    plan=read_message(folder.parent/'plan.json')
    run=folder.parent.name
    def check(ok,reason):
        if not ok:raise ValueError(reason)
    def idle():
        check(app._maa_task_queue_running() is False and getattr(app,'_RUN_MUTEX_HANDLE',None),'原控制权或队列变化')
    def enabled():
        return policy(folder,task,datetime.now(CN),app=app,scanned=scan is not None)==config
    if (not scan and (journal.exists() or lock.exists())) or (folder/'payment_resolution.json').exists():
        return dict(status='prior_payment_needs_readback',submitted=False)
    folder.mkdir(parents=True,exist_ok=True)
    result=dict(kind='infinite_material',run_id=run,node=task['id'],submitted=False,
                currency=task['identity']['currency'],status='needs_review')
    def capture(tag):
        idle()
        frame,rows=gui.observe(app,folder,'pool_'+tag)
        check(standard_frame(frame['screenshot']),'画面尺寸异常')
        if not gui.corner_balances(rows) and tag.startswith(('effect_', 'shelf_', 'corrected_')):
            from starlight_store_route_v1 import _zero_balance
            frame,rows=_zero_balance(app,task,frame,rows)
        return frame,rows
    def touch(point):
        idle();app.tap(*point);app.wait(1)
    def close():
        result['return_home']=return_from_shelf(app,folder)
        check(result['return_home']['status']=='home_verified','未核实回到首页')
    try:
        idle()
        check(bound==task and plan['event']==event and app.PKG==config['package'] and enabled(),
              '账号、期次或授权不匹配')
        index=read_message(Path(app.MAA_ITEM_INDEX))
        result.update(orders=[])
        before=scan['shelf'] if scan else gui.navigate(app,folder,event,task)
        check(before and standard_frame(before['screenshot']),'未到正确货架')
        rows=before['items']
        result['before']=before['screenshot']
        for i in range(8):
            check(gui.page_ready(task,rows) and len(gui.corner_balances(rows))==1,'货架或货币未核实')
            balance=gui.corner_balances(rows)[0]
            if not balance:
                close()
                return dict(result,status='verified_skip',reason='no_event_currency')
            cards=offers(rows,index)
            if cards and '4001' in cards:break
            if cards and i and cards==prior_cards:break
            prior_cards=cards
            if i==7:
                check(cards,'未找到无限材料区')
                break
            idle();app.swipe(1390,610,510,610,600);app.wait(2)
            before,rows=capture('shelf_'+str(i))
        def cashout():
            calendar=read_message(Path(app.MAA_STAGE_ACTIVITY_CACHE))
            return cashout_window(calendar,event,task,datetime.now(CN))
        if scan:result.update(finite_scan=scan['native'],finite_ledger=scan['ledger'])
        counts={}
        if any(k!='4001' and v['price']<=balance for k,v in cards.items()):
            counts,sync=inventory(app,datetime.now(CN))
            counts=dict(counts)
            result['inventory_sync']=sync
        opening=balance
        adjusted=set()
        catalog={k:v['price'] for k,v in cards.items()}
        result['shelf']=before['screenshot']
        def panel(tag):
            frame,w=capture(tag)
            q=read_quote(app,frame,w,pick['name'])
            check(q and q['price']==pick['price'] and q['balance']==balance,'报价不符')
            return q,frame['screenshot']
        while True:
            last=cashout()
            result['cashout_allowed']=last
            result['last_event_day']=last and not task.get('exchange_window',False)
            pick=choose(cards,counts,balance,config.get('targets'),last_day=last)
            if pick['status']=='no_affordable_offer':
                check(not balance or complete_catalog(cards,rows),'货架未读全，不能判定余额不足')
                result['stop']=pick
                break
            check(pick['status']=='ready','缺少库存，不能假定为零')
            item=pick['item_id']
            serial=str(len(result['orders']))+'_'+item
            if item=='4001':
                check(last and cashout() and pick['name']=='龙门币' and complete_catalog(cards,rows),
                      '不在清尾期或有未识别商品，不兑换龙门币')
            touch(pick['point'])
            q,path=panel('initial_'+serial)
            if item!='4001' and counts[item]!=q['stock']:
                check(item not in adjusted,'同一商品库存反复变化')
                counts[item]=q['stock']
                adjusted.add(item)
                revised=choose(cards,counts,balance,config.get('targets'),last_day=last)
                if revised['item_id']!=item:
                    idle();app.back();app.wait(2)
                    _,rows=capture('corrected_'+serial)
                    check(gui.page_ready(task,rows) and gui.corner_balances(rows)==[balance],'货架回读失败')
                    cards=offers(rows,index)
                    check({k:v['price'] for k,v in cards.items()}==catalog,'商品列表有变')
                    continue
                pick=revised
            check(1<=q['qty']<=pick['quantity'] and q['total']==q['qty']*pick['price'],'初始数量或金额异常')
            maximum=q['qty']<pick['quantity']
            if maximum:touch(q['most'])
            final,path=panel('before_pay_'+serial)
            if maximum and q['qty']<final['qty']<pick['quantity']:
                pick=dict(pick,quantity=final['qty'],total=final['qty']*pick['price'])
            check(final['stock']==q['stock'] and final['qty']==pick['quantity']
                  and final['total']==pick['total']<=balance and final['pack']==q['pack']
                  and (item!='4001' or cashout())
                  and task==store_lock(folder)[1] and enabled(),
                  '付款信息变化，不支付')
            idle()
            if scan and not result['orders']:
                check(read_message(journal)==scan['native'],'原生扫描记录已变化')
            elif not result['orders']:
                check(not journal.exists(),'已有支付，禁止重提')
                reserve(folder)
            check(read_message(lock).get('step')==str(folder),'锁归属变化，禁止支付')
            # Persist the final stock/quantity after a max cap or quote change.
            atomic_json(folder/('selection_'+serial+'.json'),pick)
            result.update(status='submission_unknown',submitted=None,pending=dict(pick,quote=path))
            atomic_json(journal,result)
            touch(final['pay'])
            result.update(submitted=True)
            closed=False
            expected=balance-pick['total']
            for i in range(5):
                frame,rows=capture('effect_'+serial+'_'+str(i))
                if (gui.page_ready(task,rows) and gui.corner_balances(rows)==[expected]
                        and not any('获得物资' in t or '商品内容' in t for t,x,y in rows)):break
                rewards=gui.label_hits(rows,'获得物资')
                if not closed and len(rewards)==1 and not gui.label_hits(rows,'总计支付'):
                    closed=True;touch(rewards[0])
                else:app.wait(1)
            else:raise ValueError('提交后余额未核定，保留支付锁')
            result['orders'].append(dict(item_id=item,item=pick['name'],unit_cost=pick['price'],
                quantity=pick['quantity'],pack=q['pack'],before=balance,after=expected,
                quote=path,shelf=frame['screenshot']))
            result.update(status='balance_verified',pending=None,after=frame['screenshot'])
            atomic_json(journal,result)
            if item!='4001':counts[item]+=pick['quantity']*q['pack']
            balance=gui.corner_balances(rows)[0]
            if balance:
                cards=offers(rows,index)
                check({k:v['price'] for k,v in cards.items()}==catalog,'商品列表变化，先核对余项')
        if not result['orders']:
            close()
            return dict(result,status='verified_skip',reason='no_affordable_offer')
        check(read_message(lock).get('step')==str(folder),'核账锁不匹配')
        effect=dict(kind='infinite_material',before=opening,after=balance,currency=result['currency'],
                    items=result['orders'],total_spent=opening-balance)
        result.update(status='effect_verified',verified_effect=effect)
        atomic_json(journal,result)
        resolved(folder,dict(status='infinite_purchase_verified',run_id=run,verified_effect=effect,
                             evidence=proofs(folder,effect['items'])))
        close()
        return result
    except Exception as exc:
        return dict(result,status='needs_review',detail=str(exc)[:240])


def proofs(folder,items):
    hashes=[]
    for item in items:
        for field in ('quote','shelf'):
            path=Path(item[field]).resolve(strict=True)
            if path.parent!=folder.resolve():raise ValueError('跨单证据')
            hashes.append(sha256(path.read_bytes()).hexdigest())
    return hashes

def dispatch(app,folder,event,task,*,prior_cleared=False):
    """Return None when finite-only behavior applies, never after an attempted exchange."""
    from event_shop_settlement_v1 import store_lock
    if task.get('kind')!='event_store' or getattr(app,'_EVENT_TOOLBOX_AUTO_SPEND_ALLOWED',True) is not True:return
    config=policy(folder,task,datetime.now(CN),app=app)
    if not config:return
    folder=Path(folder).resolve()
    packet=read_message(folder.parent/'plan.json')
    if not prior_cleared and any(r.get('status') not in ('effect_verified','verified_skip') for r in packet.get('results',[])):
        return dict(status='needs_review',submitted=False,detail='前序步骤未决')
    if store_lock(folder)[0].exists() or (folder/'action.json').exists():
        return dict(status='prior_payment_needs_readback',submitted=False)
    return automatic(app,folder,event,task,config)


def reconcile_pending(folder,engine,*,apply=False):
    """Re-read an interrupted infinite basket from this step only. No live inputs."""
    from types import SimpleNamespace
    from event_shop_settlement_v1 import store_lock,resolved
    from starlight_store_route_v1 import _zero_balance
    from event_map_reuse_v1 import standard_frame
    folder=Path(folder).resolve()
    plan=folder.parent/'plan.json'
    journal=folder/'action.json'
    run=folder.parent.name
    lock,task=store_lock(folder)
    packet=read_message(plan)
    row=read_message(journal)
    def require(ok):
        if not ok:raise ValueError('原单、支付锁或逐笔实图不符；不作核销')
    from event_shop_settlement_v1 import store_index
    index=store_index(folder,packet)
    require(index is not None and packet['backend']=='MAA.exe')
    result=packet['results'][index]
    token=dict(step=str(folder),status='submission_unsettled')
    require(read_message(lock)==token and not (folder/'payment_resolution.json').exists()
            and row.get('kind')=='infinite_material' and row['run_id']==run
            and row['node']==task['id']==result['id'] and row['currency']==task['identity']['currency']
            and row['status']=='submission_unknown' and row['submitted'] is None
            and result['submitted'] is True and result['status']=='needs_review'
            and all(result.get(k)==v for k,v in row.items() if k not in ('status','submitted')))
    original=dict(action=row,plan=packet)
    observations={}
    app=SimpleNamespace(_ocr_engine=engine)
    def scan(path):
        require(path.resolve().parent==folder and standard_frame(path))
        h=sha256(path.read_bytes()).hexdigest()
        observations[path]=h
        data,_=engine(str(path))
        rows=[(key(t),int((b[0][0]+b[2][0])/2),int((b[0][1]+b[2][1])/2)) for b,t,_ in data]
        return dict(screenshot=str(path),items=rows),rows
    items=[]
    for n in range(len(row['orders'])+1):
        pending=n==len(row['orders'])
        entry=row['pending'] if pending else row['orders'][n]
        code=entry['item_id']
        require(re.fullmatch('[0-9]+',code))
        serial=str(n)+'_'+code
        selection=folder/('selection_'+serial+'.json')
        pick=read_message(selection)
        observations[selection]=sha256(selection.read_bytes()).hexdigest()
        path=folder/('pool_before_pay_'+serial+'.png')
        require(entry['quote']==str(path) and pick['item_id']==code and
                (not pending or entry==dict(pick,quote=str(path))))
        quote_data=read_quote(app,*scan(path),pick['name'])
        require(quote_data and quote_data['price']==pick['price'] and
                quote_data['balance']==pick['before'] and quote_data['qty']==pick['quantity'] and
                quote_data['total']==pick['total']==pick['quantity']*pick['price']>0 and
                (not items or items[-1]['after']==pick['before']))
        due=pick['before']-pick['total']
        require(due>=0)
        shots=sorted(folder.glob('pool_effect_'+serial+'_[0-4].png'))
        require(len(shots)>=2)
        _,award=scan(shots[0])
        require(gui.label_hits(award,'获得物资') and gui.label_hits(award,pick['name']))
        image,words=scan(shots[-1])
        _,words=_zero_balance(app,task,image,words)
        require(gui.page_ready(task,words) and gui.corner_balances(words)==[due]
                and not gui.label_hits(words,'获得物资'))
        item=dict(item_id=code,item=pick['name'],unit_cost=pick['price'],quantity=pick['quantity'],
                  pack=quote_data['pack'],before=pick['before'],after=due,quote=str(path),shelf=str(shots[-1]))
        require(pending or item==entry)
        items.append(item)
    effect=dict(kind='infinite_material',before=items[0]['before'],after=due,currency=row['currency'],
                items=items,total_spent=items[0]['before']-due)
    proof=dict(status='infinite_purchase_verified',run_id=run,verified_effect=effect,
               evidence=proofs(folder,items),source='original_frame_reconciliation',
               sources={f.name:h for f,h in observations.items()})
    if not apply:return proof
    require(read_message(lock)==token and row==read_message(journal) and packet==read_message(plan)
            and not (folder/'payment_resolution.json').exists()
            and all(sha256(f.read_bytes()).hexdigest()==h for f,h in observations.items()))
    audit=folder/'before_reconciliation.json'
    with audit.open('x',encoding='utf8') as fp:json.dump(original,fp,ensure_ascii=False)
    updated=dict(row,status='effect_verified',submitted=True,pending=None,orders=items,
                 after=items[-1]['shelf'],verified_effect=effect)
    atomic_json(journal,updated)
    atomic_json(plan,dict(packet,status='effect_verified',
                         results=[*packet['results'][:index],dict(updated,id=task['id'])]))
    resolved(folder,proof)
    return proof


def payment(path,step):
    packet=read_message(path)
    folder=Path(path).parent/('step-'+str(step))
    task=packet['tasks'][step]
    record=read_message(folder/'action.json')
    proof=read_message(folder/'payment_resolution.json')
    effect=record.get('verified_effect') or {}
    items=effect.get('items') or []
    before,after=effect.get('before'),effect.get('after')
    from event_shop_settlement_v1 import store_lock
    if (proof.get('status')!='infinite_purchase_verified' or proof.get('verified_effect')!=effect
            or record.get('run_id')!=packet['run_id'] or proof.get('run_id')!=packet['run_id']
            or record.get('status')!='effect_verified' or record.get('submitted') is not True
            or store_lock(folder)[0].exists() or not items or type(before) is not int or type(after) is not int
            or after<0 or before-after!=effect.get('total_spent')
            or effect.get('currency')!=task['identity']['currency']):return
    current=before
    for line in items:
        qty,unit=line.get('quantity'),line.get('unit_cost')
        if (type(qty) is not int or type(unit) is not int or min(unit,qty)<=0 or not line.get('item')
                or line.get('before')!=current or line.get('after')!=current-qty*unit):return
        current-=qty*unit
    if current!=after or proof.get('evidence')!=proofs(folder,items):return
    prefix=''
    if 'finite_scan' in record or 'finite_ledger' in record:
        raw=record['finite_scan']
        ledger=record['finite_ledger']
        paths=[Path(raw[k]).resolve(strict=True) for k in ('before','after')]
        count=finite_pass(raw,ledger['limit'])
        if (count is None or count!=ledger['confirmed'] or ledger['after']!=before
                or raw.get('native_return')!='completed' or raw.get('submitted') is not True
                or ledger['before']-before!=ledger['total_spent']
                or (ledger['total_spent']<count if count else ledger['total_spent']!=0)
                or any(p.parent!=folder.resolve() for p in paths)
                or [sha256(p.read_bytes()).hexdigest() for p in paths]!=ledger['frames']):return
        if count:
            prefix=f"有限商品成交{count}笔，{effect['currency']} {ledger['before']} → {before}。"
    summary='、'.join(f"{i['item']}×{i['quantity']*i['pack']}" for i in items)
    return dict(status='purchase_verified',run_id=packet['run_id'],items=items,
        summary=prefix+f"{task['identity']['name']}无限池：{summary}，{effect['currency']} {before} → {after}。",
        evidence=str(folder/'payment_resolution.json'))
