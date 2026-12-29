"""Official MAA version intelligence. No binary fetch, no configuration or gameplay."""
import hashlib
import http.client
import json
from pathlib import Path
import re
import threading
import time
from urllib.parse import quote
from ark_host.cooperation_v1 import atomic_json,read_message

ORG='MaaAssistantArknights'
PROJECT=ORG+'/'+ORG
API='/repos/'+PROJECT
SOURCE='https://github.com/'+PROJECT
CHANNELS=('stable','beta','alpha')
VER=re.compile(r'\d{1,3}(?:\.\d{1,4}){1,3}(?:[-+][A-Za-z0-9.-]{1,52})?')
SHA=re.compile('[0-9a-f]{40}')
# Changes are *reports*, not action objects. Avoid feeding arbitrary upstream
# prose, URLs, markup or user information to a decision model.
SUBJECTS=(
    ('stage_navigation',r'SideStory|最高可代理|资源关导航|StageNavigationTask','普通活动与资源关导航'),
    ('monthly_vouchers',r'凭证交易所|月度兑换|[Yy]ellowTicketBalance','凭证月兑'),
    ('offline_ocr',r'离线.*OCR|OCR.*离线|AsstEvalOcr|OcrEvaluator','离线 OCR 评估'),
    ('efficiency',r'OrundumEfficiency|搓玉效率','活动搓玉效率'),
    ('blackflow',r'黑流树海|BlackFlow','黑流树海'),
    ('base',r'基建|控制中枢|Infrast|换班','基建与换班'),
    ('signin',r'限时签到|SignInEvent','限时签到导航'),
    ('depot',r'仓库|干员识别|DepotRecognition|OperBox','仓库与干员识别'),
    ('drops',r'掉落|StageDrops','掉落识别'),
    ('update',r'启动|更新器|配置占用|ResourceUpdater','启动与更新'),
    ('engine',r'GPU|Matcher|OCR|识别|模板','推理与图像识别'),
    ('queue',r'任务参数|队列|TaskQueue|前/后脚本','队列与参数'),
)

def version(s):
    s=str(s or '').strip().removeprefix('v')
    return s if VER.fullmatch(s) and '..' not in s else ''


def release_url(v):
    repo='MaaRelease' if '-alpha.' in v else ORG
    return f'https://github.com/{ORG}/{repo}/releases/tag/v'+quote(v,safe='.-+')


def valid_release_url(url,v):
    if not version(v):return False
    tag='/releases/tag/v'+quote(v,safe='.-+')
    return url==SOURCE+tag or (('-alpha.' in v or '-beta.' in v) and
            url=='https://github.com/'+ORG+'/MaaRelease'+tag)


def ref(v):
    # Alpha packages use MaaRelease, but their code commit lives in the primary repo.
    if not v or version(v)!=v:raise ValueError('invalid_version')
    m=re.search(r'\.g([a-f0-9]{7,40})$',v)
    return m[1] if m else 'v'+quote(v,safe='.-+')


def official(host,path):
    if host not in ('api.github.com','api.maa.plus') or not path.startswith('/'):
        raise ValueError('unexpected_origin')
    conn=http.client.HTTPSConnection(host,timeout=12)
    try:
        conn.request('GET',path,headers={'User-Agent':'arknights-automation-version-check','Accept':'application/json'})
        res=conn.getresponse()
        if res.status!=200:raise ValueError('http_'+str(res.status))
        data=res.read(24*1024*1024+1)
        if len(data)>24*1024*1024:raise ValueError('oversize')
        return json.loads(data.decode('utf-8-sig'))
    finally:conn.close()


def channel_info(channel,get=official):
    if channel not in CHANNELS:raise ValueError('unknown_channel')
    item=get('api.maa.plus','/MaaAssistantArknights/api/version/'+channel+'.json')
    v=version(item.get('version'))
    meta=item.get('details') or {}
    if (not v or meta.get('tag_name')!='v'+v or meta.get('draft') or
            not valid_release_url(meta.get('html_url'),v) or
            (channel=='stable' and (meta.get('prerelease') or '-' in v))):
        raise ValueError('channel_identity_unverified')
    return v,meta


def _commit(c):
    sha=c.get('sha','')
    if not SHA.fullmatch(sha):raise ValueError('commit_invalid')
    return sha


def _tree(get,c):
    sha=c['commit']['tree']['sha']
    if not SHA.fullmatch(sha):raise ValueError('tree_id_invalid')
    o=get('api.github.com',API+'/git/trees/'+sha+'?recursive=1')
    if o.get('truncated') is not False or o.get('sha')!=sha or not o.get('tree'):
        raise ValueError('tree_incomplete')
    tree={}
    for entry in o['tree']:
        if entry['type']=='tree':continue
        p=entry['path']
        if not p or p in tree or not SHA.fullmatch(entry['sha']):raise ValueError('tree_entry_invalid')
        tree[p]=(entry['mode'],entry['type'],entry['sha'])
    return tree


