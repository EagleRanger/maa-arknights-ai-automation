import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
import workshop_materials_v1 as w
import module_inventory_v1 as inventory


IDENTITY = dict(client='com.hypergryph.arknights', uid='123456789')
GOAL = dict(kind='module', operator='测试干员', branch='AMB-X', level=1)


def material(item_id, inputs, money=300, mood=4, category='F_EVOLVE'):
    return dict(itemId=item_id, count=1, formulaType=category, goldCost=money,
                apCost=mood*360000,
                costs=[dict(id=i,count=n,type='MATERIAL') for i,n in inputs.items()])


def catalogue():
    items = dict(items={k:dict(name=k) for k in ('T','P','Q','A','B','M','C','X','4001')})
    building = dict(workshopFormulas={
        't':material('T',{'P':1,'Q':1}), 'p':material('P',{'M':2}),
        'q':material('Q',{'M':1}), 'm':material('M',{'A':1,'B':2}),
        'c':material('C',{'A':1},category='F_CHIP')})
    return building,items


def test_shared_need_reserves_direct_and_existing_intermediate_materials():
    recipes = w.recipes_from_tables(*catalogue())
    stock = {'T':0,'P':0,'Q':0,'M':2,'A':2,'B':4,'4001':5000}
    plan = w.plan_materials({'T':1,'M':1,'4001':3000},stock,recipes)
    steps = {row['item_id']:row for row in plan['batches']}
    assert 'C' not in recipes
    assert [row['item_id'] for row in plan['batches']][0] == 'M'
    assert steps['M']['quantity'] == 2
    assert steps['M']['route'][0] == 'T'
    assert steps['T']['quantity'] == 1
    assert plan['gold_cost'] == 1500 and plan['mood'] == 20
    assert plan['missing'] == {} and plan['unknown'] == {}
    assert stock == {'T':0,'P':0,'Q':0,'M':2,'A':2,'B':4,'4001':5000}


def test_distinguishes_absence_insufficient_noncraftable_and_gold_reserve():
    recipes = w.recipes_from_tables(*catalogue())
    plan = w.plan_materials({'M':1,'C':2,'4001':1000},
                           {'M':0,'A':0,'C':0,'4001':1200},recipes)
    assert plan['missing'] == {'4001':100,'C':2,'A':1}
    assert plan['unknown'] == {'B':2}
    assert plan['unknown_routes']['B'] == ['M','B']


def test_duplicate_formula_protection_and_cycle_bound():
    building, items = catalogue()
    building['workshopFormulas']['extra']=material('P',{'A':1})
    recipe=w.recipes_from_tables(building,items)
    assert 'P' not in recipe
    building['workshopFormulas']['cycle']=material('A',{'M':1})
    with pytest.raises(w.Hold,match='cycle'):
        w.plan_materials({'M':1},{'M':0},w.recipes_from_tables(building,items))


def test_named_module_with_duplicate_amounts_uses_exact_ordered_branch():
    from module_target_flow_v1 import _workshop_module_requirements
    materials = [{'id':'mod_unlock_token','count':4,'type':'MATERIAL'},
                 {'id':'mod_update_token_2','count':20,'type':'MATERIAL'},
                 {'id':'30165','count':4,'type':'MATERIAL'},
                 {'id':'4001','count':120000,'type':'GOLD'}]
    actual = [{'position_x':364,'need':4,'have':63},{'position_x':564,'need':20,'have':124},
              {'position_x':770,'need':4,'have':1}]
    game = {'equipDict':{'opaque':dict(charId='exact',typeName1='HAM',typeName2='X',
                                      uniEquipName='具名模组',itemCost={'3':materials})}}
    goal = dict(branch='HAM-X',module_title='具名模组')
    quote = dict(charId='exact',next_level=3,materials=actual,currency={'need':120000})
    rows = _workshop_module_requirements(game,goal,quote)
    assert [(r['item_id'],r['have']) for r in rows]==[('mod_unlock_token',63),('mod_update_token_2',124),('30165',1)]
    assert _workshop_module_requirements(game,dict(goal,branch='HAM-Y'),quote) is None
    assert _workshop_module_requirements(game,goal,dict(quote,currency={'need':120001})) is None


