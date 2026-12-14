"""On-demand WPF working set. Never mirror a player's MAA, OTA packages or logs.

The WPF client uses its executable's directory. Share compiled dependencies
where possible, but give every writable resource, preference and log a real,
private file. Core-only modules never call this builder.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from maa_connection_v1 import SEED, inspect, read, workspace_cache

VERSION=4
META='skill-maa-workspace.json'


def task_digest(base):
    """Hot activity tables may be replaced without a new MAA or stages.json."""
    records=[]
    # tasks.json itself is a writable per-GUI overlay tracked at source
    # by signature(); comparing its edited contents would erase private settings.
    for folder in ('resource/tasks/Stages','cache/resource/tasks/Stages'):
        tree=base/folder
        if not tree.exists():continue
        for here,dirs,names in os.walk(tree):
            here=Path(here);plain(here,folder=True)
            for sub in dirs:plain(here/sub,folder=True)
            for name in names:
                if not name.casefold().endswith('.json'):continue
                p=here/name;plain(p)
                records.append((p.relative_to(base).as_posix(),hashlib.sha256(p.read_bytes()).hexdigest()))
    return hashlib.sha256(json.dumps(sorted(records)).encode()).hexdigest()


def signature(src):
    records=[]
    for n in ('MAA.exe','MAA.dll','MaaCore.dll','MAA.deps.json','resource/version.json',
              'resource/tasks/tasks.json','cache/resource/version.json','cache/resource/tasks.json',
              'cache/resource/tasks/tasks.json','cache/gui/StageActivityV2.json','resource/stages.json',
              'resource/Arknights-Tile-Pos/overview.json'):
        p=src/n
        if p.is_file():
            st=p.stat();records.append((n,st.st_size,
                hashlib.sha256(p.read_bytes()).hexdigest() if n.endswith('.json') else (st.st_mtime_ns,st.st_ino)))
    # An official updater can atomically replace a tile while leaving the
    # index unchanged. A private hardlink still points at the old file then.
    tiles=src/'resource/Arknights-Tile-Pos'
    if tiles.is_dir():
        with os.scandir(tiles) as entries:
            for entry in entries:
                if entry.name.endswith('.json') and entry.name!='overview.json':
                    st=entry.stat(follow_symlinks=False)
                    records.append(('tile/'+entry.name,st.st_size,(st.st_mtime_ns,st.st_ino)))
    return hashlib.sha256(json.dumps([VERSION,str(src),sorted(records)],ensure_ascii=True).encode()).hexdigest()[:24]


def plain(path, *, folder=False):
    """Reject junctions/symlinks rather than copying files from outside the approved tree."""
    meta=path.lstat()
    if stat.S_ISLNK(meta.st_mode) or getattr(meta,'st_file_attributes',0)&0x400:
        raise ValueError('MAA 工作目录不跟随重解析点：'+str(path))
    if not (stat.S_ISDIR(meta.st_mode) if folder else stat.S_ISREG(meta.st_mode)):
        raise ValueError('不是普通目录/文件：'+str(path))


def under(root, child):
    root=root.resolve();child=Path(child)
    if not child.is_relative_to(root) or child.resolve()!=child:raise ValueError('MAA 私有路径越界或是链接')
    return child


def static_asset(relative):
    parts=tuple(s.casefold() for s in relative.parts);file=parts[-1]
    if parts[0]=='externals' and file.endswith('.dll'):return True
    if parts[0] not in ('resource','res'):return False
    if file.endswith(('.onnx','.ttf','.otf','.model')):return True
    # Immutable input, not a resource patch destination. Maps are installed
    # with atomic replacement; the mutable index and theme/activity overlays stay private.
    if 'arknights-tile-pos' in parts and file.endswith('.json') and file!='overview.json':return True
    return ('template' in parts and file.endswith('.png') and not {'uitheme','minigame'}.intersection(parts))


def isolated_config(src, shadow, seed):
    # Do not copy account backups, timers, update credentials or pending
    # downloads into another WPF instance. Existing legacy installations do not use this code.
    local=seed/'gui.new.json'
    p=local if local.is_file() else src/'config/gui.new.json'
    config={}
    if p.exists():
        plain(p);config=json.loads(read(p))
    if not isinstance(config,dict):raise ValueError('MAA GUI 配置无效')
    config['Update']={'CheckOnStartup':False,'CheckOnSchedule':False,'AutoDownloadUpdatePackage':False,
                      'AutoInstallUpdatePackage':False,'UpdatePackage':'','DoNotShowUpdate':True}
    config.pop('Timers',None)
    # MAA versions store RunDirectly/ScheduledStart at different levels.
    def disable(node):
        if isinstance(node,dict):
            for k,v in list(node.items()):
                if k in ('RemoteControl','ExternalNotification','PostActions','PreRunScript','PostRunScript'):
                    del node[k];continue
                if k in ('RunDirectly','StartsWithScript','StartEmulator','ForceScheduledStart',
                         'ExecuteScriptOnCopilot','ExecuteScriptOnManualStop','RunDurationLimitExecutePostActions',
                         'ScheduledWakeUp','AutoRun','StartWithWindows','StartupAutoRun') and type(v) is bool:node[k]=False
                elif isinstance(v,(dict,list)):disable(v)
        elif isinstance(node,list):
            for v in node:disable(v)
    disable(config)
    if not (shadow/'DirectML.dll').is_file():
        config.setdefault('Gui',{}).setdefault('Performance',{})['UseGpu']=False
    folder=shadow/'config';folder.mkdir(exist_ok=True)
    (folder/'gui.new.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')


def prepare(runtime,source):
    runtime=Path(runtime).resolve();src=inspect(Path(source).resolve())
    if src.is_relative_to(runtime) or runtime.is_relative_to(src):raise ValueError('安装目录与 Skill 重叠')
    seed=under(runtime,runtime/SEED);cache=workspace_cache(runtime,src);key=signature(src)
    if cache.is_relative_to(runtime):
        allowed=runtime
    elif src.name=='MAA-App' and src.parent.name=='.runtime_maa' and cache.is_relative_to(src.parent/'receiver-gui'):
        allowed=src.parent
    else:
        allowed=Path(os.environ['LOCALAPPDATA']).resolve()
    cache=under(allowed,cache)
    original=key
    tasks=task_digest(src)
    parent=under(allowed,cache/key);dest=under(allowed,parent/'MAA-App')
    def ready():
        tag=under(allowed,dest/META)
        if dest.exists():
            if not tag.is_file() or json.loads(read(tag)).get('identity')!=key:
                raise ValueError('已有不同的 MAA 隔离目录；不覆盖')
            inspect(dest);return task_digest(dest)==tasks
        return False
    if ready():return dest
    if dest.exists():
        # Keep old logs and private state. New task tables require an
        # isolated, validated view; unchanged installs retain the existing one.
        key=hashlib.sha256((original+tasks).encode()).hexdigest()[:24]
        parent=under(allowed,cache/key);dest=under(allowed,parent/'MAA-App')
        if ready():return dest
        if dest.exists():raise ValueError('隔离任务资源与绑定源不符，保留原现场')
    parent.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix='building-',dir=parent))
    counts={'shared_program_and_assets':0,'private_files':0,'private_bytes':0}
    def put(p,rel,share=False):
        plain(p);q=tmp/rel;q.parent.mkdir(parents=True,exist_ok=True)
        if share:
            try:os.link(p,q);counts['shared_program_and_assets']+=1;return
            except OSError:pass  # other volume/no hardlinks: only the required GUI runtime, never a whole install
        shutil.copyfile(p,q);counts['private_files']+=1;counts['private_bytes']+=q.stat().st_size
    try:
        for p in src.iterdir():
            if p.is_file() and (p.suffix.casefold()=='.dll' or p.name in ('MAA.exe','MAA.deps.json','MAA.runtimeconfig.json')):
                # Updates belong to the source; no updater executable or OTA in this workspace.
                try:put(p,p.name,share=p.suffix.casefold()=='.dll' or p.name=='MAA.exe')
                except PermissionError:
                    if p.name.casefold()!='directml.dll':raise
                    (tmp/p.name).unlink(missing_ok=True)  # optional GPU provider: use CPU, no ACL changes
        for name in ('resource','Res','externals','cache/resource'):
            tree=src/name
            if not tree.exists():continue
            for base,dirs,files in os.walk(tree):
                base=Path(base);plain(base,folder=True)
                for sub in dirs:plain(base/sub,folder=True)
                for f in files:
                    p=base/f
                    rel=p.relative_to(src);put(p,rel,share=static_asset(rel))
        for n in ('cache/gui/StageActivityV2.json','data/DepotData.json'):
            if (src/n).is_file():put(src/n,n)
        isolated_config(src,tmp,seed)
        (tmp/'debug').mkdir(exist_ok=True)
        inspect(tmp)
        if original!=signature(src) or tasks!=task_digest(src) or tasks!=task_digest(tmp):
            raise ValueError('构建期间 MAA 已更新，请在版本稳定后重试')
        (tmp/META).write_text(json.dumps(dict(identity=key,source=str(src),**counts),ensure_ascii=False),encoding='utf8')
        try:tmp.rename(dest)
        except OSError:
            if not ready():raise
        return dest
    finally:
        # Only our own unique staging directory; never traverse a supplied installation to clean up.
        if tmp.exists() and tmp.parent==parent and tmp.resolve()==tmp and tmp.name.startswith('building-'):
            shutil.rmtree(tmp)
