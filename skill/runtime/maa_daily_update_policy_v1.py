"""Initial MAA startup may update; active daily work defers OTA until next day."""
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
import json
import time
import re
from ark_host.cooperation_v1 import atomic_json, read_message


def settle_gui(sample, accept, wait, clock=time.monotonic, timeout=120):
    """Watch only this launch. Never submit a task, reuse old HWNDs or replay anything."""
    began=clock();old_pid=None;last=None;stable=0;clicked=False;updating=False;download_done=None
    deferred_owner=None
    while clock()-began<timeout:
        pid,hwnd,tail=sample()
        if 'Delegated pending update failed' in tail:return False
        restart=('Delegating pending update apply' in tail or 'Pending update package detected' in tail
                 or 'Shutdown and restart' in tail)
        if old_pid is None and pid and not updating and not restart:old_pid=pid
        if not clicked and not restart:
            try:
                answer=accept()
                if isinstance(answer,tuple):deferred_owner=answer
                clicked=bool(answer)
            except OSError:pass  # window provider disappeared during the official restart
        updating=updating or (clicked and deferred_owner is None) or restart
        stable=stable+1 if pid and (pid,hwnd)==last else int(bool(pid))
        last=(pid,hwnd)
        if updating:
            if stable>=2 and ('Delegated pending update completed successfully' in tail and (old_pid is None or pid!=old_pid) or
                    (old_pid and pid!=old_pid and 'Version v' in tail and 'Delegating pending update apply' not in tail)):
                return True
        elif deferred_owner is not None:
            if stable>=2 and last==deferred_owner:return True
        elif stable>=2 and clock()-began>=10:
            if not ('Start to download file' in tail and 'MAAComponent-OTA-' in tail):return True
            if re.search(r'Update\.UpdatePackage has been set: .*? -> `MAAComponent-OTA-',tail):
                if download_done is None:download_done=clock()
                if clock()-download_done>=15:return True  # downloaded only, no install accepted/started
        wait(1)
    return False


def game_day():
    return (datetime.now().astimezone() - timedelta(hours=4)).date().isoformat()


def observe_install_identity(app):
    from maa_update_brief_v1 import observe
    observe(app)


def download_prompt(ua,app,rows):
    mains={(r['pid'],r['hwnd']) for r in rows if r['visible'] and not r['enabled']
           and not r['owner'] and r['title'].startswith('MAA') and r['class_name'].startswith('HwndWrapper[')}
    matches=[r for r in rows if r['visible'] and r['enabled'] and r['title']=='新版本下载完成'
             and (r['pid'],r['owner']) in mains and r['class_name'].startswith('HwndWrapper[')]
    if (len(mains)!=1 or len(matches)!=1 or
        sum(r['visible'] and r['title']=='新版本下载完成' for r in rows)!=1):return None
    match=matches[0]
    dlg=ua.ControlFromHandle(match['hwnd'])
    if not dlg or dlg.ProcessId!=match['pid'] or dlg.Name!=match['title']:return None
    nodes=app._uia_descendants(dlg,max_depth=8)
    body=''.join(''.join(str(n.Name).split()) for n in nodes if n.ControlTypeName=='TextControl')
    buttons=[n for n in nodes if n.ControlTypeName=='ButtonControl' and n.IsEnabled and not n.IsOffscreen]
    # Some WPF builds expose a title and a Pane for the body, plus the
    # window's own blank close button. Never grant an update on that shape.
    labels={}
    for node in buttons:
        name=str(node.Name or '').strip()
        ident=str(getattr(node,'AutomationId','') or '')
        if not name and ident=='PART_ButtonClose':continue
        if name not in ('确认','稍后') or name in labels:return None
        if getattr(node,'ProcessId',match['pid'])!=match['pid']:return None
        if ident in ('Cancel','Confirm') and ident!=('Cancel' if name=='稍后' else 'Confirm'):return None
        labels[name]=node
    if set(labels)!={'确认','稍后'}:return None
    if len(buttons)==2 and '是否立即更新MAA？（重启进程）' in body:return labels
    if (body in ('新版本下载完成','新版本下载完成是否立即更新MAA？（重启进程）','是否立即更新MAA？（重启进程）')
        and getattr(labels['确认'],'AutomationId',None)=='Confirm'
        and getattr(labels['稍后'],'AutomationId',None)=='Cancel'):
        return {'稍后':labels['稍后']}
    return None


