"""Local navigation library. Only the caller owns input and page verification.

The tree is for discovery, not a click script. Unknown config, an unverified
route or a previous failed edge selects the original route. Never authorize
a game action from JSON, an upstream task name or a title alone.
"""
from functools import lru_cache
from pathlib import Path
import json
import os
from unittest.mock import patch

TREE=Path(__file__).with_name('navigation_tree_v1.json')
# Adding a fast edge requires a corresponding consumer and a landing test.
HANDLERS={
    'terminal_present': ('terminal','terminal','already'),
    'quick_terminal': ('quick','terminal','shortcut'),
    'terminal_home': ('terminal','home','back'),
    'base_trust': ('base_panel','base','continue'),
}


def validate(data):
    if data['schema']!=1:raise ValueError('navigation schema changed')
    nodes={n[0]:n for n in data['nodes']}
    if len(nodes)!=len(data['nodes']) or nodes['home'][2]!='root':
        raise ValueError('invalid navigation root or duplicate id')
    for key,parent,kind,title,note in data['nodes']:
        if kind not in data['kinds'] or not key or not title or not note:
            raise ValueError('incomplete page')
        path={key}
        while parent is not None:
            if parent not in nodes or parent in path:raise ValueError('broken directory path: '+str(key))
            path.add(parent)
            parent=nodes[parent][1]
    for q in data['quick_targets']:
        if nodes[q['node']][1]!='quick' or q['target'] not in nodes:
            raise ValueError('unknown shortcut')
    for source,target in data.get('aliases',{}).items():
        if nodes[source][2] not in ('shortcut','temporary') or target not in nodes:
            raise ValueError('invalid conditional link')
    routes={}
    for r in data['routes']:
        key=r['id']
        if (key in routes or r['source'] not in nodes or r['target'] not in nodes
                or HANDLERS.get(key)!=(r['source'],r['target'],r['strategy'])
                or type(r['enabled']) is not bool or r['on_error']!='legacy_if_safe'
                or nodes[r['target']][2] not in ('root','stable')):
            raise ValueError('unsupported navigation edge: '+str(key))
        routes[key]=r
    return nodes,routes


@lru_cache(maxsize=1)
def catalog():
    return validate(json.loads(TREE.read_text(encoding='utf-8-sig')))


def lineage(target):
    nodes,_=catalog()
    path=[]
    while target is not None:
        path.append(target)
        target=nodes[target][1]
    return path[::-1]


def plan(source,target):
    """Directory lookup, never an account, queue or input approval."""
    nodes,routes=catalog()
    branch=lineage(target)
    kinds=[nodes[v][2] for v in branch]
    state=nodes[source][2]
    if state in ('barrier','unverified') or any(k in ('barrier','unverified') for k in kinds):
        method='observe_only'
    elif source==target:
        method='verify_current'
    elif any(k in ('temporary','shortcut') for k in kinds):
        method='match_live_entry'
    else:
        method='original_route'
    return dict(source=source,target=target,category=nodes[target][2],parents=branch,
                fallback='verify_home_then_original' if method!='observe_only' else 'hold',
                method=method,game_actions=0,
                candidates=[k for k,r in routes.items() if r['enabled']
                            and _mode_allows(k) and r['source']==source and r['target']==target])

def _record(app):
    return app._RUN_SUMMARY.setdefault('navigation_routes',dict(disabled=[],events=[]))


def _mode_allows(name):
    if os.getenv('ARK_NAVIGATION_MODE','auto').lower()!='auto':return False
    return name not in os.getenv('ARK_NAVIGATION_DISABLE','').replace(' ','').split(',')


def enabled(app,name):
    """Switch off individual shortcuts or select the accepted legacy route."""
    if not _mode_allows(name):return False
    if not isinstance(getattr(app,'_RUN_SUMMARY',None),dict):return False
    current=app._RUN_SUMMARY.get('navigation_routes') or {}
    if name in current.get('disabled',[]):return False
    try:
        return catalog()[1].get(name,{}).get('enabled') is True
    except (OSError,TypeError,ValueError,AttributeError,KeyError,IndexError):
        return False


