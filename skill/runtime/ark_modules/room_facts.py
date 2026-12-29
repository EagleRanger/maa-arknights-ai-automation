"""Read-only room facts. A setting is not an outstanding order, and a queue is not storage."""
import re,unicodedata

def clean(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(text)))


def _ratio(rows,box,bound=1000):
    x1,y1,x2,y2=box
    matches=set()
    for t,x,y in rows:
        if not (x1<x<x2 and y1<y<y2):continue
        for m in re.finditer(r'(?<!\d)(\d{1,3})/(\d{1,3})(?!\d)',clean(t)):
            a,b=map(int,m.groups())
            if 0<=a<=b<=bound and b>0:matches.add((a,b))
    return next(iter(matches)) if len(matches)==1 else None


def _unique_number(rows,box):
    l,t,r,b=box
    values=[int(clean(raw)) for raw,x,y in rows if l<x<r and t<y<b and re.fullmatch('[0-9]{1,3}',clean(raw))]
    return values[0] if len(values)==1 else None


def _duration(rows,box):
    l,t,r,b=box
    secs=[int(h)*3600+int(m)*60+int(s) for raw,x,y in rows if l<x<r and t<y<b
          for h,m,s in re.findall(r'(?<!\d)(\d{1,3}):([0-5]\d):([0-5]\d)(?!\d)',clean(raw))]
    return secs[0] if len(secs)==1 else None


def facility_evidence(facts,rows):
    """Read the product panel separately from old orders and the queue total."""
    if not facts.get('room_verified'):return facts
    words=''.join(clean(t) for t,x,y in rows)
    if any(k in words for k in ('取消','确定消耗','确认更换','是否确定','重新选择','清理该房间','完成制造','已自动补货')):
        return dict(facts,current_product=None,proof=None)
    if facts['facility']=='制造站':
        if not all(label in words for label in ('仓库容量','生产份数','总剩余时间','产品')):return facts
        products={'赤金':'Pure Gold','中级作战记录':'Battle Record','源石碎片':'Originium Shard'}
        names=[products[clean(t)] for t,x,y in rows if x>1460 and 320<y<474 and clean(t) in products]
        if len(names)!=1:return facts
        facts.update(current_product=names[0],proof='manufacturing_product_detail')
        capacity=_ratio(rows,(1540,772,1860,889),999)
        if capacity:
            used,total=capacity
            facts.update(warehouse_used=used,warehouse_limit=total,free_capacity=total-used)
        units=_unique_number(rows,(1240,402,1455,558))
        planned=_unique_number(rows,(1590,240,1800,354))
        total_time=_duration(rows,(1515,619,1880,725))
        if units and 0<units<=99:
            facts.update(queued_units=units)
            if planned and planned%units==0 and 0<planned//units<=6 and capacity:
                cost=planned//units
                if used%cost==0:
                    facts.update(capacity_per_unit=cost,free_slots=(total-used)//cost)
        if total_time is not None:facts.update(queue_seconds=total_time)
        bonuses=[float(clean(s)) for s,x,y in rows if 1140<x<1420 and 939<y<992 and re.fullmatch(r'[+]\d\.\d{1,3}',clean(s))]
        if len(bonuses)==2 and sum(bonuses)<=6:
            facts['observed_speed']=round(1+sum(bonuses),4)
        return facts
    if facts['facility']=='贸易站':
        if '谈判策略' in words:
            ratio=_ratio(rows,(405,110,850,204),50)
            strategy=''.join(clean(t) for t,x,y in sorted(rows,key=lambda r:r[2]) if x>1450 and y>860)
            kinds=[value for key,value in [('龙门商法','LMD'),('开采协力','Orundum')] if key in strategy]
            if len(kinds)==1:facts.update(current_product=kinds[0],proof='current_order_setting')
            elif len(kinds)>1:facts.update(current_product=None,proof=None)
        else:ratio=_ratio(rows,(595,880,875,1045),50)
        if ratio:
            used,limit=ratio
            facts.update(orders_used=used,orders_limit=limit,free_slots=limit-used)
            if '谈判策略' in words:
                facts.update(order_cards(rows,used))
                modifiers=[float(clean(s)[1:-1]) for s,x,y in rows if 1120<x<1440 and 966<y<1020
                           and re.fullmatch(r'[+]\d{1,3}(?:\.\d+)?%',clean(s))]
                if len(modifiers)==2 and sum(modifiers)<=600:
                    facts['observed_speed']=round(1+sum(modifiers)/100,4)
    times=set()
    for t,x,y in rows:
        if y<180:continue
        for h,m,s in re.findall(r'(?<!\d)(\d{1,3}):([0-5]\d):([0-5]\d)(?!\d)',clean(t)):
            times.add(int(h)*3600+int(m)*60+int(s))
    if len(times)==1:facts['countdown_seconds']=times.pop()
    return facts

def order_cards(rows,limit):
    """Separate the live offers from the NEXT production strategy. Never pay or sum stock copies."""
    titles=sorted((x,y,clean(t)) for t,x,y in rows
                 if 375<x<1850 and 180<y<315 and clean(t) in ('贵金属订单','源石订单'))
    offers=[]
    values={}
    for left,top,title in titles:
        if any(0<abs(x-left)<205 for x,_,_ in titles):continue
        amounts=[m.groups() for t,x,y in rows if left+55<x<left+245 and 410<y<556
                 and (m:=re.fullmatch(r'(\d{1,6})/(\d{1,2})',clean(t)))]
        if len(amounts)!=1:continue
        stock,units=map(int,amounts[0])
        if not 0<units<=20:continue
        item='Pure Gold' if title=='贵金属订单' else 'Originium Shard'
        offers.append(dict(item=item,need=units,available=stock))
        values.setdefault(item,set()).add(stock)
    complete=bool(type(limit) is int and len({x for x,_,_ in titles})==len(titles)
              and limit==len(titles)==len(offers)
              and all(len(stock)==1 for stock in values.values()))
    return dict(active_orders=offers,all_orders_read=complete,
                # The same stock value on several cards is one inventory.
                demand={k:sum(o['need'] for o in offers if o['item']==k) for k in values} if complete else None,
                stock={k:next(iter(s)) for k,s in values.items()} if complete else None)