def _diff(get,old,new):
    left=_tree(get,old)
    right=_tree(get,new)
    return [[p,('added' if p not in left else 'removed' if p not in right else 'modified')]
            for p in sorted(left.keys()|right.keys()) if left.get(p)!=right.get(p)]


def _match(text):
    return [name for name,pattern,_ in SUBJECTS if re.search(pattern,text,re.I)]

def compare(old,new,get=official):
    start,end=ref(old),ref(new)
    if old==new:return dict(status='unchanged',complete=True,base=old,target=new,commits=[],files=[])
    commits=[];known=set();page=1;files=[];basis=None
    while True:
        packet=get('api.github.com',API+'/compare/'+start+'...'+end+'?per_page=100&page='+str(page))
        count=packet['total_commits']
        first=packet['base_commit']
        pair=(_commit(first),count)
        if (packet.get('status')=='identical' and page==1 and count==0
                and packet.get('ahead_by')==packet.get('behind_by')==0 and not packet.get('commits')
                and not packet.get('files') and all(a.startswith('v') or pair[0].startswith(a) for a in (start,end))):
            return dict(schema=1,status='identical',complete=True,base=old,target=new,before=pair[0],
                        after=pair[0],commits=[],files=[],topics=[],source=SOURCE+'/compare/'+pair[0]+'...'+pair[0])
        if (packet['status']!='ahead' or type(count)!=int or count<=0 or count!=packet['ahead_by']
                or packet['behind_by']!=0 or not packet.get('commits')
                or (basis and pair!=basis) or (not start.startswith('v') and not pair[0].startswith(start))):
            raise ValueError('nonlinear_or_incomplete_comparison')
        if page==1:basis=pair
        for row in packet['commits']:
            sha=_commit(row)
            if sha in known:raise ValueError('duplicate_commit')
            known.add(sha)
            commits.append([sha,_match(row['commit']['message'][:2048])])
        if len(commits)==count:break
        if len(commits)>count or page>100:raise ValueError('truncated_commits')
        page+=1
    if not end.startswith('v') and not commits[-1][0].startswith(end):
        raise ValueError('head_mismatch')
    # Compare lists omit files beyond 300. Trees also capture removals,
    # changed modes, submodule references and both ends of a rename.
    files=_diff(get,first,packet['commits'][-1])
    categories={k for _,tags in commits for k in tags}
    for p,_ in files:categories.update(_match(p))
    return dict(schema=1,status='complete',complete=True,base=old,target=new,
                before=basis[0],after=commits[-1][0],commits=commits,files=files,
                topics=[name for name,_,_ in SUBJECTS if name in categories],
                source=SOURCE+'/compare/'+basis[0]+'...'+commits[-1][0])

def _path(out,old,new):
    return Path(out)/'maa_update_policy/deltas'/(hashlib.sha256((old+'..'+new).encode()).hexdigest()+'.json')


def _seal(row):
    fields={k:v for k,v in row.items() if k!='digest'}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def _valid(row,old,new):
    if (not isinstance(row,dict) or row.get('schema')!=1 or row.get('base')!=old or row.get('target')!=new
            or row.get('complete') is not True or row.get('status') not in ('complete','identical')
            or not SHA.fullmatch(str(row.get('before',''))) or not SHA.fullmatch(str(row.get('after','')))
            or not isinstance(row.get('commits'),list) or not isinstance(row.get('files'),list)
            or row.get('count')!=len(row['commits']) or row.get('path_count')!=len(row['files'])
            or row.get('digest')!=_seal(row)):return False
    for v,sha in [(old,row['before']),(new,row['after'])]:
        if not ref(v).startswith('v') and not sha.startswith(ref(v)):return False
    if row.get('source')!=SOURCE+'/compare/'+row['before']+'...'+row['after']:return False
    if row['status']=='identical':
        return row['before']==row['after'] and not row['commits'] and not row['files']
    ids=[i[0] for i in row['commits']]
    paths=[i[0] for i in row['files']]
    if not ids or row['before'] in ids or len(set(ids))!=len(ids) or ids[-1]!=row['after']:return False
    if not all(SHA.fullmatch(k) for k in ids) or len(set(paths))!=len(paths):return False
    return all(kind in ('added','removed','modified') and isinstance(name,str) and name
               for name,kind in row['files']) and isinstance(row.get('topics'),list)



def summary(row):
    topics=row.get('topics') or []
    return {**{k:row[k] for k in ('status','complete','base','target','count','path_count','source','reason') if k in row},
            'highlights':[label for key,_,label in SUBJECTS if key in topics]}


