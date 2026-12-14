"""Join the released module catalogue, this account's complete MAA box, and branch evidence."""
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.request import urlopen
from uuid import uuid4
from ark_modules.core import ReceiptStore,Result
from account_progress_v1 import AccountProgress

URL='https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel/uniequip_table.json'
CN={'com.hypergryph.arknights','com.hypergryph.arknights.bilibili'}

def load_game_table(app,name):
    allowed={'uniequip_table.json':'equipDict','handbook_info_table.json':'handbookStageData',
             'stage_table.json':'stages','character_table.json':None,
             'building_data.json':('workshopFormulas','manufactFormulas','manufactureFormulas'),
             'item_table.json':'items'}
    if name not in allowed:raise ValueError('未支持的数据表')
    def valid(data):
        if not isinstance(data,dict):return False
        key=allowed[name]
        if key is None:return bool(data)
        return any(isinstance(data.get(k),dict) and data[k] for k in (key if isinstance(key,tuple) else (key,)))
    local=Path(app.BASE)/'recipient_resources/gamedata'/app.PKG/name
    commit=None
    if local.is_file():raw=local.read_bytes();source=str(local)
    elif app.PKG in CN:
        folder=Path(app.BASE)/'runtime_state/public_game_data';folder.mkdir(parents=True,exist_ok=True)
        head=folder/'cn-head.json'
        if head.is_file() and 0<=time.time()-head.stat().st_mtime<86400:
            commit=json.loads(head.read_text('utf8'))['sha']
        else:
            try:
                with urlopen('https://api.github.com/repos/Kengxxiao/ArknightsGameData/git/ref/heads/master',timeout=10) as r:
                    commit=json.load(r)['object']['sha']
            except OSError:
                # Public read-only fallback when anonymous API quota is exhausted.
                # Never prompt for credentials or fall back to mismatched floating tables.
                import os,subprocess
                r=subprocess.run(['git','-c','credential.helper=','ls-remote',
                    'https://github.com/Kengxxiao/ArknightsGameData.git','refs/heads/master'],
                    capture_output=True,text=True,timeout=20,env=dict(os.environ,GIT_TERMINAL_PROMPT='0'))
                parts=r.stdout.strip().split()
                if r.returncode or len(parts)!=2 or parts[1]!='refs/heads/master':raise ValueError('无法获取同版游戏资料目录')
                commit=parts[0]
            if not re.fullmatch(r'[a-f0-9]{40}',commit):raise ValueError('公开资料版本不可核对')
            ReceiptStore(head).save({'sha':commit})
        if not re.fullmatch(r'[a-f0-9]{40}',commit):raise ValueError('资料版本无效')
        cache=folder/(commit+'-'+name)
        source=URL.replace('/master/','/'+commit+'/').replace('uniequip_table.json',name)
        if cache.is_file():raw=cache.read_bytes()
        else:
            with urlopen(source,timeout=30) as r:raw=r.read(128*1024*1024+1)
            if len(raw)>128*1024*1024:raise ValueError('资料超出大小限制')
            if not valid(json.loads(raw)):raise ValueError('公开资料格式不完整')
            tmp=cache.with_name(uuid4().hex+'.tmp');tmp.write_bytes(raw);tmp.replace(cache)
    else:raise ValueError('该客户端需提供同服的 '+str(local))
    data=json.loads(raw)
    if not valid(data):
        raise ValueError('游戏目录无有效记录')
    return data,dict(source=source,path=str(local if local.is_file() else cache),commit=commit,
                     sha256=hashlib.sha256(raw).hexdigest())

def load_table(app,out):
    return load_game_table(app,'uniequip_table.json')

def inventory(data,box,now=None):
    now=time.time() if now is None else now
    mine={r['id']:r for r in box['own_opers']}; result={};published=set();count=0
    for e in data['equipDict'].values():
        if e.get('type')!='ADVANCED' or not e.get('typeName2'):continue
        release=e.get('uniEquipGetTime')
        if type(release) not in (int,float) or release<=0 or release>now:continue
        char=e['charId'];published.add(char);count+=1
        if char not in mine:continue
        op=mine[char]
        phase=re.fullmatch(r'PHASE_([012])',str(e.get('unlockEvolvePhase')))
        level=e.get('unlockLevel')
        requirement_known=bool(phase and type(level) is int and 1<=level<=90)
        elite=int(phase[1]) if phase else None
        stat=('threshold_unknown' if not requirement_known else
              'box_level_unknown' if type(op.get('elite')) is not int or type(op.get('level')) is not int else
              'needs_promotion' if op['elite']<elite else
              'needs_level' if op['elite']==elite and op['level']<level else 'needs_branch_read')
        row=result.setdefault(char,dict(id=char,name=op['name'],elite=op.get('elite'),level=op.get('level'),branches=[]))
        row['branches'].append(dict(name=op['name'],charId=char,form_id=e.get('tmplId') or char,branch=str(e['typeName1'])+'-'+e['typeName2'],
            module_title=e['uniEquipName'],required_elite=elite,required_level=level,readiness=stat,
            special=e.get('isSpecialEquip') is True,mode_note=e.get('specialEquipDesc') or '',
            display_order=e.get('charEquipOrder'),mission_ids=e.get('missionList') or [],
            missions=[{k:m.get(k) for k in ('template','desc','jumpStageId','paramList')}
                      for id in e.get('missionList') or [] if (m:=(data.get('missionList') or {}).get(id))],
            costs=e.get('itemCost') or {}))
    return dict(released_operators=len(published),released_branches=count,
            not_owned=sorted(published-set(mine)),owned_no_released_branch=sorted(set(mine)-published),
            owned=list(result.values()))

