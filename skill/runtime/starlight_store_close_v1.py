"""Settle the just-returned DS store operation before passing control to the daily tail."""
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
import json,re
import event_toolbox_gui_v1 as gui
from ark_host.cooperation_v1 import atomic_json,read_message
from event_shop_settlement_v1 import read_stock,store_lock

def readback_words(rows):
    # Only the DS readback path: the reviewed coin icon can OCR as a leading
    # colon in the balance corner, not in a price, date or quantity field.
    return [(re.sub(r'^[:：](?=\d{1,8}$)','+',gui.key(t))
             if 1600<=x<=1920 and 0<=y<=145 else gui.key(t),x,y) for t,x,y in rows]

def tracked(original):
    def consume(state,line,pid,node):
        original(state,line,pid,node)
        marker='append_callback | SubTaskCompleted '
        if (node!='SS@Store@Begin' or f'[Px{pid}]' not in line or marker not in line or
                not state.get('appended') or not state.get('taskid') or state.get('native_return')):return
        try:msg=json.loads(line.partition(marker)[2])
        except ValueError:return
        if msg.get('taskid')!=state['taskid'] or msg.get('taskchain')!='Custom' or node not in (msg.get('first') or []):return
        d=msg.get('details') or {};name=d.get('task');result=d.get('result') or {}
        if name in ('ClickItem','Swipe','Purchase','PurchasedConfirm','UnderfundedOCR','Underfunded'):
            trace=state.setdefault('store_trace',[])
            if len(trace)>=128:state['trace_truncated']=True;return
            rect=result.get('rect') if result.get('template')=='SS@Store@ClickItem.png' else None
            trace.append([name,rect if name=='ClickItem' else result.get('text') if name=='UnderfundedOCR' else None])
    return consume

def detail(rows):
    rows=readback_words(rows)
    def region(l,t,r,b):
        return [gui.key(s) for s,x,y in rows if l<=x<=r and t<=y<=b]
    def one(values):return values[0] if len(values)==1 else None
    money=one(gui.corner_balances(rows))
    prices={int(s[1:]) for s in region(1310,245,1520,355) if re.fullmatch(r'[¥￥]\d+',s)}
    # DS can OCR the price icon and digits as separate tokens. Accept a
    # numeric price only in its own slot, aligned to the express price label.
    # Do not read the quantity, inventory or another panel's digits as price.
    price_labels=[y for t,x,y in rows if gui.key(t)=='售价' and 1200<=x<=1310 and 255<=y<=335]
    if len(price_labels)==1 and '商品内容' in region(1130,407,1320,504):
        prices.update(int(gui.key(t)) for t,x,y in rows
                      if 1390<=x<=1510 and abs(y-price_labels[0])<=17
                      and re.fullmatch(r'\d+',gui.key(t)))
    price=next(iter(prices)) if len(prices)==1 else None
    title=one(region(120,210,650,345))
    if (money is None or price is None or not 0<=money<price or not title or
            title not in region(1335,408,1540,504) or '购买数量' not in region(1200,510,1540,604) or
            region(1300,597,1450,665)!=['0'] or '总计支付' not in region(1180,805,1490,925)):return None
    return title,price,money

def underfunded_picker(rows):
    """MAA already reported zero. Identify only the panel we can back out of."""
    rows=readback_words(rows)
    if any(any(k in t for k in ('确认','是否','取消','网络异常','正在连接','充值','购买成功'))
           for t,_,_ in rows):return
    if not {'购买数量','总计支付','商品内容'} <= {t for t,_,_ in rows}:return
    titles={t for t,x,y in rows if x<950 and 180<y<390}
    # V6 can combine the pack-size suffix with the item label. Keep
    # the entire title (including volume numbers); only accept a single unit.
    content={t for t,x,y in rows if x>1100 and 390<y<520}
    names={t for t in titles if t and {t,t+'x1',t+'×1'} & content}
    if len(names)!=1:return
    # Contradictory visible input means a different state. Missing numbers
    # do not trigger another OCR pass and never establish a payment.
    if any(re.fullmatch(r'\d+',t) and int(t)>0 and
           (1300<x<1450 and 597<y<665 or 1460<x<1520 and 837<y<898) for t,x,y in rows):return
    return names.pop(),tuple(gui.corner_balances(rows))


