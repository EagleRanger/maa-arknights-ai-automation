"""One background queue submitter for linked project and standalone receiver."""
import json
import os
import time


def wait_for_window(app,ua,*,timeout=95):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        window=app._find_real_maa_window(ua)
        if window:return window
        app.wait(1)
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
    maa = app._find_real_maa_window(ua)

    # 如果没找到, 启动MAA.exe并等待窗口出现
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

    # 🔴 2026-07-07 修复: 切到TaskQueue标签 (之前是空循环, Link Start在TaskQueue页才找得到)
    # MAA可能在Copilot页(跑完作业后停在Copilot), 必须切回TaskQueue才能找到Link Start
    import uiautomation as _ua
    def _find_tab(root, depth=0):
        if depth > 5: return None
        for c in root.GetChildren():
            name = str(c.Name)
            if c.ControlType == _ua.ControlType.TabItemControl and ('TaskQueue' in name or '一键' in name or '长草' in name):
                return c
            r = _find_tab(c, depth+1)
            if r: return r
        return None
    _tab = None
    for tab_attempt in range(10):
        # 冷启动时窗口已出现但内容树可能仍为空；每轮重取窗口避免缓存节点失效。
        try:
            maa = app._find_real_maa_window(ua) or maa
            _tab = _find_tab(maa)
        except Exception:
            _tab = None
        if _tab:
            break
        if tab_attempt < 9:
            app.log(f"  TaskQueue页面尚未装载，刷新控件树 {tab_attempt + 1}/10", "WARN")
            app.wait(2)
    if _tab:
        app.log("→ 切换到TaskQueue标签")
        try:
            _tab.GetSelectionItemPattern().Select()
        except Exception:
            try:
                _tab.GetInvokePattern().Invoke()
            except Exception as e:
                app.log(f"❌ 无法在后台切换TaskQueue标签: {e}", "ERROR")
                return False
        app.wait(2)
    else:
        app.log("⚠️ 未找到TaskQueue标签, 尝试继续", "WARN")

    # 🔴 找Link Start按钮 (加重试3次, MAA UI加载需要时间, 2026-06-29修复)
    # 🔴 2026-06-29关键修复1: MAA窗口可能在副屏(left为负), 旧过滤r.left>100会漏掉!
    # 🔴 2026-06-29关键修复2: 有多个Link Start按钮(d=3主页/d=6其他页), 必须选最浅深度的!
    #   Link Start按钮真实名称="Link Start!"(带感叹号)
    # MAA启动阶段可能重启ADB server；启动前先确保当前端口真实在册。
    if not app._ensure_mumu_adb_connected():
        app.log("❌ MAA启动前MuMu ADB未连接", "ERROR")
        return False
    link_btn = None
    for find_attempt in range(15):
        if find_attempt:
            refreshed=app._find_real_maa_window(ua)
            if not refreshed or refreshed.ProcessId!=maa.ProcessId:
                app.log("MAA窗口归属变化，不提交队列","WARN")
                return False
            maa=refreshed
        link_btn = None
        best_depth = 99
        def find_link(root, d=0):
            nonlocal link_btn, best_depth
            if d > 12 or d >= best_depth: return
            for c in root.GetChildren():
                if c.ControlTypeName == "ButtonControl":
                    name = str(c.Name)
                    if "Link" in name and "Start" in name and c.IsEnabled:
                        try:
                            r = c.BoundingRectangle
                            if not (r.left == 0 and r.top == 0 and r.right == 0 and r.bottom == 0):
                                if d < best_depth:
                                    link_btn = c
                                    best_depth = d
                        except: pass
                find_link(c, d+1)
        find_link(maa)
        if link_btn:
            try:
                r = link_btn.BoundingRectangle
                app.log(f"  [Link Start] 找到按钮 d={best_depth} rect=({r.left},{r.top},{r.right},{r.bottom})")
            except: pass
            break
        if find_attempt < 14:
            app.log(f"  Link Start尚不可用(第{find_attempt+1}次), 刷新MAA UI...")
            app.wait(2)

    if link_btn:
        # 只允许后台Invoke；禁止Click/移动鼠标，避免干扰用户操作。
        try:
            # 必须在Invoke之前切日志边界。MAA可能在Invoke返回前就写入
            # TaskChainStart；若事后才记行号，等待器会漏掉启动事件并误报90秒未启动。

            try:
                with open(app.MAA_LOG, 'r', encoding='utf-8', errors='replace') as f:
                    app._LAST_MAA_RUN_START_LINE = sum(1 for _line in f)
            except Exception:
                app._LAST_MAA_RUN_START_LINE = 0
            app._LAST_MAA_RUN_LOG = ""
            if not link_btn.IsEnabled or app._maa_task_queue_running() is not False:
                app.log("队列状态或 Link Start 可用性变化，未提交","WARN")
                return False
            link_btn.GetInvokePattern().Invoke()
            app.log("  [Link Start] Invoke()成功")
        except Exception as e:
            app.log(f"❌ Link Start后台调用失败(未使用鼠标): {e}", "ERROR")
            return False
        app.log("✅ MAA日常任务链已启动")
        # TaskQueue 的 Link Start 也会把 MAA 配置窗带到前台。与 Copilot
        # 保持同一条显示契约：后台 Invoke 启动后把游戏画面还给用户观看，
        # 不使用鼠标点击，也不干预已经运行的 MAA 队列。
        app.wait(1)
        app._foreground_mumu_display()
        return True

    app.log("❌ Link Start按钮未找到(约30秒恢复后)", "ERROR")
    return False
