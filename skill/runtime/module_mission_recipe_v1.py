"""Explicit named-module stage missions, never generic farming.

Recipient-owned config: runtime_state/operator_module_mission_recipes.json.
Game-data snapshots are hash-bound extracted public tables, not account facts.
Only statically checkable squad restriction templates are supported initially.
Protocol: https://docs.maa.plus/zh-cn/protocol/copilot-schema.html
Data: https://github.com/Kengxxiao/ArknightsGameData
"""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import re
import shutil
from urllib.parse import urlparse
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import uuid

from account_progress_v1 import account
from ark_host.cooperation_v1 import atomic_json
from scan_retry_v1 import norm

CONFIG = 'runtime_state/operator_module_mission_recipes.json'
SUPPORTED = {'EquipmentSquadProEx', 'EquipmentSquadPro', 'EquipmentSquadNum',
             'EquipmentSkillCastStage', 'EquipmentEventStageMore','EquipmentSquadNoAnyDead'}


def clean(value):
    return re.sub(r'[^\w]', '', re.sub(r'<[^>]*>', '', str(value))).upper()


_TRAD = str.maketrans('戰鬥關題標準實環須編員場與餘滅數纍計達開癮癥薩茲繆約圖亞術醫輔裝衛擊殲僅於內總體敵歸時無敗',
                     '战斗关题标准实环须编员场与余灭数累计达开瘾症萨兹缪约图亚术医辅装卫击歼仅于内总体敌归时无败')
_TRAD.update(str.maketrans({'務':'务','聯':'联','適':'适','災':'灾','範':'范','圍':'围','禦':'御',
                           '釋':'释','療':'疗','幹':'干'}))
_STAGE = re.compile(r'(?<![A-Z0-9])(?:[A-Z]{1,6}-)+\d+(?:-\d+)*|(?<!\d)\d{1,2}-\d{1,2}(?!\d)')
_RATIO = re.compile(r'(?<!\d)(\d+)\s*/\s*(\d+)(?!\d)')


def task_text(value):
    return norm(re.sub(r'<[^>]*>', '', str(value))).translate(_TRAD)


def _distance_to_substring(pattern, text):
    previous = [0]*(len(text)+1)
    for i, left in enumerate(pattern, 1):
        current = [i]
        for j, right in enumerate(text, 1):
            current.append(min(previous[j]+1,current[-1]+1,previous[j-1]+(left!=right)))
        previous = current
    return min(previous)


def description_match(mission, text):
    """Soft-read prose only AFTER exact semantic/numeric anchors agree.

    A near sentence is never enough for a neighbouring stage, different quota,
    operator, skill, enemy, role restriction, mode, or negation. Missing critical
    labels need a same-frame OCR reread, not an edit-distance guess.
    """
    expected = task_text(mission['desc'])
    observed = _RATIO.sub('',task_text(text))
    expected_codes = set(_STAGE.findall(expected))
    if set(_STAGE.findall(observed)) != expected_codes:
        return None
    modes = ('标准实战环境','磨难险地环境','常规作战','突袭')
    if {v for v in modes if v in expected} != {v for v in modes if v in observed}:
        return None
    nums = lambda value: sorted(re.findall(r'\d+(?:\.\d+)?',_STAGE.sub('',value)))
    if nums(expected) != nums(observed):
        return None
    canonical, actual = clean(expected), clean(observed)
    roles = ('先锋','近卫','重装','狙击','术师','医疗','辅助','特种')
    if {v for v in roles if v in canonical} != {v for v in roles if v in actual}:
        return None
    for token in ('非助战','并上场','不可编入','不编入','仅可编入','至多','至少','必须编入','3星通关','不被击倒'):
        if token in canonical and token not in actual:
            return None
    for token in ('不','非','未','无','仅'):
        if canonical.count(token) != actual.count(token):
            return None
    owners = re.findall(r'非助战(.+?)(?=累计|并上场|并|的|$)',canonical)
    if any(name not in actual for name in owners):
        return None
    skills = re.findall(r'(?:使用|释放)(?:至少)?\d+次(.+)$',canonical)
    if not skills:
        skills = re.findall(r'(?:使用|释放)(.+?)\d+次',canonical)
    if any(name not in actual for name in skills):
        return None
    if mission.get('template')=='EquipmentEventStageMore':
        enemies = re.findall(r'(?:歼灭|击杀)(?:至少)?\d+(?:个|名)(.+)$',canonical)
        if not enemies or any(name not in actual for name in enemies):
            return None
    if canonical in actual:
        return 'exact_semantic_text'
    # At most two non-critical OCR glyph edits, with all critical invariants
    # already checked above. Extra logos before/after the sentence are ignored.
    allowance = 1 if len(canonical)<50 else 2
    return 'anchored_ocr_tolerance' if _distance_to_substring(canonical,actual)<=allowance else None


def mission_total(mission):
    if mission.get('jumpStageId'):
        return 1
    index = {'EquipmentCharKilled':1,'EquipmentDamageTotal':1,'EquipmentSkillCast':2,
             'EquipmentDeployTotal':0,'EquipmentSkillCastBattle':0}.get(mission.get('template'))
    parameters = mission.get('paramList') or []
    if index is not None and len(parameters)>index and str(parameters[index]).isdigit():
        return int(parameters[index])
    return None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def local(root, raw):
    path = Path(raw)
    path = (path if path.is_absolute() else root / path).resolve()
    path.relative_to(root.resolve())
    return path


def source_url(url, kind):
    p = urlparse(str(url))
    if p.scheme != 'https' or p.username or p.password or p.query or p.fragment:
        return False
    if kind == 'data':
        return p.hostname == 'raw.githubusercontent.com' and bool(re.fullmatch(
            r'/Kengxxiao/ArknightsGameData/[0-9a-f]{40}/zh_CN/gamedata/excel/(uniequip_table|stage_table)\.json', p.path))
    return ((p.hostname == 'prts.maa.plus' and bool(re.fullmatch(r'/copilot/(?:get/)?[0-9]+', p.path)))
            or (p.hostname == 'raw.githubusercontent.com' and bool(re.fullmatch(
                r'/MaaAssistantArknights/MaaAssistantArknights/[0-9a-f]{40}/resource/copilot/[^/]+\.json', p.path))))


