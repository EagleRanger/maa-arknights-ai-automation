"""Use the same login boundary as a portable install; no real game control."""
from types import SimpleNamespace as NS
import numpy as np
import pytest
import poll_frames_v1 as pf

@pytest.mark.parametrize('failure',['none','load','first_image','cancelled','dead'])
def test_cold_ocr_before_environment_without_replay(failure):
    events=[]
    cfg={'model':'PP-OCRv6-small','startup_timeout':45,'request_timeout':30}
    worker=NS(config=cfg,sequence=0,ready={'ready':True,'pid':77},process=None)
    if failure=='dead':worker.process=NS(poll=lambda:1)
    def start():
        events.append('handshake')
        assert cfg['startup_timeout']==180 and cfg['request_timeout']==30
        if failure=='load':raise TimeoutError('slow startup')
        worker.process=NS(poll=lambda:None)
    worker.start=start
    class Engine:
        def __call__(self,frame):
            events.append('inference')
            assert isinstance(frame,np.ndarray) and cfg['request_timeout']==150
            if failure=='first_image':raise TimeoutError('slow detector')
            if failure=='cancelled':raise KeyboardInterrupt
            worker.sequence+=1
            return [],0.1
    engine=Engine();engine.worker=worker
    def ensure():
        assert cfg['request_timeout']==30 and cfg['startup_timeout']==45
        events.append('environment')
        return True
    app=NS(_ocr_engine=engine,_RUN_MUTEX_HANDLE=object(),ensure_env=ensure,_RUN_SUMMARY={})
    with pf.ready_ocr(app):
        if failure=='none':
            assert app.ensure_env() and app.ensure_env()
            assert events==['handshake','inference','environment','environment']
        else:
            with pytest.raises((KeyboardInterrupt,TimeoutError,RuntimeError)):app.ensure_env()
            if failure!='cancelled':
                with pytest.raises(RuntimeError):app.ensure_env()
            assert 'environment' not in events and events.count('handshake')<=1
    assert cfg['startup_timeout']==45 and cfg['request_timeout']==30 and app.ensure_env is ensure

def test_no_warmup_without_control_and_keep_foreign_engine():
    for owner in (None,1):
        app=NS(_RUN_MUTEX_HANDLE=owner,_ocr_engine=object(),ensure_env=lambda:'ok',_RUN_SUMMARY={})
        with pf.ready_ocr(app):
            assert app.ensure_env()=='ok'
            assert not app._RUN_SUMMARY
