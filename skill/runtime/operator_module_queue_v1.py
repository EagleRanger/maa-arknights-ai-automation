"""One private account queue, separate from mastery. No implicit mission fights."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import re
import uuid
from unittest.mock import patch

from account_progress_v1 import AccountProgress
from ark_host.cooperation_v1 import atomic_json
from scan_retry_v1 import norm,recover

REV='operator-detail-v1'
ROLES=dict(WARRIOR='Warrior',PIONEER='Pioneer',MEDIC='Medic',TANK='Tank',SNIPER='Sniper',
           CASTER='Caster',SUPPORT='Support',SPECIAL='Special')


def key(g):return g['name']+':'+norm(g['branch']).replace('-','')


def plan(root):
    path=Path(root)/'runtime_state/operator_development_plan.json'
    if not path.exists():return None,[]
    data=json.loads(path.read_text('utf-8-sig'))
    if data.get('module_queue_enabled') is not True:return None,[]
    goals=[];seen=set()
    for row in data.get('module_order',[]):
        g=dict(row);g.setdefault('target_level',1)
        if (not str(g.get('name','')).strip() or not re.fullmatch(r'[A-Z0-9]{2,6}-[A-ZΔ]',g.get('branch',''))
                or type(g['target_level']) is not int or not 1<=g['target_level']<=3 or key(g) in seen):
            raise ValueError('模组清单的干员、分支、重复项或目标等级有误')
        seen.add(key(g));goals.append(g)
    return data['account'],goals


def known(store,g):
    row=store.decision(theme='OperatorProfile',capability=key(g),revision=REV).get('fact') or {}
    old=row.get('progress') if row.get('total')==3 else None
    if g.get('charId') and g.get('module_title') and old!=3:
        from operator_account_progress_v1 import known_module
        observed=known_module(store,g['charId'],g['branch'],g['module_title'])
        if observed is not None:return max(observed,old or 0)
    return old


def overview(root):
    identity,goals=plan(root)
    if not goals:return []
    store=AccountProgress(Path(root)/'runtime_state/accounts',identity)
    result=[]
    for g in goals:
        level=known(store,g)
        result.append(dict(name=g['name'],branch=g['branch'],target=g['target_level'],verified=level,
                           state='已达标' if level is not None and level>=g['target_level']
                           else '待核本人页' if level is None else '待开模组' if level==0 else '待升级'))
    return result


def region(rows,box):
    l,t,r,b=box
    return [(str(s),x,y) for s,x,y in rows if l<x<r and t<y<b]


def point(rows,texts,box):
    options={norm(s) for s in texts if s}
    hits={(x,y) for s,x,y in region(rows,box) if norm(s) in options}
    return next(iter(hits)) if len(hits)==1 else None


def manage_point(rows):
    hits={(x,y) for s,x,y in region(rows,(1700,795,1910,930))
          if norm(s) in {'管理','管理+','管理十'}}
    if not hits:return None
    # Full-frame and enlarged OCR may give the same control two nearby centers.
    # Merge only one compact control, never two separated buttons.
    xs,ys=zip(*hits)
    if max(xs)-min(xs)>48 or max(ys)-min(ys)>24:return None
    return (round(sum(xs)/len(xs)),round(sum(ys)/len(ys)))


def title_norm(value):
    return norm(value).translate(str.maketrans({'“':'"','”':'"','‘':'"','’':'"','「':'"','」':'"','『':'"','』':'"','強':'强'}))


def branch_code(value):
    token=norm(value).replace('-','')
    # The equipped LOR-Δ profile has been read as LOR∆ by V6 OCR, while the
    # management card reads LORΔ. Canonicalize only that code-shaped suffix.
    # The catalogue uses D where the client draws Δ. Normalize the *suffix*
    # only; a letter inside a profession/branch prefix is not interchangeable.
    suffix={'D':'Δ','∆':'Δ','Δ':'Δ','Χ':'X','Γ':'Y','Α':'A','Β':'B'}
    return (token[:-1]+suffix[token[-1]] if token and token[-1] in suffix and
            re.fullmatch(r'[A-Z0-9]{2,6}',token[:-1]) else token)


def named_branch_anchor(rows,g):
    """Join a split title only on the named code's own narrow card title row."""
    target=title_norm(g.get('module_title') or '')
    if not target:return None
    wanted=branch_code(g['branch'])
    codes={(x,y) for s,x,y in region(rows,(1200,38,1760,1020)) if branch_code(s)==wanted}
    if not codes and g.get('audit_special') is True:
        # On the read-only catalogue page V6 read the actual ISWα badge as
        # ISWαL. Bind the trimmed glyph only beside a real mode-limited banner
        # and still require the exact branch title below. Never infer by prefix.
        codes={(x,y) for s,x,y in region(rows,(1200,38,1760,1020)) if str(s).strip()[-1:] in ('I','L','1')
               and branch_code(str(s).strip()[:-1])==wanted and
               any('适配限定模式' in norm(t) and x<xx<1900 and abs(yy-y)<32 for t,xx,yy in rows)}
    if not codes:return None
    xs,ys=zip(*codes)
    if max(xs)-min(xs)>50 or max(ys)-min(ys)>25:return None
    code=(round(sum(xs)/len(xs)),round(sum(ys)/len(ys)))
    texts=[]
    for s,x,y in region(rows,(max(1200,code[0]-10),code[1]-110,1910,code[1]-25)):
        if not any(title_norm(old)==title_norm(s) and abs(x-xx)<25 and abs(y-yy)<15 for old,xx,yy in texts):
            texts.append((s,x,y))
    direct=[(x,y) for s,x,y in texts if title_norm(s)==target]
    if direct:
        xx,yy=zip(*direct)
        if max(xx)-min(xx)>50 or max(yy)-min(yy)>20:return None
        return dict(code=code,title=(round(sum(xx)/len(xx)),round(sum(yy)/len(yy))),
                    title_fragments=[g['module_title']])
    lines=[]
    for text in sorted(texts,key=lambda row:(row[2],row[1])):
        same=next((line for line in lines if abs(sum(v[2] for v in line)/len(line)-text[2])<=12),None)
        if same is None:lines.append([text])
        else:same.append(text)
    hits=[]
    for line in lines:
        ordered=sorted(line,key=lambda row:row[1])
        if any(b[1]-a[1]>230 for a,b in zip(ordered,ordered[1:])):continue
        if title_norm(''.join(s for s,_,_ in ordered))==target:
            hits.append(ordered)
    if len(hits)!=1:return None
    selected=hits[0]
    return dict(code=code,title=(round(sum(v[1] for v in selected)/len(selected)),
                                round(sum(v[2] for v in selected)/len(selected))),
                title_fragments=[s for s,_,_ in selected])


