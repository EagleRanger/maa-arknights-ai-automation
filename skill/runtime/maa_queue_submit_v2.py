"""One background queue submitter for linked project and standalone receiver."""
import json
import os
import time


def wait_for_window(app,ua,*,timeout=95):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        window=_window(app,ua)
        if window:return window
        app.wait(1)
    return None


def _queue_name(name):
    return str(name or '').strip().rsplit('.',1)[-1] in (
        'TaskQueueViewModel','TaskQueue','一键长草','一键任务','长草')


def _queue_tab(root,depth=0):
    """Prefer the outer queue tab; a settings sub-tab containing 一键 is not a queue."""
    if depth>5:return None,None
    children=root.GetChildren()
    tabs=[c for c in children if c.ControlTypeName=='TabItemControl' and _queue_name(c.Name)]
    if len(tabs)>1:raise ValueError('ambiguous TaskQueue tab')
    if tabs:return root,tabs[0]
    for c in children:
        if c.ControlTypeName=='TabItemControl':continue
        parent,tab=_queue_tab(c,depth+1)
        if tab is not None:return parent,tab
    return None,None


def _selected(parent,tab):
    try:
        selected=parent.GetSelectionPattern().GetSelection()
        if len(selected)==1:return _queue_name(selected[0].Name)
        if selected:return False
    except Exception:
        pass
    try:return bool(tab.GetSelectionItemPattern().IsSelected)
    except Exception:return None


def _select_tab(tab):
    try:
        selector=tab.GetSelectionItemPattern()
    except Exception:
        selector=None
    if selector is not None:selector.Select()
    else:tab.GetInvokePattern().Invoke()


def _window(app,ua):
    root=app._find_real_maa_window(ua)
    if root is None:
        from maa_window_handle_v3 import find
        root=find(ua,app.MAA_PATH)
    return root


def _same_window(app,ua,anchor):
    window=_window(app,ua)
    if not window or window.ProcessId!=anchor[0]:return None
    if anchor[1] and getattr(window,'NativeWindowHandle',None)!=anchor[1]:return None
    return window


def _visible_link(root):
    # The default queue action is the shallowest. Ignore disabled/hidden duplicates.
    nodes=[root]
    for _ in range(13):
        level=[child for node in nodes for child in node.GetChildren()]
        found=[]
        for c in level:
            if c.ControlTypeName!='ButtonControl' or 'Link' not in str(c.Name) or 'Start' not in str(c.Name):
                continue
            if not c.IsEnabled or getattr(c,'IsOffscreen',False):continue
            r=c.BoundingRectangle
            if r.right>r.left and r.bottom>r.top:found.append(c)
        if found:return found[0] if len(found)==1 else None
        if not level:break
        nodes=level


def _ready_link(app,ua,anchor):
    switches=0
    verified=False
    for attempt in range(15):
        if attempt:app.wait(.6 if attempt<4 else 2)
        try:
            root=_same_window(app,ua,anchor)
            if not root:
                app.log('MAA窗口已变化或已有任务，未提交','WARN')
                return None
            parent,tab=_queue_tab(root)
            active=_selected(parent,tab) if tab is not None else None
            if tab is not None and active is not True and (active is False or not switches):
                if switches>=2:
                    if attempt>=5:
                        app.log('TaskQueue切换未生效，保留原窗口','WARN')
                        return None
                    continue
                if app._maa_task_queue_running() is not False:return None
                switches+=1
                app.log(f'[MAA] 后台切回 TaskQueue ({switches}/2)，等选中结果')
                _select_tab(tab)
                continue
            verified=verified or active is True
            if active is None and (verified or (tab is None and attempt<9)):continue
            if _visible_link(root) is None:continue
            # A startup redirect can replace the view after the first match.
            # Discard that control and re-read this window, not the entire desktop.
            live=_same_window(app,ua,anchor)
            if live is None:return None
            parent,tab=_queue_tab(live)
            current=_selected(parent,tab) if tab is not None else None
            if current is False or (verified and current is not True):continue
            button=_visible_link(live)
            if button is not None:return button
        except Exception as exc:
            app.log('MAA窗口仍在加载，重新读取控件：'+type(exc).__name__,'WARN')
    return None


