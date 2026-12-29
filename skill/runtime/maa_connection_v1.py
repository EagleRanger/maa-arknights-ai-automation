"""Select the recipient's own MAA. Discover/read only; old bindings stay portable."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
BINDING = 'config/receiver_binding_v1.json'
LEGACY = '.runtime_maa/MAA-App'
VIEW = '.runtime_maa/gui-v1'
SEED = 'config/maa_private_seed'
CONTEXT = 'ARK_RECEIVER_MAA_CONTEXT'
# Only operations verified to use local OCR/ADB or the official read-only resource
# tree + a per-run AsstSetUserDir. GUI queue/config writers use the private workspace.
DIRECT = frozenset(('observe','navigation.home','tutorial.ai','module.audit','goal.module',
                    'operator.module.inspect','operator.paradox','vouchers.inspect','goal.red_catalyst',
                    'activity.signin','activity.press','activity.rewards','goal.activity_rewards',
                    'roguelike.inspect','roguelike.rewards','roguelike.growth','reclamation.rewards','base.room.trust',
                    'goal.mechanist','mainline.inspect'))


def read(path):
    return Path(path).read_text(encoding='utf-8-sig')


def path_of(value):
    p = Path(os.path.expandvars(str(value).strip().strip('"'))).expanduser()
    if not p.is_absolute(): raise ValueError('MAA 路径须为本机绝对路径')
    return (p.parent if p.name.casefold() == 'maa.exe' else p).resolve()


def inspect(root):
    root = Path(root)
    required = ('MAA.exe','MAA.dll','MaaCore.dll','resource/item_index.json','resource/tasks/tasks.json')
    missing = [n for n in required if not (root/n).is_file()]
    if missing: raise ValueError('MAA 安装不完整：'+str(root)+' 缺 '+', '.join(missing))
    return root


def discovered(env=None):
    e=os.environ if env is None else env
    local=Path(e.get('LOCALAPPDATA') or Path.home()/'AppData/Local')
    guess=[local/'MAA-App', local/'Programs/MAA', local/'MaaAssistantArknights']
    packages=local/'Microsoft/WinGet/Packages'
    if packages.is_dir():
        for pkg in sorted(packages.glob('MaaAssistantArknights.MaaAssistantArknights_*')):
            guess.extend([pkg, *(f.parent for f in pkg.glob('*/MAA.exe'))])
    exe=shutil.which('MAA.exe',path=e.get('PATH',''))
    if exe:guess.append(Path(exe).resolve().parent)
    if os.name=='nt' and env is None:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive,r'Software\Microsoft\Windows\CurrentVersion\App Paths\MAA.exe') as k:
                    guess.append(path_of(winreg.QueryValueEx(k,'')[0]))
            except (OSError,ValueError):pass
    found=[]
    for folder in guess:
        try:p=inspect(folder.resolve())
        except (ValueError,OSError):continue
        if p not in found:found.append(p)
    return found


def select(root=ROOT, *, explicit=None, profile=None, env=None):
    root=Path(root).resolve();old=root/LEGACY;e=os.environ if env is None else env
    binding=root/BINDING
    saved=json.loads(read(binding)) if binding.is_file() else {}
    spec=saved.get('maa_connection',{}) if binding.is_file() else {}
    if (binding.is_file() and 'maa_connection' not in saved) or spec.get('mode')=='legacy_portable':
        if explicit and path_of(explicit)!=old:raise ValueError('已有便携绑定不自动改用其他 MAA')
        return dict(mode='legacy_portable',source=str(old))
    if spec and spec.get('mode') not in ('installed','auto'):raise ValueError('未知的 MAA 绑定，保留原配置')
    fixed=spec.get('source') if spec.get('mode')=='installed' else None
    if fixed and explicit and path_of(fixed)!=path_of(explicit):raise ValueError('已有 MAA 绑定，不自动换目录')
    val=fixed or explicit or (profile or {}).get('maa_root') or e.get('ARKNIGHTS_MAA_ROOT') or e.get('ARKNIGHTS_MAA_PATH')
    if val:
        folder=path_of(val)
        # Never select a managed view as a new installation or use nested trees as write targets.
        if folder==old:return dict(mode='legacy_portable',source=str(old))
        if folder.is_relative_to(root) or root.is_relative_to(folder):raise ValueError('MAA 安装目录与 Skill 目录重叠')
        inspect(folder)
        return dict(mode='installed',source=str(folder))
    options=[i for i in discovered(env) if not i.is_relative_to(root) and not root.is_relative_to(i)]
    if len(options)==1:return dict(mode='installed',source=str(options[0]))
    if len(options)>1:raise ValueError('发现多套 MAA，请用 --maa-root 选择一次：'+'；'.join(map(str,options)))
    if (old/'MAA.exe').is_file():return dict(mode='legacy_portable',source=str(old))
    raise ValueError('未找到完整 MAA；已安装可用 onboard --maa-root 指定 MAA.exe 或目录，无需复制。')


def binding_choice(root, data):
    try:
        pick=select(root,profile=data)
        return {'mode':'legacy_portable'} if pick['mode']=='legacy_portable' else pick
    except ValueError:
        if data.get('maa_root'):raise
        return {'mode':'auto'}  # configuration can precede a first MAA install; never masquerades as legacy


def needs_private(tasks):
    for row in tasks:
        t,opts=(row['task'],row.get('inputs') or {}) if isinstance(row,dict) else (row,{})
        if t in DIRECT:continue
        if t in ('module.one','module.resolve','module.bulk') and not any(
                opts.get(k) for k in ('include_missions','mission_job','mission_supply','prepare')):continue
        return True
    return False


def context():
    raw=os.environ.get(CONTEXT)
    return json.loads(raw) if raw else {}


def workspace_cache(runtime,src):
    """Prefer same-volume links when a Skill is on a different drive from an AppData install."""
    import hashlib
    root=Path(runtime).resolve();src=Path(src).resolve()
    local=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local').resolve()
    if os.name=='nt' and root.drive!=src.drive:
        key=hashlib.sha256(str(root).casefold().encode()).hexdigest()[:20]
        if local.drive==src.drive:
            return local/'ArknightsAutomation/maa-gui'/key
        # Managed project installations have a writable sibling cache on
        # their own volume. Keep large immutable assets shareable.
        if src.name=='MAA-App' and src.parent.name=='.runtime_maa':
            return src.parent/'receiver-gui'/key
    return root/VIEW


def validate_context(c):
    root=Path(c['runtime']).resolve();source=path_of(c['source']);active=Path(c['active']).resolve()
    if c['route']=='legacy_portable' and active==source==root/LEGACY:return active
    if source.is_relative_to(root) or root.is_relative_to(source):raise ValueError('不接受重叠的 MAA 安装')
    if c['route']=='installed' and active==source:return active
    if c['route']=='isolated_gui' and active.parent.parent==workspace_cache(root,source) and active.name=='MAA-App':
        from maa_gui_workspace_v1 import META,plain
        tag=active/META
        plain(tag)
        record=json.loads(read(tag))
        if record.get('identity')==active.parent.name and record.get('source')==str(source):
            return active
    raise ValueError('MAA 运行路径与绑定不符')


def writable_root(path, fallback):
    """For a writer only the actual selected managed root is valid, including across drives."""
    c=context()
    root=Path(path).resolve()
    if c:
        if c['route']=='installed' or validate_context(c)!=root:
            raise ValueError('资源补丁只写本次隔离目录，不修改玩家 MAA')
    else:
        root.relative_to(Path(fallback).resolve())
    return root


def set_env(c):
    active=validate_context(c)
    return {CONTEXT:json.dumps(c,ensure_ascii=False),'ARKNIGHTS_MAA_ROOT':str(active),'ARKNIGHTS_MAA_PATH':str(active/'MAA.exe')}


def plan(root, data, tasks, *, launch=False):
    pick=select(root,profile=data);root=Path(root).resolve()
    if pick['mode']=='legacy_portable':
        return dict(runtime=str(root),source=pick['source'],active=pick['source'],route='legacy_portable',private_needed=False)
    src=inspect(path_of(pick['source']));need=needs_private(tasks)
    c=dict(runtime=str(root),source=str(src),active=str(src),route='installed',private_needed=need)
    if launch:foreign_gui(c)
    if need and launch:
        from maa_gui_workspace_v1 import prepare
        c.update(route='isolated_gui',active=str(prepare(root,src)))
    return c


def foreign_gui(c,processes=None):
    """Do not attach to or close a player's GUI, even if its log currently says 'idle'."""
    if not c or c['route']=='legacy_portable':return
    if processes is None:
        import psutil
        processes=(p.info for p in psutil.process_iter(['name','exe'],ad_value=None))
    allowed=validate_context(c) if c['route']=='isolated_gui' else None
    for p in processes:
        if (p.get('name') or '').casefold() not in ('maa.exe','maa.updater.exe'):continue
        exe=p.get('exe')
        if not allowed or not exe or Path(exe).resolve().parent!=allowed:
            raise RuntimeError('已有玩家 MAA 或更新程序在运行；保留原窗口和任务，空闲退出后再接。')


