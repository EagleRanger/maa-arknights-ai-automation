"""Normal application shutdown. No shell icon manipulation or process termination."""
from contextlib import ExitStack, contextmanager
from pathlib import Path
import json
import time
from unittest.mock import patch

from daily_runtime_target_v1 import inventory
from maa_config_transaction_v2 import restore
from maa_window_handle_v2 import inventory as windows


def processes(exe):
    import psutil
    path = Path(exe).resolve()
    found = []
    for proc in psutil.process_iter(['name']):
        if (proc.info['name'] or '').casefold() != path.name.casefold():
            continue
        try:
            if Path(proc.exe()).resolve() == path:
                found.append(proc)
        except psutil.NoSuchProcess:
            pass
    return found


def request_close(exe, process):
    import win32gui
    import win32process
    rows = [row for row in windows(exe) if row['pid'] == process.pid
            and row['title'].startswith('MAA') and row['enabled'] and not row['owner']
            and row['class_name'].startswith('HwndWrapper[')]
    if len(rows) != 1:
        raise RuntimeError('未找到唯一可关闭的 MAA 主窗口；保留进程')
    hwnd = rows[0]['hwnd']
    if not process.is_running() or win32process.GetWindowThreadProcessId(hwnd)[1] != process.pid:
        raise RuntimeError('MAA 窗口归属已改变')
    win32gui.PostMessage(hwnd, 0x0010, 0, 0)  # WM_CLOSE, no foreground activation


def close_maa(app):
    import psutil
    owned = processes(app.MAA_PATH)
    if not owned:
        return
    if len(owned) != 1 or app._maa_task_queue_running() is not False:
        raise RuntimeError('MAA 实例或空闲状态未确认，保留现场')
    proc = owned[0]
    # Slow WPF shutdown can outlive the main HWND. Only fresh close events
    # for this request permit a longer wait on this exact process.
    cursor=None
    try:
        gui=Path(app.MAA_GUI_LOG)
        st=gui.stat()
        cursor=(st.st_ino,st.st_size)
    except (OSError,TypeError,AttributeError):
        pass
    try:
        request_close(app.MAA_PATH, proc)
        try:
            proc.wait(timeout=20)
        except psutil.TimeoutExpired:
            if not cursor:raise
            with gui.open('rb') as f:
                if gui.stat().st_ino!=cursor[0] or f.seek(0,2)<cursor[1]:raise
                f.seek(cursor[1])
                fresh=f.read(262144)
            if not (b'Shutdown called by' in fresh or b'MaaAssistantArknights GUI exited' in fresh):raise
            present=processes(app.MAA_PATH)
            if present:
                if present!=[proc] or app._maa_task_queue_running() is not False:raise
                # On the observed slow machine the process outlived "GUI exited"
                # by over 100 s. No more messages, kills or retries.
                proc.wait(timeout=160)
    except psutil.NoSuchProcess:
        pass
    except psutil.TimeoutExpired as exc:
        raise RuntimeError('MAA 已收到正常关闭请求，但未退出；保留现场') from exc
    if processes(app.MAA_PATH):
        raise RuntimeError('MAA 仍在运行，不能继续重载或宣称退出')


def stop_vm(app, *, read=inventory, clock=time.monotonic, sleep=time.sleep):
    def state():
        row = read(app.MUMU_CLI)
        flags = [row.get(k) for k in ('is_android_started', 'is_process_started')]
        if not all(isinstance(flag, bool) for flag in flags):
            raise RuntimeError('无法确认 MuMu 实例运行状态')
        return str(row['index']), any(flags)
    index, active = state()
    if not active:
        return
    result = app._run_mumu('control', '-v', index, 'shutdown', timeout=20)
    # A guest stuck before Android starts can spend a minute in Stopping.
    # Give only that cold-start failure a longer readback, never a second shutdown.
    startup = getattr(app, '_RUN_SUMMARY', {}).get('environment_startup') or {}
    slow_exit = (result.returncode == 0 and startup.get('status') == 'failed'
                 and startup.get('reason') == 'mumu_android_not_started')
    until = clock() + (75 if slow_exit else 35)
    while True:
        current, active = state()
        if current != index:
            raise RuntimeError('MuMu 实例索引变更，停止关机操作')
        if not active:
            return
        if clock() >= until:
            raise RuntimeError(f'MuMu 实例 {index} 正常关机未完成 (rc={result.returncode})；未强杀')
        sleep(1)


def _manager_sized(row):
    if row['width'] >= 300 and row['height'] >= 220:
        return True
    # Minimized Qt windows report a tiny icon rectangle. Read the restored
    # bounds without showing the window; never promote a small helper by size alone.
    hwnd = row.get('hwnd')
    if not hwnd:
        return False
    try:
        import pywintypes
        import win32gui
        import win32process
    except ImportError:
        return False
    try:
        if not win32gui.IsIconic(hwnd):
            return False
        left, top, right, bottom = win32gui.GetWindowPlacement(hwnd)[-1]
        return (right - left >= 300 and bottom - top >= 220
                and win32process.GetWindowThreadProcessId(hwnd)[1] == row['pid'])
    except (pywintypes.error, OSError, RuntimeError, ValueError, TypeError, IndexError):
        return False  # destroyed or unreadable window: no new ownership