def ordered(app,rows,account=None,*,use_preset=False,by_display=False):
    from player_module_v1 import selector
    file=Path(app.BASE)/'runtime_state/operator_development_plan.json'
    cfg=json.loads(file.read_text('utf-8-sig')) if file.is_file() else {}
    local=(cfg.get('module_order') or []) if account and cfg.get('account')==account else []
    prefs=[*local,*(selector().library() if use_preset else [])]
    ranks={}
    for g in prefs:
        if 'name' in g and 'branch' in g:ranks.setdefault((g['name'],g['branch']),len(ranks))
    if use_preset:
        data=json.loads(selector().PRESET.read_text(encoding='utf-8-sig'))
        for name,_,_ in data.get('operator_priority',[]):ranks.setdefault((name,None),len(ranks))
    for row in rows:
        if by_display:row['branches'].sort(key=lambda b:(b['display_order'] if type(b.get('display_order')) is int else 10**5,b['branch']))
        else:row['branches'].sort(key=lambda b:(ranks.get((row['name'],b['branch']),10**8),b['branch']))
    return sorted(rows,key=lambda r:(min(ranks.get((r['name'],b['branch']),ranks.get((r['name'],None),10**8))
        for b in r['branches']),r['id'])),ranks


def select_branch(app,name,branches,identity=None,*,branch=None,title=None):
    """Resolve exact alternatives without using operator-level appearance counts."""
    from player_module_v1 import selector
    choices=[b for b in branches if not b['special']]
    if branch or title:
        matches=[b for b in choices if (not branch or b['branch']==branch)
                 and (not title or b['module_title']==title)]
        return (matches[0],'explicit') if len(matches)==1 else (None,'choose_branch')
    file=Path(app.BASE)/'runtime_state/operator_development_plan.json'
    cfg=json.loads(file.read_text('utf-8-sig')) if identity and file.is_file() else {}
    def exact(rows):
        rows=tuple(rows)
        return {b['branch']:(b,g) for b in choices for g in rows if g.get('name')==name
                and g.get('branch')==b['branch'] and g.get('module_title')==b['module_title']}
    if cfg.get('account')==identity:
        local=exact(cfg.get('module_order') or [])
        if len(local)==1:return next(iter(local.values()))[0],'account_selected'
        if len(local)>1:return None,'choose_branch'
    native=exact(g for g in selector().library() if any(type(i) is int and i>0 for i in g.get('source_jobs',[])))
    if len(native)==1:return next(iter(native.values()))[0],'zizai_verified_branch'
    if len(native)>1 and all(type(g.get('sample_stages')) is int and g['sample_stages']>0 for _,g in native.values()):
        ranked=sorted(native.values(),key=lambda x:x[1]['sample_stages'],reverse=True)
        if ranked[0][1]['sample_stages']>ranked[1][1]['sample_stages']:return ranked[0][0],'zizai_verified_branch'
    if len(choices)==1:return choices[0],'only_regular_branch'
    return None,'choose_branch'


def planning_view(app,data,source,box,out,observations=()):
    """Fast full table before optional live branch visits. Unknown is not unopened."""
    from operator_module_queue_v1 import known
    store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',box['account'])
    all_rows=inventory(data,box)
    rows,_=ordered(app,all_rows.pop('owned'),box['account'],by_display=True)
    states={'needs_promotion':'需精英化','needs_level':'普通等级不足','needs_branch_read':'达练度，分支待核',
            'box_level_unknown':'只确认持有，练度未知','threshold_unknown':'门槛未知'}
    observed={}
    for read in observations:
        if (read.get('account')==box['account'] and read.get('evidence') and Path(read['evidence']).is_file()
                and read.get('status') in {'already_at_target','branch_level_observed','branch_unopened','ready','missions_pending',
                    'materials_short','missions_and_materials_short','locked'}
                and type(read.get('verified_level')) is int):
            observed[(read.get('operator'),read.get('branch'))]=read
    counts={};lines=['# 已开放模组与本账号持有干员对照','',
        '这里的“达练度”不等于已解锁，也不代表信赖、材料或任务都已满足。已开仅列本人已验证记录。',
        '', '| 干员 | 本人精英 / 等级 | 模组分支 | 模组名称 | 开通门槛 | 本人状态 |',
        '| --- | --- | --- | --- | --- | --- |']
    for r in rows:
        for b in r['branches']:
            level=known(store,b)
            state=('已开 3 阶' if level==3 else f'已开至少 {level} 阶，本轮未核' if level in (1,2)
                    else states[b['readiness']])
            if b['special'] and not level and b['readiness']=='needs_branch_read':state='特限分支，待核实'
            read=observed.get((r['name'],b['branch']))
            if read:
                v=read['verified_level']
                if level is not None and level>v:state='本人本轮读数与旧记录冲突'
                elif v>0:state=f'已开 {v} 阶'
                else:state={'ready':'已核未开，可以开通','missions_pending':'已核未开，缺任务',
                     'materials_short':'已核未开，缺材料','missions_and_materials_short':'已核未开，缺任务及材料',
                     'locked':'已核未开，前置未满足'}.get(read['status'],'已核未开')
            counts[state]=counts.get(state,0)+1
            lines.append('| '+' | '.join(str(s).replace('|','／').replace('\n',' ') for s in (r['name'],
                f"E{r['elite']} / Lv{r['level']}" if r['level'] is not None else '未知',b['branch']+('（特限）' if b['special'] else ''),
                b['module_title'],f"E{b['required_elite']} / Lv{b['required_level']}",state))+' |')
    head=(f"本期目录 {all_rows['released_operators']} 名、{all_rows['released_branches']} 个分支；"
          f"Box 确认持有 {len(box['own_opers'])} 名，其中 {len(rows)} 名在模组总表。")
    lines[2:2]=[head,'']
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    report=out/'account_module_overview.md';report.write_text('\n'.join(lines)+'\n',encoding='utf8')
    meta=dict(source=source,box=box['evidence'],report=str(report),counts=counts,
              operator_progress=box.get('operator_progress'),operator_progress_error=box.get('operator_progress_error'),
              owned_in_catalog=len(rows),owned_total=len(box['own_opers']))
    ReceiptStore(out/'overview_source.json').save(meta)
    return meta