def submit(app, enabled_tasks=None):
    """执行MAA任务链；默认运行日常，也可显式指定任务类型。"""
    import uiautomation as ua

    # 保留显式清单，既便于审阅，也满足BR53对日常任务完整性的启动前检查。
    enable_set = {"StartUp", "Infrast", "Recruit", "Mall", "Award"}
    if enabled_tasks is None:
        enabled_tasks = enable_set
    else:
        enabled_tasks = set(enabled_tasks)

    # 必须在MAA进程启动前把任务清单写入配置。MAA启动后只读内存配置；
    # 此时再改gui.new.json虽然文件正确，当前窗口仍会显示“未选择任务”。
    # 若发现已有空闲窗口且配置发生变化，先关闭它让下一次启动真实重载。
    try:
        config_path = os.path.join(app.MAA_CONFIG, "gui.new.json")
        with open(config_path, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        before = [(t.get("TaskType"), t.get("IsEnable")) for t in app._task_queue(cfg)]
        app._set_enabled_tasks(cfg, enabled_tasks)
        after = [(t.get("TaskType"), t.get("IsEnable")) for t in app._task_queue(cfg)]
        changed = before != after
        if changed:
            app._atomic_write_json(config_path, cfg)
            if app._maa_process_exists() is True:
                app.reload_maa_after_config_switch(
                    f"TaskQueue切换为{','.join(sorted(enabled_tasks))}"
                )
            app.log(f"✅ MAA TaskQueue已落盘并等待重载: {','.join(sorted(enabled_tasks))}")
        else:
            app.log("✅ MAA TaskQueue配置正常")
    except Exception as e:
        app.log(f"❌ 配置MAA TaskQueue失败: {e}", "ERROR")
        return False

    # 只接受真实 MAA.exe 拥有的窗口。Codex/WorkBuddy任务标题也可能包含
    # “MAA”，仅按标题匹配会把其他应用的按钮当成 Link Start。
    maa = _window(app,ua)

    # 如果没找到, 启动MAA.exe并等待窗口出现
    if not maa and app._maa_process_exists():
        maa=wait_for_window(app,ua)
        if not maa:return False
    if not maa:
        app.log("→ MAA未运行, 启动MAA.exe...")
        try:
            app._launch_maa_for_background_control()
        except Exception as e:
            app.log(f"❌ MAA启动失败: {e}", "ERROR")
            return False
        maa = wait_for_window(app,ua)
        if not maa:
            app.log("❌ MAA窗口未就绪，尚未尝试启动队列", "ERROR")
            return False
        app.log("✅ MAA窗口已出现")

    maa = app._finalize_maa_update_before_control(ua, maa)
    if not maa:
        return False

    # 日常控制同样不得置顶或抢用户鼠标键盘。
    app.wait(0.5)

    anchor=(maa.ProcessId,getattr(maa,'NativeWindowHandle',None))
    if not app._ensure_mumu_adb_connected():
        app.log("❌ MAA启动前MuMu ADB未连接", "ERROR")
        return False
    from maa_window_handle_v3 import temporary_layout
    if app._maa_task_queue_running() is not False:return False
    def missing_layout():
        try:return _visible_link(maa) is None
        except (OSError,RuntimeError,AttributeError):return True
    with temporary_layout(app,anchor,needed=missing_layout):
        return _invoke_queue(app,ua,anchor)


def _invoke_queue(app,ua,anchor):
    link_btn=_ready_link(app,ua,anchor)
    if not link_btn:
        app.log('未核实 TaskQueue 的 Link Start，未提交','WARN')
        return False

    # Mark the log boundary before invoking. An exception after Invoke is not
    # proof of non-submission: let the owning worker reconcile its fresh log.
    try:
        with open(app.MAA_LOG,encoding='utf-8',errors='replace') as f:
            app._LAST_MAA_RUN_START_LINE=sum(1 for _ in f)
    except OSError:
        app._LAST_MAA_RUN_START_LINE=0
    app._LAST_MAA_RUN_LOG=''
    if (app._maa_task_queue_running() is not False or not link_btn.IsEnabled
            or getattr(link_btn,'IsOffscreen',False) or getattr(link_btn,'ProcessId',anchor[0])!=anchor[0]):return False
    link_btn.GetInvokePattern().Invoke()
    app.log('  [Link Start] Invoke()成功')
    app.log("✅ MAA日常任务链已启动")
    app.wait(1)
    app._foreground_mumu_display()
    return True
