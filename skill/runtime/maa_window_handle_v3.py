"""A minimized MAA is still the same window. Discovery never changes placement."""
from contextlib import contextmanager
import time
import maa_window_handle_v2 as legacy


def inventory(executable):
    return legacy.inventory(executable)


def minimized(row):
    if (not row.get('hwnd') or not row.get('pid') or not row.get('enabled')
            or not row.get('visible') or row.get('owner') or not row['title'].startswith('MAA')
            or not row.get('class_name','').startswith('HwndWrapper[MAA;')):
        return False
    import ctypes
    from ctypes import wintypes as w
    class Placement(ctypes.Structure):
        _fields_=[('length',w.UINT),('flags',w.UINT),('showCmd',w.UINT),
                  ('min',w.POINT),('max',w.POINT),('normal',w.RECT)]
    user=ctypes.windll.user32
    hwnd=w.HWND(row['hwnd'])
    saved=Placement(length=ctypes.sizeof(Placement))
    if not user.IsIconic(hwnd) or not user.GetWindowPlacement(hwnd,ctypes.byref(saved)):
        return False
    pid=w.DWORD()
    user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
    rect=saved.normal
    return (pid.value==row['pid'] and rect.right-rect.left>=500 and rect.bottom-rect.top>=300
            and bool(user.IsWindowVisible(hwnd)) and bool(user.IsWindowEnabled(hwnd)))


def choose(rows):
    roots=[r for r in rows if r['visible'] and r['enabled'] and not r['owner']
           and r['title'].startswith('MAA') and
           ((r['width']>=500 and r['height']>=300) or minimized(r))]
    if not roots:return None
    if len({r['pid'] for r in roots})>1:raise RuntimeError('multiple portable MAA owners')
    if len(roots)!=1:return None
    return roots[0]


def find(ua,executable):
    row=choose(inventory(executable))
    if not row:return None
    ctrl=ua.ControlFromHandle(row['hwnd'])
    if not ctrl or (ctrl.ProcessId,ctrl.NativeWindowHandle)!=(row['pid'],row['hwnd']):
        raise RuntimeError('MAA window owner changed')
    return ctrl


def _same(app,anchor):
    row=choose(inventory(app.MAA_PATH))
    return row if row and (row['pid'],row['hwnd'])==anchor else None


def _show(hwnd,command):
    import ctypes
    from ctypes import wintypes as w
    return bool(ctypes.windll.user32.ShowWindowAsync(w.HWND(hwnd),command))


def _foreground():
    import ctypes
    from ctypes import wintypes as w
    fn=ctypes.WinDLL('user32').GetForegroundWindow
    fn.restype=w.HWND
    return fn()


@contextmanager
def temporary_layout(app,anchor,*,needed):
    """Only materialize a missing WPF layout before submission. No focus or mouse API."""
    if not needed or not anchor[1] or not getattr(app,'MAA_PATH',None):
        yield
        return
    row=_same(app,anchor)
    if not row or not minimized(row):
        yield
        return
    if callable(needed) and not needed():
        app.log('[MAA] 主窗最小化，直接使用后台控件')
        yield
        return
    if app._maa_task_queue_running() is not False:
        raise RuntimeError('queue changed before background layout')
    hwnd=anchor[1]
    if _foreground()==hwnd or not _show(hwnd,4):  # SW_SHOWNOACTIVATE
        raise RuntimeError('background MAA layout unavailable')
    try:
        for _ in range(12):
            time.sleep(.1)
            current=_same(app,anchor)
            if not current or _foreground()==hwnd:raise RuntimeError('MAA owner or focus changed')
            if current['width']>=500 and current['height']>=300 and not minimized(current):
                app.log('[MAA] 已在后台恢复同一最小化主窗的控件布局')
                yield
                return
        raise RuntimeError('MAA layout still minimized')
    finally:
        # Do not touch a replacement, an owned dialog or a window the user took over.
        try:
            current=_same(app,anchor)
            if current and not minimized(current) and _foreground()!=hwnd:
                if not _show(hwnd,7):app.log('[MAA] 未能恢复原最小化状态','WARN')  # SW_SHOWMINNOACTIVE
        except (OSError,RuntimeError):
            app.log('[MAA] 窗口身份有变化，不再调整窗口','WARN')
