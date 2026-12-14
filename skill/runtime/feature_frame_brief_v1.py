"""Read compact evidence from the active feature receipt. No capture, OCR, or device input."""
import hashlib,json
from pathlib import Path
from unicodedata import normalize
from PIL import Image
from tools.chat_screenshot_preview import prepare

def digest(parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def current(out,receipt):
    out=Path(out).resolve()
    frames=receipt.get('frames') or []
    if not frames:raise ValueError('尚无已保存帧，不重新截屏')
    row=frames[-1];seq=row['seq'];p=Path(row['screenshot']).resolve(strict=True)
    if (type(seq)!=int or seq!=len(frames) or p.parent!=(out/'frames').resolve() or
        p.suffix.lower()!='.png' or not p.name.startswith(f'{seq}-') or
        Path(row.get('path',p)).resolve()!=p):raise ValueError('帧和当前宿主不匹配')
    sha=hashlib.sha256(p.read_bytes()).hexdigest()
    return row,p,digest([str(out),seq,p.name,sha]),sha

def brief(out,receipt,*,label=None,crop=None,preview=False,seen_view=None,expected=None):
    if not receipt.get('frames'):return dict(status=receipt.get('status'),ready=False)
    row,p,ref,sha=current(out,receipt)
    if expected is not None and ref!=expected:raise ValueError('帧已更新，先读当前结果，不沿用旧判断')
    seq=row['seq'];items=row.get('items') or []
    key=lambda v:''.join(normalize('NFKC',str(v)).split()).casefold()
    labels=[label] if isinstance(label,str) else list(label or ())
    with Image.open(p) as im:
        width,height=im.size
        box=tuple(crop or (0,0,width,height))
        if len(box)!=4 or not(0<=box[0]<box[2]<=width and 0<=box[1]<box[3]<=height):raise ValueError('局部范围超出原图')
        local=[r for r in items if box[0]<=r[1]<box[2] and box[1]<=r[2]<box[3]]
        # Cache by exact pixels and original coordinates, not OCR text or tiny lossy thumbnails.
        view_key=(digest([str(Path(out).resolve()),im.size,box,
            hashlib.sha256(im.crop(box).convert('RGB').tobytes()).hexdigest()]) if preview else None)
    a=(receipt.get('actions') or [{}])[-1]
    result=dict(run=str(Path(out).resolve()),status=receipt.get('status'),seq=seq,frame_ref=ref,
        screenshot=str(p),image_sha256=sha,original_size=[width,height],last_action={k:a[k] for k in ('seq','action','status','error') if k in a},
        evidence='local_ocr',ocr_total=len(local))
    if receipt.get('finished_at'):
        result.update(finished_at=receipt['finished_at'],controller_released=receipt.get('controller_released'),
                      next='宿主已结束；这是历史帧，不可据此发起输入')
    if labels:
        result['targets']=[dict(label=s,matches=[r for r in local if key(r[0])==key(s)]) for s in labels]
    else:result['ocr']=local[:12]
    if preview:
        if seen_view==view_key:
            result.update(view_ref=view_key,visual_status='unchanged_since_reported_seen',source_box=box)
        else:
            result.update(prepare(p,box),view_ref=view_key,visual_status='prepared_not_seen',
                next='用能读取图片的接口打开 preview；仅生成路径不算看过。动作使用原图坐标。')
    return result

def original_point(view,point):
    """Pixel coordinates in the actual exported preview -> original guest coordinates."""
    l,t,r,b=view['source_box'];w,h=view['size'];x,y=point
    if not (0<=x<w and 0<=y<h):raise ValueError('预览坐标在图片之外')
    return [min(r-1,l+int((x+.5)*(r-l)/w)),min(b-1,t+int((y+.5)*(b-t)/h))]

def register(out,raw,result):
    """Carry the exact bytes read by the CLI. Text-only status never creates an image attachment."""
    if 'frame_ref' not in result:return result
    result.update(receipt=str(Path(out).resolve()/'receipt.json'),receipt_sha256=hashlib.sha256(raw).hexdigest())
    if result.get('visual_status')=='prepared_not_seen':
        from tempfile import NamedTemporaryFile
        import os
        packet={k:result[k] for k in ('run','receipt','receipt_sha256','seq','image_sha256','frame_ref','view_ref',
                                        'source_box','original_size','size')}
        data=json.dumps(packet,ensure_ascii=False,sort_keys=True).encode('utf8')
        path=Path(result['preview']).parent/(hashlib.sha256(data).hexdigest()+'.ark-preview.json')
        if not path.is_file() or path.read_bytes()!=data:
            with NamedTemporaryFile(dir=path.parent,delete=False) as f:f.write(data)
            os.replace(f.name,path)
        result['ark_preview_file']=str(path)
    return result
