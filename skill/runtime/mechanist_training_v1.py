"""Daily free specialist rewards; separate, explicit BlackFlow Mechanist training."""
import json
from pathlib import Path
import re

import cv2

from account_progress_v1 import uid_from_items
from task_tab_awards_v1 import clean, home_task, observe

TAB = '特勤任务'
NEED = '黑流常规行动保密等级≥1，通关任意结局后复核精二条件'


def hit(frame, name, box=(0, 0, 1920, 1080)):
    l, t, r, b = box
    pts = [(int(x), int(y)) for s, x, y in frame['rows']
           if clean(s) == name and l <= x <= r and t <= y <= b]
    return pts[0] if len(pts) == 1 else None


def words(frame, box=(0, 0, 1920, 1080)):
    l, t, r, b = box
    return ''.join(clean(s) for s, x, y in frame['rows'] if l <= x <= r and t <= y <= b)


def yellow(frame, pt):
    if not pt:
        return False
    x, y = pt
    tile = frame['image'][y-18:y+18, x-65:x+65]
    hsv = cv2.cvtColor(tile, cv2.COLOR_BGR2HSV)
    return cv2.countNonZero(cv2.inRange(hsv, (18, 135, 145), (33, 255, 255))) > tile.shape[0]*tile.shape[1]*.32


def limit_prompt(frame):
    """A limit dialogue is a decision for the executor, never an OK button."""
    text=words(frame)
    if not any(s in text for s in ('溢出经验','经验溢出','等级上限','阶段上限','已满级','已达满级','阶段已满','等级已满')):
        return False
    return any(s in text for s in ('是否','不再保留','不会保留','更换其他特勤','确认','突破','晋升','使用全部经验')) or not frame.get('bar')


def free_reward(frame):
    if (frame.get('bar') or {}).get('active')!=TAB or limit_prompt(frame):return
    if any(s in words(frame) for s in ('购买','支付','兑换','消耗源石','确认','是否','取消','正在连接','网络异常')):
        return
    point=hit(frame,'一键领取',(1300,900,1919,1079))
    return point if yellow(frame,point) else None


def exp_readback(frame):
    """Optional corroboration. The name, operator level and theme never gate a claim."""
    if (frame.get('bar') or {}).get('active')!=TAB:return
    level=words(frame,(1290,207,1460,280))
    exp=words(frame,(1470,230,1800,280))
    if level.isdigit() and re.fullmatch(r'\d+/[1-9]\d*',exp):
        return int(level),int(exp.split('/')[0])


def reward_cleared(frame):
    bar=frame.get('bar') or {}
    return (bar.get('active')==TAB and TAB not in bar['marked'] and not limit_prompt(frame)
            and not any(clean(t)=='一键领取' and y>890 for t,x,y in frame['rows']))


def profile(frame):
    """A level is not a cap. The EXP field distinguishes E1/80 from E2/80."""
    if (frame['bar'] or {}).get('active') != TAB:
        return None
    if not (hit(frame, '机械师', (0, 820, 650, 1079)) and
            '黑流树海' in words(frame, (0, 115, 630, 365))):
        return None
    level = words(frame, (1300, 205, 1460, 275))
    exp = words(frame, (1470, 235, 1785, 275))
    if not (level.isdigit() and 1 <= int(level) <= 90 and hit(frame,'EXP',(1450,170,1760,233))):
        return None
    cap = exp in ('-/-', 'MAX')
    if not cap and not re.fullmatch(r'\d+/[1-9]\d*', exp):
        return None
    point = hit(frame, '一键领取', (1400, 927, 1880, 1045))
    return dict(level=int(level), exp=exp, capped=cap, claim=point if yellow(frame, point) else None)


