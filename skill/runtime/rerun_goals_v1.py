"""Reconcile this rerun's mission board and medal set before material farming."""
from contextlib import contextmanager
from difflib import SequenceMatcher
from unittest.mock import patch
import re

from scan_retry_v1 import norm
import activity_phase_v1 as phase


class Review(Exception):
    """Evidence is insufficient for automatic spending, not a defeat."""


def required(event):
    if event.get('kind')=='new':
        plan=event.get('phase_plan') or {}
        return {tuple(row) for row in plan.get('objectives',[])}
    keys={(s,'normal') for s in event.get('replay_stages',[])}
    keys.update((s,'stars') for s in event.get('task_three_star_targets',[]))
    keys.update((s,'challenge') for s in event.get('required_challenge_replays',[]))
    keys.update((str(n),'count') for n in event.get('task_clear_targets',[]))
    size=(event.get('phase_plan') or {}).get('mission_count')
    if not keys or (size is not None and len(keys)!=size):
        raise Review('复刻任务目录不完整')
    return keys


def objective(text):
    # Only a literal clear condition can authorize a job. Qualifiers must not
    # silently disappear (e.g. "without a support unit" is not just "clear").
    text=norm(text).strip('•-。')
    count=re.fullmatch(r'通关活动关卡(\d+)次(?:,?不含教学关)?',text)
    if count:return count[1],'count'
    m=re.fullmatch(r'(?:以([3三])星(?:评价|等级)?)?(?:通关|完成)([A-Z0-9]+(?:-[A-Z0-9]+)*-\d+)(突袭(?:模式)?)?',text)
    if m and not (m[1] and m[3]):
        return m[2],('challenge' if m[3] else 'stars' if m[1] else 'normal')


def complete(s):
    return s in ('已完成','已领取','已领完') or (s.isascii() and s.isalpha() and
        s.startswith(('COM','CCOM')) and SequenceMatcher(None,s,'COMPLETED').ratio()>=.74)


def board(rows,keys):
    """Associate progress to one title on the same line; never the adjacent row."""
    records={}
    tokens=[(norm(s),x,y) for s,x,y in rows]
    for s,x,y in tokens:
        key=objective(s)
        if not key or key not in keys:continue
        if any(abs(b-y)<45 and a>x and '突袭' in t for t,a,b in tokens):continue
        total=int(key[0]) if key[1]=='count' else 1
        values=set()
        for t,a,b in tokens:
            if a<=x or abs(b-y)>45:continue
            m=re.fullmatch(r'(\d+)/(\d+)',t)
            if m and int(m[2])==total and int(m[1])<=total:values.add(total-int(m[1]))
            elif complete(t):values.add(0)
        if len(values)>1 or key in records:raise Review('同一任务进度不唯一：'+s)
        if values:records[key]=values.pop()
    return records


def texts(rows):
    return [norm(t) for t,_,_ in rows]


def find(rows,labels):
    return [(x,y) for t,x,y in rows if norm(t) in labels]


def title(e):
    return norm(e['name']).removesuffix('·复刻')


def medal_set(rows,event):
    text=' '.join(texts(rows))
    hit=re.findall(r'共计(\d+)枚',text)
    got=re.findall(r'已获得(\d+)枚',text)
    if (title(event)+'蚀刻章套组' not in [s.replace('·复刻','') for s in texts(rows)] or
        len(hit)!=1 or len(got)!=1 or not 0<=int(got[0])<=int(hit[0]) or not int(hit[0])):
        return None
    return dict(owned=int(got[0]),total=int(hit[0]))


def missing_medals(rows):
    """Only inspect unearned cards. Obtained descriptions and global totals are not goals."""
    values={}
    for label,x,y in rows:
        if norm(label)!='获得方式':continue
        names=[t for t,a,b in rows if abs(a-x)<280 and 32<=y-b<=90 and
               ('奖章' in t or '“' in t or '「' in t)]
        conditions=[(b,a,norm(t)) for t,a,b in rows if x+40<a<1610 and -18<=b-y<=55]
        if not conditions:continue
        name=names[-1] if names else ''
        condition=''.join(t for b,a,t in sorted(conditions)).strip('-')
        if name and condition:values[norm(name)]=condition
    return values


