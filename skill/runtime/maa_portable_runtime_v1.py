"""Bind the daily controller to a project-local, writable portable MAA copy.

The installed AppData MAA is readable but its config ACL is read-only for the
scheduled execution identity.  Never mutate that installation or grant broad
permissions to it.  A portable copy keeps GUI, config, resources and logs in
the same writable tree, so the existing MAA evidence parser still applies.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parent
PORTABLE_ROOT = ROOT / ".runtime_maa" / "MAA-App"


def active_root():
    from maa_connection_v1 import context, validate_context
    c=context()
    return validate_context(c) if c else PORTABLE_ROOT


def preflight(root=None, *, write_probe=True):
    from maa_connection_v1 import context, inspect, validate_context
    c=context()
    root=active_root() if root is None else root
    root = Path(root).resolve()
    if c:
        if root!=validate_context(c):raise ValueError('运行目录与 MAA 绑定不一致')
        if c['route']=='installed':
            inspect(root)
            return {'root':str(root),'config_writable':False,'gpu_provider_present':(root/'DirectML.dll').is_file(),
                    'route':'installed','private_on_run':c.get('private_needed',False)}
    from maa_connection_v1 import writable_root
    writable_root(root,ROOT)
    required = (
        "MAA.exe", "MAA.dll", "MaaCore.dll", "config/gui.new.json",
        "resource/item_index.json",
    )
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise RuntimeError("portable MAA missing: " + ", ".join(missing))
    if not (root / "resource/tasks").is_dir():
        raise RuntimeError("portable MAA task resources are missing")
    config = json.loads((root / "config/gui.new.json").read_text(encoding="utf-8"))
    if not (root / "DirectML.dll").is_file():
        # This optional GPU provider is blocked by local endpoint protection.
        # A CPU-configured GUI was launched successfully from this copy.
        if '"UseGpu": false' not in (root / "config/gui.new.json").read_text(encoding="utf-8"):
            raise RuntimeError("portable MAA lacks DirectML while GPU use is not disabled")
    if not isinstance(config, dict):
        raise RuntimeError("portable MAA GUI config is not an object")
    if write_probe:
        probe = root / "config" / (".codex-write-probe-" + uuid4().hex)
        try:
            with probe.open("x", encoding="utf-8") as stream:
                stream.write("portable MAA config write probe\n")
        finally:
            probe.unlink(missing_ok=True)
    return {"root": str(root), "config_writable": bool(write_probe),"route":c.get('route','legacy_portable'),
            "gpu_provider_present": (root / "DirectML.dll").is_file()}


def bind(runtime, root=None):
    result = preflight(root)
    root = Path(result["root"])
    runtime.MAA_ROOT = str(root)
    runtime.MAA_PATH = str(root / "MAA.exe")
    from maa_connection_v1 import context
    c=context()
    runtime.MAA_CONFIG = str((Path(c['runtime'])/'runtime_state/maa-direct' if c.get('route')=='installed' else root)/'config')
    logs=Path(c['runtime'])/'outputs/maa_native_only' if c.get('route')=='installed' else root/'debug'
    runtime.MAA_LOG = str(logs / "asst.log")
    runtime.MAA_GUI_LOG = str(logs / "gui.log")
    runtime.MAA_STAGE_ACTIVITY_CACHE = str(root / "cache/gui/StageActivityV2.json")
    runtime.MAA_DEPOT_CACHE = str(root / "data/DepotData.json")
    runtime.MAA_ITEM_INDEX = str(root / "resource/item_index.json")
    return result
