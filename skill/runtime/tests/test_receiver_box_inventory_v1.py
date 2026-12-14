from pathlib import Path
import json
from types import SimpleNamespace as N
from unittest.mock import Mock,patch
from datetime import datetime,timezone,timedelta
import pytest
from receiver_box_v1 import box_from_callbacks
from module_inventory_v1 import inventory,census,ordered
from receiver_goals_v1 import compile_goal
from receiver_catalog_v1 import validate

def operator(id='char_a',name='甲',elite=2,level=50):
    return dict(id=id,name=name,own=True,elite=elite,level=level)
def event(ops,**kw):
    return dict(msg=20003,details=dict(taskchain='OperBox',taskid=7,what='OperBoxInfo',
        details={'own_opers':ops,'done':True,**kw}))
def test_only_complete_bound_native_box():
    x=operator()
    assert box_from_callbacks([event([x])],7)==[x]
    for bad in ([event([x],done=False)],[event([x,x])],[event([x],all_opers=[operator('other')])],
                [event([dict(x,elite=None)])]):
        with pytest.raises(ValueError):box_from_callbacks(bad,7)
    with pytest.raises(ValueError):box_from_callbacks([event([x])],8)
    variant=dict(id='alternate',name='另一个形态',own=True)
    extra=box_from_callbacks([event([x],all_opers=[x,variant])],7)[1]
    assert extra['own'] is True and extra['elite'] is None and extra['level'] is None

def test_scanner_reuses_operator_list_return_and_rejects_account_change(tmp_path):
    from receiver_box_v1 import fresh_box
    from operator_account_progress_v1 import read_operator_progress,store_for
    f=tmp_path/'callbacks.json';f.write_text(json.dumps([event([operator('char_123_sample')])]),encoding='utf8')
    app=N(BASE=tmp_path,_RUN_MUTEX_HANDLE=1,_maa_task_queue_running=lambda:False,goto_main_menu=Mock())
    account={'client':'c','uid':'1234567'}
    marks=[tmp_path/(name+'.png') for name in ('a','b','c','d','z','w')]
    for path in marks:path.write_bytes(b'verified-home-'+path.name.encode())
    with patch('operator_training_return_v1.return_home',return_value=True) as back,\
         patch('maa_utility_custom_v1._submit',return_value=dict(callbacks=str(f),taskid=7,status='native_completed_effect_pending')),\
         patch('operator_home_labels_v1.observe_account',side_effect=[(account,marks[:2]),(account,marks[2:4]),
                              (account,marks[:2]),({'client':'c','uid':'7654321'},marks[4:])]):
        assert fresh_box(app,tmp_path)['own_opers'][0]['name']=='甲'
        assert back.call_count==2
        with pytest.raises(ValueError,match='账号'):fresh_box(app,tmp_path)
    assert 'char_123_sample' in read_operator_progress(store_for(app,account))['operators']
    assert not read_operator_progress(store_for(app,{'client':'c','uid':'7654321'}))['operators']

def test_shortlist_reused_only_by_same_owner_device_and_client(tmp_path):
    import receiver_box_v1 as box
    a=N(_RUN_MUTEX_HANDLE=5,PKG='test',DEVICE='instance-1',_maa_task_queue_running=lambda:False)
    sample=dict(account={'client':'test','uid':'12345678'},identity_evidence=['home'],
                own_opers=[operator()],evidence='callback')
    box.remember_for_discovery(a,sample)
    with patch.object(box,'fresh_box',return_value={'new':True}) as scan:
        assert box.discovery_box(a,tmp_path)['source']=='same_owner_verified_shortlist'
        scan.assert_not_called()
        a._RUN_MUTEX_HANDLE=6
        assert box.discovery_box(a,tmp_path)=={'new':True}
        a._RUN_MUTEX_HANDLE=5;a.DEVICE='instance-2'
        assert box.discovery_box(a,tmp_path)=={'new':True}

def config():
    def row(id,code,level,at):
        return dict(type='ADVANCED',charId=id,typeName1='ABC',typeName2=code,
            uniEquipName='名'+code,unlockEvolvePhase='PHASE_2',unlockLevel=level,uniEquipGetTime=at)
    return dict(equipDict={'a':row('char_a','X',60,1),'b':row('char_b','X',50,1),
        'c':row('char_c','X',40,1),'d':row('char_d','X',50,1),'future':row('char_a','Y',60,9999999999),
        'base':dict(type='INITIAL')})

