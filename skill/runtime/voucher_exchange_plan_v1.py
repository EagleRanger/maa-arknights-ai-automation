"""Monthly planning and exact shortage handoff; never fall back to an omnibus shopping task."""
from contextlib import contextmanager
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from unittest.mock import patch

CN=timezone(timedelta(hours=8))
COSTS=(10,18,40,70,120)
PULLS=(1,2,5,10,20)
POLICY=Path('runtime_state/voucher_exchange_policy.json')
OBSERVATION=Path('runtime_state/voucher_exchange_observation.json')

# Only freely held material-shop currencies; never use a live limited banner
# contract, pulls, or originium as a substitute for the permanent model.
MATERIAL_SHOPS={'green':('4005','资质凭证','资质凭证区'),'param':('EPGS_COIN','寻访参数模型','寻访参数模型交换所'),
                'red':('4006','采购凭证','采购凭证区'),'yellow':('4004','高级凭证','高级凭证区')}

# Planning only: observing a UI row never authorizes paying with another currency.
GUI_TOOLS={
    'event':('活动商店','当期活动代币','先领已达成任务；核活动、余额、有限库存、价格与黑名单，到账再记兑换'),
    'green':('绿票商店','资质凭证','按本账号阶段和清单；不继承发布者的一阶段全买偏好'),
    'yellow':('黄票商店','高级凭证','按本账号保留额；整套寻访券须够剩余全套，干员仅按点名'),
    'reclamation':('生息演算商店','本期生息玩法对应货币','核实主题、商品表与预算；不为兑奖另开刷分或重置存档'),
    'potential':('自动提升潜能','干员信物','不是领奖；仅本人授权范围，未授权不得使用通用信物'),
    'stronghold':('卫戍协议 → 功勋兑换处','卫戍认证','不是通用活动商店；免费已达成奖励 → 获授权才按有限库存兑 → 再领累计消费奖励')}


def gui_plan(feature):
    keys=list(GUI_TOOLS) if feature=='all' else [feature]
    if any(k not in GUI_TOOLS for k in keys):raise ValueError('未知 MAA 小工具')
    return dict(status='plan_only',game_actions=0,spending_submitted=False,tools=[
        dict(id=k,entry=GUI_TOOLS[k][0],currency=GUI_TOOLS[k][1],rule=GUI_TOOLS[k][2],
             auto_execute=False) for k in keys])


def _shop_image(path):
    import hashlib
    from PIL import Image
    try:
        p=Path(path)
        if not 0<p.stat().st_size<=16*1024*1024:return None
        with Image.open(p) as im:
            if im.format not in ('PNG','JPEG') or min(im.size)<180:return None
            im.verify()
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except (TypeError,OSError,ValueError):return None