def medal_targets(event,medals):
    wanted=set()
    for text in medals.values():
        raw=re.sub(r'\(\d+/\d+\)$','',text)
        key=objective(raw)
        if key and phase.pending_target(event,key):
            continue
        if any(s.get('name') and '['+norm(s['name'])+']' in raw for s in phase.future(event)):
            continue
        if raw.startswith(title(event)+'活动期间,'):
            condition=raw.split(',',1)[1]
            if re.fullmatch(r'在\[[^]]+\]中消耗\d+.+|累计(?:击败|部署|将).+|获得赠送干员.+',condition):
                continue  # leave the condition visible; this does not authorize spending
        if key and key in required(event) and key[1]!='count':
            wanted.add(key)
        elif (re.fullmatch(r'获得\d+枚前置蚀刻章',raw) or
              any(k and norm(k) in raw and '领取奖励' in raw for k in event.get('task_keywords',[]))):
            continue  # dependent medals; the board is the actual source of missing stages
        else:
            raise Review('需单独核对奖章条件：'+text)
    return wanted


def unique(items):
    if len(items)!=1:raise Review('当前页入口不唯一')
    return items[0]


class Audit:
    def __init__(self,app,event,claim):
        self.app,self.event,self.claim=app,event,claim
        self.report=dict(event=event['name'],start=event.get('start'),status='checking',
                         checks=[],repairs=[],claimed_buttons=0)
        self.fresh=event.get('kind')=='new'
        self.report.update(kind=event.get('kind'),next_review_at=(event.get('phase_plan') or {}).get('next_review_at'))
        self.bound=None
        self.played=set()
        state=app._RUN_SUMMARY.setdefault('event',{})
        state['rerun_goals']=self.report
        state['activity_goals']=self.report

    def idle(self):
        if self.app._maa_task_queue_running() is not False:raise Review('队列尚未空闲')

    def capture(self,tag):
        path=self.app.shot('rerun_'+tag)
        rows=self.app.ocr(path) if path else []
        self.current['frames'].append(str(path))
        return rows

    def read(self,tag,accept):
        for attempt in range(3):
            rows=self.capture(tag)
            if accept(rows):return rows
            if attempt<2:self.app.wait(1)
        raise Review(tag+' 页面未核实')

    def scroll(self,x):
        self.idle()
        self.app.swipe(x,885,x,420,850)
        self.app.wait(1.5)

    def missions(self):
        app,e=self.app,self.event
        keys=required(e)
        if not e.get('task_claim_enabled',True) or not app._plan_allows('event_task_claim'):
            raise Review('本期领奖未启用，不能推断已领取')
        self.idle()
        # Reuse the existing claim/overlay driver. Its final "no button"
        # observation is the start of this scan, never proof of a clear.
        if not e.get('task_keywords'):
            # Match only a unique task-labelled control on this event's own
            # lobby. No coordinate or previous event title is carried over.
            from pathlib import Path
            read=app.ocr
            def discover(path,*args,**kw):
                rows=read(path,*args,**kw)
                if path and Path(path).name.startswith('event_task_lobby') and title(e) in texts(rows):
                    names=[s for s,x,y in rows if re.fullmatch(r'(?:活动任务|任务列表|任务奖励|活动任务奖励|[\u4e00-\u9fff]{2,7}任务单)',norm(s))]
                    if len(names)==1:e['task_keywords']=names
                return rows
            with patch.object(app,'ocr',discover):
                claimed=self.claim(e)
        else:claimed=self.claim(e)
        if claimed is not True:raise Review('本期任务或领奖结果待核')
        rewards=app._RUN_SUMMARY['event'].get('task_rewards') or {}
        self.report['claimed_buttons']+=int(rewards.get('claimed_buttons') or 0)
        labels={norm(k) for k in e.get('task_keywords',[]) if k}
        found={}
        previous=None
        for n in range(len(keys)+2):
            def on_page(rows):
                tokens=texts(rows)
                return bool({s.strip('“”*＊·') for s in tokens}&labels or
                    (any(objective(t) in keys for t in tokens) and
                     any('REQUIREMENT' in t or '任务' in t for t in tokens)))
            rows=self.read('tasks',on_page)
            if any('待领取' in t or t in ('领取','领取奖励','一键领取','全部领取','领取全部')
                   for t in texts(rows)):raise Review('复刻任务仍有待领项')
            current=board(rows,keys)
            for k,v in current.items():
                if found.setdefault(k,v)!=v:raise Review('同一任务进度冲突：'+k[0])
            if keys==found.keys():break
            if previous==current:break
            previous=current
            anchors=[(x,y) for t,x,y in rows if objective(t) in keys]
            if not anchors:break
            self.scroll(min(1600,max(x for x,_ in anchors)+400))
        self.current.update(tasks_seen=len(found),tasks_total=len(keys),
            missing=[dict(stage=k[0],layer=k[1],remaining=n) for k,n in found.items() if n],
            unread=[list(k) for k in sorted(keys-found.keys())])
        self.current.update(claimed=True,board_frames=list(self.current['frames']))
        if not found:raise Review('未读到本期任务进度')
        return found

    def medals(self,need_details):
        app,e=self.app,self.event
        self.idle()
        app.back()
        app.wait(1.5)
        def lobby(rows):
            words=texts(rows)
            return (title(e) in {t.removesuffix('·复刻') for t in words} and
                    any(norm(k) in words for k in e.get('task_keywords',[])+e.get('combat_keywords',[]) if k))
        rows=self.read('lobby',lobby)
        anchors=find(rows,{'查看蚀刻章套组','蚀刻章套组','查看蚀刻章'})
        if not anchors and ('本期无蚀刻章' in texts(rows) or e.get('medal_applicable') is False):
            self.current['medals']=dict(applicable=False)
            return True
        self.idle()
        app.tap(*unique(anchors))
        app.wait(1.5)
        rows=self.read('medals',lambda r:medal_set(r,e))
        counts=self.current['medals']=medal_set(rows,e)
        self.current['set_frame']=self.current['frames'][-1]
        gap=counts['total']-counts['owned']
        if need_details and gap:
            self.idle()
            app.tap(*unique(find(rows,{'蚀刻章列表'})))
            app.wait(2)
            conditions=counts['missing']={}
            last=None
            for n in range(counts['total']+1):
                rows=self.read('medal_list',lambda r:'总收集数' in texts(r) and '活动奖章' in texts(r))
                if not n and title(e) not in texts(rows):raise Review('章组列表活动身份不符')
                for name,condition in missing_medals(rows).items():
                    if len(condition)>len(conditions.get(name,'')):conditions[name]=condition
                if len(conditions)>=gap:break
                fingerprint=[norm(t) for t,x,y in rows if 500<x<1600 and y>145]
                if last==fingerprint:break
                last=fingerprint
                self.scroll(1270)
            if len(conditions)!=gap:raise Review('缺章数量与可读条件不符')
            self.idle()
            app.back()
            app.wait(1.5)
            rows=self.read('medal_return',lambda r:lobby(r) or medal_set(r,e))
        if not lobby(rows):
            self.idle()
            app.back()
            app.wait(1.5)
            self.read('lobby_return',lobby)
        return not gap
    def snapshot(self):
        self.current=dict(frames=[])
        self.report['checks'].append(self.current)
        found=self.missions()
        missing={k:n for k,n in found.items() if n}
        # Only drill into individual medal conditions when the board alone
        # cannot explain a missing medal. Never infer "all tasks" from medals.
        stages={(s,'normal' if m=='stars' else m) for s,m in missing if m!='count'}
        complete_set=self.medals(not stages)
        if not stages and not complete_set:
            special=medal_targets(self.event,self.current['medals']['missing'])
            stages.update((s,'normal' if m=='stars' else m) for s,m in special)
            if not stages and not missing:
                conditions=self.current['medals']['missing']
                waiting=any(text.startswith(title(self.event)+'活动期间,') for text in conditions.values())
                if not phase.future(self.event) and not waiting:
                    raise Review('本期缺章，未确认可自动完成的条件')
                self.report['future_medals_pending']=bool(phase.future(self.event))
                self.report['pending_conditions']=conditions
        if not stages and self.current['unread']:
            raise Review('本期任务列表未覆盖全部目标')
        return stages,max((n for (s,m),n in missing.items() if m=='count'),default=0)

    def hold(self,reason):
        self.report.update(status='needs_review',reason=reason)
        state=self.app._RUN_SUMMARY['event']
        state.update(status='rerun_goals_pending',detail=reason)
        self.app.log('[复刻核对] '+reason+'；暂不刷材料，保留独立日常')
        attention=self.app._RUN_SUMMARY.get('page_attention') or {}
        if (not attention or attention.get('blocks_daily') is False or
                attention.get('status') in ('resolved','resolved_by_ai_recheck')):
            self.app._event_page_attention('rerun_goals_pending',stage=self.event['name'],battle_result=reason)
        return False

    def phase_start(self):
        e=self.event
        p=e.get('phase_plan') or {}
        if phase.due(e):
            from event_sections_v1 import renew_if_due
            if not renew_if_due(self.app,e) or phase.due(e):
                raise Review('新分区已到开放时间，目录尚未更新')
            p=e['phase_plan']
        if p.get('unresolved_notice'):
            raise Review(p.get('review') or '新增关卡待核')
        self.keys=required(e)
        self.bound=phase.binding(self.app,e,self.keys)
        return phase.read_complete(self.bound,self.keys)

    def reuse(self,receipt):
        event=self.event
        self.report.update(status='verified',cache_hit=True,verified_from=receipt['run_id'],
                           tasks_total=receipt['tasks'],medals=receipt['medals'],count_remaining=0,
                           revision=receipt['key']['revision'])
        state=self.app._RUN_SUMMARY['event']
        state['task_rewards']=dict(status='completed',claimed_buttons=0,cache_hit=True,
            detail='已核同账号本期任务全部领取及蚀刻章齐全，本次未重复进入')
        state['progress_navigation']=dict(status='skipped_verified_completion',
                                         event=event['name'],event_start=event['start'])
        self.app.log('[活动核对] 本阶段任务已领、章组已齐，跳过任务与章组页面')
        return True

    def remember(self):
        self.report['revision']=phase.revision(self.event,self.keys)
        medals=self.current.get('medals') or {}
        if medals.get('owned')!=medals.get('total'):
            self.report.update(status='open_tasks_verified',pending_conditions=medals.get('missing',{}))
            return
        if not self.bound:return
        try:
            summary=self.app._RUN_SUMMARY
            source=summary.get('run_id') or summary.get('navigation_guard_run_key') or self.current.get('set_frame')
            if phase.save_complete(self.bound,self.keys,self.current,str(source)):
                self.report['saved_complete']=True
        except (OSError,ValueError,TypeError,KeyError) as exc:
            self.report['cache_warning']=str(exc)

    def priority(self,worker):
        app,e=self.app,self.event
        try:
            permission='event_first_clear' if self.fresh else 'event_task_replay'
            if not app._plan_allows(permission):raise Review('未授权活动推进')
            cached=self.phase_start()
            if self.fresh:
                # Do not treat a medal or the previous phase as proof of a stage.
                clear=app.clear_event_stage
                def track(ev,item,mode='normal',**kw):
                    verify=app.verify_battle
                    def battle(*args,**options):
                        self.played.add((item['display'],mode))
                        return verify(*args,**options)
                    with patch.object(app,'verify_battle',battle):
                        return clear(ev,item,mode=mode,**kw)
                with patch.object(app,'clear_event_stage',track):
                    outcome=worker(e)
                if outcome is not True:
                    self.report['status']='first_clear_pending'
                    if outcome in ('deferred_event_job','deferred_ex_job','automation_unavailable'):
                        raise Review('本期新关作业未齐，保留已完成层')
                    return outcome
                if self.played:cached=None
            if cached:return self.reuse(cached)
            if self.fresh and (not self.keys or e['phase_plan'].get('unsupported_missions')):
                raise Review('本期活动任务表缺失或包含待核条件')
            todo,count=self.snapshot()
            if todo:
                app._RUN_SUMMARY['event']['progress_navigation']=dict(
                    status='live_rerun_gaps',event=e['name'],pending=sorted(todo))
                # Follow the existing daily pipeline for first proxy attempts.
                # A saved proxy that lost, or a current board contradicting a
                # prior clear, must switch to the exact Copilot job instead.
                ledger=(app._load_event_progress().get('events',{}).get(e['name'],{}).get('task_replay') or {})
                saved=ledger.get('stages',{}) if ledger.get('event_start')==e['start'] else {}
                order=[s['display'] for s in e['stages']] if self.fresh else e['replay_stages']
                pending=[(s,m) for s in order for m in ('normal','challenge') if (s,m) in todo]
                if set(pending)!=todo or len(pending)!=len(todo):raise Review('目标关号或层次不唯一')
                for s,m in pending:
                    key=s+(':challenge' if m=='challenge' else '')
                    if (s,m) in self.played:raise Review(key+' 本轮已战斗，未重复提交')
                    previous=None if self.fresh else (saved.get(key) or {}).get('status')
                    if previous in ('result_unknown','technical_error'):
                        raise Review(key+' 上次结果待对账')
                    self.idle()
                    if not app._plan_allows(permission):raise Review('目标权限已变化')
                    item=unique([v for v in e['stages'] if v.get('display')==s and v.get('internal')])
                    if m not in app._event_stage_modes(e,item):raise Review('目标模式不在已开放目录')
                    force=(self.fresh or m=='challenge' or previous in ('completed','failed','deferred')
                           or not self.current['missing'])
                    record=dict(stage=s,mode=m,route='copilot' if force else 'proxy')
                    self.report['repairs'].append(record)
                    if not force:
                        offset=len(app._RUN_SUMMARY.get('proxy_outcomes',[]))
                        result=worker(dict(e,replay_stages=[s],required_challenge_replays=[]))
                        proofs=app._RUN_SUMMARY.get('proxy_outcomes',[])[offset:]
                        if (result is False and len(proofs)==1 and proofs[0].get('stage')==s
                                and proofs[0].get('status')=='not_cleared'
                                and not app._RUN_SUMMARY.get('page_attention')):
                            # A proxy loss is not a second submission permit.
                            # Require a fresh pending row before switching jobs.
                            remaining,_=self.snapshot()
                            if (s,m) not in remaining:
                                raise Review(key+' 代理结算与实图不一致，仅核账')
                            self.idle()
                            if not app._plan_allows('event_task_replay'):raise Review('目标权限已变化')
                            record.update(route='proxy_then_copilot',proxy=proofs[0]['reason'])
                            force=True
                    if force:
                        if not self.fresh and m=='challenge' and app._event_task_replay_deferred_today(e,key):
                            raise Review(key+' 今日作业预算已用完')
                        result=app.clear_event_stage(e,item,mode=m,force_replay=True)
                        status=('completed' if result is True else 'pending_stamina' if result in
                                ('stamina','stamina_exhausted') else 'failed' if result in
                                ('battle_failed','retry_exhausted') else 'result_unknown')
                        if not self.fresh:
                            app._update_event_task_replay(e,key,status,'复刻实图查漏，本场作业：'+str(result))
                    record['result']=str(result)
                    if result in ('stamina','stamina_exhausted'):
                        self.report.update(status='pending_stamina',stage=key)
                        if any(r.get('result')=='True' for r in self.report['repairs']):
                            self.idle()
                            if app._plan_allows('event_task_claim') and self.claim(e) is not True:
                                raise Review('理智不足前已完成的任务待核领奖')
                        return 'stamina_exhausted'
                    if result is not True:raise Review(key+' 补关未核实：'+str(result))
                todo,count=self.snapshot()
                if todo:raise Review('补关后仍有未达条件，未重投：'+str(sorted(todo)))
            self.report.update(status='count_via_farm' if count else 'verified',count_remaining=count)
            if not count:self.remember()
            self.app.log(f'[活动核对] 任务 {len(required(e))} 项，章组 {self.current["medals"]}，剩余累计 {count}')
            return True
        except Review as exc:
            return self.hold(str(exc))

    def check_count(self,runs):
        before=self.report['count_remaining']
        try:
            todo,left=self.snapshot()
            if todo or left!=max(0,before-runs):
                raise Review('累计场次与实战或剩余奖章条件不符')
            self.report.update(status='verified' if not left else 'pending_count',count_remaining=left)
            if not left:self.remember()
            return True
        except Review as exc:
            return self.hold(str(exc))

    def after(self,result):
        if self.report['status'] in ('count_via_farm','pending_count'):
            self.report.update(status='pending_count',reason='累计场次尚差 '+str(self.report['count_remaining']))
            return False,True
        return result


@contextmanager
def daily(app,event):
    """Narrow existing full-day slot. Explicit standalone operations are unchanged."""
    fresh=event.get('kind')=='new' and bool(event.get('phase_plan')) and not event.get('zero_sanity')
    rerun=event.get('kind')=='rerun' and bool(event.get('replay_stages'))
    entry='mode_event_first_clear' if fresh else 'mode_event_rerun_tasks'
    if not (fresh or rerun) or not callable(getattr(app,entry,None)):
        yield None
        return
    claim=app.claim_event_task_rewards
    worker=getattr(app,entry)
    audit=Audit(app,event,claim)
    def prior(e):
        if e is event and audit.report['status'] in ('verified','open_tasks_verified','count_via_farm'):
            return True  # already claimed in this visit, do not leave the accepted detail
        return claim(e)
    def check(e):
        return audit.priority(worker) if e is event else worker(e)
    with patch.object(app,entry,check),patch.object(app,'claim_event_task_rewards',prior):
        yield audit
