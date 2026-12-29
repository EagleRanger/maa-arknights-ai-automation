"""One outstanding official-GUI payment per account/season/store; readback has no game inputs."""
from hashlib import sha256
from pathlib import Path
import json,re
from ark_host.cooperation_v1 import atomic_json,read_message


def store_lock(folder):
    folder=Path(folder).resolve();p=read_message(folder.parent/'plan.json')
    if folder.parent.parent.name!='daily_event_extras' or p.get('run_id')!=folder.parent.name:
        raise ValueError('store run not bound')
    idx=re.fullmatch(r'step-(\d+)',folder.name)
    if not idx:raise ValueError('store step not bound')
    t=p['tasks'][int(idx[1])];shop=t.get('identity') or {}
    if not p.get('account_scope') or p['account_scope'].startswith('run:') or t.get('kind')!='event_store' or not shop.get('currency'):
        raise ValueError('未核实账号、活动或货币，不能启动商店支付')
    identity=[p['account_scope'],p['event'],shop['name'],shop['currency'],shop['closes']]
    token=sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest()
    return folder.parent.parent/'pending_payments'/(token+'.json'),t


def store_index(folder,plan,*,during_submit=False):
    """Accept a unique final store only after all preceding side tasks settled."""
    tasks=plan.get('tasks') or []
    results=plan.get('results') or []
    index=len(tasks)-1
    if (index<0 or Path(folder).name!=f'step-{index}'
            or tasks[index].get('kind')!='event_store' or tasks[index].get('id')!='SS@Store@Begin'
            or len(set(t.get('id') for t in tasks))!=len(tasks)
            or len(results) not in ({index,index+1} if during_submit else {index+1})):
        return None
    for i,t in enumerate(tasks[:index]):
        if (t.get('kind')!='side' or not t.get('id') or results[i].get('id')!=t['id']
                or results[i].get('status') not in ('verified_skip','effect_verified')):
            return None
    if len(results)>index and results[index].get('id')!=tasks[index]['id']:return None
    return index


def reserve(folder):
    folder=Path(folder).resolve();lock,_=store_lock(folder);lock.parent.mkdir(parents=True,exist_ok=True)
    try:
        with lock.open('x',encoding='utf8') as f:json.dump({'step':str(folder),'status':'submission_unsettled'},f)
    except FileExistsError:raise ValueError('同账号本期商店有未对账支付；只读核实原单，不重复提交') from None


def resolved(folder,info):
    folder=Path(folder).resolve();lock,_=store_lock(folder)
    atomic_json(folder/'payment_resolution.json',info)
    if lock.is_file() and read_message(lock).get('step')==str(folder):
        lock.unlink()  # Original action + immutable game evidence remain in this step.
    # Signal the same daily observer if the executor finished before accounting.
    # This may only restore a listener, never submit a game or payment action.
    root=folder.parents[3]
    if root==Path(__file__).resolve().parent and info.get('status') in ('verified_no_debit','finite_purchase_verified'):
        run=folder.parent.name
        if re.fullmatch(r'daily-\d{8}-[\w-]+',run):
            from executor_turn_end_v1 import arm
            arm(root,run,existing=True)


def read_stock(rows,names):
    """Use the quantity and price on the *same* card, not a digit anywhere in the list."""
    from event_toolbox_gui_v1 import label_hits,corner_balances
    balance=corner_balances(rows)
    if len(balance)!=1:return None
    items={}
    for name in names:
        hits=label_hits(rows,name)
        if len(hits)!=1:return None
        x,y=hits[0]
        qty=[(int(m[1]),a,b) for t,a,b in rows if (m:=re.fullmatch(r'剩余[:：]?(\d+)',t)) and
             abs(a-x)<110 and 55<=b-y<=140]
        if len(qty)!=1:return None
        count,a,b=qty[0]
        cost=[int(t) for t,i,j in rows if re.fullmatch(r'\d{1,5}',t) and 35<=i-a<=190 and 25<=j-b<=85]
        if len(cost)!=1 or cost[0]<=0:return None
        items[name]=(count,cost[0])
    return balance[0],items


def reconcile(folder,frames,names,ocr):
    from daily_event_toolbox_v1 import key
    from event_toolbox_gui_v1 import page_ready
    folder=Path(folder).resolve();_,task=store_lock(folder)
    a=read_message(folder/'action.json')
    if a.get('submitted') is not True or not a.get('gui_pid') or not a.get('native_started') or not a.get('native_return'):
        raise ValueError('先等准确 GUI 任务结束')
    if len(frames)!=2 or not names or len(set(names))!=len(names):raise ValueError('需要两帧重新进入商店后的独立读数和具名商品')
    images=[Path(a['before']).resolve(strict=True)]+[Path(f).resolve(strict=True) for f in frames]
    for f in images:f.relative_to(folder)
    if len(set(images))!=3 or images[2].stat().st_mtime-images[1].stat().st_mtime<1 or (
        images[1].stat().st_mtime<=images[0].stat().st_mtime):raise ValueError('读数帧时序不成立')
    states=[]
    for f in images:
        rows=[(key(t),x,y) for t,x,y in ocr(str(f))]
        if not page_ready(task,rows):raise ValueError('不是同一期同货币的商店页')
        states.append(read_stock(rows,names))
    if not all(states) or states[1]!=states[2]:raise ValueError('余额、库存或价格未稳定')
    b,old=states[0];c,new=states[1];items=[]
    for name in names:
        n,cost=old[name];m,price=new[name]
        if cost!=price or m>n:raise ValueError('货架报价或库存不一致')
        if m<n:items.append(dict(item=name,quantity=n-m,unit_cost=cost,limited=True))
    total=sum(r['quantity']*r['unit_cost'] for r in items)
    if b-c!=total:raise ValueError('扣款与库存不一致；不得重提')
    result=dict(status='finite_purchase_verified' if total else 'verified_no_debit',currency=task['identity']['currency'],
        before=b,after=c,items=items,stock_before=old,stock_after=new,gui_outcome=a['native_return'],
        evidence=[dict(path=str(f),sha256=sha256(f.read_bytes()).hexdigest()) for f in images],whole_store_empty=False)
    resolved(folder,result)
    return result