def snapshot(root, entry, kind):
    if not isinstance(entry, dict) or not source_url(entry.get('source'), kind):
        raise ValueError('canonical pinned data / MAA job source required')
    path = local(root, entry['path'])
    if not re.fullmatch(r'[0-9a-fA-F]{64}', str(entry.get('sha256', ''))) or digest(path) != entry['sha256'].lower():
        raise ValueError('snapshot/job hash mismatch')
    return path, json.loads(path.read_text('utf-8-sig'))


def load(app, goal, identity):
    root = Path(app.BASE).resolve()
    config = json.loads((root / CONFIG).read_text('utf-8-sig'))
    if config.get('enabled') is not True or account(**config['account']) != identity:
        raise ValueError('mission recipe disabled or account mismatch')
    _, equip = snapshot(root, config['game_data']['uniequip_table'], 'data')
    _, stages = snapshot(root, config['game_data']['stage_table'], 'data')
    commits = {urlparse(config['game_data'][key]['source']).path.split('/')[3]
               for key in ('uniequip_table', 'stage_table')}
    if len(commits) != 1:
        raise ValueError('configured game tables have different source revisions')
    chars = json.loads((Path(app.MAA_ROOT) / 'resource/battle_data.json').read_text('utf-8'))['chars']
    return join(root, goal, equip, stages, chars, config.get('recipes', []))


def join(root, goal, equip, stages, chars, configured):
    ids = [cid for cid, row in chars.items() if row.get('name') == goal['name']]
    if len(ids) != 1:
        raise ValueError('mission operator identity not unique')
    matches = [v for v in equip['equipDict'].values() if v.get('charId') == ids[0]
               and clean(str(v.get('typeName1')) + '-' + str(v.get('typeName2'))) == clean(goal['branch'])
               and v.get('uniEquipName') == goal.get('module_title')]
    if len(matches) != 1:
        raise ValueError('game data does not identify exact named branch')
    entry = matches[0]
    missions = [equip['missionList'][mid] for mid in entry['missionList']]
    if len(missions) != 2:
        raise ValueError('unsupported module mission layout')
    recipes = [r for r in configured if r.get('operator') == goal['name']
               and r.get('branch') == goal['branch'] and r.get('equip_id') == entry['uniEquipId']]
    return root, missions, recipes, stages['stages'], chars, ids[0]


def fetch_json(app, url):
    p = urlparse(url)
    if p.scheme != 'https' or p.hostname != 'prts.maa.plus':
        raise ValueError('only canonical MAA job endpoint is permitted')
    existing = getattr(app, '_fetch_prts_json', None)
    if callable(existing):
        return existing(url, timeout=15)
    with urlopen(Request(url, headers={'User-Agent':'Arknights-Automation-Module/1'}), timeout=15) as response:
        raw = response.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('MAA job response too large')
    return json.loads(raw)


def verify_revision(app, names, sources):
    """A set containing None is not revision evidence. Local bundles need a
    client/revision manifest whose hashes match all three actual source files.
    """
    commits = {s.get('commit') for s in sources}
    if len(commits) == 1 and re.fullmatch(r'[0-9a-f]{40}', str(next(iter(commits)))):
        return dict(verified=True, kind='public_commit', commit=next(iter(commits)))
    if commits != {None}:
        return dict(verified=False, status='mission_game_data_revision_mismatch')
    root = Path(app.BASE).resolve()
    client = getattr(app, 'PKG', None)
    manifests = {str(s['manifest']) for s in sources if s.get('manifest')}
    if len(manifests) > 1:
        return dict(verified=False, status='mission_game_data_revision_mismatch')
    try:
        manifest_path = (local(root, next(iter(manifests))) if manifests else
                         root / 'recipient_resources/gamedata' / str(client) / 'manifest.json')
        if not manifest_path.is_file() or manifest_path.stat().st_size > 1024 * 1024:
            raise ValueError('same-version local manifest missing or oversized')
        manifest = json.loads(manifest_path.read_text('utf-8-sig'))
        if (not isinstance(client, str) or not client or manifest.get('client') != client
                or not isinstance(manifest.get('revision'), str) or not manifest['revision'].strip()):
            raise ValueError('local manifest client/revision unverified')
        for name, source in zip(names, sources):
            entry = manifest['tables'][name]
            claimed = entry.get('sha256') if isinstance(entry, dict) else entry
            path = local(root, source['path'])
            path.relative_to(manifest_path.parent.resolve())
            if (not re.fullmatch(r'[a-fA-F0-9]{64}', str(claimed)) or not path.is_file()
                    or digest(path) != claimed.lower() or str(source.get('sha256', '')).lower() != claimed.lower()):
                raise ValueError('local table does not match manifest hash: ' + name)
            if isinstance(entry, dict) and entry.get('path'):
                declared = (manifest_path.parent / entry['path']).resolve()
                if declared != path:
                    raise ValueError('local manifest table path mismatch: ' + name)
        return dict(verified=True, kind='recipient_manifest', revision=manifest['revision'],
                    manifest=str(manifest_path), manifest_sha256=digest(manifest_path))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        return dict(verified=False, status='mission_game_data_revision_unverified', detail=str(exc))


def job_rank(recipe):
    """Only rank jobs already proven to target the exact same mission."""
    meta = recipe.get('quality') or {}
    def number(*keys):
        for key in keys:
            try:
                value = float(meta.get(key))
                if value >= 0 and value != float('inf'):
                    return value
            except (ValueError, TypeError):
                pass
        return 0
    try:
        stable_id = int(recipe.get('job_id'))
    except (ValueError, TypeError):
        stable_id = 2**63
    return (0 if meta.get('uploader') == '自在道爷' else 1,
            -number('rating_level'), -number('rating_ratio'),
            -number('views', 'usage_count', 'usages'), -number('hot_score'),
            stable_id, str((recipe.get('job') or {}).get('path', '')))


