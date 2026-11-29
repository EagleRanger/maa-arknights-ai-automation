"""One account-bound dualchip batch on a temporarily borrowed normal line.

Only native Depot is submitted. Native Infrast and OperProgress include
broader effects (rotation, MAX or catalyst purchase), so their controls are
reused as visual assets, not executed as task chains. All room/quantity/effect
decisions require fresh readback. A persisted intent forbids replay after an
uncertain click, even when a caller supplies a new output directory.
"""

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import time
from unicodedata import normalize
from uuid import uuid4


ROLES = dict(Pioneer=('321', '先锋', 'PR-C-2'), Warrior=('322', '近卫', 'PR-D-2'),
             Tank=('323', '重装', 'PR-A-2'), Sniper=('324', '狙击', 'PR-B-2'),
             Caster=('325', '术师', 'PR-B-2'), Medic=('326', '医疗', 'PR-A-2'),
             Support=('327', '辅助', 'PR-C-2'), Special=('328', '特种', 'PR-D-2'))
REGULAR = {'赤金': ('3003', 2, 'ChoosePureGold'),
           '中级作战记录': ('2003', 5, 'ChooseBattleRecord')}
EXCLUDED = ('源石碎片', '基础作战记录', '初级作战记录', '高级作战记录')
CATALYST, VOUCHER, VOUCHERS_PER_CATALYST = '32001', '4006', 90
CHIP_VOLUME = 5
RECIPE_SOURCE = ('ArknightsGameData/zh_CN/gamedata/excel/building_data.json:'
                 'manufactFormulas[5..12]')
SHOP_SOURCE = 'local_red_catalyst_trial_v1:single_purchase_price_90_vouchers'
MAX_RUN_SECONDS = 480


