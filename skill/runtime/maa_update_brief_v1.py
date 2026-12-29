"""Read MAA's own release cache. Decisions are advisory; this module cannot issue game commands."""
import json
from pathlib import Path
import re
from maa_release_delta_v1 import release_url, valid_release_url, version, track, cached, summary as delta_summary

from ark_host.cooperation_v1 import atomic_json, read_message

# Translate upstream topics to a small, inert vocabulary. Never relay Markdown,
# external instructions, usernames or arbitrary URLs to a player or AI.
TOPICS = {
    'startup': ('启动与连接', r'WPF|启动|连接|ADB|模拟器|[uU]pdat(?:er|e)|自动更新|登录'),
    'perception': ('截图与识别', r'OCR|识别|图像匹配|截图|模板匹配|掩码|screenshot'),
    'activity': ('活动导航', r'关卡导航|活动关卡|活动入口|复刻|SSReopen|活动地图'),
    'fight': ('理智作战', r'刷图|理智作战|代理指挥|连续代理|连战|StageDrops|\bFight\b'),
    'copilot': ('自动战斗', r'自动战斗|多作业|自动编队|Copilot'),
    'base': ('基建', r'基建|换班|无人机|贸易站|制造站|发电站|Infrast'),
    'sss': ('保全派驻', r'保全|SSSCopilot'),
    'rogue': ('集成战略', r'集成战略|肉鸽|肉鴿|Roguelike|黑流树海|界园|萨卡兹|傀影|水月'),
    'stronghold': ('卫戍协议', r'卫戍协议|Stronghold Protocol'),
    'recruit': ('公开招募', r'公开招募|公招|AutoRecruit'),
    'award': ('任务奖励', r'领取奖励|任务奖励|特勤任务|日常任务|[Aa]ward'),
    'shop': ('商店', r'信用商店|信用收支|活动商店|自动购买|SS@Store|无限池'),
    'items': ('仓库', r'库存识别|仓库|干员识别|UserDataUpdate|OperBox'),
}
SPECIFIC = (
    ('activity',r'SSReopen|复刻.{0,30}全部普通关','复刻普通关支持整组代理；补漏仍按本期未完成关卡'),
    ('base',r'发电站.{0,50}(重试|总览)','发电站换班失败后可返回总览重试'),
    ('copilot',r'(多作业|自动战斗).{0,65}(遮挡|三星)','自动战斗结算遮挡处理有调整'),
    ('sss',r'保全.{0,30}作业|更新保全作业','保全作业有更新，优先匹配本期区域'),
    ('stronghold',r'卫戍协议.{0,30}角标','卫戍协议支持刷角标，不自动弃档'),
    ('startup',r'WPF.{0,24}GPU','减少 MAA 窗口启动时的重复检测'),
    ('perception',r'掩码.{0,20}模板匹配','模板匹配有优化'),
)
CONFLICT = re.compile(r'不再支持|移除支持|停止支持|已废弃|弃用|不兼容|破坏性|必须改用|breaking change|no longer support|deprecated',re.I)
GOALS = {
    'startup':('StartUp','login'), 'fight':('Fight','farm','annihilation'),
    'activity':('event','activity','stage'), 'base':('Infrast','base'),
    'copilot':('Copilot','paradox','mainline'), 'sss':('sss','SSSCopilot'),
    'rogue':('roguelike','blackflow','rogue'), 'stronghold':('stronghold','spa'),
    'recruit':('Recruit',), 'award':('Award','collect'), 'shop':('Mall','store','shop'),
    'items':('UserDataUpdate','Depot','OperBox'),
}

def _json(path,limit=1_500_000):
    try:
        if path.is_file() and path.stat().st_size<=limit:
            with path.open('rb') as f:data=f.read(limit+1)
            result=json.loads(data.decode('utf-8-sig')) if len(data)<=limit else None
            if isinstance(result,dict):return result
    except (OSError,ValueError,RecursionError):
        pass
    return {}


def _release(packet,v):
    info=packet.get('details',packet)
    if (isinstance(info,dict) and info.get('tag_name')=='v'+v and
        valid_release_url(info.get('html_url'),v) and not info.get('draft') and
        ('version' not in packet or version(packet['version'])==v)):
        body=info.get('body')
        if isinstance(body,str) and body.strip() and len(body)<=150000:return body
    return ''


def read_release(roots,v):
    if not version(v):return ''
    for root in roots:
        for channel in ('stable','beta','alpha'):
            body=_release(_json(root/'cache/version'/(channel+'.json')),v)
            if body:return body
    return ''


def selected(tasks):
    if isinstance(tasks,str):tasks=[tasks]
    words={part.casefold() for t in tasks or () for part in re.split('[^a-zA-Z]+',str(t)) if part}
    result={'startup','perception'}
    if not words or 'full' in words or any(str(t).casefold()=='daily' for t in tasks):
        result.update(('base','fight','activity','copilot','sss','award','recruit','shop','items'))
    result.update(k for k,labels in GOALS.items() if any(x.casefold() in words for x in labels))
    return result


