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
                or not isinstance(rid,str) or not re.fullmatch(r'[\w-]{1,120}',rid)
                or old.get('flow_sha256')!=path.stem):continue
        try:
            if _same_purchase(folder,rid,old,packet,task,info):return True
        except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError):
            continue
    return False


def same_store_sources(old,new):
    control='tools/maa_gui_control_v1.py'
    if not new.get(control) or new[control]!=old.get(control):return False
    # This exact revision preserves the finite GUI task. Infinite offers have
    # an independent per-account policy, quote and lock; never borrow consent.
    tool='daily_event_toolbox_v1.py'
    if not new.get(tool) or (new[tool]!=old.get(tool) and (old.get(tool),new[tool])!=(
        '882b0e1bebaa70073783b7fde9c5c4dfc506a0bc10be2c27de3077c5354e0f59',
        '12b5ad8ba33a8fc2f8bf7aa98e4e5bf21c6d405dcb2c2e0eb4446cfd0f87c8bc')):return False
    # Reviewed navigation-only revisions, oldest first. No transfer to
    # an unknown revision or downgrade, even when the store name matches.
    gui='event_toolbox_gui_v1.py'
    if not new.get(gui):return False
    if old.get(gui)!=new[gui]:
        reviewed=('43732b8cf5230547d692cab6cc56d1d0db72993bf819587e37248aea14848a4a',
                  '346a083163193f73a5fae018dbffb6fd61311480befdbc53c71ec9cf9ee4512e',
                  '111a091c9bb23ac136bb3c3bbbc325d72eed9d8eb805fcfae925415d07de5425')
        if old.get(gui) not in reviewed or new[gui] not in reviewed[reviewed.index(old[gui])+1:]:return False
    before=old.get('event_shop_settlement_v1.py')
    now=new.get('event_shop_settlement_v1.py')
    if not before or not now:return False
    # Reviewed forward migration ONLY: the 18 Dec post-settlement observer
    # was added after unlocking the accounted step. No actuation changed.
    # Never assume an arbitrary change to reservation or proof checks is safe.
    return before==now or (before,now)==(
        'cd7f4a535f5a9042f3898c9907faaa712a365230dd34202f8e79ff7a1e136e53',
        'e0c37bd568b400ea476fd8ca8454da1ccb29ea93438ef2607f7fbe4233d425d4')


def _same_purchase(folder,rid,receipt,current,task,info):
    # Pre-compatibility receipts included a version string and the entire compiler.
    # Reconstruct that exact digest with today's task data and prior observed version.
    from event_store_review_v1 import _purchase
    path=folder/rid/'plan.json'
    if path.resolve()!=folder.resolve()/rid/'plan.json':return False
    prev=read_message(path)
    if prev.get('run_id')!=rid or any(prev.get(k)!=current[k] for k in ('event','account_scope','backend')):return False
    index,=[i for i,t in enumerate(prev['tasks']) if t['id']==task['id']]
    prior=prev['tasks'][index]
    if prior['flow_sha256']!=receipt['flow_sha256']:return False
    if prev.get('store_compat'):
        # The stock epoch controls rechecking the shelf, not payment authority.
        # A supervised continuation has the same evidence as a daily run.
        # Reuse only verification of this exact native route, never its balance,
        # completed flag or permission to spend on another account or season.
        if (current.get('backend')!='MAA.exe' or prev['store_compat']!=info
                or task.get('kind')!='event_store' or task.get('status')!='requires_live_validation'
                or not task.get('stock_epoch') or not prior.get('stock_epoch')):return False
        source=current.get('tested_sources') or {}
        if not same_store_sources(prev.get('tested_sources') or {},source):return False
        def behavior(t):
            return {k:v for k,v in t.items() if k not in ('stock_epoch','progress_key','flow_sha256')}
        if behavior(prior)!=behavior(task):return False
        effect=receipt.get('reviewed_effect') or {}
        if effect!=read_message(path.parent/f'step-{index}'/'payment_resolution.json').get('verified_effect'):return False
        return bool(_purchase(path,index))
    if not re.fullmatch(r'daily-[0-9]{8}-[\w-]+',rid):return False
    if dict(prior,flow_sha256=task['flow_sha256'])!=task:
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