def same_skill_cumulative(missions,pending):
    """Use this exact branch's designated mainline job for the remaining skill counter only."""
    for counter in missions:
        if counter['uniEquipMissionId'] not in pending or counter.get('jumpStageId') or counter.get('template')!='EquipmentSkillCastBattle':continue
        a=counter.get('paramList') or []
        if len(a)!=4 or not str(a[0]).isdigit() or not 1<=int(a[0])<=5 or not str(a[2]).isdigit() or int(a[2])<1:continue
        for designated in missions:
            b=designated.get('paramList') or []
            if (designated.get('uniEquipId')==counter.get('uniEquipId') and designated.get('template')=='EquipmentSkillCastStage'
                and len(b)==5 and a[1]==b[2] and a[3]==b[4] and str(b[3]).isdigit() and int(b[3])>=int(a[2])
                and re.fullmatch(r'main_0[1-9]-\d+',designated.get('jumpStageId') or '')
                and b[1]==designated['jumpStageId']):
                return designated,counter
    return None


def discover(app, goal, identity, output, *, current, fetch=None):
    """Discover strongly matching finished jobs; rank within the same target.

    Uses the shared public-table loader (same commit/client) and canonical MAA
    query/get endpoints. Writes only private downloaded evidence and jobs; it
    does not edit the recipient's configured plan or create a persistent recipe.
    """
    from module_inventory_v1 import load_game_table
    root = Path(app.BASE).resolve()
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    fetch = fetch or (lambda url:fetch_json(app, url))
    tables = []
    sources = []
    names = ('uniequip_table.json', 'stage_table.json', 'character_table.json')
    for name in names:
        data, source = load_game_table(app, name)
        tables.append(data)
        sources.append(source)
    revision = verify_revision(app, names, sources)
    if not revision.get('verified'):
        return dict(status=revision['status'], sources=sources, revision=revision)
    bundle = join(root, goal, *tables, [])
    _, missions, _, stages, chars, own_id = bundle
    before = read_progress(app,current.get('requirements_frame') or {},missions)
    if before is None:
        return dict(status='mission_conditions_or_progress_unverified', sources=sources)
    pending = {v['mission_id'] for v in before if not v['complete']}
    available = [m for m in missions if m['uniEquipMissionId'] in pending
                 and m.get('jumpStageId') and m.get('template') in SUPPORTED]
    reuse=same_skill_cumulative(missions,pending) if not available else None
    if reuse:available=[reuse[0]]
    if not available:
        cumulative = any(m['uniEquipMissionId'] in pending and not m.get('jumpStageId') for m in missions)
        return dict(status='cumulative_mission_adapter_required' if cumulative else 'mission_type_unsupported', sources=sources)
    mission = sorted(available, key=lambda m:m['uniEquipMissionSort'])[0]
    stage = stages.get(mission['jumpStageId']) or {}
    if not stage.get('code'):
        return dict(status='mission_stage_mapping_unverified', sources=sources)
    candidates = {}
    queries = []
    for document in dict.fromkeys((goal['name'], goal.get('module_title') or goal['name'])):
        for page in range(1, 4):
            query = urlencode(dict(page=page, limit=30, desc='true', orderBy='hot',
                                   document=document, levelKeyword=mission['jumpStageId']))
            url = 'https://prts.maa.plus/copilot/query?' + query
            response = fetch(url)
            if response.get('status_code') != 200:
                return dict(status='mission_job_search_unavailable', sources=sources)
            data = response.get('data') or {}
            rows = data.get('data') or []
            queries.append(dict(url=url, total=data.get('total'), received=len(rows)))
            for row in rows:
                if row.get('available') is not True:
                    continue
                try:
                    content = json.loads(row['content']) if isinstance(row.get('content'), str) else row['content']
                    own = any(v.get('name') == goal['name'] for v in content.get('opers', []))
                    if own and content.get('stage_name') in {stage['stageId'], stage.get('levelId'), stage['code']}:
                        candidates[int(row['id'])] = row
                except (ValueError, KeyError, TypeError):
                    continue
            if data.get('has_next') is False or type(data.get('total')) is int and data['total'] <= page * 30:
                break
            if page == 3:
                return dict(status='mission_job_search_incomplete', sources=sources, queries=queries)
    if len(candidates) > 12:
        return dict(status='mission_job_candidates_exceed_review_bound', sources=sources, queries=queries)
    valid = {}
    rejects = []
    job_dir = root / 'copilot_jobs/module-mission-discovery' / uuid.uuid4().hex
    job_dir.mkdir(parents=True, exist_ok=True)
    for job_id in sorted(candidates):
        url = 'https://prts.maa.plus/copilot/get/' + str(job_id)
        response = fetch(url)
        row = response.get('data') or {}
        if response.get('status_code') != 200 or row.get('available') is not True or row.get('id') != job_id:
            rejects.append(dict(id=job_id, reason='full_job_unavailable'))
            continue
        try:
            job = json.loads(row['content']) if isinstance(row.get('content'), str) else row['content']
            path = job_dir / (str(job_id) + '.json')
            atomic_json(path, job)
            sha = digest(path)
            recipe = dict(operator=goal['name'], branch=goal['branch'], equip_id=mission['uniEquipId'],
                mission_id=mission['uniEquipMissionId'], mission_desc=mission['desc'], module_title=goal.get('module_title'),
                stage_id=stage['stageId'], stage_code=stage['code'], max_battles=1,
                job=dict(path=str(path), sha256=sha, source=url), job_id=job_id,
                quality={k:row.get(k) if row.get(k) is not None else candidates[job_id].get(k) for k in
                         ('uploader','rating_level','rating_ratio','views','usage_count','usages','hot_score')})
            if reuse:recipe['counter_mission_id']=reuse[1]['uniEquipMissionId']
            # Do not guess advanced chapter difficulty from "Start" alone.
            if '常规作战' in mission['desc']:
                recipe['normal_detail_tokens'] = ['险地作战']
            elif '标准实战环境' in mission['desc']:
                recipe['normal_detail_tokens'] = ['磨难险地环境']
            validate_job(recipe, mission, stages, chars, own_id, root)
            if sha not in valid or job_rank(recipe) < job_rank(valid[sha]):
                valid[sha] = recipe
        except (ValueError, KeyError, TypeError, OSError) as exc:
            rejects.append(dict(id=job_id, reason=str(exc)))
    ranked = sorted(valid.values(), key=job_rank)
    diagnostics = dict(sources=sources, revision=revision, queries=queries, rejected=rejects, matching_jobs=len(valid),
                       ranked_jobs=[dict(id=r['job_id'], source=r['job']['source'], quality=r['quality']) for r in ranked],
                       account=identity, operator=goal['name'], branch=goal['branch'])
    atomic_json(out / 'discovery.json', diagnostics)
    if not ranked:
        return dict(diagnostics, status='mission_matching_job_unavailable')
    return dict(diagnostics, status='ready', bundle=(root, missions, ranked, stages, chars, own_id))