def sample_quote(override=None):
    values = [('加工站B105',747,58),('FORMULA',484,218),('加工份数',1667,638),
              ('M',916,839),('A',914,313),('B',641,972),('4/1',948,461),
              ('4/2',681,930),('24/24',277,752),('1000',1827,55),('300',1558,340),
              ('4',1758,340),('开始加工',1664,956)]
    if override:
        values += override
    return dict(size=[1920,1080],items=values,screenshot='quote.png')


def test_workshop_quote_exact_ingredient_regions_and_count():
    recipe=w.recipes_from_tables(*catalogue())['M']
    q=w.formula_quote(sample_quote(),recipe)
    assert q['quantity']==1 and q['mood']==24 and q['gold']==1000
    assert q['ingredients']['B']=={'have':4,'need':2,'slot':2}
    assert not q['overload']
    assert w.formula_quote(sample_quote([('2',1665,558)]),recipe) is None
    assert w.formula_quote(sample_quote([('X',914,313)]),dict(recipe,name='T')) is None
    assert w.formula_quote(sample_quote([('干员将进行超负荷加工',1251,564)]),recipe)['overload']


class Port:
    last = None
    after = None
    quote = sample_quote()
    after_quote = None
    applied = False
    stock = {'M':0,'A':4,'B':4,'4001':1000}
    mismatched = False

    def __init__(self, app, out, remaining):
        self.binding=(1,1,'bound-device',IDENTITY['client'])
        self.taps=[]
        Port.last=self

    def check(self,*args):return 1
    def home(self,account):assert account==IDENTITY
    def depot(self,account):
        self.home(account)
        return dict(self.after if Port.applied and self.after is not None else self.stock),{'evidence':'native'}
    def match(self,frame,key):
        return (1664,956) if key=='Start' else True
    def tap(self,frame,point,delay=.55):
        self.taps.append(point)
        if point == (1664,956):
            Port.applied=True
    def shot(self,tag):
        if tag.startswith('obtained'):
            return dict(size=(1920,1080),items=[('获得物资',960,234),('M',960,670)],screenshot='award.png')
        return self.after_quote or dict(size=(1920,1080),items=[],screenshot='later.png')


def setup_post(tmp_path, monkeypatch):
    built, items=catalogue()
    monkeypatch.setattr(inventory,'load_game_table',lambda _,n:((built if n.startswith('building') else items),{'commit':'a'*40}))
    monkeypatch.setattr(w,'_Live',Port)
    monkeypatch.setattr(w,'_prepare',lambda port,_,target,prep:(Port.quote,w.formula_quote(Port.quote,target)))
    monkeypatch.setattr(w,'_leave',lambda live:None)
    monkeypatch.setattr(Port,'applied',False)
    return SimpleNamespace(BASE=str(tmp_path),wait=lambda _:None)


def test_only_submits_one_exact_batch_and_verifies_stock(tmp_path, monkeypatch):
    app=setup_post(tmp_path,monkeypatch)
    monkeypatch.setattr(Port,'after',{'M':1,'A':3,'B':2,'4001':700})
    got=w.satisfy(app,account=IDENTITY,goal=GOAL,requirements={'M':1,'4001':600},
                  output=tmp_path/'test',prepare=lambda _:True,observed_counts={'M':0})
    assert got['status']=='materials_verified'
    assert Port.last.taps == [(1664,956),(960,234)]
    assert got['batches'][0]['status']=='settled'
    assert got['purchase_submitted'] is got['fight_submitted'] is got['worker_changed'] is False


def test_reading_missing_child_stock_never_increases_unaffordable_parent_quantity(monkeypatch):
    from unittest.mock import Mock
    target=dict(w.recipes_from_tables(*catalogue())['M'],item_id='M',quantity=2,route=['M'])
    f=sample_quote()
    f['items']=[('0/1' if (x,y)==(948,461) else t,x,y) for t,x,y in f['items']]
    port=SimpleNamespace(shot=lambda _:f,match=lambda *_:True,tap=Mock())
    _,quote=w._prepare(port,{'M':target},target,lambda _:True,inventory_only=True)
    assert quote['quantity']==1 and quote['ingredients']['A']['have']==0
    port.tap.assert_not_called()


