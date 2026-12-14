"""Validate APK identity and use Android's signature-checked in-place update.

Never uninstall/clear data or downgrade. This maintenance helper starts only the
bound emulator and leaves it ready for the existing daily owner, not gameplay.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
U32=lambda b,p:struct.unpack_from('<I',b,p)[0]
U16=lambda b,p:struct.unpack_from('<H',b,p)[0]

def apk_manifest(path):
    with zipfile.ZipFile(path) as archive: data=archive.read('AndroidManifest.xml')
    strings=[];offset=U16(data,2)
    while offset<len(data):
        kind,header,size=U16(data,offset),U16(data,offset+2),U32(data,offset+4)
        if size<header or offset+size>len(data):raise ValueError('invalid binary manifest chunk')
        if kind==1:
            count,flags,start=U32(data,offset+8),U32(data,offset+16),U32(data,offset+20)
            for index in range(count):
                p=offset+start+U32(data,offset+header+4*index)
                if flags&256:
                    def length8(p):
                        value=data[p];return (((value&127)<<8)|data[p+1],p+2) if value&128 else (value,p+1)
                    _,p=length8(p);length,p=length8(p);value=data[p:p+length].decode('utf-8')
                else:
                    length=U16(data,p);p+=2
                    if length&32768:length=((length&32767)<<16)|U16(data,p);p+=2
                    value=data[p:p+length*2].decode('utf-16-le')
                strings.append(value)
        if kind==0x102 and strings[U32(data,offset+20)]=='manifest':
            start=offset+16+U16(data,offset+24);stride=U16(data,offset+26);count=U16(data,offset+28);attrs={}
            for i in range(count):
                p=start+i*stride;name=strings[U32(data,p+4)];raw=U32(data,p+8);typ=data[p+15];value=U32(data,p+16)
                attrs[name]=strings[raw] if raw!=0xffffffff else strings[value] if typ==3 else value
            return attrs
        offset+=size
    raise ValueError('manifest identity missing')

def installed_info(adb,device,package):
    r=subprocess.run([adb,'-s',device,'shell','dumpsys','package',package],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20)
    code=re.search(r'versionCode=(\d+)',r.stdout);name=re.search(r'versionName=([^\s]+)',r.stdout)
    if r.returncode or not code or not name:raise ValueError('existing Bilibili package not verified')
    return dict(package=package,versionCode=int(code[1]),versionName=name[1])

def main():
    p=argparse.ArgumentParser();p.add_argument('--apk',required=True);p.add_argument('--inspect-only',action='store_true');args=p.parse_args()
    apk=Path(args.apk).resolve();metadata=apk_manifest(apk)
    if metadata.get('package')!='com.hypergryph.arknights.bilibili':raise ValueError('wrong client channel/package')
    print(json.dumps(dict(apk=str(apk),package=metadata['package'],versionName=metadata.get('versionName'),versionCode=metadata.get('versionCode'))),flush=True)
    if args.inspect_only:return 0
    import arknights_daily_runtime_v12 as app
    from daily_runtime_target_v1 import boundary,inventory
    from ark_host.environment import prepare
    from ark_host.cooperation_v1 import atomic_json
    if not app.acquire_single_instance():raise ValueError('another controller owns the game')
    receipt=dict(apk=str(apk),metadata=metadata,source_page='https://www.biligame.com/detail/?id=101772',
                 status='preparing',data_preserving=True,uninstall=False,game_started=False)
    out=ROOT/'outputs/client_updates'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')/'install_receipt.json'
    try:
        prepare(app)
        with boundary(app):
            row=inventory(app.MUMU_CLI);index=str(row['index'])
            receipt.update(instance=index, created_timestamp=str(row['created_timestamp']))
            if not row.get('is_android_started'):
                print('Starting the existing bound MuMu instance for package maintenance.',flush=True)
                r=app._run_mumu('control','-v',index,'launch',timeout=30)
                if r.returncode:raise ValueError('MuMu refused to launch the bound instance: '+str(r.stdout))
            ready=False
            for attempt in range(30):
                if app.detect_mumu_adb_port():
                    r=subprocess.run([app.ADB,'-s',app.DEVICE,'shell','getprop','sys.boot_completed'],capture_output=True,text=True,timeout=8)
                    if r.stdout.strip()=='1':ready=True;break
                if attempt%3==0:print('Waiting for bound Android instance...',flush=True)
                time.sleep(3)
            if not ready:raise ValueError('bound emulator did not become ready')
            before=installed_info(app.ADB,app.DEVICE,metadata['package']);receipt['before']=before
            if int(metadata['versionCode'])<=before['versionCode']:
                if int(metadata['versionCode'])==before['versionCode'] and metadata['versionName']==before['versionName']:
                    receipt.update(status='already_current',after=before);atomic_json(out,receipt);print(json.dumps(receipt,ensure_ascii=False));return 0
                raise ValueError('APK does not upgrade installed client; no downgrade')
            receipt.update(status='installing',started_at=datetime.now().astimezone().isoformat());atomic_json(out,receipt)
            print('Installing same-package update with Android signature validation (-r; no uninstall).',flush=True)
            result=subprocess.run([app.ADB,'-s',app.DEVICE,'install','-r',str(apk)],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=300)
            receipt['installer_output']=(result.stdout+' '+result.stderr).strip()
            if result.returncode or 'Success' not in result.stdout:raise ValueError('Android refused client update: '+receipt['installer_output'])
            after=installed_info(app.ADB,app.DEVICE,metadata['package']);receipt['after']=after
            if after['versionName']!=metadata['versionName'] or after['versionCode']!=int(metadata['versionCode']):raise ValueError('installed version readback mismatch')
            receipt.update(status='installed_verified',finished_at=datetime.now().astimezone().isoformat());atomic_json(out,receipt)
            print(json.dumps(receipt,ensure_ascii=False),flush=True)
    except BaseException as exc:
        receipt.update(status='failed',error=f'{type(exc).__name__}: {exc}');atomic_json(out,receipt);raise
    finally:app.release_single_instance()
    return 0

if __name__=='__main__':
    if '--inspect-only' in sys.argv:
        raise SystemExit(main())
    import receiver_setup_v1 as setup
    data,target,_ = setup.configured()
    if target.get('package')!='com.hypergryph.arknights.bilibili':
        raise SystemExit('此更新器仅适用于已绑定的 B 服客户端')
    with setup.environment(data):
        raise SystemExit(main())