def visual_lines(rows,band=13):
    """Group fragments by baseline first, then read left to right within the same slot."""
    groups=[]
    for t,x,y in sorted(rows,key=lambda r:(r[2],r[1])):
        if not groups or y-groups[-1][0]>band:groups.append((y,[]))
        groups[-1][1].append((x,t))
    return [(task_text(''.join(t for x,t in sorted(fragments,key=lambda r:r[0]))),y) for y,fragments in groups]


def slot_ratios(lines):
    values={tuple(map(int,m.groups())) for t,_ in lines for m in _RATIO.finditer(t)}
    for (a,y),(b,yy) in zip(lines,lines[1:]):
        if not 0<yy-y<=72:continue
        # Only an explicitly parenthesized counter at the end of one
        # description line and beginning of the next; never borrow digits
        # from another task, an ingredient, a stage label or another column.
        for left,right in ((r'\((\d+)/$',r'^(\d+)\)'),(r'\((\d+)$',r'^/(\d+)\)')):
            l=re.search(left,a);r=re.match(right,b)
            if l and r:values.add((int(l[1]),int(r[1])))
    return values


def progress(rows, missions):
    from operator_module_queue_v1 import region
    result = []
    for mission in sorted(missions, key=lambda x: x['uniEquipMissionSort']):
        sort = mission['uniEquipMissionSort']
        if sort not in (1, 2):
            return None
        box = (235, 170, 1050, 460) if sort == 1 else (235, 450, 1050, 800)
        lines = sorted(region(rows,box),key=lambda x:(x[2],x[1]))
        texts = [s for s,_,_ in lines]
        desc_lines=visual_lines([r for r in lines if r[2]>=(280 if sort==1 else 570)])
        description = ''.join(s for s,y in desc_lines)
        matched = description_match(mission,description) or description_match(mission,
            ''.join(t for t,_,y in lines if y>=(280 if sort==1 else 570)))
        if not matched:
            return None
        completed_flag = any(task_text(t) in {'任务已完成','任务己完成'} for t in texts)
        ratios=slot_ratios(desc_lines)|{tuple(map(int,m.groups())) for t in texts for m in _RATIO.finditer(task_text(t))}
        expected_total = mission_total(mission)
        if len(ratios)>1:
            return None
        if ratios:
            current,total=next(iter(ratios))
            if not 0<=current<=total or total<=0 or expected_total is not None and total!=expected_total:
                return None
            if completed_flag and current!=total:
                return None
            complete=current==total
            source='visible_task_counter'
        elif completed_flag:
            current=total=expected_total or 1
            complete=True
            source='completed_flag_and_catalogue_total' if expected_total else 'completed_flag'
        else:
            return None
        result.append(dict(mission_id=mission['uniEquipMissionId'], complete=complete,
                           progress=current,total=total,template=mission['template'],
                           progress_source=source,description_match=matched))
    return result


def read_progress(app,frame,missions):
    """Retry failed task reads on the same saved frame, separately by slot."""
    rows=frame.get('items') or []
    result=progress(rows,missions)
    if result is not None:return result
    from scan_retry_v1 import recover
    expanded=list(rows)
    for box in ((235,170,1050,460),(235,450,1050,800)):
        expanded=recover(app,frame.get('screenshot'),expanded,roi=box)
    return progress(expanded,missions)


def named_trial_panel(rows,goal):
    """The trial's Go button doesn't pay for the module. Bind its exact title
    and two mission slots; read_progress separately binds both full conditions."""
    from operator_module_queue_v1 import module_prompt
    exact=module_prompt(rows,goal,1,trial_only=True)
    return bool(exact and all(any(task_text(t) in ('任务','任务已完成','任务己完成') and
                   235<x<1050 and lo<y<hi for t,x,y in rows) for lo,hi in ((170,280),(450,570))))