def branch_card_state(rows,anchor):
    """All controls/levels belong to this code's card, not a screen half."""
    x,y=anchor['code']
    controls=(max(1200,x-100),y+35,min(1520,x+170),min(1077,y+110))
    level_box=(1200,y+20,1910,min(1077,y+125))
    levels={int(m[1]) for s,_,_ in region(rows,level_box) if (m:=re.fullmatch(r'STAGE([123])',norm(s)))}
    max_points=[(xx,yy) for s,xx,yy in region(rows,controls) if norm(s)=='MAX']
    if max_points:levels.add(3)
    unlock=point(rows,['解锁'],controls)
    conflict=len(levels)>1 or bool(unlock and levels)
    level=next(iter(levels)) if len(levels)==1 and not conflict else None
    return dict(level=level,unlock=unlock,level_conflict=conflict,
                level_indicator='MAX' if max_points else ('STAGE '+str(level) if level else None),
                indicator_points=max_points,
                locked=any(norm(s) in {'未解锁','尚未解锁','解锁条件未满足'}
                           for s,_,_ in region(rows,level_box)),
                card_bounds=(1200,max(150,y-110),1910,min(965,y+125)))


def visual_management_grade(frame,anchor):
    """An unlocked 1/2 card has two chevrons AND its own faint grade numeral.

    Compact shapes measured on the independently verified HAM-X 1→2→3
    transaction. A locked card can show a large 1, so the glyph alone is
    never evidence of opening. MAX (3) is handled by branch_card_state.
    """
    import numpy as np
    from PIL import Image
    x,y=anchor['code']
    if not (1200<x<1490 and 178<y<979):return None
    def mask(hexstr,n):return np.unpackbits(np.frombuffer(bytes.fromhex(hexstr),dtype='uint8'))[:n]
    try:
        with Image.open(frame['screenshot']) as source:
            if source.size!=(1920,1080):return None
            im=source.convert('L')
        arrow=np.asarray(im.crop((x-30,y+45,x+31,y+94)).resize((15,12)))
        ref=mask('000007001f80e38381843001f80e383818401000000000',180)
        if np.count_nonzero((arrow>150).flatten()!=ref)>16:return None
        img=np.asarray(im.crop((x+205,y-170,x+347,y-86)).resize((16,10)))
        val=(img>np.percentile(img,20)+9).flatten()
        scores=sorted((int(np.count_nonzero(val!=mask(k,160))),g) for g,k in [
            (1,'c03ec07ec1fe03fe07fe07fe039e011e001e001e'),(2,'c0ffc3ffc7ff07ff0fc70f830103000300030007'),
            (3,'c07fc1ffc1ff03ff03e001c0000000000003001f')])
        return scores[0][1] if scores[0][1] in (1,2) and scores[0][0]<=12 and scores[1][0]-scores[0][0]>=12 else None
    except (OSError,ValueError,TypeError,KeyError):return None


