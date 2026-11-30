"""Reconcile a submitted event action after the observer has returned. No game inputs."""
import argparse,json,re,sys
from datetime import datetime
from hashlib import sha256
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ark_host.cooperation_v1 import atomic_json,read_message
from event_toolbox_gui_v1 import consume_log


def file_ocr(path):
    from local_ocr_v6_small_v3 import reader
    with reader() as engine:rows,_=engine(str(path))
    return [(text,int((box[0][0]+box[2][0])/2),int((box[0][1]+box[2][1])/2)) for box,text,_ in rows or ()]




def reconcile(folder,logs,after=None):
    folder=Path(folder).resolve();folder.relative_to((ROOT/'outputs/daily_event_extras').resolve())
    journal=folder/'action.json';row=read_message(journal)
    if not row.get('submitted') or not row.get('native_started') or not row.get('taskid') or not row.get('gui_pid'):
        raise ValueError('missing original submitted task identity; do not resubmit')
    before=Path(row['before']).resolve(strict=True);before.relative_to(folder)
    earliest=datetime.fromtimestamp(before.stat().st_mtime).timestamp()-1
    state={};terminal_ts=None
    for file in logs:
        with Path(file).open(encoding='utf8',errors='replace') as f:
            for line in f:
                if f"[Px{row['gui_pid']}]" not in line:continue
                if 'Assistant::append_task Custom' not in line and 'append_callback | ' not in line:continue
                m=re.match(r'^\[([\d: .-]+)\]',line)
                if not m:continue
                stamp=datetime.fromisoformat(m[1]).timestamp()
                if stamp<earliest:continue
                consume_log(state,line,row['gui_pid'],row['node'])
                if state.get('taskid') not in (None,row['taskid']):raise ValueError('different GUI task id')
                if state.get('native_return'):terminal_ts=stamp;break
        if terminal_ts is not None:break
    logical=state.get('rebuild') or {}
    if terminal_ts is None:return dict(status='still_pending',progress=state.get('node_counts',{}),current_area=logical.get('area'),
                                       nonqualifying_passes=logical.get('nonqualifying_passes'))
    row.update(state,native_started=True)
    if after:
        shot=Path(after).resolve(strict=True);shot.relative_to(folder)
        if shot==before or shot.stat().st_mtime<terminal_ts:raise ValueError('not a fresh post-settlement frame')
        from PIL import Image
        with Image.open(shot) as im:
            if im.format!='PNG':raise ValueError('expected PNG')
            im.verify()
        row['after']=str(shot)
    row['status']='gui_returned_effect_pending'
    atomic_json(journal,row)
    return row


def save_region_facts(plan_path,task,facts):
    """Merge independent real region receipts for this account and reset period."""
    plan_path=Path(plan_path).resolve();packet=read_message(plan_path)
    scope=task['progress_key'];base=plan_path.parent.parent
    expected=(task.get('game_page') or {}).get('required_scores') or {}
    if not expected or not facts or not set(facts)<=set(expected):raise ValueError('unknown region')
    dst=base/'region_progress'/(scope+'.json');book=read_message(dst)
    if dst.exists() and (book.get('progress_key')!=scope or book.get('account_scope')!=packet['account_scope']):
        raise ValueError('preserve conflicting account progress')
    rows=book.setdefault('regions',{})
    for title,proof in facts.items():
        if proof.get('reward_verified') is not True or proof.get('minimum_met')!=expected[title]:
            raise ValueError('unknown first reward or threshold')
        rows.setdefault(title,dict(proof,run_id=packet['run_id']))
    book.update(progress_key=scope,account_scope=packet['account_scope'],event=packet['event'],
                remaining=[title for title in expected if title not in rows])
    atomic_json(dst,book)
    if not book['remaining']:
        atomic_json(base/'completed'/(scope+'.json'),dict(progress_key=scope,scope_complete=True,
            run_id=packet['run_id'],region_evidence=str(dst),source='all_distinct_region_rewards'))
    return book


def os_prefix(folder,logs,ocr):
    """Credit a positively identified prefix even if MAA was subsequently stopped.
    This is progress only; a stopped task can never pass the release gate.
    """
    folder=Path(folder).resolve();r=reconcile(folder,logs)
    if r.get('node')!='MiniGame@OS@Begin' or r.get('native_return') not in ('completed','stopped','error'):
        raise ValueError('no settled native task')
    p=folder.parent/'plan.json';packet=read_message(p);t=next(t for t in packet['tasks'] if t['id']==r['node'])
    scores=t['game_page']['required_scores'];names=list(scores)
    words={str(w).strip() for w,_,_ in ocr(r['before'])}
    hits=[name for name in names if name in words]
    if len(hits)!=1:raise ValueError('initial region name not unique')
    c=r.get('node_counts') or {};n=c.get('Obtain',0);start=names.index(hits[0])
    if not n or c.get('CheckAchieved')!=n or start+n>len(names) or c.get('NextStage',0)!=(n if start+n<len(names) else n-1):
        raise ValueError('grant/achieved/advance counts cannot identify a consecutive prefix; do not replay')
    # A completed whole map from the last page also needs the dedicated final-page proof.
    if start+n==len(names):raise ValueError('use final-page readback for the last region')
    return save_region_facts(p,t,{title:dict(reward_verified=True,minimum_met=scores[title],
        evidence=str(folder/'action.json'),observation='MAA fresh grant + achieved + advance',taskid=r['taskid'])
        for title in names[start:start+n]})