def material_options(root,identity,shortages,*,balances=None):
    """Route confirmed shortages after synthesis. Stock/offers must be re-read by the shop adapter."""
    policy_path=Path(root)/POLICY
    try:policy=json.loads(policy_path.read_text('utf-8-sig')) if policy_path.is_file() else {}
    except (ValueError,OSError):policy={}
    if not isinstance(policy,dict) or not identity or policy.get('account')!=identity:policy={}
    routes=policy.get('material_routes',[]);routes=routes if isinstance(routes,list) else []
    out=[];balances=balances or {}
    for item in shortages:
        item_id=item.get('item_id') or item.get('id');deficit=item.get('deficit')
        if not isinstance(item_id,str) or type(deficit) is not int or deficit<1:continue
        configured=set()
        for rule in routes:
            if not isinstance(rule,dict) or rule.get('item_id')!=item_id or rule.get('enabled') is not True:continue
            code=rule.get('currency')
            if not isinstance(code,str) or code not in MATERIAL_SHOPS or code in configured:continue
            if code=='yellow' and rule.get('allow_yellow_materials') is not True:continue
            cap,units,reserve=(rule.get(k) for k in ('max_unit_price','max_units','reserve'))
            if any(type(v) is not int for v in (cap,units,reserve)) or min(cap,units)<1 or reserve<0:continue
            if code=='yellow' and isinstance(policy.get('yellow'),dict) and policy['yellow'].get('enabled') is True:
                reserve=max(reserve,sum(COSTS))  # protect the complete scouting bundle
            currency_id,currency,shop=MATERIAL_SHOPS[code];configured.add(code)
            out.append(dict(kind='configured_material_exchange',account=identity,item_id=item_id,name=item.get('name'),deficit=deficit,
                currency=code,currency_id=currency_id,currency_name=currency,shop=shop,
                balance=balances.get(currency_id),max_unit_price=cap,max_units=units,reserve=reserve,
                mode='preapproved' if rule.get('mode')=='preapproved' else 'ask',
                requires_live_quote=True,authorized=False,executed=False,
                builtin_goal='chip-catalyst' if (code,item_id,deficit)==('red','32001',1) else None))
        for code in ('green','param','red'):
            if code in configured:continue
            currency_id,currency,shop=MATERIAL_SHOPS[code]
            out.append(dict(kind='check_material_shop_offer',currency=code,currency_id=currency_id,currency_name=currency,
                shop=shop,item_id=item_id,name=item.get('name'),deficit=deficit,balance=balances.get(currency_id),
                requires_live_quote=True,authorized=False,executed=False,
                builtin_goal='chip-catalyst' if (code,item_id,deficit)==('red','32001',1) else None))
    return out


def material_quote(route,offer,identity,*,now=None):
    """Standard bridge for a player's existing store adapter; returns a bounded proposal, never clicks."""
    def blocked(why):return dict(status=why,authorized=False,executed=False)
    if not identity or route.get('account')!=identity or not isinstance(offer,dict) or route.get('kind')!='configured_material_exchange':return blocked('no_account_material_rule')
    if (offer.get('account')!=identity or offer.get('item_id')!=route['item_id'] or
        offer.get('currency_id')!=route['currency_id'] or offer.get('shop')!=route['shop']):return blocked('wrong_account_shop_or_item')
    try:
        age=((now or datetime.now(CN))-datetime.fromisoformat(offer['observed_at'])).total_seconds()
        sha=_shop_image(offer['evidence'])
        if not 0<=age<=120 or not sha:return blocked('fresh_shop_quote_required')
    except (KeyError,ValueError,TypeError,OSError):return blocked('fresh_shop_quote_required')
    price,unit,available,balance=(offer.get(k) for k in ('pack_price','pack_units','available_packs','balance'))
    if any(type(v) is not int for v in (price,unit,available,balance)) or min(price,unit)<1 or min(available,balance)<0:
        return blocked('quote_amount_unverified')
    # No extra stock by rounding up a bundle: that is a different purchasing goal.
    deficit=route['deficit'];packs,remainder=divmod(deficit,unit);total=packs*price
    if (remainder or packs<1 or packs>available or deficit>route['max_units'] or
        price>route['max_unit_price']*unit or balance-total<route['reserve']):return blocked('price_stock_pack_or_reserve_limit')
    return dict(status='ready_for_account_adapter' if route['mode']=='preapproved' else 'ask_player',
         account=identity,item_id=route['item_id'],currency=route['currency'],currency_id=route['currency_id'],
         shop=route['shop'],packs=packs,units=deficit,total=total,balance_before=balance,balance_after=balance-total,
         authorized=route['mode']=='preapproved',executed=False,evidence=str(offer['evidence']),evidence_sha256=sha)


def register_material_provider(app,currency,provider):
    """Recipient code only: register a reviewed exact-item port, never a bulk-buy task."""
    if currency not in MATERIAL_SHOPS or not all(callable(getattr(provider,k,None)) for k in ('quote','submit','readback')):
        raise ValueError('known material currency and quote/submit/readback callbacks required')
    existing=getattr(app,'material_exchange_providers',{})
    if not isinstance(existing,dict):raise ValueError('invalid material shop registry')
    app.material_exchange_providers=dict(existing,**{currency:provider})