def test_sparse_depot_after_child_craft_can_keep_only_known_unaffected_zero():
    before={'parent':0,'other':5,'child':0,'A':1,'B':0,'positive':0,'4001':1000}
    after={'child':4,'positive':1,'4001':700}
    target={'item_id':'child','costs':{'A':1,'B':2}}
    q=dict(unstaffed=True,overload=False,fees=(300,0))
    assert w.keep_unaffected_zeros(before,after,target,q)==['parent'] and after['parent']==0
    assert after['child']==4 and after['positive']==1 and all(k not in after for k in ('other','A','B','unobserved'))
    other={}
    assert w.keep_unaffected_zeros(before,other,target,dict(q,unstaffed=False))==[] and other=={}


def test_post_craft_uses_named_slots_independently_but_does_not_guess_missing_slash():
    step=w.recipes_from_tables(*catalogue())['M']|dict(item_id='M',quantity=1)
    f=sample_quote()
    f['items']=[('71' if (x,y)==(948,461) else '0/2' if (x,y)==(681,930) else
                 '1886065' if (x,y)==(1827,55) else t,x,y) for t,x,y in f['items']]
    v=w.post_counts(f,step)
    assert 'A' not in v and v['B']==0 and v['4001']==1886065
    pending=dict(step=step,counts_before={'4001':1886365,'M':0,'A':8,'B':2})
    stock={'4001':1886000,'A':7,'M':1}
    w.merge_post_counts(stock,pending,[(f,v),(f,v)],{});assert not w._settled(stock,pending)
    w.merge_post_counts(stock,pending,[(f,v),(dict(f,screenshot='other.png'),v)],{})
    assert w._settled(stock,pending)
    wrong=dict(stock,B=3)
    w.merge_post_counts(wrong,pending,[(f,v),(dict(f,screenshot='third.png'),v)],{})
    assert not w._settled(wrong,pending)


def test_wayfinding_only_needs_the_named_missing_child_not_unrelated_counters():
    target=w.recipes_from_tables(*catalogue())['M']
    frame=sample_quote()
    frame['items']=[('71' if (x,y)==(948,461) else '0/2' if (x,y)==(681,930) else t,x,y) for t,x,y in frame['items']]
    assert w.missing_child_slot(frame,target,'B')==dict(have=0,need=2,slot=2)
    assert not w.missing_child_slot(frame,target,'A') and not w.missing_child_slot(frame,dict(target,name='another'),'B')
    assert not w.formula_quote(frame,target)  # navigation evidence does not authorize a purchase


def test_pre_payment_missing_slash_requires_two_explicit_matching_recognitions(tmp_path):
    from PIL import Image
    from unittest.mock import Mock
    pic=tmp_path/'quote.png';Image.new('RGB',(1920,1080)).save(pic)
    f=sample_quote();f['screenshot']=str(pic)
    f['items']=[('71' if (x,y)==(948,461) else t,x,y) for t,x,y in f['items']]
    target=w.recipes_from_tables(*catalogue())['M'];rec=Mock(return_value=([('7/1',.97),('7/1',.96)],0))
    port=SimpleNamespace(app=SimpleNamespace(_ocr_engine=SimpleNamespace(text_recognizer=rec)))
    assert w.read_formula(port,f,target)['ingredients']['A']['have']==7
    rec.return_value=([('7/1',.97),('71',.99)],0)
    assert w.read_formula(port,f,target) is None


def test_unreadable_settlement_persists_across_output_directories(tmp_path,monkeypatch):
    app=setup_post(tmp_path,monkeypatch)
    monkeypatch.setattr(Port,'after',{'M':1,'A':4,'B':2,'4001':700})
    kw=dict(account=IDENTITY,goal=GOAL,requirements={'M':1},prepare=lambda _:True)
    first=w.satisfy(app,output=tmp_path/'one',**kw)
    assert first['status']=='workshop_submitted_needs_readback'
    again=w.satisfy(app,output=tmp_path/'two',**kw)
    assert again['status']=='prior_workshop_submission_needs_readback'
    assert Port.last.taps==[]


