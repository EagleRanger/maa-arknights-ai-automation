"""Same-source selected shop host: replay receipt, claims and counterexamples only in tmp_path."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import json
from unittest.mock import Mock
import pytest

import executor_turn_end_v1 as obs
from ark_host.cooperation_v1 import atomic_json
from event_shop_settlement_v1 import store_lock


@pytest.mark.parametrize('case',['good','not_ended','wrong_run','unreleased','unfinished','stale','busy',
                                  'wrong_photo','unpaid','missing_collect','unrelated','old_page','lock'])
def test_selected_closeout_join(tmp_path,monkeypatch,case):
    run='daily-20261219-source';out=tmp_path/'outputs';area=out/'daily_event_extras'/run
    host=out/'module_runs'/'selected';d=obs.folder(tmp_path,run)
    src=out/'run_manifests'/(run+'.json')
    task=dict(id='SS@Store@Begin',kind='event_store',identity=dict(name='shop',currency='coin',closes='later'),finite_only=True)
    effect=dict(kind='finite_purchase',currency='coin',before=646,after=136,
                items=[dict(item='token',quantity=1,unit_cost=360,limited=True),dict(item='ticket',quantity=1,unit_cost=150,limited=True)])
    atomic_json(area/'plan.json',dict(run_id=run,status='effect_verified',backend='MAA.exe',event='event',account_scope='uid',
               tasks=[task],results=[dict(id=task['id'],status='effect_verified',verified_effect=effect)]))
    step=area/'step-0'
    before,after=[step/name for name in ('before.png','after.png')]
    for i,file in enumerate((before,after)):atomic_json(file,dict(image=i))
    atomic_json(step/'action.json',dict(submitted=True,native_started=True,native_return='completed',node=task['id'],
                gui_pid=4,taskid=5,before=str(before),after=str(after)))
    hashes=[sha256(x.read_bytes()).hexdigest() for x in (before,after)]
    if case=='wrong_photo':hashes[1]='0'*64
    if case!='unpaid':atomic_json(step/'payment_resolution.json',dict(run_id=run,status='finite_purchase_verified',
                                    verified_effect=effect,evidence=hashes))
    if case=='lock':atomic_json(store_lock(step)[0],dict(step=str(step)))
    now=datetime.now(timezone.utc)
    runtime='daily-'+now.astimezone().strftime('%Y%m%d')+'-module'
    start=(now-timedelta(minutes=10)).isoformat();end=(now+timedelta(minutes=1)).isoformat()
    atomic_json(src,dict(run_id=run,status='partial_or_blocked',cleanup_verified=True,finished_at=start))
    ctx=dict(run_id=host.name)
    closed=dict(status='closed',source_run_id='wrong' if case=='wrong_run' else run,finished_at=end,
                cleanup_verified=True,controller_released=case!='unreleased')
    atomic_json(out/'run_manifests'/(runtime+'.json'),dict(closed,run_id=runtime,module_context=ctx,
          started_at=end if case=='stale' else start,module_output=str(host),module_receipt=str(host/'receipt.json'),daily_full_invoked=False))
    atomic_json(host/'receipt.json',dict(closed,context=ctx,runtime_run_id=runtime,remaining=[],open_obligations={},
              selected_plan_complete=True,awaiting_more_commands=False,unfinished_steps=['new'] if case=='unfinished' else []))
    for i,m in enumerate(('navigation.home','daily.collect')):
        if case=='missing_collect' and i:continue
        atomic_json(host/f'commands/{i}.result.json',dict(runtime_run_id='other' if case=='unrelated' else runtime,source_run_id=run,
                modules={'op':m},results={'op':dict(status='succeeded')}))
    log=tmp_path/'events.jsonl'
    event=dict(type='event_msg',payload=dict(type='task_complete',turn_id='t'))
    log.write_text('' if case=='not_ended' else json.dumps(event)+'\n',encoding='utf8')
    atomic_json(d/'turn.json',dict(turn='t',path=str(log),inode=log.stat().st_ino,offset=0))
    issues=['当期小游戏／有限库存商店尚待核实；不重打日常关卡']
    if case=='old_page':issues.append('另一项未完成')
    atomic_json(d/'pending.json',dict(run_id=run,report=dict(domain_issues=issues),rendered=['partial','活动商店（本次报告时）：待办','partial']))
    display=Mock(return_value=True);ticks=[0]
    monkeypatch.setattr(obs.time,'monotonic',lambda:ticks[0])
    monkeypatch.setattr(obs.time,'sleep',lambda _:ticks.__setitem__(0,26000))
    opt=dict(deliver=display,busy=lambda:case=='busy')
    status=obs.worker(tmp_path,run,**opt)
    if case=='good':
        assert status=='visible' and obs.worker(tmp_path,run,**opt)=='already_claimed'
        display.assert_called_once()
        report,(_,text,state)=display.call_args.args
        assert report['workflow_completed'] and state=='verified' and '510' in text and '待办' not in text
    else:
        display.assert_not_called()
        assert not (d/'claimed.json').exists()