def same_picker(first,current):
    """Missing digits are not a conflict. Two actual, different balances are."""
    if not first or not current or first[0]!=current[0]:return False
    a,b=first[1],current[1]
    return len(a)<=1 and len(b)<=1 and (not a or not b or a==b)


def returned_shelf(task,rows):
    """Navigation only. A shelf need not be ready for a second purchase."""
    if gui.page_ready(task,rows):return True
    name=(task.get('identity') or {}).get('name')
    labels=[gui.key(t) for t,x,y in rows]
    return bool(name and gui.label_hits(rows,name) and any('关闭时间' in t for t in labels)
                and gui._stock(labels) and not any(k in t for t in labels for k in
                    ('确认','是否','取消','购买数量','总计支付','商品内容','网络异常','正在连接')))


def finite_cards(rows):
    # Bind name, finite quantity and unit price on *one card*. Ignore partial/obscured cards.
    labels=[(s,x,y) for s,x,y in rows if re.search(r'[\u4e00-\u9fff]',s) and
            not s.startswith('剩余') and not s.startswith('库存') and 320<y<950]
    cards={}
    for s,x,y in labels:
        read=read_stock(rows,[s])
        if read:cards[s]=(x,y,*read[1][s])
    return cards

def basket(task,raw,before,a,b):
    if not all(gui.page_ready(task,rows) for rows in (before,a,b)):return
    coins=[gui.corner_balances(rows) for rows in (before,a,b)]
    if any(len(v)!=1 for v in coins) or coins[1]!=coins[2] or coins[0][0]<=coins[1][0]:return
    old=finite_cards(before);one=finite_cards(a);two=finite_cards(b)
    trace=raw.get('store_trace') or [];nodes=raw.get('node_counts') or {};items={}
    if raw.get('trace_truncated') or not trace or nodes.get('PurchasedConfirm',0)<=0:return
    for name,(_,_,start,unit) in old.items():
        if name not in one or name not in two or one[name][2:]!=two[name][2:]:continue
        end,price=one[name][2:]
        if unit!=price or end>start:return
        if end<start:items[name]=(start,end,unit)
    # Offscreen after MAA scrolled: only a *single remaining unit* is unambiguous.
    # Anchor the native first click to its original visible card, before any swipe.
    if [n for n,_ in trace[:3]]==['ClickItem','Purchase','PurchasedConfirm']:
        rect=trace[0][1]
        if isinstance(rect,list) and len(rect)==4 and all(type(v)==int for v in rect) and rect[2:]==[83,46]:
            x,y=(rect[0]+rect[2]/2)*1.5,(rect[1]+rect[3]/2)*1.5
            hits=[k for k,(nx,ny,_,u) in old.items() if 30<x-nx<255 and 90<y-ny<205 and
                  len([1 for t,px,py in before if t==str(u) and 0<x-px<125 and abs(py-y)<24])==1]
            if len(hits)==1 and old[hits[0]][2]==1:
                k=hits[0]
                if k in one or k in two:
                    if k not in items:return
                else:items[k]=(1,0,old[k][3])
    cost=sum((s-e)*u for s,e,u in items.values())
    if len(items)!=nodes['PurchasedConfirm'] or cost!=coins[0][0]-coins[1][0]:return
    return dict(kind='finite_purchase',currency=task['identity']['currency'],before=coins[0][0],after=coins[1][0],
                items=[dict(item=k,stock_before=s,stock_after=e,quantity=s-e,unit_cost=u,limited=True) for k,(s,e,u) in items.items()],
                total_spent=cost,whole_store_empty=False)

def after_words(app,path,captured):
    from hashlib import sha256
    if captured and path==captured[0] and sha256(path.read_bytes()).digest()==captured[1]:
        return captured[2]
    return app.ocr(str(path))