def manager_identity(app):
    exe = Path(app.MUMU_CLI).with_name('MuMuNxMain.exe').resolve()
    owners = processes(exe)
    if not owners:
        return None
    # The frontend executable can also remain as titleless helpers (and
    # startup-error dialogs). Count actual main-window owners, not file names.
    ids = set()
    for row in windows(exe):
        title = row['title'].strip().casefold()
        if (row['visible'] and row['enabled'] and not row['owner']
                and title.startswith('mumu') and not any(
                    label in title for label in ('startup error','启动错误','启动失败'))
                and _manager_sized(row)):
            ids.add(row['pid'])
    main = [proc for proc in owners if proc.pid in ids]
    return dict(exe=str(exe),pid=main[0].pid,born=main[0].create_time()) if len(main)==1 else None


def manager_present(identity):
    return any(proc.pid==identity['pid'] and proc.create_time()==identity['born']
               for proc in processes(identity['exe']))


def manager_record(app):
    # A continuation may have a new Python host. Keep the process identity,
    # not merely a name or "we saw a manager" flag, across that handoff.
    return Path(app.BASE) / 'runtime_state' / 'mumu_manager_owner.json'


def close_manager(app, *, clock=time.monotonic, sleep=time.sleep):
    record = manager_record(app)
    def identified():
        visible = manager_identity(app)
        if visible or not record.is_file():
            return visible
        # The last VM going offline can hide the manager. Never infer ownership
        # from a process name: require our original executable, PID and birth time.
        exe = Path(app.MUMU_CLI).with_name('MuMuNxMain.exe').resolve()
        saved = json.loads(record.read_text('utf-8-sig'))
        if saved.get('exe') != str(exe) or not manager_present(saved):
            return None
        if any(row['visible'] and not row['owner'] and _manager_sized(row)
               for row in windows(exe)):
            return None
        # Only helpers descended from our recorded main may coexist.
        for proc in processes(exe):
            if proc.pid != saved['pid'] and not any(
                    p.pid == saved['pid'] and p.create_time() == saved['born'] for p in proc.parents()):
                return None
        return saved
    current = identified()
    if not current:
        exe = Path(app.MUMU_CLI).with_name('MuMuNxMain.exe')
        return 'manager_unverified_preserved' if processes(exe) else 'not_running'
    if not record.exists():
        return 'not_owned'
    if json.loads(record.read_text('utf-8-sig')) != current:
        return 'not_owned'
    query = app._run_mumu('info', '-v', 'all', timeout=10)
    if query.returncode:
        raise RuntimeError('无法核实其他实例，未关闭 MuMu 主程序')
    payload = json.loads(query.stdout)
    rows = list(payload.values()) if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or not rows or any(not isinstance(r, dict)
            or r.get('error_code') != 0 or not all(type(r.get(k)) is bool
            for k in ('is_android_started','is_process_started')) for r in rows):
        raise RuntimeError('MuMu 实例清单不完整，未关闭主程序')
    if any(r['is_android_started'] or r['is_process_started'] for r in rows):
        return 'shared_in_use'
    if identified() != current:
        raise RuntimeError('MuMu 主程序身份已变化，未关闭新进程')
    result = app._run_mumu('main', 'close', timeout=20)
    until = clock() + 20
    while manager_present(current):
        if clock() >= until:
            raise RuntimeError(f'MuMu 主程序正常退出未完成 (rc={result.returncode})，未强杀')
        sleep(.5)
    record.unlink(missing_ok=True)
    return 'exited'


