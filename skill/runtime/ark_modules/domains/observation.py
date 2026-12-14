"""Independent observation operations. Return results; never advance or close a day."""
from ..core import Result
from ..runtime_session import blocked


def observe(session, inputs, context, previous, operation):
    from ..vision import Vision, RuntimeVisionPort, classify_existing
    port = RuntimeVisionPort(session.app, lambda: session.owns_control(context.owner))
    frame, paths = Vision(port, classify_existing).read('module_observe')
    if frame.kind in ('transition','unknown'):
        return Result('partial','页面仍在过渡或未识别，未确认目的页，请核最后一帧',paths,
                      {'page':frame.kind,'before_action':True,'next':'recover_current_page','evidence':frame.path})
    return Result('succeeded','只读当前页',paths,{'page':frame.kind})
