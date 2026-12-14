"""Paradox-only catalogue / job binding for the prepared game owner.

Roster visibility, unlock and completion belong to the account UI. Static
resources are used solely to disambiguate a discovered operator and stage.
"""
import json
import re
from pathlib import Path
from urllib.parse import urlencode


def compact(text):
    from scan_retry_v1 import display_key
    # Compare typography across title lookup, pending checks and settlement
    # checks. Keep punctuation and all letters/digits: do not merge near titles.
    return re.sub(r'\s+','',display_key(text)).translate(
        str.maketrans({'「':'"','」':'"','“':'"','”':'"','『':'"','』':'"','‐':'-','‑':'-'}))


def catalogue(maa_root):
    root=Path(maa_root)/'resource'
    chars=json.loads((root/'battle_data.json').read_text('utf-8-sig'))['chars']
    names={}
    for k,v in chars.items():
        m=re.fullmatch(r'char_\d+_(\w+)',k)
        if m:names.setdefault(m[1],set()).add(v['name'])
    tile=root/'Arknights-Tile-Pos'
    maps=json.loads((tile/'overview.json').read_text('utf-8-sig'))
    result={}
    for row in maps.values():
        key=row.get('stageId','')
        m=re.fullmatch(r'mem_(\w+)_\d+',key)
        if not m or len(names.get(m[1],()))!=1 or row.get('code')!=key:continue
        file=(tile/row['filename']).resolve()
        if not file.is_relative_to(tile.resolve()) or not file.is_file():continue
        result[key]={'stage':key,'title':row['name'],'operator':next(iter(names[m[1]]))}
    return result


def exact_job(job, target):
    if not re.fullmatch(r'mem_\w+_\d+',target['stage']) or job.get('stage_name')!=target['stage']:
        raise ValueError('作业与悖论地图不一致')
    if not isinstance(job.get('actions'),list) or not job['actions']:raise ValueError('作业没有战斗动作')
    opers=list(job.get('opers') or [])
    for group in job.get('groups') or []:opers.extend(group.get('opers') or [])
    picks={o.get('skill',1) for o in opers if o.get('name')==target['operator']}
    if len(picks)>1 or any(type(p) is not int or p not in (1,2,3) for p in picks):
        raise ValueError('作业技能不唯一')
    return next(iter(picks),1)  # native ParadoxRecognitionTask default


def card_candidates(rows, maps, *, card_width, card_height):
    """Join visible pending labels to one operator on the same roster card.

    A sort badge/count proves neither that a particular card is open nor that
    the account owns every catalogue entry. Ambiguous neighbours stay unknown.
    """
    by_name={}
    for t in maps.values():by_name.setdefault(compact(t['operator']),[]).append(t)
    norm=[(compact(t),x,y) for t,x,y in rows]
    labels=[(s,x,y) for s,x,y in norm if s in by_name]
    candidates=[]
    for state,x,y in norm:
        if state not in ('未通过','未完成','未通关','已解锁未通关','已解锁未完成'):continue
        nearby=[(s,a,b) for s,a,b in labels if abs(x-a)<card_width/2 and abs(y-b)<card_height/2]
        if len(nearby)!=1:continue
        name,a,b=nearby[0]
        if len(by_name[name])!=1 or any(
            text in ('未解锁','已完成','已通关') and abs(a-xx)<card_width/2 and abs(b-yy)<card_height/2
            for text,xx,yy in norm):continue
        candidates.append(dict(target=by_name[name][0],point=(round(a),round(b)),status=state))
    return candidates


def sorted_roster(rows):
    """Read the game's own sort drawer or active top sort; counts never choose a card."""
    rows=[(compact(t),x,y) for t,x,y in rows]
    header=any('等级'==s and 1150<x<1480 and y<95 for s,x,y in rows)
    sort=[(x,y) for s,x,y in rows if '悖论模拟' in s and 1470<x<1790 and y<180]
    if not header or not sort:return None
    drawer=any(s=='获取时间' and x>1480 and y<280 for s,x,y in rows)
    cards=[(x,y) for s,x,y in rows if re.fullmatch(r'[○〇O0口]?未通过',s)
           and 35<x<(1470 if drawer else 1900) and (505<y<585 or 985<y<1055)]
    return dict(drawer=drawer,sort=sort[-1],cards=sorted(set(cards),key=lambda pt:(pt[1]>800,pt[0])))


