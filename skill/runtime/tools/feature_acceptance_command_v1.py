import argparse
import json
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from feature_acceptance_transport_v1 import submit,ACTIONS

def main():
    from feature_frame_brief_v1 import brief,original_point,register
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--action',choices=sorted(ACTIONS|{'status','preview'}),required=True)
    p.add_argument('--point',nargs=2,type=int);p.add_argument('--start',nargs=2,type=int);p.add_argument('--end',nargs=2,type=int)
    p.add_argument('--job');p.add_argument('--service');p.add_argument('--reason');p.add_argument('--wait',type=float)
    p.add_argument('--label',action='append');p.add_argument('--crop',type=int,nargs=4);p.add_argument('--frame-ref')
    p.add_argument('--preview-point',type=int,nargs=2);p.add_argument('--view-ref')
    p.add_argument('--seen-view',help='仅传已经实际读过图片的 view_ref');p.add_argument('--wait-result',type=float,default=8)
    args=p.parse_args()
    out=(ROOT/args.output).resolve();out.relative_to(ROOT/'outputs')
    def read():return json.loads((out/'receipt.json').read_bytes())
    if args.action in {'status','preview'}:
        raw=(out/'receipt.json').read_bytes()
        result=register(out,raw,brief(out,json.loads(raw),label=args.label,crop=args.crop,preview=args.action=='preview',
                                      seen_view=args.seen_view,expected=args.frame_ref))
    else:
        if args.action in ('tap','swipe') and not args.frame_ref:p.error('坐标动作须携带据以定位的 --frame-ref；先读 --action status，无需重截图')
        if args.preview_point is not None:
            if args.action!='tap' or args.point is not None or not args.view_ref:p.error('预览点只用于 tap，须给 --view-ref，不能混用 --point')
            v=brief(out,read(),expected=args.frame_ref,crop=args.crop,preview=True)
            if v['view_ref']!=args.view_ref:p.error('预览范围或内容已变化，不提交')
            args.point=original_point(v,args.preview_point)
        if not 0<=args.wait_result<=300:p.error('--wait-result must be 0..300 seconds')
        data={k:v for k,v in vars(args).items() if k in ('action','point','start','end','job','service','reason','wait','frame_ref') and v is not None}
        if args.preview_point is not None:
            data['coordinate_source']=dict(view_ref=v['view_ref'],preview_point=args.preview_point,
                                           source_box=v['source_box'],preview_size=v['size'])
        path=submit(out,data);posted=json.loads(path.read_bytes());result={'command':str(path),'status':'queued'}
        until=time.monotonic()+args.wait_result
        while time.monotonic()<until:
            ack=path.with_suffix('.ack.json')
            if ack.is_file():
                try:transport=json.loads(ack.read_bytes())
                except ValueError:time.sleep(.15);continue
                if transport.get('status') in ('returned','rejected'):
                    receipt=read()
                    action=next((a for a in reversed(receipt.get('actions',[])) if 'seq' in posted and
                                 all(a.get(k)==v for k,v in posted.items())),{})
                    result.update(transport=transport,status=('rejected' if transport['status']=='rejected' else
                            action.get('status','returned_check_receipt')),latest=brief(out,receipt,label=args.label))
                    if action.get('error'):result['error']=str(action['error'])[:240]
                    break
            time.sleep(.2)
        if args.wait_result and result['status']=='queued':result.update(status='pending_read_status_do_not_retry')
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
