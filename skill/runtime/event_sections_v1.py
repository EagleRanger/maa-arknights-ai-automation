"""Public CN stage windows. A refresh imports data only, never routes or jobs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import urlopen
import hashlib
import json
import re
from ark_host.cooperation_v1 import atomic_json

CACHE = Path(__file__).resolve().parent / 'runtime_state/event_sections/cn.json'
CN = timezone(timedelta(hours=8))
REPO = 'Kengxxiao/ArknightsGameData'


def fetch(url):
    with urlopen(url, timeout=15) as response:
        data = response.read(60000001)
    if len(data) > 60000000:
        raise ValueError('oversized table')
    return data


def project(activity, zone, stage):
    events = {}
    for sid, row in stage['stages'].items():
        zid = row.get('zoneId') or ''
        family = zid.split('_zone')[0]
        source = activity['basicInfo'].get(family)
        if not source or not row.get('code') or row.get('stageType') != 'ACTIVITY':
            continue
        area = zone['zones'].get(zid, {})
        times = stage['stageValidInfo'].get(sid, {})
        record = events.setdefault(family, dict(name=source['name'], start=source['startTime'],
                                                end=source['endTime'], stages=[]))
        record['stages'].append(dict(id=sid, zone=zid, label=area.get('zoneNameSecond'),
                                     code=row['code'], difficulty=row.get('difficulty'),
                                     cost=row.get('apCost'), start=times.get('startTs'),
                                     end=times.get('endTs')))
    _reset_objectives(activity, events)
    return events


def _reset_objectives(activity, events):
    """Keep the actual reset list with the dated season, not with its original map id."""
    for family, source in activity['basicInfo'].items():
        if family in events:
            events[family]['reset_missions' if source.get('isReplicate') is True else 'missions'] = []
            if source.get('medalGroupId'):
                events[family]['medal_group']=source['medalGroupId']
    for mission in activity.get('missionData') or []:
        event = events.get(mission.get('missionGroup')) if isinstance(mission,dict) else None
        if event is not None:
            key='reset_missions' if 'reset_missions' in event else 'missions'
            event[key].append({k:mission.get(k) for k in ('id','template','param','sortId')})


def reset_plan(candidate, story, root, at, *, live=False):
    """Resolve by period, stage ID and layer. Display order is not a prerequisite."""
    from event_availability_v12 import exact_name
    prefix = candidate['stage_prefix']
    family = (candidate.get('phase_plan') or {}).get('family')
    targets, sections, costs, challenges, counts, stars = {}, {}, {}, [], [], []

    def reject(issue,reason):
        # Observations live only under intake. Never expose a partial queue to a worker.
        return dict(candidate,kind='rerun',stages=[],first_clear_modes=[],replay_stages=[],
                    required_challenge_replays=[],farm_stage=None,task_claim_enabled=False,
                    _discovery_status='metadata_unverified',_discovery_reason=reason,
                    intake=dict(prefix=prefix,chapter=candidate.get('combat_keywords'),
                                calendar_key=story.get('key'),issue=issue,
                                observed_normal=list(targets),observed_challenge=challenges))
    if not family:return reject('missing_family','未识别复刻对应的地图组')
    begin = datetime.fromisoformat(story['start_utc']).timestamp()
    end = datetime.fromisoformat(story['expire_utc']).timestamp()
    if not begin <= at.timestamp() < end:
        return reject('period_closed','当前不在复刻开放期')

    def matching(data):
        return [(key,ev) for key,ev in data.get('events',{}).items()
                if exact_name(ev['name'].removesuffix('·复刻'))==exact_name(story['name'])
                and ev['start']==begin and ev['end']==end]

    try:
        data=json.loads(CACHE.read_bytes())
    except (OSError,ValueError):
        data={}
    rows=matching(data)
    if live and (root.parent/'MAA.exe').is_file() and (not rows or
            (len(rows)==1 and 'reset_missions' not in rows[0][1])):
        data=refresh(path=CACHE)
        rows=matching(data)
    if not rows:
        if any(exact_name(ev['name'].removesuffix('·复刻'))==exact_name(story['name'])
               for ev in data.get('events',{}).values()):
            return reject('period_mismatch','同名活动开放期与 MAA 日历不符，不能沿用旧期任务')
        return reject('missing_season','目录中未找到本期复刻')
    if len(rows)!=1:return reject('season_conflict','复刻期次不唯一')
    season,info=rows[0]
    tasks=info.get('reset_missions')
    if not tasks:return reject('missing_missions','缺本期重置任务表')
    if not season:return reject('missing_season','复刻缺期次标识')
    stages={s['id']:s for s in info['stages']}
    if len(stages)!=len(info['stages']):return reject('stage_conflict','关卡标识重复')
    if not all(isinstance(m,dict) and m.get('id') for m in tasks):
        return reject('missing_id','复刻任务缺少标识')
    if len({m['id'] for m in tasks})!=len(tasks):
        return reject('duplicate_mission','复刻任务编号重复')
    tiles=(root/'Arknights-Tile-Pos').resolve()
    maps=[v for v in json.loads((tiles/'overview.json').read_text('utf-8-sig')).values()
          if str(v.get('levelId','')).startswith('activities/'+family+'/')]
    shortcut=any(s.get('stage')=='SSReopen-'+prefix for s in story.get('stages',[]))
    index={(m.get('stageId'),m.get('code')) for m in maps}
    unknown=[]
    objectives={}
    for m in tasks:
        if m.get('template')!='CompleteStageAct':
            unknown.append(m['id'])
            continue
        p=m.get('param')
        if not isinstance(p,list) or not all(isinstance(x,str) for x in p) or len(p)<3:
            return reject('invalid_mission','复刻任务条件不完整')
        if p[0]=='0':
            if len(p)!=3 or not p[2].isdigit() or int(p[2])<=0 or not set(p[1].split('^'))<=stages.keys():
                return reject('invalid_count','累计任务次数或关联关卡不明确')
            counts.append(int(p[2]))
            continue
        if len(p)!=4 or p[0]!='1' or p[2]!='1' or p[3] not in ('2','3'):
            return reject('invalid_mission','复刻任务条件未支持')
        if p[1] not in stages:return reject('missing_target','复刻任务指向本期没有的关卡')
        objectives.setdefault(p[1],[]).append(p[3])

    # Normal and three-star objectives share one run. Join challenges only
    # after all surveyed normal objectives exist; never invent a missing normal.
    def order(sid):
        row=stages[sid]
        code=row['code']
        group,_,number=code.rpartition('-')
        return (row['difficulty']!='NORMAL',group!=prefix,group,
                int(number) if number.isdigit() else 0,sid)
    for sid in sorted(objectives,key=order):
        row=stages[sid]
        code,cost=row['code'],row['cost']
        match=re.fullmatch(re.escape(prefix)+r'-(?:(EX|S)-)?[1-9]\d*',code)
        if (not match or type(cost) is not int or cost<=0 or not row['label']
                or not row['zone'].startswith(season+'_zone')
                or not row['start']<=at.timestamp()<row['end']):
            return reject('stage_unverified','复刻关卡分区、开放期或消耗不符')
        tab=(match[1] or 'normal').lower()
        if sections.setdefault(tab,[row['label']])!=[row['label']] or costs.setdefault(code,cost)!=cost:
            return reject('stage_conflict','同关卡分区或消耗冲突')
        if (sid,code) not in index:return reject('map_mismatch','本期任务与 MAA 关卡标识不符')
        if not shortcut:validate_tile(tiles,maps,row)
        if row['difficulty']=='NORMAL' and '#' not in sid:
            if code in targets:return reject('stage_conflict','同一关号对应多个普通关')
            targets[code]=dict(display=code,internal=sid,modes=['normal'])
            if '3' in objectives[sid]:stars.append(code)
        elif row['difficulty']=='FOUR_STAR':
            if code not in targets:return reject('missing_normal','突袭任务缺少同关普通前置')
            if sid!=targets[code]['internal']+'#f#' or len(objectives[sid])!=1:
                return reject('layer_conflict','突袭与普通关标识不符或目标重复')
            challenges.append(code)
            targets[code].update(challenge_internal=sid,modes=['normal','challenge'])
        else:return reject('layer_conflict','关卡难度与目标不符')
    if unknown:return reject('unknown_template',f'有{len(unknown)}项未知任务，已识别目标仅供核对')
    if not targets or 'normal' not in sections:return reject('missing_normal','缺少普通任务目标')
    if not all(targets.get(s['display'],{}).get('internal')==s['internal']
               for s in candidate['stages'] if re.fullmatch(re.escape(prefix)+r'-\d+',s['display'])):
        return reject('map_mismatch','普通关目标与本期地图不一致')
    if not any(t in sections['normal'][0] for t in candidate['combat_keywords'] if t):
        return reject('chapter_mismatch','本期普通关篇章不符')
    ordinary=sorted(r['code'] for r in stages.values() if r['difficulty']=='NORMAL'
                    and re.fullmatch(re.escape(prefix)+r'-\d+',r['code']))
    if info.get('task_title') and not candidate.get('task_keywords'):
        candidate=dict(candidate,task_keywords=[info['task_title']])
    return dict(candidate,kind='rerun',stages=list(targets.values()),first_clear_modes=[],
                ordinary_map=ordinary,
                replay_stages=list(targets),required_challenge_replays=challenges,
                task_clear_targets=sorted(set(counts)),task_three_star_targets=stars,
                sanity_costs=costs,section_keywords=sections,combat_keywords=sections['normal'],
                task_claim_enabled=True,phase_plan=dict(family=family,season=season,revision=data['revision'],
                    coverage='verified_reset_missions',mission_count=len(tasks),sections=[
                    dict(name=label[0],status='open',opens_at=iso(begin),ends=iso(end)) for label in sections.values()]),
                _source='MAA calendar + same-season reset missions + validated local maps',
                _discovery_reason='本期重置任务已匹配；以实机任务页和复刻断点核实已完项')


def task_titles(table):
    """Match a board's proper name via its own all-tasks medal, not a prior map."""
    names={m.get('medalId'):m.get('getMethod') for m in table['medalList']}
    def groups(node):
        if isinstance(node,list):
            for item in node:yield from groups(item)
        elif isinstance(node,dict):
            if node.get('groupId') and isinstance(node.get('medalId'),list):
                yield node
            else:
                for item in node.values():yield from groups(item)
    result={}
    for group in groups(table['medalTypeData'].get('activityMedal',{})):
        hits=set()
        for key in group['medalId']:
            match=re.fullmatch(r'完成\[([^]]{2,20})\]中全部内容[,，]并领取奖励',names.get(key) or '')
            if match:hits.add(match[1])
        if len(hits)==1:result[group['groupId']]=hits.pop()
    return result