def reconciled_progress(app,goal,identity,pending,observed):
    """An interrupted *result writer* needn't replay a paid battle. Compare
    the exact native intent, recorded before/after, and a fresh named counter."""
    from module_inventory_v1 import load_game_table
    try:
        if (observed.get('account')!=identity or observed.get('operator')!=goal['name']
            or observed.get('branch')!=goal['branch'] or not observed.get('identity_evidence')
            or not observed.get('charId') or app._maa_task_queue_running() is not False):return None
        out=Path(pending['output']).resolve(strict=True)
        out.relative_to((Path(app.BASE)/'outputs').resolve())
        receipt=json.loads((out/'receipt.json').read_text('utf8'));intent=receipt['intent']
        source=receipt['target']
        if (any(source.get(k)!=goal.get(k) for k in ('name','branch','module_title')) or
                receipt.get('battle_started') is not True or receipt.get('battle_result') not in ('perfect','cleared')
                or not all(intent.get(k) and intent[k]==pending.get(k) for k in ('mission_id','stage_id','job_sha256','job_snapshot'))
                or Path(intent['job_snapshot']).resolve()!=out/'selected_job.json'
                or digest(out/'selected_job.json')!=intent['job_sha256']):return None
        for key in ('before_frame','after_frame'):
            Path(receipt[key]).resolve(strict=True).relative_to(out)
        data,_=load_game_table(app,'uniequip_table.json')
        ids=[k for k,row in data['equipDict'].items() if row.get('charId')==observed['charId']
             and row.get('uniEquipName')==goal['module_title'] and
             clean(str(row.get('typeName1'))+str(row.get('typeName2')))==clean(goal['branch'])]
        if len(ids)!=1:return None
        missions=[r for r in data['missionList'].values() if r.get('uniEquipId')==ids[0]]
        frame=observed['requirements_frame'];fresh=Path(frame['screenshot']).resolve(strict=True)
        prior_after=Path(receipt['after_frame']).resolve(strict=True)
        if fresh==prior_after or fresh.stat().st_mtime_ns<prior_after.stat().st_mtime_ns:return None
        now=read_progress(app,frame,missions)
        key=pending['mission_id']
        def one(rows):
            values=[r for r in rows if r.get('mission_id')==key]
            if len(values)!=1:raise ValueError('nonunique counter')
            return values[0]
        a,b,c=map(one,(receipt['before'],receipt['after'],now))
        if not (a['total']==b['total']==c['total'] and 0<=a['progress']<b['progress']<=c['progress']<=c['total']):return None
        return dict(mission_id=key,before=a['progress'],after=b['progress'],current=c['progress'],total=c['total'],
                    source=str(out/'receipt.json'),fresh_evidence=frame['screenshot'],battle_replayed=False)
    except (KeyError,ValueError,TypeError,RuntimeError,OSError,AttributeError):return None


