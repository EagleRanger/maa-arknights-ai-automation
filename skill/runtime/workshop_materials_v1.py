"""Craft only the exact shortage of one named development target.

Native MAA Depot is read-only; native synthesis/OperProgress can switch workers
or loop and is deliberately never submitted. Reuse its workshop templates as
observations inside the current owner, with our own exact quote and transaction.
"""
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import time
from unicodedata import normalize
from uuid import uuid4

from ark_host.cooperation_v1 import atomic_json

LMD = '4001'
MAX_BATCH = 8
MAX_STEPS = 16
PREFIX = 'MiniGame@MaterialSynthesis@'


class Hold(RuntimeError):
    pass


def _int(value, lo=0, hi=10**9):
    return type(value) is int and lo <= value <= hi


def recipes_from_tables(building, item_table):
    """Do not enable buildings, chips, conversions, books, or any non-normal recipe."""
    items = item_table['items']
    groups = defaultdict(list)
    for row in building['workshopFormulas'].values():
        if row.get('formulaType') == 'F_EVOLVE':
            groups[row['itemId']].append(row)
    recipes = {}
    for product, rows in groups.items():
        if len(rows) != 1:
            continue  # never choose between alternative formulas implicitly
        row = rows[0]
        name = items.get(product, {}).get('name')
        inputs = row.get('costs')
        money, ap = row.get('goldCost'), row.get('apCost')
        if (not isinstance(name, str) or not name or row.get('count') != 1
                or not _int(money) or not _int(ap, 360000, 24*360000) or ap % 360000
                or not isinstance(inputs, list) or not 1 <= len(inputs) <= 3
                or not all(isinstance(x, dict) and x.get('type') == 'MATERIAL'
                           and x.get('id') in items and x['id'] != LMD
                           and _int(x.get('count'), 1, 999)
                           and isinstance(items[x['id']].get('name'), str)
                           and items[x['id']]['name']
                           for x in inputs)):
            continue
        costs = {x['id']: x['count'] for x in inputs}
        names = {k: items[k]['name'] for k in costs}
        if len(costs) != len(inputs) or len(set(names.values())) != len(costs):
            continue
        recipes[product] = dict(item_id=product, name=name, costs=costs, names=names,
                                money=money, mood=ap//360000)
    return recipes


def plan_materials(requirements, stock, recipes):
    """Demand is aggregated before a common stock is debited; final costs are reserved."""
    if (not isinstance(requirements, dict) or not 1 <= len(requirements) <= 12
            or not all(isinstance(k, str) and k and _int(n, 1) for k, n in requirements.items())
            or not isinstance(stock, dict) or not all(_int(n) for n in stock.values())):
        raise Hold('target_requirements_or_stock_unverified')
    order, seen, branch = [], set(), set()
    demand = Counter(requirements)
    demand.setdefault(LMD, 0)
    paths = {k: [k] for k in requirements}

    def visit(k):
        if k in branch:
            raise Hold('recipe_dependency_cycle')
        if k in seen:
            return
        if len(branch) > 20 or len(seen) > 120:
            raise Hold('recipe_dependency_limit')
        branch.add(k)
        for child in recipes.get(k, {}).get('costs', {}):
            visit(child)
        branch.remove(k)
        seen.add(k)
        order.append(k)

    for k in list(demand):
        visit(k)
    # Currency is a leaf shared by all recipes and must be checked LAST.
    order = [LMD, *[k for k in order if k != LMD]]
    steps, missing, unknown, money, mood = {}, {}, {}, 0, 0
    for k in reversed(order):
        needed = demand[k]
        if not needed:
            continue
        if k not in stock:
            unknown[k] = needed
            continue
        short = needed - stock[k]
        if short <= 0:
            continue
        recipe = recipes.get(k)
        if recipe is None:
            missing[k] = short
            continue
        if short > MAX_BATCH:
            raise Hold('exact_shortage_exceeds_single_recipe_batch_limit')
        steps[k] = dict(recipe, quantity=short,stock_before=stock[k])
        money += short * recipe['money']
        mood += short * recipe['mood']
        demand[LMD] += short * recipe['money']
        for child, units in recipe['costs'].items():
            demand[child] += short * units
            # A child that is also a direct requirement can be reached through
            # its own quote. For a real ingredient-only deficit prefer this path.
            if child not in paths or (len(paths[child]) == 1 and stock.get(child, -1) >= requirements.get(child, 0)):
                paths[child] = [*paths[k], child]
    batches = [dict(steps[k], route=paths[k]) for k in order if k in steps]
    if len(batches) > MAX_STEPS:
        raise Hold('recipe_step_limit_exceeded')
    return dict(batches=batches, missing=missing, unknown=unknown,
                unknown_routes={k:paths.get(k,[k]) for k in unknown}, mood=mood,
                gold_cost=money, gold_reserved=requirements.get(LMD, 0))


def _text(value):
    return re.sub(r'\s+', '', normalize('NFKC', str(value)))


def _rows(frame):
    w, h = frame['size']
    return [(_text(s), x*1920/w, y*1080/h) for s, x, y in frame['items']]


def _only(rows, rect, pattern):
    l, t, r, b = rect
    found = [(m, (x, y)) for s, x, y in rows if l <= x <= r and t <= y <= b
             and (m := re.fullmatch(pattern, s))]
    return found[0] if len(found) == 1 else (None, None)


def _value(rows, rect):
    match, _ = _only(rows, rect, r'(\d+)')
    return int(match[1]) if match else None


def formula_quote(frame, recipe):
    rows = _rows(frame)
    if (not _only(rows, (550,0,990,115), r'加工站[B8]?[0-9OIl|]{0,6}')[0]
            or not _only(rows, (360,170,590,265), 'FORMULA')[0]
            or not _only(rows, (1480,590,1840,680), '加工份数')[0]
            or not _only(rows, (705,790,1115,884), re.escape(_text(recipe['name'])))[0]):
        return None
    mood, _ = _only(rows, (185,690,350,805), r'(\d+)/24')
    gold = _value(rows, (1680,15,1919,92))
    fees = (_value(rows, (1490,303,1622,375)), _value(rows, (1705,303,1820,375)))
    count = _value(rows, (1540,495,1770,615))
    slots = (
        ((765,270,1080,358), (810,424,1020,497), 1),
        ((490,946,790,1002), (560,890,810,947), 2),
        ((1060,946,1330,1002), (1090,890,1350,947), 3),
    )
    ingredients, possible = {}, set(range(1, MAX_BATCH+1))
    for name_roi, ratio_roi, slot in slots:
        names = [k for k, name in recipe['names'].items()
                 if _only(rows, name_roi, re.escape(_text(name)))[0]]
        ratio, _ = _only(rows, ratio_roi, r'(\d+)/(\d+)')
        if not names and not ratio:
            continue
        if len(names) != 1 or not ratio or names[0] in ingredients:
            return None
        key = names[0]
        have, need = int(ratio[1]), int(ratio[2])
        ingredients[key] = dict(have=have, need=need, slot=slot)
        possible &= {q for q in possible if need == q*recipe['costs'][key]}
    if set(ingredients) != set(recipe['costs']):
        return None
    if count is not None:
        possible &= {count}
    if len(possible) != 1:
        return None
    unstaffed=(not mood and fees[1]==0 and _only(rows,(50,535,320,665),'进驻干员')[0] is not None
               and _only(rows,(1080,325,1430,440),'0%')[0] is not None)
    return dict(quantity=possible.pop(), ingredients=ingredients, gold=gold, fees=fees,unstaffed=unstaffed,
                mood=int(mood[1]) if mood and int(mood[1]) <= 24 else None,
                overload=any('超负荷加工' in s for s, _, _ in rows))


class _Live:
    def __init__(self, app, out, remaining=None):
        self.app, self.out, self.remaining = app, Path(out), remaining
        self.out.mkdir(parents=True, exist_ok=True)
        self.binding = self.owner()
        if not all(self.binding):
            raise Hold('workshop_requires_owned_controller_and_exact_device')
        self.deadline = time.monotonic()+720
        self.resources = Path(app._maa_install_root())/'resource'
        self.tasks = None
        self.templates = {}

    def owner(self):
        return (os.getpid(), getattr(self.app, '_RUN_MUTEX_HANDLE', None),
                getattr(self.app, 'DEVICE', None), getattr(self.app, 'PKG', None))

    def check(self, cap=120):
        value = min(cap, self.deadline-time.monotonic(), float(self.remaining()) if self.remaining else cap)
        if not math.isfinite(value) or value < .4:
            raise Hold('workshop_shared_deadline_exhausted')
        if self.binding != self.owner() or self.app._maa_task_queue_running() is not False:
            raise Hold('workshop_controller_changed_or_maa_not_idle')
        return value

    def shot(self, tag):
        from PIL import Image
        self.check()
        path = self.out/(tag+'_'+uuid4().hex[:10]+'.png')
        path.write_bytes(Path(self.app.shot('workshop_'+tag)).read_bytes())
        with Image.open(path) as image:
            size = image.size
        if size not in {(1920,1080), (1280,720)}:
            raise Hold('workshop_screen_geometry_unverified')
        frame = dict(screenshot=str(path), size=list(size), items=self.app.ocr(str(path)))
        atomic_json(path.with_suffix('.json'), frame)
        return frame

    def tap(self, frame, point, delay=.55):
        self.check()
        w, h = frame['size']
        self.app.tap(round(point[0]*w/1920), round(point[1]*h/1080))
        self.app.wait(min(self.check(), delay))

    def match(self, frame, key):
        import cv2
        import numpy as np
        from PIL import Image
        if self.tasks is None:
            self.tasks = json.loads((self.resources/'tasks/MiniGame/MaterialSynthesis.json').read_text('utf-8-sig'))
        task = self.tasks.get(PREFIX+key)
        if not isinstance(task, dict):
            raise Hold('installed_native_workshop_task_unavailable')
        name, roi = task.get('template'), task.get('roi')
        if (not isinstance(name, str) or not re.fullmatch(r'Processing[A-Za-z0-9]+\.png', name)
                or not isinstance(roi, list) or len(roi) != 4 or not all(_int(v,0,1280) for v in roi)):
            raise Hold('installed_native_workshop_control_shape_unknown')
        if name not in self.templates:
            file = self.resources/'template/InfrastPic/Processing'/name
            with Image.open(file) as image:
                self.templates[name] = np.asarray(image.convert('L'))
        needle = self.templates[name]
        with Image.open(frame['screenshot']) as image:
            screen = np.asarray(image.convert('L').resize((1280,720)))
        x,y,w,h = roi
        nh,nw = needle.shape
        if min(nw,nh) < 4 or nw > w or nh > h or x+w > 1280 or y+h > 720:
            raise Hold('installed_native_workshop_roi_unknown')
        values = cv2.matchTemplate(screen[y:y+h,x:x+w], needle, cv2.TM_CCOEFF_NORMED)
        _, score, _, (px,py) = cv2.minMaxLoc(values)
        if not np.isfinite(score) or score < .88:
            return None
        values[max(0,py-nh//2):py+nh//2+1,max(0,px-nw//2):px+nw//2+1] = -1
        if cv2.minMaxLoc(values)[1] >= .88:
            return None
        return (1.5*(x+px+nw/2),1.5*(y+py+nh/2))

    def home(self, account):
        from operator_home_labels_v1 import observe_account
        self.check()
        if not self.app.goto_main_menu():
            raise Hold('workshop_same_account_home_unverified')
        got, evidence = observe_account(self.app)
        if got != account or len(evidence) != 2:
            raise Hold('workshop_live_account_binding_unverified')
        return evidence

    def depot(self, account):
        from dualchip_mfg_v1 import depot_counts
        from maa_utility_custom_v1 import _submit
        before = self.home(account)
        native = _submit(self.app, 'Depot', {}, 'workshop_fresh_inventory',
                         self.out/('depot_'+uuid4().hex), timeout=self.check(120))
        if native.get('status') != 'native_completed_effect_pending' or native.get('timed_out'):
            raise Hold('workshop_live_inventory_unverified')
        source = Path(native['callbacks'])
        stock = depot_counts(json.loads(source.read_text('utf-8')), native['taskid'])
        return stock, dict(path=str(source), sha256=sha256(source.read_bytes()).hexdigest(),
                           before=before, after=self.home(account), taskid=native['taskid'])


def _slot_proves_owned(rows,point,step,quote_slot):
    if not quote_slot or quote_slot.get('item_id')!=step['item_id'] or quote_slot.get('have')!=step['stock_before']:
        return False
    x=point[0]
    ratio,_=_only(rows,(x-68,980,x+68,1060),r'(\d+)/(\d+)')
    return bool(ratio and int(ratio[1])==quote_slot['have'] and int(ratio[2])==quote_slot.get('need'))


def jump_from_quote(app, root_step, *, point, out, remaining=None,quote_slot=None):
    """Click only the caller-verified material icon and the exact available quick jump."""
    live = _Live(app, out, remaining)
    if not (isinstance(point, (list, tuple)) and len(point) == 2
            and all(type(x) in (int,float) for x in point)
            and 0 < point[0] < 1920 and 0 < point[1] < 1080):
        return 'named_material_icon_unverified'
    frame = live.shot('before_material_preview')
    live.tap(frame, point)
    frame = live.shot('material_tooltip')
    rows = _rows(frame)
    title = _only(rows, (670,180,1520,760), re.escape(_text(root_step['name'])))[0]
    station, station_point = _only(rows, (630,300,1400,1010), '加工站')
    if not title or not station:
        return 'named_material_quick_jump_unverified'
    if 'stock_before' in root_step:
        packed, _ = _only(rows,(1150,185,1880,765),r'库存[:：]?(\d+)')
        if packed:
            owned = int(packed[1])
        else:
            _, label = _only(rows, (1150,185,1850,765),r'库存[:：]?')
            owned = None if label is None else _value(
                rows,(label[0]+8,label[1]-24,min(1905,label[0]+155),label[1]+24))
        # No inventory header at zero is normal. Only use the same fresh
        # item/slot and its still-visible ratio, never override conflicting OCR.
        absent=not packed and label is None
        if owned != root_step['stock_before'] and not (absent and _slot_proves_owned(rows,point,root_step,quote_slot)):
            return 'named_material_tooltip_inventory_unverified_or_conflicting'
    sy = station_point[1]
    if any(s in {'不可加工', '未解锁', '未开放'} and 670<x<1700 and abs(y-sy)<35 for s,x,y in rows):
        return 'workshop_recipe_locked'
    if not any(s == '可加工' and 670<x<1550 and abs(y-sy)<35 for s,x,y in rows):
        return 'workshop_recipe_availability_unverified'
    _, jump = _only(rows, (1100,sy-35,1780,sy+35), '跳转')
    if jump is None:
        return 'named_material_workshop_jump_unverified'
    live.tap(frame, jump, 1.15)
    return True


def read_formula(live,frame,recipe):
    """A missing separator is not a number. Read the named cell with two
    differently cropped white-text masks; the original formula validator still decides."""
    result=formula_quote(frame,recipe)
    if result is not None:return result
    reader=getattr(getattr(getattr(live,'app',None),'_ocr_engine',None),'text_recognizer',None)
    if not callable(reader):return None
    from PIL import Image
    import cv2,numpy as np
    rows=_rows(frame);added=[]
    with Image.open(frame['screenshot']) as image:
        normal=np.asarray(image.convert('L').resize((1920,1080)))
    for l,t,r,b in ((810,424,1020,497),(560,890,810,947),(1090,890,1350,947)):
        if _only(rows,(l,t,r,b),r'(\d+)/(\d+)')[0]:continue
        pts=[(x,y) for s,x,y in rows if l<=x<=r and t<=y<=b and re.fullmatch(r'\d+',s)]
        if len(pts)!=1:continue
        x,y=map(round,pts[0]);tiles=[]
        for left,top,right,bottom in ((l,t,r,b),(max(l,x-60),max(t,y-24),min(r,x+60),min(1080,y+24))):
            crop=normal[top:bottom,left:right]
            binary=255-cv2.threshold(crop,185,255,cv2.THRESH_BINARY)[1]
            tiles.append(cv2.cvtColor(binary,cv2.COLOR_GRAY2BGR))
        read=reader(tiles)[0]
        keys={_text(v) for v,score in read if float(score)>=.9 and re.fullmatch(r'\d+/\d+',_text(v))}
        if len(read)==2 and len(keys)==1 and all(float(sc)>=.9 and _text(v) in keys for v,sc in read):
            added.append((keys.pop(),x,y))
    if not added:return None
    # _rows handles geometry on the original frame; added cells are already in reference coordinates.
    return formula_quote(dict(frame,size=[1920,1080],items=[*rows,*added]),recipe)


def _settings(live, recipe, count, *, child=None):
    previous=None;unchanged=0
    for _ in range(MAX_BATCH+1):
        frame = live.shot('quote_'+recipe['item_id'])
        if not live.match(frame, 'Workshop'):
            raise Hold('native_workshop_page_unverified')
        if child is not None:
            # Going into one unavailable ingredient is a read-only navigation,
            # not a parent purchase. Another slot's "7/1" read as "71" cannot
            # invalidate a correctly named child visibly showing 0/1.
            short=missing_child_slot(frame,recipe,child)
            if short:return frame,dict(ingredients={child:short})
        quote = read_formula(live,frame,recipe)
        if quote is None:
            raise Hold('named_workshop_recipe_or_exact_count_unverified')
        displayed_target = count
        if child is not None:
            ingredient = quote['ingredients'][child]
            if ingredient['have'] < ingredient['need']:
                return frame,quote
            # Common stock can be individually sufficient but too short for
            # both parents in the named goal. Temporarily reveal the child
            # quick control; this parent quote is never submitted.
            displayed_target = min(MAX_BATCH,max(count,ingredient['have']//recipe['costs'][child]+1))
        if quote['quantity'] == displayed_target:
            return frame, quote
        unchanged=unchanged+1 if previous==quote['quantity'] else 0
        if unchanged>=2:raise Hold('workshop_quantity_control_capped_or_unchanged')
        previous=quote['quantity']
        key = 'Increase' if quote['quantity'] < displayed_target else 'Decrease'
        button = live.match(frame, key)
        if not button:
            raise Hold('bounded_workshop_quantity_control_unverified')
        live.tap(frame, button)
    raise Hold('workshop_quantity_did_not_converge')


def _prepare(live, steps, target, prepare, *, inventory_only=False):
    route = target['route']
    root = steps[route[0]]
    outcome = prepare(root)
    if outcome is not True:
        raise Hold(outcome if isinstance(outcome, str) else 'named_workshop_navigation_unverified')
    for parent, child in zip(route, route[1:]):
        ancestor = steps[parent]
        # Once the exact child deficit is visible there is no need to enlarge
        # the unsubmitted parent batch further just to enter the child's card.
        frame, quote = _settings(live, ancestor, ancestor['quantity'], child=child)
        slot = quote['ingredients'][child]
        if slot['have'] >= slot['need']:
            raise Hold('next_exact_child_recipe_not_necessary_from_this_parent')
        if live.match(frame, 'Ingredient'+str(slot['slot'])+'Unavailable'):
            raise Hold('workshop_child_recipe_locked')
        button = live.match(frame, 'Ingredient'+str(slot['slot'])+'Available')
        if not button:
            raise Hold('workshop_child_recipe_control_unverified')
        live.tap(frame, button, 1.05)
    if inventory_only:
        # Ingredient stock is visible at the current multiplier. Setting the
        # requested final quantity here fails precisely when a child is absent.
        f=live.shot('stock_'+target['item_id'])
        is_workshop=bool(live.match(f,'Workshop'))
        q=formula_quote(f,target) if is_workshop else None
        if q is None and is_workshop:
            counts=post_counts(f,target)
            if counts:
                q=dict(ingredients={k:dict(have=n) for k,n in counts.items() if k!=LMD},gold=counts.get(LMD),quantity=None)
        if q is None:raise Hold('current_recipe_stock_unverified')
        return f,q
    return _settings(live, target, target['quantity'])


def _leave(live):
    for _ in range(8):
        frame = live.shot('return_from_workshop')
        if not _only(_rows(frame),(550,0,990,115),r'加工站[B8]?[0-9OIl|]{0,6}')[0]:
            return
        if not live.match(frame, 'Workshop'):
            raise Hold('workshop_return_uncertain')
        # Nested recipes share the native parent-arrow. This recorded upper
        # left action on the root returns to that goal's original overlay.
        live.tap(frame, live.match(frame,'HasParent') or (68,58), .9)
    raise Hold('workshop_return_depth_exceeded')


def _verified_merge(stock, observed):
    if any(k in stock and stock[k] != value for k,value in observed.items()):
        raise Hold('live_workshop_counts_conflict_with_current_depot')
    stock.update({k:value for k,value in observed.items() if k not in stock})


def _precise_workshop_gold(live, frame, quote, recipe, stock, evidence):
    """Depot's Chinese 万 count can end at a thousand; only two agreeing
    full-price workshop frames of the same exact recipe may refine its tail."""
    actual=quote.get('gold');coarse=stock.get(LMD)
    if actual==coarse or coarse is None:return
    if (type(actual) is not int or type(coarse) is not int or coarse<10000 or
            coarse%1000 or not 0<actual-coarse<1000):
        raise Hold('workshop_live_recipe_input_or_fee_conflict')
    second=live.shot('exact_gold_'+recipe['item_id'])
    same=read_formula(live,second,recipe)
    if (second['screenshot']==frame['screenshot'] or same!=quote or not live.match(second,'Workshop')):
        raise Hold('workshop_precise_gold_second_read_unverified')
    evidence.setdefault('exact_workshop_gold',[]).append(dict(depot=coarse,exact=actual,
        frames=[frame['screenshot'],second['screenshot']]))
    stock[LMD]=actual


def _discover_counts(live, identity, plan, stock, prepare, evidence):
    steps = {row['item_id']:row for row in plan['batches']}
    for k, route in plan['unknown_routes'].items():
        parent = steps.get(route[-2]) if len(route)>1 else None
        if k == LMD and steps:
            parent = next(iter(steps.values()))
        if parent is None:
            continue
        live.home(identity)
        frame, quote = _prepare(live,steps,parent,prepare,inventory_only=True)
        reads = {i:detail['have'] for i,detail in quote['ingredients'].items()}
        if quote['gold'] is not None and (k==LMD or LMD not in stock):
            reads[LMD] = quote['gold']
        _verified_merge(stock,reads)
        evidence.append(frame['screenshot'])
        _leave(live)
        if k in stock:
            return True
    return False


def _settled(stock, pending):
    step = pending['step']
    before = pending['counts_before']
    k, quantity = step['item_id'], step['quantity']
    monetary = step['money']*quantity
    return (stock.get(k, -1) >= before[k]+quantity
            and all(stock.get(i) == before[i]-c*quantity
                    for i,c in step['costs'].items())
            and (not monetary or stock.get(LMD) == before[LMD]-monetary))


def post_counts(frame,step):
    """Read available evidence per named slot, independent of buyable quantity."""
    rows=_rows(frame)
    if (not _only(rows,(550,0,990,115),r'加工站[B8]?[0-9OIl|]{0,6}')[0] or
            not _only(rows,(360,170,590,265),'FORMULA')[0] or
            not _only(rows,(705,790,1115,884),re.escape(_text(step['name'])))[0]):return {}
    values={}
    for nr,rr in [((765,270,1080,358),(810,424,1020,497)),((490,946,790,1002),(560,890,810,947)),
                  ((1060,946,1330,1002),(1090,890,1350,947))]:
        names=[k for k,name in step['names'].items() if _only(rows,nr,re.escape(_text(name)))[0]]
        ratio,_=_only(rows,rr,r'(\d+)/(\d+)')
        if len(names)==1 and ratio:values[names[0]]=int(ratio[1])
    gold=_value(rows,(1680,15,1919,92))
    if gold is not None:values[LMD]=gold
    return values


def missing_child_slot(frame,step,child):
    rows=_rows(frame)
    if (child not in step['names'] or not _only(rows,(360,170,590,265),'FORMULA')[0] or
            not _only(rows,(705,790,1115,884),re.escape(_text(step['name'])))[0]):return None
    slots=[]
    for i,(nr,rr) in enumerate([((765,270,1080,358),(810,424,1020,497)),((490,946,790,1002),(560,890,810,947)),
                             ((1060,946,1330,1002),(1090,890,1350,947))],1):
        if not _only(rows,nr,re.escape(_text(step['names'][child])))[0]:continue
        ratio,_=_only(rows,rr,r'(\d+)/(\d+)')
        if ratio:
            have,need=map(int,ratio.groups())
            if 0<=have<need and need in {n*step['costs'][child] for n in range(1,MAX_BATCH+1)}:
                slots.append(dict(have=have,need=need,slot=i))
    return slots[0] if len(slots)==1 else None


def merge_post_counts(stock,pending,frames,evidence):
    before=pending['counts_before'];step=pending['step'];qty=step['quantity']
    expected={k:before[k]-n*qty for k,n in step['costs'].items()}
    expected[LMD]=before[LMD]-step['money']*qty
    for k,n in expected.items():
        readings={f['screenshot']:v[k] for f,v in frames if k in v}
        if len(readings)<2 or set(readings.values())!={n}:continue
        coarse=stock.get(k)
        if k not in stock or coarse==n:stock[k]=n
        elif k==LMD and type(coarse) is int and coarse>=10000 and coarse%1000==0 and 0<n-coarse<1000:
            stock[k]=n;evidence['exact_workshop_gold']=list(readings)[:2]
        else:continue  # never override a contradictory inventory
        evidence.setdefault('slot_readbacks',{})[k]=list(readings)[:2]


def prior_post_frames(live,pending,base):
    """Recover only the last recorded submission in its own output folder. No taps."""
    try:
        d=Path(pending['quote']).resolve(strict=True).parent;d.relative_to((Path(base)/'outputs').resolve())
        old=json.loads((d/'workshop_result.json').read_text('utf8'))
        if (old['status']!='workshop_submitted_needs_readback' or not old.get('batches') or
                old['batches'][-1]!=pending or old['goal']!=pending['goal']):return []
        step=pending['step'];start=pending['submitted_at_ns'];awards=[]
        def saved(p):
            f=json.loads(p.read_text('utf8'))
            if Path(f['screenshot']).resolve(strict=True)!=p.with_suffix('.png').resolve(strict=True):raise ValueError('wrong frame')
            return f
        for p in d.glob('obtained_'+step['item_id']+'_*.json'):
            when=p.stat().st_mtime_ns
            if not start<=when<=start+90_000_000_000:continue
            rows=_rows(saved(p))
            if (_only(rows,(790,150,1160,300),'获得物资')[0] and
                    _only(rows,(750,610,1180,740),re.escape(_text(step['name'])))[0]):awards.append(when)
        if not awards:return []
        result=[];award=min(awards)
        for pattern in ('post_batch_input_counts_*.json','post_batch_quote_check_*.json','return_from_workshop_*.json'):
            for p in d.glob(pattern):
                if award<=p.stat().st_mtime_ns<=award+75_000_000_000:
                    f=saved(p)
                    if live.match(f,'Workshop'):result.append((f,post_counts(f,step)))
        return result
    except (OSError,KeyError,TypeError,ValueError,RuntimeError):return []


def next_batch(plan,stock):
    """Use already-owned ingredients for a needed parent before trying to
    reveal a child. The in-game plus button cannot exceed the affordable count."""
    first=plan['batches'][0]
    if len(first['route'])<2:return first
    steps={v['item_id']:v for v in plan['batches']}
    for name in first['route'][:-1]:
        parent=steps[name];cost=parent['costs']
        if not cost or any(type(stock.get(k)) is not int or v<=0 for k,v in cost.items()):continue
        qty=min(parent['quantity'],*(stock[k]//v for k,v in cost.items()))
        if qty>0:return dict(parent,quantity=qty)
    return first


def keep_unaffected_zeros(previous,fresh,step,quote):
    """Depot omits some zero slots. Carry only an already verified zero over
    this single empty-workshop transaction (0% byproduct); never infer new zeros."""
    if not quote.get('unstaffed') or quote.get('overload') or quote['fees'][1]!=0:return []
    touched={LMD,step['item_id'],*step['costs']}
    kept=[k for k,n in previous.items() if type(n) is int and n==0 and k not in touched and k not in fresh]
    fresh.update(dict.fromkeys(kept,0))
    return kept


def _options(missing, items, stages=None):
    out = []
    stages = stages or {}
    for key, deficit in missing.items():
        details = items.get(key, {})
        permanent = [row for row in (details.get('stageDropList') or [])
                     if isinstance(row,dict) and isinstance(row.get('stageId'),str)
                     and re.fullmatch(r'(?:main|sub)_\d+(?:-\d+)+',row['stageId'])]
        for row in permanent[:3]:
            stage_id = row['stageId']
            stage = stages.get(stage_id,{})
            out.append(dict(item_id=key, name=details.get('name'), deficit=deficit,
                            kind='check_stage_before_asking_player', stage_id=stage_id,
                            stage_code=stage.get('code'),
                            occurrence=row.get('occPer'), unlocked_unverified=True,
                            authorized=False, executed=False))
        out.append(dict(item_id=key, name=details.get('name'), deficit=deficit,
                        kind='check_existing_exchange_inventory_for_player',
                        authorized=False, executed=False))
    return out


def satisfy(app, *, account, goal, requirements, output, prepare=None,
            observed_counts=None, remaining=None, requirements_revision=None):
    """No in-game mutation without a same-owner named recipe preparer.

    The caller reopens its original named requirements to start a root recipe;
    it must independently re-read the target's actual payment pane after this
    service returns materials_verified. Only an account's explicitly registered
    exact-item exchange port can buy a proved shortage; no farming or staffing.
    """
    from account_progress_v1 import AccountProgress, account as account_identity
    from module_inventory_v1 import load_game_table
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    result = dict(status='blocked_before_crafting', goal=goal, batches=[],
                  purchase_submitted=False, fight_submitted=False, worker_changed=False)
    journal = None

    def done(status, **fields):
        result.update(status=status, **fields)
        atomic_json(out/'workshop_result.json', result)
        return result

    try:
        if (not isinstance(goal, dict) or goal.get('kind') not in {'module','promotion'}
                or not isinstance(goal.get('operator'), str) or not goal['operator'].strip()
                or (goal['kind']=='module' and (not goal.get('branch') or not _int(goal.get('level'),1,3)))
                or (goal['kind']=='promotion' and not _int(goal.get('elite'),1,2))):
            raise Hold('named_development_goal_unverified')
        identity = account_identity(account['client'], account['uid'])
        live = _Live(app, out, remaining)
        if live.binding[-1] != identity['client'] or identity['client'] not in {
                'com.hypergryph.arknights','com.hypergryph.arknights.bilibili'}:
            raise Hold('workshop_exact_supported_account_unverified')
        if prepare is not None and not callable(prepare):
            raise Hold('named_workshop_preparer_unverified')
        live.check()
        if getattr(app,'material_exchange_providers',None):
            from voucher_exchange_plan_v1 import use_material_adapter
            check=use_material_adapter(app,identity,goal,[],{})
            if check['status']=='prior_exchange_needs_readback':
                return done(check['status'],material_exchange=check,purchase_submitted=None)
            if check['status']=='material_exchange_verified':
                result.update(previous_material_exchange=check,purchase_submitted=True)
        journal = AccountProgress(Path(app.BASE)/'runtime_state/accounts', identity).folder/'workshop_pending_v1.json'
        pending = json.loads(journal.read_text('utf-8')) if journal.is_file() else None
        stock, evidence = live.depot(identity)
        if pending and pending.get('status') != 'settled':
            if pending.get('account')==identity and not _settled(stock,pending):
                merge_post_counts(stock,pending,prior_post_frames(live,pending,app.BASE),evidence)
            if pending.get('account') != identity or not _settled(stock, pending):
                return done('prior_workshop_submission_needs_readback', pending=str(journal))
            atomic_json(journal, dict(pending,status='settled',readback=evidence))
            result['reconciled_prior'] = True
        building, a = load_game_table(app, 'building_data.json')
        item_table, b = load_game_table(app, 'item_table.json')
        if (not a.get('commit') or a['commit'] != b.get('commit')
                or (requirements_revision is not None and a['commit'] != requirements_revision)):
            raise Hold('workshop_item_and_building_data_revision_unverified')
        result['data_sources'] = [a,b]
        recipes = recipes_from_tables(building,item_table)
        observed = observed_counts if observed_counts is not None else {}
        if not isinstance(observed, dict) or not all(k in requirements and _int(n) for k,n in observed.items()):
            raise Hold('named_requirement_live_counts_unverified')
        if any(k in stock and stock[k] != n for k,n in observed.items()):
            raise Hold('named_requirement_quote_conflicts_with_new_depot')
        _verified_merge(stock,observed)
        result['inventory_evidence'] = evidence
        plan = plan_materials(requirements, stock, recipes)
        if prepare is not None and plan['unknown'] and not plan['missing']:
            result['recipe_stock_evidence'] = []
            for _ in range(MAX_STEPS):
                if not plan['unknown'] or plan['missing']:
                    break
                if not _discover_counts(live,identity,plan,stock,prepare,result['recipe_stock_evidence']):
                    break
                plan = plan_materials(requirements,stock,recipes)
        result['plan'] = plan
        if plan['missing']:
            result['shortage_details']=[
                dict(item_id=k,name=item_table['items'].get(k,{}).get('name') or k,
                     owned=stock[k],required=stock[k]+deficit,deficit=deficit)
                for k,deficit in plan['missing'].items()]
        if plan['unknown']:
            return done('workshop_inventory_missing_evidence',unknown=plan['unknown'])
        if plan['missing']:
            stages = None
            try:
                stage_table, stage_source = load_game_table(app, 'stage_table.json')
                if stage_source.get('commit') == a['commit']:
                    stages = stage_table.get('stages')
            except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError):
                pass  # shortage remains proved even when stage labels are not
            from voucher_exchange_plan_v1 import use_material_adapter
            routed=use_material_adapter(app,identity,goal,result['shortage_details'],stock)
            exchange=routed['routes']
            legacy=[v for v in _options(plan['missing'],item_table['items'],stages)
                    if v['kind']!='check_existing_exchange_inventory_for_player' or not exchange]
            result['material_exchange']=routed
            result['purchase_submitted']=routed.get('submitted')
            if routed['status']=='prior_exchange_needs_readback':
                return done(routed['status'],shortages=plan['missing'],player_options=exchange+legacy)
            if routed['status']!='material_exchange_verified':
                return done('workshop_inputs_insufficient',shortages=plan['missing'],player_options=exchange+legacy)
            stock,evidence=live.depot(identity)
            result['inventory_after_exchange']=evidence
            plan=plan_materials(requirements,stock,recipes);result['plan']=plan
            if plan['unknown'] or plan['missing']:
                return done('exchange_verified_material_goal_not_yet_verified',unknown=plan['unknown'],shortages=plan['missing'])
        if not plan['batches']:
            return done('materials_verified')
        if prepare is None:
            return done('named_workshop_navigation_unavailable')
        for _ in range(MAX_STEPS):
            if not plan['batches']:
                return done('materials_verified')
            target = next_batch(plan,stock)
            steps = {row['item_id']:row for row in plan['batches']}
            live.home(identity)
            frame, quote = _prepare(live, steps, target, prepare)
            q = target['quantity']
            empty=quote['unstaffed']
            expected_mood=0 if empty else target['mood']*q
            if not empty and plan['mood']>24:
                raise Hold('workshop_mood_budget_exceeded')
            if quote['overload'] or (not empty and (quote['mood'] is None or quote['mood']<plan['mood'])):
                raise Hold('workshop_worker_mood_insufficient_or_unverified')
            _precise_workshop_gold(live,frame,quote,target,stock,evidence)
            if (quote['gold'] != stock[LMD] or stock[LMD] < plan['gold_cost']+plan['gold_reserved']
                    or quote['fees'] != (target['money']*q,expected_mood)
                    or any(quote['ingredients'][k]['have'] != stock[k]
                           or stock[k] < n*q for k,n in target['costs'].items())):
                raise Hold('workshop_live_recipe_input_or_fee_conflict')
            button = live.match(frame,'Start')
            if button is None or not _only(_rows(frame),(1430,880,1900,1050),'开始加工')[0]:
                raise Hold('exact_workshop_confirmation_unverified')
            live.check()
            pending = dict(account=identity, goal=goal, step=target, status='dispatch_started',
                           counts_before={k:stock[k] for k in {LMD,target['item_id'],*target['costs']}},
                           quote=frame['screenshot'], submitted_at_ns=time.time_ns())
            atomic_json(journal,pending)  # crash-safe before the first irreversible input
            result['batches'].append(dict(pending))
            live.tap(frame,button,2.5)
            obtained = None
            for _ in range(6):
                read = live.shot('obtained_'+target['item_id'])
                rows = _rows(read)
                if (_only(rows,(790,150,1160,300),'获得物资')[0]
                        and _only(rows,(750,610,1180,740),re.escape(_text(target['name'])))[0]):
                    obtained = read
                    break
                app.wait(min(live.check(),.7))
            if obtained is None:
                return done('workshop_submitted_needs_readback', pending=str(journal))
            _, award = _only(_rows(obtained),(790,150,1160,300),'获得物资')
            live.tap(obtained,award)
            recorded = live.shot('post_batch_input_counts')
            after_quote = formula_quote(recorded,target)
            stock_frames=[]
            if live.match(recorded,'Workshop'):
                stock_frames.append((recorded,post_counts(recorded,target)))
            # The post-purchase formula frame is only available *before* leaving.
            # Obtain the independent second reading here; never ask a later
            # home/Depot frame to corroborate a price from another screen.
            gold_readback=None
            if stock_frames:
                second=live.shot('post_batch_quote_check')
                if second['screenshot']!=recorded['screenshot'] and live.match(second,'Workshop'):
                    stock_frames.append((second,post_counts(second,target)))
                    if after_quote is not None and formula_quote(second,target)==after_quote:gold_readback=second['screenshot']
            _leave(live)
            new_stock, evidence = live.depot(identity)
            merge_post_counts(new_stock,pending,stock_frames,evidence)
            # Sparse depot must not manufacture zeros. A real post-result
            # ingredients panel is direct evidence even if the depot omits 0.
            if after_quote is not None and live.match(recorded, 'Workshop'):
                observed_after = {k:d['have'] for k,d in after_quote['ingredients'].items()}
                if after_quote['gold'] is not None:
                    observed_after[LMD] = after_quote['gold']
                    coarse=new_stock.get(LMD);actual=after_quote['gold']
                    if (gold_readback and type(coarse) is int and coarse>=10000 and coarse%1000==0
                            and 0<actual-coarse<1000 and actual==pending['counts_before'][LMD]-target['money']*q):
                        evidence['exact_workshop_gold']=[recorded['screenshot'],gold_readback]
                        new_stock[LMD]=actual
                _verified_merge(new_stock,observed_after)
                evidence['recipe_readback'] = recorded['screenshot']
            if not _settled(new_stock,pending):
                return done('workshop_submitted_needs_readback', pending=str(journal))
            kept=keep_unaffected_zeros(stock,new_stock,target,quote)
            if kept:evidence['verified_unchanged_zero_slots']=kept
            stock=new_stock
            settled = dict(pending,status='settled',readback=evidence,obtained=obtained['screenshot'])
            atomic_json(journal,settled)
            result['batches'][-1] = settled
            plan = plan_materials(requirements,stock,recipes)
            if plan['unknown'] or plan['missing']:
                # Even when an intermediate product was obtained, a changed
                # or sparse inventory isn't a new shopping authorization.
                return done('workshop_inventory_missing_evidence' if plan['unknown'] else 'workshop_partial',
                            reason='remaining_recipe_needs_reconciliation',remaining_plan=plan)
        return done('materials_verified' if not plan['batches'] else 'workshop_step_limit_reached')
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
        if journal and journal.is_file():
            try:
                if json.loads(journal.read_text('utf-8')).get('status') == 'dispatch_started':
                    return done('workshop_submitted_needs_readback', pending=str(journal), reason=str(exc))
            except (OSError, ValueError, AttributeError):
                pass
        return done('blocked_before_crafting' if not result['batches'] else 'workshop_partial', reason=str(exc))
