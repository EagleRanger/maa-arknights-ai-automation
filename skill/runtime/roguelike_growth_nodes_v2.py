"""Bounded growth-node consumer for graphic roguelike trees (1920x1080)."""
from pathlib import Path
import re
import unicodedata


def budget(value):
    """A spending allowance must name both bounds; nothing is inferred from balance."""
    if (not isinstance(value, dict) or set(value) != {"max_upgrades", "max_points"}
            or any(type(v) is not int or v <= 0 for v in value.values())):
        raise ValueError("growth_budget requires positive max_upgrades and max_points")
    return dict(value)


GRAPH_THEMES = {"Sarkaz", "JieGarden", "BlackFlow"}
ACTION_ZONE = (1450, 945, 1890, 1060)


def upgrade_offer(rows, available, *, theme=None):
    """Only admit a single named node and exact in-panel cost."""
    if type(available) is not int or available <= 0:
        return None
    if any(re.search(r'未解锁|不足|升级任意前置|自动解锁|当前在探索中', str(t)) for t, x, y in rows
           if y >= 900):
        return None
    titles = [str(t).strip() for t, x, y in rows if 225 <= x <= 850 and 949 <= y <= 1002
              and re.search(r'[\u4e00-\u9fff]', str(t))]
    if len(set(titles)) != 1:
        return None
    buttons, costs, price_labels = set(), set(), []
    for label, x, y in rows:
        if not (ACTION_ZONE[0] <= x <= ACTION_ZONE[2] and ACTION_ZONE[1] <= y <= ACTION_ZONE[3]):
            continue
        value = re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(label))).replace('確認升級', '确认升级')
        match = re.fullmatch(r'确认升级(?:[xX×](\d+))?', value)
        if match:
            buttons.add((int(x), int(y)))
            if match[1]:
                costs.add(int(match[1]))
        else:
            match = re.fullmatch(r'[xX×](\d+)', value)
            if match and x >= 1680:
                price_labels.append((int(match[1]), y))
            if theme == "BlackFlow" and 1750 <= x <= 1840 and re.fullmatch(r"[0-9]+", value):
                price_labels.append((int(value), y))
    if len(buttons) != 1:
        return None
    button = next(iter(buttons))
    costs.update(cost for cost, y in price_labels if abs(y - button[1]) <= 15)
    if len(costs) != 1:
        return None
    cost = next(iter(costs))
    if not 0 < cost <= available:
        return None
    return button, cost, titles[0]