def test_thresholds_differ_and_do_not_imply_an_unlocked_module():
    v=inventory(config(),{'own_opers':[operator(),operator('char_b','乙',1,80),
        operator('char_c','丙',2,40),operator('char_other','无')]},now=100)
    assert (v['released_operators'],v['released_branches'])==(4,4)
    assert v['not_owned']==['char_d'] and v['owned_no_released_branch']==['char_other']
    assert [o['branches'][0]['readiness'] for o in v['owned']]==['needs_level','needs_promotion','needs_branch_read']
    assert 'verified_level' not in v['owned'][2]['branches'][0]

@pytest.mark.parametrize('goal,inputs,target',[
    ('module',{'action':'inspect'},'module.audit'),('module',{'action':'inspect','operator':'甲'},'module.audit'),
    ('module',{'scope':'all','preset':'zizai','prepare':True,'include_missions':True,'max_operators':3},'module.bulk'),
    ('module',{'operator':'娜仁图亚','target_level':3,'include_missions':True},'module.resolve'),
    ('paradox',{'scope':'all','max_clears':3},'operator.paradox')])
def test_real_player_routes(goal,inputs,target):
    t,v=compile_goal(goal,inputs);assert t==target;validate(t,v)

@pytest.mark.parametrize('goal,v',[('module',{'action':'inspect','prepare':True}),
    ('module',{'scope':'all','max_operators':0}),('module',{'scope':'all','operator':'甲'}),
    ('paradox',{'scope':'all','prepare':True}),('module',{'scope':'all','preset':'unknown'})])
def test_invalid_scope_never_defaults_to_full(goal,v):
    with pytest.raises(ValueError):
        task,params=compile_goal(goal,v);validate(task,params)