def settle(app,folder,task,raw,observed=None):
    def idle():return app._maa_task_queue_running() is False
    def words(p):return readback_words(app.ocr(str(p)))
    def observe(tag):
        frame,rows=gui.observe(app,folder,tag)
        return frame,readback_words(rows)
    folder=folder.resolve();lock,_=store_lock(folder)
    from event_store_compat_v1 import admitted
    if task.get('finite_only') is not True or not admitted(folder.parent.parent,task,read_message(folder.parent/'plan.json')):return
    if (not idle() or raw!=read_message(folder/'action.json') or read_message(lock).get('step')!=str(folder)
            or not raw.get('gui_pid') or not raw.get('taskid') or raw.get('native_return')!='completed'
            or raw.get('native_started') is not True or raw.get('submitted') is not True):return
    before,after=[Path(raw[k]).resolve(strict=True) for k in ('before','after')]
    if any(p.parent!=folder for p in (before,after)):return
    from PIL import Image
    for p in (before,after):
        with Image.open(p) as img:
            if img.size!=(1920,1080):return
    old=words(before)
    if not gui.page_ready(task,old):return
    row,now=observe('post_gui_current')
    if not returned_shelf(task,now):
        trace=raw.get('store_trace') or []
        if not trace or raw.get('trace_truncated') or trace[-1]!=['UnderfundedOCR','0']:return
        panel=underfunded_picker(now)
        if (not same_picker(underfunded_picker(after_words(app,after,observed)),panel) or not idle()
                or raw!=read_message(folder/'action.json') or read_message(lock).get('step')!=str(folder)):return
        app.tap(64,55)  # observed top-left back on the verified 1920x1080 detail, not purchase
        for n in range(3):
            app.wait(1);row,now=observe(f'store_return_{n}')
            if returned_shelf(task,now):break
        else:return
    if not idle():return
    app.wait(1.2);second,fresh=observe('store_stock_readback')
    effect=basket(task,raw,old,now,fresh)
    if not returned_shelf(task,fresh) or not idle():return
    if effect:
        effect['additional_evidence']=[row['screenshot'],second['screenshot']]
        from daily_event_toolbox_v1 import accept_observed_effect
        accept_observed_effect(folder.parent/'plan.json',int(folder.name.split('-')[1]),before,after,effect)
    # Navigation and economic evidence settle independently. If the basket
    # cannot be verified, keep the original lock and still leave the known
    # shelf safely for the rest of daily. Never submit another purchase here.
    ret=return_from_shelf(app,folder)
    ret['payment_status']='effect_verified' if effect else 'readback_only'
    ret['stock_evidence']=[row['screenshot'],second['screenshot']]
    atomic_json(folder/'return_after_payment.json',ret)
    return bool(effect)


def return_from_shelf(app,folder):
    """The caller has just verified a shelf or a non-payable staged offer."""
    def idle():return app._maa_task_queue_running() is False
    ret={'status':'home_unverified'}
    if idle():
        app.tap(330,55)
        for n in range(3):
            app.wait(1);frame,menu=gui.observe(app,folder,f'after_store_shortcut_{n}')
            home=[(x,y) for x,y in gui.label_hits(menu,'首页') if 40<=x<=280 and 250<=y<=500]
            if len(home)==1 and sum(bool(gui.label_hits(menu,k)) for k in ('终端','基建','公开招募','档案'))>=3 and idle():
                app.tap(*home[0])
                from daily_medal_home_recovery_v1 import is_home
                for j in range(3):
                    app.wait(1);frame,home_words=gui.observe(app,folder,f'after_store_home_{j}')
                    if is_home(home_words):
                        ret=dict(status='home_verified',evidence=frame['screenshot']);break
                break
    return ret

def staged_offer(words, *, navigation=False):
    """Read a staged token offer, not a quantity picker or payment confirmation."""
    rows=readback_words(words)
    balances=gui.corner_balances(rows)
    if len(balances)!=1:return None
    if any(any(w in t for w in ('确认','是否','取消','购买数量','网络异常','正在连接'))
           for t,_,_ in rows):return None
    staged=any(re.fullmatch(r'阶段[1-9]',t) for t,_,_ in rows)
    if not staged and not navigation:return None
    if not any(t=='商品内容' for t,_,_ in rows):return None
    def right(label):
        anchors=[(x,y) for t,x,y in rows if t==label]
        if len(anchors)!=1:return None
        x,y=anchors[0]
        prices=[int(t) for t,u,v in rows if 0<u-x<300 and abs(v-y)<20 and re.fullmatch(r'\d+',t)]
        return prices[0] if len(prices)==1 else None
    price=right('售价')
    if not price or price!=right('支付') or balances[0]>=price:return None
    if not staged:
        # Fixed-price goods can show a different reward (e.g. conversion on a rerun).
        # This is a navigation hint only; never use this shape to settle payment.
        if any(w in t for t,_,_ in rows for w in ('阶段','的信物','总计支付','关闭时间','是否','售罄')):return
        def pos(label):
            hits=[(x,y) for t,x,y in rows if t==label]
            return hits[0] if len(hits)==1 else None
        sale,content,pay=map(pos,('售价','商品内容','支付'))
        if not (sale and content and pay and sale[1]<content[1]<pay[1] and
                max(sale[0],content[0],pay[0])-min(sale[0],content[0],pay[0])<240):return
        titles=[t for t,x,y in rows if sale[0]-x>350 and abs(y-sale[1])<50 and re.search('[一-龥]',t)]
        if len(titles)!=1:return
        return 'fixed',titles[0],price,balances[0]
    titles=[t for t,_,_ in rows if t.endswith('的信物') and t[0] not in '·•・']
    if len(titles)!=1 or sum(t.lstrip('·•・')==titles[0] for t,_,_ in rows)!=2:return None
    return titles[0],price,balances[0]


