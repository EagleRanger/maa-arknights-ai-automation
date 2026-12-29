"""Change priority on a returned batch, using the real activity chooser and scheduler."""
from types import SimpleNamespace as NS
from unittest.mock import Mock
import pytest
import event_availability_v12 as catalog
import funded_activity_v1 as farm
import task_axis_v1 as axis


@pytest.mark.parametrize('case',['ok','unavailable','stale','ambiguous','switch_again','previous_unknown'])
def test_material_revision_cannot_replay_a_batch(tmp_path,monkeypatch,case):
    app=NS(_RUN_SUMMARY={},BASE=tmp_path,log=Mock(),goto_main_menu=Mock(return_value=True),
           _plan_allows=lambda _:True,_maa_task_queue_running=lambda:False)
    event=dict(name='Event',stages=[dict(display='A-6'),dict(display='A-7')],farm_stage='A-6')
    app.get_active_event=lambda:event
    summary=app._RUN_SUMMARY['event']=dict(farm_selection=dict(stage='A-6',cost=21,verified=True,evidence='one'))
    candidates=[dict(stage='A-6',drop_id='30013',inventory=0),dict(stage='A-7',drop_id='30012',inventory=500)]
    tip=dict(depot=dict(fresh=case!='stale'),active_side_stories=[dict(name='Event',stages=candidates)])
    if case=='ambiguous':tip['active_side_stories']*=2
    def request(key='req',rev=0,material='30012'):
        axis.request(tmp_path/axis.STATE,'daily-x',rev,key,'material',material,source='player')
    def select(ev):
        choice=catalog.choose_activity_material(ev,tip)
        if not choice:return False
        ev['farm_stage']=choice['stage']
        summary['farm_selection']=dict(choice,cost=15,verified=True,evidence='two')
        if case=='switch_again':request('r2',1,'30013')
        return True
    app._configure_new_event_farm_from_live_inventory=select
    monkeypatch.setattr(farm,'current_intent',lambda _: {})
    monkeypatch.setattr(farm,'detail_balance',lambda *a:None)
    monkeypatch.setattr(farm,'read_balance',Mock(side_effect=[42,21,21,6]))
    calls=[]
    def fight(stage_code,times):
        calls.append(stage_code)
        if stage_code=='A-6':
            request(material='39999' if case=='unavailable' else '30012')
            if case=='previous_unknown':return False
        summary['farm']=dict(stage=stage_code,actual_runs=1,sanity_consumed=21 if stage_code=='A-6' else 15)
        return True
    app.mode_event=fight
    engine=NS(run_scope=lambda port:farm.drain(port,event,port.mode_event))
    with axis.daily(app,engine,tmp_path,'daily-x'):
        assert engine.run_scope(app) is (case=='ok')
    assert calls==(['A-6','A-7'] if case=='ok' else ['A-6'])
    if case=='ok':
        assert app._RUN_SUMMARY['funded_activity']['final_balance']==6
        assert axis.view(tmp_path/axis.STATE)['material']['stage']=='A-7'
    if case=='previous_unknown':app.goto_main_menu.assert_not_called()
