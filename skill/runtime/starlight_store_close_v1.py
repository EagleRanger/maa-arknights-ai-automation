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
        if name in ('ClickItem','Swipe','Purchase','PurchasedConfirm','UnderfundedOCR'):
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

def settle(app,folder,task,raw):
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
    if not gui.page_ready(task,now):
        panel=detail(now);trace=raw.get('store_trace') or []
        if (not panel or detail(words(after))!=panel or not trace or trace[-1]!=['UnderfundedOCR','0']
                or not idle()):return
        app.tap(64,55)  # observed top-left back on the verified 1920x1080 detail, not purchase
        for n in range(3):
            app.wait(1);row,now=observe(f'store_return_{n}')
            if gui.page_ready(task,now):break
        else:return
    if not idle():return
    app.wait(1.2);second,fresh=observe('store_stock_readback')
    effect=basket(task,raw,old,now,fresh)
    if not gui.page_ready(task,fresh) or not idle():return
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
    """The caller has just verified the DS shelf, with or without a purchase."""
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

@contextmanager
def collect_new():
    new=[];attempt=gui.attempt
    def call(app,folder,event,task):
        if event!='星星不愿入睡' or task.get('kind')!='event_store' or (task.get('identity') or {}).get('name')!='星光集市':
            return attempt(app,folder,event,task)
        first=not (Path(folder)/'action.json').exists()
        with patch.object(gui,'consume_log',tracked(gui.consume_log)):
            result=attempt(app,folder,event,task)
        if first and result.get('submitted') is True:new.append((Path(folder),task,result))
        return result
    with patch.object(gui,'attempt',call):yield new
