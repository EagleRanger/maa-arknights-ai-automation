"""Only recover independent operator items that have not submitted an effect."""
def operator_anchor(app, remaining):
    from operator_training_return_v1 import return_page
    from operator_home_labels_v1 import is_home
    from operator_roster_page_v1 import roster
    frames=[]
    if not all(callable(getattr(app,n,None)) for n in ('shot','ocr','tap','wait')):return dict(verified=False,page='unknown',evidence=[])
    for i in range(4):
        remaining()
        if not getattr(app,'_RUN_MUTEX_HANDLE',None) or app._maa_task_queue_running() is not False:break
        p=app.shot('operator_batch_return_'+str(i));frames.append(str(p))
        try:rows=app.ocr(p)
        except (ValueError,TypeError,KeyError,OSError,AttributeError):break
        if not isinstance(rows,(tuple,list)) or not rows:break
        if any(270<x<1690 and 200<y<1010 and any(w in str(t) for w in ('是否','确认','确定','取消','支付','放弃','消耗'))
               for t,x,y in rows):break
        if is_home(rows):return dict(verified=True,page='home',evidence=frames)
        page=return_page(rows)
        if page=='roster' or (roster({'items':rows}) and
                any(1460<x<1920 and y<100 and any(w in str(t) for w in ('悖论模拟','自定义排序','职业','收起')) for t,x,y in rows)):
            return dict(verified=True,page='roster',evidence=frames)
        if page not in ('profile','dossier','paradox_detail') or i==3:break
        remaining()
        app.tap(*getattr(app,'POS_BACK',(70,60)));app.wait(.8)
    return dict(verified=False,page='unknown',evidence=frames)
