"""The exit code of tests/run_commissioning_evidence.py, with a fake job manager (the real run spawns six workers)."""
import runpy
import sys
from pathlib import Path
import pytest

pytest.importorskip('cv2')


@pytest.mark.parametrize('broken,code',[(None,0),('coverage',1)])
def test_a_failed_job_fails_the_run(tmp_path,monkeypatch,broken,code):
    class Manager:
        def __init__(self,*args,**kwargs):pass
        def start(self):pass
        def close(self):pass
        def submit(self,data,operator):return {'id':data['kind'],'status':'failed' if data['kind']==broken else 'completed','promotion_performed':False}
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS'):monkeypatch.setenv(name,'2')
    monkeypatch.setattr('command_center.commissioning.CommissioningManager',Manager)
    script=Path(__file__).with_name('run_commissioning_evidence.py');monkeypatch.setattr(sys,'argv',[str(script),'--output',str(tmp_path/'out')]);exit_code=0
    try:runpy.run_path(str(script),run_name='__main__')
    except SystemExit as stop:exit_code=stop.code or 0
    assert exit_code==code and (tmp_path/'out'/'report.json').is_file()