class Hold(RuntimeError):
    """A known fail-closed input or visual boundary."""


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, data, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path if exclusive else path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    with temp.open('x', encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    if not exclusive:
        temp.replace(path)


def _correct_stock(value):
    return type(value) is int and value >= 0


def stock_report(role, required, counts, *, quoted_owned=None):
    """Presence is not inferred from Depot's done=true; absent is unknown."""
    prefix, label, stage = ROLES[role]
    chip, pack = prefix + '3', prefix + '2'
    owned = counts.get(chip)
    if quoted_owned is not None:
        if not _correct_stock(quoted_owned) or (owned is not None and owned != quoted_owned):
            raise Hold('promotion quote and fresh Depot dualchip balances disagree')
        owned = quoted_owned
    missing = max(0, required-owned) if _correct_stock(owned) else None
    result = dict(chip=dict(id=chip, name=label+'双芯片', owned=owned, required=required,
                           deficit=missing), deficit=missing, materials=[], next_options=[],
                  recipe=dict(produces=1, volume=CHIP_VOLUME, chip_pack_per_unit=2,
                              catalyst_per_unit=1, source=RECIPE_SOURCE))
    if missing in (None, 0):
        return result
    for key, name, need in ((pack, label+'芯片组', 2*missing), (CATALYST, '芯片助剂', missing)):
        available = counts.get(key)
        deficit = max(0, need-available) if _correct_stock(available) else None
        result['materials'].append(dict(id=key, name=name, owned=available, required=need,
            deficit=deficit, summary=f'{name}：已有{available if available is not None else "未知"}，'
            f'所需{need}，缺{deficit if deficit is not None else "未知"}'))
    pack_row, catalyst = result['materials']
    if pack_row['deficit']:
        result['next_options'].append(dict(kind='farm_class_chip_pack', description=f'刷{label}芯片组',
            stage=stage, needed=pack_row['deficit'], authorized=False, executed=False))
    if catalyst['deficit']:
        budget = catalyst['deficit'] * VOUCHERS_PER_CATALYST
        voucher_owned = counts.get(VOUCHER)
        voucher_short = max(0, budget-voucher_owned) if _correct_stock(voucher_owned) else None
        result['next_options'].append(dict(kind='redeem_catalyst', description='用采购凭证兑换芯片助剂',
            quantity=catalyst['deficit'], unit_price=VOUCHERS_PER_CATALYST, required=budget,
            owned=voucher_owned, deficit=voucher_short, source=SHOP_SOURCE, requires_live_quote=True,
            authorized=False, executed=False))
        if voucher_short is None or voucher_short > 0:
            result['next_options'].append(dict(kind='farm_vouchers_then_redeem',
                description='若采购凭证不足，可先刷采购凭证再兑换', stage='AP-5', deficit=voucher_short,
                conditional_on_live_balance=True, authorized=False, executed=False))
    return result


def depot_counts(events, taskid):
    found = []
    for event in events:
        row = event.get('details') or {}
        detail = row.get('details') or {}
        if (event.get('msg') == 20003 and row.get('taskchain') == 'Depot'
                and row.get('taskid') == taskid and row.get('what') == 'DepotInfo'
                and detail.get('done') is True):
            data = detail.get('data')
            if isinstance(data, str):
                data = json.loads(data)
            if not isinstance(data, dict) or not data or not all(_correct_stock(n) for n in data.values()):
                raise Hold('invalid complete native Depot counts')
            found.append(data)
    if not found or any(x != found[0] for x in found[1:]):
        raise Hold('same-task complete native Depot counts unavailable or contradictory')
    return found[0]


def _rows(frame):
    w, h = frame['size']
    return [(re.sub(r'\s+', '', normalize('NFKC', str(t))).replace('∶', ':'),
             x*1920/w, y*1080/h) for t, x, y in frame['items']]


def _hits(rows, rect, predicate):
    l, t, r, b = rect
    return [(text, x, y) for text, x, y in rows if l <= x <= r and t <= y <= b and predicate(text)]


def _unique(rows, rect, pattern):
    values = _hits(rows, rect, lambda t: bool(re.fullmatch(pattern, t)))
    return values[0] if len(values) == 1 else None


def _seconds(row):
    if row is None:
        return None
    h, m, s = map(int, row[0].split(':'))
    return h*3600 + m*60 + s if m < 60 and s < 60 else None


def room_from_frame(frame):
    """Bind physical Bxxx title to independent production/detail anchors.

    Normal camera view is deliberately not a room-detail proof. Neither
    manufacturing planner's number nor storage volume is inferred from the
    old product icon, the plan index, staff icons, or the top resource bars.
    """
    rows = _rows(frame)
    header = _unique(rows, (570, 20, 900, 94), r'制造站B\d{3}')
    if not header or any(not _hits(rows, roi, lambda text: word in text) for roi, word in (
        ((30, 193, 300, 255), '设施列表'), ((620, 190, 960, 253), '材料'),
        ((1530, 190, 1820, 250), '产品'), ((1220, 554, 1485, 633), '生产份数'),
        ((395, 824, 660, 894), '进驻人员'), ((1590, 758, 1810, 816), '仓库容量'))):
        return None
    products = (*REGULAR, *EXCLUDED, *(s[1]+'双芯片' for s in ROLES.values()))
    title = _hits(rows, (1530, 335, 1840, 424), lambda text: text in products)
    qty = _unique(rows, (1270, 430, 1440, 535), r'\d{1,2}')
    storage = _unique(rows, (1590, 795, 1808, 865), r'\d{1,3}/[1-9]\d{0,2}')
    total_time = _unique(rows, (1560, 617, 1815, 685), r'\d{1,4}:\d{2}:\d{2}')
    if len(title) != 1 or not qty or not storage:
        return None
    used, capacity = map(int, storage[0].split('/'))
    if used > capacity:
        return None
    return dict(room_id=header[0][-4:], product=title[0][0], quantity=int(qty[0]), used=used,
                capacity=capacity, seconds=_seconds(total_time),
                evidence=str(frame['screenshot']),
                ready_control=bool(_unique(rows, (1620, 912, 1830, 1015), r'收取')))


def _same_state(a, b):
    return bool(a and b and all(a[key] == b[key] for key in
                ('room_id', 'product', 'quantity', 'used', 'capacity', 'ready_control')))


def _safe_room(room, batch):
    # An existing named plan needs an exact restorable positive quantity. The
    # naked product selector's minimum has not been proved to restore a 0 plan.
    return (room['product'] in REGULAR and 1 <= room['quantity'] <= 99 and
            room['capacity'] >= batch*CHIP_VOLUME and
            room['seconds'] is not None and
            (room['used'] == 0 or (room['ready_control'] and
             room['used'] % REGULAR[room['product']][1] == 0)))


def candidates(rooms, batch):
    return sorted((r for r in rooms if _safe_room(r, batch)), key=lambda r: (
        r['seconds'] > 0, r['used'] == 0, r['seconds']/r['quantity'],
        r['product'] != '赤金', r['room_id']))


class _Live:
    def __init__(self, app, out, remaining):
        self.app, self.out = app, Path(out).resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.remaining = remaining
        self.deadline = time.monotonic()+MAX_RUN_SECONDS
        self.binding = self.owner_binding()
        if not self.binding['mutex'] or not self.binding['device']:
            raise Hold('owned board controller and exact bound device required')
        self.root = Path(app._maa_install_root())/'resource'
        self.tasks = json.loads((self.root/'tasks/tasks.json').read_text('utf-8'))
        self.templates = {}

    def owner_binding(self):
        handle = getattr(self.app, '_RUN_MUTEX_HANDLE', None)
        return dict(pid=os.getpid(), mutex=str(handle) if handle else None,
                    device=getattr(self.app, 'DEVICE', None), client=getattr(self.app, 'PKG', None))

    def check(self, cap=MAX_RUN_SECONDS):
        seconds = min(self.deadline-time.monotonic(), float(self.remaining()) if self.remaining else cap, cap)
        if not math.isfinite(seconds) or seconds < .05:
            raise Hold('shared owner deadline exhausted')
        if self.binding != self.owner_binding():
            raise Hold('board controller/device changed during manufacture')
        if self.app._maa_task_queue_running() is not False:
            raise Hold('MAA queue is not verified idle')
        return seconds

    def wait(self, seconds):
        self.app.wait(min(self.check(), seconds))

    def shot(self, tag):
        from PIL import Image
        self.check()
        source = Path(self.app.shot('dualchip_'+tag))
        path = self.out/(tag+'_'+uuid4().hex[:10]+'.png')
        shutil.copy2(source, path)
        with Image.open(path) as img:
            if img.size not in ((1920, 1080), (1280, 720)):
                raise Hold('unsupported manufacturing screen geometry')
            size = list(img.size)
        frame = dict(screenshot=str(path), size=size, items=self.app.ocr(str(path)), sha256=_sha(path))
        _write(path.with_suffix('.json'), frame)
        return frame

    def tap(self, frame, point):
        self.check()
        w, h = frame['size']
        self.app.tap(round(point[0]*w/1920), round(point[1]*h/1080))
        self.wait(.55)

    def task(self, key):
        ent = self.tasks.get(key)
        if not isinstance(ent, dict):
            raise Hold('installed MAA control missing: '+key)
        return ent

    def match(self, frame, key, *, threshold=.89):
        import cv2
        import numpy as np
        from PIL import Image
        task = self.task(key)
        roi = task.get('roi')
        name = task.get('template', key+'.png')
        if not isinstance(name, str) or not isinstance(roi, list) or len(roi) != 4:
            raise Hold('installed MAA control shape unsupported: '+key)
        if name not in self.templates:
            hits = list((self.root/'template').rglob(name))
            if len(hits) != 1:
                raise Hold('ambiguous or missing installed MAA template: '+name)
            with Image.open(hits[0]) as img:
                self.templates[name] = np.asarray(img.convert('L'))
        needle = self.templates[name]
        with Image.open(frame['screenshot']) as img:
            native = np.asarray(img.convert('L').resize((1280, 720)))
        x, y, w, h = roi
        nh, nw = needle.shape
        if min(nh, nw) < 5 or nh > h or nw > w or x < 0 or y < 0 or x+w > 1280 or y+h > 720:
            raise Hold('bad installed MAA control ROI: '+key)
        scores = cv2.matchTemplate(native[y:y+h, x:x+w], needle, cv2.TM_CCOEFF_NORMED)
        _, score, _, (px, py) = cv2.minMaxLoc(scores)
        if not np.isfinite(score) or score < threshold:
            return None
        # Only one spatially separated match may be a click target.
        scores[max(0, py-nh//2):py+nh//2+1, max(0, px-nw//2):px+nw//2+1] = -1
        if cv2.minMaxLoc(scores)[1] >= threshold:
            return None
        return (1.5*(x+px+nw/2), 1.5*(y+py+nh/2))

    def press(self, frame, key):
        point = self.match(frame, key)
        if not point:
            raise Hold('live control not uniquely recognized: '+key)
        if key == 'ChooseProductList':
            x, y, w, h = self.task(key)['specificRect']
            if not (1040 <= x <= 1090 and 210 <= y <= 350 and 100 <= w <= 150 and 200 <= h <= 250):
                raise Hold('unrecognized product-specific click geometry')
            point = (1.5*(x+w/2), 1.5*(y+h/2))
        self.tap(frame, point)

    def home(self, account):
        from operator_home_labels_v1 import observe_account
        self.check()
        if not self.app.goto_main_menu():
            raise Hold('could not reach owned account home')
        uid, evidence = observe_account(self.app)
        if uid != account or len(evidence) != 2:
            raise Hold('two fresh owned account home frames required')
        return evidence

    def depot(self, account):
        from maa_utility_custom_v1 import _submit
        before = self.home(account)
        result = _submit(self.app, 'Depot', {}, 'dualchip_inventory', self.out/('depot_'+uuid4().hex),
                         timeout=self.check(105))
        if result.get('status') != 'native_completed_effect_pending' or result.get('timed_out'):
            raise Hold('native Depot scan incomplete')
        path = Path(result['callbacks'])
        counts = depot_counts(json.loads(path.read_text('utf-8')), result['taskid'])
        after = self.home(account)
        return counts, dict(path=str(path), sha256=_sha(path), taskid=result['taskid'],
                            account=account, home_evidence=[*before, *after], at=_utc())

    def enter_factory(self, account):
        from daily_base_overview_v1 import overview
        self.home(account)
        home = self.shot('home_base_entry')
        entry = _unique(_rows(home), (1320, 780, 1680, 1040), r'基建')
        if not entry:
            raise Hold('base home entry not uniquely recognized')
        self.tap(home, entry[1:])
        self.wait(1)
        base = self.shot('base_overview')
        rows = _rows(base)
        if not overview(rows):
            raise Hold('base overview / building mode OFF not verified')
        # Room-label title is the safe tap. Never click the lower notification
        # overlay, which historical visual probes showed collects products.
        labels = sorted(_hits(rows, (100, 350, 860, 990),
                              lambda t: bool(re.fullmatch(r'制造站[0OIl|.·…]{0,4}', t))),
                        key=lambda row: row[1])
        if not labels:
            raise Hold('no safe visible manufacturing station label')
        self.tap(base, (labels[-1][1], labels[-1][2]-7))
        entrance = self.shot('factory_room_entrance')
        room = _unique(_rows(entrance), (570, 20, 900, 94), r'制造站B\d{3}')
        summary = _hits(_rows(entrance), (168, 910, 755, 1030), lambda t: t in
            (*REGULAR, *EXCLUDED, *(item[1]+'双芯片' for item in ROLES.values())))
        if not room or len(summary) != 1:
            raise Hold('manufacturing camera room identity not verified')
        # Expansion arrow on the existing known product summary, not collect.
        self.tap(entrance, (742, 836))
        opened, frame = self.stable_room('factory_opened')
        if opened['room_id'] != room[0][-4:]:
            raise Hold('factory camera/detail station mismatch')
        return opened, frame

    def stable_room(self, tag):
        a = self.shot(tag+'_first')
        self.wait(.35)
        b = self.shot(tag+'_second')
        state, readback = room_from_frame(a), room_from_frame(b)
        if not _same_state(state, readback):
            raise Hold('two manufacturing frames did not agree: '+tag)
        readback.update(first_evidence=a['screenshot'], evidence_sha256=b['sha256'])
        return readback, b

    def rooms(self, start, frame):
        rooms = []
        tabs = self.tabs(frame)
        if not tabs or sorted(tabs) != list(range(1, len(tabs)+1)):
            raise Hold('manufacturing side tabs not entirely readable')
        for index in sorted(tabs):
            room, frame = self.open_tab(frame, index)
            if any(previous['room_id'] == room['room_id'] for previous in rooms):
                raise Hold('tab selection does not identify distinct physical stations')
            rooms.append(dict(room, tab=index))
        return rooms, frame

    @staticmethod
    def tabs(frame):
        # Full-frame v6 OCR on saved native B301/B302 merges the three yellow
        # level pips into the numeric label (01000, 02.0, 03…). Recognize that
        # narrow suffix only, in that tab's ordered vertical stripe.
        hits = _hits(_rows(frame), (15, 258, 135, 810),
                     lambda t: bool(re.fullmatch(r'0[1-4][0OIl|.·…]{0,5}', t)))
        result = {}
        for text, _, y in hits:
            number = int(text[:2])
            if number in result or abs(y-(318+(number-1)*122)) > 37:
                return {}
            result[number] = (180, y)
        return result

    def open_tab(self, frame, index, expected=None):
        pt = self.tabs(frame).get(index)
        if not pt or not room_from_frame(frame):
            raise Hold('manufacturing side tab not in a recognized room-detail page')
        self.tap(frame, pt)
        room, frame = self.stable_room('tab_'+str(index))
        if expected is not None and room['room_id'] != expected:
            raise Hold('target physical room ID mismatch; no product change')
        return room, frame

    @staticmethod
    def staff_compare(before, current):
        """Read back the same three portrait slots, excluding mood/time labels."""
        import cv2
        import numpy as np
        from PIL import Image
        def cuts(path):
            with Image.open(path) as img:
                gray = np.asarray(img.convert('L').resize((1920, 1080)))
            return [gray[902:989, x:x+124].copy() for x in (434, 594, 754)]
        left, right = cuts(before), cuts(current)
        return any(a.std() > 8 for a in left) and all(
            (a.std() > 8 and b.std() > 8 and cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0] > .91)
            or (a.std() <= 8 and b.std() <= 8 and np.mean(cv2.absdiff(a, b)) < 3)
            for a, b in zip(left, right))

    @staticmethod
    def decrease_point(frame):
        """Recognize the white/gray minus bar; full-frame OCR omits it."""
        import cv2
        import numpy as np
        from PIL import Image
        with Image.open(frame['screenshot']) as img:
            gray = np.asarray(img.convert('L').resize((1920, 1080)))
        x0, y0 = 1251, 670
        _, _, regions, centers = cv2.connectedComponentsWithStats(
            (gray[y0:716, x0:1335] >= 155).astype('uint8'))
        found = [(x0+cx, y0+cy) for (x, y, w, h, area), (cx, cy) in zip(regions[1:], centers[1:])
                 if 18 <= w <= 42 and 3 <= h <= 11 and w/h >= 3 and area/(w*h) >= .8]
        return found[0] if len(found) == 1 else None

    def preflight_commit(self, original):
        edges = min(original['quantity']-1, 99-original['quantity'])
        if self.check() < 30 + 2.0*edges:
            raise Hold('remaining owner time insufficient to restore the saved queue safely')

    def collect(self, room, frame):
        if not room['used'] or not room['ready_control']:
            raise Hold('same-room collection is not visibly ready')
        target = _unique(_rows(frame), (1620, 912, 1830, 1015), r'收取')
        if not target:
            raise Hold('same-room collection target ambiguous')
        self.tap(frame, target[1:])
        after, frame = self.stable_room('post_collection')
        if (after['room_id'] != room['room_id'] or after['product'] != room['product']
                or after['used'] != 0):
            raise Hold('same-room collection effect not verified; do not repeat blindly')
        return after, frame

    def draft(self, room, frame, key, product, quantity, *, restoring=False):
        self.press(frame, 'ChooseProductList')
        frame = self.shot('product_catalog')
        if key.startswith('ChooseDualchip-'):
            if not self.match(frame, 'ChooseChipTabSelected'):
                self.press(frame, 'ChooseChipTab')
                frame = self.shot('chip_catalog')
            if not self.match(frame, 'ChooseChipTabSelected'):
                raise Hold('selected chip catalog tab not verified')
        elif key == 'ChoosePureGold':
            if not self.match(frame, key):
                self.press(frame, 'ChoosePureGoldTab')
                frame = self.shot('gold_catalog')
        self.press(frame, key)
        self.wait(.6)
        state, frame = self.stable_room('product_preview')
        if (state['room_id'] != room['room_id'] or state['product'] != product
                or not self.match(frame, 'ConfirmProductChange')):
            raise Hold('exact same-room product edit preview not verified')
        if restoring and quantity >= 51 and state['quantity'] < quantity:
            # MAX is never used on chips. For an original larger queue, it is
            # only a noncommitting edit shortcut; finish at the exact snapshot.
            self.press(frame, 'ClickProductMax')
            state, frame = self.stable_room('restore_quantity_max_preview')
            if (state['room_id'] != room['room_id'] or state['product'] != product
                    or not self.match(frame, 'ConfirmProductChange')):
                raise Hold('restore quantity shortcut did not preserve edit mode')
        step_limit = 50 if restoring else 4
        while state['quantity'] != quantity and step_limit:
            previous = state
            if state['quantity'] < quantity:
                self.press(frame, 'ClickProductIncrease')
                expected = state['quantity']+1
            elif restoring:
                decrease = self.decrease_point(frame)
                if not decrease:
                    raise Hold('exact restore decrease control not recognized')
                self.tap(frame, decrease)
                expected = state['quantity']-1
            else:
                raise Hold('initial chip preview quantity exceeds authorized shortfall')
            frame = self.shot('preview_quantity')
            state = room_from_frame(frame)
            if (not state or state['quantity'] != expected or state['room_id'] != previous['room_id'] or
                    state['product'] != product or not self.match(frame, 'ConfirmProductChange')):
                raise Hold('quantity control did not change exactly one on same preview')
            step_limit -= 1
        state, frame = self.stable_room('preview_ready')
        if (state['quantity'] != quantity or state['room_id'] != room['room_id'] or
                state['product'] != product or not self.match(frame, 'ConfirmProductChange')):
            raise Hold('exact quantity in final same-room preview not verified')
        return state, frame

    def safe_secondary(self, frame, room_id):
        rows = _rows(frame)
        # ProductFinalConfirm is a generic template used elsewhere (SSS). It
        # alone is never authority to accept a modal or cancel an active line.
        positive = _hits(rows, (420, 310, 1540, 724), lambda t: any(s in t for s in
            ('更改制造计划', '更改生产计划', '更改制造方案', '执行新的制造计划', '更换制造产品')))
        forbidden = _hits(rows, (360, 250, 1660, 840), lambda t: any(s in t for s in
            ('离开设施', '无人机', '清理该房间', '源石', '采购', '取消生产')))
        title = _unique(rows, (570, 20, 900, 94), r'制造站B\d{3}')
        return bool(title and title[0] == '制造站'+room_id and positive and not forbidden
                    and self.match(frame, 'ProductFinalConfirm'))

    def apply_draft(self, frame, room_id, save_final_intent):
        self.press(frame, 'ConfirmProductChange')
        self.wait(.6)
        frame = self.shot('commit_response')
        if self.match(frame, 'ProductFinalConfirm'):
            if not self.safe_secondary(frame, room_id):
                raise Hold('unverified manufacturing secondary confirmation; no click')
            save_final_intent(frame)
            self.press(frame, 'ProductFinalConfirm')


def _journal_path(app, out, account):
    root = getattr(app, 'BASE', None)
    # Portable runtime BASE is the scoped state directory. Receivers without
    # BASE must provide the same output root for repeated calls.
    folder = Path(root) / 'runtime_state' if root else Path(out).resolve()
    key = hashlib.sha256(json.dumps(account, sort_keys=True).encode()).hexdigest()[:24]
    return folder/'dualchip_mfg'/(key+'.json')


def outstanding(app, out, expected_account):
    """Find an unfinished station loan even when the outer goal receipt was interrupted."""
    from account_progress_v1 import account
    identity = account(expected_account.get('client'), expected_account.get('uid'))
    path = _journal_path(app, out, identity)
    if not path.is_file():
        return None
    row = json.loads(path.read_text('utf-8'))
    if row.get('account') != identity:
        raise ValueError('manufacturing journal account mismatch')
    if row.get('phase') == 'complete':
        return None
    if row.get('role') not in ROLES or row.get('required') not in (3, 4):
        raise ValueError('cannot restore manufacturing loan without its original role and quantity')
    return dict(role=row['role'], required=row['required'], submitted=True, journal=str(path))


def service(app, out, *, role, required, expected_account, remaining=None, quoted_owned=None, resume_only=False):
    """Run or reconcile the bounded batch; caller owns the single live host.

    `required` is the exact real E1→E2 need (five stars: 3; six stars: 4),
    not a manufacturing quantity. `quoted_owned` may be the current caller's
    same-account promotion slot count (including known zero); contradicting
    nonempty Depot evidence blocks. When resuming, do not change role/required.
    `resume_only` refuses to open or start a new batch when none is pending.
    """
    from account_progress_v1 import account
    identity = account(expected_account.get('client'), expected_account.get('uid'))
    if role not in ROLES or type(required) is not int or required not in (3, 4):
        raise ValueError('exact native role and 3/4-piece promotion requirement needed')
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    output = out/('receipt_'+uuid4().hex[:12]+'.json')
    journal = _journal_path(app, out, identity)
    result = dict(role=role, required=required, account=identity, journal=str(journal), receipt=str(output),
                  drones_used=False, shopping_submitted=False, battles_started=False, rotation_submitted=False,
                  auto_refill_settings_touched=False)
    packet = None
    active = False

    def emit(status, **extra):
        phase = packet.get('phase') if packet and active else None
        result.update(status=status, phase=phase, submitted=phase is not None,
                      restoration_pending=phase is not None and phase not in ('restored', 'complete'), **extra)
        _write(output, result)
        return result

    def save(phase, **data):
        nonlocal packet, active
        packet = dict(packet or {}, phase=phase, updated_at=_utc(), **data)
        _write(journal, packet, exclusive=not active and not journal.exists())
        active = True

    try:
        if getattr(app, 'PKG', None) != identity['client']:
            raise Hold('bound client does not match promotion account')
        if journal.exists():
            packet = json.loads(journal.read_text('utf-8'))
            if packet.get('account') != identity:
                raise Hold('existing manufacturing journal account mismatch')
            active = packet.get('phase') != 'complete'
        if resume_only and not active:
            return emit('no_pending_manufacturing_transaction')
        live = _Live(app, out/'frames', remaining)
        if active:
            if (packet['role'], packet['required']) != (role, required):
                return emit('previous_batch_needs_reconciliation', previous=packet)
            result.update(packet['report'])
            leased = packet['original']
            before_stock = packet['before_stock']
            phase = packet['phase']
            if phase != 'restored':
                # Do not use generic back/home on a possible pending confirmation.
                current = live.shot('resume_current_boundary')
                has_final = live.match(current, 'ProductFinalConfirm')
                same_owner = live.binding == packet['owner']
                if (has_final and same_owner and phase in ('chip_apply_intent', 'restore_apply_intent')
                        and live.safe_secondary(current, leased['room_id'])):
                    restoring = phase == 'restore_apply_intent'
                    save('restore_final_intent' if restoring else 'chip_final_intent',
                         **{'restore_confirmation' if restoring else 'chip_confirmation': current})
                    live.press(current, 'ProductFinalConfirm')
                    if not restoring:
                        live.wait(6)
                    current, frame = live.stable_room('same_owner_final_continuation')
                    phase = packet['phase']
                elif has_final or live.match(current, 'ConfirmProductChange'):
                    raise Hold('pending manufacturing edit or modal; reconcile original intent without replay')
                else:
                    _, frame = live.enter_factory(identity)
                    current, frame = live.open_tab(frame, leased['tab'], leased['room_id'])
            else:
                current = frame = None
        else:
            counts, source = live.depot(identity)
            report = stock_report(role, required, counts, quoted_owned=quoted_owned)
            result.update(report, inventory=source)
            missing = report['deficit']
            if missing == 0:
                return emit('already_stocked')
            if any((row['deficit'] or 0) > 0 for row in report['materials']):
                from voucher_exchange_plan_v1 import material_options,use_material_adapter
                deficits=[r for r in report['materials'] if (r.get('deficit') or 0)>0]
                result['next_options']=material_options(app.BASE,identity,deficits,balances=counts)+list(result['next_options'])
                if any(r.get('deficit') is None for r in report['materials']):
                    return emit('materials_insufficient')
                routed=use_material_adapter(app,identity,dict(kind='dualchip',role=role,required=required),deficits,counts)
                result.update(material_exchange=routed,shopping_submitted=routed.get('submitted'))
                if routed['status']=='prior_exchange_needs_readback':return emit(routed['status'])
                if routed['status']!='material_exchange_verified':return emit('materials_insufficient')
                counts,source=live.depot(identity);report=stock_report(role,required,counts,quoted_owned=quoted_owned)
                result.update(report,inventory=source);missing=report['deficit']
                if any((r['deficit'] or 0)>0 for r in report['materials']):return emit('materials_insufficient')
            if missing is None or any(row['deficit'] is None for row in report['materials']):
                return emit('inventory_counts_unverified')
            start, frame = live.enter_factory(identity)
            rooms, frame = live.rooms(start, frame)
            result['rooms_observed'] = rooms
            eligible = candidates(rooms, missing)
            if not eligible:
                return emit('no_safe_borrowable_room', detail='no exact restorable normal-line plan')
            chosen = eligible[0]
            original, frame = live.open_tab(frame, chosen['tab'], chosen['room_id'])
            if original['product'] != chosen['product'] or not _safe_room(original, missing):
                raise Hold('borrow candidate changed before processing')
            if original['used']:
                prior_collection = original
                original, frame = live.collect(original, frame)
                result['original_output_collected'] = prior_collection
            if (original['used'] != 0 or not _safe_room(original, missing)
                    or original['product'] != chosen['product'] or
                    not live.staff_compare(chosen['evidence'], original['evidence'])):
                raise Hold('original normal line, capacity or staff readback unavailable')
            leased = dict(original, tab=chosen['tab'], staff_reference=frame['screenshot'],
                          staff_reference_sha256=frame['sha256'], progress_reset_allowed=True)
            live.preflight_commit(leased)
            before_stock = {row['id']: row['owned'] for row in (report['chip'], *report['materials'])}
            prefix = ROLES[role][0]
            preview, frame = live.draft(leased, frame, 'ChooseDualchip-'+role, report['chip']['name'], missing)
            if not live.staff_compare(leased['staff_reference'], preview['evidence']):
                raise Hold('same staff slots are not visible on final dualchip plan')
            live.preflight_commit(leased)
            save('chip_apply_intent', role=role, required=required, account=identity, original=leased,
                 report=report, inventory=source, before_stock=before_stock, chip_preview=preview,
                 output=str(out), chip_id=prefix+'3', owner=live.binding)
            live.apply_draft(frame, leased['room_id'], lambda f: save('chip_final_intent', chip_confirmation=f))
            live.wait(6)
            current, frame = live.stable_room('chip_batch_after_apply')
            phase = packet['phase']

        expected_qty = packet['report']['deficit']
        chip = packet['report']['chip']['name']
        if phase not in ('restored', 'restore_apply_intent', 'restore_final_intent'):
            if current['room_id'] != leased['room_id'] or current['product'] != chip:
                raise Hold('committed chip batch not visible in original station; do not replay')
            if (current['seconds'] not in (0, None) or current['quantity'] != 0):
                return emit('production_in_progress', original=leased, current=current)
            if phase != 'collected':
                if not current['used'] and phase == 'chip_collect_intent':
                    # A crash after collection is reconciled by final inventory
                    # after restoration; never issue a second collection click.
                    save('collected', collected_readback=current)
                else:
                    if current['used'] != expected_qty*CHIP_VOLUME:
                        raise Hold('ready bin does not equal exact authorized chip batch')
                    if phase == 'chip_collect_intent':
                        raise Hold('uncertain collection click; no repeat without reconciliation')
                    save('chip_collect_intent', chip_ready=current)
                    current, frame = live.collect(current, frame)
                    save('collected', collected_readback=current)
            if current['used'] != 0 or current['quantity'] != 0:
                raise Hold('chip work remains in the room; cannot restore product')
            if _sha(leased['staff_reference']) != leased['staff_reference_sha256'] or not live.staff_compare(
                    leased['staff_reference'], current['evidence']):
                raise Hold('station staff slots changed or cannot be re-read')
            preview, frame = live.draft(current, frame, REGULAR[leased['product']][2], leased['product'],
                                        leased['quantity'], restoring=True)
            if not live.staff_compare(leased['staff_reference'], preview['evidence']):
                raise Hold('same staff slots are not visible on final restore plan')
            save('restore_apply_intent', restore_preview=preview, owner=live.binding)
            live.apply_draft(frame, leased['room_id'], lambda f: save('restore_final_intent', restore_confirmation=f))
            current, frame = live.stable_room('restored_live_readback')

        if packet['phase'] != 'restored':
            if (current['room_id'] != leased['room_id'] or current['product'] != leased['product']
                    or current['quantity'] != leased['quantity'] or current['capacity'] != leased['capacity']
                    or current['seconds'] is None or current['seconds'] == 0
                    or live.match(frame, 'ConfirmProductChange') or live.match(frame, 'ProductFinalConfirm')
                    or _sha(leased['staff_reference']) != leased['staff_reference_sha256']
                    or not live.staff_compare(leased['staff_reference'], current['evidence'])):
                raise Hold('original room/product/queue/staff restoration not verified; no duplicate click')
            save('restored', restored_room=current)
        after, evidence = live.depot(identity)
        chip_id, pack_id = packet['chip_id'], packet['chip_id'][:-1]+'2'
        expected = {chip_id: before_stock[chip_id]+expected_qty,
                    pack_id: before_stock[pack_id]-2*expected_qty,
                    CATALYST: before_stock[CATALYST]-expected_qty}
        # A consumed ingredient may vanish from Depot at true zero; do not
        # manufacture a numerical zero out of absence. Exact chip increase is
        # the final product proof; flag non-explicit zero ingredients separately.
        bad = {key: dict(expected=n, observed=after.get(key)) for key, n in expected.items()
               if after.get(key) != n and (key == chip_id or n != 0 or key in after)}
        if bad:
            return emit('inventory_effect_unverified', original=leased, inventory_after=evidence,
                        restored_room=packet['restored_room'], mismatches=bad)
        save('complete', inventory_after=evidence, after_stock={k: after.get(k) for k in expected},
             expected_after_stock=expected)
        return emit('manufactured_verified', original=leased, restored_room=packet['restored_room'],
                    inventory_after=evidence, manufactured_quantity=expected_qty,
                    explicit_ingredient_readback={k: after.get(k) for k in (pack_id, CATALYST)})
    except (Hold, OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        return emit('manufacturing_reconciliation_required' if active else 'blocked_before_commit',
                    detail=str(exc), previous=packet if active else None)
