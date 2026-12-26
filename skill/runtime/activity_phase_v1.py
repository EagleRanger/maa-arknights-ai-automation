"""Current-season tasks and account-specific evidence shared by standard daily routes."""
from datetime import datetime
from pathlib import Path
import hashlib
import json
import re

from account_progress_v1 import AccountProgress, account, uid_from_items
from ark_host.cooperation_v1 import atomic_json
from scan_retry_v1 import norm


def attach_objectives(event, data):
    """Join the first-run mission table to the *dated* stage IDs, not map order."""
    plan=event['phase_plan']
    if 'missions' not in data:
        return
    indexed={s['id']:s for s in data['stages']}
    open_by_id={}
    for s in event['stages']:
        for layer,field in [('normal','internal'),('challenge','challenge_internal')]:
            if s.get(field) and layer in s.get('modes',[]):
                open_by_id[s[field]]=(s['display'],layer)
    if data.get('medal_group'):
        plan['medal_group']=data['medal_group']
    keys=set()
    unsupported=[]
    for m in data['missions']:
        args=m.get('param')
        if isinstance(args,list) and len(args)==3 and all(isinstance(v,str) for v in args):
            flag,sid,goal=args
            if flag=='0' and m.get('template')=='CompleteAnyStage' and goal in ('2','3') and sid in indexed:
                row=indexed[sid]
                if sid not in open_by_id:
                    if any([row['code'],layer] in sec['targets'] for sec in plan['sections']
                           if sec['status']!='open'
                           for layer in ['challenge' if row.get('difficulty')=='FOUR_STAR' else 'normal']):
                        continue
                else:
                    stage,mode=open_by_id[sid]
                    key=(stage,'stars' if goal=='3' and mode=='normal' else mode)
                    if key not in keys:
                        keys.add(key)
                        continue
            if (flag=='0' and m.get('template')=='CompleteStageAct' and goal.isdecimal()
                    and int(goal)>0 and set(sid.split('^'))<=indexed.keys()
                    and all(s['internal'] in sid.split('^') for s in event['stages']
                            if re.fullmatch(re.escape(event['stage_prefix'])+r'-\d+',s['display']))
                    and (goal,'count') not in keys):
                keys.add((goal,'count'))
                continue
        unsupported.append(str(m.get('id') or '?'))
    plan['objectives']=[list(k) for k in sorted(keys)]
    plan['mission_count']=len(keys)
    if unsupported:plan['unsupported_missions']=unsupported


def future(event):
    return [s for s in (event.get('phase_plan') or {}).get('sections',[]) if s.get('status')=='pending']


def pending_target(event,key):
    stage,mode=key
    return any([stage,'normal' if mode=='stars' else mode] in s.get('targets',[]) for s in future(event))


def due(event):
    from event_sections_v1 import timestamp_due,CN
    now=datetime.now(CN)
    return any(timestamp_due(s,now) for s in (event.get('pending_sections') or future(event)))


def revision(event,keys):
    p=event.get('phase_plan') or {}
    # MAA library builds, list order and localization are not gameplay changes.
    payload=dict(name=event.get('name'),kind=event.get('kind'),start=event.get('start'),end=event.get('end'),
        family=p.get('family'),season=p.get('season'),medals=p.get('medal_group'),objectives=sorted(keys),
        stages=sorted((s['display'],s.get('internal'),s.get('challenge_internal'),sorted(s.get('modes',[])))
                      for s in event.get('stages',[])),
        windows=sorted((s.get('opens_at',''),s.get('ends',''),s.get('status',''),sorted(s.get('targets',[])))
                       for s in p.get('sections',[])))
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()

def account_proof(app):
    summary=app._RUN_SUMMARY
    if not getattr(app,'PKG',None) or not getattr(app,'BASE',None):return
    login=summary.get('login_resource_retry') or {}
    frames=list(summary.get('development_home_evidence') or [])
    frames.extend(r.get('evidence') for r in summary.get('home_state_corrections',[])
                  if r.get('corrected')=='main_menu')
    if login.get('status')=='home_verified_after_retry':frames.append(login.get('last_screenshot'))
    def sources():
        yield from list(dict.fromkeys(filter(None,frames)))[-3:][::-1]
        # The initial daily handoff normally already holds a home frame.
        # Missing evidence permits one local read, never extra navigation.
        if app._maa_task_queue_running() is False:
            frame=app.shot('activity_phase_identity')
            if frame:yield str(frame)
    for f in sources():
        path=Path(app.BASE)/f
        if not path.is_file():continue
        rows=app.ocr(str(path))
        from press_committee_native_fallback_v1 import normalize_home_account
        uid=uid_from_items(normalize_home_account(rows))
        if not uid:
            from navigation_text_v1 import crop_read
            crop=crop_read(app,str(path),(12,610,320,675),scale=3)
            uid=uid_from_items(crop)
            if not uid:
                pairs=[str(t) for s,x,y in crop if norm(s) in ('ID:','UID:') for t,u,v in crop
                       if 0<u-x<145 and abs(v-y)<14 and re.fullmatch(r'[0-9]{6,12}',str(t))]
                if len(pairs)==1:uid=pairs[0]
        if uid:
            if f not in frames:
                from operator_home_labels_v1 import is_home
                if not is_home(normalize_home_account(rows)):continue
            return account(app.PKG,uid),path


def binding(app,event,keys):
    plan=event.get('phase_plan') or {}
    if (not keys or not event.get('start') or not event.get('end') or not plan.get('family')
        or plan.get('unresolved_notice') or plan.get('unsupported_missions') or due(event)):
        return
    try:
        proof=account_proof(app)
        if not proof:return
        identity,home=proof
        store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',identity)
        return store,home,dict(theme=event['name'],capability='event_tasks_medals',
            revision=revision(event,keys))
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        return

def read_complete(bound,keys):
    if not bound:return
    store,_,params=bound
    try:
        result=store.decision(**params)
        if result['action']!='skip_permanent_complete':return
        fact=result['fact']
        path=store.folder/fact['evidence'][0]['path']
        receipt=json.loads(path.read_bytes())
        if (receipt['account']==store.identity and receipt['key']==params
                and receipt['tasks']==len(keys)==fact['total']
                and receipt['claimed'] is True and receipt['set_complete'] is True
                and receipt['medals']['owned']==receipt['medals']['total']>0):
            return receipt
    except (OSError,KeyError,ValueError,TypeError,IndexError):
        return


def save_complete(bound,keys,check,run_id):
    """Only positive after-claim evidence. A pending, unread or partial set cannot be sealed."""
    if not bound:return
    store,home,params=bound
    medals=check.get('medals') or {}
    if (check.get('unread')!=[] or check.get('missing')!=[] or not keys
            or check.get('tasks_seen')!=len(keys) or check.get('claimed') is not True
            or not medals.get('total') or medals.get('owned')!=medals['total']
            or not check.get('board_frames') or not check.get('set_frame')):
        return
    from tempfile import TemporaryDirectory
    receipt=dict(key=params,account=store.identity,tasks=len(keys),medals=medals,
                 claimed=True,set_complete=True,run_id=run_id,objectives=sorted(keys),
                 board_frames=check['board_frames'])
    with TemporaryDirectory() as tmp:
        source=Path(tmp)/'checked.json'
        atomic_json(source,receipt)
        store.remember_complete(**params,progress=len(keys),total=len(keys),
            run_id=run_id,terminal_verified=True,identity_evidence=[home],
            evidence=[source,check['set_frame'],check['board_frames'][-1]])
    return receipt
