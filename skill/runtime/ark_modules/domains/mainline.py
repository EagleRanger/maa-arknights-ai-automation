"""Independent mainline operations. Return results; never advance or close a day."""
from copy import deepcopy
from ..core import Result
from ..runtime_session import blocked


def mainline(session, inputs, context, previous, operation):
    if not inputs.get('stage') or type(inputs.get('max_attempts'))!=int or not 1<=inputs['max_attempts']<=5:
        return blocked('只允许明确的新主线单关及原预算，不自动扫描旧章节')
    app=session.app
    if inputs.get('layer')!='normal':return blocked('当前点名入口不能指定难度，不用默认层替代')
    chapter=app._stage_chapter(inputs['stage'])
    if type(chapter)!=int or not 1<=chapter<10:
        return blocked('本入口未验证该章节的难度切换，不提交战斗')
    raw=app.mode_mainline(target_stage=inputs['stage'],target_max_attempts=inputs['max_attempts'],
                          strict_named_normal=True)
    row=deepcopy(app._RUN_SUMMARY.get('mainline') or {})
    if raw is not True or row.get('starting_target')!=inputs['stage'] or row.get('targeted') is not True or row.get('status')!='completed':
        return Result('partial','本次点名主线未交付完成回执，不计通关',data=dict(row,worker_return=raw))
    if app._maa_task_queue_running() is not False:return Result('unknown','主线队列仍在执行，只对账不重打',data=row)
    ok=app.verify_stage_cleared(chapter,inputs['stage'])==(True,True)
    frame=app.shot('receiver_mainline_target_result')
    ok=ok and bool(frame)
    row.update(target=inputs['stage'],layer=inputs['layer'],game_clear_verified=ok,
               evidence=str(frame) if frame else None,
               marker_verification=deepcopy(getattr(app,'_LAST_STAGE_MARKER_VERIFICATION',{})))
    return Result('succeeded' if ok else 'partial', '主线目标层已核验' if ok else '主线单关回执需补层次核验',
                  (str(row['evidence']),) if row.get('evidence') else (), dict(row, worker_return=raw))