def refresh(revision=None, path=CACHE):
    if not revision:
        revision = json.loads(fetch(f'https://api.github.com/repos/{REPO}/commits/master'))['sha']
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('invalid game data revision')
    hashes = {}
    def table(key):
        data = fetch(f'https://raw.githubusercontent.com/{REPO}/{revision}/zh_CN/gamedata/excel/{key}_table.json')
        hashes[key] = hashlib.sha256(data).hexdigest()
        return json.loads(data)
    with ThreadPoolExecutor(max_workers=4) as pool:
        medals=pool.submit(table,'medal')
        events = project(*pool.map(table, ['activity', 'zone', 'stage']))
        try:
            labels=task_titles(medals.result())
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            labels={}  # optional hint, never a prerequisite for the map catalog
        for info in events.values():
            if info.get('medal_group') in labels:info['task_title']=labels[info['medal_group']]
    if not events:
        raise ValueError('empty activity inventory')
    payload = dict(revision=revision, sha256=hashes, events=events)
    atomic_json(path, payload)
    return payload


def maa_signal(root, name):
    """A GUI update invalidates our inventory. It is not an opening date."""
    signals = {}
    for p in [root/'version.json', root.parent/'cache/resource/version.json']:
        try:
            v = json.loads(p.read_text(encoding='utf-8-sig'))
            if v.get('activity', {}).get('name') == name:
                signals[str(p.relative_to(root.parent))] = v.get('last_updated')
        except (ValueError, OSError, AttributeError):
            pass
    try:
        with (root.parent/'debug/gui.log').open('rb') as f:
            f.seek(max(0, f.seek(0, 2)-512000))
            for line in reversed(f.read().decode('utf-8','ignore').splitlines()):
                if '[ResourceUpdater]' in line and 'New version found: ' in line and line.endswith(', '+name):
                    signals['update_notice'] = line.split('New version found: ')[-1]
                    break
    except OSError:
        pass
    return signals