def leave_staged_offer(app,folder,task,raw,observed=None):
    """Return only. Never clear a payment lock or infer a purchase from navigation."""
    trace=raw.get('store_trace') or []
    zero=bool(trace and trace[-1]==['UnderfundedOCR','0'])
    if (raw.get('native_return')!='completed' or raw.get('native_started') is not True
            or not raw.get('taskid') or not raw.get('gui_pid') or raw.get('trace_truncated')
            or not trace or not raw.get('after')
            or app._maa_task_queue_running() is not False):return
    folder=Path(folder).resolve()
    lock,bound=store_lock(folder)
    if (bound!=task or read_message(lock).get('step')!=str(folder)
            or read_message(folder/'action.json')!=raw or (folder/'return_after_payment.json').exists()):return
    from event_map_reuse_v1 import standard_frame
    captured=Path(raw['after']).resolve()
    if captured.parent!=folder or not standard_frame(captured):return
    if trace[-1][0] in ('Swipe','PurchasedConfirm'):
        # A finished native scan can leave an ordinary shelf, not an offer.
        # Its last frame is already fresh. Return without settling any debit.
        if raw.get('submitted') is not True or raw.get('node')!=task.get('id'):return
        rows=after_words(app,captured,observed)
        if any(k in gui.key(t) for t,x,y in rows for k in ('确认','是否','取消','购买数量','总计支付',
                '商品内容','货币不足','获得物资','网络异常','正在连接')):return
        if not returned_shelf(task,rows):return
        result=return_from_shelf(app,folder)
        result.update(payment_status='readback_only',panel='shelf',shelf_evidence=str(captured))
        atomic_json(folder/'return_after_payment.json',result)
        return
    if not zero and trace[-1][0]!='Underfunded':return
    # Ordinary limited items end on the zero-quantity picker, not the token panel.
    def read_offer(words):
        return underfunded_picker(words) if zero else staged_offer(words,navigation=True)
    offer=read_offer(after_words(app,captured,observed))
    if not offer:return
    fixed=not zero and offer[0]=='fixed'
    if fixed and (len(trace)<2 or trace[-2][0]!='Purchase'):return
    fresh,words=gui.observe(app,folder,'quantity_recheck' if zero else
                            'fixed_offer_recheck' if fixed else 'staged_offer_recheck')
    if not standard_frame(fresh['screenshot']):return
    now=read_offer(words)
    if not (same_picker(offer,now) if zero else now==offer):return
    if zero or fixed:
        if (raw.get('node')!=task.get('id') or raw.get('submitted') is not True
                or read_message(lock).get('step')!=str(folder) or app._maa_task_queue_running() is not False):return
        app.back()
        for n in range(3):
            app.wait(1)
            shelf,rows=gui.observe(app,folder,f'store_return_{n}')
            if standard_frame(shelf['screenshot']) and returned_shelf(task,rows):break
        else:return
    result=return_from_shelf(app,folder)
    result.update(payment_status='readback_only',offer_evidence=fresh['screenshot'],
                  panel='fixed_price' if fixed else 'zero_quantity' if zero else 'staged_token')
    atomic_json(folder/'return_after_payment.json',result)


