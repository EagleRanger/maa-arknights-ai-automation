"""Record a real, visually reviewed GUI effect. Never starts MAA or makes purchases."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from daily_event_toolbox_v1 import accept_observed_effect,existing_repairs,existing_store

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',required=True,type=Path);p.add_argument('--step',required=True,type=int)
    p.add_argument('--mode',choices=('effect','already-repaired','already-sold-out','scan-only','infinite-review'),default='effect')
    p.add_argument('--apply',action='store_true',help='scan-only 或 infinite-review：核清原单后落账')
    p.add_argument('--before',type=Path);p.add_argument('--after',type=Path)
    p.add_argument('--effect',type=Path,help='经过实图核对的前后数值、商品及实际支出')
    a=p.parse_args();a.plan.resolve().relative_to((ROOT/'outputs/daily_event_extras').resolve())
    if a.mode in ('scan-only','infinite-review'):
        from event_shop_settlement_v1 import store_index
        from ark_host.cooperation_v1 import read_message
        folder=a.plan.resolve().parent/f'step-{a.step}'
        if (a.effect or a.before or a.after or a.plan.name!='plan.json'
                or store_index(folder,read_message(a.plan))!=a.step):
            p.error('只核唯一商店原图；须先核清前序步骤，不能手填效果')
    if a.mode=='infinite-review':
        from event_infinite_store_v1 import payment,reconcile_pending
        from event_store_review_v1 import report_addendum
        from local_ocr_v6_small_v3 import reader
        result=payment(a.plan.resolve(),a.step)
        if not result:
            with reader() as engine:
                result=reconcile_pending(folder,engine,apply=a.apply)
        if a.apply:
            note=report_addendum(a.plan,a.step)
            if not note:raise ValueError('原单核账结果未通过日报复核')
            result=dict(result,daily_addendum=str(note))
        print(json.dumps(result,ensure_ascii=False))
        raise SystemExit(0)
    if a.mode=='scan-only':
        from starlight_store_close_v1 import scan_only
        from event_store_review_v1 import report_addendum
        from executor_turn_end_v1 import arm
        if (folder/'payment_resolution.json').exists():
            result=scan_only(folder)
        else:
            from local_ocr_v6_small_v2 import reader
            with reader() as engine:
                def ocr(path):
                    rows,_=engine(path)
                    return [(s,int((box[0][0]+box[2][0])/2),int((box[0][1]+box[2][1])/2))
                            for box,s,_ in rows or []]
                result=scan_only(folder,ocr,apply=a.apply)
        if not result:raise SystemExit('no exact zero-debit scan evidence; no further actions')
        if a.apply:
            note=report_addendum(a.plan,a.step)
            if note:
                result=dict(result,daily_addendum=str(note),result_observer_armed=arm(ROOT,result['run_id'],existing=True))
        print(json.dumps(dict(result,apply=a.apply),ensure_ascii=False))
        raise SystemExit(0)
    if a.apply or not a.effect:p.error('需原效果文件；--apply 仅用于 scan-only')
    evidence=json.loads(a.effect.read_text('utf-8-sig'))
    if a.mode=='effect':
        if not a.before or not a.after:p.error('effect needs --before and --after')
        result=accept_observed_effect(a.plan,a.step,a.before,a.after,evidence)
        from event_store_review_v1 import report_addendum
        note=report_addendum(a.plan,a.step)
        if note:
            result=dict(result,daily_addendum=str(note))
            from executor_turn_end_v1 import arm
            source=evidence.get('predecessor_run_id') or a.plan.resolve().parent.name
            arm(ROOT,source,existing=True)
    else:
        result=(existing_repairs if a.mode=='already-repaired' else existing_store)(a.plan,a.step,evidence)
    print(json.dumps(result,ensure_ascii=False))