def other_unlocked_cards(rows,g):
    """Same-owner management page observations only; no ownership/level zero
    inference from an absent badge. Only explicit per-card MAX/STAGE is reported.
    """
    target=branch_code(g['branch']);prefix=target[:-1]
    codes={branch_code(s) for s,_,_ in region(rows,(1200,230,1760,905))
           if re.fullmatch(re.escape(prefix)+r'[A-ZΔ]',branch_code(s))}
    result=[]
    for code in sorted(codes-{target}):
        points={(x,y) for s,x,y in region(rows,(1200,230,1760,905)) if branch_code(s)==code}
        if not points:continue
        xx,yy=zip(*points)
        if max(xx)-min(xx)>50 or max(yy)-min(yy)>25:continue
        x,y=round(sum(xx)/len(xx)),round(sum(yy)/len(yy))
        words=sorted(region(rows,(max(1200,x-10),y-85,1910,y-40)),key=lambda row:row[1])
        if not words or max(v[2] for v in words)-min(v[2] for v in words)>12:continue
        if any(b[1]-a[1]>230 for a,b in zip(words,words[1:])):continue
        title=''.join(s for s,_,_ in words)
        goal=dict(g,branch=code[:-1]+'-'+code[-1],module_title=title)
        anchor=named_branch_anchor(rows,goal)
        if not anchor:continue
        state=branch_card_state(rows,anchor)
        if state['level'] is None:continue
        result.append(dict(operator=g['name'],branch=goal['branch'],module_title=title,
                           verified_level=state['level'],level_indicator=state['level_indicator'],
                           card_code_anchor=anchor['code'],card_bounds=state['card_bounds']))
    return result


def module_navigation_page(rows):
    """Pure page identity for the caller's Back-only return path. No input."""
    upper=region(rows,(1150,150,1910,450));lower=region(rows,(1200,605,1910,930))
    original=any(norm(s)=='ORIGINAL' for s,_,_ in upper)
    code=any(re.fullmatch(r'[A-Z0-9]{2,6}[A-ZΔ]',branch_code(s)) for s,_,_ in lower)
    metadata=any(norm(s) in {'基础数值变化','分支特性更新','天赋迭代','解锁'} for s,_,_ in lower)
    if original and code and metadata:return 'module_management'
    # A scrolled page may contain two advanced cards and no ORIGINAL card.
    codes=[(branch_code(s),x,y) for s,x,y in region(rows,(1200,230,1760,905))
           if re.fullmatch(r'[A-Z0-9]{2,6}[XYADΔ]',branch_code(s)) and norm(s) not in {'MAX','STAGE'}]
    if (metadata and len({s for s,_,_ in codes})>=2 and
            any(250<abs(a[2]-b[2])<600 for a in codes for b in codes if a[0]!=b[0])):
        return 'module_management'
    prompt=any(re.fullmatch(r'(?:是否解锁.+|确认将.+升至[23]级)[?？]?',norm(s))
               for s,_,_ in region(rows,(1150,805,1880,945)))
    stage=any('STAGE' in norm(s) for s,_,_ in region(rows,(1600,100,1910,700)))
    costs=[s for s,_,_ in region(rows,(60,979,1100,1062)) if re.fullmatch(r'\d+/\d+',norm(s))]
    if prompt and stage and len(costs) in (3,4):return 'module_quote'
    return None


