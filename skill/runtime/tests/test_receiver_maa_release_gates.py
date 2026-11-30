from types import SimpleNamespace as N
from unittest.mock import Mock
import pytest
import ark
import receiver_goals_v1 as goals
import receiver_catalog_v1 as catalog
import maa_utility_custom_v1 as utility
from receiver_operations_v1 import binding
from voucher_exchange_plan_v1 import gui_plan


@pytest.mark.parametrize('goal',['stronghold','stronghold-badges'])
def test_hidden_game_route_is_closed_before_any_setup(goal,monkeypatch):
    assert goals.describe(goal)[0]['callable'] is False
    reject=Mock(side_effect=AssertionError('must not open an environment'))
    monkeypatch.setattr(ark.setup,'configured',reject)
    with pytest.raises(ValueError,match='MAA.exe'):
        ark.run_task(N(task=goal,inputs=None,profile=None,output=None,deadline=None))
    reject.assert_not_called()


def test_internal_badge_binding_cannot_submit(tmp_path):
    spec,run=binding('spa.badges')
    result=run(None,{},None,{},spec.name)
    assert result.status=='blocked' and result.data['submitted'] is False
    for chain,names in [('StrongholdProtocol',[]),('Custom',['StrongholdProtocol@Farm@Begin']),
                        ('Custom',['GreenTicket@Store@Begin']),('Custom',['YellowTicket@Store@Begin'])]:
        with pytest.raises(ValueError):utility._submit(None,chain,{'task_names':names},'case',tmp_path/'no',timeout=1)
    assert not (tmp_path/'no').exists()
    for name in ('green','yellow'):
        with pytest.raises(ValueError):utility.run(None,name,tmp_path)


def test_store_mapper_preserves_currency_and_profile_without_writes():
    task,opts=goals.compile_goal('vouchers',{'action':'gui-plan','feature':'stronghold'})
    catalog.validate(task,opts)
    out=gui_plan(**opts);assert out['spending_submitted'] is False and out['tools'][0]['currency']=='卫戍认证'
    assert len(gui_plan('all')['tools'])==6
    with pytest.raises(ValueError):goals.compile_goal('vouchers',{'action':'gui-plan','buy':True})