def use_material_adapter(app,identity,goal,shortages,balances):
    """Optional receiver-owned port: quote(item_id), submit(proposal), readback(proposal).

    Only a matched preapproved local rule can submit. Unknown results leave a
    durable account-wide intent, and never fall through to another currency.
    No adapter is loaded from a path or code string in player settings.
    """
    from account_progress_v1 import AccountProgress
    from ark_host.cooperation_v1 import atomic_json
    routes=material_options(app.BASE,identity,shortages,balances=balances)
    providers=getattr(app,'material_exchange_providers',None)
    def answer(status,**kw):return dict(status=status,routes=routes,**kw)
    if not isinstance(providers,dict) or not providers:return answer('no_material_executor',submitted=False)
    owner=(getattr(app,'_RUN_MUTEX_HANDLE',None),getattr(app,'PKG',None),getattr(app,'DEVICE',None))
    def owned():return all(owner) and owner==(app._RUN_MUTEX_HANDLE,app.PKG,app.DEVICE) and app.PKG==identity['client'] and app._maa_task_queue_running() is False
    if not owned():return answer('material_exchange_owner_unverified',submitted=False)
    folder=AccountProgress(Path(app.BASE)/'runtime_state/accounts',identity).folder
    journal=folder/'material_exchange_pending.json'
    active=None
    if journal.is_file():
        active=json.loads(journal.read_text('utf8'))
        if active.get('status')=='settled':active=None
    def reconcile(packet):
        q=packet['proposal'];port=providers.get(q['currency'])
        if q['account']!=identity or not port or not owned():return answer('prior_exchange_needs_readback',submitted=None)
        obs=port.readback(dict(q))
        if not isinstance(obs,dict):return answer('prior_exchange_needs_readback',submitted=None)
        try:
            side=datetime.fromisoformat(obs['observed_at']);start=datetime.fromisoformat(packet['started_at'])
            sha=_shop_image(obs['evidence'])
            ok=(owned() and start<=side<=datetime.now(CN) and obs.get('account')==identity
                and obs.get('item_id')==q['item_id'] and obs.get('currency_id')==q['currency_id']
                and type(obs.get('balance')) is int and obs['balance']==q['balance_after']
                and type(obs.get('inventory')) is int and obs['inventory']==q['inventory_before']+q['units']
                and sha and sha!=q.get('evidence_sha256') and Path(obs['evidence']).resolve()!=Path(q['evidence']).resolve())
        except (OSError,TypeError,ValueError,KeyError):ok=False
        if not ok:return answer('prior_exchange_needs_readback',submitted=None)
        atomic_json(journal,dict(packet,status='settled',after=dict(obs,evidence_sha256=sha)))
        return answer('material_exchange_verified',submitted=True,proposal=q,after=obs)
    if active:
        try:return reconcile(active)
        except (OSError,RuntimeError,ValueError,TypeError,KeyError):return answer('prior_exchange_needs_readback',submitted=None)
    if not shortages:return answer('no_pending_exchange',submitted=False)
    if len(shortages)!=1:return answer('choose_multi_item_budget',submitted=False)
    for route in routes:
        if route['kind']!='configured_material_exchange':continue
        if route['mode']!='preapproved':return answer('ask_player',submitted=False)
        port=providers.get(route['currency'])
        if not port:return answer('configured_store_adapter_required',submitted=False)
        try:offer=port.quote(route['item_id'])
        except (OSError,RuntimeError,ValueError,TypeError,KeyError):return answer('fresh_shop_quote_required',submitted=False)
        q=material_quote(route,offer,identity)
        if not q.get('authorized'):return answer(q['status'],submitted=False)
        if type(offer.get('inventory')) is not int or offer['inventory']!=shortages[0]['owned'] or not owned():
            return answer('fresh_depot_or_owner_required',submitted=False)
        q['inventory_before']=offer['inventory']
        packet=dict(status='intent',proposal=q,goal=goal,started_at=datetime.now(CN).isoformat())
        atomic_json(journal,packet)  # before the one local payment call
        try:
            port.submit(dict(q))
            return reconcile(packet)
        except (OSError,RuntimeError,ValueError,TypeError,KeyError):
            return answer('prior_exchange_needs_readback',submitted=None)
    return answer('ask_player',submitted=False)


