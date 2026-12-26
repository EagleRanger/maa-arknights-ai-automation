"""Explicit, local three-way upgrade. The notice never calls this module."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import zipfile

import receiver_setup_v1 as setup
from skill_update_notice_v1 import REPOSITORY, version

PREFIX='arknights-automation/skill/'
MANIFEST='runtime/SOURCE_MANIFEST.json'
BIND='runtime/'+setup.BINDING
HASH=lambda raw:hashlib.sha256(raw).hexdigest().upper()
# Relative to the original installation, independent of version. Never move/reset these on upgrade.
DATA_LAYOUT={'账号、实例、预算及排班':'runtime/config','逐账号进度与培养队列':'runtime/runtime_state',
             '个人偏好（按账号和设备隔离）':'runtime/runtime_state/preferences',
             '单次回执、结算与截图':'runtime/outputs','轮转的运行截图':'runtime/runtime_screenshots',
             '原便携 MAA 或按需隔离的工作目录':'runtime/.runtime_maa','本地 OCR 环境及模型':'runtime/.runtime',
             '玩家自采素材':'runtime/recipient_resources','本机任务合同':'runtime/.project-reasoning'}
PRIVATE_TREES={p.split('/')[1].casefold() for p in DATA_LAYOUT.values()}-{'config'}


def safe_name(n):
    p=PurePosixPath(n)
    if (not n or '\\' in n or ':' in n or p.is_absolute() or p.as_posix()!=n
            or any(s in ('.','..') or s.rstrip(' .')!=s or re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?',s,re.I)
                   for s in p.parts)):
        raise ValueError('非法发行包相对路径：'+n)
    if not n.startswith('runtime/'):
        return (n in ('SKILL.md','release.json','.gitattributes') or
                p.parts[0] in ('scripts','agents','templates','references') and '.local.' not in n.lower())
    parts=[s.casefold() for s in p.parts[1:]]
    if not parts:return False
    if parts[0]=='config':
        return n.endswith('.example.json') or n in ('runtime/config/event_toolbox_profiles.json','runtime/config/roguelike_tree_revisions.json')
    return (parts[0] not in PRIVATE_TREES|{'logs','project_contract.json','business_rules.json','venv'} and
            not any(s.startswith('.') or s=='__pycache__' for s in parts) and '.local.' not in n.lower())


def bundle(file):
    files={};seen=set()
    with zipfile.ZipFile(file) as z:
        entries=[i for i in z.infolist() if i.filename.startswith(PREFIX) and not i.is_dir()]
        if len(entries)>5000 or sum(i.file_size for i in entries)>128*1024*1024:raise ValueError('发行包超出源码包范围')
        for entry in entries:
            n=entry.filename[len(PREFIX):]
            if n.casefold() in seen or not safe_name(n):raise ValueError('包包含重复或本地专属路径：'+n)
            files[n]=z.read(entry);seen.add(n.casefold())
    if not {'release.json',MANIFEST,'SKILL.md'}<=files.keys():
        raise ValueError('不是完整 Skill 发行包；请从 Releases 附件获取，不使用源码快照')
    ident=json.loads(files['release.json']);manifest=json.loads(files[MANIFEST])
    if ident.get('repository')!=REPOSITORY or not version(ident.get('version')) or manifest.get('kind')!='source-integrity-only':
        raise ValueError('包身份或版本不属于此 Skill')
    if manifest.get('version',ident['version'])!=ident['version']:
        raise ValueError('发行版本和源码清单版本不一致')
    names=set()
    for row in manifest['files']:
        n='runtime/'+row['path']
        if n in names or n not in files or HASH(files[n])!=row['sha256'].upper():raise ValueError('发行清单不符：'+n)
        names.add(n)
    if names!={n for n in files if n.startswith('runtime/') and n!=MANIFEST}:raise ValueError('发行源码未全部列入清单')
    return ident['version'],files


def known_base(root,binding):
    """Only a reviewed manifest can supply the old file hashes without an old ZIP."""
    ref=binding.get('source_manifest_sha256')
    path=setup.local(root,MANIFEST)
    if not ref or not path.is_file() or setup.sha(path)!=ref:return None
    bases=setup.read(Path(__file__).with_name('upgrade_bases_v2.json'))
    spec=bases.get(ref)
    if not spec:return None
    rows=setup.read(path)['files']
    hashes={**spec['docs'],MANIFEST:ref}
    for row in rows:
        name='runtime/'+row['path']
        if name in hashes or not safe_name(name):raise ValueError('旧源码清单包含无效发行文件')
        hashes[name]=row['sha256'].upper()
    return spec['version'],hashes


def check_run(rt):
    from tools.ark_cooperation_control import process_alive
    for name in ('public_receiver_owner.json','current_daily.json'):
        path=rt/'runtime_state'/name
        if not path.exists():continue
        info=setup.read(path)
        if name=='current_daily.json':
            run=info.get('run_id','')
            if not re.fullmatch(r'daily-[\w-]+',run):raise ValueError('日常记录无法核实')
            manifest=rt/'outputs/run_manifests'/(run+'.json')
            if manifest.is_file() and setup.read(manifest).get('finished_at'):continue
        if process_alive(info.get('controller_pid')) is not False:
            return info.get('run_id') or 'unknown'
    return None


@contextmanager
def maintenance_lock():
    # Same named Windows mutex as the existing game owner; no GUI, no ADB.
    if os.name!='nt':raise ValueError('只在目标 Windows 安装上应用更新')
    import ctypes
    from ctypes import wintypes as W
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=(ctypes.c_void_p,W.BOOL,W.LPCWSTR);kernel.CreateMutexW.restype=W.HANDLE
    kernel.CloseHandle.argtypes=(W.HANDLE,)
    ctypes.set_last_error(0)
    handle=kernel.CreateMutexW(None,False,'Local\\ArknightsAutoCodex')
    if not handle:raise OSError('无法核定控制权，不更新')
    try:
        if ctypes.get_last_error()==183:raise ValueError('日常或模块执行中，等原宿主正常收尾；不热换、不关闭游戏')
        yield
    finally:kernel.CloseHandle(handle)


def replace(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    # A short-lived Windows reader can deny the rename even after our write
    # handle closed. Never unlink the destination or retry over a local edit.
    original=path.read_bytes() if path.exists() else None
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:stream.write(data)
        for pause in (.05,.15,.35,None):
            try:
                os.replace(tmp,path)
                return
            except PermissionError as exc:
                if pause is None or getattr(exc,'winerror',None) not in (5,32,33):raise
                time.sleep(pause)
                if (path.resolve()!=path.absolute() or Path(tmp).resolve()!=Path(tmp).absolute()
                        or Path(tmp).read_bytes()!=data
                        or (path.read_bytes() if path.exists() else None)!=original):
                    raise ValueError('文件在等待替换时已变化，保留原件：'+str(path)) from exc
    finally:Path(tmp).unlink(missing_ok=True)


def rotation_offer(rt,binding,extras):
    """Discover likely overlap from names and option keys only; never import player scripts."""
    from receiver_habits_v2 import rotation,TRUST_NOTICE
    data=setup.read(setup.bound_profile(rt,binding))
    state=rotation(rt,data)
    if state['mode']!='pending':return state
    pattern=re.compile(r'trust|信赖|副手|活动室|deput(?:y|ies)|activity[_-]?room|assistant[_-]?(?:swap|rotate)',re.I)
    hints=[path for path in sorted(extras) if pattern.search(path)]
    if any(pattern.search(key) for key in data):
        hints.append('profile:possible_trust_option')
    return dict(state,ask_on_upgrade=True,possible_overlap=hints[:12],notice=TRUST_NOTICE,
                question='收完信赖后，标准日常会把活动室和副手中满200%的换成未满干员。你原来怎么安排？启用内置 / 结合个人方案优化 / 沿用原方案 / 关闭。未确认不启用。',
                choices=['builtin','merge','existing','off'],
                merge='保留玩家已在用的部分，只接明确分给内置的位置。不能拆分的同类流程不并用。',
                next='在升级后的原目录用 preferences --trust-rotation 预览；merge 还需 --builtin-slots。核对分工，玩家确认后加 --apply，不导入私人脚本。')


def personal_routes(rt,binding):
    """List merge destinations and file references only. No importing local code or notes."""
    managed=set(binding.get('managed_files',{}))|{setup.BINDING,setup.PROFILE,'config/game_runtime_target_v1.json'}
    managed.update(row['path'] for row in setup.read(rt/'SOURCE_MANIFEST.json').get('files',[]))
    extras=[]
    for folder in ('config','runtime_state',''):
        base=setup.local(rt,folder)
        if not base.is_dir() or base!=rt/folder:continue
        for file in base.iterdir():
            name=file.relative_to(rt).as_posix()
            if (name in managed or file.name=='SOURCE_MANIFEST.json' or file.is_symlink() or not file.is_file()
                    or file.suffix.lower() not in ('.md','.py','.json','.toml','.yaml','.yml','.ini')):continue
            extras.append(name)
    from receiver_habits_v2 import mechanist
    return dict(paired=bool(binding.get('local_project')),keep_binding=setup.BINDING,
                mechanist=mechanist(rt,setup.read(setup.bound_profile(rt,binding))),
                trust_rotation=rotation_offer(rt,binding,extras),
                review_only=sorted(extras)[:24],additional_files=max(0,len(extras)-24),
                habits='ark.py preferences',stage_ideas='ark.py preferences --stage <关号> --layer <层>',
                rule='保留原件；按需核对个人文件，只迁移玩家确认的字段。未知代码不加载，私人配对沿原入口验证。')


def existing_card(installed):
    root=Path(installed).resolve();rt=root/'runtime'
    if not (root/'SKILL.md').is_file() or setup.read(root/'release.json').get('repository')!=REPOSITORY:
        raise ValueError('请指定原方舟 Skill 安装目录，不按目录名猜账号')
    if not setup.local(root,BIND).is_file():
        return dict(status='legacy_binding_unavailable',game_actions=0,changed_files=0,
            next='保留原目录；先核原安装的设备配置与运行回执，不套用新用户默认值。')
    binding=setup.read(setup.local(root,BIND))
    profile=setup.bound_profile(rt,binding)
    d=setup.read(profile)
    active=check_run(rt)
    known=known_base(root,binding)
    from receiver_habits_v2 import summary
    extras=('自动兑换活动代币（新配置）' if d.get('auto_event_currency') is True else
            '有限活动币库存（沿用旧选择）' if d.get('allow_finite_event_currency') else
            '仅免费活动工具（沿用旧选择）' if d.get('enable_event_toolbox_in_daily') else '未启用（沿用旧选择）')
    return dict(status='wait_for_current_owner' if active else 'existing_install_handoff',game_actions=0,changed_files=0,
        version=setup.read(root/'release.json').get('version'),
        bound_source_manifest_sha256=binding.get('source_manifest_sha256'),
        daily=d.get('daily_modules','沿现有标准日常'),
        base_plan=d.get('base_plan'),periodic_sss=d.get('enable_sss_in_daily',False),event_extras=extras,
        resources=d.get('resources'),current_run=active,data_locations=DATA_LAYOUT,
        habits=summary(rt,d),recognized_baseline=bool(known),personal=personal_routes(rt,binding),
        preserve=['原账号/实例/解释器和基建方案','自选链、药石和各币种预算','runtime_state 下的培养队列、逐账号已完成记录',
                  'outputs 下的原会话、战斗回执和剩余预算','本机 MAA、OCR 和用户额外文件'],
        next=('等原任务安全收口，不重跑。' if active else '保留本机配对，核对原配对入口，不用公开包覆盖。' if binding.get('local_project') else '用 --new-zip 预览，不必再找旧包。' if known else
              '先核原版指纹。找对应旧 ZIP 后再预览，不用重新初始化。'))


def transfer(installed, old_zip, new_zip, *, apply=False, backup_parent=None):
    from contextlib import nullcontext
    root=Path(installed).resolve()
    if not (root/'SKILL.md').is_file():raise ValueError('请指定原安装中包含 SKILL.md 的目录')
    dest,new=bundle(new_zip)
    installed_release=setup.read(setup.local(root,'release.json'))
    installed_version=installed_release.get('version')
    if installed_release.get('repository')!=REPOSITORY or not version(installed_version):
        raise ValueError('原安装身份无法核验')
    if version(dest)<version(installed_version):raise ValueError('不降级')
    if old_zip:
        source,files=bundle(old_zip)
        if version(dest)<version(source):raise ValueError('不降级')
        old={name:HASH(raw) for name,raw in files.items()}
    if apply and setup.sha(setup.ROOT/'SOURCE_MANIFEST.json')!=HASH(new[MANIFEST]):
        raise ValueError('请从与新版 ZIP 一致的干净解压目录运行升级命令')
    with (maintenance_lock() if apply else nullcontext()):
        if check_run(root/'runtime'):
            raise ValueError('旧会话尚未结束；不热换、不重放')
        bind_path=setup.local(root,BIND)
        if not bind_path.is_file():raise ValueError('旧安装没有可验证绑定；保留原文件，对照旧版人工合并，不冒充首次安装')
        binding=setup.read(bind_path);manifest=setup.local(root,MANIFEST)
        if not manifest.is_file() or setup.sha(manifest)!=binding.get('source_manifest_sha256'):
            raise ValueError('原安装来源或绑定已改变，保留现场对照原始备份，不重签清单')
        profile=setup.bound_profile(root/'runtime',binding)
        if not profile.is_file() or setup.sha(profile)!=binding.get('profile_sha256'):
            raise ValueError('玩家配置与原绑定不一致，请先核对原设置；不覆盖')
        for path,sha in binding.get('managed_files',{}).items():
            f=setup.local(root/'runtime',path)
            if not f.is_file() or setup.sha(f)!=sha:raise ValueError('原本地合同有修改：'+path+'；保留修改，先合并')
        outcome=dict(from_version=installed_version,to_version=dest,game_actions=0,downloads=0,private_data_replaced=False,
                     personal=personal_routes(root/'runtime',binding))
        if binding.get('local_project'):
            return dict(outcome,status='paired_install_review',changed_files=0,next='原安装含私有配对组件，不用独立包覆盖。')
        if HASH(new[MANIFEST])==binding['source_manifest_sha256']:
            setup.configured(profile,root/'runtime')
            if version(installed_version)!=version(dest):raise ValueError('本机版本与清单不符')
            return dict(outcome,status='already_current',changed_files=0)
        if not old_zip:
            base=known_base(root,binding)
            if not base:
                return dict(outcome,status='baseline_needs_review',changed_files=0,
                    bound_source_manifest_sha256=binding['source_manifest_sha256'],
                    next='没有匹配的发行记录；提供对应的 --old-zip 后再预览。保留原安装和设置。')
            source,old=base
        if old[MANIFEST]!=binding['source_manifest_sha256'] or version(installed_version)!=version(source):
            return dict(outcome,status='baseline_needs_review',changed_files=0,
                        bound_source_manifest_sha256=binding['source_manifest_sha256'],
                        supplied_old_manifest_sha256=old[MANIFEST],
                        next='版本号相同也可能对应不同源码。找指纹准确的旧 ZIP 或已审核本地备份；保留现有绑定，不重跑 onboard、init 或游戏。')
        changes={};before={};conflicts=[]
        profile_data=setup.read(profile)
        active_base=setup.local(root/'runtime',profile_data['base_plan']) if profile_data.get('base_plan') else None
        local_handoff=setup.read(setup.local(root/'runtime',setup.HANDOFF))
        entry=(local_handoff.get('daily_runtime') or {})
        file='runtime/'+entry.get('entrypoint','').split(' ')[0]
        if file not in new or HASH(new[file])!=str(entry.get('sha256')).upper():
            return dict(outcome,status='entrypoint_needs_review',changed_files=0,next='新版每日入口身份不同；先迁移已选合同和任务入口，不覆盖原设置。')
        for name,data in new.items():
            path=setup.local(root,name);local=path.read_bytes() if path.is_file() else None
            if path!=root/name:
                conflicts.append(name);continue  # user-managed links are not update destinations
            if local==data:continue
            if name in old and old[name]==HASH(data) and not name.startswith('runtime/'):continue  # local-only docs
            if path==active_base:
                conflicts.append(name);continue  # even a bundled example can be the user's chosen plan
            baseline=old.get(name)
            if (HASH(local) if local is not None else None)!=baseline:
                conflicts.append(name);continue
            changes[name]=data;before[name]=local
        if conflicts:
            def review(name):
                f=setup.local(root,name)
                return dict(file=name,prior=old.get(name),local=setup.sha(f) if f==root/name and f.is_file() else None,
                            incoming=HASH(new[name]),route='keep_active_base' if f==active_base else
                            'private_code_review' if name.endswith(('.py','.ps1')) else 'extract_preferences_or_stage_notes')
            return dict(outcome,status='local_edits_need_merge',conflicts=conflicts,changed_files=0,
                        review=[review(n) for n in conflicts],next='保留原件，对照原版、自改版、新版；先分离偏好和打法，代码差异单独复验。')
        if not changes:return dict(outcome,status='already_current',changed_files=0)
        if not apply:return dict(outcome,status='review_before_apply',changed_files=len(changes),
            changed_paths=sorted(changes),next='仅玩家要求更新才使用同一命令加 --apply；不改原账号、排班、进度或定时。')
        # Only this source digest is rebound. Preserve the old identity, paths,
        # preferences, task hashes and any future fields verbatim in the object.
        before[BIND]=bind_path.read_bytes()
        updated=dict(binding,source_manifest_sha256=HASH(new[MANIFEST]))
        if 'bound_target' not in binding:
            _,_,target=setup.profile(profile,root/'runtime')
            updated['bound_target']={k:str(target[k]) for k in ('created_timestamp','android_version','package')}
        changes[BIND]=(json.dumps(updated,ensure_ascii=False,indent=2)+'\n').encode()
        folder=Path(backup_parent or Path(os.environ.get('LOCALAPPDATA') or Path.home())/'ArknightsAutomation/upgrade-backups')
        backup=(folder/HASH(str(root).encode())[:16]/datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        if backup.is_relative_to(root):raise ValueError('备份目录不能在原 Skill 目录内')
        backup.mkdir(parents=True,exist_ok=False)
        for name,raw in before.items():
            if raw is not None:
                path=setup.local(backup,name);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        (backup/'upgrade-files.json').write_text(json.dumps({'installation':str(root),'new_files':[n for n,v in before.items() if v is None]},indent=2),encoding='utf8')
        written=[]
        try:
            for n,data in changes.items():
                path=setup.local(root,n);current=path.read_bytes() if path.exists() else None
                if current!=before[n]:raise ValueError('写入前文件再次变化：'+n)
                replace(path,data);written.append(n)
            setup.configured(profile,root/'runtime')  # actual binding, source integrity and user-owned contract hashes
        except BaseException:
            for n in reversed(written):
                path=setup.local(root,n)
                if path.read_bytes()!=changes[n]:raise RuntimeError('回滚时遇到其他写入，保留备份：'+str(backup))
                if before[n] is None:path.unlink()
                else:replace(path,before[n])
            raise
        return dict(outcome,status='updated_preserving_local_data',changed_files=len(changes)-1,backup=str(backup),
                    next='在原安装运行 current 查进度，再用原配置 check --task daily --probe；不重做首次接入或已完成任务。')
