"""Share map navigation only when the current event supplies the evidence."""
from contextlib import ExitStack,contextmanager
from pathlib import Path
from datetime import datetime
import re
from unittest.mock import patch
from scan_retry_v1 import norm,recover


def family(event,stage):
    if not isinstance(event,dict):return set()
    if event.get('zero_sanity') or 'zero_sanity' in str(event.get('kind','')) or event.get('classification')=='zero_sanity_special_event':return set()
    code=norm(stage)
    if not re.fullmatch(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+',code):return set()
    if code.split('-')[0]!=norm(event.get('stage_prefix','')):return set()
    entries=[norm(s.get('display','')) for s in event.get('stages',[]) if isinstance(s,dict)]
    if entries.count(code)!=1:return set()
    prefix=code.rsplit('-',1)[0]+'-'
    return {c for c in entries if c.startswith(prefix) and c[len(prefix):].isdigit()}


def upper_node(rows,stage):
    """A lone high map node needs its own OPERATION header and lower tab.

    Do not widen the detail header ROI or accept text from a modal/shortcut.
    """
    target=norm(stage)
    if not re.fullmatch(r'[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+',target):return None
    labels=[(norm(t),x,y) for t,x,y in rows]
    if any(any(k in t for k in ('前往上一次作战','开始行动','开始突袭','确认','取消','代理指挥',
               '推荐平均等级','敌方情报','附加条件','行动结束','任务失败','获得物资','演习'))
           for t,_,_ in labels):return None
    hits=[(x,y) for t,x,y in labels if t==target]
    if len(hits)!=1:return None
    x,y=hits[0]
    if not (230<=x<=1650 and 115<=y<180):return None
    if sum(t=='OPERATION' and abs(a-x)<=32 and 14<=y-b<=52 for t,a,b in labels)!=1:return None
    return x,y


def _clear_navigation(rows):
    return not any(k in str(t) for t,_,_ in rows for k in
                   ('确认','取消','开始行动','开始突袭','购买数量','获得物资','是否','网络异常','正在连接',
                    '理智恢复','附加条件','推荐平均等级','支付','售罄','关闭时间'))


def _terminal(rows):
    return any(norm(t) in ('ATTENTION','TO-DOLIST','MAINTHEME','前往上一次作战') for t,_,_ in rows)


def _labels(rows,target,*,near=False):
    """Reconstruct adjacent printed chunks only; never concatenate distant cards."""
    from navigation_text_v1 import key,same_label
    wanted=key(target)
    if len(wanted)<2 or any(c.isdigit() for c in wanted):return []
    words=[(key(t),x,y) for t,x,y in rows if 0<x<1920 and 0<y<1080 and key(t)]
    hits=[(x,y) for t,x,y in words if same_label(t,wanted,contextual=near)]
    if len(wanted)>=4:
        for a,x,y in words:
            if not (0<len(a)<len(wanted) and wanted.startswith(a)):continue
            for b,u,v in words:
                if a+b!=wanted:continue
                if ((0<u-x<=min(320,30*len(wanted)) and abs(y-v)<=18) or
                        (0<v-y<=65 and abs(x-u)<=65)):
                    hits.append(((x+u)//2,(y+v)//2))
    return sorted(set(hits))


def terminal_card(rows,title,*,strict=False,exchange=False):
    """A terminal event card. Closed combat is only a route for an open shop."""
    from navigation_text_v1 import key,same_label
    if not _terminal(rows) or not _clear_navigation(rows):return
    names=[]
    for t,x,y in rows:
        raw=re.sub(r'\s+','',str(t))
        if '活动已开放' not in raw:continue
        name=key(re.sub(r'^.*[<《〈「『]','',raw.split('活动已开放')[0].rstrip('>》〉」』')))
        if name:names.append((name,x,y))
    cards=_labels(rows,title,near=True)
    if exchange:
        exact=_labels(rows,title)
        if len(exact)!=1 or len(cards)!=1:return
        x,y=exact[0]
        ended=[(u,v) for t,u,v in rows if norm(t) in ('作战已结束','活动已结束')
               and abs(u-x)<185 and 15<y-v<165]
        if len(ended)==1 and any(norm(t)=='SIDESTORY' and 0<x-u<435 and abs(y-v)<210
                                for t,u,v in rows):
            return x,y
        return
    if strict and (len(cards)>1 or len(names)>1):raise AmbiguousNavigation
    if len(names)!=1:return
    banner,bx,by=names[0]
    if not same_label(banner,title,contextual=True):
        if strict and cards:raise AmbiguousNavigation
        return
    if len(cards)!=1:return
    x,y=cards[0]
    if abs(bx-x)>540 or not 25<=by-y<=440:return
    if banner!=key(title) and not _labels(rows,title):return
    return x,y


def prefer_current_event(app,result,rows):
    """Only choose a known navigation route, never infer a clear, reward or spend."""
    if not rows or not isinstance(result,dict) or result.get('status') not in ('open','none','uncertain') or result.get('classification'):
        return result
    calendar=(getattr(app,'_RUN_SUMMARY',{}).get('daily_stage_tip') or {}).get('active_side_stories') or []
    matches=[]
    now=datetime.now().timestamp()
    for story in calendar:
        try:
            start,end=(datetime.fromisoformat(story[k]) for k in ('start_utc','expire_utc'))
            if not (start.tzinfo and end.tzinfo and start.timestamp()<=now<end.timestamp()):continue
        except (KeyError,TypeError,ValueError):continue
        name=story.get('name')
        if name and terminal_card(rows,name):matches.append(name)
    if len(matches)!=1:return result
    name=matches[0]
    from navigation_text_v1 import same_label
    observed=result.get('name')
    if observed and not same_label(observed,name,contextual=True):return result
    if result.get('status')=='open' and observed==name:return result
    return dict(result,status='open',name=name,source='current_calendar_and_card',
                observed_name=observed,requires_event_map_visual_verification=True)


class AmbiguousNavigation(Exception):pass


def adapt_label(app,rows,event,labels,*,page):
    """Return a navigation-only view of this frame. No historical coordinates."""
    if (not event or not rows or not labels or
            event.get('zero_sanity') or event.get('_discovery_status')!='ready_for_visual_navigation'):
        return rows
    words={norm(t) for t,_,_ in rows}
    title=event.get('name') or ''
    if not _clear_navigation(rows):
        # Let the existing detail reader close a stage drawer, not a payment/decision dialog.
        if page=='section' and not any(
                k in t for t in words for k in ('取消','确认','获得物资','支付','购买数量','理智恢复')):
            return rows
        if any(_labels(rows,k,near=True) for k in labels):raise AmbiguousNavigation
        return rows
    if page=='terminal':
        pt=terminal_card(rows,title,strict=True)
        choices=[(title,pt)] if pt else []
    else:
        if page=='section':
            current={norm(s['display']) for s in event.get('stages',[]) if s.get('display')}
            if len(words&current)<2:return rows
        elif len(_labels(rows,title))!=1 or not any(
                _labels(rows,k) for k in _other_labels(event,labels)):
            return rows
        choices=[(label,pt) for label in set(labels) if len(norm(label))>=4
                 for pt in _labels(rows,label,near=True)]
    if len(choices)>1:
        if hasattr(app,'_RUN_SUMMARY'):
            app._RUN_SUMMARY.setdefault('event',{})['navigation_review']=dict(
                page=page,event=title,labels=list(labels),reason='ambiguous_current_targets')
        raise AmbiguousNavigation
    if not choices:return rows
    label,(x,y)=choices[0]
    if norm(label) in words:return rows
    # The ordinary consumer must still verify its destination, section or stage.
    if not callable(getattr(app,'_maa_task_queue_running',None)) or app._maa_task_queue_running() is not False:return rows
    summary=getattr(app,'_RUN_SUMMARY',{}).setdefault('event',{})
    summary['navigation_reuse']=dict(event=title,page=page,label=label,point=[x,y],
                                     scope='navigation_only')
    return [(label,x,y),*rows]


def _other_labels(event,labels):
    pool=set(event.get('task_keywords') or [])
    for group in (event.get('section_keywords') or {}).values():pool.update(group)
    return pool-set(labels)


def section_marker(rows,event):
    known={norm(label) for labels in (event.get('section_keywords') or {}).values()
           for label in labels if label}
    hits=[(norm(t),x,y) for t,x,y in rows if norm(t) in known]
    # Old single-tab evidence or two current tabs on one shifted navigation strip.
    return any(935<=y<=1075 for _,_,y in hits) or any(
        t!=u and min(y,v)>540 and abs(y-v)<=40 and abs(x-z)>=70
        for t,x,y in hits for u,z,v in hits)


def nodes(rows,codes):
    found={}
    for s,x,y in rows:
        c=norm(s)
        if c in codes and 100<=x<=1905 and 180<=y<=930:
            if c in found:return {}  # ambiguous page, not a reusable board
            found[c]=(x,y)
    return found


def standard_frame(path):
    from PIL import Image
    try:
        with Image.open(path) as image:return image.size==(1920,1080)
    except (OSError,TypeError,ValueError):return False


def page_matches(rows,event,codes):
    words={norm(s) for s,x,y in rows}
    if any(any(k in w for k in ('开始行动','代理指挥','开始突袭','推荐平均等级','销量与影响等级',
            '确认','确定','取消','任务失败','行动结束','获得物资','理智恢复','附加条件','获得蚀刻章',
            '首次获得','愿望清单','WISHLIST','MISSIONRESULTS','MISSIONACCOMPLISHED','MISSIONFAILED'))
            for w in words):return False
    labels=[s for vs in (event.get('section_keywords') or {}).values() if isinstance(vs,list) for s in vs]
    labels.extend(event.get('combat_keywords') or [])
    return (any(norm(s) in words for s in labels if isinstance(s,str) and s.strip())
            and (len(nodes(rows,codes))>=2 or
                 (section_marker(rows,event) and any(upper_node(rows,c) for c in codes))))


def refine(app,path,rows,stage,codes):
    if stage in nodes(rows,codes) or len(nodes(rows,codes))<2:return rows
    prefix=stage.rsplit('-',1)[0]
    if sum(norm(t).rstrip('-')==prefix and 100<x<1905 and 180<y<930 for t,x,y in rows)!=1:return rows
    return recover(app,path,rows,target=stage,roi=(100,140,1906,951),line_only=True)


class Located(Exception):pass
class StillMissing(Exception):pass
class TargetDetail(Exception):pass


def reuse_shortcut(app,open_detail,event,stage,**kw):
    """Map callers still get a map. Detail callers may keep a matching shortcut drawer."""
    shortcut=getattr(app,'_enter_event_map_from_terminal_last_battle',None)
    if not kw.get('ensure_map',True) or not callable(shortcut) or not family(event,stage):
        return open_detail(event,stage,**kw)
    def enter(ev,items):
        matched=app._terminal_last_battle_event_stage(items,ev)
        if (ev.get('name')!=event.get('name') or not matched or matched[0]!=stage):
            return shortcut(ev,items)
        read=app.ocr
        def current(path):
            rows=read(path)
            if (path and Path(path).name.startswith('event_last_battle_'+stage+'_') and
                    app._maa_task_queue_running() is False):
                from event_layout_profiles_v1 import inspect_frame
                if inspect_frame(path,rows,ev,stage)['profile']:
                    raise TargetDetail(path,rows,' '.join(str(t) for t,_,_ in rows))
            return rows
        with patch.object(app,'ocr',current):return shortcut(ev,items)
    try:
        with patch.object(app,'_enter_event_map_from_terminal_last_battle',enter):
            return open_detail(event,stage,**kw)
    except TargetDetail as found:
        app.log(f'[活动导航] 快捷卡已打开{stage}目标详情，直接沿用')
        return found.args


def reread_task_entry(app,event,path,rows):
    """Use a near miss to locate the crop only. Both reads must be exact."""
    if not path or not Path(path).name.startswith('event_task_lobby') or not rows:
        return rows
    words=[norm(t) for t,x,y in rows]
    targets={norm(t):t for t in event.get('task_keywords',[]) if 4<=len(norm(t))<=9}
    if not targets or any(k in word for k in targets for word in words):
        return rows
    labels={norm(label) for row in (event.get('section_keywords') or {}).values()
            for label in row if label}
    if (norm(event.get('name','')) not in words or not labels.intersection(words)
            or any(k in word for word in words for k in ('确认','取消','开始行动','突袭模式',
                    '购买数量','获得物资','活动已开放','前往上一次作战'))):
        return rows
    near=[(i,key) for i,word in enumerate(words) for key in targets
          if len(word)==len(key) and sum(a!=b for a,b in zip(word,key))==1]
    rec=getattr(getattr(app,'_ocr_engine',None),'text_recognizer',None)
    if len(near)!=1 or not callable(rec):return rows
    i,key=near[0]
    _,x,y=rows[i]
    from poll_frames_v1 import image_of
    import cv2
    try:
        img=image_of(path)
        if img is None or img.shape[:2]!=(1080,1920):return rows
        crops=[]
        for dx,dy in ((18*len(key),25),(19*len(key),28)):
            l,t=int(x)-dx,int(y)-dy
            if l<0 or t<0 or x+dx>1920 or y+dy>1080:return rows
            crops.append(cv2.resize(img[t:t+2*dy,l:l+2*dx],None,fx=2,fy=2))
        reads,_=rec(crops)
        if len(reads)!=2 or not all(norm(s)==key and float(q)>=.90 for s,q in reads):
            return rows
    except (OSError,ValueError,TypeError,RuntimeError,cv2.error):
        return rows
    fixed=list(rows)
    fixed[i]=(targets[key],x,y)
    app.log(f'[活动任务] 本期大厅同图双裁剪确认 {targets[key]}')
    return fixed


def remaining_progress(app,event):
    """Return pending (stage, mode) in execution order; None means no usable ledger."""
    if not isinstance(event,dict) or not event.get('name') or not event.get('start'):return None
    data=app._load_event_progress()
    state=(data.get('events') or {}).get(event['name']) or {}
    if event.get('kind')=='rerun':
        replay=state.get('task_replay') or {}
        if replay.get('event_start')!=event['start'] or not event.get('replay_stages'):return None
        rows=replay.get('stages') or {}
        targets=[(s,'normal') for s in event['replay_stages']]+[(s,'challenge') for s in event.get('required_challenge_replays',[])]
        def done(s,m):
            row=rows.get(s if m=='normal' else s+':challenge')
            from fight_outcome_v1 import replay_complete
            return replay_complete(row)
        return [(s,m) for s,m in targets if not done(s,m)]
    if not event.get('stages') or event.get('zero_sanity') or not state.get('stages'):return None
    # Use the same actual stages (including tutorials), modes and evidence rules
    # as the first-clear worker. A prior occurrence with the same name is not proof.
    def done(k,m):
        row=(((state['stages'].get(k) or {}).get('modes') or {}).get(m) or {})
        try:
            if not (datetime.fromisoformat(event['start'])<=datetime.fromisoformat(row['updated_at'])
                    <=datetime.fromisoformat(event['end'])):return False
        except (KeyError,ValueError,TypeError):return False
        return app._event_mode_has_trusted_clear_evidence(event['name'],k,m)
    # The legacy proof reader opens the entire file per mode. Reuse this read for
    # this decision only; release it before any game operation or progress write.
    with patch.object(app,'_load_event_progress',lambda:data):
        return [(s['display'],m) for s in app._event_execution_stages(event)
                for m in app._event_stage_modes(event,s) if not done(s['display'],m)]


@contextmanager
def terminal_handoff(app,event):
    """Use the current event shortcut only at the legacy weekly -> event reset."""
    reset=getattr(app,'reload_maa_after_config_switch',None)
    home=getattr(app,'goto_main_menu',None)
    shortcut=getattr(app,'_enter_event_map_from_terminal_last_battle',None)
    if not all(callable(f) for f in (reset,home,shortcut)):
        yield
        return
    armed=False
    def reset_once(reason,*a,**kw):
        nonlocal armed
        result=reset(reason,*a,**kw)
        armed=(result is True and reason=='剿灭阶段结束，释放控制并恢复到活动导航起点')
        return result
    def enter(*args,**kw):
        nonlocal armed
        ready,armed=armed,False
        if not ready or args or kw or app._maa_task_queue_running() is not False:
            return home(*args,**kw)
        path=app.shot('event_direct_terminal')
        rows=app.ocr(path) if path and standard_frame(path) else []
        text=' '.join(str(t) for t,x,y in rows)
        if (not any(t in text.upper() for t in ('ATTENTION','TO-DO LIST','MAIN THEME','物资筹备','剿灭'))
                or any(t in text for t in ('开始行动','开始突袭','取消','确认','获得物资','网络异常','正在连接'))):
            return home()
        match=app._terminal_last_battle_event_stage(rows,event)
        if not match or app._maa_task_queue_running() is not False:return home()
        result=shortcut(event,rows)
        if result is not True:return home() if result is None else False
        app._RUN_SUMMARY.setdefault('event',{})['terminal_handoff']=dict(
            stage=match[0],source=str(path),map_verified=True)
        app.log('[活动直连] 已从本期终端卡进入地图，省去回首页再进入终端')
        return True
    with patch.object(app,'reload_maa_after_config_switch',reset_once),patch.object(app,'goto_main_menu',enter):
        yield


@contextmanager
def boundary(app):
    old=getattr(app,'_locate_event_stage',None)
    if not callable(old):yield;return
    def locate(stage,*args,**kw):
        event=kw.get('event') or (args[0] if args else None)
        if not event and callable(getattr(app,'get_active_event',None)):event=app.get_active_event()
        codes=family(event,stage)
        if not codes:return old(stage,*args,**kw)
        recent=[];last=[];selecting=False
        read=app.ocr;select=getattr(app,'_select_event_stage_section',None)
        def ocr(path):
            rows=read(path)
            tag=Path(path).name
            if selecting:
                if any(tag.startswith(f'event_section_{p}{stage}_') for p in ('','map_','verify_')):
                    if not tag.startswith('event_section_verify_'):
                        section_key=app._event_stage_section_key(stage) if hasattr(app,'_event_stage_section_key') else None
                        labels=(event.get('section_keywords') or {}).get(section_key,[])
                        if labels:rows=adapt_label(app,rows,event,labels,page='section')
                    last[:]=[(path,rows)]
                else:last.clear()
                return rows
            if not tag.startswith(f'event_stage_{stage}_'):return rows
            if not page_matches(rows,event,codes) or not standard_frame(path):recent.clear();return rows
            fixed=refine(app,path,rows,stage,codes)
            siblings=nodes(fixed,codes)
            if (set(siblings)==codes-{stage} and
                    sum(norm(t).rstrip('-')==stage.rsplit('-',1)[0] and 100<x<1905 and 180<y<930 for t,x,y in fixed)==1):
                if recent and any(abs(a-b)>8 for k in siblings for a,b in zip(siblings[k],recent[-1][1][k])):
                    recent.clear()
                if not recent or recent[-1][0]!=str(path):recent.append((str(path),siblings))
                if len(recent)>=3:raise StillMissing(path,fixed)
            else:recent.clear()
            return fixed
        def section(*a,**k):
            nonlocal selecting
            selecting=True;last.clear()
            try:
                with ExitStack() as flow:
                    visible=getattr(app,'_visible_event_stages',None)
                    if callable(visible):
                        # The legacy first read omits event=, which otherwise
                        # lets a neighbouring activity vouch for this section.
                        def in_catalog(rows,event_arg=None,**kwargs):
                            return visible(rows,kwargs.get('event') or event_arg or event)
                        flow.enter_context(patch.object(app,'_visible_event_stages',in_catalog))
                    for name in ('tap','swipe','back'):
                        fn=getattr(app,name,None)
                        if callable(fn):
                            def input_(*args,_fn=fn,**kw):
                                last.clear();return _fn(*args,**kw)
                            flow.enter_context(patch.object(app,name,input_))
                    try:ok=select(*a,**k)
                    except AmbiguousNavigation:return False
            finally:selecting=False
            if ok is True and last:
                path,rows=last[-1]
                if page_matches(rows,event,codes) and standard_frame(path):
                    fixed=refine(app,path,rows,stage,codes)
                    pt=nodes(fixed,codes).get(stage) or upper_node(fixed,stage)
                    if pt and app._event_stage_marker_reliable(pt) and app._maa_task_queue_running() is False:
                        raise Located(path,fixed,pt)
            return ok
        try:
            with ExitStack() as stack:
                stack.enter_context(patch.object(app,'ocr',ocr))
                if callable(select):stack.enter_context(patch.object(app,'_select_event_stage_section',section))
                return old(stage,*args,**kw)
        except Located as e:return e.args
        except StillMissing as e:
            path,rows=e.args
            app._RUN_SUMMARY.setdefault('event',{})['unresolved_map_card']=dict(stage=stage,
                evidence=str(path),reason='same_board_three_roi_reads_unverified')
            app.log(f'[活动地图] {stage} 三次复读同一完整分区仍不唯一，不再原地滑动','WARN')
            return path,rows,None
    with ExitStack() as stack:
        goto=getattr(app,'goto_event_map',None)
        if callable(goto):
            def enter(event=None):
                ev=event or app.get_active_event()
                if not ev or ev.get('_discovery_status')!='ready_for_visual_navigation':
                    return goto(event)
                read=app.ocr
                def navigation(path,*a,**kw):
                    rows=read(path,*a,**kw)
                    tag=Path(path).name if path else ''
                    if tag.startswith('event_entry_'):
                        return adapt_label(app,rows,ev,[ev['name']],page='terminal')
                    if tag.startswith('event_lobby_'):
                        return adapt_label(app,rows,ev,ev.get('combat_keywords',[]),page='chapter')
                    return rows
                with patch.object(app,'ocr',navigation):
                    try:return goto(ev)
                    except AmbiguousNavigation:return False
            stack.enter_context(patch.object(app,'goto_event_map',enter))
        claim=getattr(app,'claim_event_task_rewards',None)
        if callable(claim):
            def rewards(event):
                read=app.ocr
                def reviewed(path,*args,**kwargs):
                    rows=read(path,*args,**kwargs)
                    rows=reread_task_entry(app,event,path,rows)
                    if path and Path(path).name.startswith('event_task_lobby'):
                        return adapt_label(app,rows,event,event.get('task_keywords',[]),page='tasks')
                    return rows
                with patch.object(app,'ocr',reviewed):
                    try:return claim(event)
                    except AmbiguousNavigation:return False
            stack.enter_context(patch.object(app,'claim_event_task_rewards',rewards))
        position=getattr(app,'_event_stage_position',None)
        if callable(position):
            def map_position(items,display_name):
                high=upper_node(items or [],display_name)
                if high and any(family(ev,display_name) and section_marker(items,ev)
                                for ev in getattr(app,'ACTIVE_EVENTS',[])):
                    return high
                return position(items,display_name)
            stack.enter_context(patch.object(app,'_event_stage_position',map_position))
        trusted=getattr(app,'_event_mode_has_trusted_clear_evidence',None)
        if callable(trusted):
            def same_season(name,stage,mode):
                if not trusted(name,stage,mode):return False
                period=next((e for e in getattr(app,'ACTIVE_EVENTS',[]) if e.get('phase_plan') and e.get('name')==name),None)
                if not period:return True
                try:
                    row=app._load_event_progress()['events'][name]['stages'][stage]['modes'][mode]
                    return datetime.fromisoformat(period['start'])<=datetime.fromisoformat(row['updated_at'])<=datetime.fromisoformat(period['end'])
                except (KeyError,TypeError,ValueError):return False
            stack.enter_context(patch.object(app,'_event_mode_has_trusted_clear_evidence',same_season))
        detect=getattr(app,'detect_terminal_limited_event',None)
        if callable(detect):
            def detected():
                from event_sections_v1 import bind_notice
                read=getattr(app,'ocr',None)
                frames=[]
                def capture(path,*a,**kw):
                    rows=read(path,*a,**kw)
                    if path and Path(path).name.startswith('terminal_limited_event'):
                        frames[:]=[rows]
                    return rows
                if callable(read):
                    with patch.object(app,'ocr',capture):result=detect()
                else:result=detect()
                if frames:
                    result=prefer_current_event(app,result,frames[0])
                current=[e for e in app.ACTIVE_EVENTS if e.get('phase_plan')]
                return bind_notice(result,current)
            stack.enter_context(patch.object(app,'detect_terminal_limited_event',detected))
        first_clear=getattr(app,'mode_event_first_clear',None)
        if callable(first_clear):
            def checked_clears(event=None):
                ev=event or app.get_active_event()
                result=first_clear(ev)
                if (result is True and (ev or {}).get('phase_plan')
                        and not ev['phase_plan'].get('unresolved_notice')
                        and remaining_progress(app,ev)==[]):
                    row=app._RUN_SUMMARY.setdefault('event',{})
                    if not row.get('progress_navigation'):
                        row['progress_navigation']=dict(status='verified_current_completion',
                            event=ev['name'],event_start=ev['start'])
                return result
            stack.enter_context(patch.object(app,'mode_event_first_clear',checked_clears))
        steps=getattr(app,'_run_full_event_steps',None)
        if callable(steps):
            def planned(ev):
                if (ev or {}).get('pending_sections') and ev.get('phase_plan'):
                    from event_sections_v1 import renew_if_due
                    renew_if_due(app,ev)
                plan=(ev or {}).get('phase_plan')
                if plan:
                    due=remaining_progress(app,ev)
                    app._RUN_SUMMARY['event_section_plan']=dict(plan, pending_modes=due,
                        discovery=ev.get('_discovery_status'), reason=ev.get('_discovery_reason'))
                    app.log(f"[活动分期] {ev['name']} {[(s['name'],s['status']) for s in plan['sections']]}，待核模式 {due}")
                    if due!=[] and ev.get('_discovery_status')=='ready_for_visual_navigation':
                        with terminal_handoff(app,ev):
                            return steps(ev)
                return steps(ev)
            stack.enter_context(patch.object(app,'_run_full_event_steps',planned))
        open_detail=getattr(app,'_open_event_stage_detail',None)
        if callable(open_detail):
            stack.enter_context(patch.object(app,'_open_event_stage_detail',
                lambda ev,stage,**kw:reuse_shortcut(app,open_detail,ev,stage,**kw)))
        nav=getattr(app,'verify_event_navigation_ready',None)
        if callable(nav):
            def preflight(event=None):
                ev=event or app.get_active_event()
                pending=remaining_progress(app,ev)
                if pending is None:return nav(ev)
                if pending:
                    stage,mode=pending[0]
                    order=app._event_execution_stages
                    stages=order(ev)
                    if not stages or stages[0]['display']==stage or not any(s['display']==stage for s in stages):return nav(ev)
                    app._RUN_SUMMARY.setdefault('event',{})['navigation_target']=dict(stage=stage,mode=mode)
                    # Point the original preflight at the first real pending node.
                    # Leave the catalog, chapter navigation and business order intact.
                    def probe_order(e):
                        return sorted(stages,key=lambda s:s['display']!=stage) if e is ev else order(e)
                    with patch.object(app,'_event_execution_stages',probe_order):return nav(ev)
                if (ev.get('phase_plan') or {}).get('unresolved_notice'):
                    app._RUN_SUMMARY.setdefault('event',{})['progress_navigation']=dict(
                        status='known_stages_verified_new_section_pending',detail=ev['phase_plan']['review'])
                    return True
                app._RUN_SUMMARY.setdefault('event',{})['progress_navigation']=dict(
                    status='skipped_verified_completion',event=ev['name'],event_start=ev['start'])
                app.log('[活动进度] 本期已配置关卡和模式均有完成记录，不再进地图查重')
                return True
            stack.enter_context(patch.object(app,'verify_event_navigation_ready',preflight))
        stack.enter_context(patch.object(app,'_locate_event_stage',locate))
        verify=getattr(app,'_event_stage_detail_confirmed',None)
        if callable(verify):
            from event_layout_profiles_v1 import detail_rows,CODE,ORDINARY,labels
            def detail(text,stage,items=None):
                if items is None:return verify(text,stage)
                rows=detail_rows(items)
                if rows!=list(items):
                    codes=[s for s in labels(rows,ORDINARY.panel.header) if CODE.fullmatch(s)]
                    if codes!=[norm(stage)]:return False
                    text=' '.join(str(t) for t,_,_ in rows)
                return verify(text,stage,rows)
            stack.enter_context(patch.object(app,'_event_stage_detail_confirmed',detail))
        yield
