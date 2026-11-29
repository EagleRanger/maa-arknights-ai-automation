"""Named module inspection and bounded development; never consumes another queue.

An unequipped module is not a locked module. Only the selected named branch's
level or its exact unlock requirement dialog can establish progress.
"""
import json
import hashlib
from pathlib import Path
import re
import shutil
import uuid
import os
import time
from copy import deepcopy
from functools import wraps

from account_progress_v1 import AccountProgress, account
from ark_host.cooperation_v1 import atomic_json
from scan_retry_v1 import norm


def _operator_scoped(function):
    """Keep initial navigation AND the function's finally inside one shared
    return domain. Existing caller/outer business scopes stay single-layer.
    """
    @wraps(function)
    def scoped(app,*args,**kwargs):
        home=getattr(app,'goto_main_menu',None)
        if not callable(home) or getattr(home,'_operator_domain_home',False) is True:
            return function(app,*args,**kwargs)
        from operator_training_return_v1 import operator_scope
        with operator_scope(app):
            return function(app,*args,**kwargs)
    return scoped


_READY_ATTR='_named_module_ready_handoff_v1'
SOURCE_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
_READY_TTL=120
_LEVEL_ATTR='_named_module_verified_inspections_v1'


def _ready_owner(app):
    handle=getattr(app,'_RUN_MUTEX_HANDLE',None)
    handle=getattr(handle,'value',handle)
    if not handle:return None
    client=getattr(app,'PKG',None);device=getattr(app,'DEVICE',None)
    if not isinstance(client,str) or not client or not isinstance(device,str) or not device:return None
    summary=getattr(app,'_RUN_SUMMARY',None)
    run=getattr(app,'_RUN_ID',None) or (summary.get('run_id') if isinstance(summary,dict) else None)
    return (os.getpid(),id(app),str(handle),client,device,str(run))


def _ready_goal(goal):
    return (goal['name'],norm(goal['branch']),goal.get('module_title'),goal.get('target_level',1))


def _attest_verified_inspection(app,goal,readback,frame,kind):
    """Attach a same-owner, memory-backed witness to a genuinely parsed level.
    File fingerprints are persisted for audit; they alone are not a credential.
    """
    owner=_ready_owner(app)
    if owner is None or not readback.get('account') or not readback.get('identity_evidence'):return False
    level=readback.get('verified_level')
    if type(level) is not int or not 1<=level<=3:return False
    try:
        files=[]
        for role,path in [('level',frame['screenshot']),*[("identity",p) for p in readback['identity_evidence']]]:
            path=Path(path).resolve();stat=path.stat()
            if not 1<stat.st_size<=16*1024*1024:return False
            files.append(dict(kind=role,path=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                              mtime_ns=stat.st_mtime_ns,size=stat.st_size))
        proof=dict(nonce=uuid.uuid4().hex,owner=list(owner),account=deepcopy(readback['account']),
                   operator=goal['name'],branch=goal['branch'],module_title=goal.get('module_title'),
                   verified_level=level,captured_at_ns=time.time_ns(),created=time.monotonic(),
                   evidence_kind=kind,files=files)
        witnesses=getattr(app,_LEVEL_ATTR,None)
        if not isinstance(witnesses,dict):witnesses={}
        witnesses={k:v for k,v in witnesses.items() if 0<=time.monotonic()-v['proof']['created']<=_READY_TTL}
        if len(witnesses)>=8:witnesses.pop(next(iter(witnesses)))
        witnesses[proof['nonce']]=dict(proof=deepcopy(proof),applied=False)
        setattr(app,_LEVEL_ATTR,witnesses)
        readback['verified_inspection']=proof
        readback['verified_level_evidence']=frame['screenshot']
        return True
    except (OSError,ValueError,KeyError,TypeError):return False


def settle_from_verified_inspection(app,goal,readback,expected_account):
    """No game I/O: record a fresh actual level and settle only its reached
    pending row. Stale/disk-only evidence cannot authorize a reconciliation.
    """
    from operator_module_queue_v1 import key,known,REV
    result=dict(status='verified_inspection_unverified',pending_changed=False,game_actions=0)
    try:
        goal=validate_goal(goal);identity=account(expected_account.get('client'),expected_account.get('uid'))
        proof=readback.get('verified_inspection') or {}
        witnesses=getattr(app,_LEVEL_ATTR,{})
        entry=witnesses.get(proof.get('nonce')) if isinstance(witnesses,dict) else None
        owner=_ready_owner(app)
        if (not entry or proof!=entry['proof'] or tuple(proof.get('owner',[]))!=owner
                or owner is None or owner[3]!=identity['client'] or app._maa_task_queue_running() is not False
                or not 0<=time.monotonic()-proof['created']<=_READY_TTL):return result
        if (proof.get('account')!=identity or readback.get('account')!=identity
                or proof.get('operator')!=goal['name'] or readback.get('operator')!=goal['name']
                or proof.get('branch')!=goal['branch'] or readback.get('branch')!=goal['branch']
                or proof.get('module_title')!=goal.get('module_title')
                or proof.get('verified_level')!=readback.get('verified_level')):return result
        level=proof['verified_level']
        if type(level) is not int or not 1<=level<=3:return result
        for fp in proof['files']:
            source=Path(fp['path']);stat=source.stat()
            if (stat.st_size!=fp['size'] or stat.st_mtime_ns!=fp['mtime_ns']
                    or hashlib.sha256(source.read_bytes()).hexdigest()!=fp['sha256']):
                return dict(result,status='verified_inspection_evidence_changed')
        if entry.get('applied'):return dict(result,status='already_reconciled',verified_level=level)
        store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',identity)
        path=store.folder/'module_queue.json'
        state=json.loads(path.read_text('utf-8')) if path.is_file() else {}
        if not isinstance(state,dict):return dict(result,status='queue_state_unverified')
        slot=state.get(key(goal)) or {}
        if not isinstance(slot,dict):return dict(result,status='queue_state_unverified')
        pending=slot.get('pending')
        prior=known(store,goal)
        if prior is not None and level<prior:return dict(result,status='verified_inspection_progress_conflict')
        level_files=[fp for fp in proof['files'] if fp['kind']=='level']
        identity_files=[fp['path'] for fp in proof['files'] if fp['kind']=='identity']
        if len(level_files)!=1 or not identity_files:return result
        can_settle=False;reason=None
        if pending:
            if not isinstance(pending,dict) or type(pending.get('level')) is not int:
                reason='pending_state_unverified'
            elif not 1<=pending['level']<=level:reason='pending_target_not_reached'
            else:
                submitted=pending.get('submitted_at_ns')
                if type(submitted) is not int:
                    submitted=max(Path(pending['frame']).stat().st_mtime_ns,path.stat().st_mtime_ns)
                if (proof['captured_at_ns']<=submitted or level_files[0]['mtime_ns']<=submitted):
                    reason='readback_not_after_pending'
                else:can_settle=True
        fact=store.remember_verified(theme='OperatorProfile',capability=key(goal),revision=REV,
            progress=level,total=3,terminal_verified=level==3,run_id=str(readback.get('output') or owner[-1]),
            evidence=[level_files[0]['path']],identity_evidence=identity_files)
        result.update(status='verified_level_recorded',verified_level=level,fact=fact)
        if can_settle:
            slot.pop('pending')
            slot['last_settlement']=dict(reason='fresh_same_account_branch_level_readback',
                pending=deepcopy(pending),verified_level=level,evidence=level_files[0],
                captured_at_ns=proof['captured_at_ns'])
            slot['last_status']='level_verified';state[key(goal)]=slot;atomic_json(path,state)
            result.update(status='pending_settled_from_verified_inspection',pending_changed=True)
        elif pending:result.update(status='verified_level_recorded_pending_preserved',reason=reason)
        entry['applied']=True;entry['result']=deepcopy(result)
        return result
    except (ValueError,OSError,KeyError,TypeError,AttributeError) as exc:
        return dict(result,detail=str(exc))