def census(session,inputs,context,previous,operation):
    from datetime import datetime,timezone
    from module_target_flow_v1 import inspect_named,develop_named
    from receiver_box_v1 import fresh_box
    from operator_module_queue_v1 import known
    from operator_threshold_v1 import ensure_threshold,authorization_for_goal
    from player_module_v1 import selector
    from operator_module_queue_v1 import ROLES
    app=session.app
    names=inputs.get('operators')
    target_map={}
    if 'operators' in inputs or 'targets' in inputs:
        from receiver_catalog_v1 import validate
        validate(operation,inputs)  # direct owners also obey the same whitelist
        if 'targets' in inputs:
            target_map={g['operator']:g for g in inputs['targets']};names=list(target_map)
    out=Path(session.output)/('module_census_'+uuid4().hex);sink=ReceiptStore(out/'result.json')
    report=dict(status='scanning',results=[],left=[],opened=[],attempted=[],target_level=inputs.get('target_level',1))
    report['owner']=str(context.owner)
    def done(status,detail):
        from collections import Counter
        labels={'already_open':'已开启','target_verified':'本次达到目标','needs_promotion':'需精英化',
                'needs_level':'精二等级不足','needs_branch_read':'待核本人分支','box_level_unknown':'Box 未读到练度',
                'branch_state_conflict':'本轮与其它明确分支证据冲突',
                'materials_short':'材料不足','missions_pending':'模组任务未完成','missions_and_materials_short':'任务及材料均不足',
                'ready':'可以开通','locked':'前置条件未满足','threshold_unknown':'门槛未知',
                'needs_attention_or_development':'待处理','cannot_exclude_already_open':'其它分支未核清',
                'choose_branch':'需选择分支','special_branch_needs_review':'特殊分支待确认'}
        counts=Counter();lines=['# 本账号模组清单','','| 干员 | 当前练度 | 分支 | 开通要求 | 分支状态 | 实读阶数 | 实读缺口 |',
                '| --- | --- | --- | --- | --- | --- | --- |']
        for r in report['results']:
            for b in r['branches']:
                state=b.get('state','unknown');level=b.get('verified_level')
                if r.get('state')=='target_verified' and b['branch']==(r.get('branch_selection') or {}).get('branch'):
                    state='target_verified';level=r['development']['verified_level']
                title=labels.get(state,state or '待核实')
                if level is None and b.get('known_min_level'):
                    title+=f"（旧证据至少 {b['known_min_level']} 阶）"
                counts[title]+=1
                safe=lambda t:str(t).replace('|','／').replace('\n',' ')
                lines.append('| '+' | '.join(map(safe,(r['operator'],f"E{r['elite']} Lv{r['level']}" if r['level'] is not None else '未知',
                    b['branch']+('（特限）' if b['special'] else ''),f"E{b['required_elite']} Lv{b['required_level']}",title,
                    '未知' if level is None else level,(b.get('readback') or {}).get('requirements_summary') or '—')))+' |')
        decisions=[]
        for r in report['results']:
            source=r.get('development') or {}
            prep=(r.get('preparation') or {}).get('material_supply') or {}
            shortages=source.get('shortages') or prep.get('materials') or []
            options=source.get('next_options') or prep.get('next_options') or []
            if not shortages and not options:continue
            decisions.append(dict(operator=r['operator'],shortages=shortages,options=options))
            for item in shortages if isinstance(shortages,list) else ():
                if not isinstance(item,dict) or not item.get('deficit'):continue
                lines.append(f"- {r['operator']}：{item.get('name') or item.get('item_id')} 持有 {item.get('owned')}，需要 {item.get('required')}，还缺 {item['deficit']}。")
        if decisions:
            lines.append('需决策的缺额请核价后选择；未获授权的不购买、不刷关。')
        report['material_decisions']=decisions
        if report.get('not_scanned'):lines+=['','尚未检查：'+'、'.join(report['not_scanned'])]
        if report.get('no_released_modules'):
            lines+=['','本服资料无已实装模组（本账号持有）：'+'、'.join(r['name'] for r in report['no_released_modules'])]
        lines+=['',detail]
        outstanding=set(report['left'])|set(report.get('not_scanned',[]))
        report.update(status=status,counts=dict(counts),outstanding_count=len(outstanding),detail=detail);sink.save(report)
        md=out/'inventory.md';md.write_text('\n'.join(lines)+'\n',encoding='utf8')
        return Result(status,detail,(str(sink.path),str(md)),dict(counts=dict(counts),opened=report['opened'],
                      verified_targets=report.get('verified_targets',[]),
                      reconciled_paid=[r['operator'] for r in report.get('paid_readbacks',[])
                                       if r['receipt'].get('status')=='level_verified' and
                                       r['operator'] in report.get('verified_targets',[])],
                      outstanding=len(outstanding),not_scanned_count=len(report.get('not_scanned',[])),
                      next=next((action for action in ('reconcile_effect','recover_current_page','continue_independent')
                                 if any(r.get('next')==action for r in report['results'])),None),
                      material_decisions=decisions,inventory=str(md),details=str(sink.path)))
    def remaining():
        seconds=(datetime.fromisoformat(context.deadline)-datetime.now(timezone.utc)).total_seconds()
        if not session.owns_control(context.owner) or not session.queue_idle() or seconds<=0:
            raise RuntimeError('控制权、队列或截止时间已变化')
        return seconds
    try:
        data,source=load_table(app,out)
        box=fresh_box(app,out,timeout=min(360,remaining())); table=inventory(data,box);rows,ranks=ordered(
            app,table.pop('owned'),box['account'],use_preset=inputs.get('preset')=='zizai',by_display=operation=='module.audit')
        report['catalogue_overview']=planning_view(app,data,source,box,out)
        report.update(catalogue=source,coverage=table,account=box['account'],box_evidence=box['evidence'])
        if operation=='module.audit' and not (names or inputs.get('operator') or inputs.get('preset')):
            no_branch=set(table['owned_no_released_branch'])
            report['total_owned']=len(box['own_opers'])
            report['no_released_modules']=[{k:r.get(k) for k in ('id','name','elite','level')}
                                           for r in box['own_opers'] if r['id'] in no_branch]
        chars=json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
        store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',box['account'])
        requested=inputs.get('operator')
        if names is not None:
            by_name={r['name']:r for r in rows}
            rows=[by_name[n] for n in names if n in by_name]
            report['requested_operators']=list(names)
            report['not_in_owned_catalog']=[n for n in names if n not in by_name]
            report['left'].extend(report['not_in_owned_catalog'])
        elif inputs.get('preset')=='zizai':
            rows=[r for r in rows if (r['name'],None) in ranks or any((r['name'],b['branch']) in ranks for b in r['branches'])]
        if requested:
            matches=[r for r in rows if r['name']==requested]
            if not matches:return done('partial','本人未持有该干员、或当期资料无该干员的已开放模组')
            rows=matches
        apply=operation=='module.bulk'
        retain={}
        prior=getattr(session,'previous_readonly_audit',None)
        checkpoint=getattr(session,'verified_audit_resume',None)
        prior_data=None
        if not apply and prior:
            path=Path(prior).resolve();path.relative_to(Path(session.output).resolve())
            prior_data=json.loads(path.read_text('utf8'))
            if prior_data.get('owner')!=str(context.owner):prior_data=None
        elif not apply and checkpoint:
            prior_data=checkpoint  # host verified the interrupted read-only scan and its account
        if prior_data:
            if (prior_data.get('account')==box['account']
                    and prior_data.get('catalogue')==source and prior_data.get('total_owned')==report.get('total_owned')
                    and not prior_data.get('opened') and not prior_data.get('attempted')):
                for old in prior_data.get('results',[]):
                    if old.get('state') not in ('already_open','classified'):continue
                    checked=[b for b in old['branches'] if b['readiness']=='needs_branch_read']
                    if all(type(b.get('verified_level')) is int and
                            (b['verified_level']==3 or Path((b.get('readback') or {}).get('evidence') or '-').is_file())
                            for b in checked):
                        retain[old['operator']]=old
        # A resumed named batch can start on someone ELSE's already-paid story.
        # Close that exact, account-bound receipt before looking for the first
        # person. Never reserve a new payment or submit a battle in this path.
        if apply:
            from module_target_flow_v1 import settle_pending_result
            from operator_module_queue_v1 import key as module_key
            book=store.folder/'module_queue.json'
            pending_book=json.loads(book.read_text('utf8')) if book.is_file() else {}
            requested_by_name={t['operator']:t for t in inputs.get('targets',[])}
            for person in (rows if any(isinstance(v,dict) and v.get('pending') for v in pending_book.values()) else ()):
                n=person['name'];wanted=requested_by_name.get(n,{})
                for b in person['branches']:
                    goal=dict(name=n,branch=b['branch'],module_title=b['module_title'],
                              target_level=wanted.get('target_level',inputs.get('target_level',1)))
                    pay=(pending_book.get(module_key(goal)) or {}).get('pending') or {}
                    if (not pay or pay.get('account')!=box['account'] or pay.get('operator')!=n
                            or pay.get('branch')!=goal['branch'] or type(pay.get('level')) is not int
                            or not 1<=pay['level']<=goal['target_level'] or wanted.get('branch',b['branch'])!=b['branch']):
                        continue
                    remaining()
                    recovered=settle_pending_result(app,goal,out/('paid_readback_'+str(len(report.get('paid_readbacks',[])))),
                        expected_account=box['account'])
                    report.setdefault('paid_readbacks',[]).append(dict(operator=n,branch=b['branch'],receipt=recovered))
                    sink.save(report)
        retained=set()
        for row in rows:
            old=retain.get(row['name'])
            if (old and row.get('elite')==old.get('elite') and row.get('level')==old.get('level') and
                 {(b['charId'],b['branch'],b['module_title'],b['readiness']) for b in row['branches']}==
                 {(b['charId'],b['branch'],b['module_title'],b['readiness']) for b in old['branches']}):
                report['results'].append(old);retained.add(row['name'])
        if retained:
            report['retained_verified_operators']=sorted(retained)
            rows=[r for r in rows if r['name'] not in retained]
        cursor=None
        if box.get('identity_evidence') and getattr(app,'_RUN_MUTEX_HANDLE',None) and getattr(app,'DEVICE',None):
            from operator_roster_cursor_v1 import RosterCursor
            cursor=RosterCursor(app,box['account'],box['identity_evidence'],remaining,(r['name'] for r in box['own_opers']))
            if not apply and retained and len(rows)<=24:cursor.named_remainder=True
            report['roster_navigation']=cursor.metrics
            if not apply and not requested:
                rows.sort(key=lambda r:(chars.get(r['id']) or {}).get('profession') or '')
        if not rows and not retained:return done('partial' if names else 'skipped','本账号没有匹配所选范围的干员；未开始培养')
        limit=inputs.get('max_operators')
        visits=rows
        if not apply and cursor:
            from itertools import chain
            def needs_page(row):
                return any(b['readiness']=='needs_branch_read' and known(store,b)!=3
                           for b in row['branches'])
            inspect_rows=[r for r in rows if needs_page(r)]
            visits=chain((r for r in rows if not needs_page(r)),cursor.audit_pages(inspect_rows,out/'roster_walk'))
        visited=set()
        for index,row in enumerate(visits):
            if not session.owns_control(context.owner) or not session.queue_idle() or datetime.now(timezone.utc)>=datetime.fromisoformat(context.deadline):
                report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited];return done('partial','未扫完，保留未核名单')
            if limit and len(report['attempted'])>=limit:
                report['outside_sample']=[r['name'] for r in rows[index:]];break
            name=row['name'];branches=row['branches']
            visited.add(name)
            entry=dict(operator=name,elite=row['elite'],level=row['level'],branches=[])
            report['results'].append(entry)
            requested_goal=target_map.get(name,{})
            row_target=requested_goal.get('target_level',report['target_level'])
            if apply:entry['target_level']=row_target
            specific=bool(names and (row_target>1 or requested_goal.get('branch')))
            if specific:
                selected,basis=select_branch(app,name,branches,box['account'],branch=requested_goal.get('branch'))
                if selected is None:
                    entry['state']='choose_branch';report['left'].append(name);sink.save(report);continue
                branches=[b for b in branches if b['branch']==selected['branch']]
                entry['branch_selection']=dict(branch=selected['branch'],basis=basis)
            opened=False
            related_reads={}
            considered=set()
            if apply:
                min_open=row_target if specific else 1
                confirmed=next(((b,v) for b in branches if (v:=known(store,b)) is not None and v>=min_open),None)
                if confirmed:
                    b,v=confirmed;entry.update(state='already_open',branches=[dict(b,verified_level=v,state='already_open')])
                    sink.save(report);continue
            for b in branches:
                considered.add(b['branch'])
                level=known(store,b)
                obs=dict(b,verified_level=level if apply or level==3 else None)
                entry['branches'].append(obs)
                if level==3 or (apply and level is not None and level>=min_open):
                    obs['state']='already_open';opened=True;continue
                if level in (1,2):obs['known_min_level']=level
                if b['readiness']!='needs_branch_read':
                    obs['state']='branch_state_conflict' if level in (1,2) else b['readiness'];continue
                if apply and b['special']:obs['state']='special_branch_needs_review';continue
                goal={k:b[k] for k in ('name','branch','module_title')};goal['target_level']=row_target
                if not apply and cursor:goal.update(audit_char_id=b['charId'],audit_form_id=b['form_id'],audit_special=b['special'])
                remaining()
                observed=related_reads.get(b['branch'])
                if observed is None:
                    related=[{k:g[k] for k in ('name','branch','module_title')} for g in branches
                             if not apply and g['branch'] not in considered and g.get('form_id')==b.get('form_id')
                             and g['readiness']=='needs_branch_read' and known(store,g)!=3
                             and g['branch'] not in related_reads]
                    # Only same-person/branch evidence from this scan may skip a native lookup.
                    extra={'related_goals':related} if related else {}
                    if not apply and related:
                        special_codes={s['branch'] for s in branches if s['special']}
                        for other in related:other['audit_special']=other['branch'] in special_codes
                    if cursor:
                        # A named payable target needs its actual quote next. Open it
                        # while still on its card; the same owner revalidates it in
                        # place. Surveying unrelated branches remains shallow.
                        extra.update(roster_cursor=cursor,shallow=not (apply and requested_goal.get('branch')==b['branch']))
                        if not apply:extra['catalogue_sweep']=True
                    observed=inspect_named(app,goal,expected_account=box['account'],**extra)
                    if observed.get('status') in ('profile_unverified','roster_lookup_unverified'):
                        from operator_batch_recovery_v1 import operator_anchor
                        anchor=operator_anchor(app,remaining)
                        obs.update(state='profile_unverified',readback=observed)
                        entry.update(state='profile_unverified',anchor=anchor,
                                     next='continue_independent' if anchor['verified'] else 'recover_current_page')
                        if name not in report['left']:report['left'].append(name)
                        sink.save(report)
                        if not anchor['verified']:
                            report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
                            return done('partial','只读定位未命中且未确认返回列表，保留现场')
                        break
                    titles={g['branch']:g['module_title'] for g in related}
                    for read in observed.get('related_branch_reads',[]):
                        v=read.get('verified_level');code=read.get('branch')
                        if (code in titles and read.get('module_title')==titles[code] and read.get('operator')==name
                                and read.get('account')==box['account'] and read.get('identity_evidence')
                                and type(v) is int and ((1<=v<=3 and read.get('state')=='unlocked'
                                    and read.get('status')=='branch_level_observed') or
                                    (v==0 and read.get('state')==read.get('status') and read['state'] in ('branch_unopened','locked')))
                                and read.get('evidence') and Path(read['evidence']).is_file()):
                            related_reads[code]=read
                    survey=observed.get('branch_survey')
                    if not apply and survey:
                        entry['branch_survey']=survey
                        for code in survey['missing']:
                            if code in titles and code not in related_reads:
                                # Already searched this person in the same sweep. No
                                # second lookup or fictitious zero for an unseen card.
                                related_reads[code]=dict(operator=name,branch=code,module_title=titles[code],
                                    state='unknown',status='branch_state_conflict' if code in survey['conflicts']
                                    else 'branch_level_unverified',verified_level=None,
                                    reason=survey['stop'],survey_output=observed.get('output'))
                obs['readback']=observed;lvl=observed.get('verified_level')
                obs['state']=observed.get('status','unknown')
                if level in (1,2) and type(lvl) is int and lvl<level:
                    obs['state']='branch_state_conflict';continue
                if lvl==0 and type(lvl) is int:obs['verified_level']=0
                # Both cards can be visible on the same management page. A
                # locked X must never turn an operator with an unlocked Y into
                # a "new module owner" or trigger another purchase.
                for other in observed.get('other_unlocked_branches',[]) if apply and not specific else ():
                    if (observed.get('account')!=box['account'] or other.get('operator')!=name
                            or type(other.get('verified_level')) is not int or not 1<=other['verified_level']<=3
                            or not other.get('evidence') or not observed.get('identity_evidence')):continue
                    matching=[g for g in branches if g['branch']==other['branch'] and g['module_title']==other.get('module_title')]
                    if len(matching)!=1:continue
                    opened=True
                    from operator_module_queue_v1 import REV,key
                    level=other['verified_level']
                    if (known(store,matching[0]) or 0)<level:
                        store.remember_verified(theme='OperatorProfile',capability=key(matching[0]),revision=REV,
                            progress=level,total=3,terminal_verified=level==3,run_id=str(out),
                            evidence=[other['evidence']],identity_evidence=observed['identity_evidence'])
                    if apply:
                        entry['branches'].append(dict(matching[0],verified_level=level,state='already_open'))
                        break
                if (type(lvl) is int and lvl>=(min_open if apply else 1) and observed.get('state')=='unlocked'
                        and observed.get('status') not in ('branch_state_conflict','account_unverified')):
                    opened=True;obs.update(state='already_open',verified_level=lvl)
                    if (observed.get('account')==box['account']
                            and observed.get('evidence') and observed.get('identity_evidence')):
                        from operator_module_queue_v1 import REV,key
                        store.remember_verified(theme='OperatorProfile',capability=key(b),revision=REV,
                            progress=lvl,total=3,terminal_verified=lvl==3,run_id=str(out),
                            evidence=[observed['evidence']],identity_evidence=observed['identity_evidence'])
                    if apply:break
                if opened and apply:break
            if entry.get('state')=='profile_unverified':continue
            if not apply:
                classified={'already_open','branch_unopened','needs_level','needs_promotion','materials_short','missions_pending',
                            'missions_and_materials_short','locked','ready'}
                if any(b.get('state') not in classified for b in entry['branches']):
                    entry['state']='needs_attention_or_development';report['left'].append(name)
                else:
                    entry['state']='already_open' if opened else 'classified'
            elif opened:entry['state']='already_open'
            else:
                selected,basis=select_branch(app,name,branches,box['account'],branch=requested_goal.get('branch'))
                if selected is None:
                    entry['state']='choose_branch';report['left'].append(name);sink.save(report);continue
                b=next(candidate for candidate in entry['branches'] if candidate['branch']==selected['branch'])
                entry['branch_selection']=dict(branch=b['branch'],basis=basis)
                if b['special'] or b['readiness'] in ('threshold_unknown','box_level_unknown'):
                    entry['state']='requirements_unverified';report['left'].append(name);sink.save(report);continue
                # Do not open a second branch because we could not inspect the first.
                if not specific and any(other['readiness']=='needs_branch_read' and other.get('readback',{}).get('verified_level')!=0
                       for other in entry['branches']):
                    entry['state']='cannot_exclude_already_open';report['left'].append(name);sink.save(report);continue
                blocked_state=(b.get('readback') or {}).get('state')
                if blocked_state=='locked' or (
                        blocked_state in ('missions_pending','missions_and_materials_short') and not inputs.get('include_missions')):
                    entry['state']=blocked_state;report['left'].append(name);sink.save(report);continue
                if b['readiness'] in ('needs_promotion','needs_level'):
                    if inputs.get('prepare') is not True:
                        entry['state']=b['readiness'];report['left'].append(name);sink.save(report);continue
                    role=ROLES.get((chars.get(row['id']) or {}).get('profession'))
                    report['attempted'].append(name);sink.save(report)
                    scope=authorization_for_goal(box['account'],row['id'],role,b['required_elite'],b['required_level'],
                        purpose='module_selected',source='module --all --prepare: '+b['branch'])
                    threshold=ensure_threshold(app,name,role,b['required_elite'],b['required_level'],out/('prep_'+row['id']),
                                               expected_account=box['account'],remaining=remaining,spend_authorization=scope)
                    entry['preparation']=threshold
                    if threshold.get('status') not in ('threshold_verified','already_at_threshold'):
                        entry['state']='preparation_unverified';report['left'].append(name);sink.save(report)
                        if (not isinstance(threshold.get('submissions'),list) or
                                any(s.get('outcome')!='readback' for s in threshold['submissions']) or
                                (threshold.get('preparation') or {}).get('outcome') in ('armed','submitted')):
                            entry['next']='reconcile_effect';report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
                            return done('partial','培养是否生效尚未核清，保留剩余名单')
                        if threshold.get('home_verified') is not True:
                            from operator_batch_recovery_v1 import operator_anchor
                            entry['anchor']=operator_anchor(app,remaining)
                            if not entry['anchor']['verified']:
                                entry['next']='recover_current_page';report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
                                return done('partial','未确认安全页面，当前 AI 先查本次会话的最后一帧')
                        entry['next']='continue_independent';continue
                goal={k:b[k] for k in ('name','branch','module_title')};goal['target_level']=row_target
                if name not in report['attempted']:report['attempted'].append(name);sink.save(report)
                remaining()
                value=develop_named(app,goal,expected_account=box['account'],include_missions=inputs.get('include_missions',False))
                entry['development']=value
                if (value.get('status') in ('level_verified','already_at_target')
                        and type(value.get('verified_level')) is int and value['verified_level']>=goal['target_level']
                        and value.get('home_verified') is True):
                    if value.get('status')=='level_verified' and value.get('spending_submitted') is True:
                        entry['state']='target_verified';report['opened'].append(name)
                    else:
                        entry['state']='already_open'
                        if 'preparation' not in entry:report['attempted'].remove(name)
                else:
                    entry['state']=value.get('status','unverified');report['left'].append(name)
                    # max_operators is a resource-action budget, not a limit on
                    # reading a card / discovering an unavailable job. Release
                    # the reservation only for explicit no-effect outcomes.
                    pending=entry['state'] not in ('missions_pending','missions_and_materials_short') and any(
                        w in entry['state'] for w in ('pending','submission','submitted','effect_unverified','readback'))
                    if (not pending and not value.get('levels')
                            and not value.get('workshop_spending_submitted')
                            and value.get('spending_submitted') is False and all(m.get('battle_started') is False
                                  for m in value.get('mission_results',[]))):
                        if 'preparation' not in entry:report['attempted'].remove(name)
                        if value.get('home_verified') is not True:
                            from operator_batch_recovery_v1 import operator_anchor
                            entry['anchor']=operator_anchor(app,remaining)
                            if not entry['anchor']['verified']:
                                entry['next']='recover_current_page'
                                report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
                                return done('partial','模组未提交但现场未确认，保留剩余名单')
                        entry['next']='continue_independent'
                    elif value.get('status')=='level_verified' and type(value.get('verified_level')) is int and value.get('home_verified') is True:
                        entry['next']='continue_independent'
                    else:
                        entry['next']='reconcile_effect';report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
                        return done('partial','该干员存在未核清的模组/材料/战斗效果，停止进一步提交')
            sink.save(report)
        if not apply:
            report['not_scanned']=[r['name'] for r in rows if r['name'] not in visited]
            report['catalogue_overview']=planning_view(app,data,source,box,out,(
                b['readback'] for row in report['results'] for b in row['branches'] if b.get('readback')))
            uncertain=any(b.get('state') not in {'already_open','branch_unopened','needs_level','needs_promotion','materials_short',
                'missions_pending','missions_and_materials_short','locked','ready'} for r in report['results'] for b in r['branches'])
            incomplete=uncertain or bool(report['not_scanned']) or bool(report.get('not_in_owned_catalog'))
            return done('partial' if incomplete else 'succeeded',
                        '只读盘点未全核实，保留具体分支与未查名单' if incomplete else '本账号分支已分类，未执行培养')
        ok=(len(report['opened'])==limit if limit else not report['left'])
        if names:
            met={r['operator'] for r in report['results'] if r.get('state') in ('already_open','target_verified')}
            report['verified_targets']=[n for n in names if n in met]
            ok=all(n in met for n in names)
        return done('succeeded' if ok else 'partial','按本人目标验收；未能完成者保留原因')
    except (ValueError,KeyError,RuntimeError,OSError) as e:
        return done('partial',str(e))


