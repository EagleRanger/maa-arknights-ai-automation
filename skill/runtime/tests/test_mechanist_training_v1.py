"""Public regression: no player data, no live execution."""
from types import SimpleNamespace
import json
import numpy as np
import pytest

import mechanist_training_v1 as m
import receiver_catalog_v1 as catalog
import receiver_goals_v1 as goals
import receiver_habits_v2 as habits
import receiver_setup_v1 as setup
import receiver_onboard_v1 as onboarding
import receiver_operations_v1 as ops


def test_discovery(tmp_path):
    assert onboarding.explain(tmp_path,'机械师精二')['feature']['phase']=='testing'
    assert goals.compile_goal('mechanist',{})==('goal.mechanist',{})
    assert catalog.validate('goal.mechanist',{'attempt':True}).route=='session'
    for bad in [{'attempt':'yes'},{'attempt':1},{'difficulty':1},{'repeat':2}]:
        with pytest.raises(ValueError):catalog.validate('goal.mechanist',bad)
    assert not habits.mechanist(tmp_path,{}, {})['enabled']
    assert habits.mechanist(tmp_path,{}, {})['ask_on_upgrade']
    p=tmp_path/setup.BINDING
    p.parent.mkdir(exist_ok=True,parents=True)
    p.write_text(json.dumps(dict(mechanist_default='builtin')),encoding='utf8')
    assert habits.mechanist(tmp_path,{}, {})['enabled']
    for pref in ({'daily':['award']},{'mechanist':'off'},{'mechanist':'existing'}):
        assert not habits.mechanist(tmp_path,{},pref)['enabled']
    with pytest.raises(ValueError):habits.validate({'mechanist':'battle'},{})


def panel(name='机械师', level='80', exp='-/-', lit=True):
    im=np.zeros((1080,1920,3),np.uint8)
    if lit:im[950:1035,1440:1860]=(0,210,255)
    return dict(image=im,rows=[(name,347,979),('沉沦者的黑流树海',205,198),
        ('EXP',1551,220),(level,1385,247),(exp,1557,247),('一键领取',1659,994)],
        bar=dict(active=m.TAB,marked=[m.TAB]),path='task')


def test_operator_and_cap():
    assert m.profile(panel())['capped']
    assert not m.profile(panel(exp='600/1200'))['capped']
    assert not m.profile(panel(name='电弧'))
    assert not m.profile(panel(exp=''))
    assert not m.profile(panel(lit=False))['claim']
    assert not m.qualifies([dict(game_pass=True,difficulty=0)])
    assert not m.qualifies([dict(game_pass=False,difficulty=1)])
    assert not m.qualifies([dict(game_pass=True,difficulty=True)])
    assert not m.qualifies([])
    assert m.qualifies([dict(game_pass=True,difficulty=1)])


@pytest.mark.parametrize('level,status',[('50','elite1_required'),('90','max_level')])
def test_other_caps(tmp_path,level,status):
    v=m.Visit(SimpleNamespace(OUTPUT_DIR=tmp_path),lambda:True,{},tmp_path,'100001')
    f=panel(level=level)
    assert v.run(f,attempt=True) is f and v.result['status']==status


def test_unknown_or_paid_never_promotes():
    f=panel()
    f['image'][905:990,1420:1690]=(0,210,255)
    f['rows']=[('精英阶段2',1532,216),('精英化',136,469),('点击晋升',1532,950),
               ('解锁条件',1324,744),('黑流树海的常规行',1543,814),('动保密等级·1及以上，通关任意结局(1/1)',1532,855)]
    assert m.promotion(f)[0]=='ready'
    f['rows'].append(('消耗材料',1450,493))
    assert m.promotion(f)[0]=='unknown'


def test_owner_unavailable(tmp_path):
    app=SimpleNamespace(_RUN_MUTEX_HANDLE=None)
    r=ops.extra(SimpleNamespace(app=app,output=tmp_path,sequence=1),{},None,{},'goal.mechanist')
    assert r.status=='partial' and r.data['actions']==[]
