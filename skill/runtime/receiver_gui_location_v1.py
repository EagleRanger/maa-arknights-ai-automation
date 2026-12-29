"""Locate a supported official MAA GUI tool without starting a task.

This is deliberately narrower than the event toolbox submitter.  It may select
the visible toolbox/mini-game pages of an *already running and idle* MAA, but
it never invokes ``Link Start!``, changes a gameplay option, starts MAA, or
touches the game/device.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


TOOLBOX = (
    ("MaaWpfGui.ViewModels.UI.ToolboxViewModel", "小工具"),
    ("牛杂",),
)
SPA = ("卫戍协议：盟约", "卫戍协议")
GUIDANCE = "MAA.exe → 小工具 → 牛杂 → 小游戏名称 → 卫戍协议：盟约"
SUPPORTED = frozenset(("stronghold", "stronghold-badges"))


@dataclass(frozen=True)
class _Hit:
    node: Any
    label: str


def _runtime():
    import arknights_daily_runtime_v12 as app
    from tools import maa_gui_control_v1 as gui
    import uiautomation as ua
    return app, gui, ua


def _name(node: Any) -> str:
    return str(getattr(node, "Name", "") or "").strip()


def _visible(app: Any, node: Any) -> bool:
    try:
        return bool(app._uia_control_visible(node))
    except Exception:
        return False


def _selection_item(node: Any) -> Any | None:
    """Return the closest selectable owner for a visible UIA label."""
    current = node
    for _ in range(8):
        try:
            pattern = current.GetSelectionItemPattern()
            if pattern is not None:
                return current
        except Exception:
            pass
        try:
            current = current.GetParentControl()
        except Exception:
            return None
        if current is None:
            return None
    return None


def _is_selected(node: Any) -> bool:
    try:
        return bool(node.GetSelectionItemPattern().IsSelected)
    except Exception:
        return False


def _raw_named(app: Any, window: Any, labels: Iterable[str]) -> tuple[list[_Hit], bool]:
    wanted = set(labels)
    visible: list[_Hit] = []
    hidden = False
    for node in app._uia_descendants(window, max_depth=10):
        label = _name(node)
        if label not in wanted:
            continue
        if _visible(app, node):
            visible.append(_Hit(node, label))
        else:
            hidden = True
    return visible, hidden


def _uia_identity(node: Any) -> tuple[Any, ...] | None:
    """Use UIA's stable runtime identity; unknown wrappers stay ambiguous."""
    for value in (getattr(node, "RuntimeId", None),):
        if value:
            try:
                return ("runtime", *tuple(value))
            except TypeError:
                return ("runtime", str(value))
    try:
        value = node.GetRuntimeId()
        if value:
            return ("runtime", *tuple(value))
    except Exception:
        pass
    return None


def _one_selectable(app: Any, gui: Any, window: Any, aliases: tuple[str, ...]) -> tuple[_Hit | None, str | None]:
    """Find exactly one enabled selectable item, distinguishing hidden from absent."""
    # ``named`` is the production UIA lookup used by the verified toolbox
    # submitter.  Raw descendants below only classify hidden-page evidence.
    candidates: list[_Hit] = []
    for label in aliases:
        for node in gui.named(window, label, None, 10):
            owner = _selection_item(node)
            if owner is not None and bool(getattr(owner, "IsEnabled", False)):
                candidates.append(_Hit(owner, label))
    unique: list[_Hit] = []
    seen: set[tuple[Any, ...]] = set()
    for hit in candidates:
        identity = _uia_identity(hit.node)
        # UIA can wrap the same element in distinct Python objects.  We only
        # collapse entries when UIA itself supplied a stable RuntimeId.
        if identity is None or identity not in seen:
            if identity is not None:
                seen.add(identity)
            unique.append(hit)
    if len(unique) == 1:
        return unique[0], None
    if len(unique) > 1:
        return None, "ambiguous_visible_control"
    _visible_nodes, hidden = _raw_named(app, window, aliases)
    return None, "hidden_control" if hidden else "control_not_found"


def _base(goal: str) -> dict[str, Any]:
    return {
        "goal": goal,
        "backend": "maa_gui",
        "guidance": GUIDANCE,
        "submitted": False,
        "game_actions": 0,
        "started": False,
        "options_changed": False,
    }


def _binding_context() -> dict[str, Any] | None:
    """Read the receiver MAA binding without preparing or switching it."""
    from maa_connection_v1 import context
    return context()


def _binding_summary(current: dict[str, Any] | None) -> dict[str, Any]:
    if not current:
        return {"status": "not_registered"}
    return {
        "status": "registered",
        "route": current.get("route"),
        "active_configured": bool(current.get("active")),
    }


def _process_image(pid: int) -> str | None:
    try:
        import psutil
        return psutil.Process(pid).exe()
    except Exception:
        return None