def scan_only(folder,ocr=None,*,apply=False,observed=None):
    """One completed finite scan, never a season stock certificate."""
    from hashlib import sha256
    from event_shop_settlement_v1 import resolved
    from event_map_reuse_v1 import standard_frame
    folder=Path(folder).resolve()
    plan=read_message(folder.parent/'plan.json')
    from event_shop_settlement_v1 import store_index
    index=store_index(folder,plan,during_submit=observed is not None)
    if (plan.get('backend')!='MAA.exe' or index is None or not plan.get('event')
            or (folder.parent/'supervised_continuation.json').exists()):return
    lock,task=store_lock(folder)
    raw=read_message(folder/'action.json')
    ret=read_message(folder/'return_after_payment.json')
    trace=raw.get('store_trace') or []
    if (task.get('kind')!='event_store' or task.get('id')!='SS@Store@Begin'
            or task.get('finite_only') is not True or task.get('status')!='requires_live_validation'
            or raw.get('node')!=task['id'] or raw.get('status')!='gui_submitted_effect_pending'
            or raw.get('native_return')!='completed' or not all(raw.get(k) is True for k in
                ('submitted','appended','native_started')) or not raw.get('gui_pid') or not raw.get('taskid')
            or raw.get('trace_truncated') or not trace or trace!=[['Swipe',None]]*len(trace)
            or raw.get('node_counts')!={'Swipe':len(trace)} or raw.get('progress_events')!=len(trace)
            or ret.get('status')!='home_verified' or ret.get('panel')!='shelf'
            or ret.get('shelf_evidence')!=raw.get('after')):return
    rows=(plan.get('results') or [])[index:]
    if rows:
        if len(rows)!=1 or rows[0].get('id')!=task['id']:return
        if any(rows[0].get(k)!=v for k,v in raw.items() if k!='status'):return
        if rows[0].get('status') not in ('verified_skip',raw['status']):return
    elif observed is None:return
    before,after,home=[Path(p).resolve(strict=True) for p in (raw['before'],raw['after'],ret['evidence'])]
    if (any(p.parent!=folder or not standard_frame(p) for p in (before,after,home))
            or after.name!='after.png' or not home.name.startswith('after_store_home_')
            or not before.stat().st_mtime_ns < after.stat().st_mtime_ns < home.stat().st_mtime_ns):return
    def hashes():
        return [sha256(p.read_bytes()).hexdigest() for p in
                (before,after,home,folder/'action.json',folder/'return_after_payment.json')]
    evidence=hashes()
    if len(set(evidence[:3]))!=3:return
    proof=folder/'payment_resolution.json'
    def amount(path):
        if observed and path==observed[0] and observed[1].hex()==evidence[1]:
            words=observed[2]
        else:words=[(gui.key(t),x,y) for t,x,y in ocr(str(path))]
        corners=gui.corner_balances(words)
        if len(corners)==1 and gui.page_ready(task,words):return corners[0]
    if ocr is None:
        if apply or lock.exists() or not proof.is_file():return
        balance=read_message(proof).get('before')
    else:
        if proof.exists() or read_message(lock)!={'status':'submission_unsettled','step':str(folder)}:return
        balance=amount(before)
        if balance is None or amount(after)!=balance:return
    if type(balance)!=int or balance<=0:return
    result=dict(status='verified_no_debit',reason='finite_scan_only',run_id=plan['run_id'],
                event=plan['event'],account_scope=plan['account_scope'],identity=task['identity'],
                currency=task['identity']['currency'],gui_pid=raw['gui_pid'],taskid=raw['taskid'],
                before=balance,after=balance,items=[],total_spent=0,whole_store_empty=False,evidence=evidence)
    if ocr is None:return result if read_message(proof)==result else None
    if apply:
        if (hashes()!=evidence or plan!=read_message(folder.parent/'plan.json') or proof.exists()
                or read_message(lock)!={'status':'submission_unsettled','step':str(folder)}):return
        resolved(folder,result)
    return result


