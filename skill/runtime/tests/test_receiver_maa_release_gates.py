from types import SimpleNamespace as N
from unittest.mock import Mock
import pytest
import ark
import receiver_goals_v1 as goals
import receiver_catalog_v1 as catalog
import maa_utility_custom_v1 as utility
from receiver_operations_v1 import binding
from voucher_exchange_plan_v1 import gui_plan
import receiver_gui_location_v1 as gui_location


def test_only_explicit_gui_location_uses_location_adapter(monkeypatch,tmp_path):
    import maa_connection_v1 as con
    import receiver_context_v1 as ctx
    monkeypatch.setattr(ark,'ROOT',tmp_path)
    monkeypatch.setattr(ctx,'integration',lambda _:None)
    path=tmp_path/ark.setup.BINDING
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_text('{}')
    data=dict(mumu_root='none',python='python',game_package='none')
    monkeypatch.setattr(ark.setup,'configured',lambda **kw:(data,{},{}))
    selected=dict(route='installed',active=str(tmp_path),source=str(tmp_path),runtime=str(tmp_path))
    plan=Mock(return_value=selected)
    monkeypatch.setattr(con,'plan',plan)
    monkeypatch.setattr(con,'validate_context',lambda c:tmp_path)
    def check(goal):
        assert gui_location._binding_context()==selected
        return dict(location_confirmed=True,submitted=False,game_actions=0)
    probe=Mock(side_effect=check)
    monkeypatch.setattr(gui_location,'locate',probe)
    assert ark.main(['locate','stronghold-badges'])==0
    plan.assert_called_once_with(tmp_path,data,(),launch=False)
    probe.assert_called_once_with('stronghold-badges')
    probe.side_effect=None
    probe.return_value={'status':'busy','location_confirmed':False}
    assert ark.main(['locate','stronghold'])==2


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


class _Selection:
    def __init__(self, node): self.node=node
    @property
    def IsSelected(self): return self.node.selected
    def Select(self): self.node.selected=True


class _Node:
    def __init__(self, name, *, enabled=True, visible=True):
        self.Name=name;self.IsEnabled=enabled;self.visible=visible;self.selected=False
    def GetSelectionItemPattern(self): return _Selection(self)
    def GetParentControl(self): return None


class _App:
    def __init__(self, nodes, *, queue=False, pids=(41,)):
        self.nodes=nodes;self.queue=queue;self.pids=set(pids);self.window=N(ProcessId=41,IsEnabled=True)
    def _maa_task_queue_running(self): return self.queue
    def _maa_process_ids(self): return self.pids
    def _find_real_maa_window(self, _ua): return self.window
    def _uia_descendants(self, _window, max_depth=10): return self.nodes
    def _uia_control_visible(self, node): return node.visible


class _Gui:
    def __init__(self, nodes): self.nodes=nodes;self.selected=[]
    def named(self, _window, label, _kind=None, _depth=10):
        return [node for node in self.nodes if node.Name==label and node.visible]
    def select(self, node): self.selected.append(node.Name);node.GetSelectionItemPattern().Select()
    def invoke(self, _node): raise AssertionError('locator must never invoke a button')


@pytest.mark.parametrize('goal', ['stronghold','stronghold-badges'])
def test_stronghold_locator_selects_only_idle_official_toolbox_path(goal):
    names=['MaaWpfGui.ViewModels.UI.ToolboxViewModel','牛杂','卫戍协议：盟约']
    nodes=[_Node(name) for name in names];app=_App(nodes);gui=_Gui(nodes)
    result=gui_location.locate(goal,app=app,gui=gui,ua=object(),
                               binding_context={'route':'installed','active':'C:/maa'},
                               image_of=lambda _:'C:/maa/MAA.exe')
    assert result['status']=='located' and result['location_confirmed'] is True
    assert result['selected_path']==names and result['submitted'] is False
    assert result['game_actions']==0 and result['started'] is False
    assert result['options_changed'] is False and gui.selected==names
    assert result['mode_selection']=='not_exposed_by_verified_local_uia'


def test_stronghold_locator_busy_or_ambiguous_never_selects():
    node=_Node('MaaWpfGui.ViewModels.UI.ToolboxViewModel');gui=_Gui([node])
    args=dict(gui=gui,ua=object(),binding_context={'route':'installed','active':'C:/maa'},
              image_of=lambda _:'C:/maa/MAA.exe')
    busy=gui_location.locate('stronghold',app=_App([node],queue=True),**args)
    assert busy['status']=='busy' and gui.selected==[]
    ambiguous=gui_location.locate('stronghold',app=_App([node],pids=(41,42)),**args)
    assert ambiguous['reason']=='maa_process_ambiguous' and gui.selected==[]


def test_stronghold_locator_hidden_target_returns_guidance_without_starting():
    names=['MaaWpfGui.ViewModels.UI.ToolboxViewModel','牛杂']
    nodes=[_Node(name) for name in names]+[_Node('卫戍协议：盟约',visible=False)]
    app=_App(nodes);gui=_Gui(nodes)
    result=gui_location.locate('stronghold-badges',app=app,gui=gui,ua=object(),
                               binding_context={'route':'installed','active':'C:/maa'},
                               image_of=lambda _:'C:/maa/MAA.exe')
    assert result['status']=='needs_guidance' and result['reason']=='hidden_control'
    assert result['selected_path']==names and result['started'] is False


def test_stronghold_locator_rejects_unbound_or_mismatched_maa_before_selecting():
    node=_Node('MaaWpfGui.ViewModels.UI.ToolboxViewModel');app=_App([node]);gui=_Gui([node])
    unbound=gui_location.locate('stronghold',app=app,gui=gui,ua=object(),
                                binding_context={},image_of=lambda _:'C:/maa/MAA.exe')
    assert unbound['reason']=='maa_binding_not_registered' and gui.selected==[]
    mismatch=gui_location.locate('stronghold',app=app,gui=gui,ua=object(),
                                 binding_context={'route':'installed','active':'C:/other'},
                                 image_of=lambda _:'C:/maa/MAA.exe')
    assert mismatch['reason']=='maa_binding_process_mismatch' and gui.selected==[]


def test_stronghold_locator_rejects_selection_without_readback(monkeypatch):
    names=['MaaWpfGui.ViewModels.UI.ToolboxViewModel','牛杂','卫戍协议：盟约']
    nodes=[_Node(name) for name in names];app=_App(nodes);gui=_Gui(nodes)
    monkeypatch.setattr(gui_location,'_is_selected',lambda _node:False)
    result=gui_location.locate('stronghold',app=app,gui=gui,ua=object(),
                               binding_context={'route':'installed','active':'C:/maa'},
                               image_of=lambda _:'C:/maa/MAA.exe')
    assert result['reason']=='selection_not_readback' and result['location_confirmed'] is False
