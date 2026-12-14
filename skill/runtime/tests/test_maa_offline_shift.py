from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
import json
import pytest
import maa_offline_shift_v1 as shift


def test_same_plan_resume_only_missing_rooms():
    payload=dict(plans=[dict(rooms={'manufacture':[{},{}],'recycle':[{}]},drones={'enable':True})])
    first=dict(rotation_confirmations=['Mfg:0'],product_receipts={'Mfg:0':dict(ok=True)})
    assert not shift.remaining_rooms(payload,first)
    plan=payload['plans'][0]
    assert not plan['drones']['enable'] and plan['rooms']['manufacture']==[{'skip':True},{}]
    first['product_receipts']['Mfg:0']['ok']=False
    with pytest.raises(ValueError):shift.remaining_rooms(payload,first)


def test_split_proof_rejects_partial_or_conflicting_tail():
    rooms=shift.REQUIRED
    before=dict(rotation_confirmations=sorted(rooms-{'Dorm:3'}),config_loaded=True,
                product_receipts={r:{'ok':True} for r in rooms if r.startswith(('Mfg:','Trade:'))})
    after=dict(task_chain_completed=True,rotation_confirmations=['Dorm:3'])
    assert shift.combine(before,after)['status']=='applied_verified'
    for change in (dict(task_chain_completed=False),dict(rotation_confirmations=[]),
                   dict(product_receipts={'Trade:1':{'ok':False}})):
        with pytest.raises(ValueError):shift.combine(before,dict(after,**change))
