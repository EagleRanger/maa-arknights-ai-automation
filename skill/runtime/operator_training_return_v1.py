"""Return from the native training skill detail without touching the training."""
from contextlib import contextmanager
from unittest.mock import patch
import operator_training_v1 as native
from operator_home_labels_v1 import is_home


def is_training_detail(rows):
    left = ''.join(str(t).replace(' ', '') for t, x, y in rows if x < 550)
    skills = ''.join(str(t).replace(' ', '') for t, x, y in rows if x > 700)
    return ('训练中' in left and '协助者' in left
            and ('自动回复' in skills or '自動回復' in skills)
            and ('专精' in left or '專精' in left))


def dossier_rail(rows):
    """Four evenly spaced dossier tabs and both credit strips; appearance of the operator's skin is irrelevant."""
    from scan_retry_v1 import norm
    marks=[y for t,x,y in rows if 1200<x<1285 and norm(t) in ('+','十')]
    return (sum(any(abs(y-anchor)<38 for y in marks) for anchor in (292,526,760,992))>=3
        and any(30<x<570 and 983<y<1065 and str(t).strip() not in ('+','十') for t,x,y in rows)
        and any(565<x<900 and 983<y<1065 and str(t).strip() not in ('+','十') for t,x,y in rows)
        and any(0<x<850 and 745<y<845 and len(str(t))>=2 and
                any(c.isascii() and c.isalpha() for c in str(t)) for t,x,y in rows))


