"""Record a real, visually reviewed GUI effect. Never starts MAA or makes purchases."""
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from daily_event_toolbox_v1 import accept_observed_effect,existing_repairs,existing_store

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',required=True,type=Path);p.add_argument('--step',required=True,type=int)
    p.add_argument('--mode',choices=('effect','already-repaired','already-sold-out'),default='effect')
    p.add_argument('--before',type=Path);p.add_argument('--after',type=Path)
    p.add_argument('--effect',required=True,type=Path,help='经过实图核对的前后数值、商品及实际支出')
    a=p.parse_args();a.plan.resolve().relative_to((ROOT/'outputs/daily_event_extras').resolve())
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