def test_explicit_empty_worker_and_zero_fee_can_craft_without_staff(tmp_path,monkeypatch):
    app=setup_post(tmp_path,monkeypatch)
    quote=sample_quote()
    quote['items']=[(t,x,y) for t,x,y in quote['items'] if t!='24/24' and (x,y)!=(1758,340)]
    quote['items'] += [('0',1758,340),('进驻干员',185,596),('0%',1345,385)]
    recipe=w.recipes_from_tables(*catalogue())['M']
    assert w.formula_quote(quote,recipe)['unstaffed'] is True
    assert not w.formula_quote(dict(quote,items=quote['items'][:-1]),recipe)['unstaffed']
    from operator_training_return_v1 import return_page
    assert return_page(quote['items'])=='workshop_formula'
    assert return_page(quote['items']+[('取消',800,600)]) is None
    monkeypatch.setattr(Port,'quote',quote)
    monkeypatch.setattr(Port,'after',{'M':1,'A':3,'B':2,'4001':700})
    got=w.satisfy(app,account=IDENTITY,goal=GOAL,requirements={'M':1,'4001':600},
            output=tmp_path/'empty',prepare=lambda _:True,observed_counts={'M':0})
    assert got['status']=='materials_verified' and got['worker_changed'] is False


def test_refines_only_compact_depot_gold_from_identical_named_quotes_on_new_frames():
    frame=sample_quote()
    frame['items']=[('2354105' if (x,y)==(1827,55) else t,x,y) for t,x,y in frame['items']]
    recipe=dict(w.recipes_from_tables(*catalogue())['M'],item_id='M')
    q=w.formula_quote(frame,recipe)
    second=dict(frame,screenshot='second.png')
    port=SimpleNamespace(shot=lambda _:second,match=lambda *_:True)
    stock={'4001':2354000};evidence={}
    w._precise_workshop_gold(port,frame,q,recipe,stock,evidence)
    assert stock['4001']==2354105 and evidence['exact_workshop_gold'][0]['depot']==2354000
    with pytest.raises(w.Hold):
        w._precise_workshop_gold(port,frame,q,recipe,{'4001':2353000},{})
    with pytest.raises(w.Hold):
        w._precise_workshop_gold(port,frame,q,recipe,{'4001':2354104},{})
    second['items']=[('2354106' if (x,y)==(1827,55) else t,x,y) for t,x,y in frame['items']]
    with pytest.raises(w.Hold):
        w._precise_workshop_gold(port,frame,q,recipe,{'4001':2354000},{})


def test_compact_gold_before_and_after_must_still_prove_exact_debit(tmp_path,monkeypatch):
    app=setup_post(tmp_path,monkeypatch)
    def frame(tag,gold,a,b):
        f=sample_quote()
        values={(1827,55):str(gold),(948,461):str(a)+'/1',(681,930):str(b)+'/2'}
        return dict(f,screenshot=tag+'.png',items=[(values.get((x,y),t),x,y) for t,x,y in f['items']])
    base=Port.shot
    def shot(self,tag):
        if tag.startswith('exact_gold_'):return frame(tag,2354105,4,4)
        if tag.startswith('post_batch_'):return frame(tag,2353805,3,2)
        return base(self,tag)
    monkeypatch.setattr(Port,'shot',shot)
    monkeypatch.setattr(Port,'stock',{'M':0,'A':4,'B':4,'4001':2354000})
    monkeypatch.setattr(Port,'after',{'M':1,'A':3,'B':2,'4001':2353000})
    monkeypatch.setattr(Port,'quote',frame('before',2354105,4,4))
    got=w.satisfy(app,account=IDENTITY,goal=GOAL,requirements={'M':1},output=tmp_path/'game',
                  prepare=lambda _:True,observed_counts={'M':0})
    assert got['status']=='materials_verified' and len(got['batches'])==1
    assert got['batches'][0]['counts_before']['4001']==2354105
    assert got['batches'][0]['readback']['exact_workshop_gold']==['post_batch_input_counts.png','post_batch_quote_check.png']


