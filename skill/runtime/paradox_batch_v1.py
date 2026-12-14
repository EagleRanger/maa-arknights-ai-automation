"""Account-bound Paradox batch, composed inside the caller's prepared owner.

OperBox supplies ownership, never unlock/completion. Native read-only operator
navigation avoids inferring a whole account from one filtered roster page.
Every owned supported operator is inspected on its real Paradox detail page.
The only combat entry remains start_selected / ParadoxCopilot (one job).
"""
from contextlib import contextmanager
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from uuid import uuid4

from ark_modules.core import Result,STATUSES
import paradox_simulation_v1 as single

ROLES=dict(WARRIOR='Warrior',PIONEER='Pioneer',MEDIC='Medic',TANK='Tank',SNIPER='Sniper',
           CASTER='Caster',SUPPORT='Support',SPECIAL='Special')
MAX_VERIFIED_LOSSES=5
SOURCE_SHA256=sha256(Path(__file__).read_bytes()).hexdigest()


def evidence_paths(value):
    return [str(value)] if isinstance(value,(str,Path)) else [str(p) for p in (value or [])]


@contextmanager
def submission_journal(app,data,entry,persist):
    """Skill preparation is not native in-flight; arm only at the transport seam."""
    previous=getattr(app,'_paradox_submit_armed',None)
    data['before_submission']=entry;persist()
    def armed(*args):
        data.pop('before_submission',None);data['in_flight']=entry;persist()
        if previous is not None:previous(*args)
    app._paradox_submit_armed=armed
    try:yield
    finally:
        if previous is None:delattr(app,'_paradox_submit_armed')
        else:app._paradox_submit_armed=previous


def options(inputs):
    if set(inputs)-{'scope','max_clears','retry_stage'} or inputs.get('scope','one') not in ('one','all'):
        raise ValueError('悖论仅接受 scope=one/all、max_clears 及已证战败的 retry_stage，不接受资源参数')
    limit=inputs.get('max_clears',1 if inputs.get('scope','one')=='one' else None)
    if limit is not None and (type(limit) is not int or not 1<=limit<=999):
        raise ValueError('max_clears 必须是1到999的整数')
    if inputs.get('scope','one')=='one' and limit!=1:
        raise ValueError('多名悖论请显式选择 scope=all')
    if 'retry_stage' in inputs and (inputs.get('scope','one')!='one'
            or not re.fullmatch(r'mem_\w+_\d+',str(inputs['retry_stage']))):
        raise ValueError('retry_stage 必须是 scope=one 的唯一悖论关卡 ID')
    return limit


def detail_state(rows,target):
    """Both clear and pending pages have Start; it is never an unlock test."""
    if (single.detail_target(rows,{target['stage']:target})!=target
            or not any(single.compact(t)=='悖论模拟' and x>1440 and 70<y<185 for t,x,y in rows)
            or not any(single.compact(t)==single.compact(target['title']) and x>1300 and 160<y<260
                       for t,x,y in rows)):
        return 'wrong_detail'
    states=set()
    for text,_,_ in rows:
        text=single.compact(text)
        if '已完成模拟作战' in text:states.add('completed')
        if '可开始模拟作战' in text:states.add('pending')
        if text in ('未解锁','尚未解锁','悖论模拟未解锁'):states.add('locked')
    return next(iter(states)) if len(states)==1 else 'unknown'


class Boundary:
    def __init__(self,session,context):
        self.session,self.app=session,session.app
        value=getattr(context,'deadline',None)
        if not value:raise ValueError('批量悖论必须继承调用方 deadline')
        self.deadline=datetime.fromisoformat(value) if isinstance(value,str) else value
        if not isinstance(self.deadline,datetime) or self.deadline.tzinfo is None:
            raise ValueError('deadline 必须含时区')
        self.owner=self.app._RUN_MUTEX_HANDLE
        if not self.owner:raise ValueError('批量悖论必须复用现有 owner')

    def remaining(self):
        now=self.session.now() if hasattr(self.session,'now') else datetime.now(self.deadline.tzinfo)
        if now.tzinfo is None:raise ValueError('调用方时钟必须含时区')
        seconds=int((self.deadline-now).total_seconds())
        if seconds<=0:raise TimeoutError('paradox_batch_deadline')
        if self.app._RUN_MUTEX_HANDLE!=self.owner or self.app._maa_task_queue_running() is not False:
            raise RuntimeError('paradox_batch_owner_or_queue_changed')
        return seconds

    @contextmanager
    def guarded_inputs(self):
        originals={}
        try:
            for name in ('tap','back','swipe','shot','wait'):
                function=getattr(self.app,name,None)
                if function is None:continue
                originals[name]=function
                def guarded(*args,_call=function,**kwargs):
                    self.remaining()
                    return _call(*args,**kwargs)
                setattr(self.app,name,guarded)
            yield
        finally:
            for name,function in originals.items():setattr(self.app,name,function)