def catalog(root, family, name, live):
    signal = maa_signal(root, name)
    try:
        data = json.loads(CACHE.read_bytes())
    except (ValueError, OSError):
        data = {}
    # Never download from a read-only probe. Recheck on a new season or MAA
    # update; stale data must still pass the season/time and local map checks.
    if live and (root.parent/'MAA.exe').is_file():
        stamp = CACHE.with_name('refresh.json')
        key = dict(family=family, signal=signal, day=str(datetime.now(CN).date()), mission_schema=2)
        try:
            last = json.loads(stamp.read_bytes())
        except (ValueError, OSError):
            last = {}
        if key != last and ('missions' not in data.get('events', {}).get(family,{})
                            or (last and last.get('signal') != signal)):
            try:
                data = refresh()
            except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
                signal = dict(signal, refresh_warning=str(exc)[:160])
        if last != key:
            atomic_json(stamp, key)
    return data.get('events', {}).get(family), data.get('revision'), signal


def validate_tile(folder, maps, row):
    matches = [m for m in maps if m.get('stageId') == row['id'] and m.get('code') == row['code']]
    if len(matches) != 1:
        raise ValueError(f"{row['code']} {row['difficulty']} 缺少唯一 MAA 地图")
    tile = matches[0]
    path = (folder/tile['filename']).resolve()
    if not path.is_relative_to(folder) or not path.is_file():
        raise ValueError(f"{row['code']} 地图文件缺失")
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not data.get('tiles') or any(data.get(k) != tile[k] for k in ('stageId','code','levelId')):
        raise ValueError(f"{row['code']} 地图与目录不一致")