def classify(body,client,v,old=''):
    # Never copy the upstream body or an arbitrary keyword into a decision.
    hits={}
    risks=set()
    section=True
    def series(label):
        return tuple(map(int,label.split('.'))) if re.fullmatch(r'\d+(?:\.\d+){1,3}',label or '') else ()
    low,high=series(old),series(v)
    cn=client in ('Official','Bilibili','com.hypergryph.arknights','com.hypergryph.arknights.bilibili')
    for raw in body.splitlines()[:1200]:
        text=raw[:600].strip()
        header=re.match(r'^(?:<summary>\s*(?:<b>)?|#{1,4}\s+)v(\d+(?:\.\d+){1,3}(?:[-+][A-Za-z0-9.-]+)?)\b',text,re.I)
        if header:
            tag=header[1]
            section=tag==v or bool(low and high and low<series(tag)<=high)
            continue
        if not section or not text or re.search('macOS|PlayTools|Mac 版|Linux|Mac 端|MaaMacGui|实体机|ARPS',text,re.I):continue
        if cn and re.search('繁中服|繁中版|台服|日服|国际服|國際服|韩服|美服|海外服|Yostar|EN server|TW server',text,re.I):
            continue
        if not cn and re.search('国服|CN server|B服',text,re.I):continue
        if not re.match(r'^(?:[-*+]|#{2,5}|\d+\.)\s*',text) and not CONFLICT.search(text):continue
        found={name for name,(_,pattern) in TOPICS.items() if re.search(pattern,text,re.I)}
        if CONFLICT.search(text) and not re.search(r'修复|解决|自动回退|fix(?:ed|es)?\b',text,re.I):
            risks.update(found or {'general'})
            continue
        for name in found:
            hits.setdefault(name,TOPICS[name][0]+'有调整')
        for name,pattern,label in SPECIFIC:
            if name in found and re.search(pattern,text,re.I):
                hits[name]=label
    return hits,sorted(risks)


def _origin(app,active):
    # In a receiver the private GUI directory intentionally lacks the owner's cache.
    # The source must be the registered source for this exact active working set.
    import sys
    module=sys.modules.get('maa_connection_v1')
    if module:
        try:
            ctx=module.context()
            if ctx and Path(ctx['active']).resolve()==active and module.validate_context(ctx)==active:
                return Path(ctx['source']).resolve()
        except (ValueError,KeyError,RuntimeError,TypeError,AttributeError,OSError):
            pass
    return active


def identity(active,v):
    resource=_json(active/'resource/version.json',128000).get('last_updated')
    hot=_json(active/'cache/resource/version.json',128000).get('last_updated')
    if not v or not resource:return None
    data=dict(version=v,resource=str(resource)[:64])
    if hot and str(hot)!=str(resource):data['hot_resource']=str(hot)[:64]
    return data


def capabilities(active):
    """Only task-type identifiers, never settings, toggles or account fields."""
    cfg=_json(active/'config/gui.new.json')
    profiles=cfg.get('Configurations')
    profile=profiles.get('Default',{}) if isinstance(profiles,dict) else cfg
    rows=profile.get('TaskQueue') if isinstance(profile,dict) else None
    if not isinstance(rows,list) or not rows:return []
    names={r.get('TaskType') for r in rows if isinstance(r,dict) and isinstance(r.get('TaskType'),str)}
    return sorted(name for name,keys in GOALS.items() if names.intersection(keys))


def digest_for(active,source,now,tasks,client,previous=None):
    changed_version=not previous or previous.get('version')!=now['version']
    v=now['version']
    body=read_release(dict.fromkeys((source,active)),v) if changed_version else ''
    hits,risks=classify(body,client,v,version((previous or {}).get('version'))) if body else ({},[])
    scope=selected(tasks)
    matching=[k for k in sorted(hits) if k in scope]
    warned=[k for k in risks if k=='general' or k in scope]
    source_kind=('resource' if not changed_version else 'official_cache' if body else 'unavailable')
    report=dict(version=v,source=source_kind,topics=hits,cautions=risks,
                current=matching,attention=warned,installed=now)
    if previous:report['from_version']=version(previous.get('version'))
    if changed_version:report['release']=release_url(v)
    return report