def return_page(rows):
    """Only known foreground layouts; never confirm a selection on the way out."""
    from scan_retry_v1 import roster_grid,norm
    def at(words,l,t,r,b):
        return any(l<x<r and t<y<b and norm(s) in words for s,x,y in rows)
    if (at({'使用药剂恢复'},900,62,1450,250) and at({'使用至纯源石恢复'},1460,62,1918,250)
            and at({'清空选择'},1540,475,1918,690)
            and any('是否花费以上理智合剂提升' in norm(t) for t,x,y in rows if 950<x<1880 and 684<y<817)):
        return 'medicine_preview'  # Android Back only, never the payment check
    # These are full-screen previews with the normal top-left back arrow. Never
    # tap either confirmation; do not mistake a central confirmation modal for a preview.
    modal=any(450<x<1460 and 250<y<790 and any(s in norm(t) for s in ('是否','确认','取消','获得物资')) for t,x,y in rows)
    if not modal:
        if (at({'悖论模拟','悖論模擬'},1500,65,1908,190) and at({'开始模拟','開始模擬'},1510,880,1918,1060)
                and any(norm(t) in ('可开始模拟作战','已完成模拟作战','已完成模擬作戰','可開始模擬作戰')
                        for t,x,y in rows if 0<x<800 and 918<y<1068)):
            return 'paradox_detail'
        # Upgrade quotes (1→2 / 2→3) have stat comparison panels instead
        # of the two unlock missions. For return only, use their fixed layout
        # and trusted footer together; never touch the blue confirmation.
        import re
        footer=''.join(norm(t) for t,x,y in sorted(rows,key=lambda v:v[1]) if 1100<x<1895 and 805<y<948)
        ratios={int(x)//90 for t,x,y in rows if 65<x<1160 and 976<y<1068 and
                re.fullmatch(r'\d+/\d+',norm(t))}
        if (at({'基础数值'},555,145,1020,315) and at({'基础数值'},1160,145,1590,315)
                and at({'信赖值'},55,874,245,1003) and len(ratios)>=3 and
                '确认将' in footer and re.search(r'升至[23]级',footer)):
            return 'module_requirements'
        # A material shortcut is a workshop page even when its operator slot is
        # empty. Leave via the normal Back, never the yellow Start button.
        if (any(550<x<990 and 0<y<115 and str(t).startswith('加工站') for t,x,y in rows)
                and at({'FORMULA'},360,170,590,265) and at({'加工份数'},1480,590,1840,680)
                and at({'开始加工'},1430,880,1900,1050)):
            return 'workshop_formula'
        if (at({'目标等级'},500,560,840,705) and at({'TARGET'},1480,395,1790,550)
                and (at({'提升等级'},1550,805,1918,1028) or
                     at({'取消'},1640,565,1915,688) and at({'确定'},1640,690,1915,790))):
            return 'level_preview'
        if (at({'精英阶段'},90,580,420,810) and at({'精英阶段'},1020,580,1370,810)
                and any('是否晋升' in norm(t) for t,x,y in rows if 1220<x<1760 and 785<y<950)):
            return 'promotion_preview'
        import re
        branch_y=[y for t,x,y in rows if 1220<x<1470 and
                  re.fullmatch(r'[A-Z0-9]{2,6}[XYDΔ]',norm(t).replace('-',''))]
        two_cards=any(360<abs(y-z)<560 for y in branch_y for z in branch_y)
        # The right rail scrolls independently; the original badge can be
        # above the viewport. The fixed left stat/trait panel does not move.
        left=sum((at({'基础数值'},0,80,350,248),at({'特性'},0,365,245,530),
                  at({'天赋'},0,525,245,997),at({'法术抗性','防御','再部署'},0,150,630,405)))
        right={v for s,x,y in rows if 1150<x<1910 and 35<y<1070 for v in
               ('基础数值变化','分支特性更新','天赋迭代','基础证章') if v in norm(s)}
        if left>=2 and len(right)>=2:return 'module_management'
        if (at({'基础数值'},0,80,350,248) and at({'特性'},0,365,245,530)
                and at({'天赋'},0,525,245,997) and (at({'ORIGINAL'},1210,250,1440,422) or two_cards)
                and at({'基础数值变化','分支特性更新'},1430,690,1860,875)):
            return 'module_management'
        if (any('预览STAGE' in norm(t) and '效果' in norm(t) for t,x,y in rows if 1450<x<1900 and 80<y<218)
                and at({'任务','任务已完成'},235,160,800,425) and at({'任务','任务已完成'},235,445,800,705)
                and any(('是否解锁' in norm(t) or '确认将' in norm(t)) for t,x,y in rows if 1130<x<1895 and 790<y<944)):
            return 'module_requirements'
    if any(480<x<1500 and 210<y<900 and any(s in norm(t) for s in
            ('是否','确认','取消','资源不足','获得物资')) for t,x,y in rows):return None
    if is_training_detail(rows):return 'training_detail'
    if dossier_rail(rows):return 'dossier'
    if roster_grid(rows):return 'roster'
    # Paradox cards replace ordinary module tags with status labels. Two
    # rows of cards under the roster header suffice even when names are hidden.
    from paradox_simulation_v1 import sorted_roster
    sort=sorted_roster(rows)
    if sort and not sort['drawer'] and at({'稀有度'},1360,0,1550,100):
        def card_row(y):
            labels={x for t,x,v in rows if abs(v-y)<35 and 28<x<1906 and
                    norm(t).lstrip('0O口○〇') in ('未通过','已通过','未解锁')}
            return len(labels)>=2 and max(labels)-min(labels)>170
        if card_row(550) and card_row(1026):return 'roster'
    # A Back from a specific Paradox may first open the character's dossier,
    # not their development profile. Use role, file tabs and credits jointly.
    roles={'VANGUARD','GUARD','DEFENDER','SNIPER','CASTER','MEDIC','SUPPORTER','SPECIALIST'}
    if (at(roles,0,595,500,710) and any(0<x<640 and 735<y<850 and
        any(c.isascii() and c.isalpha() for c in str(t)) for t,x,y in rows)
        and any(0<x<640 and 825<y<940 and any('\u3400'<=c<='\u9fff' for c in str(t)) for t,x,y in rows)
        and len({int(y)//90 for t,x,y in rows if 1190<x<1280 and 145<y<1020
                 and norm(t) in ('+','十')})>=2
        and any(40<x<530 and 985<y<1065 for t,x,y in rows)
        and any(550<x<915 and 985<y<1065 for t,x,y in rows)):return 'dossier'
    if (at({'属性'},0,330,180,440) and at({'精英化'},1350,315,1650,465)
            and at({'信赖值'},0,555,230,690) and (
                at({'管理+','管理十','管理'},1670,790,1910,935)
                or (at({'模组','模組'},1660,760,1910,915) and at({'潜能','潛能'},1680,310,1915,470)
                    and any(norm(t) in ('专精','專精','RANK7') for t,x,y in rows if 1660<x<1910 and 500<y<650)))):
        return 'profile'
    if (at({'等级'},1170,10,1380,90) and at({'稀有度'},1360,10,1510,90)
            and at({'信赖值'},1500,10,1700,90) and at({'攻击范围'},0,360,250,465)
            and at({'技能'},0,465,275,555) and at({'分支+','分支十'},275,465,555,555)
            and at({'确认'},1560,951,1870,1078)):
        return 'picker'
    return None