def period(now):
    if now.tzinfo is None:raise ValueError('timezone-aware time required')
    local=now.astimezone(CN)
    beginning=local.replace(day=1,hour=4,minute=0,second=0,microsecond=0)
    if local<beginning:
        beginning=(beginning-timedelta(days=1)).replace(day=1)
    following=(beginning.replace(day=28)+timedelta(days=4)).replace(day=1)
    return beginning.strftime('%Y-%m'),following.isoformat()


def yellow_plan(policy,observation,*,now=None):
    now=now or datetime.now(CN)
    cycle,next_refresh=period(now)
    result=dict(cycle=cycle,next_refresh=next_refresh,currency='yellow',
        goods='standard_headhunting_bundle',full_cost=sum(COSTS),full_pulls=sum(PULLS),
        resource_actions=0,purchase_execution='not_implemented_or_live_verified')
    if policy.get('yellow',{}).get('enabled') is not True:
        return dict(result,status='disabled')
    identity=policy.get('account')
    # Permanent/bought-this-cycle memory is account-bound, not global.
    previous=policy.get('yellow',{}).get('verified_complete') or {}
    if (identity and previous.get('account')==identity and previous.get('cycle')==cycle
            and previous.get('all_five_tiers_verified') is True and previous.get('evidence')):
        return dict(result,status='complete_until_refresh')
    if not identity or observation.get('account')!=identity:
        return dict(result,status='needs_account_bound_observation')
    if observation.get('cycle')!=cycle or observation.get('goods')!='standard_headhunting_bundle':
        return dict(result,status='needs_current_standard_shop_observation')
    try:
        observed=datetime.fromisoformat(observation['observed_at'])
        age=(now-observed).total_seconds() if observed.tzinfo else -1
    except (KeyError,TypeError,ValueError):age=-1
    if not 0<=age<=600:
        return dict(result,status='needs_fresh_observation')
    paid=observation.get('purchased_tiers')
    balance=observation.get('balance')
    # A known contiguous prefix is mandatory after an interrupted transaction.
    if (not isinstance(paid,list) or any(type(i) is not int for i in paid)
            or paid!=list(range(len(paid))) or len(paid)>5
            or type(balance) is not int or balance<0 or not observation.get('evidence')):
        return dict(result,status='needs_balance_and_tier_reconciliation')
    if len(paid)==5:return dict(result,status='all_tiers_observed_complete')
    remaining=list(range(len(paid),5));cost=sum(COSTS[i] for i in remaining)
    result.update(balance=balance,purchased_tiers=paid,remaining_tiers=remaining,
        remaining_cost=cost,remaining_pulls=sum(PULLS[i] for i in remaining))
    if balance<cost:return dict(result,status='save_for_complete_bundle',shortfall=cost-balance)
    return dict(result,status='complete_bundle_affordable',
        decision='eligible_for_native_executor_after_live_adapter_verification')


def service(root,*,now=None):
    root=Path(root)
    if not (root/POLICY).exists():return dict(status='not_configured',resource_actions=0)
    policy=json.loads((root/POLICY).read_text('utf-8'))
    observed=json.loads((root/OBSERVATION).read_text('utf-8')) if (root/OBSERVATION).exists() else {}
    return yellow_plan(policy,observed,now=now)


@contextmanager
def boundary(app):
    old=app.mode_daily;invoked=[False]
    def daily(enabled_tasks=None):
        ok=old(enabled_tasks=enabled_tasks)
        full=enabled_tasks is None or set(enabled_tasks)=={'StartUp','Infrast','Recruit','Mall','Award'}
        if ok is True and full and not invoked[0]:
            invoked[0]=True
            try:row=service(app.BASE)
            except Exception as exc:row=dict(status='planning_error',error=str(exc),resource_actions=0)
            app._RUN_SUMMARY['voucher_exchange_plan']=row
        return ok
    with patch.object(app,'mode_daily',daily):yield