def iso(ts):
    return datetime.fromtimestamp(ts, CN).isoformat()


def add_sections(event, root, overview, family, now, story, live=False):
    from event_availability_v12 import exact_name
    prefix = event['stage_prefix']
    if not family:
        if (root.parent/'MAA.exe').is_file():
            raise ValueError('推荐关与本期活动地图未唯一对应，需核对分区')
        return
    if any(s.get('stage')=='SSReopen-'+prefix for s in story.get('stages',[])):
        event['phase_plan']=dict(family=family,sections=[],coverage='rerun_calendar')
        return  # Use the reset season, not first-clear expansion of the original map.
    data, revision, signal = catalog(root, family, event['name'], live)
    plan = event['phase_plan'] = dict(family=family, revision=revision, maa=signal,
                                       entry_hints=event['entry_keywords'], sections=[])
    if not data:
        # A missing optional feed never invalidates the calendar + local
        # activity identity. Only a confirmed live tab can promote extra maps.
        plan.update(coverage='maa_core', review='未取得分区时间表，沿用本期 MAA 已核普通关')
        event['_discovery_reason'] = plan['review']
        plan['local_maps'] = local_sections(root,overview,family,prefix)
        return
    if exact_name(data['name']) != exact_name(event['name']):
        raise ValueError('本期分区名称与 MAA 不符')
    begin = datetime.fromisoformat(story['start_utc'])
    end = datetime.fromisoformat(story['expire_utc'])
    if (datetime.fromtimestamp(data['start'], CN).date() != begin.astimezone(CN).date()
            or (abs(data['end'] - end.timestamp()) > 1
                and int(data['end'])//60 != int(end.timestamp())//60)):
        raise ValueError('活动期次与 MAA 日历冲突')
    maps = [m for m in overview.values() if str(m.get('levelId','')).startswith(f'activities/{family}/')]
    base = {s['display']:s for s in event['stages'] + event['tutorial_stages']}
    windows, active, problems = {}, {}, []
    ids = {s['id'] for s in data['stages']}
    for tile in maps:
        if tile.get('stageId') not in ids and str(tile.get('code','')).startswith(prefix+'-'):
            problems.append(f"{tile['code']} 地图已更新，开放时间未核")
    for row in data['stages']:
        code, label, start, close = (row[k] for k in ('code','label','start','end'))
        if not label or not start or not close or start >= close:
            problems.append(f'{code} 分区或开放时间缺失')
            continue
        start, close = max(begin.timestamp(), start), min(end.timestamp(), close)
        status = 'pending' if now.timestamp() < start else 'closed' if now.timestamp() >= close else 'open'
        key = (row['zone'], start, close)
        section = windows.setdefault(key, dict(name=label, opens_at=iso(start), ends=iso(close),
                                               status=status, targets=[]))
        mode = {'NORMAL':'normal','FOUR_STAR':'challenge'}.get(row['difficulty'])
        section['targets'].append([code, mode])
        if status != 'open':
            continue
        if code.startswith(prefix+'-ST-'):
            event.setdefault('story_stages', []).append(code)
            continue
        if code in base and mode == 'normal' and base[code]['internal'] == row['id']:
            active[code] = base[code]
            continue
        match = re.fullmatch(re.escape(prefix)+r'-(EX|S|MO)-[1-9]\d*', code)
        if not match or not mode or type(row['cost']) is not int or row['cost'] <= 0:
            problems.append(f'{code} 新类型或缺失关卡需适配')
            continue
        tab = 'ex' if match[1] == 'EX' else 's'
        if event['section_keywords'].setdefault(tab, [label]) != [label]:
            problems.append(f'{code} 分区名称冲突')
            continue
        target = active.setdefault(code, dict(display=code, modes=[], ap_cost=row['cost']))
        if mode in target['modes'] or row['cost'] != target['ap_cost']:
            problems.append(f'{code} 关卡模式或理智冲突')
            continue
        try:
            validate_tile((root/'Arknights-Tile-Pos').resolve(), maps, row)
        except (OSError, ValueError, KeyError) as exc:
            problems.append(str(exc))
            continue
        target['internal' if mode == 'normal' else 'challenge_internal'] = row['id']
        target['modes'].append(mode)
    plan['sections'] = sorted(windows.values(), key=lambda s:s['opens_at'])
    event['pending_sections'] = [s for s in plan['sections'] if s['status']=='pending']
    if event['pending_sections']:
        plan['next_review_at'] = event['pending_sections'][0]['opens_at']
    if not active:
        raise ValueError('；'.join(problems[:5]) or '未找到开放战斗关')
    for key in ('stages','tutorial_stages','prerequisite_stages','manual_prerequisites'):
        if key in event:
            event[key] = [s for s in event[key] if s['display'] in active]
    for code, target in active.items():
        if code in base:
            continue
        if 'normal' not in target['modes']:
            problems.append(f'{code} 突袭缺少对应普通关')
            continue
        target['modes'].sort(key=('normal','challenge').index)
        event['stages'].append(target)
        event.setdefault('sanity_costs', {})[code] = target['ap_cost']
        if 'challenge' in target['modes']:
            event['first_clear_modes'] = ['normal','challenge']
    if data.get('task_title') and not event.get('task_keywords'):
        event['task_keywords']=[data['task_title']]
    from activity_phase_v1 import attach_objectives
    attach_objectives(event,data)
    event['_source'] += ' + CN activity/zone/stageValidInfo'
    if problems:
        plan.update(coverage='partial', unresolved_notice=True, review='；'.join(problems[:5]))
        event['_discovery_reason']=plan['review']


def bind_notice(detection, events):
    """Bind a verified terminal ROI to one active season. Never open early."""
    if detection.get('status') not in ('none', 'open'):
        return detection
    text = re.sub(r'\s+', '', str(detection.get('evidence','')))
    if '关卡已开放' not in text:
        return detection
    matched = [(ev, sec) for ev in events for sec in ev['phase_plan']['sections']
               if sec['name'] and sec['name'] in text]
    if len(matched) == 1 and matched[0][1]['status'] == 'open':
        ev, sec = matched[0]
        if not detection.get('name') or detection['name'] in ev['entry_keywords']+[ev['name']]:
            ev['phase_plan']['terminal_notice'] = sec['name']
            return dict(detection, status='open', name=ev['name'], section=sec['name'],
                        source='terminal_section_and_maa', requires_event_map_visual_verification=True)
    if len(events)==1 and events[0]['phase_plan'].get('coverage')=='maa_core':
        ev=events[0]
        plan=ev['phase_plan']
        labels=[s for s in ev['entry_keywords'] if s!=ev['name'] and s and s in text
                and s not in ev['section_keywords']['normal']]
        groups=plan.get('local_maps', {})
        if (len(labels)==1 and len(groups)==1 and
                (not detection.get('name') or detection['name'] in ev['entry_keywords']+[ev['name']])):
            tab, stages=next(iter(groups.items()))
            if stages and not plan.get('terminal_notice'):
                ev['section_keywords'][tab]=labels
                ev['stages'].extend(stages)
                if any('challenge' in s['modes'] for s in stages):
                    ev['first_clear_modes']=['normal','challenge']
                plan.update(terminal_notice=labels[0],coverage='maa_and_live_tab')
                plan.pop('review',None)
                ev['_discovery_reason']='MAA 地图和终端新分区已匹配，进图核对'
                return dict(detection,status='open',name=ev['name'],section=labels[0],
                            source='terminal_section_and_maa',requires_event_map_visual_verification=True)
        plan['review']='终端有新分区，已核普通关保留，需复核新增页签：'+text[:100]
        plan['unresolved_notice']=True
        return detection
    for ev in events:
        if detection.get('name') and detection['name'] not in ev['entry_keywords']+[ev['name']]:
            continue
        ev['phase_plan'].update(unresolved_notice=True,
            review='终端已提示新分区，仅待核对新增内容：'+text[:130])
    return detection


def chapter_identity(root, family, story, templates, entries, anchors, live):
    """Template-only MAA chapters: cross-check split title, season, and farm zone."""
    if not family or not anchors or not templates:
        raise ValueError('无法将入口与本期地图唯一关联')
    data, _, _ = catalog(root, family, story['name'], live)
    if not data or data['name'] != story['name']:
        raise ValueError('当前期次与模板不符')
    title = re.sub(r'\W+', '', data['name'])
    parts = [re.sub(r'\W+', '', t) for t in entries]
    if not title or not any(''.join(parts[:i]) == title for i in range(1, len(parts)+1)):
        raise ValueError('MAA 入口文字与活动不匹配')
    folder = (root/'template').resolve()
    if not any(re.fullmatch(r'[\w.-]+\.png', t) and
               any(p.resolve().is_relative_to(folder) and p.is_file() for p in folder.rglob(t))
               for t in templates):
        raise ValueError('分区模板文件未同步')
    zones = {row['label'] for row in data['stages'] if row['code'] in anchors}
    if len(zones)!=1 or not all(zones):
        raise ValueError('推荐关分属多个分区，需核对导航')
    return list(zones)


def local_sections(root, overview, family, prefix):
    """Only real, same-family files. The terminal must name the matching tab."""
    folder=(root/'Arknights-Tile-Pos').resolve()
    maps=[m for m in overview.values() if str(m.get('levelId','')).startswith(f'activities/{family}/')]
    groups={}
    for m in maps:
        code=str(m.get('code') or '')
        match=re.fullmatch(re.escape(prefix)+r'-(EX|S|MO)-([1-9]\d*)',code)
        if not match:
            if not re.fullmatch(re.escape(prefix)+r'-(?:(?:TR|ST)-)?\d+',code):
                return {}
            continue
        tab=match[1].lower()
        rows=groups.setdefault(tab,{})
        if code in rows:
            continue
        tiles=[x for x in maps if x.get('code')==code]
        normal=[x for x in tiles if x.get('stageId') and '#' not in x['stageId']]
        if len(normal)!=1 or not normal[0]['stageId'].startswith(family+'_'):
            return {}
        sid=normal[0]['stageId']
        if any(t.get('stageId') not in (sid,sid+'#f#') or t['levelId']!=normal[0]['levelId'] for t in tiles):
            return {}
        try:
            for t in tiles:
                validate_tile(folder,maps,dict(id=t['stageId'],code=code,difficulty='map'))
        except (OSError,KeyError,ValueError,TypeError,AttributeError):
            return {}
        row=dict(display=code,internal=sid,modes=['normal'])
        if len(tiles)==2:
            row.update(challenge_internal=sid+'#f#',modes=['normal','challenge'])
        rows[code]=row
    if len(groups)!=1:
        return {}
    tab,rows=next(iter(groups.items()))
    numbers=sorted(int(c.rsplit('-',1)[1]) for c in rows)
    if numbers!=list(range(1,len(rows)+1)):
        return {}
    return {'s' if tab=='mo' else tab:sorted(rows.values(),key=lambda r:int(r['display'].rsplit('-',1)[1]))}


def renew_if_due(app,event,now=None):
    """Crossed a release time between discovery and event handoff: refresh in place."""
    plan=event.get('phase_plan') or {}
    now=now or datetime.now(CN)
    if not plan.get('family') or not any(timestamp_due(s,now) for s in event.get('pending_sections',[])):
        return False
    tip=(app._RUN_SUMMARY.get('daily_stage_tip') or {}).get('active_side_stories')
    updated=app.discover_event(event['name'],tip,app._maa_install_root(),now=now)
    if (not updated or updated.get('_discovery_status')!='ready_for_visual_navigation'
            or updated.get('name')!=event.get('name') or updated.get('start')!=event.get('start')
            or (updated.get('phase_plan') or {}).get('family')!=plan['family']
            or not updated['phase_plan'].get('sections')):
        return False
    for key in ('stages','section_keywords','pending_sections','first_clear_modes','sanity_costs',
                'phase_plan','story_stages','tutorial_stages','prerequisite_stages','manual_prerequisites'):
        if key in updated:event[key]=updated[key]
        elif key in ('pending_sections','story_stages','tutorial_stages','prerequisite_stages','manual_prerequisites'):
            event.pop(key,None)
    return True


def timestamp_due(section,now):
    when=section.get('opens_at') or section.get('opens')
    if not when:return False
    try:
        start=datetime.fromisoformat(when)
        if start.tzinfo is None:start=start.replace(tzinfo=CN)
        return start<=now
    except (TypeError,ValueError):
        return True