def before_operation(app, task, inputs=None):
    c=context()
    if not c or c['route']=='legacy_portable':return
    foreign_gui(c)
    if c['route']!='installed' or not needs_private((dict(task=task,inputs=inputs),)):return
    if app._maa_task_queue_running() is not False:raise RuntimeError('队列忙，不切换 MAA 配置')
    from maa_gui_workspace_v1 import prepare
    from maa_portable_runtime_v1 import bind
    app._close_maacore_screenshot_bridge()
    c.update(active=str(prepare(Path(c['runtime']),Path(c['source']))),route='isolated_gui',private_needed=True)
    os.environ.update(set_env(c))
    bind(app)


@contextmanager
def protect(app):
    """New connections leave updates to the registered installation and never stop a foreign GUI."""
    from contextlib import ExitStack
    from unittest.mock import patch
    c=context()
    if not c or c['route']=='legacy_portable':
        yield;return
    def ready(*a,**kw):
        current=context();foreign_gui(current)
        return app._maa_critical_files_healthy(str(validate_context(current)))
    def guard(original, *, gui=False):
        def run(*a,**kw):
            current=context();foreign_gui(current)
            if gui and current['route']=='installed':
                raise RuntimeError('该操作会写 GUI 配置，须先进入本次模块的隔离目录')
            return original(*a,**kw)
        return run
    # Old bootstrap/close paths contain taskkill /IM. A name-only kill would also
    # hit a personal MAA started between the queue check and cleanup.
    system=app.subprocess
    class OwnedProcesses:
        def __getattr__(self,k):return getattr(system,k)
        def run(self,args,*a,**kw):
            if isinstance(args,(list,tuple)) and args:
                words=[str(w).casefold() for w in args]
                if Path(words[0]).stem=='taskkill' and '/im' in words:
                    index=words.index('/im')
                    if words[index+1] in ('maa.exe','maa.updater.exe'):
                        import psutil
                        current=context();foreign_gui(current);allowed=validate_context(current)
                        result=system.CompletedProcess(args,0,stdout='' if kw.get('text') else b'',stderr='' if kw.get('text') else b'')
                        if current['route']=='installed':return result  # native-only never owns a MAA GUI
                        for proc in psutil.process_iter(['name','exe']):
                            try:
                                if (proc.info.get('name') or '').casefold()!=words[index+1]:continue
                                if Path(proc.exe()).resolve().parent!=allowed or not proc.is_running():continue
                                command=list(args);command[index:index+2]=['/pid',str(proc.pid)]
                                result=system.run(command,*a,**kw)
                            except psutil.NoSuchProcess:pass
                        return result
            return system.run(args,*a,**kw)
    with ExitStack() as stack:
        stack.enter_context(patch.object(app,'subprocess',OwnedProcesses()))
        for key in ('_maa_task_queue_running','_stop_idle_maa_for_update','cleanup_after_task','_launch_maa_for_background_control'):
            stack.enter_context(patch.object(app,key,guard(getattr(app,key),gui=key=='_launch_maa_for_background_control')))
        stack.enter_context(patch.object(app,'ensure_maa_install_ready',ready))
        yield