def locate(goal: str, *, app: Any = None, gui: Any = None, ua: Any = None,
           binding_context: dict[str, Any] | None = None, image_of: Any = None) -> dict[str, Any]:
    """Select the official SPA mini-game entry, never its Start button.

    ``stronghold`` and ``stronghold-badges`` both resolve to MAA's one
    ``卫戍协议：盟约`` mini-game entry.  This MAA UI exposes no separately
    verifiable "刷分"/"刷角标" selector, so the function reports that fact
    instead of guessing or changing a mode.
    """
    if goal not in SUPPORTED:
        raise ValueError("unsupported GUI location goal: " + str(goal))
    if app is None or gui is None or ua is None:
        app, gui, ua = _runtime()

    try:
        binding = binding_context if binding_context is not None else _binding_context()
    except Exception as exc:
        return dict(_base(goal), maa_binding={"status": "unreadable", "detail": type(exc).__name__},
                    status="needs_guidance", reason="maa_binding_unreadable", location_confirmed=False)
    result = dict(_base(goal), maa_binding=_binding_summary(binding))
    # The established queue probe is the operation gate: only literal False
    # is safe to navigate.  Unknown/running states remain untouched.
    if app._maa_task_queue_running() is not False:
        return dict(result, status="busy", reason="maa_queue_non_idle_or_unknown",
                    location_confirmed=False)
    pids = set(app._maa_process_ids())
    if not pids:
        return dict(result, status="needs_guidance", reason="maa_not_running",
                    location_confirmed=False,
                    detail="定位器不会启动 MAA；请先打开官方 MAA 并保持空闲。")
    if len(pids) != 1:
        return dict(result, status="needs_guidance", reason="maa_process_ambiguous",
                    process_ids=sorted(pids), location_confirmed=False,
                    detail="检测到多个 MAA.exe，未选择任一窗口。")
    if not binding or not binding.get("active"):
        return dict(result, status="needs_guidance", reason="maa_binding_not_registered",
                    process_ids=sorted(pids), location_confirmed=False,
                    detail="未读到接收器正式 MAA active 根目录，未附着既有窗口。")
    window = app._find_real_maa_window(ua)
    if window is None:
        return dict(result, status="needs_guidance", reason="maa_window_not_verified",
                    process_ids=sorted(pids), location_confirmed=False)
    pid = int(getattr(window, "ProcessId", 0) or 0)
    if pid not in pids:
        return dict(result, status="needs_guidance", reason="maa_window_process_mismatch",
                    process_ids=sorted(pids), window_pid=pid, location_confirmed=False)
    if not bool(getattr(window, "IsEnabled", False)):
        return dict(result, status="needs_guidance", reason="maa_window_disabled",
                    window_pid=pid, location_confirmed=False)
    image = (image_of or _process_image)(pid)
    if not image:
        return dict(result, status="needs_guidance", reason="maa_image_path_unverified",
                    window_pid=pid, location_confirmed=False)
    try:
        active = Path(str(binding["active"])).resolve()
        image_root = Path(str(image)).resolve().parent
    except Exception:
        return dict(result, status="needs_guidance", reason="maa_binding_path_invalid",
                    window_pid=pid, location_confirmed=False)
    if image_root != active:
        return dict(result, status="needs_guidance", reason="maa_binding_process_mismatch",
                    window_pid=pid, location_confirmed=False,
                    detail="已选 MAA.exe 映像不属于接收器绑定的 active 根目录。")

    selected: list[str] = []
    for aliases in (*TOOLBOX, SPA):
        if app._maa_task_queue_running() is not False:
            return dict(result, status="busy", reason="maa_queue_changed_during_location",
                        window_pid=pid, selected_path=selected, location_confirmed=False)
        if not bool(getattr(window, "IsEnabled", False)):
            return dict(result, status="needs_guidance", reason="maa_window_disabled_during_location",
                        window_pid=pid, selected_path=selected, location_confirmed=False)
        hit, reason = _one_selectable(app, gui, window, aliases)
        if hit is None:
            return dict(result, status="needs_guidance", reason=reason,
                        missing_any_of=list(aliases), window_pid=pid,
                        selected_path=selected, location_confirmed=False)
        if not _is_selected(hit.node):
            # Selection is confined to the MAA toolbox page.  No Invoke
            # pattern is ever requested by this module.
            gui.select(hit.node)
        selected.append(hit.label)
        refreshed = app._find_real_maa_window(ua)
        if refreshed is None or int(getattr(refreshed, "ProcessId", 0) or 0) != pid:
            return dict(result, status="needs_guidance", reason="maa_window_changed",
                        window_pid=pid, selected_path=selected,
                        location_confirmed=False)
        window = refreshed
        confirmed, confirm_reason = _one_selectable(app, gui, window, aliases)
        if confirmed is None or not _is_selected(confirmed.node):
            return dict(result, status="needs_guidance",
                        reason="selection_not_readback" if confirmed is not None else confirm_reason,
                        window_pid=pid, selected_path=selected, location_confirmed=False)

    return dict(result, status="located", location_confirmed=True, window_pid=pid,
                selected_path=selected, mini_game="卫戍协议：盟约",
                requested_mode=goal,
                mode_selection="not_exposed_by_verified_local_uia",
                detail="已定位官方卫戍小游戏；未点击 Link Start!，未改变刷分/角标模式。")