def growth_nodes(path, theme, *, topology=False):
    """Rank visible node outlines. A candidate may be inspected, never bought on vision alone."""
    if theme not in GRAPH_THEMES:
        raise ValueError("unsupported growth graph")
    import cv2
    import numpy as np

    raw = cv2.imdecode(np.fromfile(str(Path(path)), dtype=np.uint8), cv2.IMREAD_COLOR)
    image = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY) if raw is not None else None
    if image is None or image.shape != (1080, 1920):
        return []
    if theme == "Sarkaz":
        bright = (image > 192).astype(np.uint8) * 255
        closed = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((4, 4), np.uint8))
        contours, _ = cv2.findContours(closed, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            if 68 <= w <= 178 and 68 <= h <= 178 and .75 <= w / h <= 1.33:
                candidates.append((x + w//2, y + h//2, max(w, h)//2))
    else:
        grey = cv2.GaussianBlur(cv2.resize(image, (960, 540)), (5, 5), 1.2)
        rings = cv2.HoughCircles(grey, cv2.HOUGH_GRADIENT, 1, 55, param1=90,
                                 param2=24, minRadius=31 if topology and theme == "BlackFlow" else 32,
                                 maxRadius=61 if topology and theme == "BlackFlow" else 54)
        candidates = [] if rings is None else np.rint(rings[0] * 2).astype(int).tolist()
    valid = []
    for x, y, radius in candidates:
        if theme=='BlackFlow' and x<365 and y>=585:
            continue  # lower left is the progress overview, not a tree node
        top_visible = topology and theme == "BlackFlow" and 180 <= x <= 1580 and 110 <= y < 147
        if not (175 <= x <= 1850 and 147 <= y <= 930 or top_visible):
            continue  # exclude navigation, counters and cropped edges
        if theme == "BlackFlow" and not 65 <= radius <= (120 if topology else 82):
            continue
        if theme == "JieGarden" and not 85 <= radius <= 103:
            continue  # avoid the smaller coloured/filled symbols
        valid.append((int(x), int(y), int(radius)))
    ordered = sorted(valid, key=lambda p: (p[0], abs(p[1] - 540), p[1]))
    unique = []
    for point in ordered:
        if all((point[0]-x)**2 + (point[1]-y)**2 >= 45**2 for x, y, _ in unique):
            unique.append(point)
    if topology and theme == "BlackFlow":
        return blackflow_frontier(raw, image, unique)
    return [(x, y) for x, y, _ in unique]


def blackflow_frontier(raw, gray, nodes):
    """Use current-frame cyan rings and bright connecting segments to rank probes.

    This is a priority hint, not evidence that a node is unlocked or already paid.
    The live detail and counter checks remain authoritative.
    """
    import math
    import numpy as np

    b, g, r = (raw[:, :, i].astype(np.int16) for i in range(3))
    cyan = (g > 95) & (b > 85) & (g - r > 23) & (b - r > 18)
    def active(p):
        x, y, radius = p
        rings = [(int(x + (radius + d) * math.cos(t)), int(y + (radius + d) * math.sin(t)))
                 for t in np.linspace(0, 2 * math.pi, 40, endpoint=False) for d in (-4, 3, 10)]
        return sum(cyan[yy, xx] for xx, yy in rings if 0 <= xx < 1920 and 0 <= yy < 1080) >= 24

    def connected(a, b):
        x, y, ra = a
        dx, dy, rb = b[0] - x, b[1] - y, b[2]
        length = math.hypot(dx, dy)
        if length <= ra + rb + 35 or length > 820:
            return False
        vx, vy = dx / length, dy / length
        ts = np.linspace(ra + 8, length - rb - 8, 25)
        level = []
        for t in ts:
            xx, yy = int(x + t * vx), int(y + t * vy)
            level.append(gray[max(0, yy-4):yy+5, max(0, xx-4):xx+5].max())
        return sum(v >= 155 for v in level) >= 18

    # The rim is unreliable on top of the coloured route. The central artwork
    # stays gold on uncollected nodes and turns violet/blue after activation.
    anchors,unchecked=[],[]
    for x,y,radius in nodes:
        region=np.s_[y-42:y+30,x-38:x+38]
        blue,green,red=b[region],g[region],r[region]
        purple=np.count_nonzero((blue-red>15)&(blue>68))
        gold=np.count_nonzero((red-blue>18)&(red>75)&(red>green))
        if purple>1100 and purple>gold:
            anchors.append((x,y,radius))
        elif gold>=430 and gold>purple and np.count_nonzero((green-red>16)&(green>90))<390:
            unchecked.append((x,y,radius))
        elif active((x,y,radius)):
            anchors.append((x,y,radius))
    return [(x, y) for x, y, _ in sorted(unchecked, key=lambda p: (
        0 if any(connected(p, a) for a in anchors) else 1,p[0],p[1]))]


def activated(items,title):
    return (any(str(t).strip()==title and 225<=x<=850 and 949<=y<=1002 for t,x,y in items)
            and any(str(t).strip()=='生效中' and 1450<=x<=1890 and 945<=y<=1060 for t,x,y in items)
            and not any('确认升级' in str(t) for t,x,y in items if y>=900))


def verified_growth_effect(theme, before, after, cost, *, active=False):
    if (not after.get('page') or after.get('total')!=before.get('total') or type(cost)!=int
            or any(type(v) is not int for v in (before.get('points'),after.get('points'),
                before.get('progress'),after.get('progress'),after.get('total')))
            or not 0<cost<=before['points'] or after['points']!=before['points']-cost
            or not 0<=before['progress']<after['progress']<=after['total']):
        return False
    change=after['progress']-before['progress']
    if theme!='BlackFlow':return change==1
    # Progress and price are independent: e.g. 颊囊 consumes 3 but advances 2.
    # Keep old receipt-only evidence strict when no active label is available.
    return active is True or change==cost


def verified_blackflow_move(m):
    if m.get('cost_source')=='confirmed_offer' and m.get('points_after') is None:
        proof=m.get('terminal_proof')
        return (m.get('state')=='verified' and m.get('active_verified') is True
                and type(m.get('progress_before')) is int and 0<=m['progress_before']<67
                and m.get('progress_after')==67 and type(m.get('cost')) is int
                and type(m.get('points_before')) is int and 0<m['cost']<=m['points_before']
                and isinstance(proof,list) and len(proof)==2 and all(isinstance(p,str) and p for p in proof)
                and proof[0]!=proof[1] and proof[1]==m.get('screenshot') and bool(m.get('offer')))
    return (m.get('state')=='verified' and bool(m.get('node')) and verified_growth_effect(
        'BlackFlow', dict(points=m.get('points_before'),progress=m.get('progress_before'),total=67),
        dict(page=True,points=m.get('points_after'),progress=m.get('progress_after'),total=67),
        m.get('cost'),active=m.get('active_verified')))


def read_blackflow_digits(app, path):
    """Read the plain-white balance digits independently of the bright icon."""
    recognize = getattr(getattr(app, "_ocr_engine", None), "text_recognizer", None)
    if not callable(recognize):
        return []
    import cv2
    import numpy as np

    raw = cv2.imdecode(np.fromfile(str(Path(path)), dtype=np.uint8), cv2.IMREAD_COLOR)
    if raw is None or raw.shape[:2] != (1080, 1920):
        return []
    roi = raw[24:83, 1709:1794]
    mask = ((roi.min(axis=2) >= 185) & (np.ptp(roi, axis=2) <= 33)).astype(np.uint8)
    mask = cv2.cvtColor((1-mask)*255, cv2.COLOR_GRAY2BGR)
    crop = cv2.resize(mask, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    rows, _ = recognize([crop])
    return [(str(t).strip(), 1752, 54) for t, score in rows if score >= .5 and re.fullmatch(r"[0-9]+", str(t).strip())]


def spend_visible_growth(ui, initial_row, initial_state, read_state, *, max_inspections=12,
                         max_upgrades, max_points, record=None, explore_tree=False, eligible_nodes=None,
                         resume_panel=False,visual=False):
    """Inspect current graph nodes and verify each single upgrade on the same theme."""
    if type(max_upgrades) is not int or max_upgrades <= 0:
        raise ValueError("a bounded positive upgrade count is required")
    if type(max_points) is not int or max_points <= 0:
        raise ValueError("a bounded positive point budget is required")
    points_spent = 0
    if visual:
        if ui.theme!='BlackFlow' or not explore_tree or eligible_nodes is not None or max_points!=initial_state['points']:
            raise ValueError('visual route requires authorized full BlackFlow balance')
        from blackflow_visual_v1 import light_node,selected_offer,shortfall
    opening = initial_row
    stable = initial_state
    upgrades = []
    inspected = set()
    moves = 0
    def candidates_for(row):
        return growth_nodes(row["screenshot"], ui.theme, topology=explore_tree)
    for _ in range(max_inspections):
        if stable["points"] == 0 or stable["progress"] == stable["total"]:
            return {"status": "verified_growth_upgrades", "upgrades": upgrades}
        selected = resume_panel and (selected_offer(opening) is not None if visual else
            upgrade_offer(opening['items'],min(stable['points'],max_points),theme=ui.theme))
        resume_panel=False
        candidates = [] if selected else candidates_for(opening)
        target = next((p for p in candidates if all((p[0]-x)**2 + (p[1]-y)**2 >= 45**2
                                                   for x, y in inspected)), None)
        if not selected and target is None:
            if not explore_tree or moves >= 14 or (not candidates and ui.theme!='BlackFlow'):
                break
            ui.pan_growth()
            moved = ui.capture("growth_pan")
            moved_state = read_state(moved)
            if moved_state != stable:
                raise RuntimeError("growth page or counters changed after pan; preserve current page")
            if candidates and set(candidates_for(moved)) == set(candidates):
                break
            moves += 1
            inspected.clear()
            opening = moved
            continue
        if selected:
            detail=opening
        else:
            inspected.add(target)
            ui.tap(target, "inspect visible growth node")
            detail = ui.capture("growth_node_detail")
        detail_state = read_state(detail)
        if not detail_state["page"] or any(detail_state[k] != stable[k] for k in ("points", "progress")):
            raise RuntimeError("growth counters changed while opening a node; preserve current page")
        if visual:
            price=shortfall(detail,stable['points'])
            if price is not None:
                return dict(status='saving_for_upgrade',remaining=stable['points'],next_price=price,
                            upgrades=upgrades,offer_frame=detail['screenshot'])
            result=light_node(ui,detail,stable,read_state,record,candidates_for(detail))
            if result is not None:
                opening,stable,move=result
                upgrades.append(move)
                inspected.clear()
                if len(upgrades)>=max_upgrades:break
            else:
                opening=detail
                if target is not None:
                    inspected.update((x,y) for x,y in candidates_for(detail)
                                     if abs(x-target[0])<=40 and abs(y-target[1])<=115)
            continue
        offer = upgrade_offer(detail["items"], min(stable["points"], max_points - points_spent), theme=ui.theme)
        if offer is not None and eligible_nodes is not None and offer[2] not in eligible_nodes:
            return {"status": "growth_node_not_in_verified_scope", "upgrades": upgrades,
                    "unverified_node": offer[2], "remaining": stable["points"]}
        if offer is None:
            # Node detail shifts the board. Re-detect coordinates on the new frame.
            # Suppress the selected node at its nearest observed position.
            opening = detail
            relocated = candidates_for(detail)
            match = [(x, y) for x, y in relocated if abs(x-target[0]) <= 40 and abs(y-target[1]) <= 115]
            if len(match) == 1:
                inspected.add(match[0])
            continue
        confirmed = ui.capture("growth_offer_readback")
        confirmation = read_state(confirmed)
        second = upgrade_offer(confirmed["items"], min(stable["points"], max_points - points_spent), theme=ui.theme)
        if (not confirmation["page"] or any(confirmation[k] != stable[k] for k in ("points", "progress"))
                or second is None or second[1:] != offer[1:]
                or any(abs(a-b) > 12 for a, b in zip(second[0], offer[0]))):
            raise RuntimeError("growth offer changed before upgrade; no point submitted")
        button, cost, title = second
        if ui.theme=='BlackFlow' and (stable['total']!=67 or not 0<=stable['progress']<67):
            raise RuntimeError("BlackFlow progress invalid; no point submitted")
        attempt = {"node": title, "cost": cost, "points_before": stable["points"],
                   "progress_before": stable["progress"], "offer": confirmed["screenshot"]}
        if record is not None:
            record(dict(attempt, state="confirmation_pending"))
        ui.tap(button, "confirm verified affordable growth node")
        after = None
        for _ in range(3):
            opening = ui.capture("growth_upgrade_readback")
            after = read_state(opening)
            same_active=activated(opening.get("items",[]),title)
            if verified_growth_effect(ui.theme, stable, after, cost,active=same_active):
                break
        else:
            raise RuntimeError("upgrade effect unverified; do not repeat confirmation")
        upgrades.append({"node": title, "cost": cost, "points_after": after["points"],"active_verified":same_active,
                         "progress_after": after["progress"], "screenshot": opening["screenshot"]})
        opening["growth_upgrade_verified"] = upgrades[-1].copy()
        if record is not None:
            record(dict(attempt, **{k: v for k, v in upgrades[-1].items() if k not in attempt}, state="verified"))
        stable = after
        points_spent += cost
        if ((len(upgrades) >= max_upgrades or points_spent >= max_points)
                and stable["points"] and stable["progress"] < stable["total"]):
            return {"status": "verified_budget_boundary", "upgrades": upgrades,
                    "remaining": stable["points"]}
        inspected.clear()
        if selected:continue
        relocated = candidates_for(opening)
        match = [(x, y) for x, y in relocated if abs(x-target[0]) <= 40 and abs(y-target[1]) <= 115]
        if len(match) == 1:
            inspected.add(match[0])
    if stable["points"] == 0 or stable["progress"] == stable["total"]:
        return {"status": "verified_growth_upgrades", "upgrades": upgrades}
    return {"status": "growth_candidates_unresolved", "upgrades": upgrades, "remaining": stable["points"]}
