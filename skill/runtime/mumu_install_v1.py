"""Locate MuMu tools within one installation; discovery never selects a player."""
import os
from pathlib import Path
import subprocess


def standard_roots():
    base = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Netease'
    return [base / n for n in ('MuMu', 'MuMuPlayer-12.0')]


def install_root(selected=None):
    if selected:
        return Path(selected)
    roots = standard_roots()
    found = [r for r in roots if (r/'nx_main/mumu-cli.exe').is_file()]
    if len(found) > 1:
        raise ValueError('检测到多个 MuMu 安装；请指定 mumu_root，不按顺序猜选')
    return found[0] if found else roots[0]


def adb_path(root, android=None, *, validate=False):
    root = Path(root)
    # Keep the executable beside its DLLs. Do not copy/link files or use PATH.
    paths = [root/'nx_main/adb.exe']
    if android and all(s.isdigit() for s in str(android).split('.')):
        paths.append(root/'nx_device'/str(android)/'shell/adb.exe')
    paths.append(root/'shell/adb.exe')
    if not android:
        others = list((root/'nx_device').glob('*/shell/adb.exe'))
        if len(others) == 1:
            paths.extend(others)
    for path in paths:
        if not path.is_file():
            continue
        if validate:
            try:
                r = subprocess.run([str(path), 'version'], capture_output=True, timeout=5,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            except (OSError, subprocess.TimeoutExpired):
                continue
            if r.returncode or b'Android Debug Bridge' not in r.stdout:
                continue
        return str(path)
    if validate:
        raise ValueError('本安装没有可用的 ADB，请检查 MuMu 的 adb.exe 和同目录 DLL：' + str(root))
    return str(paths[0])
