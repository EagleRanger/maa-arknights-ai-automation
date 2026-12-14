"""Receiver first-run regressions: no emulator, no account or package writes."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest
import mumu_install_v1 as layout
from terminal_affairs_v1 import routine_tab
from daily_runtime_target_v1 import select_instance
import receiver_setup_v1 as setup


def test_nx_legacy_and_mismatched_android(tmp_path):
    legacy=tmp_path/'shell/adb.exe'
    modern=tmp_path/'nx_device/15.0/shell/adb.exe'
    for f in (legacy,modern):
        f.parent.mkdir(parents=True)
        f.touch()
    assert layout.adb_path(tmp_path,'15.0')==str(modern)
    assert layout.adb_path(tmp_path,'12.0')==str(legacy)
    with patch.object(layout.subprocess,'run',side_effect=[
            SimpleNamespace(returncode=3221225781,stdout=b''),
            SimpleNamespace(returncode=0,stdout=b'Android Debug Bridge version 1')]) as run:
        assert layout.adb_path(tmp_path,'15.0',validate=True)==str(legacy)
        assert all(c.args[0][1:]==['version'] for c in run.call_args_list)


def test_same_index_is_not_same_instance():
    target=dict(created_timestamp='111',android_version='15.0')
    row=dict(index='0',created_timestamp=111,android_version='15.0')
    assert select_instance({'0':row},target)==row
    with pytest.raises(ValueError):
        select_instance({'0':dict(row,created_timestamp=222)},target)


def test_tab_text_negative_and_ambiguity():
    assert routine_tab(None,[('长期探索',1118,1000),('常态化事务',960,1003)])==(960,1003)
    assert routine_tab(None,[('常态事务代理卡',960,998)]) is None
    assert routine_tab(None,[('常态事务',963,996),('常态化事务',1200,1000)]) is None


def test_themed_resource_progress_waits_without_clicking():
    from game_update_judgement_v1 import judge
    def j(*texts):
        return judge([(t,100,100) for t in texts])
    a=j('清除缓存','网络检测','正在释放神经递质','（1387MB／2262MB）','61％')
    b=j('清除缓存','网络检测','（1388MB／2262MB）','61％')
    assert a['kind']==b['kind']=='resource_update_progress' and b['percent']>a['percent']
    assert j('正在释放神经递质','61%')['kind']=='not_update'
    assert j('清除缓存','网络检测','(1387MB/2262MB)','9%')['kind']=='not_update'


def test_hash_mismatch_remains_blocked(tmp_path):
    import hashlib,json
    src=tmp_path/'foo.py'
    src.write_bytes(b'x\r\n')
    m={'kind':'source-integrity-only','files':[{'path':'foo.py','sha256':hashlib.sha256(b'x\n').hexdigest()}]}
    (tmp_path/'SOURCE_MANIFEST.json').write_text(json.dumps(m),encoding='utf-8')
    with pytest.raises(ValueError,match='行尾'):
        setup.integrity(tmp_path)
    src.write_bytes(b'y\n')
    with pytest.raises(ValueError,match='源码已改变'):
        setup.integrity(tmp_path)


def test_download_metadata_must_identify_arknights():
    from tools import download_bili_apk_v1 as d
    from unittest.mock import Mock
    response=Mock()
    with patch.object(d.requests,'get',return_value=response):
        response.json.return_value={'code':0,'data':{'title':'明日方舟','android_download_link':'confirmed'}}
        assert d.current_link()=='confirmed'
        response.json.return_value['data']['title']='明日方舟：终末地'
        with pytest.raises(ValueError):
            d.current_link()


def test_cdn_redirect_must_preserve_official_apk_identity():
    from tools import download_bili_apk_v1 as d
    from unittest.mock import Mock
    u='https://pkg.biligame.com/games/test.apk'
    redirect=Mock(is_redirect=True,headers={'Location':'https://edge.jomodns.com/r/pkg.biligame.com/games/test.apk?signed=1'})
    ok=Mock(is_redirect=False)
    with patch.object(d.requests,'get',side_effect=[redirect,ok]):
        assert d.download_response(u,{}) is ok
    for redirect_url in ('https://edge.jomodns.com/other.apk','https://example.com/test.apk',
                         'http://pkg.biligame.com/games/test.apk'):
        redirect.headers['Location']=redirect_url
        with patch.object(d.requests,'get',return_value=redirect) as get, pytest.raises(ValueError):
            d.download_response(u,{})
        assert get.call_count==1
