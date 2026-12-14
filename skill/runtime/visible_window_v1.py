"""Check the actual on-screen window owned by this launch. Never activate it."""
import ctypes
from ctypes import wintypes as W
import time
import psutil


def visible_window(pid, title):
    try:
        root=psutil.Process(pid)
        pids={pid, *(p.pid for p in root.children(recursive=True))}
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None
    u=ctypes.windll.user32
    enum=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    u.GetWindowThreadProcessId.argtypes=(W.HWND,ctypes.POINTER(W.DWORD))
    u.MonitorFromRect.argtypes=(ctypes.POINTER(W.RECT),W.DWORD)
    u.MonitorFromRect.restype=W.HANDLE
    u.IsWindowVisible.argtypes=u.IsIconic.argtypes=(W.HWND,)
    u.GetWindowTextW.argtypes=(W.HWND,W.LPWSTR,ctypes.c_int)
    u.GetWindowRect.argtypes=(W.HWND,ctypes.POINTER(W.RECT))
    found=[]
    @enum
    def visit(hwnd,_):
        owner=W.DWORD()
        u.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value not in pids or not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
            return True
        buf=ctypes.create_unicode_buffer(512)
        u.GetWindowTextW(hwnd,buf,len(buf))
        if buf.value!=title:return True
        rect=W.RECT()
        if not u.GetWindowRect(hwnd,ctypes.byref(rect)) or rect.right-rect.left<100 or rect.bottom-rect.top<60:
            return True
        if not u.MonitorFromRect(ctypes.byref(rect),0):return True
        found.append(dict(hwnd=int(hwnd),pid=owner.value,title=buf.value,
                          rect=[rect.left,rect.top,rect.right,rect.bottom]))
        return False
    u.EnumWindows(visit,0)
    return found[0] if found else None


def wait_visible(process,title,timeout=8):
    deadline=time.monotonic()+timeout
    while process.poll() is None:
        hit=visible_window(process.pid,title)
        if hit:return hit
        if time.monotonic()>=deadline:break
        time.sleep(.2)
    return None