def paradox_roster(rows):
    """Expanded two-row roster, including decorated pending/locked card labels."""
    sort=sorted_roster(rows)
    if not sort:return None
    norm=[(compact(t),x,y) for t,x,y in rows]
    labels=[(s,x,y) for s,x,y in norm if re.fullmatch(r'[○〇O0口]?(未通过|未解锁)',s)
            and 35<x<1900 and (505<y<585 or 985<y<1055)]
    if len(labels)<2:return None
    if not any(s=='稀有度' and 1360<x<1530 and y<95 for s,x,y in norm):return None
    return sort


def detail_target(rows,maps):
    if any(compact(t)=='悖论模拟' and x>1440 and 70<y<185 for t,x,y in rows):
        titles={compact(t) for t,x,y in rows if x>1300 and 160<y<260}
        found=[v for v in maps.values() if compact(v['title']) in titles]
        return found[0] if len(found)==1 else None
    # A different game layout may land on the operator profile instead.
    found={s for t,x,y in rows if 0<=x<=680 and 660<=y<=935 for s in (compact(t),)}
    matches=[target for target in maps.values() if compact(target['operator']) in found]
    return matches[0] if len(matches)==1 else None


def custom_sort_entry(rows):
    """Plain roster before the saved sort has been set. Prefer its labelled button."""
    from operator_roster_page_v1 import roster
    if not roster({'items':rows}):return None
    if not all(sum(compact(t)==label and left<x<right and 12<y<96 for t,x,y in rows)==1
               for label,left,right in [('等级',1150,1450),('稀有度',1370,1530)]):return None
    for labels in ({'自定义排序','自定義排序'},{'...','…','···'}):
        pts=[(x,y) for t,x,y in rows if compact(t) in labels and 1500<x<1780 and 12<y<96]
        if pts:return pts[0] if len(pts)==1 else None
    return None


def discover_one(app, maps, *, exclude=(), initial_rows=None):
    """Navigate from home or the roster, using the native sort and live card label."""
    from operator_home_labels_v1 import is_home
    evidence=[]
    def read(tag):
        path=app.shot('paradox_'+tag); evidence.append(str(path));return app.ocr(path)
    def press(point):
        if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:
            raise ValueError('设备或队列已换手')
        app.tap(*point);app.wait(1.6)
    def one(rows,labels,box):
        l,t,r,b=box
        hits=[(x,y) for s,x,y in rows if compact(s) in labels and l<x<r and t<y<b]
        return hits[0] if len(hits)==1 else None
    seen=set();inspected_slots=set()
    for _ in range(32):
        rows=initial_rows if initial_rows is not None else read('roster')
        initial_rows=None
        if any(450<x<1500 and 200<y<1000 and any(w in compact(t) for w in ('是否','确定','确认','取消'))
               for t,x,y in rows):break  # modal owns focus; never tap the roster behind it
        if is_home(rows):
            tag='home';point=one(rows,{'干员'},(1310,390,1700,640))
        else:
            sort=sorted_roster(rows)
            from operator_roster_cursor_v1 import open_drawer, header, LABELS
            role_close=open_drawer(rows)
            role=header(rows)
            if role_close:
                # “ALL” and “收起” belong to the same open profession rail.
                # Cards behind either drawer aren't actionable.
                if 'all_roles' not in seen:
                    tag='all_roles';point=one(rows,{'ALL'},(1770,90,1920,168))
                else:
                    tag='close_roles';point=role_close
            elif sort and sort['drawer']:
                tag='close' if sort['cards'] or 'sort' in seen else 'sort'
                point=one(rows,{'X','×','x'},(1750,0,1920,105)) if tag=='close' else sort['sort']
            elif sort and sort['cards']:
                # Only coordinates from this freshly read roster are actionable.
                # Inspections do not change the list; remember grid slots, not
                # old pixel points, while excluding this one visible page.
                def slot(p):return (round((p[0]-132)/240),int(p[1]>800))
                available=[p for p in sort['cards'] if slot(p) not in inspected_slots]
                if not available:return dict(target=None,evidence=evidence,reason='visible_pending_excluded')
                point=available[0]
                press(point);detail=read('operator');target=detail_target(detail,maps)
                for _ in range(2):
                    if target or sorted_roster(detail) or app._maa_task_queue_running() is not False:break
                    app.wait(.8);detail=read('operator_settle');target=detail_target(detail,maps)
                if target and target['stage'] in exclude:
                    from paradox_batch_v1 import return_to_roster
                    returned=return_to_roster(app,maps,expected=target,excluded=exclude,rows=detail)
                    evidence.extend(returned['evidence'])
                    if returned.get('status')!='roster':
                        return dict(target=None,evidence=evidence,reason='excluded_return_unverified')
                    inspected_slots.add(slot(point))
                    continue  # Re-read the current card rows, never reuse sort['cards'].
                return dict(target=target,point=point,detail_rows=detail,
                            visible_pending=len(sort['cards']),evidence=evidence)
            elif sort and role and role[0] in LABELS.values():
                tag='open_roles';point=role[1:]
            elif sort:
                # The custom slot remembers its label across logins even when
                # “等级” is the active sort. Select the visible header first.
                tag='activate_saved_sort';point=sort['sort']
            else:
                tag='menu';point=custom_sort_entry(rows)
        if point is None or tag in seen:break
        seen.add(tag);press(point)
    return dict(target=None,evidence=evidence,reason='live_roster_or_pending_card_unverified')