def return_home(app, original):
    path = app.shot('training_return_boundary')
    rows = app.ocr(path)
    if is_home(rows):
        return app._maa_task_queue_running() is False
    def fallback():
        # An unfamiliar layer can still use the ordinary navigation helpers;
        # if they ask for AI, keep the identity of the operation that owns it.
        hold=getattr(app,'_startup_ai_wait',None)
        if not callable(hold):return original()
        def wait(reason,verify):
            if reason=='navigation_ocr_unverified_preserve_scene':
                reason='training_return_home_unverified_preserve_scene'
            return hold(reason,verify)
        with patch.object(app,'_startup_ai_wait',wait):return original()
    page=return_page(rows)
    if not page:
        return fallback()
    if app._maa_task_queue_running() is not False:
        return False
    evidence = [str(path)]
    stalled=0
    for _ in range(8):
        if app._maa_task_queue_running() is not False:return False
        if page in ('training_detail','medicine_preview','paradox_detail'):app.back()
        else:app.tap(*app.POS_BACK)  # in-game top-left Back; NOT picker confirmation
        app.wait(1)
        path = app.shot('training_return_after_back')
        rows = app.ocr(path)
        evidence.append(str(path))
        if not rows or all(str(t).strip().lower() in ('loading','加载中','…','...') for t,_,_ in rows):
            app.wait(.6)
            path=app.shot('training_return_settled')
            rows=app.ocr(path);evidence.append(str(path))
        if is_home(rows):
            ok = True
            break
        previous,page=page,return_page(rows)
        stalled=stalled+1 if page==previous else 0
        if stalled>=3:
            ok=False
            break
        if not page:
            ok = fallback() is True
            break
    else:
        ok = False
    record = dict(status='home_verified' if ok else 'waiting_for_ai',
                  evidence=evidence, training_replaced=False)
    app._RUN_SUMMARY['operator_training_return'] = record
    if ok:
        return True
    wait = getattr(app, '_startup_ai_wait', None)
    if not callable(wait):
        raise RuntimeError('training return requires existing AI recovery seam')
    def probe():
        p = app.shot('training_return_ai_recheck')
        return dict(ok=is_home(app.ocr(p)) and app._maa_task_queue_running() is False,
                    read_only=True, evidence=[str(p)], state='training_return_home')
    wait('training_return_home_unverified_preserve_scene', probe)
    checked = probe()
    record.update(status='home_verified_after_ai' if checked['ok'] else 'waiting_for_ai',
                  recheck=checked)
    return checked['ok']


@contextmanager
def operator_scope(app):
    """Reuse the same return path for Box, module and level-preview navigation."""
    original=app.goto_main_menu
    if getattr(original,'_operator_domain_home',False) is True:
        yield
        return
    def home():return return_home(app,original)
    home._operator_domain_home=True
    with patch.object(app,'goto_main_menu',home):yield


@contextmanager
def boundary(app):
    original_one = native._service_one
    def one(*args, **kwargs):
        original_home = app.goto_main_menu
        with patch.object(app, 'goto_main_menu', lambda: return_home(app, original_home)):
            return original_one(*args, **kwargs)
    with patch.object(native, '_service_one', one):
        yield
