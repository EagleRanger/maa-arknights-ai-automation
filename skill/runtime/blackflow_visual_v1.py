"""BlackFlow tree only: linked dim node -> lit action control -> activated artwork."""
from pathlib import Path
import cv2
import numpy as np


def image(path):
    p=Path(path)
    if not p.is_file():return None
    im=cv2.imdecode(np.fromfile(str(p),np.uint8),cv2.IMREAD_COLOR)
    return im if im is not None and im.shape==(1080,1920,3) else None


def button_lit(im):
    if im is None:return False
    panel=im[977:1042,1465:1880].min(axis=2)>148
    # Two bright end caps around a dark centre. Neither a locked nor active
    # node has these. Never treat an arbitrary white region as a button.
    return bool(panel[:,:55].mean()>.56 and panel[:,-50:].mean()>.29 and
                panel[:,130:218].mean()<.35 and .14<panel.mean()<.38)


def activated_at(before,after,candidates):
    if not button_lit(before) or after is None or button_lit(after):return None
    changed=[]
    for x,y in candidates:
        if not (165<x<1780 and 100<y<865):continue
        region=np.s_[y-42:y+30,x-38:x+38]
        b,g,r=cv2.split(before[region].astype(np.int16))
        B,G,R=cv2.split(after[region].astype(np.int16))
        was_gray=np.count_nonzero((r-b>18)&(r>75)&(r>g))
        now_lit=np.count_nonzero((B-R>15)&(B>68))
        rim=after[y-70:y+70,x-70:x+70].astype(np.int16)
        sparks=(rim.min(axis=2)>185).sum()
        turned=now_lit>=950 and now_lit>np.count_nonzero((b-r>15)&(b>68))+650
        if was_gray>=430 and (turned or (now_lit>=330 and sparks>=130 and
                              np.count_nonzero((R-B>18)&(R>75)&(R>G))<was_gray*.25)):
            changed.append((x,y))
    return changed[0] if len(changed)==1 else None


def selected_offer(row):
    """An active visual button only on the verified tree, never on locked or unaffordable details."""
    if any(any(k in str(t) for k in ('不足','未解锁','自动解锁','已生效','生效中')) for t,x,y in row['items'] if y>=900):
        return None
    frame=image(row['screenshot'])
    if not button_lit(frame):return None
    # The red price when supplies run out is not an actionable button.
    b,g,r=cv2.split(frame[967:1055,1740:1860].astype(np.int16))
    if np.count_nonzero((r>150)&(r-g>65)&(r-b>65))>45:return None
    return frame


def optional_name(items):
    return next((str(t) for t,x,y in items if 225<=x<=850 and 949<=y<=1002),'未读名称')


def shortfall(row,points):
    """An unlit, unlocked upgrade with an explicit price, never a missing label."""
    import re,unicodedata
    if type(points)!=int or points<0:return None
    labels=[(unicodedata.normalize('NFKC',str(t)).replace(' ',''),x,y)
            for t,x,y in row['items'] if 1450<=x<=1890 and 945<=y<=1060]
    buttons=[y for t,x,y in labels if t=='确认升级']
    if len(buttons)!=1 or any('未解锁' in t or '生效中' in t for t,x,y in labels):return None
    prices={int(m[1]) for t,x,y in labels if 1690<=x<=1850 and abs(y-buttons[0])<16
            and (m:=re.fullmatch('[xX×]?(\\d+)',t))}
    if len(prices)!=1 or min(prices)<=points:return None
    frame=image(row['screenshot'])
    return min(prices) if frame is not None and not button_lit(frame) else None


def light_node(ui,detail,stable,read_state,record,candidates):
    before=selected_offer(detail)
    if before is None or not candidates:return None
    attempt=dict(node=optional_name(detail['items']),offer=detail['screenshot'],
                 points_before=stable['points'],progress_before=stable['progress'],visual=True)
    if record:record(dict(attempt,state='confirmation_pending'))
    ui.tap((1591,1009),'confirm illuminated BlackFlow node')
    full=None
    for _ in range(3):
        row=ui.capture('growth_upgrade_readback')
        state=read_state(row)
        if not state.get('page') or state.get('total')!=67:continue
        node=activated_at(before,image(row['screenshot']),candidates)
        if node is None:continue
        if state.get('terminal_badge') and state['progress']==67 and stable['progress']<67:
            # Never synthesize a zero balance or charge a second time. Only the
            # already-approved price is available after the final activation.
            if not any(str(t).strip()=='生效中' and x>1450 and y>940 for t,x,y in row['items']):continue
            from roguelike_growth_nodes_v2 import upgrade_offer
            offer=upgrade_offer(detail['items'],stable['points'],theme='BlackFlow')
            if not offer:continue
            if not full or full[0]!=node:
                full=(node,row['screenshot'])
                continue
            if full[1]==row['screenshot']:continue
            cost=offer[1]
            move=dict(attempt,state='verified',cost=cost,point=list(node),active_verified=True,
                      points_after=None,progress_after=67,terminal_proof=[full[1],row['screenshot']],
                      cost_source='confirmed_offer',screenshot=row['screenshot'])
            if record:record(move)
            return row,state,move
        cost=stable['points']-state['points'] if type(state.get('points')) is int else None
        if cost is not None and cost<=0:continue
        if state['progress']<=stable['progress']:continue
        if cost is None:continue
        move=dict(attempt,state='verified',cost=cost,point=list(node),active_verified=True,
                  points_after=state['points'],progress_after=state['progress'],screenshot=row['screenshot'])
        if record:record(move)
        return row,state,move
    raise RuntimeError('node activation unverified; read back only, never re-submit')
