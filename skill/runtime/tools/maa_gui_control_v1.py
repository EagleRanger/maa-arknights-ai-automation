"""Background UIA controls for the official MAA desktop GUI.

Only UIA patterns are used. This helper never injects mouse or keyboard input.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import uiautomation as ua

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import arknights_daily_runtime_v12 as app


def nodes(window, depth=7):
    return app._uia_descendants(window, max_depth=depth)


def visible(node):
    return app._uia_control_visible(node)


def named(window, name, control_type=None, depth=7):
    matches = []
    for node in nodes(window, depth):
        if str(node.Name or "").strip() != name or not visible(node):
            continue
        if control_type and node.ControlTypeName != control_type:
            continue
        matches.append(node)
    return matches


def invoke(node):
    node.GetInvokePattern().Invoke()


def select(node):
    node.GetSelectionItemPattern().Select()


def dump(window):
    rows = []
    for node in nodes(window, 8):
        if not visible(node):
            continue
        name = str(node.Name or "").strip()
        if not (name or node.AutomationId or node.ControlTypeName in
                ("ComboBoxControl", "EditControl", "CheckBoxControl", "TabItemControl")):
            continue
        rect = node.BoundingRectangle
        row = dict(type=node.ControlTypeName, name=name,
                   automation_id=node.AutomationId,
                   rect=[rect.left, rect.top, rect.right, rect.bottom])
        try:
            row["value"] = node.GetValuePattern().Value
        except Exception:
            pass
        try:
            selected = node.GetSelectionPattern().GetSelection()
            if selected:
                row["selection"] = [str(item.Name or "") for item in selected]
        except Exception:
            pass
        try:
            row["toggle"] = node.GetTogglePattern().ToggleState
        except Exception:
            pass
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dismiss-guide", action="store_true")
    parser.add_argument("--select-tab")
    parser.add_argument("--select-item")
    parser.add_argument("--scroll-containing")
    parser.add_argument("--scroll-index", type=int)
    parser.add_argument("--scroll-percent", type=float)
    parser.add_argument("--parent-chain")
    parser.add_argument("--list-scrollable", action="store_true")
    parser.add_argument("--screenshot")
    parser.add_argument("--invoke")
    parser.add_argument("--dump", action="store_true")
    args = parser.parse_args()
    window = app._find_real_maa_window(ua)
    if not window:
        raise RuntimeError("MAA window not found")
    changed = []
    if args.dismiss_guide:
        done = named(window, "完成", "ButtonControl", 8)
        if done:
            invoke(done[0])
            changed.append("dismiss-guide")
            time.sleep(1)
            window = app._find_real_maa_window(ua) or window
    if args.select_tab:
        tabs = named(window, args.select_tab, "TabItemControl", 6)
        if not tabs:
            labels = named(window, args.select_tab, "TextControl", 8)
            for label in labels:
                node = label
                for _ in range(6):
                    try:
                        node = node.GetParentControl()
                    except Exception:
                        break
                    if node and node.ControlTypeName == "TabItemControl":
                        tabs = [node]
                        break
                if tabs:
                    break
        if not tabs:
            raise RuntimeError("tab not found: " + args.select_tab)
        select(tabs[0])
        changed.append("select:" + args.select_tab)
        time.sleep(1)
        window = app._find_real_maa_window(ua) or window
    if args.select_item:
        labels = named(window, args.select_item, "TextControl", 8)
        target = None
        for label in labels:
            node = label
            for _ in range(6):
                try:
                    node = node.GetParentControl()
                except Exception:
                    break
                if node and node.ControlTypeName in ("ListItemControl", "DataItemControl"):
                    target = node
                    break
            if target:
                break
        if target is None:
            raise RuntimeError("item not found: " + args.select_item)
        select(target)
        changed.append("select-item:" + args.select_item)
        time.sleep(1)
        window = app._find_real_maa_window(ua) or window
    if args.scroll_containing:
        labels = named(window, args.scroll_containing, "TextControl", 10)
        target = None
        for label in labels:
            node = label
            for _ in range(10):
                try:
                    node = node.GetParentControl()
                except Exception:
                    break
                if node and node.ControlTypeName in ("PaneControl", "DocumentControl"):
                    try:
                        pattern = node.GetScrollPattern()
                        if pattern:
                            target = pattern
                            break
                    except Exception:
                        pass
            if target:
                break
        if target is None:
            raise RuntimeError("scroll container not found: " + args.scroll_containing)
        target.SetScrollPercent(-1, max(0, min(100, args.scroll_percent or 0)))
        changed.append("scroll:" + args.scroll_containing)
        time.sleep(1)
        window = app._find_real_maa_window(ua) or window
    if args.scroll_index is not None:
        found = []
        for node in nodes(window, 9):
            try:
                pattern = node.GetScrollPattern()
                if pattern and visible(node):
                    found.append(pattern)
            except Exception:
                continue
        if args.scroll_index < 0 or args.scroll_index >= len(found):
            raise RuntimeError("scroll index out of range")
        found[args.scroll_index].SetScrollPercent(-1, max(0, min(100, args.scroll_percent or 0)))
        changed.append("scroll-index:" + str(args.scroll_index))
        time.sleep(1)
        window = app._find_real_maa_window(ua) or window
    chain = []
    if args.parent_chain:
        labels = named(window, args.parent_chain, "TextControl", 10)
        if not labels:
            raise RuntimeError("text not found: " + args.parent_chain)
        node = labels[0]
        for _ in range(12):
            rect = node.BoundingRectangle
            chain.append(dict(type=node.ControlTypeName, name=str(node.Name or ""),
                              automation_id=node.AutomationId,
                              rect=[rect.left, rect.top, rect.right, rect.bottom]))
            try:
                node = node.GetParentControl()
            except Exception:
                break
            if not node:
                break
    scrollables = []
    if args.list_scrollable:
        for node in nodes(window, 9):
            try:
                pattern = node.GetScrollPattern()
                if pattern:
                    rect = node.BoundingRectangle
                    scrollables.append(dict(
                        type=node.ControlTypeName,
                        name=str(node.Name or ""),
                        automation_id=node.AutomationId,
                        rect=[rect.left, rect.top, rect.right, rect.bottom],
                        vertical_percent=pattern.VerticalScrollPercent))
            except Exception:
                continue
    if args.invoke:
        buttons = named(window, args.invoke, "ButtonControl", 8)
        if not buttons:
            raise RuntimeError("button not found: " + args.invoke)
        invoke(buttons[0])
        changed.append("invoke:" + args.invoke)
    result = dict(window=window.Name, pid=window.ProcessId, changed=changed)
    if chain:
        result["parent_chain"] = chain
    if scrollables:
        result["scrollables"] = scrollables
    if args.dump:
        result["controls"] = dump(window)
    if args.screenshot:
        from PIL import ImageGrab
        rect = window.BoundingRectangle
        path = (ROOT / args.screenshot).resolve()
        path.relative_to(ROOT / "outputs")
        path.parent.mkdir(parents=True, exist_ok=True)
        ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)).save(path)
        result["screenshot"] = str(path)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