def profile(rows,g,alias):
    # Identity is an existence test, not a click target. Some profiles print
    # the same Latin name in both alias/title positions (e.g. Mon3tr).
    names={norm(value) for value in (g['name'],alias) if value}
    if not any(norm(s) in names for s,_,_ in region(rows,(0,670,650,865))):return None
    if not any('RANK' in norm(t) for t,_,_ in region(rows,(1670,490,1900,610))):return None
    levels={int(m[1]) for t,_,_ in region(rows,(1700,765,1890,850))
            if (m:=re.fullmatch(r'STAGE([123])',norm(t)))}
    code=branch_code(g['branch'])
    branch=any(branch_code(t)==code for t,_,_ in region(rows,(1570,820,1760,905)))
    return dict(level=next(iter(levels)) if branch and len(levels)==1 else None,
                manage=manage_point(rows))


def module_prompt(rows,g,target,*,trial_only=False):
    """Read one exact named footer even when OCR split it. Not a payment permission."""
    title=title_norm(g.get('module_title') or '')
    if not title or target not in (1,2,3):return False
    lines=[]
    for t,x,y in sorted(region(rows,(1130,805,1905,945)),key=lambda r:(r[2],r[1])):
        if not lines or y-lines[-1][0]>13:lines.append((y,[]))
        lines[-1][1].append((x,t))
    fragments=[title_norm(t) for _,line in lines for x,t in sorted(line,key=lambda r:r[0])]
    def normalize_header(t):return t.replace('解鎖','解锁').replace('確認將','确认将').replace('級','级')
    fragments=list(map(normalize_header,fragments));whole=''.join(fragments).rstrip('?？')
    prefix='是否解锁' if target==1 else '确认将'
    suffix='' if target==1 else f'升至{target}级'
    expected_full=prefix+title+suffix
    # Enlarged OCR may return an entire line in addition to the raw fragments.
    # Two conflicting complete prompts are not a match.
    full={t.rstrip('?？') for t in fragments if t.startswith(('是否解锁','确认将')) and t.endswith(('?','？'))}
    if full and full!={expected_full}:return False
    if full=={expected_full}:return True
    if whole==expected_full:return True
    # Artwork is irrelevant for Go, not for any payment. For that harmless
    # action only, the complete name inside quotation marks is independently
    # checked together with both objective slots and actual game conditions.
    if trial_only and target==1 and whole.startswith(prefix):
        quoted=re.fullmatch(r'[^"]?"([^"]+)"',whole[len(prefix):])
        expected=title[1:-1] if title.startswith('"') and title.endswith('"') else title
        return bool(quoted and quoted[1]==expected)
    return False


def quote(rows,g,target):
    if not module_prompt(rows,g,target):return None
    costs=region(rows,(60,979,1100,1062))
    ratios=[(x,int(m[1]),int(m[2])) for t,x,_ in costs if (m:=re.fullmatch(r'(\d+)/(\d+)',norm(t)))]
    prices=[int(t) for t,x,_ in costs if x>690 and re.fullmatch(r'[0-9]+',t)]
    if len(ratios)!=(3 if target==1 else 4) or len(prices)!=1 or prices[0]<=0:return None
    if any(need<=0 or have<need for _,have,need in ratios):return 'materials_short'
    if target==1:
        for box in [(240,175,1040,460),(240,450,1040,800)]:
            if not any('任务已完成' in norm(t) for t,_,_ in region(rows,box)):return 'missions_pending'
    return 'ready'


def evaluate(app,frame,judge,box):
    rows=frame['items'];value=judge(rows)
    if value is not None and value is not False:return value
    return judge(recover(app,frame['screenshot'],rows,roi=box))


def read_profile(app,frame,g,alias):
    current=evaluate(app,frame,lambda rows:profile(rows,g,alias),(0,460,1920,1000))
    if (current and current.get('manage') is None and
            not (current.get('level') is not None and current['level']>=g.get('target_level',1))):
        # A recognized person is only a partial read when the required control
        # is missing. Retry the same frame's module block, not the whole game.
        expanded=recover(app,frame['screenshot'],frame['items'],roi=(1690,790,1910,940))
        retry=profile(expanded,g,alias)
        if retry:return retry
    return current


