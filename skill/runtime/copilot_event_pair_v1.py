"""One verified normal clear may supply the next challenge's *loaded* GUI job."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import re
from unittest.mock import patch


def window_id(window):
    pid = getattr(window, 'ProcessId', 0)
    hwnd = getattr(window, 'NativeWindowHandle', 0)
    return (pid, hwnd) if pid and hwnd else None


def digest(path):
    return sha256(Path(path).read_bytes()).digest()


class EventPair:
    def __init__(self):
        self.normal = self.current = self.loaded = None

    @contextmanager
    def bind(self, app):
        original = getattr(app, 'clear_event_stage', None)
        if not callable(original):
            yield
            return

        def clear(event, stage, mode='normal', *args, **kw):
            key = (event.get('name'), event.get('start'), stage.get('display'), stage.get('internal'))
            previous, self.normal = self.normal, None
            self.loaded = None
            self.current = (key, mode) if all(key) and not kw.get('force_replay') and event.get('kind')=='new' else None
            if self.current and mode=='challenge' and previous and previous[0]==key:
                self.loaded = previous[1]
            try:
                result = original(event, stage, mode, *args, **kw)
                if result is True and self.current and mode=='normal' and self.loaded:
                    self.normal = key, self.loaded
                return result
            finally:
                self.current = self.loaded = None

        with patch.object(app, 'clear_event_stage', clear):
            yield

    def remember(self, session, window, source):
        if not self.current or self.current[1]!='normal':
            return
        self.loaded = None
        if not session.state.get('core_start_verified') or not session.mark:
            return
        try:
            wid = window_id(window)
            if wid and session.identity['stage']==self.current[0][-1]:
                self.loaded = (wid, source, digest(source), session.path, session.file_digest,
                               session.mark, str(session.app.MAA_GUI_LOG))
        except (OSError, AttributeError, RuntimeError):
            pass

    def reuse(self, session, window, formation, source):
        if not self.current or self.current[1]!='challenge' or not self.loaded:
            return False
        (wid, old, fingerprint, actual, actual_digest, mark, log), self.loaded = self.loaded, None
        app = session.app
        try:
            if (source!=old or wid!=window_id(window) or str(app.MAA_GUI_LOG)!=log
                    or app._maa_task_queue_running() is not False
                    or formation.GetTogglePattern().ToggleState!=1
                    or digest(source)!=fingerprint or digest(actual)!=actual_digest
                    or str(session.edit.Value or '')!=str(actual)):
                return False
            from copilot_start_receipt_v1 import fresh_text, job_identity
            history = fresh_text(log, mark)
            if (history.count('Completed Task Chain: Copilot,')!=1
                    or len(re.findall(r'\[CopilotViewModel\][^\n]*共\s*\d+\s*名干员', history))!=1):
                return False
            session.path, session.identity = job_identity(actual)
            session.mark = mark
            if session.identity['stage']!=self.current[0][-1] or session.current()!='loaded':
                return False
            session.state.update(job=str(actual), identity=session.identity, import_attempt=0,
                                 import_status='reused_verified_normal', reused_normal_import=True)
            return True
        except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
            return False