@contextmanager
def boundary(app):
    # The GUI may persist its old settings on a clean exit. Reconcile only
    # fields written by this controller while that GUI instance was alive.
    pending = []
    original_write = getattr(app, '_atomic_write_json', None)
    original_cli = getattr(app, '_run_mumu', None)
    cold_launch = None
    waiting_manager=None
    def observe_manager(status):
        state=getattr(app,'_RUN_SUMMARY',None)
        if isinstance(state,dict):
            state.setdefault('manager_lifecycle',[]).append(status)

    def remember(identity):
        record=manager_record(app)
        record.parent.mkdir(parents=True,exist_ok=True)
        original_write(str(record),identity)

    def try_late_manager():
        nonlocal waiting_manager
        if not waiting_manager:return
        live=manager_identity(app)
        if live==waiting_manager:
            remember(live)
            observe_manager('owned_root_observed_late')
            waiting_manager=None
        elif live or not manager_present(waiting_manager):
            observe_manager('candidate_changed')
            waiting_manager=None

    def pending_identity(exe,start):
        # A process alone is never a close ticket. Remember just the exact
        # CLI-created candidate and require its normal root to appear later.
        import psutil
        candidates=processes(exe)
        if len(candidates)==1:
            proc=candidates[0]
            try:
                born=proc.create_time()
                if born>=start-.05 and '--from-oem' in proc.cmdline()[1:]:
                    return dict(exe=str(exe),pid=proc.pid,born=born)
            except (psutil.Error,OSError,AttributeError):pass
        return None

    def cli(*args, **kwargs):
        nonlocal cold_launch,waiting_manager
        launching = args[:1] == ('control',) and 'launch' in args
        if not launching:try_late_manager()
        new_manager = launching and manager_identity(app) is None
        if new_manager:
            waiting_manager=None
            cold_launch = time.time()
        result = original_cli(*args, **kwargs)
        recovery = getattr(app, '_RUN_SUMMARY', {}).get('mumu_mainnx_recovery', {})
        if launching and cold_launch is not None and result.returncode == 0 and (
                new_manager or recovery.get('helper_started') is True):
            identity = manager_identity(app)
            # The CLI can acknowledge a cold launch before the GUI process
            # is visible. Only wait at this launch boundary, never at module changes.
            until = time.monotonic() + 3
            while identity is None and time.monotonic() < until:
                time.sleep(.2)
                identity = manager_identity(app)
            if identity and identity['born'] >= cold_launch - .05:
                remember(identity)
                observe_manager('owned_on_launch')
            elif not identity:
                exe=Path(app.MUMU_CLI).with_name('MuMuNxMain.exe').resolve()
                waiting_manager=pending_identity(exe,cold_launch)
                observe_manager('awaiting_root' if waiting_manager else 'launch_unverified')
            cold_launch = None
        return result
    def write(path, data):
        gui = Path(app.MAA_CONFIG) / 'gui.new.json'
        if Path(path).resolve() != gui.resolve() or not processes(app.MAA_PATH):
            return original_write(path, data)
        before = json.loads(gui.read_text('utf-8-sig'))
        result = original_write(path, data)
        if before != data:
            pending.append((before, json.loads(json.dumps(data))))
        return result

    def close():
        close_maa(app)
        if pending:
            gui = Path(app.MAA_CONFIG) / 'gui.new.json'
            disk = merged = json.loads(gui.read_text('utf-8-sig'))
            for before, wanted in pending:
                merged = restore(wanted, before, merged)
            if merged != disk:
                original_write(str(gui), merged)
            pending.clear()

    def reload(reason):
        close()
        return True

    # The frozen bootstrap still calls taskkill inline and catches Exception.
    # Adapt only its exact legacy command, on the runtime's module reference.
    # Other modules and subprocess.run itself are never patched.
    original_subprocess = getattr(app, 'subprocess', None)
    class BootstrapCommands:
        def __getattr__(self, name):
            return getattr(original_subprocess, name)

        def run(self, args, *a, **kw):
            if isinstance(args, (list, tuple)) and [str(x).lower() for x in args] == [
                    'taskkill', '/f', '/im', 'maa.exe']:
                from daily_environment_gate_v22 import EnvironmentStartupAbort
                try:
                    close()
                except Exception as exc:
                    raise EnvironmentStartupAbort('maa_normal_exit_unverified', str(exc)) from exc
                return original_subprocess.CompletedProcess(args, 0, b'', b'')
            return original_subprocess.run(args, *a, **kw)

    def before_update():
        updater = Path(app.MAA_PATH).with_name('MAA.Updater.exe')
        if processes(updater):
            raise RuntimeError('MAA 更新器尚未退出，不覆盖安装文件')
        close()
        if processes(updater):
            raise RuntimeError('MAA 退出后启动了更新器，等待更新完成')

    def cleanup(check_badges=True):
        app._close_maacore_screenshot_bridge()
        if check_badges:
            try:
                app.check_and_clear_badges(claim_tasks=False)
            except Exception as exc:
                app.log(f'退出前角标检查失败：{exc}', 'WARN')
        close()
        try:
            try_late_manager()
            stop_vm(app)
            try_late_manager()
            manager = close_manager(app)
            observe_manager(manager)
        finally:
            app.stop_log_viewer()
        app.log(f'MAA 已退出，绑定的 MuMu 实例已关机；MuMu 主程序：{manager}；共享服务保留')

    def process_names():
        # Process creation itself may block before tasklist's timeout can start.
        # Use the existing in-process enumeration, not a fresh shell for every probe.
        from daily_environment_gate_v22 import _fallback_process_probe
        return '\n'.join(sorted(_fallback_process_probe().names))

    with ExitStack() as stack:
        if hasattr(app, '_tasklist_snapshot'):
            stack.enter_context(patch.object(app, '_tasklist_snapshot', process_names))
        if original_cli is not None:
            stack.enter_context(patch.object(app, '_run_mumu', cli))
        if original_subprocess is not None:
            stack.enter_context(patch.object(app, 'subprocess', BootstrapCommands()))
        for name, fn in [('_atomic_write_json', write), ('cleanup_after_task', cleanup),
                         ('reload_maa_after_config_switch', reload), ('_stop_idle_maa_for_update', before_update)]:
            if hasattr(app, name):
                stack.enter_context(patch.object(app, name, fn))
        yield
