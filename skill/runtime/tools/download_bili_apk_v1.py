"""Stream one APK from an observed official Bili download link; no install."""
from pathlib import Path
from urllib.parse import urlparse, urljoin
import argparse
import hashlib
import json
import time
import requests
import zipfile

METADATA = 'https://line1-h5-pc-api.biligame.com/game/detail/gameinfo?game_base_id=101772'
CDN = {'pkg.biligame.com','pkgdl.biligame.net'}

def current_link():
    r=requests.get(METADATA,headers={'User-Agent':'ArknightsAutomation (Windows; client update)',
        'Referer':'https://www.biligame.com/detail/?id=101772'},timeout=(8,15),allow_redirects=False)
    r.raise_for_status()
    row=r.json()
    game=row.get('data') or {}
    if row.get('code')!=0 or game.get('title')!='明日方舟':
        raise ValueError('未核实 B 站游戏中心的明日方舟条目，不猜下载地址')
    return game['android_download_link']

def download_response(url, headers):
    origin=urlparse(url)
    current=url
    for _ in range(4):
        parsed=urlparse(current)
        routed=((parsed.hostname or '').endswith('.jomodns.com') and
                parsed.path=='/r/'+origin.hostname+origin.path)
        if (parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in (443,None)
                or not (parsed.hostname in CDN or routed)):
            raise ValueError('unexpected download destination')
        response=requests.get(current,headers=headers,stream=True,timeout=(15,30),allow_redirects=False)
        if not response.is_redirect:
            return response
        current=urljoin(current,response.headers['Location'])
        response.close()
    raise ValueError('too many CDN redirects')


def main():
    p=argparse.ArgumentParser();p.add_argument('--url');p.add_argument('--output',required=True)
    args=p.parse_args();args.url=args.url or current_link();url=urlparse(args.url)
    if url.scheme!='https' or url.hostname not in CDN or not url.path.endswith('.apk'):
        raise ValueError('observed official Bilibili APK URL required')
    target=Path(args.output);target.parent.mkdir(parents=True,exist_ok=True)
    # Resume only bytes from this exact CDN object, never yesterday's APK.
    key=hashlib.sha256(args.url.encode()).hexdigest()[:20]
    part=target.with_name(target.name+'.'+key+'.part');offset=part.stat().st_size if part.exists() else 0
    headers={'Referer':'https://www.biligame.com/detail/?id=101772','Accept-Encoding':'identity',
             'User-Agent':'ArknightsAutomation (Windows; client update)'}
    if offset:headers['Range']=f'bytes={offset}-'
    with download_response(args.url,headers) as response:
        response.raise_for_status()
        if offset and response.status_code!=206:offset=0
        if response.status_code==206 and not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
            raise ValueError('返回的下载区间不符，保留旧分片，不拼接')
        total=offset+int(response.headers.get('Content-Length',0));last=time.monotonic();count=offset
        print(json.dumps(dict(status='downloading',bytes_before=offset,total_bytes=total)),flush=True)
        with part.open('ab' if offset else 'wb') as stream:
            for chunk in response.iter_content(1024*1024):
                if not chunk:continue
                stream.write(chunk);count+=len(chunk)
                if time.monotonic()-last>15:
                    print(json.dumps(dict(downloaded_bytes=count,total_bytes=total)),flush=True);last=time.monotonic()
    if total and count!=total:raise ValueError('incomplete APK download')
    with zipfile.ZipFile(part) as archive:
        if 'AndroidManifest.xml' not in archive.namelist():raise ValueError('not an APK')
        bad=archive.testzip()
        if bad:raise ValueError('APK ZIP checksum failed: '+bad)
    with part.open('rb') as stream:sha=hashlib.file_digest(stream,'sha256').hexdigest().upper()
    part.replace(target)
    receipt=dict(status='downloaded_verified_zip_not_installed',url=args.url,path=str(target.resolve()),bytes=count,sha256=sha)
    target.with_suffix('.download.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(receipt,ensure_ascii=False),flush=True)

if __name__=='__main__':main()