def validate_job(recipe, mission, stages, chars, own_id, root):
    if not mission.get('jumpStageId'):
        raise ValueError('no designated stage; cumulative mission needs a specific adapter')
    if mission.get('template') not in SUPPORTED:
        raise ValueError('mission condition template not statically supported')
    stage = stages.get(mission['jumpStageId'])
    if not stage or stage.get('stageId') != mission['jumpStageId'] or not stage.get('code'):
        raise ValueError('designated stage data missing')
    same_code = [v for v in stages.values() if v.get('code') == stage['code']
                 and v.get('difficulty') == stage.get('difficulty')]
    if stage.get('difficulty') != 'NORMAL':
        raise ValueError('ordinary designated stage required')
    if recipe.get('mission_id') != mission['uniEquipMissionId'] or recipe.get('mission_desc') != mission['desc']:
        raise ValueError('recipe does not bind exact current mission conditions')
    if recipe.get('stage_id') != stage['stageId'] or recipe.get('stage_code') != stage['code']:
        raise ValueError('recipe stage differs from public game-data jumpStageId')
    if recipe.get('max_battles') != 1:
        raise ValueError('initial recipe supports one explicitly bounded stage attempt')
    path, job = snapshot(root, recipe['job'], 'job')
    path.relative_to(root / 'copilot_jobs')
    # Modern story environments share a display code and NORMAL enum. The
    # precise jumpStageId/levelId still identifies the standard environment;
    # do not reject it merely because easy/tough variants have the same code.
    allowed_ids = {stage['stageId'], stage.get('levelId')}
    if len(same_code)==1:
        allowed_ids.add(stage['code'])
    if job.get('stage_name') not in allowed_ids or not isinstance(job.get('actions'), list) or not job['actions']:
        raise ValueError('MAA job does not target exact designated stage')
    own = chars[own_id]['name']
    opers = job.get('opers') or []
    groups = job.get('groups') or []
    names = {v.get('name'): v for v in chars.values() if v.get('name')}
    if sum(v.get('name') == own for v in opers) != 1 or not any(
            a.get('type') == 'Deploy' and a.get('name') == own for a in job['actions']):
        raise ValueError('own mission operator must be explicit and deployed')
    own_entry = next(v for v in opers if v.get('name') == own)
    doc_title=clean(task_text((job.get('doc') or {}).get('title','')))
    exact_module_job=(clean(own) in doc_title and '模组' in doc_title and
                      any(clean(task_text(s)) in doc_title for s in (recipe.get('branch'),recipe.get('module_title'))
                          if s and clean(task_text(s))))
    if (own_entry.get('requirements') or {}).get('module', -1) not in (-1, 0, None):
        raise ValueError('job requires an already-developed own module')
    alternatives = opers + [v for g in groups for v in g.get('opers', [])]
    if any(v.get('name') not in names for v in alternatives):
        raise ValueError('unknown job operator/alternative')
    if any(v.get('name') == own for g in groups for v in g.get('opers', [])):
        raise ValueError('mission operator cannot be an optional group alternative')
    parameters = mission.get('paramList') or []
    template = mission['template']
    if len(parameters) not in (3,4,5) or parameters[0] != '3' or parameters[1] != stage['stageId']:
        raise ValueError('mission parameter schema unverified')
    if template == 'EquipmentSkillCastStage':
        if len(parameters) != 5 or parameters[4] != own_id or not parameters[3].isdigit() or not 1 <= int(parameters[3]) <= 20:
            raise ValueError('mission skill/count binding unverified')
        skills = chars[own_id].get('skills') or []
        slots = [i + 1 for i, skill in enumerate(skills)
                 if (skill.get('skillId') if isinstance(skill, dict) else skill) == parameters[2]]
        if len(slots) != 1 or own_entry.get('skill') != slots[0]:
            raise ValueError('job selects the wrong mission skill')
        required = int(parameters[3])
        manual = sum(a.get('type') == 'Skill' and a.get('name') == own for a in job['actions'])
        usage, times = own_entry.get('skill_usage'), own_entry.get('skill_times')
        bounded = usage == 2 and type(times) is int and required <= times <= 20
        # Finished jobs commonly print “干员名Y模组” rather than the full
        # profession code. Only the exact named person's one unambiguous
        # branch qualifies; stage, native skill slot and deployment were
        # independently bound above. SkillUsage 1 means “when ready”, not
        # proof of N casts: only the game's post-battle counter settles this.
        compact_title=clean(task_text((job.get('doc') or {}).get('title','')))
        tags=set(re.findall(r'([XYΔ])模(?:组)?',compact_title))
        suffix=str(recipe.get('branch','')).rsplit('-',1)[-1]
        shorthand=(suffix in ('X','Y','Δ') and tags=={suffix} and
                   re.search(re.escape(clean(task_text(own)))+r'(?:的)?'+re.escape(suffix)+r'模',compact_title) is not None)
        if manual < required and not bounded and not ((exact_module_job or shorthand) and usage==1):
            raise ValueError('job does not specify required own skill action count')
    elif template in {'EquipmentEventStageMore','EquipmentSquadNoAnyDead'}:
        if template=='EquipmentSquadNoAnyDead' and (len(parameters)!=3 or parameters[2]!=own_id):
            raise ValueError('no-death mission operator binding unverified')
        if template=='EquipmentEventStageMore' and (
                len(parameters) != 5 or parameters[2] != own_id or not parameters[4].isdigit()
                or not 1 <= int(parameters[4]) <= 999 or not re.fullmatch(
                    r'DEATHDETAIL,' + re.escape(own_id) + r',enemy_[A-Za-z0-9_]+', parameters[3])):
            raise ValueError('specified enemy attribution condition is unsupported')
        doc = job.get('doc') or {}
        text = clean(task_text(str(doc.get('title',''))+str(doc.get('details',''))))
        condition = clean(task_text(mission['desc'].split('且',1)[-1]))
        if template=='EquipmentSquadNoAnyDead':
            text=text.replace('所有干员','全员')
            condition=condition.replace('所有干员','全员')
        named_module = clean(own) in text and any(clean(v) in text for v in
            (recipe['branch'], recipe.get('module_title') or '', '模组') if v)
        if not exact_module_job and (not named_module or condition not in text):
            raise ValueError('finished-job source must explicitly state this named module '+
                             ('no-death condition' if template=='EquipmentSquadNoAnyDead' else 'enemy condition'))
        # Source qualification proves neither kill ownership nor no-death effect.
    elif len(parameters) != 4 or parameters[2] != own_id:
        raise ValueError('mission operator parameter unverified')
    others = [v for v in alternatives if v.get('name') != own]
    professions = {names[v['name']].get('profession') for v in others}
    if template == 'EquipmentSquadProEx':
        forbidden = set(parameters[3].split(';'))
        known_roles = {'PIONEER','WARRIOR','TANK','SNIPER','CASTER','MEDIC','SUPPORT','SPECIAL'}
        if not forbidden or not forbidden <= known_roles or professions & forbidden:
            raise ValueError('job violates excluded professions')
    elif template == 'EquipmentSquadPro':
        m = re.fullmatch(r'(\d+),([A-Z;]+)', parameters[3])
        if not m or not professions <= set(m[2].split(';')) or len(opers) + len(groups) > int(m[1]) + 1:
            raise ValueError('job violates allowed professions/squad count')
    elif template == 'EquipmentSquadNum' and (not parameters[3].isdigit() or len(opers) + len(groups) > int(parameters[3]) + 1):
        raise ValueError('job violates squad count')
    cost = stage.get('apCost')
    if type(cost) is not int or cost < 0:
        raise ValueError('designated stage cost unverified')
    return path, stage


def mission_go(rows, box):
    left,top,right,bottom=box
    pts={(x,y) for t,x,y in rows if left<x<right and top<y<bottom
         and re.fullmatch(r'前往[>＞〉›»→❯]*',re.sub(r'\s+','',str(t)))}
    return pts.pop() if len(pts)==1 else None


def _detail_observation(rows,stage,recipe):
    import unicodedata
    label=lambda t:clean(unicodedata.normalize('NFKC',str(t)))
    labels={label(t) for t,x,y in rows if 1100<x<1910 and 100<y<400}
    if label(stage['code']) not in labels and label('OPERATION'+stage['code']) not in labels:return None
    starts={(x,y) for t,x,y in rows if label(t)==label('开始行动') and x>1350 and y>800}
    if len(starts)!=1 or any(label(t) in {'开始突袭','沙盘推演','常规作战','常规模式','普通模式'} for t,_,y in rows if y>800):return None
    header={label(t) for t,x,y in rows if 1180<x<1410 and 110<y<155}
    if header & {'磨难','险地','突袭','故事','剧情'}:return None
    tokens=recipe.get('normal_detail_tokens',[])
    if not isinstance(tokens,list) or any(not isinstance(t,str) or not t for t in tokens):return None
    # The live standard chapter header is a state; an older lower button
    # names a destination. A matching state may stand in only for that old
    # standard-mode token, not for arbitrary configured requirements.
    standard='标准' in header
    chapter=re.match(r'main_(\d+)-',stage['stageId'])
    if chapter and int(chapter[1])>=10 and not (standard or tokens):return None
    all_labels={label(t) for t,_,_ in rows}
    if any(label(t) not in all_labels and not (standard and t in ('险地作战','磨难险地环境')) for t in tokens):return None
    b={(int(m[1]),int(m[2])) for t,x,y in rows if x>1550 and y<110
       and (m:=re.fullmatch(r'\s*(\d{1,4})\s*/\s*(\d{1,4})\s*',unicodedata.normalize('NFKC',str(t)))) and int(m[2])>0}
    return b.pop() if len(b)==1 else None


