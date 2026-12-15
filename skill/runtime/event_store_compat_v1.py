"""Match actual finite-shop behavior, not the MAA build label. No UI or writes."""
from hashlib import sha256
import json
from pathlib import Path
import re

from ark_host.cooperation_v1 import read_message


def compatibility(install, client):
    base=install/'resource/tasks/Stages/base.json'
    return dict(client=client, resource=sha256(base.read_bytes()).hexdigest() if base.is_file() else None)


def admitted(folder,task,packet=None):
    """Read existing acceptance only. Never migrate a debit or a completed flag."""
    folder=Path(folder)
    flow=task['flow_sha256']
    direct=read_message(folder/'accepted'/(flow+'.json'))
    if direct:
        return (direct.get('status')=='effect_verified' and direct.get('id')==task['id']
                and direct.get('flow_sha256')==flow)
    if (not packet or task.get('id')!='SS@Store@Begin' or task.get('finite_only') is not True
            or not re.fullmatch('[a-f0-9]{64}',packet.get('account_scope',''))
            or task not in packet.get('tasks',())):
        return False
    info=packet.get('store_compat') or {}
    if not info.get('resource') or not info.get('client'):return False
    for path in (folder/'accepted').glob('*.json'):
        old=read_message(path)
        rid=old.get('run_id')
        if (old.get('id')!=task['id'] or old.get('status')!='effect_verified'
                or not isinstance(rid,str) or not re.fullmatch(r'daily-[0-9]{8}-[\w-]+',rid)
                or old.get('flow_sha256')!=path.stem):continue
        try:
            if _same_purchase(folder,rid,old,packet,task,info):return True
        except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError):
            continue
    return False


def _same_purchase(folder,rid,receipt,current,task,info):
    # Pre-compatibility receipts included a version string and the entire compiler.
    # Reconstruct that exact digest with today's task data and prior observed version.
    from event_store_review_v1 import _purchase
    path=folder/rid/'plan.json'
    prev=read_message(path)
    if any(prev.get(k)!=current[k] for k in ('event','account_scope','backend')):return False
    index,=[i for i,t in enumerate(prev['tasks']) if t['id']==task['id']]
    prior=prev['tasks'][index]
    if dict(prior,flow_sha256=task['flow_sha256'])!=task or prior['flow_sha256']!=receipt['flow_sha256']:
        return False
    manifest=read_message(folder.parent/'run_manifests'/(rid+'.json'))
    version=manifest['run_summary']['maa_settings_guide']['version']
    if manifest['run_id']!=rid or not version:return False
    old=prev['tested_sources']
    compiler=old['daily_event_toolbox_v1.py']
    if compiler not in ('54e78c50693d4f8822db9d57636c0396af48e339f5b06ebf3743cf944620b9df',
                         '66f21740190a91c4df031cef989512de0b2b6083c984f8b16ff83b0782d7525a6'):
        return False
    checks=('event_toolbox_gui_v1.py','tools/maa_gui_control_v1.py','event_shop_settlement_v1.py')
    if any(old[k]!=current['tested_sources'][k] for k in checks):return False
    fields={k:v for k,v in task.items() if k not in ('flow_sha256','progress_key')}
    h=lambda b:sha256(b).digest()
    parts=[h(str(version).encode()),h(task['window_end'].encode()),
           h(json.dumps(['event-store-v2',info['client'],current['event']],ensure_ascii=False).encode()),
           bytes.fromhex(info['resource']),h(json.dumps(fields,sort_keys=True).encode()),
           bytes.fromhex(compiler),*(bytes.fromhex(old[k]) for k in checks)]
    return sha256(b''.join(parts)).hexdigest()==prior['flow_sha256'] and bool(_purchase(path,index))
