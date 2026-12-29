"""No device: verify catalog consistency, capability boundaries and per-run rollback."""
import json
from types import SimpleNamespace as NS
import pytest
import navigation_routes_v1 as n


def tree():
    return json.loads(n.TREE.read_text(encoding='utf8'))


def test_policy():
    rows,routes=n.validate(tree())
    assert n.lineage('stage')==['home','terminal','story','music','chapter','map','stage']
    assert n.lineage('weekly')==['home','terminal','routine','weekly']
    assert n.lineage('rooms')==['home','base','rooms']
    assert not [row for row in tree()['quick_targets'] if row['target']=='depot']
    assert len([q for q in tree()['quick_targets'] if q['maa']])==7
    assert {v for k,v in tree()['aliases'].items() if k.startswith('stronghold_')}=={'stronghold'}
    for source in ('loading','running','icon_row','dialog','account'):
        p=n.plan(source,'terminal')
        assert not p['candidates'] and p['fallback']=='hold' and p['game_actions']==0
    assert n.plan('home','event_shop')['method']=='match_live_entry'
    assert n.plan('terminal','terminal')['method']=='verify_current'
    assert all(n.lineage(key)[0] in ('boot','home','quick','gate') for key in rows)


@pytest.mark.parametrize('bad',['duplicate','cycle','target','dangling','unregistered'])
def test_broken_or_redirected_routes_never_tap(tmp_path,monkeypatch,bad):
    cfg=tree()
    if bad=='duplicate':cfg['nodes'].append(cfg['nodes'][0])
    if bad=='cycle':cfg['nodes'][0][1]='start'
    if bad=='target':cfg['routes'][0]['target']='shop'
    if bad=='dangling':cfg['quick_targets'][0]['target']='unknown'
    if bad=='unregistered':cfg['routes'][1]['id']='force_pay'
    path=tmp_path/'catalog.json'
    path.write_text(json.dumps(cfg),encoding='utf8')
    monkeypatch.setattr(n,'TREE',path)
    n.catalog.cache_clear()
    try:
        with pytest.raises(ValueError):n.catalog()
        assert not n.enabled(NS(_RUN_SUMMARY={}),'quick_terminal')
    finally:n.catalog.cache_clear()


def test_switches_preserve_original(monkeypatch):
    a=NS(_RUN_SUMMARY={})
    monkeypatch.setenv('ARK_NAVIGATION_MODE','legacy')
    assert not n.enabled(a,'terminal_home')
    assert n.plan('quick','terminal')['candidates']==[]
    monkeypatch.setenv('ARK_NAVIGATION_MODE','auto')
    monkeypatch.setenv('ARK_NAVIGATION_DISABLE','terminal_home, base_trust')
    assert n.plan('quick','terminal')['candidates']==['quick_terminal']
    assert not n.enabled(a,'base_trust')
    assert n.enabled(a,'quick_terminal')
    n.record(a,'quick_terminal','fallback')
    assert not n.enabled(a,'quick_terminal') and n.enabled(a,'terminal_present')
    assert n.enabled(NS(_RUN_SUMMARY={}),'quick_terminal')
