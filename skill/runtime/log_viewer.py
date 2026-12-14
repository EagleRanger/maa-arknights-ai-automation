"""日志悬浮窗 - 实时显示脚本运行状态"""
import json
import time
from ark_window_style import launch, display_line
import ctypes
import os

try:
    from phantom_log_localization import localize_phantom_log_line
except ImportError:
    localize_phantom_log_line = None

ctypes.windll.shcore.SetProcessDpiAwareness(1)

BASE = os.environ.get("ARKNIGHTS_AUTO_BASE", os.path.dirname(os.path.abspath(__file__)))
LOG_FILE = os.environ.get("ARKNIGHTS_LOG_FILE", os.path.join(BASE, "outputs", "auto_run.log"))
_STATUS_FILE_OVERRIDE = os.environ.get("ARKNIGHTS_STATUS_FILE")
_STATUS_TEXT_OVERRIDE = os.environ.get("ARKNIGHTS_STATUS_TEXT")
# A long-term supervisor supplies its own status text.  In that mode the daily
# status.txt belongs to a different workflow and must not overwrite the viewer
# header with stale mainline text such as H12-4.
STATUS_FILE = _STATUS_FILE_OVERRIDE or (
    None if _STATUS_TEXT_OVERRIDE else os.path.join(BASE, "outputs", "status.txt")
)
WINDOW_TITLE = os.environ.get("ARKNIGHTS_LOG_TITLE", "明日方舟自动化运行日志")
LOCALIZE_PHANTOM = "傀影肉鸽" in WINDOW_TITLE and localize_phantom_log_line is not None
DEFAULT_STATUS = os.environ.get("ARKNIGHTS_STATUS_TEXT", "启动中...")
MAX_TEXT_LINES = max(500, int(os.environ.get("ARKNIGHTS_LOG_VIEWER_MAX_LINES", "3000")))
STOP_FILE = os.path.join(BASE, "outputs", "log_viewer.stop")
PID_FILE = os.path.join(BASE, "outputs", "log_viewer.pid")


def acquire_viewer_mutex():
    """日志窗单实例，避免每次运行重复弹窗。"""
    kernel32 = ctypes.windll.kernel32
    import hashlib
    scope=hashlib.sha256(os.path.normcase(os.path.realpath(BASE)).encode('utf-8')).hexdigest()[:16]
    handle = kernel32.CreateMutexW(None, False, "Local\\ArknightsAutoLogViewer-"+scope)
    if not handle or kernel32.GetLastError() == 183:
        if handle:
            kernel32.CloseHandle(handle)
        return None
    return handle

def LogViewer():
    """Only the viewer tails files; no game calls, AI requests or desktop input."""
    env=dict(os.environ,ARKNIGHTS_LOG_FILE=os.path.abspath(LOG_FILE),ARKNIGHTS_LOG_TITLE=WINDOW_TITLE)
    child=launch('log',pipe=True,env=env)
    offset=0
    last_status=None
    try:
        while child.poll() is None and not os.path.exists(STOP_FILE):
            status=DEFAULT_STATUS
            lines=[]
            try:
                if STATUS_FILE and os.path.exists(STATUS_FILE):
                    with open(STATUS_FILE,encoding='utf-8-sig') as stream:status=stream.read().strip() or DEFAULT_STATUS
                if os.path.exists(LOG_FILE):
                    with open(LOG_FILE,encoding='utf-8-sig',errors='replace') as stream:
                        if os.fstat(stream.fileno()).st_size<offset:offset=0
                        stream.seek(offset)
                        for line in stream:
                            line=line.rstrip('\r\n')
                            if LOCALIZE_PHANTOM:line=localize_phantom_log_line(line)
                            lines.append(display_line(line))
                        offset=stream.tell()
            except OSError:pass
            if lines or last_status!=status:
                child.stdin.write(json.dumps(dict(status=status,lines=lines[-MAX_TEXT_LINES:]),ensure_ascii=False)+'\n')
                child.stdin.flush()
                last_status=status
            time.sleep(.8)
    except (BrokenPipeError,OSError):
        if child.poll() is None and not os.path.exists(STOP_FILE):raise
    finally:
        try:child.stdin.close()
        except OSError:pass
        import subprocess
        try:child.wait(timeout=3)
        except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=3)

if __name__ == "__main__":
    _mutex = acquire_viewer_mutex()
    if _mutex:
        os.makedirs(os.path.dirname(PID_FILE), exist_ok=True)
        import psutil
        try:
            if os.path.getmtime(STOP_FILE) < psutil.Process().create_time():
                os.unlink(STOP_FILE)
        except FileNotFoundError:
            pass
        with open(PID_FILE, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
        try:
            LogViewer()
        finally:
            try:
                if os.path.exists(STOP_FILE):
                    os.remove(STOP_FILE)
                if os.path.exists(PID_FILE):
                    os.remove(PID_FILE)
            except OSError:
                pass