def prepared_one(session,inputs,context,previous,operation,*,observed_box=None,catalogue=None):
    """Explicitly named goal: promotion/EXP and module missions are independent options."""
    from module_target_flow_v1 import inspect_named,develop_named
    from operator_threshold_v1 import ensure_threshold,authorization_for_goal
    from receiver_box_v1 import fresh_box
    from operator_module_queue_v1 import ROLES
    app=session.app;out=Path(session.output)/('named_prep_'+uuid4().hex)
    receipt=ReceiptStore(out/'result.json');r={'status':'checking'}
    def finish(ok,why):
        r.update(status='succeeded' if ok else 'partial',detail=why);receipt.save(r)
        return Result(r['status'],why,(str(receipt.path),),r)
    def idle():
        from datetime import datetime,timezone
        return session.owns_control(context.owner) and session.queue_idle() and datetime.now(timezone.utc)<datetime.fromisoformat(context.deadline)
    try:
        if not idle():return finish(False,'控制权或截止时间不允许操作')
        goal={k:inputs[k] for k in ('name','branch','module_title','target_level')}
        box=observed_box or fresh_box(app,out)
        data,source=catalogue or load_table(app,out)
        r.update(account=box['account'],box=box['evidence'],source=source)
        pairs=[(row,b) for row in inventory(data,box)['owned'] for b in row['branches'] if row['name']==goal['name']
               and b['branch']==goal['branch'] and b['module_title']==goal['module_title']]
        if len(pairs)!=1:return finish(False,'本人持有或当期具名分支未确认')
        row,b=pairs[0]
        if b['special'] or b['readiness'] in ('threshold_unknown','box_level_unknown'):return finish(False,'特殊分支、练度或门槛未核实')
        if b['readiness'] in ('needs_promotion','needs_level'):
            if not idle():return finish(False,'培养前控制权或截止时间已变')
            chars=json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
            role=ROLES.get((chars.get(row['id']) or {}).get('profession'))
            scope=authorization_for_goal(box['account'],row['id'],role,b['required_elite'],b['required_level'],
                    purpose='module_selected',source='module --operator --prepare: '+b['branch'])
            def remaining():
                if not idle():raise RuntimeError('本次具名培养的控制权或时限已变')
                return (datetime.fromisoformat(context.deadline)-datetime.now(timezone.utc)).total_seconds()
            from datetime import datetime,timezone
            prep=ensure_threshold(app,row['name'],role,b['required_elite'],b['required_level'],out/'threshold',
                                  expected_account=box['account'],remaining=remaining,spend_authorization=scope)
            r['preparation']=prep;receipt.save(r)
            if prep.get('status') not in ('threshold_verified','already_at_threshold'):return finish(False,'所需练度尚未确认')
        if not idle():return finish(False,'模组前控制权或截止时间已变')
        value=develop_named(app,goal,out/'module',expected_account=box['account'],
                            include_missions=inputs.get('include_missions',False),mission_job=inputs.get('mission_job'))
        r['module']=value
        return finish(value.get('home_verified') is True and type(value.get('verified_level')) is int
            and value['verified_level']>=goal['target_level'],str(value.get('status')))
    except (ValueError,KeyError,OSError,RuntimeError) as e:return finish(False,str(e))