def find_job(target,output,fetch,*,losses=()):
    """Prefer never-lost exact-map jobs; only then reuse proved same-map jobs."""
    counts={}
    for loss in losses:
        i=(loss.get('job') or {}).get('id')
        if type(i) is int and i>0:counts[i]=counts.get(i,0)+1
    def save(i,j,skill):
        out=Path(output);out.mkdir(parents=True,exist_ok=True)
        file=out/f"{target['stage']}-{i}.json"
        if file.exists():
            if json.loads(file.read_text('utf-8'))!=j:raise ValueError('当前作业版本与已保存证据不同')
        else:
            with file.open('x',encoding='utf-8') as f:json.dump(j,f,ensure_ascii=False,indent=2)
        return dict(id=i,stage=target['stage'],file=str(file),skill=skill)
    # A listed job can fail download/skill/map validation and is not a choice.
    def download(i):
        response=fetch(f'https://prts.maa.plus/copilot/get/{i}')
        row=response.get('data') or {}
        if response.get('status_code')!=200 or row.get('available') is not True or row.get('id')!=i:return None
        try:j=json.loads(row['content']);skill=exact_job(j,target)
        except (ValueError,TypeError,KeyError):return None
        return save(i,j,skill)
    choices={};tried=set()
    for page in range(1,6):
        query=urlencode(dict(page=page,limit=30,desc='true',orderBy='hot',document=target['title']))
        found=fetch('https://prts.maa.plus/copilot/query?'+query)
        if found.get('status_code')!=200:raise ValueError('作业查询未成功')
        data=found['data']
        for row in data['data']:
            try:
                j=json.loads(row['content']);i=int(row['id'])
                if row.get('available') is True and i>0 and j.get('stage_name')==target['stage']:
                    priority=(-counts.get(i,0),row.get('uploader')=='自在道爷',float(row.get('rating_ratio') or 0),
                              float(row.get('hot_score') or 0),i)
                    choices[i]=max(priority,choices.get(i,priority))
            except (ValueError,TypeError,KeyError):continue
        for *_,i in sorted(choices.values(),reverse=True):
            if i in counts or i in tried:continue
            tried.add(i)
            candidate=download(i)
            if candidate:return candidate
        more=data.get('has_next')
        if more is None:
            more=data['total']>page*30 if type(data.get('total')) is int else len(data['data'])>=30
        if not more:break
    else:
        raise ValueError('同关作业还有未查页；未把查找上限当成没有其他作业')
    for *_,i in sorted(choices.values(),reverse=True):
        if i in counts:
            candidate=download(i)
            if candidate:return candidate
    # Search may no longer list an earlier submitted job. Reuse only a proved
    # loss's preserved file with the exact job-ID/name and validated contents.
    for loss in sorted(losses,key=lambda r:counts.get((r.get('job') or {}).get('id'),999)):
        old=loss.get('job') or {};i=old.get('id')
        if i not in counts or old.get('stage')!=target['stage'] or not old.get('file'):continue
        file=Path(old['file'])
        if file.name!=f"{target['stage']}-{i}.json":continue
        try:j=json.loads(file.read_text('utf-8-sig'));skill=exact_job(j,target)
        except (OSError,ValueError,TypeError,KeyError):continue
        return save(i,j,skill)
    return None