def detail(app, stage, output, recipe):
    from module_target_flow_v1 import _shot
    from scan_retry_v1 import recover
    prior=None
    for i in range(9):
        f=_shot(app,output,'detail_'+str(i))
        rows=f['items'];value=_detail_observation(rows,stage,recipe)
        if value is None and rows and any(x>1250 and y>800 and '开始' in str(t) for t,x,y in rows):
            expanded=recover(app,f['screenshot'],rows,roi=(1180,25,1910,290))
            value=_detail_observation(expanded,stage,recipe)
        if value is not None and prior and prior[0]==value and prior[1]!=f['screenshot']:
            return dict(stamina=value[0],frames=[prior[1],f['screenshot']])
        prior=(value,f['screenshot']) if value is not None else None
        if i<8:app.wait(.4 if prior else .75)
    return None  # a loading frame is not a defeat and never triggers a second Go tap


def reopen_designated_map(app,stage,out):
    """No battle/formation input here. Use known chapter navigation and an exact map label."""
    from module_target_flow_v1 import _shot,_tap
    match=re.fullmatch(r'main_(0[1-9])-\d+',stage['stageId'])
    if not match or stage.get('difficulty')!='NORMAL':return False
    # A completed trial still prints "5-3" on its unlock pane. An isolated
    # chapter-prefix match there is not a map. Leave the known operator domain
    # before using the ordinary chapter navigation.
    if app._maa_task_queue_running() is not False:return False
    chapter=int(match[1]);native_used=False
    if callable(getattr(app,'goto_terminal_main',None)) and callable(getattr(app,'_maa_install_root',None)):
        # MAA StageNavigationTask::chapter_wayfinding uses the chapter-only
        # ProcessTask EpisodeN. It does not start Fight or spend stamina.
        from maa_utility_custom_v1 import _submit
        resources=Path(app._maa_install_root())/'resource/tasks/tasks.json'
        item='Episode'+str(chapter)
        spec=json.loads(resources.read_text('utf-8-sig')).get(item,{})
        if spec.get('baseTask')==f'{chapter:02d}@EpisodeNew' and spec.get('sub')==['ToChapterNew@StageTheme']:
            if not app.goto_terminal_main():return False
            receipt=_submit(app,'Custom',dict(task_names=[item]),'module_chapter_only',out/'chapter_navigation',timeout=100)
            native_used=receipt.get('status')=='native_completed_effect_pending' and not receipt.get('timed_out')
            if not native_used:return False
    if not native_used and (not app.goto_main_menu() or not app.goto_chapter(chapter)):return False
    direction=1;seen=set()
    for i in range(14):
        if app._maa_task_queue_running() is not False:return False
        f=_shot(app,out,'counter_map_'+str(i));rows=f['items']
        if any('开始行动' in str(t) or '是否' in str(t) or '确认' in str(t) for t,x,y in rows):return False
        pos=app._find_stage_node_text(rows,stage['code'])
        if pos and any(clean(t)==clean(stage['code']) for t,x,y in rows):
            _tap(app,pos);return True
        labels=tuple(sorted({str(t).strip() for t,x,y in rows if re.fullmatch(str(int(match[1]))+r'-\d+',str(t).strip())}))
        if len(labels)<2:
            if native_used and not seen and i<2:app.wait(.75);continue
            return False
        if labels in seen:
            if direction==-1:return False
            direction=-1;seen.clear()
        seen.add(labels);start,end=(1450,640) if direction==1 else (640,1450)
        app.swipe(start,570,end,570,550);app.wait(.7)
    return False


