"""Permanent progress plug-ins; lifecycle remains exclusively caller-owned."""
from ..core import Result
from ..runtime_session import blocked


def progress(session, inputs, context, previous, operation):
    from permanent_progress_modules_v1 import run, THEMES
    theme = 'Reclamation' if operation == 'reclamation.rewards' else inputs.get('theme')
    if theme not in THEMES:return blocked('请指定已适配的肉鸽主题，未自动切换')
    if operation.startswith('roguelike.') and theme == 'Reclamation':
        return blocked('生息演算领奖使用独立操作')
    action = operation.rsplit('.',1)[-1]
    options = {}
    if 'growth_budget' in inputs:
        if action != 'growth' or theme != 'BlackFlow':
            return blocked('加点预算仅适用于黑流成长专项')
        from roguelike_growth_nodes_v2 import budget
        options['growth_budget'] = budget(inputs['growth_budget'])
    elif action == 'growth' and theme == 'BlackFlow':
        # This is an explicit growth operation; background ProgressCycle still
        # calls the unbudgeted module directly and does not inherit authority.
        options['growth_budget'] = 'available'
    row = run(session.app, theme, action, session.output / f'progress-{session.sequence}-{theme}-{action}', **options)
    evidence = tuple(page['screenshot'] for page in row.get('pages',[]))
    ok = row.get('ok') is True and row.get('home_confirmed_after') is True
    if ok and evidence:return Result('succeeded','进度已核验并返回主题页',evidence,row)
    # Returning to the caller is not leave to start another mutating step.
    # An inspection can only need page recovery; after rewards/growth, do
    # not infer from the exception or the last screenshot that nothing changed.
    next_action=row.get('next') or ('recover_current_page' if action=='inspect' else 'reconcile_effect')
    return Result('partial','进度未闭环；保留原图交执行方，不重复操作',evidence,dict(row,next=next_action))
