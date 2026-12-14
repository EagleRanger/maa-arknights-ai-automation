"""Independent weekly operations. Return results; never advance or close a day."""
from ..core import Result
from ..runtime_session import blocked
from pathlib import Path
from terminal_affairs_v1 import verified_week


def weekly(session, inputs, context, previous, operation):
    app=session.app
    summary=getattr(app,'_RUN_SUMMARY',{})
    previous_row=summary.get('annihilation') if isinstance(summary,dict) else None
    raw=app._run_full_annihilation_step()
    if not session.queue_idle(): return Result('unknown', '剿灭队列未结束，未接管')
    result=summary.get('annihilation') if isinstance(summary,dict) else None
    if raw is True and isinstance(result,dict) and result is not previous_row and result.get('status')=='skipped_weekly_complete':
        week=app._annihilation_week_key()
        rec=(app._load_annihilation_progress().get('weeks') or {}).get(week)
        path=Path(app.ANNIHILATION_PROGRESS_FILE)
        if result.get('week')==week and verified_week(rec) and path.is_file():
            return Result('skipped','本周剿灭上限已核，不再进入终端',(str(path),),
                          dict(week=week,weekly_progress=(rec['jade_earned'],rec['jade_max']),skip_verified=True))
    progress = app._read_terminal_annihilation_weekly_progress()
    ok = (isinstance(progress,tuple) and len(progress)==2 and verified_week(
        dict(status='completed',jade_earned=progress[0],jade_max=progress[1])))
    return session.proof(ok, '剿灭周上限实读完成' if ok else '剿灭周上限尚未核验',
                      {'weekly_progress': progress}, tag='weekly')