def no_debit(folder,ocr,*,apply=False):
    """One failed staged-token offer only. Not a stock clear or an admission."""
    from event_map_reuse_v1 import standard_frame
    from event_shop_settlement_v1 import resolved
    from hashlib import sha256
    folder=Path(folder).resolve()
    lock,task=store_lock(folder)
    action=read_message(folder/'action.json')
    ret=read_message(folder/'return_after_payment.json')
    trace=action.get('store_trace') or []
    if (task.get('id')!='SS@Store@Begin' or task.get('finite_only') is not True
        or action.get('node')!=task['id'] or action.get('status')!='gui_submitted_effect_pending'
        or not all(action.get(k) is True for k in ('submitted','appended','native_started'))
        or action.get('trace_truncated') or action.get('native_return')!='completed'
        or not action.get('taskid') or not action.get('gui_pid')
        or action.get('node_counts')!={'Purchase':1} or action.get('progress_events')!=1
        or [x[0] for x in trace]!=['ClickItem','Purchase','Underfunded']
        or ret.get('status')!='home_verified' or not ret.get('offer_evidence')
        or read_message(lock).get('step')!=str(folder)
        or (folder/'payment_resolution.json').exists()):return
    paths=[Path(name).resolve(strict=True) for name in (action['before'],action['after'],ret['offer_evidence'])]
    if (any(p.parent!=folder or not standard_frame(p) for p in paths)
        or paths[1:]!=[folder/'after.png',folder/'staged_offer_recheck.png']
        or not paths[0].stat().st_mtime<paths[1].stat().st_mtime<paths[2].stat().st_mtime):return
    proof=[sha256(p.read_bytes()).hexdigest() for p in paths]
    before,after,fresh=[readback_words(ocr(str(p))) for p in paths]
    offer=staged_offer(after)
    if not offer or offer!=staged_offer(fresh) or not gui.page_ready(task,before):return
    name,price,balance=offer
    rect=trace[0][1]
    if (not rect or len(rect)!=4 or not all(type(v)==int for v in rect)
        or gui.corner_balances(before)!=[balance] or balance>=price):return
    x,y,w,h=rect
    x,y=(x+w/2)*1.5,(y+h/2)*1.5
    if not (any(t==name and abs(i-x)<260 and 70<y-j<210 for t,i,j in before)
            and any(t==str(price) and abs(i-x)<180 and abs(y-j)<34 for t,i,j in before)
            and any(re.sub('[，,。 ]','',t)=='货币不足无法购买' for t,_,_ in after)):return
    result=dict(status='verified_no_debit',reason='underfunded_staged_offer',run_id=folder.parent.name,
                gui_pid=action['gui_pid'],taskid=action['taskid'],currency=task['identity']['currency'],
                item=name,price=price,before=balance,after=balance,items=[],total_spent=0,
                evidence=proof,whole_store_empty=False)
    if apply:
        if (read_message(folder/'action.json')!=action or read_message(lock).get('step')!=str(folder)
                or read_message(folder/'return_after_payment.json')!=ret or store_lock(folder)!=(lock,task)
                or (folder/'payment_resolution.json').exists()
                or [sha256(p.read_bytes()).hexdigest() for p in paths]!=proof):return
        resolved(folder,result)
    return result


@contextmanager
def collect_new(*,defer_basket=False):
    new=[];attempt=gui.attempt
    def call(app,folder,event,task):
        if task.get('kind')!='event_store' or task.get('id')!='SS@Store@Begin' or task.get('finite_only') is not True:
            return attempt(app,folder,event,task)
        first=not (Path(folder)/'action.json').exists()
        observed=None
        original=gui.observe
        def remember(port,out,tag):
            nonlocal observed
            row,words=original(port,out,tag)
            if tag=='after':
                from hashlib import sha256
                path=Path(row['screenshot']).resolve()
                observed=(path,sha256(path.read_bytes()).digest(),words)
            return row,words
        with patch.object(gui,'consume_log',tracked(gui.consume_log)),patch.object(gui,'observe',remember):
            result=attempt(app,folder,event,task)
        if first and result.get('submitted') is True:
            last=(result.get('store_trace') or [[None]])[-1][0]
            if last=='Swipe' and getattr(app,'_DAILY_POOL_STEP',None):
                from event_infinite_store_v1 import after_scan
                basket=after_scan(app,folder,event,task,result,observed)
                if basket is not None:return basket
            # Only the daily basket consumer has a second stock read pending.
            if (defer_basket and last!='Underfunded' and event=='星星不愿入睡'
                    and (task.get('identity') or {}).get('name')=='星光集市'):
                new.append((Path(folder),task,result,observed))
            else:
                leave_staged_offer(app,folder,task,result,observed)
                if last in ('Swipe','Underfunded') and (Path(folder)/'return_after_payment.json').exists():
                    try:
                        if last=='Swipe':
                            proof=scan_only(folder,app.ocr,apply=True,observed=observed)
                        else:
                            proof=no_debit(folder,app.ocr,apply=True)
                    except (OSError,ValueError,KeyError,TypeError,IndexError):
                        proof=None
                    if proof:
                        return dict(result,status='verified_skip',reason=proof['reason'],settlement=proof)
        return result
    with patch.object(gui,'attempt',call):yield new