def os_completion(folder,logs,after,ocr,install):
    """A fresh remaining suffix + verified prior same-account grants + final achieved frame."""
    from daily_event_toolbox_v1 import key,accept_observed_effect
    import cv2,numpy as np
    folder=Path(folder).resolve();r=reconcile(folder,logs,after)
    if r.get('node')!='MiniGame@OS@Begin' or r.get('native_return')!='completed':raise ValueError('OS GUI chain not completed')
    counts=r.get('node_counts') or {}
    p=folder.parent/'plan.json';plan=read_message(p);tasks=[t for t in plan['tasks'] if t['id']==r['node']]
    if len(tasks)!=1 or plan.get('run_id')!=p.parent.name:raise ValueError('scope mismatch')
    t=tasks[0];scores=t['game_page']['required_scores'];titles=list(scores)
    first=Path(r['before']);last=Path(r['after'])
    initial={key(w) for w,_,_ in ocr(str(first))}
    starts=[i for i,name in enumerate(titles) if key(name) in initial]
    if (len(titles)!=10 or len(starts)!=1 or
        not any(key(titles[-1]) in key(w) for w,_,_ in ocr(str(last)))):raise ValueError('first/last region not verified')
    start=starts[0];fresh=len(titles)-start
    if (counts.get('CheckAchieved',0),counts.get('NextStage',0),counts.get('Obtain',0))!=(fresh,fresh-1,fresh):
        raise ValueError('当前未完区的达标、切换和首奖数量未闭合；不重放')
    prior=read_message(p.parent.parent/'region_progress'/(t['progress_key']+'.json'))
    if start and (prior.get('account_scope')!=plan['account_scope'] or prior.get('progress_key')!=t['progress_key'] or any(
            (old:=prior.get('regions',{}).get(name,{})).get('reward_verified') is not True or old.get('minimum_met')!=scores[name]
            for name in titles[:start])):raise ValueError('缺同一账号本期已领前缀，不能宣称全十区')
    base=Path(install)/'resource';native=read_message(base/'tasks/MiniGame/OS.json')
    roi=native['MiniGame@OS@CheckAchieved']['roi']
    def pixels(f):return cv2.imdecode(np.fromfile(str(f),dtype='uint8'),cv2.IMREAD_COLOR)
    im=cv2.resize(pixels(last),(1280,720));needle=pixels(base/'template/MiniGame/OS/MiniGame@OS@CheckAchieved.png')
    x,y,w,h=roi;score=float(cv2.matchTemplate(im[y:y+h,x:x+w],needle,cv2.TM_CCOEFF_NORMED).max())
    if not .85<=score<=1.00001:raise ValueError('末区已达成模板未核实')
    fact=dict(id=t['id'],progress_key=t['progress_key'],run_id=plan['run_id'],scope_complete=True,status='verified_skip',
              source='official_gui_verified_prefix_and_new_remaining_rewards',retained_regions=start,new_rewards=fresh,node_counts=counts,achieved_score=score,
              evidence=[dict(file=str(f),sha256=sha256(f.read_bytes()).hexdigest()) for f in (first,last)])
    atomic_json(p.parent.parent/'completed'/(t['progress_key']+'.json'),fact)
    evidence=dict(kind='repair_progress',before=start,after=len(titles),all_season_content_verified=True,remaining_total=0,
                  metric='first_reward_regions',native_counts=counts)
    idx=plan['tasks'].index(t)
    accept_observed_effect(p,idx,first,last,evidence)
    plan=read_message(p);rows={r['id']:r for r in plan.get('results',())}
    rows[t['id']]=dict(id=t['id'],status='effect_verified',verified_effect=evidence)
    plan['results']=[rows.get(task['id'],dict(id=task['id'],status='pending')) for task in plan['tasks']]
    plan['status']='effect_verified' if all(r['status'] in ('effect_verified','verified_skip') for r in plan['results']) else 'pending'
    atomic_json(p,plan)
    return fact


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path);p.add_argument('--logs',type=Path,nargs='+',required=True)
    p.add_argument('--after',type=Path)
    p.add_argument('--complete-os',action='store_true',help='用十次首次领奖记录及首末页实图登记本期已完成；不点击')
    p.add_argument('--credit-os-prefix',action='store_true',help='终止的原任务也可凭已获得的逐区奖励登记已核前缀，不算全通')
    p.add_argument('--maa-root',type=Path)
    a=p.parse_args()
    if a.credit_os_prefix:
        result=os_prefix(a.folder,a.logs,file_ocr)
    elif a.complete_os:
        if not a.after or not a.maa_root:p.error('--complete-os requires --after and --maa-root')
        result=os_completion(a.folder,a.logs,a.after,file_ocr,a.maa_root)
    else:result=reconcile(a.folder,a.logs,a.after)
    print(json.dumps(result,ensure_ascii=False))