def record(app,name,outcome,detail=''):
    state=_record(app)
    if outcome in ('fallback','held') and name not in state['disabled']:
        state['disabled'].append(name)
    state['events'].append(dict(route=name,status=outcome,reason=detail))


def terminal_overview(rows):
    """Require the two headings and the selected bottom tab, not a chapter or menu."""
    attention = todo = selected = False
    for text,x,y in rows:
        label = ''.join(str(text).split()).upper().replace('終端','终端')
        if any(k in label for k in ('首页','首頁','确认','确定','取消','获得物资','领取','开始行动',
                                    '网络异常','正在连接','活动公告','系统公告','签到','理智恢复','前往章节')):
            return False
        if label == '终端' and 30 <= x <= 250 and 940 <= y <= 1079:
            selected = True
        if 75 <= y <= 185:
            if label == 'ATTENTION' and 755 <= x <= 1030:
                attention = True
            if label.replace('-', '') == 'TODOLIST' and 1370 <= x <= 1710:
                todo = True
    return attention and todo and selected


def _can_navigate(app):
    return (bool(getattr(app,'_RUN_MUTEX_HANDLE',None))
            and callable(getattr(app,'_maa_task_queue_running',None))
            and app._maa_task_queue_running() is False)


def masked_directory(rows):
    """A menu or the terminal can be readable behind a transaction dialog."""
    names={''.join(str(t).split()).upper() for t,x,y in rows}
    directory=({'首页','终端'}<=names or 'TO-DOLIST' in names or 'TODOLIST' in names)
    return directory and any(w in t for w in ('确认','确定','取消','是否','一键领取','获得物资',
                    '网络异常','正在连接','暂停任务','恢复理智','理智恢复') for t in names)


def _quick_terminal(rows):
    """The shortcut overlays battle text. Only accept the actual top menu row."""
    hits=[]
    home=base=other=False
    for t,x,y in rows:
        label=''.join(str(t).split())
        if any(k in label for k in ('确认','确定','是否','取消','获得物资','一键领取','网络异常','正在连接','暂停任务')):
            return None
        if label=='终端' and 680<x<905 and 90<y<222:hits.append((x,y))
        if label=='首页' and 40<x<235 and 290<y<450:home=True
        if label=='基建' and 920<x<1130 and 90<y<222:base=True
        if label in ('公开招募','采购中心') and x>1300 and 285<y<450:other=True
    return hits[0] if len(hits)==1 and home and base and other else None