def compact(report, *, tasks=None, blocked=False):
    if not isinstance(report,dict) or not version(report.get('version')):return None
    v=version(report['version'])
    scope=selected(tasks) if tasks else set(report.get('current',())+report.get('attention',()))
    topics=report.get('topics',{})
    order=['activity','base','sss','copilot','fight','shop','award','recruit','items','rogue','stronghold','startup','perception']
    labels=[topics[name] for name in order if name in topics and name in scope]
    risks=[TOPICS.get(name,('接口',))[0] for name in report.get('cautions',[]) if name=='general' or name in scope]
    old=version(report.get('from_version'))
    title='MAA '+((old+' → ') if old and old!=v else '')+v
    if report.get('source')=='resource':
        detail='活动资源已刷新，沿当前日历、任务和地图重新匹配'
    elif report.get('source')!='official_cache':
        detail='本版公告未核实'
    else:
        detail='；'.join(labels[:3]) or '未匹配到本次任务的变更'
    if risks:detail+='；可能影响：'+'、'.join(risks[:3])
    missing=[TOPICS[k][0] for k in report.get('changed_entries',[]) if k in scope and k in TOPICS]
    if missing:detail+='；旧任务入口未见：'+'、'.join(missing[:4])
    if blocked:
        action='核当前受阻步骤、原队列和回执；结果未知不重发，恢复后仅续未完成项'
    else:
        action='按原计划执行，实测受阻再接回'
    return dict(version=v,source=report['source'],summary=title+'：'+detail,advice=action,
                match='runtime_blocked' if blocked else 'check_on_use' if risks or missing else
                      'notes_unavailable' if report.get('source')=='unavailable' else 'no_known_blocker',
                **({'release':release_url(v)} if report.get('release') else {}))


def observe(app, *, tasks=None):
    """Watch the selected install only; same identity incurs no release read or AI call."""
    try:
        active=Path(app._maa_install_root()).resolve()
        v=version(app._maa_version_from_deps(str(active)))
        if not v:v=installed_version(active)
        now=identity(active,v)
        if not now:return
        base=Path(app.OUTPUT_DIR)/'maa_update_policy'
        index=base/'installed_identity.json'
        previous=read_message(index)
        baseline=base/'task_types.json'
        source=_origin(app,active)
        if getattr(app,'_RUN_MUTEX_HANDLE',None) and (source/'MAA.exe').is_file():
            try:track(app,source,previous,now)
            except Exception:pass  # optional metadata never interrupts gameplay
        if previous==now and baseline.is_file():return
        old=read_message(baseline)
        types=capabilities(source)
        if previous==now:
            atomic_json(baseline,dict(installed=now,types=types))
            return
        if previous.get('version') and previous.get('resource'):
            app._RUN_SUMMARY['maa_observed_identity_change']=dict(
                source='installed_files',**{'from':previous,'to':now})
            report=digest_for(active,source,now,tasks,getattr(app,'PKG',''),previous)
            if types and old.get('installed')==previous and isinstance(old.get('types'),list):
                report['changed_entries']=sorted(k for k in old['types'] if k in TOPICS and k not in types)
                report['attention']=sorted(set(report['attention'])|set(report['changed_entries']).intersection(selected(tasks)))
            app._RUN_SUMMARY['maa_update_brief']=report
            atomic_json(base/'last_change.json',report)
        atomic_json(baseline,dict(installed=now,types=types))
        atomic_json(index,now)
    except (OSError,ValueError,RuntimeError,AttributeError,KeyError,TypeError,RecursionError):
        return


def publish(app):
    summary=app._RUN_SUMMARY
    report=summary.get('maa_update_brief')
    if not report:return
    line=compact(report)
    if not line or summary.get('maa_update_notice')==line:return
    summary['maa_update_notice']=line
    if callable(getattr(app,'log',None)):app.log('[更新简报] '+line['summary']+'；'+line['advice'])


def installed_version(active):
    libs=_json(active/'MAA.deps.json',4_000_000).get('libraries',{})
    versions={version(k[4:]) for k in libs if isinstance(k,str) and k.startswith('MAA/')}
    return versions.pop() if len(versions)==1 else ''


def preview(root,tasks=None):
    """Player/AI requested explanation. Never take the game lock or consume an update."""
    from maa_connection_v1 import select
    import receiver_setup_v1 as setup
    profile=_json(root/setup.PROFILE,256000)
    active=Path(select(root,profile=profile)['source']).resolve()
    now=identity(active,installed_version(active))
    if not now:return dict(status='identity_unavailable',game_actions=0)
    plan=tasks or profile.get('daily_modules') or ('daily',)
    data=digest_for(active,active,now,plan,profile.get('game_package','Official'))
    result=dict(status='read_only',game_actions=0,resource=now.get('hot_resource') or now['resource'],
                **compact(data))
    last=read_message(root/'outputs/maa_update_policy/ranges.json')
    prior=version(last.get('previous'))
    if prior and prior!=now['version'] and last.get('installed')==now['version']:
        delta=cached(root/'outputs',prior,now['version'])
        if delta:result['installed_delta']=delta_summary(delta)
    return result


def ai_context(app,reason):
    """Only augment an already-open handoff, without attributing every problem to OTA."""
    summary=getattr(app,'_RUN_SUMMARY',{})
    if not str(reason).startswith(('maa_','navigation_','activity_','store_')):return None
    pending=(summary.get('maa_queue_recovery') or {}).get('requested_tasks')
    report=summary.get('maa_update_brief')
    view=compact(report,tasks=pending,blocked=True)
    if view and report.get('from_version'):
        data=cached(app.OUTPUT_DIR,report['from_version'],report['version'])
        if data:view['delta']=delta_summary(data)
    return view