def test_live_parent_cap_craft_one_then_one_child_then_last_parent_no_excess():
    root='30165';child='31094'
    recipes={root:dict(name='重相位对映体',item_id=root,costs={child:2,'B':1,'C':1},money=400,mood=8),
             child:dict(name='手性屈光体',item_id=child,costs={'A':1},money=300,mood=4)}
    stock={root:1,child:3,'A':4,'B':3,'C':10,'4001':150000}
    done=[]
    for _ in range(3):
        plan=w.plan_materials({root:3,'4001':100000},stock,recipes)
        t=w.next_batch(plan,stock);q=t['quantity'];done.append((t['item_id'],q))
        for k,v in t['costs'].items():stock[k]-=q*v
        stock[t['item_id']]+=q;stock['4001']-=q*t['money']
    assert done==[(root,1),(child,1),(root,1)] and stock[root]==3 and stock[child]==0
    assert not w.plan_materials({root:3,'4001':100000},stock,recipes)['batches']


@pytest.mark.parametrize('reason',['mood','version','funds'])
def test_pre_submission_rejections_never_tap(tmp_path,monkeypatch,reason):
    app=setup_post(tmp_path,monkeypatch)
    kw=dict(account=IDENTITY,goal=GOAL,requirements={'M':1,'4001':600},prepare=lambda _:True)
    if reason=='mood':
        low=sample_quote()
        low['items']=[(t if t!='24/24' else '1/24',x,y) for t,x,y in low['items']]
        monkeypatch.setattr(Port,'quote',low)
    if reason=='version':
        kw['requirements_revision']='b'*40
    if reason=='funds':
        kw['requirements']={'M':1,'4001':900}
    got=w.satisfy(app,output=tmp_path/'one',**kw)
    assert got['status']!='materials_verified'
    assert not Port.last.taps and not Port.applied


def test_four_material_shop_channels_are_account_scoped_and_contracts_are_not_tender(tmp_path):
    import voucher_exchange_plan_v1 as v
    from datetime import datetime
    who=dict(uid='12345678',client='test.client');need=[dict(item_id='30013',owned=0,deficit=2,name='样例')]
    routes=lambda:v.material_options(tmp_path,who,need)
    assert [r['currency'] for r in routes()]==['green','param','red']
    root=tmp_path/v.POLICY;root.parent.mkdir(parents=True)
    rule=dict(enabled=True,currency='yellow',item_id='30013',max_unit_price=4,max_units=2,reserve=5,mode='preapproved')
    def set_policy(account,r):root.write_text(json.dumps(dict(account=account,yellow=dict(enabled=True),material_routes=[r])),encoding='utf8')
    set_policy(who,rule);assert 'yellow' not in [r['currency'] for r in routes()]
    set_policy(dict(who,uid='22345678'),dict(rule,allow_yellow_materials=True));assert 'yellow' not in [r['currency'] for r in routes()]
    set_policy(who,dict(rule,allow_yellow_materials=True));route=routes()[0]
    assert route['currency_id']=='4004' and route['reserve']==258
    from PIL import Image
    pic=tmp_path/'price.png';Image.new('RGB',(640,360),'gray').save(pic);q=dict(account=who,item_id='30013',currency_id='4004',shop=route['shop'],
       pack_price=4,pack_units=1,available_packs=2,balance=265,inventory=0,observed_at=datetime.now(v.CN).isoformat(),evidence=str(pic))
    assert v.material_quote(route,q,who)['authorized'] is False
    assert v.material_quote(route,dict(q,balance=266),who)['authorized'] is True
    for other in [dict(q,currency_id='LMTGS_COIN_1401'),dict(q,item_id='other'),dict(q,account=dict(who,uid='22345678'))]:
        assert not v.material_quote(route,other,who)['authorized']
    set_policy(who,dict(rule,currency='param'));route=routes()[0]
    assert route['currency_id']=='EPGS_COIN' and not v.material_quote(route,dict(q,currency_id='LMTGS_COIN_1401'),who)['authorized']


