"""Isolated SPA test using the existing environment owner and command port.

No daily replay or timer. Only explicit end/deadline closes the environment;
startup or a native-task failure returns the same session to AI.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ark_host.cooperation_v1 import atomic_json, read_message


def preflight(out, synchronize=False):
    from daily_portable_bootstrap_v1 import preflight as receiver_check
    from maa_spa_resources_v1 import synchronize as sync, verify, native_probe
    checked=receiver_check()
    installed=Path(checked['root'])
    if synchronize: sync(installed,out/'resources')
    else: verify(out/'resources')
    native_probe(installed,out/'resources')
    return dict(checked, daily_invoked=False, scope='one official SPA farming cycle and reward inspection')


def launch(out):
    raise ValueError("卫戍刷分请使用官方 MAA.exe 桌面版；旧核心试验不启动")


def worker(out):
    return launch(out)


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True)
    p.add_argument('--prepare',action='store_true');p.add_argument('--worker',action='store_true')
    p.add_argument('--action',choices=('observe','tap','back','home','swipe','wait','end','service'))
    p.add_argument('--point',nargs=2,type=int);p.add_argument('--start',nargs=2,type=int);p.add_argument('--end',nargs=2,type=int)
    p.add_argument('--wait',type=float,default=1)
    p.add_argument('--resource-output',default='resources')
    p.add_argument('--native-entry',choices=('Begin','Goliath','CustomOpersConfirm','LoopWaitStart'),default='Begin')
    a=p.parse_args();out=(ROOT/a.output).resolve();out.relative_to(ROOT/'outputs')
    if not out.name.startswith('spa-trial-'):raise ValueError('dedicated SPA output required')
    if a.action == 'end' and not a.worker and not a.prepare:
        old = read_message(out/'receipt.json') or {}
        if old.get('run_id') == out.name and old.get('controller_released') is False:
            import feature_acceptance_transport_v1 as port
            port.submit(out, dict(action='end', reason='retired SPA receiver'))
            return
    launch(out)


if __name__=='__main__':main()