def go_terminal(app,original,read_once,observe_rows,home_test):
    """Stop *before* the legacy home selection, never change its success contract."""
    class AtMenu(Exception):
        pass
    class LostOwner(Exception):
        pass
    owner=getattr(app,'_RUN_MUTEX_HANDLE',None)
    summary=getattr(app,'_RUN_SUMMARY',None)
    def ready():
        return (owner==getattr(app,'_RUN_MUTEX_HANDLE',None)
                and summary is getattr(app,'_RUN_SUMMARY',None) and _can_navigate(app))
    if not ready():return False
    allow_menu=enabled(app,'quick_terminal')
    allow_present=enabled(app,'terminal_present')
    state=app.get_state
    raw_ocr=app.ocr
    def check_ocr(*a,**kw):
        rows=raw_ocr(*a,**kw)
        if rows and masked_directory(rows):
            raise LostOwner
        return rows
    first=True
    watching=True
    def observe():
        nonlocal first,watching
        if not watching or not (allow_menu or allow_present):return state()
        kind,rows=observe_rows(app,state)
        if not ready():raise LostOwner
        initial,first=first,False
        # A home, unrelated map or unknown start stays entirely on the legacy route.
        # Only follow a verified weekly page through its original reward steps.
        watching=(kind=='annihilation_page' or
                  (not initial and kind in ('annihilation_reward_overlay','reward')))
        point=_quick_terminal(rows) if kind=='quick_nav_overlay' else None
        if (point and allow_menu) or (initial and allow_present and kind=='terminal_list' and terminal_overview(rows)):
            # No input here. If an old adapter catches the signal, it cannot
            # repeat a tap; the original reward/settlement loop remains owner.
            raise AtMenu(kind,point,app._frame_pipeline.generation)
        return kind
    try:
        # Both consumers run here, including the receiver's direct OCR
        # early-return which does not go through get_state().
        with patch.object(app,'ocr',check_ocr),patch.object(app,'get_state',observe):
            return original()
    except AtMenu as signal:
        previous,position,generation=signal.args
    except LostOwner:
        return False
    name='quick_terminal' if position else 'terminal_present'
    def hold(reason):
        record(app,name,'held',reason)
        return False

    # No action may depend on a pre-finally frame or a previous owner.
    kind,rows=observe_rows(app,read_once)
    if not ready() or masked_directory(rows) or previous!=kind or generation!=app._frame_pipeline.generation:
        return hold('source_changed')
    if kind=='terminal_list' and terminal_overview(rows):
        record(app,name,'verified','already_present')
        return True
    point=_quick_terminal(rows) if kind=='quick_nav_overlay' else None
    if not point or any(abs(a-b)>24 for a,b in zip(point,position)):
        return hold('menu_changed')
    if app.tap(*point) is False:return hold('input_result_unknown')
    for _ in range(3):
        app.wait(1.5)
        kind,rows=observe_rows(app,read_once)
        if not ready():return hold('ownership_changed')
        if masked_directory(rows):return hold('overlay')
        if kind=='terminal_list' and terminal_overview(rows):
            record(app,name,'verified','shortcut')
            app.log('[终端直达] 快捷导航 → 已核终端，不经首页')
            return True
    # Never return success merely because the shortcut was clicked. If the
    # same menu or a proven home is still open, retry the original *route*
    # once, not the shortcut. A stray modal or unknown destination stays put.
    if ((kind=='main_menu' and home_test(rows)) or
            (kind=='quick_nav_overlay' and _quick_terminal(rows)==point)):
        record(app,name,'fallback','known_page_after_shortcut')
        try:
            with patch.object(app,'ocr',check_ocr):
                return original()
        except LostOwner:
            return False
    return hold('target_unverified')


def home_from_terminal(app,original,read_once,observe_rows,home_test):
    if not _can_navigate(app):return False
    owner=app._RUN_MUTEX_HANDLE
    summary=app._RUN_SUMMARY
    if app.back() is False:
        record(app,'terminal_home','held','input_result_unknown')
        return False
    app.wait(2)
    arrived,fresh=observe_rows(app,read_once)
    if not _can_navigate(app) or owner!=app._RUN_MUTEX_HANDLE or app._RUN_SUMMARY is not summary:
        return False
    if arrived=='main_menu' and home_test(fresh):
        app.log('[终端直返] 单次返回后已核首页')
        record(app,'terminal_home','verified','back')
        return True
    record(app,'terminal_home','fallback','home_not_confirmed')
    return original()


def main():
    import argparse
    parser=argparse.ArgumentParser(description='只读：查导航目录、入口与原路；不会打开游戏')
    parser.add_argument('--source',default='home')
    parser.add_argument('--target')
    parser.add_argument('--maa-resource',type=Path)
    parser.add_argument('--overlay',type=Path,action='append',default=[])
    args=parser.parse_args()
    if args.maa_resource:
        from maa_navigation_resources_v1 import navigation_index
        value=navigation_index(args.maa_resource,overlays=args.overlay)
    elif args.target:
        try:value=plan(args.source,args.target)
        except KeyError as e:parser.error('未登记页面：'+str(e))
    else:
        nodes,routes=catalog()
        value=dict(game_actions=0,pages=list(nodes.values()),routes=list(routes.values()))
    print(json.dumps(value,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