def test_hidden_zero_tooltip_uses_its_own_fresh_named_quote_slot_only():
    step=dict(item_id='30145',stock_before=0);source=dict(item_id='30145',have=0,need=2);point=(566,905)
    rows=[('晶体电子单元',781,491),('加工站',751,891),('跳转',1242,888),('58/4',361,1024),('0/2',566,1024)]
    assert w._slot_proves_owned(rows,point,step,source)
    for bad in [dict(source,item_id='other'),dict(source,have=2),dict(source,need=4)]:
        assert not w._slot_proves_owned(rows,point,step,bad)
    assert not w._slot_proves_owned(rows[:-1],point,step,source)


def test_configured_material_adapter_exact_spend_and_unsettled_resume_without_repay(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from datetime import datetime
    import voucher_exchange_plan_v1 as v
    who=dict(uid='12345678',client='test.client');need=[dict(item_id='30013',owned=1,deficit=2)]
    p=tmp_path/v.POLICY;p.parent.mkdir(parents=True);p.write_text(json.dumps(dict(account=who,material_routes=[
        dict(enabled=True,currency='param',item_id='30013',max_unit_price=5,max_units=2,reserve=12,mode='preapproved')])),encoding='utf8')
    from PIL import Image
    before=tmp_path/'before.png';after=tmp_path/'after.png'
    Image.new('RGB',(640,360),'gray').save(before);Image.new('RGB',(640,360),'white').save(after)
    quote=dict(account=who,shop='寻访参数模型交换所',currency_id='EPGS_COIN',item_id='30013',pack_units=1,pack_price=5,
              available_packs=2,balance=22,inventory=1,observed_at=datetime.now(v.CN).isoformat(),evidence=str(before))
    port=SimpleNamespace(quote=Mock(return_value=quote),submit=Mock(),readback=Mock(return_value={}))
    app=SimpleNamespace(PKG=who['client'],DEVICE='d',BASE=tmp_path,_RUN_MUTEX_HANDLE=1,_maa_task_queue_running=lambda:False,
                        material_exchange_providers={'param':port})
    r=v.use_material_adapter(app,who,{'kind':'module'},need,{})
    assert r['status']=='prior_exchange_needs_readback' and r['submitted'] is None and port.submit.call_count==1
    port.readback.return_value=dict(quote,balance=12,inventory=3,observed_at=datetime.now(v.CN).isoformat(),evidence=str(after))
    r=v.use_material_adapter(app,who,{'kind':'module'},need,{})
    assert r['status']=='material_exchange_verified' and port.submit.call_count==1 and port.quote.call_count==1


def test_optional_untouched_capture_with_native_templates():
    root = os.environ.get('ARK_WORKSHOP_REPLAY')
    if not root:
        pytest.skip('no original workshop screenshots in public package')
    root = Path(root)
    folder = root/'outputs/feature_acceptance_20261103_red_i'
    original = json.loads((folder/'receipt.json').read_text('utf-8'))
    live = object.__new__(w._Live)
    live.resources = root/'.runtime_maa/MAA-App/resource'
    live.tasks, live.templates = None, {}
    current = {}
    for idx,tag in [(38,'38-tap'),(41,'41-tap'),(60,'60-tap')]:
        row = next(r for r in original['frames'] if r['seq']==idx)
        current[idx] = dict(items=row['items'],size=[1920,1080],
                            screenshot=str(folder/'frames'/f'{tag}.png'))
    nested = dict(name='固化纤维板',names={'a':'褐素纤维','b':'固源岩组','c':'聚酸酯组'},
                  costs={'a':1,'b':1,'c':2})
    outer = dict(name='重相位对映体',names={'a':'手性屈光体','b':'固化纤维板','c':'环烃预制体'},
                  costs={'a':2,'b':1,'c':1})
    assert live.match(current[38],'Workshop')
    assert live.match(current[38],'Ingredient2Available')
    assert live.match(current[41],'Increase')
    assert live.match(current[41],'Start')
    quote=w.formula_quote(current[41],nested)
    assert quote['quantity']==3 and quote['fees']==(900,12) and quote['mood']==1 and quote['overload']
    quote=w.formula_quote(current[60],outer)
    assert quote['quantity']==2 and quote['fees']==(800,16) and quote['mood']==1 and quote['overload']
