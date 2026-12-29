"""Read declared MAA task metadata only. No Core, device, GUI or queued actions."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

EDGES = ("next", "sub", "onErrorNext", "exceededNext", "reduceOtherTimes")
DEFAULT_TASKS = (
    "Home", "StartAtHome", "MainThemes", "ReturnButtons", "ReturnButton", "ReturnConfirm",
    "LoadingText", "LoadingIcon", "Stop", "OfflineConfirm", "StageBegin", "Fight",
    "Terminal-Entry", "GoTerminalStopflag", "StageNavigationBegin", "StageNavigationSlowlySwipeLeft",
    "InfrastBegin", "Infrast", "Infrast-Entry", "InfrastEnteredFlag", "OperBoxBegin",
    "RecruitBegin", "VisitBegin", "AwardBegin", "MailBegin", "MallBegin", "DepotBegin",
)
_HINTS = ("roi", "template", "templThreshold", "text", "maxTimes", "preDelay", "postDelay",
          "cache", "subErrorIgnored", "maskRange", "fullMatch")
_ALGORITHMS = ("MatchTemplate", "FeatureMatch", "JustReturn", "OcrDetect")
_ACTIONS = ("DoNothing", "Stop", "ClickRect", "ClickSelf", "Swipe", "Input")


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate JSON key: " + key)
        obj[key] = value
    return obj


def _read_layers(roots):
    tasks, sources, layers = {}, {}, []
    for i, root in enumerate(roots):
        root = Path(root)
        directory = root / "tasks"
        legacy = root / "tasks.json"
        # Same precedence as ResourceLoader. Never run the GUI's CopyTasksJson.
        files = sorted(directory.rglob("*.json")) if directory.is_dir() else [legacy]
        if not files:
            raise ValueError(f"layer {i}: empty tasks directory")
        if i and legacy.is_file() and directory.is_dir() and directory / "tasks.json" not in files:
            raise ValueError(f"layer {i}: unsynchronized legacy cache")
        seen, digest = set(), sha256()
        for file in files:
            path = file.relative_to(root).as_posix()
            if file.resolve() != root.resolve() / path:
                raise ValueError(f"layer {i}: linked task file: {path}")
            raw = file.read_bytes()
            if i and path == "tasks/tasks.json" and legacy.is_file() and raw != legacy.read_bytes():
                raise ValueError(f"layer {i}: conflicting legacy/cache copies")
            digest.update(path.encode() + b"\0" + sha256(raw).digest())
            data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
            if not isinstance(data, dict):
                raise ValueError(f"layer {i}: invalid root: {path}")
            for name, row in data.items():
                if name in seen or not name or not isinstance(row, dict):
                    raise ValueError(f"layer {i}: duplicate/invalid task: {name}")
                seen.add(name)
                # TaskData merges across layers by field unless baseTask resets the row.
                if "baseTask" in row or name not in tasks:
                    tasks[name], sources[name] = {}, []
                tasks[name].update(row)
                if row.get("baseTask") == "#none":
                    tasks[name].pop("baseTask")
                sources[name].append(f"{i}:{path}")
        if not seen:
            raise ValueError(f"layer {i}: no task definitions")
        layers.append(dict(files=len(files), definitions=len(seen), sha256=digest.hexdigest()))
    return tasks, sources, layers


def _declared(name, tasks, chain=()):
    """Resolve explicit baseTask only. Do not approximate prefix-generated graph edges."""
    if name in chain or len(chain) >= 48:
        raise ValueError("cyclic/deep baseTask")
    row = tasks.get(name)
    if row is None:
        raise ValueError("unknown baseTask: " + name)
    if "baseTask" in row:
        parent = row["baseTask"]
        if not isinstance(parent, str) or not parent:
            raise ValueError("invalid baseTask")
        result, bases = _declared(parent, tasks, chain + (name,))
        # Explicitly declared names use their own default image, not the parent's.
        result.pop("template", None)
        if row.get("algorithm", result["algorithm"]) != result["algorithm"]:
            for field in ("templThreshold", "text", "fullMatch", "maskRange"):
                result.pop(field, None)
    else:
        parts = name.split("@")
        if any("@".join(parts[i:]) in tasks for i in range(1, len(parts))):
            raise ValueError("template prefix requires MaaCore")
        result, bases = dict(algorithm="MatchTemplate", action="DoNothing"), []
    result.update({k: v for k, v in row.items() if k in (*EDGES, *_HINTS, "algorithm", "action")})
    if result["algorithm"] not in _ALGORITHMS or result["action"] not in _ACTIONS:
        raise ValueError("unknown algorithm/action")
    if result["algorithm"] in ("MatchTemplate", "FeatureMatch"):
        result.setdefault("template", name + ".png")
    for field in EDGES:
        edges = result.setdefault(field, [])
        if not isinstance(edges, list) or not all(isinstance(x, str) and x.strip() for x in edges):
            raise ValueError("malformed " + field)
    return result, bases + [name]


def navigation_index(resource, names=None, *, overlays=()):
    """Index exact declarations in resource roots, supplied in load order.

    Returns only declarative hints; edges retain source order/expressions. No row
    certifies visual identity, resolved native flow, action safety or permission.
    """
    if isinstance(names, str):
        names = (names,)
    report = dict(status="unavailable", executable=False, layers=[], tasks={}, issues=[])
    try:
        tasks, sources, report["layers"] = _read_layers((resource, *overlays))
    except (OSError, ValueError, RecursionError) as exc:
        report["issues"].append(str(exc))
        return report
    if names is None:
        names = (*DEFAULT_TASKS, *(k for k in tasks if k.startswith("QuickSwitch@")))
    for name in dict.fromkeys(names):
        record = dict(status="missing", executable=False, source=sources.get(name, []))
        report["tasks"][name] = record
        if name not in tasks:
            report["issues"].append(f"{name}: no exact definition")
            continue
        try:
            row, lineage = _declared(name, tasks)
        except ValueError as exc:
            record.update(status="unresolved", reason=str(exc))
            report["issues"].append(f"{name}: {exc}")
            continue
        record.update(status="indexed", lineage=lineage, algorithm=row["algorithm"], action=row["action"])
        record.update({k: row[k] for k in (*EDGES, *_HINTS) if k in row})
        # Do not turn suffixes, macros or missing literals into guessed links.
        refs = dict.fromkeys(x for field in EDGES for x in row[field] if x not in tasks)
        record["unresolved_refs"] = {
            x: ("expression" if any(c in x for c in "#()^+*") else
                "context_or_missing" if "@" in x else "missing")
            for x in refs
        }
        for ref, kind in record["unresolved_refs"].items():
            if kind == "missing":
                report["issues"].append(f"{name}: missing literal {ref}")
    report["definitions"] = len(tasks)
    report["status"] = "partial" if report["issues"] else "indexed"
    return report