def _clear_ready_handoff(app):
    packet=getattr(app,_READY_ATTR,None)
    if packet is None:return
    setattr(app,_READY_ATTR,None)
    if not isinstance(packet,dict):return
    for name,original,guard in packet.get('hooks',[]):
        if getattr(app,name,None) is guard:setattr(app,name,original)


def _capture_ready_handoff(app,goal,observed):
    """Memory-only, same-owner capability. Any intervening program input drops
    it; disk receipts alone can never reconstruct this short-lived credential.
    """
    _clear_ready_handoff(app)
    owner=_ready_owner(app)
    if (owner is None or observed.get('status') not in ('ready','materials_short','missions_pending','missions_and_materials_short') or not observed.get('account')
            or observed['account'].get('client')!=owner[3] or not observed.get('identity_evidence')
            or not callable(getattr(app,'tap',None))
            or app._maa_task_queue_running() is not False):return False
    try:
        source=Path(observed['evidence'])
        source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
    except (OSError,KeyError,TypeError):return False
    packet=dict(owner=owner,goal=_ready_goal(goal),created=time.monotonic(),
                observed=deepcopy(observed),source_hash=source_hash,hooks=[])
    setattr(app,_READY_ATTR,packet)
    for name in ('tap','back','swipe','run_maa_copilot','_enter_formation'):
        original=getattr(app,name,None)
        if not callable(original):continue
        @wraps(original)
        def invalidate(*args,_original=original,**kwargs):
            _clear_ready_handoff(app)
            return _original(*args,**kwargs)
        packet['hooks'].append((name,original,invalidate))
        setattr(app,name,invalidate)
    return True


def _consume_ready_handoff(app,goal,out,expected_account):
    packet=getattr(app,_READY_ATTR,None)
    if not isinstance(packet,dict):return None
    valid=(packet.get('owner')==_ready_owner(app) and packet.get('goal')==_ready_goal(goal)
           and 0<=time.monotonic()-packet.get('created',0)<=_READY_TTL
           and app._maa_task_queue_running() is False
           and all(getattr(app,name,None) is guard for name,_,guard in packet.get('hooks',[])))
    original=packet.get('observed') or {}
    if expected_account is not None and original.get('account')!=expected_account:valid=False
    try:
        valid=valid and hashlib.sha256(Path(original['evidence']).read_bytes()).hexdigest()==packet['source_hash']
    except (OSError,KeyError,TypeError):valid=False
    _clear_ready_handoff(app)  # one use, including rejected or unreadable handoffs
    if not valid:return None
    from operator_module_queue_v1 import evaluate
    try:
        frame=_shot(app,out,'ready_handoff_recheck')
        if frame['screenshot']==original['evidence']:return None
        target=original['next_level']
        gate=evaluate(app,frame,lambda rows:_requirements(rows,goal,target),(50,160,1900,1065))
    except (ValueError,OSError,RuntimeError,KeyError,TypeError):return None
    if not gate:return None
    signature=lambda row:(row.get('next_level'),(row.get('prerequisite') or {}).get('need'),
                          tuple(x['need'] for x in row.get('materials',[])),
                          (row.get('currency') or {}).get('need'))
    if signature(gate)!=signature(original):return None
    if gate.get('missions_complete') is False and original.get('state') not in ('missions_pending','missions_and_materials_short'):
        return None
    gate=_label_requirement_items(app,goal,target,gate)
    return dict(original,status=gate['state'],state=gate['state'],**{k:v for k,v in gate.items() if k!='state'},
                evidence=frame['screenshot'],requirements_frame=frame,output=str(out),
                ready_handoff_used=True,ready_handoff_available=False,
                identity_source='same_owner_short_lived_inspection')


def _next_grade_named_footer(rows,goal):
    """Return-only identity on a 2→3 offer. A toast is not an upgrade proof."""
    from operator_module_queue_v1 import title_norm
    def clean(text):return ''.join(c for c in title_norm(text) if c.isalnum())
    words=''.join(str(t) for t,x,y in sorted(rows,key=lambda v:v[1]) if 1100<x<1910 and 805<y<938)
    title=clean(goal.get('module_title') or '')
    return bool(title) and clean(words)=='确认将'+title+'升至3级'