def overflow_cancel(frame):
    text = words(frame, (250, 490, 1670, 670))
    if not ('已达当前等级上限' in text and '溢出经验不会保留' in text and '更换其他特勤干员' in text):
        return None
    # Only the light X on the dark LEFT half, never the red affirmative.
    tile = frame['image'][706:832, 500:820]
    mask = cv2.inRange(tile, (212,)*3, (255,)*3)
    opts = [(int(500+x+w//2), int(706+y+h//2)) for x,y,w,h,a in cv2.connectedComponentsWithStats(mask)[2][1:]
            if 45 <= w <= 68 and 45 <= h <= 68 and .52 < a/(w*h) < .77
            and mask[y+h//2, x+w//2] == 0]
    return opts[0] if len(opts) == 1 else None


def lobby(frame):
    from permanent_progress_modules_v1 import theme_home
    if theme_home(frame['rows'], 'BlackFlow') and '生命游戏' in words(frame):
        return hit(frame, '特勤干员培训', (950, 0, 1520, 165))


def node(frame):
    """Locate the next elite marker relative to the actual LV80 column."""
    center = hit(frame, '80', (440, 328, 990, 443))
    if not (center and hit(frame, '精英化') and hit(frame, '训练') and hit(frame, '干员详情')):
        return None
    x, y = center
    if not hit(frame, 'MAX', (x-120, 545, x+60, 680)):
        return None
    area = frame['image'][510:686, x+62:x+240]
    picks = [(x+62+round(a), 510+round(b)) for a,b in cv2.connectedComponentsWithStats(
        cv2.inRange(area, (0,)*3, (35,)*3))[3][1:] if 54 < a < 123 and 58 < b < 120]
    # The locked icon is grey; its explanatory label identifies that case.
    label = hit(frame, '晋升至精英阶段2', (x+62, 730, x+240, 880))
    if label:
        return (label[0], y+216)
    return picks[0] if len(picks) == 1 else None


def promotion(frame):
    if not (hit(frame, '精英阶段2', (1200, 140, 1800, 295)) and hit(frame, '精英化')):
        return 'unknown', None
    area = (1180, 715, 1880, 1020)
    if hit(frame, '已晋升', area):
        return 'promoted', None
    text = words(frame, area)
    if not ('解锁条件' in text and '黑流树海的常规行动' in text
            and re.search(r'保密等级[·.・]?1及以上[,，]?通关任意结局', text)
            and not any(t in words(frame) for t in ('是否','消耗','扣除','支付','购买','网络异常'))):
        return 'unknown', None
    counts = re.findall(r'\(([01])/1\)', text)
    if counts == ['0']:
        return 'requires_clear', None
    button = hit(frame, '点击晋升', area)
    return ('ready', button) if counts == ['1'] and yellow(frame, button) else ('unknown', None)


def qualifies(details):
    return (len(details) == 1 and details[0].get('game_pass') is True
            and type(details[0].get('difficulty')) is int and details[0]['difficulty'] >= 1)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


class Visit:
    def __init__(self, app, available, receipt, folder, uid=None):
        self.app, self.ready, self.book = app, available, receipt
        self.out = Path(folder)
        self.uid = str(uid) if uid else None
        self.result = receipt['mechanist'] = dict(status='checking')

    def read(self, tag):
        require(self.ready(), 'owner_changed')
        frame = observe(self.app, 'mechanist_'+tag)
        require(frame and frame['path'] not in self.book['frames']
                and frame['image'].shape[:2] == (1080,1920), 'fresh_frame_missing')
        self.book['frames'].append(frame['path'])
        return frame

    def move(self, frame, kind, point=None):
        require(self.ready() and (point or kind == 'back'), 'unverified_'+kind)
        self.book['actions'].append(dict(kind=kind, point=point, before=frame['path']))
        ok = self.app.tap(*point) if point else self.app.back()
        require(ok is not False, kind+'_not_acknowledged')
        self.app.wait(1.5)
        return self.read(kind)

    def home(self, frame):
        require(home_task(frame, returning=True), 'mechanist_home_unverified')
        from press_committee_native_fallback_v1 import normalize_home_account
        uid = uid_from_items(normalize_home_account(frame['rows']))
        if not uid:
            from navigation_text_v1 import crop_read
            uid = uid_from_items(crop_read(self.app,frame['path'],(12,610,320,675),scale=3))
        require(uid and (not self.uid or str(uid)==self.uid), 'mechanist_account_changed')
        self.uid = str(uid)
        return frame

    def start(self, frame, kind):
        # Persist only unresolved actions across invocation/upgrade. No time-based retry.
        require(self.uid and self.ready(), 'mechanist_binding_missing')
        proof = dict(tab=TAB, kind=kind, before=frame['path'])
        self.book['pending_claim'] = proof
        self.guard.parent.mkdir(parents=True,exist_ok=True)
        with self.guard.open('x', encoding='utf8') as f:
            json.dump(proof, f, ensure_ascii=False)

    @property
    def guard(self):
        return Path(self.app.OUTPUT_DIR)/'mechanist'/self.uid/'pending.json'

    def complete(self, after, status):
        proof = dict(self.book['pending_claim'], after=after['path'], status=status)
        self.result.setdefault('effects', []).append(proof)
        self.guard.unlink()
        del self.book['pending_claim']
        if status == 'experience_verified':
            self.book['claims'].append(proof)

    def tasks(self, frame):
        card = home_task(self.home(frame))
        require(card, 'task_entry_missing')
        frame = self.move(frame, 'open_tasks', card['point'])
        require(frame['bar'], 'task_tabs_unverified')
        return self.select(frame)

    def select(self, frame):
        if frame['bar']['active'] != TAB:
            frame = self.move(frame, 'special_tasks', frame['bar']['points'][TAB])
        require((frame['bar'] or {}).get('active') == TAB, 'special_tab_not_verified')
        return frame

    def handoff_limit(self, frame):
        self.result.update(status='limit_pending',prompt=frame['path'],next='cancel_overflow_return_to_special_tasks')
        hold=getattr(self.app,'_startup_ai_wait',None)
        require(callable(hold),'special_reward_limit_preserve_scene')
        returned=[]
        def verify():
            fresh=self.read('limit_recheck')
            safe=(not limit_prompt(fresh) and free_reward(fresh) is not None)
            if safe:returned.append(fresh)
            return dict(ok=safe,state='special_tasks' if safe else 'special_reward_limit',
                        read_only=True,evidence=[fresh['path']],submitted=True,
                        instruction='不确认经验溢出；取消后回到原特勤任务页，保留待领，原事件 recheck。')
        state=hold('special_reward_limit',verify)
        require(state=='special_tasks' and returned and self.ready(),'special_limit_recheck_missing')
        self.complete(returned[-1],'limit_cancelled')
        self.result.update(status='limit_deferred',next='resolve_operator_limit_before_claim')
        return returned[-1]

    def daily_reward(self, frame):
        """Claim the selected operator's free reward only. No training or switch."""
        require(self.uid and not self.guard.exists(),'pending_action_read_only')
        point=free_reward(frame)
        if not point:
            self.result.update(status='no_visible_claim' if TAB not in frame['bar']['marked']
                               else 'claim_control_unverified')
            return frame
        before=exp_readback(frame)
        was_marked=TAB in frame['bar']['marked']
        self.start(frame,'experience')
        frame=self.move(frame,'claim_experience',point)
        stable=0
        for i in range(4):
            if limit_prompt(frame):return self.handoff_limit(frame)
            # OCR and the tab mark can both vanish on a transition. Reuse
            # this same frame and the actual click location, not another tap.
            if reward_cleared(frame) and not yellow(frame,point):
                after=exp_readback(frame)
                stable+=1
                if ((before is not None and after is not None and after>before)
                        or (was_marked and stable>=2 and (before is None or after is None))):
                    self.result.update(status='experience_verified',before=before,after=after,
                                       proof='exp_increased' if before and after else 'claim_and_mark_cleared_twice')
                    self.complete(frame,'experience_verified')
                    return frame
            else:stable=0
            if i<3:
                self.app.wait(1)
                frame=self.read('credit')
        raise RuntimeError('experience_pending_read_only')

    def claim(self, frame, before):
        self.start(frame, 'experience')
        frame = self.move(frame, 'claim_experience', before['claim'])
        for i in range(4):
            cancel = overflow_cancel(frame)
            if cancel:
                frame = self.move(frame, 'cancel_overflow', cancel)
                require(profile(frame)==before, 'cancel_unverified')
                self.complete(frame, 'overflow_cancelled')
                self.result.update(status='overflow_preserved')
                return frame
            after = profile(frame)
            if after and not after['claim'] and TAB not in frame['bar']['marked']:
                higher = after['level'] > before['level']
                if not after['capped'] and after['level'] == before['level']:
                    higher = int(after['exp'].split('/')[0]) > int(before['exp'].split('/')[0])
                if higher:
                    self.result.update(status='experience_verified', after=after)
                    self.complete(frame, 'experience_verified')
                    return frame
            if i < 3:
                self.app.wait(1)
                frame = self.read('credit')
        raise RuntimeError('experience_pending_read_only')

    def check_elite(self, frame):
        page = self.move(frame, 'training', lobby(frame))
        panel = self.move(page, 'elite_node', node(page))
        state, button = promotion(panel)
        self.result['condition'] = state
        require(state != 'unknown', 'elite_condition_unverified')
        if state == 'ready':
            self.start(panel, 'elite2')
            panel = self.move(panel, 'promote', button)
            for i in range(6):
                if promotion(panel)[0] == 'promoted':
                    break
                if (hit(panel,'MECHANIST',(530,725,1640,948))
                        and '有您的带领' in words(panel) and '是否' not in words(panel)):
                    # The full-screen voice line uses the centre, not the generic reward footer.
                    panel = self.move(panel,'dismiss_promotion',(960,540))
                    break
                if i < 5:
                    self.app.wait(1.5)
                    panel = self.read('promotion_result')
            require(promotion(panel)[0]=='promoted', 'promotion_pending_read_only')
            self.complete(panel, 'elite2_verified')
            self.result.update(condition='promoted', promoted=True)
        back = self.move(panel, 'back')
        if hit(back,'精英化') and hit(back,'干员详情') and hit(back,'训练'):
            back = self.move(back, 'back')
        require(lobby(back), 'theme_return_unverified')
        return back

    def return_home(self, frame):
        for _ in range(4):
            if home_task(frame, returning=True):
                return self.home(frame)
            text = words(frame)
            require(lobby(frame) or ('进入主题' in text and '源流堆栈' in text)
                    or ('查看全部主题' in text and '集成战略' in text),
                    'unrecognized_return_page')
            frame = self.move(frame, 'back')
        return self.home(frame)

    def attempt(self, frame):
        """An explicit single-run request only. No daily call can reach this by default."""
        controls = [clean(t) for t,x,y in frame['rows'] if x>1250 and y>690]
        if (any(t in words(frame) for t in ('继续探索','探索中','放弃','是否','确认','正在游玩其他主题'))
                or not hit(frame,'常规行动') or not lobby(frame)
                or sum(t in ('开始探索','一开始探索') for t in controls)!=1):
            self.result['status']='existing_or_uncertain_save'
            return frame
        params = dict(theme='BlackFlow', mode=0, difficulty=1, starts_count=1,
                      blackflow_strategy='ending1', squad='指挥分队', roles='稳扎稳打',
                      core_char='维什戴尔', investment_enabled=False, use_support=False,
                      use_nonfriend_support=False, refresh_trader_with_dice=False,
                      stop_at_final_boss=False, stop_at_max_level=False)
        self.start(frame, 'exploration')
        self.result['parameters'] = params
        response = self.app._run_maa_core_roguelike_once(params, timeout=5400)
        details = self.app._roguelike_settlement_details(self.app._LAST_MAA_RUN_LOG)
        self.result.update(exploration=response, settlements=details)
        require(response.get('ok') is True and len(details)==1, 'settlement_pending_read_only')
        for i in range(4):
            frame = self.read('post_battle')
            if lobby(frame):
                break
            self.app.wait(1)
        require(lobby(frame), 'post_battle_not_at_theme')
        self.complete(frame, 'settled')
        return self.check_elite(frame) if qualifies(details) else frame

    def run(self, frame, *, attempt=False):
        from permanent_progress_modules_v1 import ProgressUI
        require(self.uid and not self.guard.exists(), 'pending_action_read_only')
        before = profile(frame)
        if not before:
            self.result.update(status='profile_unverified' if hit(frame,'机械师') else 'other_or_unreadable_operator')
            return frame
        self.result.update(before=before)
        if before['capped'] and before['level']==80:
            self.home(self.move(frame,'back'))
            require(self.ready(), 'owner_changed')
            ui = ProgressUI(self.app,'BlackFlow',self.out/'mechanist')
            try:
                ui.navigate()
            finally:
                self.result['navigation'] = [p['screenshot'] for p in ui.pages]
            theme = self.check_elite(self.read('theme'))
            if self.result['condition']=='requires_clear':
                self.result.update(status='requires_clear', next=NEED)
                if attempt:
                    theme = self.attempt(theme)
            home = self.return_home(theme)
            if self.result['condition']!='promoted':
                return home
            self.result.pop('next',None)
            frame = self.tasks(home)
            before = profile(frame)
            require(before and not before['capped'], 'post_elite_profile_unverified')
            self.result.update(before_claim=before)
        if before['capped']:
            self.result.update(status={50:'elite1_required',90:'max_level'}.get(before['level'],'cap_unverified'))
        elif before['claim']:
            return self.claim(frame, before)
        else:
            self.result.update(status='claim_control_unverified' if TAB in frame['bar']['marked'] else 'no_visible_claim')
        return frame


def standalone(app, output, *, attempt=False, expected=None):
    """User-requested service on the existing receiver session, not another controller."""
    owner = getattr(app, '_RUN_MUTEX_HANDLE', None)
    ready = lambda: bool(owner and owner == app._RUN_MUTEX_HANDLE and app._maa_task_queue_running() is False)
    record = dict(actions=[], claims=[], frames=[])
    visit = Visit(app, ready, record, output, expected)
    try:
        page = visit.tasks(visit.read('home'))
        page = visit.run(page, attempt=attempt)
        visit.home(visit.move(page,'back') if page['bar'] else page)
        record.update(status=visit.result['status'], returned_home=True)
    except (OSError, ValueError, TypeError, RuntimeError, AttributeError, cv2.error) as exc:
        record.update(status='needs_review', reason=str(exc)[:170])
    return record