def owned_targets(root,maps,box):
    """A finite ownership set; incomplete/ambiguous metadata never proves all-clear."""
    chars=json.loads((Path(root)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
    rows=box.get('own_opers')
    if not isinstance(rows,list) or not rows:raise ValueError('OperBox 所有权清单为空或缺失')
    if not box.get('account') or not box.get('identity_evidence') or not box.get('evidence'):
        raise ValueError('OperBox 缺少本轮账号/身份/原生证据')
    names=set();issues=[];targets=[]
    for row in rows:
        if not isinstance(row,dict) or type(row.get('own')) is not bool:
            issues.append('ownership_row_unverified');continue
        if not row['own']:continue
        char=chars.get(row.get('id')) or {}
        name=row.get('name') or char.get('name')
        if (not name or not re.fullmatch(r'char_\d+_\w+',str(row.get('id','')))
                or char.get('name')!=name):
            issues.append('owned_operator_identity_unverified');continue
        if name in names:continue
        names.add(name)
        stages=[t for t in maps.values() if t['operator']==name]
        if not stages:continue  # No Paradox map in this installed resource catalogue.
        # Box already binds the playable char ID. A same-named trap is not a second role.
        role=ROLES.get(char.get('profession'))
        if len(stages)!=1 or not role:
            issues.append('owned_stage_or_role_ambiguous:'+name);continue
        targets.append(dict(target=stages[0],role=role))
    overview=json.loads((Path(root)/'resource/Arknights-Tile-Pos/overview.json').read_text('utf-8-sig'))
    unsupported={r.get('stageId') for r in overview.values()
                 if str(r.get('stageId','')).startswith('mem_')}-set(maps)
    if not maps:issues.append('paradox_catalogue_empty')
    issues.extend('catalogue_stage_unresolved:'+s for s in sorted(unsupported))
    return targets,sorted(set(issues))


def return_aliases(app,maps):
    """Official English labels for RETURN navigation only; target dicts stay intact."""
    aliases={stage:set() for stage in maps}
    try:
        chars=json.loads((Path(app._maa_install_root())/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
    except (AttributeError,OSError,ValueError,KeyError):return aliases
    playable=[v for k,v in chars.items() if re.fullmatch(r'char_\d+_\w+',k) and v.get('name')]
    aliases['__operator_names__']={single.compact(v['name']) for v in playable}
    english={}
    for v in playable:
        label=single.compact(v.get('name_en') or '').casefold()
        if label:english.setdefault(label,set()).add(v['name'])
    by_name={}
    for en,names in english.items():
        if len(names)==1:by_name.setdefault(next(iter(names)),set()).add(en)
    for stage,target in maps.items():aliases[stage].update(by_name.get(target['operator'],()))
    return aliases


def return_target(rows,maps,aliases=None):
    """Never replace names globally: accept exact aliases in the actual name ROI."""
    chinese=single.detail_target(rows,maps)
    observed={single.compact(t).casefold() for t,x,y in rows if 0<=x<=850 and 650<=y<=845
              and re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,80}",str(t).strip())}
    hits=[maps[stage] for stage,names in (aliases or {}).items() if stage in maps and observed & names]
    known_seen={single.compact(t) for t,x,y in rows if 0<=x<=680 and 660<=y<=935}
    known_seen &= (aliases or {}).get('__operator_names__',set())
    if hits and any(name!=single.compact(target['operator']) for name in known_seen for target in hits):return None
    if chinese:
        # Explicitly reading another known person is a contradiction, not a typo.
        return None if any(t!=chinese for t in hits) else chinese
    return hits[0] if len(hits)==1 else None


def learn_archive_alias(rows,maps,aliases):
    """A real Chinese-named archive can bind the next frame's English label."""
    target=archive_target(rows,maps)
    if target:
        aliases.setdefault(target['stage'],set()).update(single.compact(t).casefold() for t,x,y in rows
            if 0<x<850 and 750<y<845 and re.fullmatch(r"[A-Za-z][A-Za-z .'-]{1,80}",str(t).strip()))


def archive_target(rows,maps,aliases=None):
    """Real archive-page anchors, not a generic name spotted on any screen."""
    target=return_target(rows,maps,aliases)
    if not target or single.sorted_roster(rows):return None
    role=any(single.compact(t) in {'VANGUARD','GUARD','DEFENDER','SNIPER','CASTER','MEDIC','SUPPORTER','SPECIALIST'}
             and x<450 and 590<y<750 for t,x,y in rows)
    english=any(re.search('[A-Za-z]{3}',str(t)) and x<850 and 750<y<845 for t,x,y in rows)
    credits=[t for t,x,y in rows if 0<x<1000 and 980<y<1075 and re.search(r'[A-Za-z\u4e00-\u9fff]',str(t))]
    from operator_training_return_v1 import dossier_rail
    return target if english and len(credits)>=2 and (role or dossier_rail(rows)) else None


def profile_target(rows,maps,aliases=None):
    """Same-person attribute page, including the real LV/EXP/skill variant."""
    from operator_training_return_v1 import return_page
    target=return_target(rows,maps,aliases)
    if not target or single.sorted_roster(rows):return None
    if return_page(rows)=='profile':return target
    if any(450<x<1460 and 210<y<900 and any(s in single.compact(t) for s in ('是否','确认','取消'))
           for t,x,y in rows):return None
    exp=any(single.compact(t)=='EXP' and 1350<x<1800 and 140<y<300 for t,x,y in rows)
    level=any(re.fullmatch(r'\d{1,2}',single.compact(t)) and 1320<x<1490 and 140<y<265 for t,x,y in rows)
    elite=any(single.compact(t)=='精英化' and 1300<x<1650 and 310<y<470 for t,x,y in rows)
    skill=any((re.fullmatch(r'RANK[1-7]',single.compact(t)) or single.compact(t)=='专精')
              and 1680<x<1910 and 490<y<660 for t,x,y in rows)
    return target if exp and level and elite and skill else None


def return_home_known(app,target,maps):
    """Use the existing operator exit, admitting the proven expanded roster first."""
    from operator_home_labels_v1 import is_home
    from operator_training_return_v1 import operator_scope
    aliases=return_aliases(app,maps)
    for _ in range(4):
        path=app.shot('paradox_return_home_boundary');rows=app.ocr(path)
        if is_home(rows):return app._maa_task_queue_running() is False
        learn_archive_alias(rows,maps,aliases);archived=archive_target(rows,maps,aliases)
        if single.paradox_roster(rows) or archived==target or profile_target(rows,maps,aliases)==target:
            if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:return False
            app.tap(*getattr(app,'POS_BACK',(70,60)));app.wait(1)
            continue
        # The prepared host may already carry this scope. Reuse its marker;
        # nesting return_home around that wrapped method can recurse on unknowns.
        with operator_scope(app):return app.goto_main_menu()
    return False


def inspect_target(app,target,role,out,boundary):
    """Native locator -> information menu -> Paradox detail; no skill/start task."""
    from operator_readonly_locator_v1 import run as locate
    from maa_utility_custom_v1 import _submit
    from operator_home_labels_v1 import is_home
    proof=[]
    boundary.remaining()
    if return_home_known(app,target,{target['stage']:target}) is not True:
        return dict(state='navigation_unverified',evidence=proof)
    home=app.shot('paradox_batch_home');proof.append(str(home))
    if not is_home(app.ocr(home)):return dict(state='home_unverified',evidence=proof)
    loc=locate(app,target['operator'],role,out/'locator',timeout=min(180,boundary.remaining()))
    if loc.get('evidence'):proof.append(loc['evidence'])
    if loc.get('status')!='operator_page_located':return dict(state='locator_unverified',evidence=proof)
    frame=app.shot('paradox_batch_profile');proof.append(str(frame));rows=app.ocr(frame)
    # Bind the actual profile before clicking native information/paradox tabs.
    exact_map={target['stage']:target}
    if (single.detail_target(rows,exact_map)!=target and
            profile_target(rows,exact_map,return_aliases(app,exact_map))!=target):
        return dict(state='profile_identity_unverified',evidence=proof)
    native=_submit(app,'Custom',dict(task_names=['OperParadoxBegin']),
                   'paradox_inspect',out/'open_detail',timeout=min(45,boundary.remaining()))
    if native.get('callbacks'):proof.append(native['callbacks'])
    for _ in range(3):
        frame=app.shot('paradox_batch_detail');proof.append(str(frame));rows=app.ocr(frame)
        state=detail_state(rows,target)
        if state not in ('unknown','wrong_detail'):return dict(state=state,evidence=proof)
        app.wait(.8)
    known_detail=single.detail_target(rows,{target['stage']:target})==target
    paradox_header=any(single.compact(t)=='悖论模拟' and x>1440 and 70<y<185 for t,x,y in rows)
    same_profile=(not paradox_header and known_detail and
                  any(single.compact(t)==single.compact(target['operator']) and 0<=x<=680 and 660<=y<=935
                      for t,x,y in rows))
    return dict(state=state,evidence=proof,navigation=native,recoverable=known_detail,
                scene_kind='same_operator_profile' if same_profile else 'detail_or_unknown')


def return_to_roster(app,maps,*,expected=None,excluded=(),rows=None):
    """One shared bounded exit for normal and excluded Paradox detail pages."""
    from operator_home_labels_v1 import is_home
    proof=[];aliases=return_aliases(app,maps);just_left_archive=None
    if rows is None:
        frame=app.shot('paradox_batch_dispatch_scene');rows=app.ocr(frame);proof.append(str(frame))
    for _ in range(4):
        if is_home(rows) or single.sorted_roster(rows) or single.custom_sort_entry(rows):break
        learn_archive_alias(rows,maps,aliases)
        target=single.detail_target(rows,maps);archived=archive_target(rows,maps,aliases);profile=profile_target(rows,maps,aliases)
        known_detail=target and detail_state(rows,target) in ('pending','completed','locked')
        known_archive=archived and (archived==expected or archived['stage'] in excluded)
        known_profile=profile and (profile==expected or profile['stage'] in excluded)
        # Returning from a verified dossier can expose a stylised name ("妮关"
        # for 妮芙). The only action allowed by continuity is one Back. Never
        # use this inference for selecting an operator, paying or starting.
        if just_left_archive and not profile and not target and not archived:
            from operator_training_return_v1 import return_page
            name_tokens={single.compact(t).casefold() for t,x,y in rows if 0<=x<=850 and 650<=y<=935}
            others={single.compact(v['operator']).casefold() for v in maps.values() if v!=just_left_archive}
            others.update(n.casefold() for n in aliases.get('__operator_names__',set())
                          if n!=single.compact(just_left_archive['operator']))
            others.update(n for k,ns in aliases.items() if k in maps and maps[k]!=just_left_archive for n in ns)
            prompt=any(any(s in single.compact(t) for s in ('是否','确定','确认','取消')) for t,x,y in rows)
            known_profile=(not prompt and not (name_tokens & others) and return_page(rows)=='profile')
        if not (known_detail or known_archive or known_profile):
            return dict(target=None,evidence=proof,reason='paradox_return_scene_unverified')
        if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:
            raise ValueError('设备或队列已换手')
        expected=target or archived or profile or just_left_archive
        just_left_archive=archived if known_archive else None
        if known_detail:app.back()
        else:app.tap(*getattr(app,'POS_BACK',(70,60)))
        app.wait(1.6)
        frame=app.shot('paradox_batch_dispatch_roster');rows=app.ocr(frame);proof.append(str(frame))
    else:
        return dict(target=None,evidence=proof,reason='paradox_return_limit_unverified')
    return dict(rows=rows,evidence=proof,status='home' if is_home(rows) else 'roster')


def fast_pending(app,maps,excluded):
    """Prefer live pending sort cards; this is not a whole-roster coverage claim."""
    from operator_home_labels_v1 import is_home
    returned=return_to_roster(app,maps,excluded=excluded)
    if returned.get('reason'):return returned
    rows=returned['rows'];proof=returned['evidence']
    if not (is_home(rows) or single.sorted_roster(rows) or single.custom_sort_entry(rows)):
        return dict(target=None,evidence=proof)
    choice=single.discover_one(app,maps,exclude=excluded,initial_rows=rows)
    proof.extend(choice['evidence'])
    detail=choice.pop('detail_rows',None)
    if choice.get('target'):
        state=detail_state(detail,choice['target']) if detail is not None else 'unknown'
        if state in ('unknown','wrong_detail'):
            frame=app.shot('paradox_batch_pending_detail');proof.append(str(frame))
            state=detail_state(app.ocr(frame),choice['target'])
        return dict(target=choice['target'],state=state,evidence=proof)
    return dict(choice,evidence=proof)


def retained_clear_rows(previous,account,maps):
    """Partial batches retain proven individual effects, never the batch status."""
    stages={}
    def valid(target,native,evidence):
        return (isinstance(target,dict) and maps.get(target.get('stage'))==target
                and isinstance(native,dict) and native.get('kind')=='paradox'
                and native.get('status')=='native_completed_effect_pending'
                and native.get('timed_out') is not True and bool(native.get('callbacks')) and bool(evidence))
    for result in previous.values():
        data=result.data
        if not account or data.get('account')!=account:continue
        for row in [*data.get('clears',[]),*data.get('retained_clear_evidence',[])]:
            if isinstance(row,dict) and row.get('verified') is True and valid(
                    row.get('target'),row.get('native'),row.get('evidence')):
                stages[row['target']['stage']]=row
        if result.status=='succeeded' and valid(data.get('target'),data.get('native'),result.evidence):
            stages[data['target']['stage']]=dict(target=data['target'],native=data['native'],
                                               verified=True,evidence=data.get('clear_evidence') or list(result.evidence))
    return stages


def retained_clears(previous,account,maps):
    return set(retained_clear_rows(previous,account,maps))


def _native_key(native):
    """Native taskid is local to a transport, never a cross-run identity by itself."""
    callback=native.get('callbacks');taskid=native.get('taskid')
    if not isinstance(callback,(str,Path)) or type(taskid) is not int or taskid<=0:return None
    try:return (taskid,sha256(Path(callback).read_bytes()).hexdigest())
    except OSError:return None


def retained_attempts(previous,account,maps):
    """Replay proof, not status labels; the same native log is one battle."""
    losses={};unresolved={};settled_ids=set()
    for result in previous.values():
        data=result.data
        if not account or data.get('account')!=account:continue
        rows=[(r,False) for k in ('losses','skipped') for r in data.get(k,[])]
        rows.extend((r,True) for k in ('unknown','unresolved_attempts') for r in data.get(k,[]))
        if isinstance(data.get('in_flight'),dict):rows.append((data['in_flight'],True))
        if data.get('target') and data.get('native') and 'cleared_count' not in data:
            rows.append((data,result.status!='succeeded'))  # legacy standalone receipt
        for row,may_need_reconciliation in rows:
            if not isinstance(row,dict):continue
            target=row.get('target');job=row.get('job') or {};native=row.get('native') or {}
            if (not isinstance(target,dict) or maps.get(target.get('stage'))!=target
                    or not isinstance(job,dict) or not isinstance(native,dict)
                    or job.get('stage')!=target['stage']):continue
            stage=target['stage'];key=_native_key(native);outcome=single.native_outcome(native)
            if key and outcome['status']=='native_failed':
                losses.setdefault(stage,{})[key]=dict(target=target,job=job,native=native,native_outcome=outcome,
                    reason='verified_native_loss',evidence=outcome['evidence'],attempt_id=row.get('attempt_id'))
                if row.get('attempt_id'):settled_ids.add((stage,row['attempt_id']))
            elif may_need_reconciliation or row.get('reason') in ('verified_native_loss','native_failed',
                                                                  'previous_native_failed_no_retry'):
                ident=key or (row.get('attempt_id'),native.get('callbacks'))
                unresolved.setdefault(stage,{})[ident]=dict(row,reason='previous_native_effect_unverified')
    checked={stage:list(rows.values()) for stage,rows in losses.items()}
    pending={stage:list(rows.values()) for stage,rows in unresolved.items()}
    for stage,rows in unresolved.items():
        pending[stage]=[r for key,r in rows.items() if key not in losses.get(stage,{})
                        and (stage,r.get('attempt_id')) not in settled_ids]
    return checked,{stage:rows for stage,rows in pending.items() if rows}


def retained_failures(previous,account,maps):
    return retained_attempts(previous,account,maps)[0]


def previous_receipts(session,previous,current):
    """Reuse actual module receipts, including earlier receiver goal hosts.

    Private harnesses pass their explicit source receipts in ``previous``. The
    public host's default ``outputs/goal-*/modules`` directories are a bounded
    source of the same receipts; no general outputs scan or secondary ledger.
    """
    module_dir=Path(session.output).resolve();paths=set(module_dir.glob('paradox_*/receipt.json'))
    base=getattr(session.app,'BASE',None)
    if base and module_dir.name=='modules':
        outputs=(Path(base)/'outputs').resolve()
        if module_dir.is_relative_to(outputs):
            paths.update(outputs.glob('goal-*/modules/paradox_*/receipt.json'))
            paths.update(module_dir.parent.parent.glob('*/modules/paradox_*/receipt.json'))
    records=dict(previous)
    for path in sorted(paths):
        if path.resolve()==current.resolve():continue
        try:packet=json.loads(path.read_text('utf-8-sig'))
        except (OSError,ValueError):continue
        if not isinstance(packet,dict) or not isinstance(packet.get('data'),dict):continue
        status=packet.get('status');evidence=packet.get('evidence')
        proofs=tuple(evidence) if isinstance(evidence,list) else ()
        if not isinstance(status,str) or status not in STATUSES or status=='succeeded' and not proofs:status='unknown'
        records[str(path)]=Result(status,'previous_paradox_module_receipt',proofs,packet['data'])
    return records


def update_budget(data,stage,losses):
    data.setdefault('retry_budget',{})[stage]=dict(verified_losses=len(losses),
        max_verified_losses=MAX_VERIFIED_LOSSES,remaining=max(0,MAX_VERIFIED_LOSSES-len(losses)))


def retain_settlement(frame,attempt):
    """Archive the verified frame itself, not just a path into the OCR cache."""
    import io
    from PIL import Image
    try:
        raw=Path(frame).read_bytes()
        if not 0<len(raw)<=24*1024*1024:return None
        with Image.open(io.BytesIO(raw)) as im:
            if im.format!='PNG' or min(im.size)<320:return None
            im.verify()
        path=Path(attempt)/'settlement.png';path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists() and path.read_bytes()!=raw:return None
        if not path.exists():
            tmp=path.with_suffix('.tmp');tmp.write_bytes(raw);tmp.replace(path)
        return str(path),sha256(raw).hexdigest()
    except (OSError,ValueError,TypeError):return None


def run_pending_attempts(app,target,out,boundary,data,proof,persist,*,job=None,tag='paradox_batch'):
    """One exact target, creating a new task only after a proved previous loss."""
    stage=target['stage'];losses=[r for r in data['losses'] if r['target']['stage']==stage]
    blocked={r['target']['stage'] for r in data.get('unresolved_attempts',[])}
    update_budget(data,stage,losses)
    if stage in blocked:return 'previous_native_effect_unverified',None
    while len(losses)<MAX_VERIFIED_LOSSES:
        timeout=min(540,boundary.remaining());attempt=out/f'attempt_{len(losses)+1:02d}'
        if job is None:
            selection={'losses':losses} if losses else {}
            job=single.find_job(target,attempt/'jobs',app._fetch_prts_json,**selection)
        if not job:return 'no_exact_job',None
        entry=dict(target=target,job=job,verified=False,attempt_id=uuid4().hex,
                   attempt_index=len(losses)+1)
        data['target']=target;data['job']=job
        data.pop('native',None);data.pop('native_outcome',None)
        with submission_journal(app,data,entry,persist):
            native=single.start_selected(app,target,job['file'],attempt/'native',timeout=timeout,
                                         remaining=boundary.remaining)
        data.pop('before_submission',None);data['in_flight']=entry;entry['native']=native
        data['native']=native
        if native.get('callbacks'):proof.append(native['callbacks'])
        outcome=single.native_outcome(native);entry['native_outcome']=outcome;data['native_outcome']=outcome
        if outcome['status']=='native_failed':
            if _native_key(native) in {_native_key(r['native']) for r in losses}:
                persist();return 'native_attempt_identity_repeated',entry
            entry.update(reason='verified_native_loss',evidence=outcome['evidence'])
            losses.append(entry);data['losses'].append(entry);data.pop('in_flight',None)
            update_budget(data,stage,losses);persist()  # retained even if return/UI fails
            if len(losses)>=MAX_VERIFIED_LOSSES:return 'verified_loss_budget_exhausted',entry
            for poll in range(3):
                frame=app.shot(tag+'_loss_return');proof.append(str(frame))
                state=detail_state(app.ocr(frame),target)
                if state=='pending':break
                if state=='completed' or poll==2:return 'native_failed_return_scene_unverified',entry
                app.wait(.8)
            job=None;continue
        persist()
        frame=app.shot(tag+'_settlement');proof.append(str(frame));rows=app.ocr(frame)
        if not single.clear_verified(native,target,rows) or detail_state(rows,target)!='completed':
            return 'settlement_unverified',entry
        kept=retain_settlement(frame,attempt)
        if not kept:return 'settlement_archive_unverified',entry
        proof.append(kept[0]);entry.update(verified=True,evidence=kept[0],evidence_sha256=kept[1]);data.pop('in_flight',None)
        data['clear_evidence']=kept[0]
        return 'cleared',entry
    return 'verified_loss_budget_exhausted',None


def sample_identity(app,maps):
    """UID proof only: never run OperBox just to take a bounded sample.

    A current owner/client/device-bound observation can carry identity between
    cards. Historical receipt UIDs, cached operator levels and other owners do not.
    """
    from operator_home_labels_v1 import is_home,observe_account
    owner=app._RUN_MUTEX_HANDLE;client=getattr(app,'PKG',None);device=getattr(app,'DEVICE',None)
    for cached in (getattr(app,'_paradox_identity',None),getattr(app,'_receiver_box_shortlist',None)):
        if not cached or len(cached)!=5:continue
        if cached[:3]!=(owner,client,device) or not owner or not client or not device:continue
        if not 0<=time.monotonic()-cached[3]<1800:continue
        packet=cached[4];account=packet.get('account') or {};frames=evidence_paths(packet.get('identity_evidence'))
        if account.get('client')==client and re.fullmatch(r'\d{6,12}',str(account.get('uid',''))) and len(set(frames))>=2:
            return dict(account=account,identity_evidence=frames,source='same_owner_client_device_uid_proof')
    proof=[];aliases=return_aliases(app,maps)
    for _ in range(5):
        frame=app.shot('paradox_sample_identity_scene');proof.append(str(frame));rows=app.ocr(frame)
        if is_home(rows):
            account,frames=observe_account(app)
            if not account or account.get('client')!=client or len(set(frames))<2:
                return dict(reason='current_home_uid_unverified',evidence=proof)
            packet=dict(account=account,identity_evidence=frames,source='current_home_uid_two_frames')
            app._paradox_identity=(owner,client,device,time.monotonic(),packet)
            return packet
        learn_archive_alias(rows,maps,aliases)
        target=single.detail_target(rows,maps);archived=archive_target(rows,maps,aliases)
        if single.paradox_roster(rows) or archived or profile_target(rows,maps,aliases):
            if app._RUN_MUTEX_HANDLE!=owner or app._maa_task_queue_running() is not False:
                return dict(reason='sample_identity_owner_or_queue_changed',evidence=proof)
            app.tap(*getattr(app,'POS_BACK',(70,60)));app.wait(1)
        elif target and detail_state(rows,target) in ('pending','completed','locked'):
            if app._RUN_MUTEX_HANDLE!=owner or app._maa_task_queue_running() is not False:
                return dict(reason='sample_identity_owner_or_queue_changed',evidence=proof)
            app.back();app.wait(1)
        else:
            return dict(reason='sample_identity_unknown_scene_preserved',evidence=proof)
    return dict(reason='sample_identity_return_limit',evidence=proof)


def full_coverage(app,box,maps,accounted,now):
    """A stale installed mem catalogue cannot certify the game's whole account."""
    from module_inventory_v1 import load_game_table
    table,source=load_game_table(app,'handbook_info_table.json')
    stages=table.get('handbookStageData')
    if not isinstance(stages,dict) or not stages:raise ValueError('public_handbook_stage_data_missing')
    owned={r['id'] for r in box.get('own_opers',[]) if r.get('own') is True and r.get('id')}
    expected=set();invalid=[]
    for key,row in stages.items():
        if not isinstance(row,dict) or row.get('charId') not in owned:continue
        release=row.get('stageGetTime');stage=row.get('stageId')
        if type(release) not in (int,float) or release<=0:
            invalid.append(str(key));continue
        if release>now:continue
        if not isinstance(stage,str) or not re.fullmatch(r'mem_\w+_\d+',stage):
            invalid.append(str(key));continue
        expected.add(stage)
    missing=sorted(expected-set(accounted));unadapted=sorted(expected-set(maps))
    return dict(source=source,released_owned_stage_count=len(expected),
                missing_stages=missing,unadapted_stages=unadapted,invalid_owned_rows=invalid,
                complete=not missing and not invalid)


def batch_module(session,inputs,context,previous,operation):
    """Public handler; scope=all[,max_clears=3], default remains one clear.

    No environment lifecycle, daily tail, resource farming or global account
    policy is added here. The caller owns cleanup and durable step receipts.
    """
    if not inputs:return single.one_module(session,{},context,previous,operation)
    limit=options(inputs);retry_stage=inputs.get('retry_stage')
    boundary=Boundary(session,context);app=session.app
    out=Path(session.output)/('paradox_batch_'+uuid4().hex);out.mkdir(parents=True)
    previous=previous_receipts(session,previous,out/'receipt.json')
    proof=[str(out/'receipt.json')];clears=[];skipped=[];unknown=[];inspected=[];issues=[]
    data=dict(scope=inputs.get('scope','one'),source_sha256=SOURCE_SHA256,max_clears=limit,clears=clears,skipped=skipped,losses=[],
              unknown=unknown,inspected=inspected,all_clear_verified=False,
              coverage=dict(scope='owned_paradox_in_installed_catalogue',complete=False,issues=issues))
    def persist(status='running'):
        from ark_host.cooperation_v1 import atomic_json
        atomic_json(out/'receipt.json',dict(status=status,data=data,evidence=proof))
    def finish(reason,status='partial'):
        data['stop_reason']=reason;data['cleared_count']=len(clears)
        if data.get('in_flight') or reason in ('settlement_unverified','settlement_archive_unverified','native_effect_unverified'):
            data['next']='reconcile_effect'
        elif reason in ('detail_or_navigation_unverified','pending_card_detail_unverified'):
            data['next']='recover_current_page'
        elif (unknown or data.get('deferred_before_submission')) and all(r.get('next')=='continue_independent'
                for r in unknown+data.get('deferred_before_submission',[])):
            data['next']='continue_independent'
        persist(status)
        return Result(status,'悖论真实新增通过 '+str(len(clears))+' 名；'+reason,tuple(proof),data)
    prior=set()
    try:
        with boundary.guarded_inputs():
            from receiver_box_v1 import fresh_box
            maps=single.catalogue(app._maa_install_root())
            box=None
            if limit is not None:
                identity=sample_identity(app,maps)
                proof.extend(evidence_paths(identity.get('identity_evidence')))
                proof.extend(evidence_paths(identity.get('evidence')))
                if not identity.get('account'):
                    data['identity']=identity;return finish('sample_account_identity_unverified')
                data['identity']=identity;account=identity['account']
                data['coverage']['source']='live_pending_cards_no_operbox'
            else:
                box=fresh_box(app,out/'box',timeout=min(360,boundary.remaining()))
                account=box.get('account')
                proof.extend(evidence_paths(box.get('identity_evidence')));proof.extend(evidence_paths(box.get('evidence')))
                data['coverage']['source']='fresh_complete_operbox'
            data['account']=account
            if not account:return finish('current_account_unverified')
            old_clears=retained_clear_rows(previous,account,maps);prior=set(old_clears)
            data['retained_clear_evidence']=list(old_clears.values())
            data['retained_clear_stages']=sorted(prior)
            data['retained_clear_count']=len(prior)
            data['max_clears_semantics']='new_clears_in_this_call_not_including_retained'
            failed_before,unresolved_before=retained_attempts(previous,account,maps)
            data['losses']=[row for rows in failed_before.values() for row in rows]
            data['unresolved_attempts']=[row for rows in unresolved_before.values() for row in rows]
            data['retained_native_failed_stages']=sorted(failed_before)
            for stage,losses in failed_before.items():update_budget(data,stage,losses)
            exhausted={stage for stage,losses in failed_before.items() if len(losses)>=MAX_VERIFIED_LOSSES}
            blocked=set(unresolved_before)-prior
            pending=None
            if box is not None:
                targets,inventory_issues=owned_targets(app._maa_install_root(),maps,box)
                issues.extend(inventory_issues);data['coverage']['expected']=len(targets)
                pending={item['target']['stage']:item for item in targets}
            persist()
            for stage in prior:
                if pending is not None:pending.pop(stage,None)
                skipped.append(dict(target=maps[stage],reason='previous_verified_clear'))
            for stage in (exhausted|blocked)-prior:
                if pending is not None:pending.pop(stage,None)
                skipped.append(dict(target=maps[stage],reason='previous_native_effect_unverified'
                                    if stage in blocked else 'verified_loss_budget_exhausted'))
            excluded=prior|exhausted|blocked;index=0;fast_enabled=True
            if retry_stage:
                data['retry_stage']=retry_stage
                target=maps.get(retry_stage)
                if not target:return finish('retry_stage_not_in_current_catalogue')
                if retry_stage in prior:return finish('previous_verified_clear','succeeded')
                if retry_stage in blocked:return finish('previous_native_effect_unverified')
                if retry_stage in exhausted:return finish('verified_loss_budget_exhausted')
                if retry_stage not in failed_before:return finish('retry_stage_prior_loss_unverified')
                # Same account, exact requested stage only: no alternative
                # target, no OperBox refresh or training/spending path.
                chars=json.loads((Path(app._maa_install_root())/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
                candidates={ROLES.get(r.get('profession')) for k,r in chars.items()
                            if re.fullmatch(r'char_\d+_\w+',k) and r.get('name')==target['operator']}
                if len(candidates)!=1 or None in candidates:return finish('retry_stage_operator_role_unverified')
                pending={retry_stage:dict(target=target,role=next(iter(candidates)))}
            while pending is None or pending:
                boundary.remaining()
                fast=dict(target=None,evidence=[]) if retry_stage or not fast_enabled else fast_pending(app,maps,excluded)
                proof.extend(fast['evidence']);fast_target=fast.get('target')
                if fast_target:
                    item=(dict(target=fast_target) if pending is None else pending.pop(fast_target['stage'],None))
                    if (item is None or maps.get(fast_target.get('stage'))!=fast_target
                            or fast_target['stage'] in excluded):
                        unknown.append(dict(target=fast_target,reason='pending_card_not_owned_or_duplicate'))
                        return finish('pending_ownership_or_duplicate_unverified')
                    target=item['target'];row=fast
                else:
                    if fast.get('point') or fast.get('reason') in ('excluded_return_unverified',
                            'paradox_return_scene_unverified','paradox_return_limit_unverified'):
                        if inputs.get('scope')=='all' and not retry_stage:
                            from operator_batch_recovery_v1 import operator_anchor
                            anchor=operator_anchor(app,boundary.remaining)
                            proof.extend(anchor['evidence'])
                            if anchor['verified']:
                                fast_enabled=False;data['fast_path_deferred']='use_named_box_candidates';persist();continue
                        unknown.append(dict(reason='pending_card_detail_unverified'))
                        return finish('pending_card_detail_unverified')
                    if pending is None:
                        # Only now is a complete ownership scan useful. UID must
                        # remain the same as the live-card sample's account.
                        box=fresh_box(app,out/'box_fallback',timeout=min(360,boundary.remaining()))
                        proof.extend(evidence_paths(box.get('identity_evidence')));proof.extend(evidence_paths(box.get('evidence')))
                        if box.get('account')!=account:return finish('fallback_account_changed')
                        targets,inventory_issues=owned_targets(app._maa_install_root(),maps,box)
                        issues.extend(inventory_issues);data['coverage'].update(source='operbox_second_level_fallback',expected=len(targets))
                        pending={item['target']['stage']:item for item in targets if item['target']['stage'] not in excluded}
                        persist();continue
                    _,item=pending.popitem();target=item['target']
                    row=inspect_target(app,target,item['role'],out/f'{index:03d}',boundary)
                excluded.add(target['stage']);index+=1
                proof.extend(row['evidence']);inspected.append(dict(row,target=target))
                persist()
                state=row['state']
                if state in ('completed','locked'):
                    skipped.append(dict(target=target,reason=state))
                    if retry_stage:return finish('already_completed_no_combat' if state=='completed' else 'retry_stage_locked',
                                                 'succeeded' if state=='completed' else 'partial')
                    continue
                if state!='pending':
                    unknown.append(dict(target=target,reason=state))
                    # A navigation/identity error leaves an unknown scene: do not
                    # start the next locator or blindly call home again.
                    if (not retry_stage and inputs.get('scope')=='all' and
                            (row.get('recoverable') or state in ('locator_unverified','profile_identity_unverified','wrong_detail','unknown'))):
                        from operator_batch_recovery_v1 import operator_anchor
                        anchor=operator_anchor(app,boundary.remaining)
                        proof.extend(anchor['evidence'])
                        unknown[-1].update(before_action=True,anchor=anchor,next='continue_independent' if anchor['verified'] else 'recover_current_page')
                        persist()
                        if anchor['verified']:
                            fast_enabled=False;continue
                    return finish('detail_or_navigation_unverified')
                try:
                    reason,entry=run_pending_attempts(app,target,out/f'{index:03d}',boundary,data,proof,persist)
                except single.BeforeSubmissionError as exc:
                    if data.get('in_flight'):return finish('native_effect_unverified')
                    if retry_stage or inputs.get('scope')!='all':raise
                    from operator_batch_recovery_v1 import operator_anchor
                    anchor=operator_anchor(app,boundary.remaining);proof.extend(anchor['evidence'])
                    data['before_submission']=dict(data.get('before_submission',{}),reason=str(exc))
                    data.setdefault('deferred_before_submission',[]).append(dict(target=target,reason=str(exc),before_action=True,
                        anchor=anchor,next='continue_independent' if anchor['verified'] else 'recover_current_page'))
                    persist()
                    if anchor['verified']:fast_enabled=False;continue
                    data['next']='recover_current_page';return finish('before_submission')
                if reason in ('no_exact_job','verified_loss_budget_exhausted','previous_native_effect_unverified'):
                    skipped.append(dict(target=target,reason=reason));persist()
                    if inputs.get('scope','one')=='one':return finish(reason)
                    continue
                if reason!='cleared':
                    unknown.append(dict(entry or dict(target=target),reason=reason))
                    return finish(reason)
                clears.append(entry);prior.add(target['stage'])
                persist()
                if limit is not None and len(clears)>=limit:
                    return finish('requested_clear_limit_reached','succeeded')
            complete=box is not None and not issues and not unknown and not data.get('deferred_before_submission')
            if complete:
                accounted={row['target']['stage'] for row in inspected
                           if row.get('state') in ('pending','completed','locked')}|prior
                try:
                    public=full_coverage(app,box,maps,accounted,session.now().timestamp())
                    data['coverage']['public_handbook']=public
                    complete=public['complete']
                except Exception as exc:
                    issues.append('public_paradox_coverage_unverified:'+str(exc));complete=False
            data['coverage']['complete']=complete
            unresolved=any(row['reason'] in ('no_exact_job','verified_loss_budget_exhausted',
                                            'previous_native_effect_unverified') for row in skipped)
            data['all_clear_verified']=complete and not unresolved
            return finish('all_owned_supported_paradoxes_accounted' if data['all_clear_verified']
                          else 'coverage_or_jobs_incomplete',
                          'succeeded' if data['all_clear_verified'] else 'partial')
    except single.BeforeSubmissionError as exc:
        data['before_submission']=dict(data.pop('in_flight',data.get('before_submission',{})),reason=str(exc))
        return finish('before_submission')
    except TimeoutError as exc:
        return finish(str(exc))
    except Exception as exc:
        unknown.append(dict(reason=type(exc).__name__+': '+str(exc)))
        return finish('batch_exception_effect_requires_review','unknown' if data.get('in_flight') else 'partial')


def named_requirement(table,char_id,target,now):
    """Parse only the released operator's actual Handbook stage unlock rule.

    Additional rule types/AND-OR semantics are intentionally unresolved, not
    silently discarded. Paradox thresholds are unrelated to module thresholds.
    """
    stages=table.get('handbookStageData')
    if not isinstance(stages,dict):raise ValueError('handbookStageData_missing')
    found=[row for row in stages.values() if isinstance(row,dict) and row.get('charId')==char_id]
    if len(found)!=1:raise ValueError('named_paradox_stage_not_unique')
    row=found[0]
    if row.get('stageId')!=target['stage'] or single.compact(row.get('name'))!=single.compact(target['title']):
        raise ValueError('handbook_and_native_stage_mismatch')
    release=row.get('stageGetTime')
    if type(release) not in (int,float) or not 0<release<=now:
        raise ValueError('named_paradox_release_unverified_or_future')
    rules=row.get('unlockParam')
    if not isinstance(rules,list) or len(rules)!=1 or not isinstance(rules[0],dict):
        raise ValueError('paradox_multiple_or_unknown_unlock_conditions')
    rule=rules[0]
    if (rule.get('unlockType')!='AWAKE' or rule.get('unlockParam3') not in (None,'')
            or not re.fullmatch(r'[012]',str(rule.get('unlockParam1')))
            or not re.fullmatch(r'[1-9][0-9]?',str(rule.get('unlockParam2')))):
        raise ValueError('paradox_unlock_condition_unresolved')
    elite,level=int(rule['unlockParam1']),int(rule['unlockParam2'])
    if level>90:raise ValueError('paradox_unlock_level_out_of_range')
    return dict(stage=target['stage'],stage_get_time=release,required_elite=elite,
                required_level=level,unlock_param=rules)


def named_module(session,inputs,context,previous,operation):
    """One explicitly named owned operator: prepare only its Paradox threshold.

    This separate resource-consuming goal does not alter batch/default behavior.
    Unknown rules, unknown UI, completed stages and missing exact jobs do not
    authorize leveling. Preparation success is not a Paradox-clear result.
    """
    if (set(inputs)-{'operator','prepare'} or not isinstance(inputs.get('operator'),str)
            or not inputs['operator'].strip() or inputs.get('prepare',True) is not True):
        return Result('blocked','点名悖论需要唯一 operator 和 prepare=true')
    name=inputs['operator'].strip();app=session.app;boundary=Boundary(session,context)
    out=Path(session.output)/('paradox_named_'+uuid4().hex);out.mkdir(parents=True)
    previous=previous_receipts(session,previous,out/'receipt.json')
    proof=[str(out/'receipt.json')]
    data=dict(operator=name,prepare=True,prepared=False,verified=False,cleared_count=0,losses=[])
    def persist(status='running'):
        from ark_host.cooperation_v1 import atomic_json
        atomic_json(out/'receipt.json',dict(status=status,data=data,evidence=proof))
    def finish(reason,status='partial'):
        data['stop_reason']=reason;persist(status)
        return Result(status,name+' 悖论：'+reason,tuple(proof),data)
    try:
        with boundary.guarded_inputs():
            from receiver_box_v1 import fresh_box
            from module_inventory_v1 import load_game_table
            box=fresh_box(app,out/'box',timeout=min(360,boundary.remaining()))
            proof.extend(evidence_paths(box.get('identity_evidence')));proof.extend(evidence_paths(box.get('evidence')))
            account=box.get('account');data['account']=account
            if not account or not box.get('identity_evidence') or not box.get('evidence'):
                return finish('current_account_unverified')
            owned=[row for row in box.get('own_opers',[]) if isinstance(row,dict)
                   and row.get('name')==name and row.get('own') is True]
            if len(owned)!=1:return finish('named_operator_not_uniquely_owned')
            actual=owned[0];data['before']=actual
            if (type(actual.get('elite')) is not int or actual['elite'] not in (0,1,2)
                    or type(actual.get('level')) is not int or not 1<=actual['level']<=90):
                return finish('owned_level_unverified')
            maps=single.catalogue(app._maa_install_root())
            candidates=[t for t in maps.values() if t['operator']==name]
            if len(candidates)!=1:return finish('native_paradox_stage_not_unique')
            target=candidates[0];data['target']=target
            old_clears=retained_clear_rows(previous,account,maps)
            data['retained_clear_evidence']=list(old_clears.values())
            if target['stage'] in old_clears:
                data['already_completed']=True
                return finish('previous_verified_clear','succeeded')
            failed_before,unresolved_before=retained_attempts(previous,account,maps)
            data['losses']=[row for rows in failed_before.values() for row in rows]
            data['unresolved_attempts']=[row for rows in unresolved_before.values() for row in rows]
            losses=failed_before.get(target['stage'],[]);update_budget(data,target['stage'],losses)
            chars=json.loads((Path(app._maa_install_root())/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
            char=chars.get(actual.get('id')) or {}
            role=ROLES.get(char.get('profession'))
            if char.get('name')!=name or not role:return finish('named_operator_role_unverified')
            table,source=load_game_table(app,'handbook_info_table.json');data['requirement_source']=source
            requirement=named_requirement(table,actual['id'],target,session.now().timestamp())
            data['requirement']=requirement;persist()
            elite,level=requirement['required_elite'],requirement['required_level']
            # A fresh real completed page wins over any planned development.
            observed=inspect_target(app,target,role,out/'before_detail',boundary)
            data['before_detail']=observed;proof.extend(observed['evidence']);persist()
            if observed['state']=='completed':
                data['already_completed']=True
                return finish('already_completed_no_development_or_combat','succeeded')
            if unresolved_before.get(target['stage']):return finish('previous_native_effect_unverified')
            if len(losses)>=MAX_VERIFIED_LOSSES:return finish('verified_loss_budget_exhausted')
            below=actual['elite']<elite or actual['elite']==elite and actual['level']<level
            if observed['state']=='pending' and below:
                return finish('public_threshold_and_live_unlock_conflict')
            profile_locked=(below and observed.get('scene_kind')=='same_operator_profile')
            if profile_locked:data['lock_evidence']='fresh_box_below_unique_awake_and_same_operator_profile'
            if observed['state'] not in ('pending','locked') and not profile_locked:
                return finish('preparation_current_scene_or_completion_unverified')
            # Resolve usable same-map work before any resource investment.
            job=single.find_job(target,out/'jobs',app._fetch_prts_json,**({'losses':losses} if losses else {}));data['job']=job
            if not job:return finish('no_exact_job_no_development')
            if below:
                from operator_threshold_v1 import ensure_threshold,authorization_for_goal
                boundary.remaining()
                spend_scope=authorization_for_goal(account,actual['id'],role,elite,level,
                    purpose='paradox_prerequisite',source='paradox --operator --prepare: '+target['stage'])
                data['spend_authorization']=spend_scope
                data['preparation_in_flight']=True;persist()
                prep=ensure_threshold(app,name,role,elite,level,out/'threshold',
                                      expected_account=account,remaining=boundary.remaining,spend_authorization=spend_scope)
                data['preparation']=prep;data.pop('preparation_in_flight',None);persist()
                after=(prep.get('after') or {});operator=after.get('operator') or {}
                if (prep.get('status') not in ('threshold_verified','already_at_threshold')
                        or after.get('account')!=account or not after.get('identity_evidence') or not after.get('evidence')
                        or operator.get('id')!=actual['id'] or operator.get('name')!=name or operator.get('own') is not True
                        or type(operator.get('elite')) is not int or type(operator.get('level')) is not int
                        or not (operator['elite']>elite or operator['elite']==elite and operator['level']>=level)):
                    uncertain=('needs_readback' in str(prep.get('status',''))
                               or any(s.get('outcome') in ('pending','armed','submitted')
                                      for s in prep.get('submissions',[]) if isinstance(s,dict)))
                    return finish('threshold_preparation_not_verified','unknown' if uncertain else 'partial')
                data['prepared']=True;data['after']=after
                proof.extend(evidence_paths(after.get('identity_evidence')));proof.extend(evidence_paths(after.get('evidence')))
                observed=inspect_target(app,target,role,out/'after_detail',boundary)
                proof.extend(observed['evidence']);data['after_detail']=observed;persist()
            if observed['state']=='completed':
                data['already_completed']=True
                return finish('completed_on_fresh_read_no_combat','succeeded')
            if observed['state']!='pending':return finish('same_operator_stage_not_pending_after_preparation')
            reason,entry=run_pending_attempts(app,target,out,boundary,data,proof,persist,job=job,tag='paradox_named')
            if reason!='cleared':return finish(reason)
            data.update(verified=True,cleared_count=1)
            return finish('named_paradox_completed','succeeded')
    except single.BeforeSubmissionError as exc:
        data['before_submission']=dict(data.pop('in_flight',data.get('before_submission',{})),reason=str(exc))
        return finish('before_submission')
    except Exception as exc:
        data['error']=type(exc).__name__+': '+str(exc)
        return finish('named_paradox_requires_review',
                      'unknown' if data.get('in_flight') or data.get('preparation_in_flight') else 'partial')