def run(app, goal, identity, output, *, current=None, before_submit=None, job_path=None):
    from module_target_flow_v1 import inspect_named, _shot, _tap, _requirements
    from operator_module_queue_v1 import point
    out = Path(output)
    out.mkdir(parents=True, exist_ok=True)
    result = dict(status='mission_adapter_unavailable', battle_started=False, target=goal)
    def done(status, **facts):
        result.update(status=status, **facts)
        atomic_json(out / 'receipt.json', result)
        return result
    try:
        current = current or inspect_named(app, goal, out / 'before', expected_account=identity)
        if (current.get('account') != identity or current.get('operator') != goal['name']
                or current.get('branch') != goal['branch'] or app._maa_task_queue_running() is not False):
            return done('mission_account_or_scene_unverified')
        if (Path(app.BASE) / CONFIG).is_file():
            root, missions, recipes, stages, chars, own_id = load(app, goal, identity)
        else:
            if job_path is not None:
                return done('mission_explicit_job_needs_matching_recipe')
            discovered = discover(app, goal, identity, out / 'discovery', current=current)
            if discovered.get('status') != 'ready':
                return done(discovered['status'], discovery=discovered)
            root, missions, recipes, stages, chars, own_id = discovered.pop('bundle')
            result['discovery'] = discovered
        fresh = _shot(app, out, 'requirements_before')
        from operator_module_queue_v1 import evaluate
        if not named_trial_panel(fresh['items'],goal) and evaluate(app,fresh,lambda rows:_requirements(rows,goal,1),(50,160,1900,1065)) is None:
            return done('mission_requirements_unverified')
        before = read_progress(app,fresh,missions)
        if before is None:
            return done('mission_conditions_or_progress_unverified')
        result.update(before=before, before_frame=fresh['screenshot'])
        if all(v['complete'] for v in before):
            return done('missions_verified_complete')
        pending = {v['mission_id'] for v in before if not v['complete']}
        reuse=same_skill_cumulative(missions,pending)
        candidates = [r for r in recipes if r.get('mission_id') in pending or (reuse and
            r.get('mission_id')==reuse[0]['uniEquipMissionId'] and r.get('counter_mission_id')==reuse[1]['uniEquipMissionId'])]
        if job_path is not None:
            requested = local(root, job_path)
            candidates = [r for r in candidates if local(root, r['job']['path']) == requested]
            if not candidates:
                return done('mission_explicit_job_needs_matching_recipe')
        if not candidates:
            discovered = discover(app, goal, identity, out / 'discovery_fallback', current=dict(current,
                requirements_frame=fresh))
            if discovered.get('status') != 'ready':
                return done(discovered['status'], discovery=discovered, pending_missions=sorted(pending))
            root, missions, candidates, stages, chars, own_id = discovered.pop('bundle')
            result['discovery'] = discovered
        qualified = []
        rejected = []
        for candidate in candidates:
            mission = next(m for m in missions if m['uniEquipMissionId'] == candidate['mission_id'])
            try:
                path, stage = validate_job(candidate, mission, stages, chars, own_id, root)
                qualified.append((candidate, mission, path, stage))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                rejected.append(dict(mission_id=candidate['mission_id'],
                                     job=(candidate.get('job') or {}).get('path'), reason=str(exc)))
        result['recipe_rejections'] = rejected
        if not qualified:
            return done('mission_matching_job_unavailable')
        qualified.sort(key=lambda row:(row[1]['uniEquipMissionSort'], job_rank(row[0])))
        recipe, mission, path, stage = qualified[0]
        counter_id=recipe.get('counter_mission_id')
        if counter_id and (not reuse or reuse[0]['uniEquipMissionId']!=mission['uniEquipMissionId']
                           or reuse[1]['uniEquipMissionId']!=counter_id):return done('cumulative_binding_unverified')
        effect_id=counter_id or mission['uniEquipMissionId']
        result['qualified_jobs'] = [dict(mission_id=m['uniEquipMissionId'], id=r.get('job_id'),
                                         source=r['job']['source'], quality=r.get('quality'))
                                    for r, m, _, _ in qualified]
        sort = mission['uniEquipMissionSort']
        box = (750, 170, 1050, 460) if sort == 1 else (750, 450, 1050, 800)
        if counter_id:
            if not reopen_designated_map(app,stage,out):return done('designated_counter_map_unverified')
        else:
            go=mission_go(fresh['items'],box)
            if not go:
                from scan_retry_v1 import recover
                go=mission_go(recover(app,fresh['screenshot'],fresh['items'],roi=box),box)
            if not go:return done('mission_go_button_unverified')
            _tap(app,go)
        verified = detail(app, stage, out, recipe)
        if verified is None:
            return done('mission_stage_or_balance_unverified')
        if verified['stamina'] < stage['apCost']:
            from module_mission_energy_v1 import restore
            reason=restore(app,goal,identity,stage,verified,out)
            if reason!='one_potion_submitted_verify_detail':
                return done(reason,stamina=verified['stamina'],required=stage['apCost'])
            stamina_before=verified['stamina'];verified=detail(app,stage,out,recipe)
            journal=Path(app.module_mission_supply['journal'])
            spent=json.loads(journal.read_text('utf8'))
            if (not verified or type(spent.get('gain')) is not int or
                    verified['stamina']-stamina_before not in (spent['gain'],spent['gain']+1) or verified['stamina']<stage['apCost']):
                return done('one_potion_readback_unverified',stamina_before=stamina_before)
            spent.update(status='restored',after=verified['stamina'],readback=verified['frames'])
            atomic_json(journal,spent)
            result['potion']=spent
        snapshot_path = out / 'selected_job.json'
        shutil.copy2(path, snapshot_path)
        intent = dict(job=str(path), job_sha256=digest(path), job_snapshot=str(snapshot_path),
                      mission_id=effect_id,job_mission_id=mission['uniEquipMissionId'], stage_id=stage['stageId'], stage_code=stage['code'])
        if before_submit:
            before_submit(intent)
        result.update(intent=intent, stage_detail=verified)
        from operator_training_v1 import parent_receipts
        from copilot_start_receipt_v2 import boundary
        with ExitStack() as stack:
            stack.enter_context(parent_receipts(app))
            stack.enter_context(boundary(app))
            chapter = re.match(r'main_(\d+)-', stage['stageId'])
            entered = app._enter_formation(int(chapter[1]) if chapter else 0, stage['code'], allow_expiring_potion=False)
            if entered is not True:
                return done('mission_formation_unverified', entry_result=entered)
            result['battle_started'] = None  # submitted native start can be ambiguous
            atomic_json(out / 'receipt.json', result)
            if app.run_maa_copilot(str(path)) is not True:
                return done('mission_native_start_unverified')
            result['battle_started'] = True
            result['battle_result'] = app.verify_battle(timeout=600, stage_name=stage['code'])
            if app._maa_task_queue_running() is not False:
                return done('mission_effect_unverified')
            if result['battle_result'] in {'perfect', 'cleared'}:
                app.dismiss_reward()
                app.wait(2)
        after_page = inspect_named(app, goal, out / 'after', expected_account=identity)
        page = after_page.get('requirements_frame') or {}
        after = read_progress(app,page,missions)
        if after is None:
            return done('mission_effect_unverified', after_inspection=after_page)
        result.update(after=after, after_frame=page.get('screenshot'))
        selected_after = next(v for v in after if v['mission_id'] == effect_id)
        if not selected_after['complete']:
            selected_before = next(v for v in before if v['mission_id'] == effect_id)
            if selected_before['total'] == selected_after['total']:
                if selected_after['progress'] == selected_before['progress']:
                    return done('mission_progress_unchanged', mission_effect_verified=True)
                if selected_after['progress'] > selected_before['progress']:
                    return done('mission_progress_partial', mission_effect_verified=True)
            return done('mission_effect_unverified')
        return done('missions_verified_complete' if all(v['complete'] for v in after) else 'missions_progress_verified',
                    mission_effect_verified=True)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
        return done('mission_adapter_unavailable', detail=str(exc))