def cached(out,old,new):
    f=_path(out,old,new)
    try:
        data=read_message(f)
        if _valid(data,old,new):return data
    except (OSError,TypeError,ValueError,AttributeError,KeyError,IndexError):pass
    return {}


def analyze(out,old,new,*,get=official):
    if not old or not new or version(old)!=old or version(new)!=new:
        return dict(status='unknown_version',complete=False)
    f=_path(out,old,new)
    try:
        saved=cached(out,old,new)
        if saved:return saved
        data=compare(old,new,get)
        data.update(count=len(data['commits']),path_count=len(data['files']))
        if data['status'] in ('complete','identical'):
            data['digest']=_seal(data)
            if not _valid(data,old,new):raise ValueError('comparison_invalid')
            atomic_json(f,data)
        return data
    except Exception as exc:
        reason=str(exc) if re.fullmatch('[a-z_0-9]{3,48}',str(exc)) else 'upstream_unavailable'
        return dict(status='incomplete',complete=False,base=old,target=new,reason=reason)


def _short(row,out,old,new,channel):
    data=summary(row)
    if row.get('complete') and old!=new:
        data['evidence']=str(_path(out,old,new))
    return dict(data,channel=channel,game_actions=0)


def requested(out,installed,channel,get=official):
    if channel not in CHANNELS or not version(installed):
        return dict(status='channel_unavailable',complete=False,game_actions=0)
    source=Path(out)/'maa_update_policy'/('channel-'+channel+'.json')
    now=int(time.time())
    try:
        new,release=channel_info(channel,get)
        result=_short(analyze(out,installed,new,get=get),out,installed,new,channel)
        result.update(fresh=True,checked_at=now,announcement=release['html_url'])
        if result['complete']:
            atomic_json(source,dict(base=installed,target=new,checked_at=now,channel=channel))
        return result
    except Exception:
        stored=read_message(source)
        last=version(stored.get('target'))
        if stored.get('base')==installed and stored.get('channel')==channel and last:
            if last==installed:
                return dict(channel=channel,base=installed,target=last,status='unchanged',complete=True,
                            game_actions=0,fresh=False,checked_at=stored.get('checked_at'),reason='offline_cached_range')
            old=cached(out,installed,last)
            if old:return dict(_short(old,out,installed,last,channel),fresh=False,
                               checked_at=stored.get('checked_at'),reason='offline_cached_range')
        return dict(channel=channel,base=installed,status='channel_unavailable',complete=False,game_actions=0)


def track(app,source,previous,installed):
    """No daemon service: only a bounded worker inside a real game owner."""
    out=Path(app.OUTPUT_DIR)
    v=installed['version']
    prior=version(previous.get('version'))
    stamp=read_message(source/'cache/version/summary.json')
    channel=str((read_message(source/'config/gui.new.json').get('Update') or {}).get('VersionType','Stable')).casefold()
    channels=[channel] if channel in CHANNELS else ['stable']
    manager=(Path(__file__).resolve().parent/'.project-reasoning/PROJECT_LOOP.md').is_file()
    if manager and 'alpha' not in channels:channels.append('alpha')
    targets={k:version((stamp.get(k) or {}).get('version')) for k in channels}
    state=out/'maa_update_policy/ranges.json'
    last=read_message(state)
    same=last.get('installed')==v
    if same and (not prior or prior==v):prior=version(last.get('previous'))
    if not prior:prior=v
    key=json.dumps([prior,v,targets],sort_keys=True)
    now=time.time()
    if last.get('key')==key and 0<=now-float(last.get('at',0))<(3600 if last.get('retry') else 86400):
        return
    # Only the development project refreshes upstream channels without an
    # observed change. Other installations follow their existing MAA channel.
    if not manager and prior==v and all(not n or n==v for n in targets.values()):return
    info=dict(key=key,installed=v,previous=prior,at=now,retry=True)
    atomic_json(state,info)
    def check():
        try:
            rows=[]
            if prior!=v:rows.append(_short(analyze(out,prior,v),out,prior,v,'installed'))
            for k,n in targets.items():
                if manager:
                    result=requested(out,v,k)
                    # A failed diff is still evidence of the release that was
                    # just announced. Older GUI hints cannot replace its target.
                    if result.get('status')=='channel_unavailable' and not result.get('target') and n and n!=v:
                        result=dict(_short(analyze(out,v,n),out,v,n,k),fresh=False,reason='local_channel_hint')
                    rows.append(result)
                elif n and n!=v:rows.append(_short(analyze(out,v,n),out,v,n,k))
            if read_message(state).get('at')==now:
                atomic_json(state,dict(info,comparisons=rows,retry=any(r.get('fresh') is False or not r.get('complete') for r in rows)))
        except Exception:return
    threading.Thread(target=check,name='maa-release-notes',daemon=True).start()