def startup_allowed(upd,package=''):
    # The updater's channel and the player's install preference are independent
    # of the read-only upstream comparison requested by the user.
    if str(upd.get('VersionType','')).casefold()!='stable':return True
    if upd.get('AutoInstallUpdatePackage') is False:return False
    return not re.search(r'[-.](alpha|beta|rc|nightly|dev)(?=[.\d_\-]|$)',
                         ' '.join(str(x or '') for x in (package,upd.get('Name'),upd.get('UpdatePackage'))),re.I)


def update_dialog(ua, app, accept):
    from maa_window_handle_v2 import inventory
    rows=inventory(app.MAA_PATH)
    if any(r['visible'] and r['title']=='新版本下载完成' for r in rows):
        buttons=download_prompt(ua,app,rows)
        if not buttons or app._maa_task_queue_running() is not False:return False
        dialog=next(r for r in rows if r['visible'] and r['enabled'] and r['title']=='新版本下载完成')
        key=(dialog['pid'],dialog['owner'],dialog['hwnd'])
        if getattr(app,'_deferred_update_dialog',None)==key:return False
        if accept and '确认' in buttons:
            buttons['确认'].GetInvokePattern().Invoke()
            return True
        # Claim before Invoke: an acknowledgement failure is not a reason to click again.
        app._deferred_update_dialog=key
        buttons['稍后'].GetInvokePattern().Invoke()
        return key[:2]
    for row in rows:
        if not row['visible'] or not row['enabled'] or '更新' not in row['title']:
            continue
        root = ua.ControlFromHandle(row['hwnd'])
        nodes = [root] + app._uia_descendants(root, max_depth=8)
        text = ''.join(str(getattr(n, 'Name', '')) for n in nodes)
        if '是否立即更新' not in text or 'MAA' not in text:
            continue
        names = {'确认', '是', '确定', 'OK', 'Yes'} if accept else {'稍后', '否', '取消', 'No', 'Later'}
        buttons = [n for n in nodes if getattr(n, 'ControlTypeName', '') == 'ButtonControl'
                   and str(getattr(n, 'Name', '')).strip() in names
                   and getattr(n, 'IsEnabled', False) and not getattr(n, 'IsOffscreen', True)]
        if len(buttons) == 1:
            buttons[0].GetInvokePattern().Invoke()
            return True
    return False