def inspect_named(app,goal,output=None,*,expected_account=None):
    from module_target_flow_v1 import inspect_named as inspect
    return inspect(app,goal,output,expected_account=expected_account)


def develop_named(app,goal,output=None,*,expected_account=None,include_missions=False,mission_job=None):
    from module_target_flow_v1 import develop_named as develop
    return develop(app,goal,output,expected_account=expected_account,
                   include_missions=include_missions,mission_job=mission_job)


def service(app,only=None,*,expected_account=None,include_missions=False,mission_job=None):
    # Explicit single-person requests never read or inherit the account-wide plan.
    if only is not None:
        goal=dict(only)
        missions=goal.pop('include_missions',include_missions)
        job=goal.pop('mission_job',mission_job)
        return develop_named(app,goal,expected_account=expected_account,
            include_missions=missions,mission_job=job)
    root=Path(app.BASE);expected,goals=plan(root)
    if not goals:return dict(status='not_configured')
    if expected and not only:
        planned=AccountProgress(root/'runtime_state/accounts',expected)
        if all((known(planned,g) or 0)>=g['target_level'] for g in goals):
            return dict(status='goals_complete',account=expected,scope='configured_plan',game_actions=0)
    if app._maa_task_queue_running() is not False or not app.goto_main_menu():return dict(status='environment_unverified')
    from operator_home_labels_v1 import observe_account
    actual,homes=observe_account(app)
    if not actual or (expected and actual!=expected):return dict(status='account_unverified')
    expected=actual
    store=AccountProgress(root/'runtime_state/accounts',expected)
    path=store.folder/'module_queue.json'
    state=json.loads(path.read_text('utf-8')) if path.exists() else {}
    today=(datetime.now(timezone(timedelta(hours=8)))-timedelta(hours=4)).date().isoformat()
    due=[g for g in goals if (known(store,g) or 0)<g['target_level']]
    goal=next((g for g in due if only or state.get(key(g),{}).get('checked_day')!=today),None)
    if not goal:return dict(status='checked_today' if due else 'goals_complete')
    slot=state.setdefault(key(goal),{})
    out=root/'outputs/operator_training/module_queue'/uuid.uuid4().hex
    out.mkdir(parents=True);store.folder.mkdir(parents=True,exist_ok=True)
    result=dict(operator=goal['name'],branch=goal['branch'],target=goal['target_level'],output=str(out))
    def persist():atomic_json(path,state)
    def finish(status,**facts):
        result.update(status=status,**facts)
        slot.update(checked_day=today,last_status=status,receipt=str(out/'result.json'))
        persist();return result
    from operator_optional_inspection_v1 import frame
    from operator_readonly_locator_v1 import run
    from PIL import Image
    def shot(tag):
        f=frame(app,out,tag)
        with Image.open(f['screenshot']) as im:
            if im.size!=(1920,1080):raise ValueError('模组画面尺寸未确认')
        return f
    def tap(p):
        if app._maa_task_queue_running() is not False:raise ValueError('队列非空，保留现场')
        app.tap(*p);app.wait(1.2)
    try:
        chars=json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8'))['chars']
        matches=[v for v in chars.values() if v.get('name')==goal['name'] and v.get('profession') in ROLES]
        if len(matches)!=1:return finish('operator_identity_unverified')
        ch=matches[0];role=ROLES[ch['profession']]
        def locate(tag):
            loc=run(app,goal['name'],role,out/tag)
            if loc.get('status')!='operator_page_located':return None,None
            f=shot(tag+'_profile')
            return f,read_profile(app,f,goal,ch.get('name_en'))
        def remember(level,f):
            prior=known(store,goal)
            if prior is not None and level<prior:raise ValueError('本人页等级与已验证记录矛盾')
            store.remember_verified(theme='OperatorProfile',capability=key(goal),revision=REV,
                progress=level,total=3,terminal_verified=level==3,run_id=str(out),
                evidence=[f['screenshot']],identity_evidence=homes)
        f,current=locate('before')
        if not current:return finish('profile_unverified')
        level=current['level']
        if level is not None:
            remember(level,f)
            if level>=slot.get('pending',{}).get('level',99):slot.pop('pending',None);persist()
            if level>=goal['target_level']:return finish('already_at_target',verified_level=level)
        if slot.get('pending'):return finish('prior_submission_needs_readback')
        if not current['manage']:return finish('manage_button_unverified')
        tap(current['manage']);card=shot('branch')
        result['other_unlocked_branches']=[dict(row,evidence=card['screenshot']) for row in other_unlocked_cards(card['items'],goal)]
        def identify(rows):
            found=named_branch_anchor(rows,goal)
            return found['code'] if found else None
        anchor=evaluate(app,card,identify,(1150,190,1910,940))
        if not anchor:return finish('named_branch_needs_review',frame=card['screenshot'])
        selected=branch_card_state(card['items'],dict(code=anchor))
        if selected['level_conflict']:return finish('branch_state_conflict')
        if selected['level'] is not None:
            if level is not None and level!=selected['level']:return finish('branch_state_conflict')
            level=selected['level'];remember(level,card)
            if level>=goal['target_level']:return finish('already_at_target',verified_level=level)
        locked=selected['unlock']
        if not locked and level is None:return finish('branch_level_unverified')
        if locked and (level is not None or (known(store,goal) or 0)>0):return finish('branch_state_conflict')
        target=1 if locked else level+1
        if target>goal['target_level']:return finish('not_requested')
        tap(locked or (anchor[0],anchor[1]+65))
        dialog=shot('requirements')
        gate=evaluate(app,dialog,lambda rows:quote(rows,goal,target),(50,160,1900,1065))
        if gate!='ready':
            return finish(gate or 'quote_or_requirements_unverified',frame=dialog['screenshot'],
                mission_text=[s for s,_,_ in region(dialog['items'],(235,170,1050,795))])
        identity,current_goals=plan(root)
        if not only and (identity!=actual or not any(key(g)==key(goal) and g['target_level']>=target and
                g.get('module_title')==goal.get('module_title') for g in current_goals)):
            return finish('goal_changed_no_spend')
        # Persist before submitting. A crash or dropped input cannot cause a second spend.
        slot['pending']=dict(level=target,frame=dialog['screenshot']);persist()
        tap((1699,987))
        if not app.goto_main_menu():return finish('submitted_needs_readback')
        after,observed=locate('after')
        if not observed or observed['level']!=target:return finish('submitted_needs_readback')
        remember(target,after);slot.pop('pending',None)
        return finish('level_verified',verified_level=target,evidence=after['screenshot'])
    except (ValueError,OSError,RuntimeError) as exc:
        return finish('needs_review',detail=str(exc))
    finally:
        result['home_verified']=app._maa_task_queue_running() is False and app.goto_main_menu() is True
        atomic_json(out/'result.json',result)


