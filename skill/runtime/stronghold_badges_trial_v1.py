"""The retired core-only badge trial is deliberately not a callable game task."""
GUI_NOTE = ("请打开 MAA.exe → 小工具 → 牛杂 → 常驻活动 → 卫戍协议 → 刷角标（完整通关）。"
            "接收端的桌面自动操作尚未完成整局实测；不会改用 MaaCore.dll。")


def params(inputs, limit=5):
    # Historical previews may still need to display a saved trial request.
    if set(inputs) - {"target", "runs", "attempts"}:
        raise ValueError("不支持的刷角标参数")
    t, r, a = (inputs.get(k, v) for k, v in (("target", 3), ("runs", 1), ("attempts", 1)))
    if any(type(n) is not int for n in (t, r, a)) or t not in (3, 6) or not 1 <= r <= a <= limit:
        raise ValueError("无效的旧试验参数")
    return dict(mode="badge", theme="Regulation", target=t, runs=r, attempts=a)


def run(session, inputs, context, previous, operation):
    from ark_modules.core import Result
    return Result("blocked", GUI_NOTE, data={"backend": "maa_gui", "submitted": False, "game_actions": 0})