def test_readonly_census_returns_actionable_account_report_without_spending(tmp_path):
    import json
    ev=config()
    sample=[operator(),operator('char_b','乙',1,70),operator('char_c','丙',2,50)]
    who=dict(client='test',uid='12345678')
    session=N(app=N(BASE=tmp_path,MAA_ROOT=tmp_path),queue_idle=lambda:True,owns_control=lambda o:True,
              output=tmp_path/'out')
    (tmp_path/'resource').mkdir()
    (tmp_path/'resource/battle_data.json').write_text(json.dumps(dict(chars={})),encoding='utf8')
    ctx=N(owner='owner',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    with patch('module_inventory_v1.load_table',return_value=(ev,{})),patch('receiver_box_v1.fresh_box',
        return_value=dict(account=who,own_opers=sample,evidence='box')),patch('module_target_flow_v1.inspect_named',
        return_value=dict(status='ready',state='ready',verified_level=0)) as inspect,\
        patch('module_target_flow_v1.develop_named',side_effect=AssertionError('inventory spent resources')),\
        patch('operator_threshold_v1.ensure_threshold',side_effect=AssertionError('inventory levelled')):
        res=census(session,{},ctx,{},'module.audit')
        assert res.status=='succeeded' and inspect.call_count==1
        text=Path(res.data['inventory']).read_text(encoding='utf8')
        assert all(s in text for s in ('需精英化','精二等级不足','可以开通','E2 Lv60','E2 Lv50'))


@pytest.mark.parametrize('state,missions,call',[('materials_short',False,True),
    ('missions_and_materials_short',True,True),('missions_and_materials_short',False,False),
    ('unlocked',True,False)])
def test_public_bulk_routes_shortage_to_same_named_flow(tmp_path,state,missions,call):
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True))
    app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    ctx=N(owner='one',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    (tmp_path/'resource').mkdir()
    (tmp_path/'resource/battle_data.json').write_text('{"chars":{}}',encoding='utf8')
    observed=dict(status=state,state=state,verified_level=2 if state=='unlocked' else 0)
    with patch('module_inventory_v1.load_table',return_value=(config(),{})),patch('receiver_box_v1.fresh_box',
        return_value=dict(account=who,own_opers=[operator(level=60)],evidence='box')),patch(
        'module_target_flow_v1.inspect_named',return_value=observed),patch('module_target_flow_v1.develop_named',
        return_value=dict(status='level_verified',verified_level=1,home_verified=True,spending_submitted=True)) as develop:
        _,run=binding('module.bulk')
        result=run(session,dict(target_level=1,include_missions=missions,max_operators=1),ctx,{},'module.bulk')
    assert bool(develop.call_count)==call, result
    if call:
        assert develop.call_args.args[1]['branch']=='ABC-X' and develop.call_args.kwargs['expected_account']==who


@pytest.mark.parametrize('first_status,first_level,want',[('level_verified',3,'succeeded'),
    ('materials_short',0,'partial'),('level_verified',1,'partial'),('ambiguous',3,'partial')])
def test_two_named_bulk_targets_share_one_box_keep_order_and_never_touch_others(tmp_path,first_status,first_level,want):
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True))
    app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    ctx=N(owner='one',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    (tmp_path/'resource').mkdir()
    (tmp_path/'resource/battle_data.json').write_text('{"chars":{}}',encoding='utf8')
    owned=[operator(level=90),operator('char_b','乙',level=90),operator('char_c','丙',level=90)]
    task,opts=compile_goal('module',dict(operators=['乙','甲'],target_level=3,include_missions=True))
    assert task=='module.bulk';validate(task,opts)
    with patch('module_inventory_v1.load_table',return_value=(config(),{})),patch('receiver_box_v1.fresh_box',
            return_value=dict(account=who,own_opers=owned,evidence='box')) as box,patch(
            'module_target_flow_v1.inspect_named',return_value=dict(status='ready',state='ready',verified_level=1)) as inspect,patch(
            'module_target_flow_v1.develop_named',side_effect=[
                dict(status=first_status,verified_level=first_level,home_verified=True,spending_submitted=first_status!='materials_short'),
                dict(status='level_verified',verified_level=3,home_verified=True,spending_submitted=True)]) as develop:
        _,run=binding(task)
        result=run(session,opts,ctx,{},task)
    box.assert_called_once()
    if first_status=='ambiguous':
        assert result.status=='partial' and result.data['next']=='reconcile_effect'
        assert [c.args[1]['name'] for c in develop.call_args_list]==['乙']
        return
    assert [c.args[1]['name'] for c in inspect.call_args_list]==['乙','甲']
    assert [c.args[1]['name'] for c in develop.call_args_list]==['乙','甲']
    assert result.status==want and json.loads(Path(result.data['details']).read_text(encoding='utf8'))['verified_targets']==(
        ['乙','甲'] if want=='succeeded' else ['甲'])


@pytest.mark.parametrize('values',[[],['甲','甲'],[' '],['甲',1],'甲'])
def test_empty_or_invalid_named_batch_never_falls_back_to_all(values):
    task,opts=compile_goal('module',dict(operators=values))
    with pytest.raises(ValueError):validate(task,opts)
    with pytest.raises(ValueError):compile_goal('module',dict(operators=['甲'],scope='all'))


def test_daily_option_and_independent_goal_share_implementation():
    from receiver_goals_v1 import daily_steps
    opts={'operators':['甲','乙'],'target_level':1,'include_missions':True}
    rows=daily_steps([dict(task='module',inputs=opts),dict(task='paradox',inputs={'scope':'all','max_clears':3})])
    assert [(r['task'],r['inputs']) for r in rows]==[compile_goal('module',opts),
        compile_goal('paradox',{'scope':'all','max_clears':3})]
    assert daily_steps(['module'])[0]['task']=='operator.modules'


def test_named_list_readonly_and_open_are_separate_goals():
    audit,inp=compile_goal('module',dict(action='inspect',operators=['甲','乙']))
    validate(audit,inp)
    assert audit=='module.audit' and inp=={'operators':['甲','乙']}
    with pytest.raises(ValueError):compile_goal('module',dict(action='inspect',operators=['甲','乙'],include_missions=True))


def test_mixed_batch_settles_only_in_scope_previous_payment_before_first_lookup(tmp_path):
    from account_progress_v1 import AccountProgress
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True));app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    ctx=N(owner='owner',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    store=AccountProgress(tmp_path/'runtime_state/accounts',who);store.folder.mkdir(parents=True,exist_ok=True)
    (tmp_path/'resource').mkdir();(tmp_path/'resource/battle_data.json').write_text('{"chars":{}}',encoding='utf8')
    (store.folder/'module_queue.json').write_text(json.dumps({n+':ABCX':dict(pending=dict(account=who,operator=n,
        branch='ABC-X',level=1)) for n in ('乙','丙')}),encoding='utf8')
    ops=[operator('char_'+k,n,level=90) for k,n in zip('abc','甲乙丙')]
    order=[]
    def settle(a,g,*_,**kw):
        order.append(('readback',g['name']));return dict(status='level_verified',verified_level=1)
    def inspect(a,g,*_,**kw):
        order.append(('inspect',g['name']));return dict(status='already_at_target',state='unlocked',verified_level=1)
    task,opts=compile_goal('module',dict(targets=[dict(operator=n,branch='ABC-X',target_level=1) for n in '甲乙']))
    with patch('module_inventory_v1.load_table',return_value=(config(),{})),patch('receiver_box_v1.fresh_box',
            return_value=dict(account=who,own_opers=ops,evidence='box')),patch('module_target_flow_v1.settle_pending_result',
            side_effect=settle),patch('module_target_flow_v1.inspect_named',side_effect=inspect),patch('module_target_flow_v1.develop_named') as pay:
        _,run=binding(task);value=run(session,opts,ctx,{},task)
    assert order[0]==('readback','乙') and all(n!='丙' for _,n in order) and not pay.called
    assert json.loads(Path(value.data['details']).read_text('utf8'))['paid_readbacks'][0]['operator']=='乙'


def test_mixed_batch_preserves_per_person_branch_and_requested_grade(tmp_path):
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True));app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    ctx=N(owner=1,deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    (tmp_path/'resource').mkdir();(tmp_path/'resource/battle_data.json').write_text('{"chars":{}}',encoding='utf8')
    owned=[operator(level=90),operator('char_b','乙',level=90),operator('char_c','丙',level=90)]
    goals=[dict(operator='乙',branch='ABC-X',target_level=3),dict(operator='甲',target_level=1),
           dict(operator='丙',branch='ABC-Z',target_level=2)]
    task,opts=compile_goal('module',dict(targets=goals,include_missions=True));validate(task,opts)
    with patch('module_inventory_v1.load_table',return_value=(config(),{})),patch('receiver_box_v1.fresh_box',
        return_value=dict(account=who,own_opers=owned,evidence='box')) as box,patch('module_target_flow_v1.inspect_named',
        return_value=dict(status='ready',state='ready',verified_level=0)),patch('module_target_flow_v1.develop_named',
        side_effect=lambda a,g,**kw:dict(status='level_verified',verified_level=g['target_level'],home_verified=True,spending_submitted=True)) as do:
        _,run=binding(task); value=run(session,opts,ctx,{},task)
    box.assert_called_once()
    assert [(c.args[1]['name'],c.args[1]['branch'],c.args[1]['target_level']) for c in do.call_args_list]==[('乙','ABC-X',3),('甲','ABC-X',1)]
    assert value.status=='partial' and json.loads(Path(value.data['details']).read_text('utf8'))['verified_targets']==['乙','甲']


@pytest.mark.parametrize('batch',[[],[{'operator':'甲','target_level':4}],[{'operator':'甲','branch':'?'}],
    [{'operator':'甲'},{'operator':'甲','branch':'ABC-Y'}]])
def test_invalid_per_person_batches_do_not_expand_scope(batch):
    with pytest.raises(ValueError):validate('module.bulk',{'targets':batch})


def test_full_readonly_resume_keeps_verified_rows_only_and_doesnt_search_again(tmp_path):
    who=dict(client='test',uid='12345678'); catalogue=config()
    owned=[operator(level=90),operator('char_b','乙',level=90)]
    box=dict(account=who,own_opers=owned,evidence='native')
    (tmp_path/'resource').mkdir();(tmp_path/'resource/battle_data.json').write_text('{"chars":{}}')
    frame=tmp_path/'verified.png';frame.write_bytes(b'original verified frame')
    branch=inventory(catalogue,box)['owned'][0]['branches'][0]
    earlier=dict(account=who,catalogue={},total_owned=2,attempted=[],opened=[],results=[
        dict(operator='甲',elite=2,level=90,state='classified',branches=[
             dict(branch,state='branch_unopened',verified_level=0,readback=dict(evidence=str(frame)))])])
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path)
    session=N(app=app,output=tmp_path/'out',owns_control=lambda _:True,queue_idle=lambda:True,verified_audit_resume=earlier)
    ctx=N(owner='new',deadline=(datetime.now(timezone.utc)+timedelta(minutes=3)).isoformat())
    with patch('module_inventory_v1.load_table',return_value=(catalogue,{})),patch('receiver_box_v1.fresh_box',return_value=box),patch(
          'module_target_flow_v1.inspect_named',return_value=dict(status='ready',state='ready',verified_level=0)) as inspect:
        out=census(session,{},ctx,{},'module.audit')
    assert [c.args[1]['name'] for c in inspect.call_args_list]==['乙']
    result=json.loads(Path(out.data['details']).read_text(encoding='utf8'))
    assert result['retained_verified_operators']==['甲'] and out.data['not_scanned_count']==0


