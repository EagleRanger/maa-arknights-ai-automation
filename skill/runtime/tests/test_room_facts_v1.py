"""Production summary/queue/demand facts. No clicks or device required."""
from ark_modules.base import observe_frame


def inspect(rows):
    return observe_frame(rows,'fixture.png',width=1920,height=1080,observed_at='fixture',historical=True)


def test_current_factory_uses_labeled_capacity_not_top_bar_or_queue():
    items=[('制造站B301',740,55),('250/250',1200,50),('产品',1688,227),('赤金',1670,385),
        ('仓库容量',1706,788),('00/54',1717,825),('99',1348,491),('生产份数',1349,593),
        ('198',1699,301),('总剩余时间',1684,614),('49:07:43',1685,652),('00:11:17',1304,1021),
        ('+0.03',1221,965),('+1.37',1313,965)]
    row=inspect(items)
    assert row.status=='succeeded'
    x=row.data
    assert x['queued_units']==99 and x['warehouse_limit']==54 and x['free_slots']==27
    assert x['observed_speed']==2.4 and x['queue_seconds']==49*3600+7*60+43
    assert 'countdown_seconds' not in x
    assert not inspect([*items,('取消',1200,885)]).data['current_product']
    assert 'warehouse_limit' not in inspect([*items,('04/54',1680,822)]).data
    assert 'free_slots' not in inspect([r for r in items if r[0]!='198']).data
    assert 'free_slots' not in inspect([r for r in items if r[0]!='仓库容量']).data

def test_trade_orders_are_not_current_strategy_or_separate_inventories():
    rows=[('贸易站B201',630,58),('订单',510,166),('2/10',614,166),('贵金属订单',493,240),
        ('贵金属订单',824,240),('1/2',632,482),('1/3',964,482),('02:08:44',1222,527),
        ('谈判策略',1564,856),('龙门',1651,934),('商法',1650,979),('+3%',1252,994),('+97%',1343,994)]
    x=inspect(rows).data
    assert x['orders_limit']==10 and x['free_slots']==8 and x['observed_speed']==2
    assert x['all_orders_read'] and x['demand']=={'Pure Gold':5} and x['stock']=={'Pure Gold':1}
    conflict=[r if r[0]!='1/3' else ('4/3',964,482) for r in rows]
    assert not inspect(conflict).data['all_orders_read']
    prior=[('源石订单',x,y) if t=='贵金属订单' else (t,x,y) for t,x,y in rows]
    x=inspect(prior).data
    assert x['current_product']=='LMD' and x['demand']=={'Originium Shard':5}
    assert x['historical_replay'] and x['game_inputs']==0
    assert not inspect([*rows,('开采协力',1696,1008)]).data['current_product']