def one_module(session,inputs,context,previous,operation):
    from ark_modules.core import Result
    if operation=='module.one':
        goal=dict(inputs)
        missions=goal.pop('include_missions',False);job=goal.pop('mission_job',None)
        r=develop_named(session.app,goal,include_missions=missions,mission_job=job)
    else:r=service(session.app)
    status=r['status']
    if status in ('not_configured','checked_today','goals_complete'):return Result('skipped',status,data=r)
    target=inputs.get('target_level',1) if operation=='module.one' else r.get('target',1)
    ok=(status in ('level_verified','already_at_target') and r.get('home_verified') is True
        and type(r.get('verified_level')) is int and r['verified_level']>=target)
    return Result('succeeded' if ok else 'partial','模组：'+status,
                  (str(Path(r['output'])/'result.json'),) if 'output' in r else (),r)


@contextmanager
def daily(app):
    fn=getattr(app,'_run_full_final_daily_step',None)
    if not callable(fn):yield;return
    seen=False
    def tail(*a,**kw):
        nonlocal seen
        ok=fn(*a,**kw)
        if ok is True and not seen:
            seen=True
            try:
                row=app._RUN_SUMMARY['operator_modules']=service(app)
                if row.get('home_verified') is False:
                    app.log('[模组] 未确认回到首页，保留现场。请当前 AI 核对本轮截图。','WARN')
                    return False
            except Exception as exc:app._RUN_SUMMARY['operator_modules']=dict(status='needs_review',detail=str(exc))
        return ok
    with patch.object(app,'_run_full_final_daily_step',tail):yield


if __name__=='__main__':
    print(json.dumps(overview(Path(__file__).resolve().parent),ensure_ascii=False,indent=2))