def resolve_named(session,inputs,context,previous,operation):
    """Not in the preset is not the same as not supported."""
    from operator_module_queue_v1 import one_module
    app=session.app;name=inputs['operator']
    chars=json.loads((Path(app.MAA_ROOT)/'resource/battle_data.json').read_text('utf-8-sig'))['chars']
    catalog,source=load_table(app,None)
    # These rows translate metadata only, not account ownership or a level reading.
    ids=[dict(id=id,name=name,elite=None,level=None) for id,c in chars.items() if c.get('name')==name]
    candidates=inventory(catalog,{'own_opers':ids})['owned']
    explicit=bool(inputs.get('branch') or inputs.get('module_title'))
    observed_box=None
    if not explicit:
        from receiver_box_v1 import fresh_box
        from datetime import datetime,timezone
        if not session.owns_control(context.owner) or not session.queue_idle():
            return Result('partial','控制权未核实，未选择默认分支')
        remaining=(datetime.fromisoformat(context.deadline)-datetime.now(timezone.utc)).total_seconds()
        if remaining<=0:return Result('partial','时限已到，未选择默认分支')
        try:
            observed_box=fresh_box(app,session.output,timeout=min(360,remaining))
        except (OSError,ValueError,RuntimeError) as exc:
            return Result('partial','本人名单未核实，未选择默认分支',data=dict(detail=str(exc)))
        candidates=[r for r in inventory(catalog,observed_box)['owned'] if r['name']==name]
    branches=candidates[0]['branches'] if len(candidates)==1 else []
    actual=observed_box['account'] if observed_box else None
    selected,basis=select_branch(app,name,branches,actual,branch=inputs.get('branch'),title=inputs.get('module_title'))
    if selected is None:
        return Result('partial','未能唯一确定常规模组，请选择具名分支',data={
            'operator':name,'choices':[(b['branch'],b['module_title']) for b in branches],'catalogue':source})
    goal={k:selected[k] for k in ('name','branch','module_title')}
    goal.update({k:v for k,v in inputs.items() if k not in ('operator','branch','module_title')})
    if not explicit and len(branches)>1:
        from operator_module_queue_v1 import known
        from module_target_flow_v1 import inspect_named
        from operator_training_return_v1 import return_home
        store=AccountProgress(Path(app.BASE)/'runtime_state/accounts',actual)
        live=dict()
        for b in [selected,*[b for b in branches if b!=selected]]:
            cached=known(store,b)
            if type(cached) is int and cached>0:
                live[b['branch']]=cached
            elif (b['readiness'] in ('needs_promotion','needs_level') and type(candidates[0]['elite']) is int):
                live[b['branch']]=0  # Verified level excludes unlocking the published branch.
            elif b['special'] or b['readiness']!='needs_branch_read':
                live[b['branch']]=None
            elif session.owns_control(context.owner) and session.queue_idle() and datetime.now(timezone.utc)<datetime.fromisoformat(context.deadline):
                query={k:b[k] for k in ('name','branch','module_title')}
                read=inspect_named(app,query,expected_account=actual)
                home=app.goto_main_menu
                if not (home() if getattr(home,'_operator_domain_home',False) is True else return_home(app,home)):
                    return Result('partial','盘点后未核到首页，未提交默认分支')
                value=read.get('verified_level')
                live[b['branch']]=value if (read.get('account')==actual and read.get('identity_evidence')
                    and read.get('evidence') and type(value) is int and 0<=value<=3
                    and read.get('status') in ('already_at_target','branch_level_observed','ready','locked',
                              'materials_short','missions_pending','missions_and_materials_short')) else None
        if not live.get(selected['branch']):
            siblings=[v for branch,v in live.items() if branch!=selected['branch']]
            if any(type(v) is int and v>0 for v in siblings):
                return Result('skipped','该干员已有另一分支，默认推荐不会再开第二分支',
                              data=dict(operator=name,selected=selected['branch'],selection=basis,known=live))
            if any(v is None for v in siblings):
                return Result('partial','未能排除已有其他分支，未提交默认分支；如确需第二分支，请明确分支',
                              data=dict(operator=name,selected=selected['branch'],selection=basis,known=live))
    if goal.get('prepare'):return prepared_one(session,goal,context,previous,'module.one',
                                                observed_box=observed_box,catalogue=(catalog,source))
    goal.pop('prepare',None)
    if actual:
        from module_target_flow_v1 import develop_named
        if not (session.owns_control(context.owner) and session.queue_idle()
                and datetime.now(timezone.utc)<datetime.fromisoformat(context.deadline)):
            return Result('partial','控制权或时限改变，未提交')
        r=develop_named(app,goal,expected_account=actual,include_missions=goal.pop('include_missions',False),
                        mission_job=goal.pop('mission_job',None))
        reached=(r.get('status') in ('level_verified','already_at_target') and r.get('home_verified') is True
                 and type(r.get('verified_level')) is int and r['verified_level']>=goal['target_level'])
        return Result('succeeded' if reached else 'partial','模组：'+r['status'],
                      (str(Path(r['output'])/'result.json'),) if 'output' in r else (),
                      dict(r,branch_selection=basis))
    return one_module(session,goal,context,previous,'module.one')