class BeforeSubmissionError(ValueError):
    """Preparation did not call the native transport; selection is not a fight."""
    status='before_submission'


def skill_slots(items):
    return [[(compact(t),x,y) for t,x,y in items if 395<x<585 and abs(y-row_y)<27
             and re.search(r'[\u4e00-\u9fff]',t)] for row_y in (355,665,976)]


def choose_job_skill(app,skill,labels):
    choices=skill_slots(labels)
    count=sum(bool(s) for s in choices)
    if (count==0 or any(len(s)!=1 for s in choices[:count]) or any(choices[count:])
            or skill>count):
        raise BeforeSubmissionError('实际技能槽或作业目标技能未确认，before_submission')
    _,x,y=choices[skill-1][0]
    if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:
        raise BeforeSubmissionError('选择技能前控制权未确认，before_submission')
    app.tap(round(x),round(y));app.wait(1.5)
    after=app.shot('paradox_skill_ready');fresh=app.ocr(after)
    ready=[(xx,yy) for t,xx,yy in fresh if compact(t)=='开始模拟' and 1440<xx<1635 and abs(yy-(y-52))<45]
    if (len(ready)!=1 or [[s[0] for s in slot] for slot in skill_slots(fresh)]!=[[s[0] for s in slot] for slot in choices]
            or app._maa_task_queue_running() is not False):
        raise BeforeSubmissionError('目标技能行开始模拟未确认，before_submission')
    return after