def authorization_result(frame,goal,alias,*,catalogue_owner=None):
    """Recognize only the tested stage-one authorization story and its central
    graphical check. The lower-right material payment position is never used.
    """
    from operator_module_queue_v1 import region,title_norm
    rows=frame.get('items') or []
    if not any(norm(t)=='CUSTOMIZEMODULEAUTHORIZED' for t,_,_ in region(rows,(1400,170,1910,255))):return None
    if not any(title_norm(t)==title_norm(goal.get('module_title') or '') for t,_,_ in region(rows,(1280,240,1910,335))):return None
    if not any(norm(t).replace('-','')==norm(goal['branch']).replace('-','') for t,_,_ in region(rows,(1080,245,1300,345))):return None
    if not any(norm(t)=='基础信息' for t,_,_ in region(rows,(1090,325,1510,420))):return None
    names={norm(t) for t in (goal['name'],alias) if t}
    if (not any(norm(t) in names for t,_,_ in region(rows,(150,735,950,880)))
            and catalogue_owner!=goal['name']):return None
    import cv2
    import numpy as np
    try:
        image=cv2.imdecode(np.fromfile(frame['screenshot'],dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
        if image is None or image.shape!=(1080,1920):return None
        l,t,r,b=870,895,1050,1045
        mask=(image[t:b,l:r]<45).astype('uint8')*255
        contours,_=cv2.findContours(mask,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        points=[]
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour);area=cv2.contourArea(contour);perimeter=cv2.arcLength(contour,True)
            if not (60<=w<=115 and 60<=h<=115 and .8<=w/h<=1.2 and perimeter>0
                    and 4*3.141592653589793*area/(perimeter*perimeter)>.75):continue
            (cx,cy),radius=cv2.minEnclosingCircle(contour);cx+=l;cy+=t
            if not (905<cx<1005 and 930<cy<1015 and 32<radius<58):continue
            checks=[]
            for x1,x2,y1,y2 in ((-.55,-.35,-.15,.1),(-.25,-.03,.2,.4),(.3,.55,-.5,-.2)):
                patch=image[int(cy+y1*radius):int(cy+y2*radius),int(cx+x1*radius):int(cx+x2*radius)]
                checks.append(bool(patch.size and float((patch>65).mean())>.2))
            if all(checks):points.append((round(cx),round(cy)))
        return dict(point=points[0],kind='stage_one_authorized_central_check') if len(points)==1 else None
    except (ValueError,OSError,KeyError,TypeError,cv2.error):return None


@_operator_scoped
def settle_pending_result(app,goal,output=None,*,expected_account,inspection=None):
    """Acknowledge only this paid stage-one result, then verify actual STAGE.
    Old pending rows need the same owner's original inspection as an explicit
    source; new rows carry their owner/identity evidence. Never submit payment.
    """
    from operator_module_queue_v1 import key,read_profile,ROLES,REV,known
    goal=validate_goal(goal);out=_out(app,output)
    result=dict(status='pending_result_not_applicable',output=str(out),acknowledged=False,
                payment_submitted=False,pending_preserved=True)
    def done(status,**facts):
        result.update(status=status,**facts);atomic_json(out/'result.json',result);return result
    try:
        identity=account(expected_account.get('client'),expected_account.get('uid'))
        owner=_ready_owner(app)
        if owner is None or owner[3]!=identity['client'] or app._maa_task_queue_running() is not False:return done('pending_result_not_applicable')
        store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',identity)
        path=store.folder/'module_queue.json'
        state=json.loads(path.read_text('utf-8')) if path.is_file() else {}
        pending=(state.get(key(goal)) or {}).get('pending')
        if not pending:return done('pending_result_not_applicable')
        expected_grade=pending.get('level')
        if type(expected_grade) is not int or not 1<=expected_grade<=goal['target_level']:
            return done('pending_result_variant_unverified')
        if pending.get('owner') and tuple(pending['owner'])!=owner:return done('pending_result_owner_changed')
        source=inspection or dict(account=pending.get('account'),operator=pending.get('operator'),
            branch=pending.get('branch'),identity_evidence=pending.get('identity_evidence'),evidence=pending.get('frame'))
        if (source.get('account')!=identity or source.get('operator')!=goal['name']
                or source.get('branch')!=goal['branch'] or not source.get('identity_evidence')):
            return done('pending_result_identity_source_required')
        if (not pending.get('frame') or not source.get('evidence') or
                hashlib.sha256(Path(pending['frame']).read_bytes()).digest()!=hashlib.sha256(Path(source['evidence']).read_bytes()).digest()):
            return done('pending_result_source_unverified')
        chars=json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
        matches=[v for v in chars.values() if v.get('name')==goal['name'] and v.get('profession') in ROLES]
        if len(matches)!=1:return done('pending_result_identity_source_required')
        alias=matches[0].get('name_en')
        def live():return _ready_owner(app)==owner and app._maa_task_queue_running() is False
        frame=_shot(app,out,'pending_result')
        observed=read_profile(app,frame,goal,alias)
        if expected_grade>1 and (not observed or observed.get('level') is None or observed['level']<expected_grade):
            from operator_training_return_v1 import return_page
            from operator_module_queue_v1 import named_branch_anchor
            if (expected_grade==2 and live() and _next_grade_named_footer(frame['items'],goal)
                    and any('模组已升级' in norm(t) for t,x,y in frame['items'] if x>1400 and y<315)):
                app.wait(1.8)
                frame=_shot(app,out,'next_grade_after_toast')
            if (expected_grade==2 and live() and return_page(frame['items'])=='module_requirements'
                    and _next_grade_named_footer(frame['items'],goal)):
                # A successful stage 2 can immediately display stage 3's price.
                # Leave it; the higher price/brief toast is never a grade proof.
                _tap(app,app.POS_BACK)
                frame=_shot(app,out,'after_next_grade_quote');observed=read_profile(app,frame,goal,alias)
            if not observed or observed.get('level') is None or observed['level']<expected_grade:
                if (not live() or return_page(frame['items'])!='module_management' or not named_branch_anchor(frame['items'],goal)):
                    return done('pending_result_page_unverified',frame=frame['screenshot'])
                _tap(app,app.POS_BACK)  # back to this person's profile, never confirm another upgrade
                frame=_shot(app,out,'after_upgrade_management');observed=read_profile(app,frame,goal,alias)
        elif not observed or observed.get('level') is None or observed['level']<1:
            authorized=authorization_result(frame,goal,alias)
            tentative=None if authorized else authorization_result(frame,goal,alias,catalogue_owner=goal['name'])
            if tentative:
                # Printed English on the artwork may be stylised or absent.
                # Only after binding the actual payment to this account, person
                # and same-owner transaction, corroborate the exact title AND
                # branch against one public catalogue entry. This permits only
                # dismissing the central check, and never asserts the grade.
                from module_inventory_v1 import load_game_table
                try:
                    equip,revision=load_game_table(app,'uniequip_table.json')
                    keys=[r.get('charId') for r in equip['equipDict'].values()
                          if r.get('uniEquipName')==goal.get('module_title') and
                          norm(str(r.get('typeName1'))+'-'+str(r.get('typeName2')))==norm(goal['branch'])]
                    if revision.get('commit') and len(keys)==1 and chars.get(keys[0],{}).get('name')==goal['name']:
                        authorized=tentative
                except (OSError,ValueError,AttributeError,KeyError,TypeError,RuntimeError):
                    pass
            if not authorized:return done('pending_result_page_unverified',frame=frame['screenshot'])
            if not live():return done('pending_result_owner_changed')
            _tap(app,authorized['point'])
            result.update(acknowledged=True,ack_point=authorized['point'],authorization_frame=frame['screenshot'])
            for attempt in range(2):
                frame=_shot(app,out,'after_authorization_'+str(attempt))
                observed=read_profile(app,frame,goal,alias)
                if observed and observed.get('level') is not None and observed['level']>=1:break
                from operator_training_return_v1 import return_page
                if attempt==0 and return_page(frame['items'])=='module_management' and live():
                    _tap(app,app.POS_BACK)
                else:return done('submitted_needs_readback',frame=frame['screenshot'])
        if not observed or observed.get('level') is None or observed['level']<expected_grade or not live():
            return done('submitted_needs_readback')
        level=observed['level'];prior=known(store,goal)
        if prior is not None and level<prior:return done('pending_result_progress_conflict')
        latest=json.loads(path.read_text('utf-8'))
        if (latest.get(key(goal)) or {}).get('pending')!=pending:return done('pending_result_state_changed')
        readback=dict(status='already_at_target',operator=goal['name'],branch=goal['branch'],account=identity,
                      verified_level=level,identity_evidence=source['identity_evidence'],output=str(out))
        if not _attest_verified_inspection(app,goal,readback,frame,'authorized_result_profile_stage'):
            return done('submitted_needs_readback')
        reconciliation=settle_from_verified_inspection(app,goal,readback,identity)
        if not reconciliation.get('pending_changed'):
            return done('submitted_needs_readback',reconciliation=reconciliation)
        return done('level_verified',verified_level=level,evidence=frame['screenshot'],
                    pending_preserved=False,account=identity,reconciliation=reconciliation)
    except (ValueError,OSError,KeyError,TypeError,RuntimeError,AttributeError) as exc:
        return done('submitted_needs_readback',detail=str(exc))


def validate_goal(goal):
    if not isinstance(goal, dict):
        raise ValueError('one named module goal required')
    g = dict(goal)
    g.setdefault('target_level', 1)
    if (not isinstance(g.get('name'), str) or not g['name'].strip()
            or not re.fullmatch(r'[A-Z0-9]{2,6}-[A-ZΔ]', str(g.get('branch', '')))
            or type(g['target_level']) is not int or not 1 <= g['target_level'] <= 3):
        raise ValueError('named module and target level 1..3 required')
    if g.get('module_title') is not None and (not isinstance(g['module_title'], str)
                                              or not g['module_title'].strip()):
        raise ValueError('module_title must be nonempty when supplied')
    return g


def _out(app, output):
    out = Path(output) if output is not None else Path(app.BASE) / 'outputs/operator_training/module_named' / uuid.uuid4().hex
    if (out / 'result.json').exists():
        raise ValueError('existing module evidence preserved; choose a fresh output')
    out.mkdir(parents=True, exist_ok=True)
    return out


def _tap(app, point):
    if app._maa_task_queue_running() is not False:
        raise ValueError('queue owns device; preserve scene')
    app.tap(*point)
    app.wait(1.2)


def _shot(app, out, tag):
    from operator_optional_inspection_v1 import frame
    from PIL import Image
    f = frame(app, out, tag)
    with Image.open(f['screenshot']) as im:
        if im.size != (1920, 1080):
            raise ValueError('module layout size unverified')
    return f


def _branch(rows, goal):
    from operator_module_queue_v1 import named_branch_anchor,branch_card_state,other_unlocked_cards
    found=named_branch_anchor(rows,goal)
    if not found:
        return None
    return dict(anchor=found['code'],**branch_card_state(rows,found),
                other_unlocked_branches=other_unlocked_cards(rows,goal))


def _requirements(rows, goal, target):
    from operator_module_queue_v1 import quote, region
    gate = quote(rows, goal, target)
    if gate is None:
        return None
    costs = [(x, int(m[1]), int(m[2])) for s, x, _ in region(rows, (60, 979, 1100, 1062))
             if (m := re.fullmatch(r'(\d+)/(\d+)', norm(s)))]
    tasks = None if target > 1 else all(
        any('任务已完成' in norm(s) for s, _, _ in region(rows, box))
        for box in ((240, 175, 1040, 460), (240, 450, 1040, 800)))
    costs.sort()
    if (not costs or any(need<=0 for _,_,need in costs)
            or len({x for x,_,_ in costs})!=len(costs)
            or not costs[0][0]<240 or any(x<=240 for x,_,_ in costs[1:])):
        return None
    def amount(have, need, **labels):
        return dict(have=have, need=need, missing=max(0, need-have), sufficient=have>=need, **labels)
    _, have, need = costs[0]
    prerequisite_row = amount(have, need, kind='operator_level' if target==1 else 'trust',
                              label='干员等级' if target==1 else '信赖')
    materials = [amount(have, need, slot=i, label='材料槽'+str(i), item_id=None, item_name=None,
                        position_x=x) for i, (x, have, need) in enumerate(costs[1:], 1)]
    shortage = any(row['missing'] > 0 for row in materials)
    # The first ratio is operator level (unlock) or trust (upgrade), not stock.
    prerequisite = prerequisite_row['missing'] > 0
    state = ('locked' if prerequisite else 'missions_and_materials_short'
             if tasks is False and shortage else 'missions_pending' if tasks is False
             else 'materials_short' if shortage else 'ready')
    prices = [int(s) for s,x,_ in region(rows,(60,979,1100,1062))
              if x>690 and re.fullmatch(r'[0-9]+',s)]
    result = dict(state=state, missions_complete=tasks, materials_sufficient=not shortage,
                  prerequisite_satisfied=not prerequisite, next_level=target,
                  prerequisite=prerequisite_row, materials=materials,
                  currency=dict(label='费用', item_id=None, item_name=None,
                                have=None, need=prices[0], missing=None, sufficient=None))
    return _requirement_summary(result)


def _requirement_summary(result):
    result['material_shortages'] = [row for row in result['materials'] if row['missing'] > 0]
    result['requirements_summary'] = [
        row['label']+' '+str(row['have'])+'/'+str(row['need'])+
        ('（缺'+str(row['missing'])+'）' if row['missing'] else '（已满足）')
        for row in [result['prerequisite'], *result['materials']]]
    currency = result['currency']
    result['requirements_summary'].append(currency['label']+'需'+str(currency['need'])+'（当前数量未核）')
    return result


def _label_requirement_items(app, goal, target, result):
    """Optional local evidence enrichment, never fetch tables or infer icons.

    A name is attached only when the exact branch's itemCost has one matching
    item for the quoted amount and an existing item table/index names that ID.
    Duplicate required quantities deliberately remain unnamed material slots.
    """
    root = Path(app.BASE)
    package = getattr(app, 'PKG', None)
    folders = [root/'recipient_resources/gamedata'/str(package)]
    head = root/'runtime_state/public_game_data/cn-head.json'
    files = []
    try:
        if head.is_file():
            commit = json.loads(head.read_text('utf-8-sig')).get('sha')
            if re.fullmatch(r'[a-f0-9]{40}', str(commit)):
                files.append(root/'runtime_state/public_game_data'/(commit+'-uniequip_table.json'))
        files = [*(folder/'uniequip_table.json' for folder in folders), *files]
        equip = next((json.loads(path.read_text('utf-8-sig')) for path in files if path.is_file()), None)
        if not equip:
            return result
        chars = json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
        ids = [cid for cid, row in chars.items() if row.get('name') == goal['name']]
        matched = [row for row in equip['equipDict'].values() if row.get('charId') in ids
                   and len(ids)==1 and norm(str(row.get('typeName1'))+'-'+str(row.get('typeName2')))==norm(goal['branch'])
                   and row.get('uniEquipName')==goal.get('module_title')]
        if len(matched)!=1:
            return result
        required = (matched[0].get('itemCost') or {}).get(str(target)) or []
        index_files = [*(folder/'item_table.json' for folder in folders),
                       Path(app.MAA_ROOT)/'resource/item_index.json']
        names = {}
        for path in index_files:
            if not path.is_file():
                continue
            obj = json.loads(path.read_text('utf-8-sig'))
            items = obj.get('items', obj)
            for item_id, row in items.items():
                if isinstance(row,dict) and isinstance(row.get('name'),str) and row['name'].strip():
                    names.setdefault(item_id,set()).add(row['name'])
        costs = [v for v in required if v.get('type') not in {'GOLD','GOLD_SHD','LMD'}]
        # All quoted material counts must agree with the named target data.
        if sorted(row['need'] for row in result['materials']) != sorted(v.get('count') for v in costs):
            return result
        for row in result['materials']:
            matches = [v for v in costs if v.get('count')==row['need']]
            if len(matches)==1:
                item_id = matches[0]['id']
                row['item_id'] = item_id
                if len(names.get(item_id,set()))==1:
                    row['item_name'] = next(iter(names[item_id]))
                    row['label'] = row['item_name']
        coins = [v for v in required if v.get('type') in {'GOLD','GOLD_SHD','LMD'}
                 and v.get('count')==result['currency']['need']]
        if len(coins)==1:
            item_id=coins[0]['id'];result['currency']['item_id']=item_id
            if len(names.get(item_id,set()))==1:
                result['currency']['item_name']=next(iter(names[item_id]))
                result['currency']['label']=result['currency']['item_name']
        return _requirement_summary(result)
    except (ValueError,OSError,KeyError,TypeError,AttributeError):
        return result  # Optional labels never replace or invalidate observed numbers.


def _related_branch_reads(page, goals, alias, *, management=False, audit_unlock=False):
    """Extract only exact per-branch evidence from the same verified person.

    A missing row, ORIGINAL, or a bare unlock button is not a level. A bare
    unlock button still needs the exact branch quote for readiness/materials.
    """
    from operator_module_queue_v1 import profile,named_branch_anchor,branch_card_state,visual_management_grade
    result={}
    for g in goals:
        rows=page['items']
        unopened=False
        if management:
            anchor=named_branch_anchor(rows,g)
            if not anchor:continue
            card=branch_card_state(rows,anchor)
            if card['level_conflict'] or (card['level'] is not None and card['locked']):
                result[g['branch']]=dict(status='branch_state_conflict');continue
            level=card['level']
            if management and level is None and not card['unlock'] and not card['locked'] and audit_unlock:
                level=visual_management_grade(page,anchor)
            if level is None and audit_unlock and card['unlock']:
                level=0;unopened=True
            if level is None and card['locked'] and not card['unlock']:level=0
        else:
            level=(profile(rows,g,alias) or {}).get('level')
        if level is None:continue
        result[g['branch']]=dict(operator=g['name'],branch=g['branch'],module_title=g['module_title'],
            verified_level=level,status='branch_level_observed' if level else ('branch_unopened' if unopened else 'locked'),
            state='unlocked' if level else ('branch_unopened' if unopened else 'locked'),evidence=page['screenshot'],
            evidence_kind='named_branch_card_level' if management else 'identified_profile_stage')
        if unopened:
            from operator_roster_cursor_v1 import mission_bar
            bars=mission_bar(page,card['unlock'])
            if bars:result[g['branch']]['mission_bar']=bars
    return result


def _sweep_branch_cards(app, goals, alias, profile_page, first_card, out, cursor, primary_read=None,visible_card=None):
    """Read the catalogue on one identified operator. Swipes only; no card or confirmation taps."""
    from operator_module_queue_v1 import branch_code,named_branch_anchor
    from operator_training_return_v1 import return_page
    from scan_retry_v1 import recover,norm
    expected={g['branch']:g for g in goals}
    proofs=_related_branch_reads(profile_page,goals,alias)
    if primary_read is not None and type(primary_read.get('level')) is int:
        g=goals[0]
        proofs[g['branch']]=dict(operator=g['name'],branch=g['branch'],module_title=g['module_title'],
            verified_level=primary_read['level'],status='branch_level_observed',state='unlocked',
            evidence=profile_page['screenshot'],evidence_kind='identified_profile_stage')
    conflicts=set()
    def merge(reads):
        for code,row in reads.items():
            if code in conflicts:continue
            if row.get('status')=='branch_state_conflict' or (
                    code in proofs and proofs[code]['verified_level']!=row.get('verified_level')):
                conflicts.add(code);proofs.pop(code,None)
            else:proofs[code]=row
    def missing():return [k for k in expected if k not in proofs]
    def signature(rows):
        # A translated viewport is a different page even when it still shows
        # the same cards. Ignore OCR noise in the left operator stats panel.
        codes={branch_code(k) for k in expected}
        titles={g['module_title'] for g in goals}
        return tuple(sorted((branch_code(s),round(y/14)) for s,x,y in rows
                            if 1180<x<1915 and (branch_code(s) in codes or s in titles or s=='ORIGINAL')))
    def pixels(frame):
        from PIL import Image
        try:
            with Image.open(frame['screenshot']) as im:
                return im.crop((800,130,1900,1040)).convert('L').resize((40,32)).tobytes()
        except (KeyError,OSError):return None
    frame=first_card;direction=1;previous=None;last_image=None;same=0;swipes=0;unclear=0;first_edge=False
    # One extra card (ORIGINAL) and both directions if the view opened mid-list.
    limit=4*(len(goals)+1)+4
    stop='swipe_limit';view_paths=[]
    while True:
        if not cursor.safe():stop='owner_changed';break
        rows=frame['items']
        modal=any(any(word in str(s) for word in ('是否解锁','确认将','确定购买','确认升级','获得物资','是否消耗','是否退出','取消'))
                  for s,_,_ in rows)
        scene=return_page(rows)
        # Mode-only cards can replace the usual upgrade-stat labels. Only
        # accept this variant with fixed left landmarks AND an exact named card.
        left={norm(s) for s,x,y in rows if 0<x<350 and 80<y<1000}
        exact_variant=(scene is None and len(left & {'基础数值','特性','天赋'})>=2
                       and any(named_branch_anchor(rows,g) for g in goals))
        if modal or (scene!='module_management' and not exact_variant):
            if unclear>=2:stop='management_page_unverified';break
            unclear+=1;app.wait(.35);frame=_shot(app,out,f'branch_wait_{swipes}_{unclear}');continue
        unclear=0;view_paths.append(frame['screenshot'])
        if visible_card is not None and visible_card(frame):
            stop='named_card_visible';break
        reads=_related_branch_reads(frame,goals,alias,management=True,audit_unlock=True)
        # Re-read only when this viewport contains a target code/title but
        # fails to yield its state. Don't upscale every frame on a long list.
        wanted=[g for g in goals if g['branch'] not in reads and g['branch'] not in proofs and
                g['branch'] not in conflicts and any(1180<x<1915 and
                (branch_code(s)==branch_code(g['branch']) or s==g['module_title']) for s,x,y in rows)]
        if wanted:
            expanded=recover(app,frame['screenshot'],rows,roi=(1180,35,1910,1078))
            extra=_related_branch_reads(dict(frame,items=expanded),wanted,alias,management=True,audit_unlock=True)
            reads.update(extra)
        merge(reads)
        if visible_card is None and not missing():stop='all_expected_verified';break
        if conflicts and not any(k not in conflicts for k in missing()):stop='conflicting_levels';break
        sig=signature(rows)
        current_image=pixels(frame)
        visual_still=(last_image is not None and current_image is not None and
                      sum(abs(a-b) for a,b in zip(last_image,current_image)) < len(current_image)*2)
        same=same+1 if previous is not None and ((sig and sig==previous) or (not sig and visual_still)) else 0
        if same>=2 or (direction==1 and swipes>=limit//2):
            if direction==-1:stop='both_edges_seen' if first_edge else 'search_incomplete';break
            first_edge=same>=2
            direction=-1;same=0
        if swipes>=limit:break
        if not cursor.safe():stop='owner_changed';break
        previous=sig;last_image=current_image
        start,end=(880,370) if direction==1 else (370,880)
        app.swipe(1620,start,1620,end,550);swipes+=1;app.wait(.85)
        frame=_shot(app,out,f'branch_view_{swipes}')
    return proofs,dict(expected=list(expected),verified=list(proofs),missing=missing(),
                       conflicts=sorted(conflicts),swipes=swipes,stop=stop,evidence=view_paths)


@_operator_scoped
def inspect_named(app, goal, output=None, *, expected_account=None, related_goals=(), roster_cursor=None, shallow=False,
                  catalogue_sweep=False):
    """Read only this operator/branch live; navigation only, no battle or spend.

    expected_account is {client, uid}; it is compared with two fresh home frames.
    Related branches from a read-only census may share its verified profile and
    visible management page. They never select a different operator or pay.
    """
    from operator_module_queue_v1 import ROLES,evaluate,read_profile,other_unlocked_cards
    from operator_home_labels_v1 import observe_account
    from operator_readonly_locator_v1 import run
    goal = validate_goal(goal)
    related=tuple(validate_goal(g) for g in related_goals)
    if catalogue_sweep and (not shallow or roster_cursor is None):raise ValueError('catalogue sweep requires read-only roster scope')
    if ((len(related)>8 and not catalogue_sweep) or any(g['name']!=goal['name'] or not g.get('module_title') for g in related)
            or len({g['branch'] for g in related}|{goal['branch']})!=len(related)+1):
        raise ValueError('related branch reads must be unique named branches of this operator')
    _clear_ready_handoff(app)
    out = _out(app, output)
    r = dict(status='unknown', state='unknown', operator=goal['name'], branch=goal['branch'],
             module_title=goal.get('module_title'),
             target=goal['target_level'], verified_level=None, output=str(out),
             battle_started=False, spending_submitted=False)
    verified_frame=None;verified_kind=None;siblings={}
    def done(status, **facts):
        r.update(status=status, **facts)
        if related:
            r['related_branch_reads']=[dict(v,account=r['account'],identity_evidence=r['identity_evidence'])
                for v in siblings.values() if 'verified_level' in v]
        if catalogue_sweep and 'branch_survey' not in r:
            wanted=[g['branch'] for g in (goal,*related)]
            proven={s['branch'] for s in r.get('related_branch_reads',[])}
            if status=='already_at_target' and type(r.get('verified_level')) is int:proven.add(goal['branch'])
            r['branch_survey']=dict(expected=wanted,verified=[k for k in wanted if k in proven],
                missing=[k for k in wanted if k not in proven],conflicts=[],swipes=0,
                stop='all_expected_verified' if len(wanted)==len(proven) else status,evidence=[r['evidence']] if r.get('evidence') else [])
        if (verified_frame is not None and status not in {'branch_state_conflict','needs_review'}
                and _attest_verified_inspection(app,goal,r,verified_frame,verified_kind)):
            r['reconciliation']=settle_from_verified_inspection(app,goal,r,r['account'])
        if r.get('charId') and r.get('account'):
            from operator_account_progress_v1 import record_module,store_for
            store=store_for(app,r['account'])
            valid={'already_at_target','branch_level_observed','branch_unopened','ready','missions_pending',
                   'materials_short','missions_and_materials_short','locked'}
            for read in (r,*r.get('related_branch_reads',())):
                if read['status'] in valid and type(read.get('verified_level')) is int and read.get('evidence'):
                    try:
                        kind=verified_kind if read is r else read.get('evidence_kind')
                        # The equipped profile shows a branch code and STAGE, not
                        # the title. Do not promote a caller hint to a title read.
                        title=None if kind=='identified_profile_stage' and not read.get('requirements_frame') else read.get('module_title')
                        record_module(store,char_id=r['charId'],name=goal['name'],branch=read['branch'],
                                      title=title,level=read['verified_level'],
                                      evidence=[read['evidence']],identity_evidence=r['identity_evidence'])
                    except (ValueError,OSError,KeyError,TypeError) as exc:
                        r['operator_progress_error']=str(exc)
        if status in ('ready','materials_short','missions_pending','missions_and_materials_short') and r.get('requirements_frame'):
            r['ready_handoff_available']=_capture_ready_handoff(app,goal,r)
        atomic_json(out / 'result.json', r)
        return r
    try:
        if expected_account is not None and not isinstance(expected_account, dict):
            return done('account_unverified', detail='expected_account must contain client and uid')
        expected = None if expected_account is None else account(expected_account.get('client'), expected_account.get('uid'))
        if app._maa_task_queue_running() is not False:return done('environment_unverified')
        if roster_cursor is None:
            if not app.goto_main_menu():return done('environment_unverified')
            actual, homes = observe_account(app)
        else:
            if roster_cursor.app is not app or not roster_cursor.safe():return done('environment_unverified')
            actual,homes=roster_cursor.who,roster_cursor.proof
        if not actual or (expected is not None and actual != expected):
            return done('account_unverified', actual_account=actual)
        r.update(account=actual, identity_evidence=homes)
        chars = json.loads((Path(app.MAA_ROOT) / 'resource/battle_data.json').read_text('utf-8'))['chars']
        found = [(id,v) for id,v in chars.items() if v.get('name') == goal['name'] and v.get('profession') in ROLES]
        if catalogue_sweep and goal.get('audit_form_id'):
            found=[v for v in found if v[0]==goal['audit_form_id']]
        if len(found) != 1:
            return done('operator_identity_unverified')
        char_id,operator = found[0]
        r['charId']=goal.get('audit_char_id',char_id) if catalogue_sweep else char_id
        located = (roster_cursor.locate(goal,ROLES[operator['profession']],operator.get('name_en'),out/'roster')
                   if roster_cursor else run(app, goal['name'], ROLES[operator['profession']], out / 'locator'))
        if located.get('status') != 'operator_page_located':
            if roster_cursor:return done('profile_unverified',locator=located)
            from operator_named_locator_retry_v1 import run as recover_locator
            located = recover_locator(app, goal, ROLES[operator['profession']], operator.get('name_en'),
                                      out/'locator_recovery', expected_account=actual, first_result=located)
            if located.get('status') != 'operator_page_located':
                return done('profile_unverified', locator=located)
        page = located.get('profile_frame') or _shot(app, out, 'profile')
        current = located.get('profile_observation') or read_profile(app, page, goal, operator.get('name_en'))
        if not current and not roster_cursor and actual and homes:
            # A successful native navigation can still leave another person's
            # profile on screen. Only an identified OTHER profile permits a
            # bounded, reversible roster lookup; never reuse their module OCR.
            from operator_training_return_v1 import return_page
            other={norm(v['name']) for v in chars.values() if v.get('name') and v['name']!=goal['name']}
            wrong=return_page(page['items'])=='profile' and any(norm(t) in other for t,x,y in page['items']
                if 0<x<680 and 660<y<935)
            if wrong and _ready_owner(app) and app._maa_task_queue_running() is False:
                from operator_roster_cursor_v1 import RosterCursor
                expiry=time.monotonic()+90
                def time_left():
                    left=expiry-time.monotonic()
                    if left<=0:raise RuntimeError('wrong-profile recovery timed out')
                    return left
                cursor=RosterCursor(app,actual,homes,time_left,(v['name'] for v in chars.values() if v.get('name')))
                retry=cursor.locate(goal,ROLES[operator['profession']],operator.get('name_en'),out/'correct_wrong_profile')
                if retry.get('status')=='operator_page_located':
                    page=retry.get('profile_frame') or _shot(app,out,'profile_relocated')
                    current=read_profile(app,page,goal,operator.get('name_en'))
        if not current:
            return done('profile_unverified', evidence=page['screenshot'])
        alias=operator.get('name_en')
        siblings.update(_related_branch_reads(page,related,alias))
        level = current['level']
        if level is not None:
            r.update(verified_level=level, evidence=page['screenshot'],level_evidence=page['screenshot'], state='unlocked')
            verified_frame=page;verified_kind='identified_profile_stage'
            if level >= goal['target_level'] and (not current['manage'] or len(siblings)==len(related)):
                return done('already_at_target')
        if not current['manage']:
            return done('manage_button_unverified')
        _tap(app, current['manage'])
        card = _shot(app, out, 'branch')
        if catalogue_sweep:
            # This is a census receipt, not the settlement of a pending purchase.
            verified_frame=None
            found,summary=_sweep_branch_cards(app,(goal,*related),alias,page,card,out,roster_cursor,current)
            r['branch_survey']=summary
            siblings={k:v for k,v in found.items() if k!=goal['branch']}
            read=found.get(goal['branch'])
            if not read:return done('branch_state_conflict' if goal['branch'] in summary['conflicts']
                                    else 'branch_level_unverified',verified_level=None,state='unknown')
            verified_kind=read['evidence_kind']
            if read.get('mission_bar'):r['mission_bar']=read['mission_bar']
            return done('already_at_target' if read['verified_level']>=goal['target_level'] else read['status'],
                        verified_level=read['verified_level'],state=read['state'],evidence=read['evidence'])
        for branch,read in _related_branch_reads(card,related,alias,management=True).items():
            if (read.get('status')=='branch_state_conflict' or (branch in siblings
                    and siblings[branch]['verified_level']!=read['verified_level'])):
                siblings.pop(branch,None)
            else:
                siblings[branch]=read
        r['other_unlocked_branches']=[dict(row,evidence=card['screenshot']) for row in other_unlocked_cards(card['items'],goal)]
        def read_named_card(frame):
            from operator_module_queue_v1 import visual_management_grade
            item=evaluate(app,frame,lambda rows:_branch(rows,goal),(1150,30,1910,1078))
            if item and item.get('level') is None and not any(item.get(k) for k in ('unlock','locked','level_conflict')):
                item['level']=visual_management_grade(frame,dict(code=item['anchor']))
            return item
        selected=read_named_card(card)
        # Paid development uses the same viewport navigation as the census,
        # but must find the card on the active frame, not a past observation.
        def card_has_control(card_state):
            return card_state and (card_state.get('level_conflict') or card_state.get('level') is not None
                                   or card_state.get('locked') or card_state.get('unlock'))
        if not card_has_control(selected):
            from types import SimpleNamespace
            owner=_ready_owner(app)
            guard=roster_cursor or SimpleNamespace(safe=lambda:bool(owner) and owner==_ready_owner(app)
                and app._maa_task_queue_running() is False and actual==expected)
            if guard.safe():
                def visible(frame):
                    nonlocal card,selected
                    item=read_named_card(frame)
                    if not card_has_control(item):return False
                    card,selected=frame,item
                    return True
                _,r['branch_search']=_sweep_branch_cards(app,(goal,),alias,page,card,out,guard,
                                                         primary_read=current,visible_card=visible)
        if not selected:
            if level is not None and level >= goal['target_level']:
                return done('already_at_target')  # equipped stage was already proved on profile
            return done('named_branch_needs_review', evidence=card['screenshot'])
        if selected.get('level_conflict'):return done('branch_state_conflict')
        if selected.get('unlock') and selected.get('level') is None and level is None:
            from operator_roster_cursor_v1 import mission_bar
            marks=mission_bar(card,selected['unlock'])
            if marks:r['mission_bar']=marks
            if shallow:
                return done('branch_unopened',state='branch_unopened',verified_level=0,evidence=card['screenshot'])
        if selected.get('other_unlocked_branches'):
            r['other_unlocked_branches']=[dict(row,evidence=card['screenshot']) for row in selected['other_unlocked_branches']]
        selected_level = selected['level']
        if selected_level is not None:
            if level is not None and level != selected_level:
                return done('branch_state_conflict')
            level = selected_level
            r.update(verified_level=level, evidence=card['screenshot'],level_evidence=card['screenshot'], state='unlocked')
            verified_frame=card;verified_kind='named_branch_card_level'
        if (selected['unlock'] or selected['locked']) and level is not None:
            return done('branch_state_conflict')
        if level is not None and level >= goal['target_level']:
            return done('already_at_target')
        if not selected['unlock'] and level is None:
            return done('locked' if selected['locked'] else 'branch_level_unverified',
                        state='locked' if selected['locked'] else 'unknown',
                        verified_level=0 if selected['locked'] else None, evidence=card['screenshot'])
        target = 1 if selected['unlock'] else level + 1
        _tap(app, selected['unlock'] or (selected['anchor'][0], selected['anchor'][1] + 65))
        dialog = _shot(app, out, 'requirements')
        gate = evaluate(app, dialog, lambda rows: _requirements(rows, goal, target), (50, 160, 1900, 1065))
        if gate is None:
            return done('quote_or_requirements_unverified', evidence=dialog['screenshot'])
        gate = _label_requirement_items(app, goal, target, gate)
        # Only the exact named unlock dialog establishes zero; ORIGINAL does not.
        r.update(verified_level=0 if target == 1 else level, evidence=dialog['screenshot'],
                 requirements_frame=dialog, **gate)
        return done(gate['state'])
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        return done('needs_review', detail=str(exc))


def _mission(app, goal, identity, job, output, before_submit=None, current=None):
    """Reuse only the configured exact tested mission; no target substitution."""
    from recipient_beta_v1 import module_plan, identity as plan_identity
    from operator_module_missions_v1 import validate_job
    from operator_module_missions_v2 import run
    root = Path(app.BASE).resolve()
    from module_mission_recipe_v1 import CONFIG, run as recipe_run
    if ((root / CONFIG).is_file() or not (root / 'runtime_state/operator_module_plan.json').is_file()
            or (goal['name'], goal['branch'], goal.get('module_title')) != ('怒潮凛冬', 'HAM-X', '迟到的勋章')):
        return recipe_run(app, goal, identity, output, current=current, before_submit=before_submit, job_path=job)
    if (goal['name'], goal['branch'], goal.get('module_title')) != ('怒潮凛冬', 'HAM-X', '迟到的勋章'):
        return dict(status='mission_adapter_unavailable', battle_started=False)
    try:
        plan = module_plan(root, 'mission_battle')
        if plan_identity(plan) != identity:
            return dict(status='mission_account_mismatch', battle_started=False)
        chosen = job or plan.get('mission_job') or plan.get('job_path') or plan.get('job')
        if not chosen:
            return dict(status='mission_job_unavailable', battle_started=False)
        path = Path(chosen)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        path.relative_to(root / 'copilot_jobs')
        data = json.loads(path.read_text('utf-8-sig'))
        chars = json.loads((Path(app.MAA_ROOT) / 'resource/battle_data.json').read_text('utf-8'))['chars']
        validate_job(data, goal['name'], {c['name']: c.get('profession') for c in chars.values() if c.get('name')})
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return dict(status='mission_adapter_unavailable', detail=str(exc), battle_started=False)
    # The existing mission entry verifies account on home and re-reads actual tasks.
    if not app.goto_main_menu():
        return dict(status='mission_home_unverified', battle_started=False)
    snapshot = Path(output) / 'selected_job.json'
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, snapshot)
    intent = dict(job=str(path), job_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  job_snapshot=str(snapshot))
    if before_submit is not None:
        before_submit(intent)
    result = run(app, str(path), output)
    before = (result.get('before') or {}).get('actual_module_progress') or {}
    if result.get('status') == 'requirements_unverified' and before.get('mission_battle_required') is False:
        return dict(result, status='mission_adapter_unavailable', battle_started=False)
    return result


def _workshop_module_requirements(data, goal, observed):
    """Ground repeated amounts in the actual ordered table, not amount alone."""
    rows = [r for r in data['equipDict'].values()
            if r.get('charId')==observed.get('charId') and observed.get('charId')
            and norm(str(r.get('typeName1'))+'-'+str(r.get('typeName2')))==norm(goal['branch'])
            and r.get('uniEquipName')==goal.get('module_title')]
    if len(rows)!=1:
        return None
    costs = (rows[0].get('itemCost') or {}).get(str(observed['next_level'])) or []
    material = [r for r in costs if r.get('type')=='MATERIAL' and r.get('id')!='4001']
    gold = [r for r in costs if r.get('id')=='4001' and r.get('type') in {'GOLD','GOLD_SHD','LMD'}]
    ui = sorted(observed['materials'],key=lambda row:row['position_x'])
    if (not ui or len(material)+len(gold)!=len(costs)
            or [r['count'] for r in material]!=[r['need'] for r in ui]
            or len({r['id'] for r in material})!=len(material)
            or len(gold)!=1 or gold[0]['count']!=observed['currency']['need']):
        return None
    return [dict(row,item_id=data['id']) for row,data in zip(ui,material)]


def _workshop_for_named_module(app, goal, identity, observed, output):
    """Bind the exact unlocked prerequisite and all quoted costs before crafting."""
    from module_inventory_v1 import load_game_table
    from workshop_materials_v1 import LMD, jump_from_quote, satisfy
    try:
        data, source = load_game_table(app, 'uniequip_table.json')
        if not source.get('commit'):
            return dict(status='named_module_catalogue_revision_unverified')
        target = observed['next_level']
        materials = _workshop_module_requirements(data, goal, observed)
        if materials is None:
            return dict(status='named_module_recipe_items_unverified')
        requirements = {row['item_id']:row['need'] for row in materials}
        requirements[LMD] = observed['currency']['need']
        counts = {row['item_id']:row['have'] for row in materials}

        def prepare(step):
            fresh = inspect_named(app, goal, output/('reopen_'+uuid.uuid4().hex),
                                  expected_account=identity)
            if (fresh.get('account')!=identity or fresh.get('status')!='materials_short'
                    or fresh.get('next_level')!=target or not fresh.get('prerequisite_satisfied')
                    or fresh.get('missions_complete') is False):
                return 'named_module_exact_deficit_no_longer_verified'
            rows = _workshop_module_requirements(data,goal,fresh)
            if rows is None:
                return 'named_module_requirements_changed'
            match = [row for row in rows if row['item_id']==step['item_id'] and row['missing']>0]
            if len(match)!=1 or not 240<match[0]['position_x']<900:
                return 'named_module_material_icon_unverified'
            return jump_from_quote(app, step, point=(match[0]['position_x'],905),quote_slot=match[0],
                                   out=output/('jump_'+uuid.uuid4().hex))

        return satisfy(app, account=identity, goal=dict(kind='module',operator=goal['name'],
                       branch=goal['branch'],level=target), requirements=requirements,
                       output=output, prepare=prepare, observed_counts=counts,
                       requirements_revision=source.get('commit'))
    except (ValueError,OSError,RuntimeError,KeyError,TypeError,AttributeError) as exc:
        return dict(status='named_module_workshop_unavailable',reason=str(exc))


@_operator_scoped
def develop_named(app, goal, output=None, *, expected_account=None,
                  include_missions=False, mission_job=None):
    """Finish one named branch to target (default 1), with per-level readback.

    include_missions defaults False for compatibility. True opts into only a
    genuinely matching existing mission adapter/job, never a generic battle.
    Pending material submissions and mission jobs survive ambiguous outcomes.
    """
    from operator_module_queue_v1 import REV, key, known
    goal = validate_goal(goal)
    if type(include_missions) is not bool:
        raise ValueError('include_missions must be boolean')
    out = _out(app, output)
    result = dict(operator=goal['name'], branch=goal['branch'], target=goal['target_level'],
                  output=str(out), source_sha256=SOURCE_SHA256,levels=[], mission_results=[], spending_submitted=False,
                  workshop_spending_submitted=False,ready_handoff_used=False)
    workshop_levels = set()
    state = None
    path = None
    slot = None
    def persist():
        if path is not None:
            atomic_json(path, state)
    def done(status, **facts):
        result.update(status=status, **facts)
        if slot is not None:
            slot.update(last_status=status, receipt=str(out / 'result.json'))
            persist()
        return result
    try:
        mission_attempts = 0
        if expected_account is not None:
            settled=settle_pending_result(app,goal,out/'pending_result_entry',expected_account=expected_account)
            if settled.get('status')=='level_verified':
                result.setdefault('settlements',[]).append(settled)
                if settled['verified_level']>=goal['target_level']:
                    return done('level_verified',verified_level=settled['verified_level'])
            elif settled.get('acknowledged'):
                return done('submitted_needs_readback',settlement=settled)
        # Each requested tier may need a craft pass AND a distinct payment.
        # Keep room for both named mission effects and the final profile read.
        for index in range(2*goal['target_level']+7):
            observed=_consume_ready_handoff(app,goal,out/('current_ready' if index==0 else 'current_return_'+str(index)),expected_account)
            if observed is None:
                observed = inspect_named(app, goal, out / ('inspect_' + str(index)), expected_account=expected_account)
            result['inspection'] = observed
            if observed.get('ready_handoff_used'):result['ready_handoff_used']=True
            identity = observed.get('account')
            if not identity:
                return done(observed['status'])
            if state is None:
                expected_account = identity
                store = AccountProgress(Path(app.BASE) / 'runtime_state/accounts', identity)
                path = store.folder / 'module_queue.json'
                state = json.loads(path.read_text('utf-8')) if path.exists() else {}
                if not isinstance(state, dict) or (key(goal) in state and not isinstance(state[key(goal)], dict)):
                    return done('queue_state_unverified')
                slot = state.setdefault(key(goal), {})
            elif path.is_file():
                latest=json.loads(path.read_text('utf-8'))
                if not isinstance(latest,dict) or not isinstance(latest.get(key(goal),{}),dict):
                    return done('queue_state_unverified')
                state=latest;slot=state.setdefault(key(goal),{})
            level = observed.get('verified_level')
            prior = known(store, goal)
            if level is not None and prior is not None and level < prior:
                return done('branch_state_conflict')
            if level is not None and level > 0:
                evidence=observed.get('level_evidence') or (observed.get('evidence') if observed['status']=='already_at_target' else None)
                if evidence:
                    result.setdefault('level_readbacks',[]).append(dict(level=level,evidence=evidence,account=identity,branch=goal['branch']))
                store.remember_verified(theme='OperatorProfile', capability=key(goal), revision=REV,
                    progress=level, total=3, terminal_verified=level == 3, run_id=str(out),
                    evidence=[observed['evidence']], identity_evidence=observed['identity_evidence'])
            pending = slot.get('pending')
            if pending:
                if level is None or level < pending.get('level', 99):
                    return done('prior_submission_needs_readback', pending=pending)
                slot.pop('pending')
                persist()
            if observed.get('missions_complete') is True or (level is not None and level > 0):
                if slot.pop('pending_mission', None) is not None:
                    persist()
            if observed['status'] == 'already_at_target':
                return done('level_verified' if result['levels'] else 'already_at_target', verified_level=level)
            if observed.get('state') in {'missions_pending', 'missions_and_materials_short'}:
                if slot.get('pending_mission'):
                    from module_mission_recipe_v1 import reconciled_progress
                    verified=reconciled_progress(app,goal,identity,slot['pending_mission'],observed)
                    if not verified:return done('prior_mission_needs_readback',pending_mission=slot['pending_mission'])
                    slot['last_mission_settlement']=dict(verified,pending=slot.pop('pending_mission'));persist()
                    result.setdefault('retained_mission_effects',[]).append(verified)
                if not include_missions:
                    return done(observed['status'], verified_level=level)
                if mission_attempts >= 5:
                    return done('missions_still_partial', verified_level=level)
                mission_out = out / ('mission_' + str(mission_attempts + 1))
                slot['pending_mission'] = dict(job=str(mission_job) if mission_job else None,
                    output=str(mission_out), requirement=observed['evidence'])
                persist()
                mission_attempts += 1
                def mission_intent(intent):
                    slot['pending_mission'].update(intent)
                    persist()
                mr = _mission(app, goal, identity, mission_job, mission_out,
                              before_submit=mission_intent, current=observed)
                result['mission_results'].append(mr)
                if mr.get('status') in {'missions_verified_complete', 'already_complete_no_battle',
                                         'verified_account_cache_no_battle'} or (
                        mr.get('status') in ('missions_progress_verified','mission_progress_partial') and mr.get('mission_effect_verified') is True):
                    slot.pop('pending_mission')
                    persist()
                    # Re-read exact branch; neither stage stars nor native callback alone is enough.
                    continue
                if mr.get('battle_started') is False:
                    slot.pop('pending_mission')
                    persist()
                    return done(mr['status'])
                return done(mr.get('status', 'mission_effect_unverified'))
            if (observed['status']=='materials_short' and observed.get('prerequisite_satisfied') is True
                    and observed.get('missions_complete') is not False):
                target = observed.get('next_level')
                if (type(level) is int and type(target) is int
                        and target==level+1 and target<=goal['target_level']
                        and target not in workshop_levels):
                    workshop_levels.add(target)
                    crafted = _workshop_for_named_module(app, goal, identity, observed, out/('workshop_'+str(target)))
                    result.setdefault('workshop_results',[]).append(crafted)
                    if crafted.get('batches') or crafted.get('purchase_submitted') is True:
                        result['workshop_spending_submitted']=True
                    if crafted.get('status')=='materials_verified':
                        continue  # verify the original payment pane again; never use the old quote
                    if crafted.get('status')=='workshop_inputs_insufficient':
                        return done('materials_short',verified_level=level,
                                    shortages=crafted.get('shortage_details',[]),next_options=crafted.get('player_options',[]))
                    if crafted.get('status') in {'blocked_before_crafting','workshop_partial','workshop_inventory_missing_evidence'}:
                        # A failed read of the room/quote is not a materials bill.
                        # Do not prompt the player to buy what the Depot already holds.
                        return done(crafted['status'],verified_level=level,
                                    reason=crafted.get('reason') or crafted['status'])
                    if crafted.get('status') in {'workshop_submitted_needs_readback',
                                                  'prior_workshop_submission_needs_readback'}:
                        return done(crafted['status'],verified_level=level)
            if observed['status'] != 'ready':
                return done(observed['status'], verified_level=level)
            target = observed['next_level']
            if target != level + 1 or target > goal['target_level']:
                return done('not_requested')
            slot['pending'] = dict(level=target,frame=observed['evidence'],output=str(out),
                owner=list(_ready_owner(app)) if _ready_owner(app) else None,
                account=identity,operator=goal['name'],branch=goal['branch'],
                identity_evidence=observed['identity_evidence'])
            slot['pending']['submitted_at_ns']=time.time_ns()
            persist()  # before input; crash/ambiguous acknowledgement cannot double-spend
            result['spending_submitted'] = True
            _tap(app, (1699, 987))
            result['levels'].append(dict(submitted_level=target, quote=observed['evidence']))
            settled=settle_pending_result(app,goal,out/('settle_'+str(target)),
                                          expected_account=identity,inspection=observed)
            result.setdefault('settlements',[]).append(settled)
            if settled.get('status')=='level_verified':
                result.setdefault('level_readbacks',[]).append(dict(level=settled['verified_level'],evidence=settled.get('evidence'),
                    account=identity,branch=goal['branch']))
                state=json.loads(path.read_text('utf-8'));slot=state[key(goal)]
                if settled['verified_level']>=goal['target_level']:
                    return done('level_verified',verified_level=settled['verified_level'])
            elif settled.get('acknowledged'):
                return done('submitted_needs_readback')
        return done('submitted_needs_readback')
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        return done('needs_review', detail=str(exc))
    finally:
        _clear_ready_handoff(app)
        try:
            result['home_verified'] = app._maa_task_queue_running() is False and app.goto_main_menu() is True
        except Exception:
            result['home_verified'] = False
        atomic_json(out / 'result.json', result)
