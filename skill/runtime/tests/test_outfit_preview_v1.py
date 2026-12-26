"""Preview recognition is not a claim receipt, or permission to equip an outfit."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import permanent_progress_modules_v1 as progress
from reward_transition_v1 import outfit_layer

READY=[('BRAND',210,391),('EPOOUE',219,423),('FLOT',1277,558),
       ('一套新服饰',157,728),('干员',115,792),('穿戴',1740,926)]
HOME=[('源流堆栈',1688,74),('生命游戏',327,797),('常规行动',785,1050)]
TITLE=[('如何提升等级',1751,64),('距离解码进展',1446,120)]
BEFORE=TITLE+[('可领取',935,780),('一键领取',1745,974)]
AFTER=TITLE+[('报酬已领取',937,779)]
MATERIALS=[('获得物资',960,234),('示例时装',841,670)]
INTRO=[('SKIP',1807,54),('FLOT',767,541),('OUTFITS FOR OPERATORS',1138,539)]


def layer(rows):
    return outfit_layer(rows,' '.join(t for t,x,y in rows))


@pytest.mark.parametrize('label',['EPOQUE','EPOOUE','NEW LABEL',''])
def test_unseen_brand_ready(label):
    rows=READY[:1]+[(label,219,423)]+READY[2:]
    assert layer(rows)==dict(kind='outfit_ready',position=None)


@pytest.mark.parametrize('other',['服饰商店','购买','兑换','确认穿戴','衣橱','试穿','请选择','是否穿戴'])
def test_other_pages(other):
    assert layer(READY+[(other,100,90)]) is None


def test_never_treat_description_as_an_action():
    assert not layer(READY[:-1]+[('穿戴者的魅力',957,967)])
    assert not layer(READY[:-1]+[('穿戴',223,330)])
    assert not layer(READY+[('穿戴',1730,925)])
    assert not layer(READY[1:])
    assert not layer(READY[3:])


def replay(monkeypatch, pages):
    app=SimpleNamespace(_maa_task_queue_running=lambda:False,POS_DISMISS=(960,960),
                        POS_BACK=(60,70),tap=Mock(),wait=Mock())
    port=progress.ProgressUI(app,'BlackFlow','.')
    stream=iter(pages)
    monkeypatch.setattr(port,'capture',lambda tag:dict(items=next(stream)))
    return port,app.tap


def test_blackflow_current_consumer(monkeypatch):
    port,tap=replay(monkeypatch,[HOME,BEFORE,INTRO,READY,MATERIALS,AFTER,AFTER,HOME])
    result=port.rewards()
    assert result['proof']=='reward_reveal_and_same_slot'
    assert result['after']['pending']==0 and result['home_confirmed_after']
    assert [c.args for c in tap.call_args_list]==[(1688,74),(1745,974),(1807,54),
                                                  (960,960),(960,960),(60,70)]


def test_unchanged_claim_not_replayed(monkeypatch):
    port,tap=replay(monkeypatch,[HOME,BEFORE,INTRO,READY,MATERIALS,BEFORE])
    with pytest.raises(RuntimeError,match='effect unchanged'):
        port.rewards()
    assert sum(c.args==(1745,974) for c in tap.call_args_list)==1