@contextmanager
def boundary(app):
    original_launch, original_wait = app._launch_maa_for_background_control, app.wait
    deferred = Path(app.OUTPUT_DIR) / 'maa_update_policy' / 'deferred.json'
    saved_at_entry = read_message(deferred)
    state = dict(phase='daily_active' if saved_at_entry.get('game_day') == game_day()
                 else 'initial_startup', deferred=False)
    last_poll = [0.0]
    cursor=[None]
    # The outer boundary is installed before the selected host binds its MAA.
    # Observing here would record AppData's unrelated version every morning.

    def config():
        p = Path(app.MAA_CONFIG) / 'gui.new.json'
        return p, json.loads(p.read_text('utf-8-sig'))

    def launch():
        observe_install_identity(app)
        if state['phase']!='initial_startup':
            from maa_update_brief_v1 import publish
            publish(app)
        app._RUN_SUMMARY['maa_update_policy'] = state
        if state['phase']=='initial_startup' and getattr(app,'MAA_GUI_LOG',None):
            path=Path(app.MAA_GUI_LOG)
            cursor[0]=path.stat().st_size if path.exists() else 0
        p, cfg = config()
        upd = cfg.setdefault('Update', {})
        saved = read_message(deferred)
        if state['phase'] == 'initial_startup':
            for key, value in (saved.get('settings') or {}).items():
                upd[key] = value
            current=getattr(app,'_maa_version_from_deps',lambda:'')()
            ota=re.search(r'-OTA-v([\d.]+)_v([\d.]+)-',str(saved.get('package','')),re.I)
            if ota and current and ota[1]!=str(current).lstrip('v'):
                saved.pop('package',None);saved.pop('target',None)
                atomic_json(deferred,saved)
            if saved.get('package') and saved.get('game_day') != game_day() and startup_allowed(upd,saved['package']):
                package = Path(app.MAA_ROOT) / saved['package']
                if package.is_file():
                    upd['UpdatePackage'] = saved['package']
                    atomic_json(deferred, dict(saved, restored_for_startup=True))
            if upd.get('UpdatePackage') and not startup_allowed(upd):
                saved.update(package=upd['UpdatePackage'],target=upd.get('Name'))
                atomic_json(deferred,saved)
                upd['UpdatePackage']=''
                state['deferred']=True
            app._atomic_write_json(str(p), cfg)
        else:
            saved.setdefault('settings', {k: upd.get(k) for k in (
                'AutoInstallUpdatePackage', 'AutoDownloadUpdatePackage', 'CheckOnStartup', 'DoNotShowUpdate')})
            saved.update(game_day=game_day(), reason='finish_daily_before_maa_update')
            if upd.get('UpdatePackage'):
                saved.update(package=upd['UpdatePackage'], target=upd.get('Name'))
                upd['UpdatePackage'] = ''
            atomic_json(deferred, saved)
            upd['AutoInstallUpdatePackage'] = False
            # Do not download a new OTA into a process that will be reloaded
            # between Depot/Fight and the final daily queue.
            upd['AutoDownloadUpdatePackage'] = False
            upd['CheckOnStartup'] = False
            upd['DoNotShowUpdate'] = True
            app._atomic_write_json(str(p), cfg)
        return original_launch()

    def settle_initial():
        observe_install_identity(app)
        from maa_update_brief_v1 import publish
        app._RUN_SUMMARY['maa_update_policy'] = state
        if state['phase'] != 'initial_startup':
            publish(app)
            return
        import uiautomation as ua
        allowed=startup_allowed(read_message(Path(app.MAA_CONFIG)/'gui.new.json').get('Update') or {})
        def accept():
            result=update_dialog(ua,app,allowed)
            if isinstance(result,tuple):
                state['deferred']=True
                app.log('[MAA更新] 下载提示已选稍后，复核同一主窗口，不重启')
                return result
            if result and not allowed:
                state['deferred']=True
                return False
            if result:
                state['accepted_at_initial_startup']=True
                return True
            return False
        if getattr(app,'MAA_GUI_LOG',None):
            from maa_window_handle_v3 import choose,inventory
            p=Path(app.MAA_GUI_LOG)
            if cursor[0] is None:cursor[0]=p.stat().st_size if p.exists() else 0
            def sample():
                try:
                    with p.open('rb') as f:
                        size=f.seek(0,2);f.seek(max(cursor[0] if size>=cursor[0] else 0,size-262144))
                        tail=f.read().decode('utf8','replace')
                except OSError:tail=''
                row=choose(inventory(app.MAA_PATH)) or {}
                return row.get('pid'),row.get('hwnd'),tail
            if not settle_gui(sample,accept,original_wait):
                state['restart_verified']=False
                return False
            state['restart_verified']=True
            observe_install_identity(app)
        else:accept()
        publish(app)
        state['phase'] = 'daily_active'
        state['next_update_window'] = 'next_daily_startup'
        # Persist the daily phase even when the first GUI process stays alive.
        p, cfg = config()
        saved = read_message(deferred)
        saved.setdefault('settings', {k: cfg.get('Update', {}).get(k) for k in (
            'AutoInstallUpdatePackage', 'AutoDownloadUpdatePackage', 'CheckOnStartup', 'DoNotShowUpdate')})
        saved['game_day'] = game_day()
        atomic_json(deferred, saved)
        return True

    def refresh():
        if state['phase']!='initial_startup' or not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:return False
        if not app._maa_process_exists():launch()
        return settle_initial()

    def wait(seconds):
        result = original_wait(seconds)
        if state['phase'] == 'daily_active' and time.monotonic() - last_poll[0] >= 5:
            last_poll[0] = time.monotonic()
            import uiautomation as ua
            if update_dialog(ua, app, False):
                state['deferred'] = True
                app.log('[MAA更新] 日常进行中已选稍后；剩余流程继续，下次日常启动再更新')
        return result

    original_package=getattr(app,'_maa_update_package',None)
    def eligible_package(root=None):
        row=original_package(root) if original_package else None
        if not row:return row
        # Do not interfere with an actual broken installation's repair path.
        base=Path(root or app.MAA_ROOT)
        opts=read_message(base/'config/gui.new.json').get('Update') or {}
        if saved_at_entry.get('game_day')!=game_day():
            opts.update(saved_at_entry.get('settings') or {})
        if not startup_allowed(opts,row.get('path')) and app._maa_critical_files_healthy(str(base)):
            return None
        return row

    with patch.object(app, '_maa_update_package', eligible_package,create=True), \
         patch.object(app, '_launch_maa_for_background_control', launch), \
         patch.object(app, '_maa_refresh_before_activity', refresh, create=True), \
         patch.object(app, 'wait', wait), \
         patch.object(app, '_maa_initial_update_pending', lambda: state['phase']=='initial_startup', create=True), \
         patch.object(app, '_maa_daily_settle_initial_update', settle_initial, create=True):
        yield