@pytest.mark.parametrize('sibling',['verified','old_lower_bound','invisible','wrong_account','wrong_title'])
def test_public_audit_shares_only_exact_fresh_same_account_branch_evidence(tmp_path,sibling):
    from account_progress_v1 import AccountProgress
    from operator_module_queue_v1 import key,REV
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    event_data=config()
    event_data['equipDict']['a']['unlockLevel']=50
    event_data['equipDict']['a-y']=dict(event_data['equipDict']['a'],typeName2='Y',uniEquipName='名Y')
    frame=tmp_path/'frame.png';frame.write_bytes(b'saved-frame')
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True))
    app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    (tmp_path/'resource').mkdir()
    (tmp_path/'resource/battle_data.json').write_text(json.dumps(dict(chars={})),encoding='utf8')
    ctx=N(owner='owner',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    if sibling=='old_lower_bound':
        store=AccountProgress(tmp_path/'runtime_state/accounts',who)
        store.remember_verified(theme='OperatorProfile',capability=key(dict(name='甲',branch='ABC-Y')),
            revision=REV,progress=1,total=3,terminal_verified=False,run_id='old',
            evidence=[str(frame)],identity_evidence=[str(frame)])
    echo=dict(operator='甲',account=who,evidence=str(frame),identity_evidence=[str(frame)])
    y=dict(echo,branch='ABC-Y',module_title='名Y',status='branch_level_observed',state='unlocked',verified_level=2)
    if sibling=='wrong_account':y['account']=dict(who,uid='87654321')
    if sibling=='wrong_title':y['module_title']='不是同一分支'
    reads=[] if sibling in ('old_lower_bound','invisible') else [y]
    primary=dict(echo,branch='ABC-X',status='already_at_target',state='unlocked',verified_level=3,
                 related_branch_reads=reads)
    unknown=dict(status='branch_level_unverified',state='unknown',verified_level=None)
    with patch('module_inventory_v1.load_table',return_value=(event_data,{})),patch('receiver_box_v1.fresh_box',
        return_value=dict(account=who,own_opers=[operator()],evidence='box')),patch('module_target_flow_v1.inspect_named',
        side_effect=[primary,unknown]) as inspect,patch('module_target_flow_v1.develop_named') as spend:
        _,execute=binding('module.audit')
        result=execute(session,{'operator':'甲'},ctx,{},'module.audit')
    spend.assert_not_called()
    receipt=json.loads(Path(result.data['details']).read_text(encoding='utf8'))
    branch=receipt['results'][0]['branches'][1]
    assert len(inspect.call_args_list[0].kwargs['related_goals'])==1
    assert branch['branch']=='ABC-Y'
    if sibling=='verified':
        assert result.status=='succeeded' and inspect.call_count==1 and branch['verified_level']==2
        assert result.data['outstanding']==0
    else:
        assert result.status=='partial' and inspect.call_count==2 and branch['verified_level'] is None
        assert result.data['outstanding']==1
        if sibling=='old_lower_bound':assert branch['known_min_level']==1


def test_public_bound_audit_replays_dual_max_observed_in_module_management(tmp_path,monkeypatch):
    from PIL import Image
    import operator_home_labels_v1 as home
    import operator_optional_inspection_v1 as inspection
    import operator_readonly_locator_v1 as locator
    from operator_module_queue_v1 import profile
    from receiver_operations_v1 import binding
    who=dict(client='test',uid='12345678')
    op=operator(name='棘刺',level=90)
    # PP-OCRv6-small transcript from the real 棘刺 profile/management saved pair.
    # The fixture contains only public game labels and coordinates, never the account image.
    profile_rows=[('Thorns',112,707),('棘刺',162,803),('RANK7',1796,554),
                  ('STAGE 3',1796,818),('LOR∆',1662,869),('管理十',1797,870)]
    card_rows=[('“盐与沙”',1621,266),('基础数值变化',1620,321),('LORX',1391,329),('MAX',1393,399),
               ('沙蚀',1488,704),('LORΔ',1317,765),('AGE',1693,813),('MAX',1319,836)]
    goals=[('X','“盐与沙”'),('Δ','沙蚀')]
    assert profile(profile_rows,dict(name='棘刺',branch='LOR-Δ'),'Thorns')['level']==3
    assert profile(profile_rows,dict(name='棘刺',branch='LOR-X'),'Thorns')['level'] is None
    data=dict(equipDict={str(i):dict(type='ADVANCED',charId='char_a',typeName1='LOR',typeName2=b,
                uniEquipName=title,unlockEvolvePhase='PHASE_2',unlockLevel=60,uniEquipGetTime=1)
                for i,(b,title) in enumerate(goals)})
    room=tmp_path/'resource';room.mkdir()
    (room/'battle_data.json').write_text(json.dumps(dict(chars={'char_a':dict(name='棘刺',name_en='Thorns',
        profession='WARRIOR')})),encoding='utf8')
    proof=tmp_path/'frame.png';Image.new('RGB',(1920,1080),'gray').save(proof)
    game_frames={'profile':profile_rows,'branch':card_rows}
    open_page=Mock(return_value={'status':'operator_page_located'})
    monkeypatch.setattr(locator,'run',open_page)
    monkeypatch.setattr(home,'observe_account',lambda _: (who,[str(proof)]))
    monkeypatch.setattr(inspection,'frame',lambda a,p,tag:dict(screenshot=str(proof),items=game_frames[tag]))
    app=N(BASE=tmp_path,MAA_ROOT=tmp_path,goto_main_menu=Mock(return_value=True),
          _maa_task_queue_running=lambda:False,tap=Mock(),wait=lambda _:None)
    app.goto_main_menu._operator_domain_home=True
    session=N(app=app,queue_idle=lambda:True,owns_control=lambda _:True,output=tmp_path/'out')
    ctx=N(owner='owner',deadline=(datetime.now(timezone.utc)+timedelta(minutes=5)).isoformat())
    with patch('module_inventory_v1.load_table',return_value=(data,{})),patch('receiver_box_v1.fresh_box',
               return_value=dict(account=who,own_opers=[op],evidence='box')):
        _,execute=binding('module.audit')
        result=execute(session,{'operator':'棘刺'},ctx,{},'module.audit')
    assert result.status=='succeeded' and result.data['outstanding']==0
    receipt=json.loads(Path(result.data['details']).read_text(encoding='utf8'))
    assert [(v['branch'],v['verified_level']) for v in receipt['results'][0]['branches']]==[('LOR-X',3),('LOR-Δ',3)]
    assert open_page.call_count==1 and open_page.call_args.args[1:3]==('棘刺','Warrior')
    app.tap.assert_called_once_with(1797,870)  # management only, no unlock/confirm


def test_r3_named_fallback_and_paradox_own_threshold_are_player_routes():
    for kind,obj,task in [('module',{'operator':'不在推荐表的干员','target_level':3},'module.resolve'),
            ('paradox',{'operator':'暗索','prepare':True},'operator.paradox.prepare')]:
        t,v=compile_goal(kind,obj);assert t==task;validate(t,v)
