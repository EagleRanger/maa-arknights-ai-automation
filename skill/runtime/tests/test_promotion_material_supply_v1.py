import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import dualchip_mfg_v1 as factory
import module_inventory_v1 as catalog
import promotion_material_supply_v1 as supply
import workshop_materials_v1 as workshop


@pytest.fixture
def quote(tmp_path, monkeypatch):
    app=SimpleNamespace(BASE=tmp_path)
    who={'client':'test','uid':'12345678'}
    snapshot={'account':who,'operator':{'id':'char_test','name':'海沫','elite':1}}
    costs=[{'id':k,'count':n} for k,n in [('3223',3),('30014',9),('31043',13)]]
    char={'name':'海沫','profession':'WARRIOR','phases':[{}, {}, {'evolveCost':costs}]}
    monkeypatch.setattr(catalog,'load_game_table',lambda *args:({'char_test':char},{'commit':'unit-rev'}))
    frame=tmp_path/'panel.png';frame.touch()
    panel={'status':'promotion_materials_short','from_elite':1,'to_elite':2,'operator':'海沫',
           'panel':str(frame),'lmd_required':120000,'materials':[
        dict(id='promotion_slot_'+str(i),required=c['count'],owned=q)
        for i,(c,q) in enumerate(zip(costs,(2,41,196)),1)]}
    return app, snapshot, panel


@pytest.mark.parametrize('role,alter',[('Medic',False),('Warrior',True)])
def test_wrong_role_or_slots_cannot_manufacture(quote,tmp_path,monkeypatch,role,alter):
    app,snap,panel=quote
    if alter:panel['materials'].reverse()
    action=Mock(side_effect=AssertionError);monkeypatch.setattr(factory,'service',action)
    assert supply.prepare(app,tmp_path,snapshot=snap,gate=panel,role=role)['status']=='promotion_material_identity_unverified'
    action.assert_not_called()


def test_dualchip_deficit_only_then_reread(quote,tmp_path,monkeypatch):
    app,snap,panel=quote
    action=Mock(return_value={'status':'manufactured_verified','submitted':True})
    monkeypatch.setattr(factory,'service',action)
    monkeypatch.setattr(workshop,'satisfy',Mock(side_effect=AssertionError))
    assert supply.prepare(app,tmp_path,snapshot=snap,gate=panel,role='Warrior')['status']=='reread_promotion_quote'
    assert action.call_args.kwargs==dict(role='Warrior',required=3,quoted_owned=2,expected_account=snap['account'],remaining=None)


def test_ordinary_shortage_returns_real_choices_only_after_crafting_check(quote,tmp_path,monkeypatch):
    app,snap,panel=quote
    panel['materials'][0]['owned']=3;panel['materials'][1]['owned']=7
    monkeypatch.setattr(factory,'service',Mock(side_effect=AssertionError))
    monkeypatch.setattr('operator_threshold_v1._character',lambda *args:('char_test',{}))
    missing=[{'item_id':'lower','missing':2}]
    choices=[{'action':'farm','authorized':False}]
    action=Mock(return_value=dict(status='workshop_inputs_insufficient',shortages=missing,player_options=choices))
    monkeypatch.setattr(workshop,'satisfy',action)
    report=supply.prepare(app,tmp_path,snapshot=snap,gate=panel,role='Warrior')
    assert report['materials']==missing and report['next_options']==choices
    assert not report['farming_submitted'] and not report['shopping_submitted']
    assert action.call_args.kwargs['requirements_revision']=='unit-rev'
    assert action.call_args.kwargs['requirements']=={'3223':3,'30014':9,'31043':13,'4001':120000}


def test_crash_before_outer_receipt_recovers_only_original_station_goal(quote,tmp_path):
    app,snap,_=quote;account=snap['account']
    assert factory.outstanding(app,tmp_path,account) is None
    journal=factory._journal_path(app,tmp_path,account);journal.parent.mkdir(parents=True)
    packet=dict(account=account,role='Warrior',required=3,phase='chip_final_intent')
    journal.write_text(json.dumps(packet),encoding='utf8')
    assert factory.outstanding(app,tmp_path/'new-goal',account)['role']=='Warrior'
    assert factory.outstanding(app,tmp_path,dict(account,uid='22345678')) is None
    journal.write_text(json.dumps(dict(packet,phase='complete')),encoding='utf8')
    assert factory.outstanding(app,tmp_path,account) is None