def _prepare_selected(app,target,filename):
    """Bind the title on the detail page and the skill on the following page, in one owner."""
    if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:raise ValueError('设备不归本控制器')
    official=catalogue(app._maa_install_root()).get(target['stage'])
    if not official or official!=target:raise ValueError('干员与地图未绑定')
    file=Path(filename).resolve(strict=True)
    skill=exact_job(json.loads(file.read_text('utf-8-sig')),target)
    chars=json.loads((Path(app._maa_install_root())/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
    rows_for_operator=[r for r in chars.values() if r.get('name')==target['operator']]
    if len(rows_for_operator)==1 and rows_for_operator[0].get('rarity') in (1,2):
        raise BeforeSubmissionError('低星无技能原生入口尚未核实，before_submission；未点击详情开始')
    frame=app.shot('paradox_before_native_start')
    rows=app.ocr(frame)
    buttons=[(x,y) for t,x,y in rows if compact(t)=='开始模拟' and x>1640 and y>900]
    if (len(buttons)!=1 or any('已完成模拟作战' in compact(t) for t,_,_ in rows)
            or detail_target(rows,{target['stage']:target})!=target
            or not any(compact(t)==compact(target['title']) and x>1300 and 160<y<260 for t,x,y in rows)):
        raise ValueError('悖论关卡标题或详情入口未确认，未启动MAA')
    def press(point):
        if not app._RUN_MUTEX_HANDLE or app._maa_task_queue_running() is not False:raise ValueError('设备或队列已换手')
        app.tap(*point);app.wait(1.5)
    press(buttons[0])
    menu=app.shot('paradox_choose_job_skill')
    labels=app.ocr(menu)
    after=choose_job_skill(app,skill,labels)
    return file,after


def _submit_prepared(app,target,file,after,output,timeout,remaining):
    from maa_utility_custom_v1 import _submit
    try:
        if remaining is not None:timeout=min(timeout,remaining())
        before=getattr(app,'_paradox_before_submit',None)
        if before is not None:before(target,file,after)
        armed=getattr(app,'_paradox_submit_armed',None)
        if armed is not None:armed(target,file,after)
    except Exception as exc:raise BeforeSubmissionError(str(exc)) from exc
    return _submit(app,'ParadoxCopilot',{'filename':str(file)},'paradox',output,timeout=min(540,timeout))


def start_selected(app,target,filename,output,*,timeout=540,remaining=None):
    try:file,after=_prepare_selected(app,target,filename)
    except BeforeSubmissionError:raise
    except Exception as exc:raise BeforeSubmissionError(str(exc)) from exc
    return _submit_prepared(app,target,file,after,output,timeout,remaining)


def resume_selected(app,target,filename,output,*,detail_evidence,expected_owner,timeout=540,remaining=None):
    """Resume only a proved current-owner skill page; no home/detail replay."""
    try:
        if (not expected_owner or app._RUN_MUTEX_HANDLE!=expected_owner
                or app._maa_task_queue_running() is not False):raise ValueError('原owner未确认')
        if catalogue(app._maa_install_root()).get(target['stage'])!=target:raise ValueError('原目标未绑定')
        file=Path(filename).resolve(strict=True);skill=exact_job(json.loads(file.read_text('utf-8-sig')),target)
        proof=Path(detail_evidence).resolve(strict=True);rows=app.ocr(str(proof))
        if (detail_target(rows,{target['stage']:target})!=target
                or not any(compact(t)==compact(target['title']) and x>1300 and 160<y<260 for t,x,y in rows)
                or any('已完成模拟作战' in compact(t) for t,_,_ in rows)):
            raise ValueError('原未通详情证据未绑定本人本图')
        current=app.shot('paradox_resume_current_skill');after=choose_job_skill(app,skill,app.ocr(current))
        if app._RUN_MUTEX_HANDLE!=expected_owner:raise ValueError('owner已换手')
    except BeforeSubmissionError:raise
    except Exception as exc:raise BeforeSubmissionError(str(exc)) from exc
    return _submit_prepared(app,target,file,after,output,timeout,remaining)


def one_module(session,inputs,context,previous,operation):
    # Preserve this installation binding, but never maintain a second combat
    # or budget implementation for the default one-clear route.
    from paradox_batch_v1 import batch_module
    return batch_module(session,inputs or {'scope':'one'},context,previous,operation)


def native_outcome(native):
    """TaskChainCompleted is transport completion, not a victory/no-start fact.

    A positive loss requires the same finished native task's battle actions,
    high-confidence OCR failure acknowledgement, then its end-of-action marker.
    Missing callbacks or a pending detail page alone never means no battle.
    """
    unknown=dict(status='native_effect_unknown',battle_started=None)
    if (native.get('kind')!='paradox' or native.get('status')!='native_completed_effect_pending' or native.get('timed_out')
            or type(native.get('taskid')) is not int or native['taskid']<=0 or not native.get('callbacks')):return unknown
    try:events=json.loads(Path(native['callbacks']).read_text('utf-8-sig'))
    except (OSError,ValueError,TypeError):return unknown
    if not isinstance(events,list):return unknown
    taskid=native['taskid'];chain=[]
    for row in events:
        if not isinstance(row,dict):continue
        detail=row.get('details') or {}
        if isinstance(detail,dict) and detail.get('taskchain')=='ParadoxCopilot' and detail.get('taskid')==taskid:
            chain.append(row)
    if (not any(r.get('msg')==10002 for r in chain)
            or not any(r.get('msg')==3 and taskid in (r['details'].get('finished_tasks') or []) for r in chain)):
        return unknown
    start=action=failed=end=None
    for i,row in enumerate(chain):
        env=row['details'];detail=env.get('details') or {}
        if not isinstance(detail,dict):continue
        task=str(detail.get('task',''))
        if row.get('msg')==20002 and task=='BattleStartSimulation':start=i
        if (env.get('subtask')=='BattleProcessTask' and env.get('what')=='CopilotAction'
                and detail.get('action') in ('Deploy','UseSkill')):action=i
        result=detail.get('result') or {}
        if (isinstance(result,dict) and row.get('msg')==20002 and task.endswith('FightMissionFailed-Bypass')
                and compact(result.get('text'))=='任务失败'
                and type(result.get('score')) in (int,float) and result['score']>=.9):failed=i
        if row.get('msg')==20002 and task.endswith('EndOfAction-Bypass'):end=i
    if None not in (start,action,failed,end) and start<action<failed<end:
        return dict(status='native_failed',battle_started=True,loss_verified=True,
                    evidence=native['callbacks'],taskid=taskid,
                    proof='start_then_copilot_action_then_high_score_failure_then_end')
    return unknown


def clear_verified(native,target,rows):
    if native.get('kind')!='paradox' or native.get('status')!='native_completed_effect_pending' or native.get('timed_out'):return False
    words={compact(t) for t,_,_ in rows}
    if words & {'行动失败','代理失败','模拟失败','MISSIONFAILED'}:return False
    return (detail_target(rows,{target['stage']:target})==target and
            bool(words & {'已完成模拟作战','已通过','首次通关奖励已领取'})) or (
            'MISSIONACCOMPLISHED' in words or '模拟成功' in words)
