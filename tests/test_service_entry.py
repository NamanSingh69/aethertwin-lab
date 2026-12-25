"""Vite development origins are trusted only with --dev-origins, and JSON endpoints require application/json."""
import sys,types
from types import SimpleNamespace
import pytest

DEV={'http://127.0.0.1:5173','http://localhost:5173'}


def launch(monkeypatch,tmp_path,*flags,seen=None):
    """command_center.__main__ with the model, service and server replaced; returns the origins create_app received."""
    seen={} if seen is None else seen
    def fake(name,**attributes):
        module=types.ModuleType(name);module.__dict__.update(attributes);monkeypatch.setitem(sys.modules,name,module)
    fake('torch',set_num_threads=lambda n:None,cuda=SimpleNamespace(is_available=lambda:False))
    fake('uvicorn',run=lambda *a,**k:None)
    runtime=SimpleNamespace(recordings={},twin_path=tmp_path,asset_root=tmp_path,error=None,close=lambda:None)
    fake('command_center.runtime',BrowserRuntime=lambda *a,**k:runtime)
    fake('command_center.service',create_app=lambda *a,**k:seen.update(k),SceneHub=lambda *a:None)
    fake('command_center.commissioning',CommissioningManager=lambda *a,**k:seen.update(k))
    monkeypatch.setenv('OMP_NUM_THREADS','1');monkeypatch.setenv('MKL_NUM_THREADS','1')
    from command_center.__main__ import main
    main(['--device','cpu','--output',str(tmp_path),*flags])
    return set(seen['allowed_origins'])


def test_development_origins_are_not_trusted_by_default(monkeypatch,tmp_path):
    assert launch(monkeypatch,tmp_path)==set()
    assert launch(monkeypatch,tmp_path,'--allowed-origin','https://gate.local')=={'https://gate.local'}


def test_dev_origins_flag_trusts_the_vite_dev_server(monkeypatch,tmp_path):
    assert launch(monkeypatch,tmp_path,'--dev-origins')==DEV


@pytest.mark.parametrize('content_type',[None,'text/plain','application/x-www-form-urlencoded'])
def test_json_endpoints_refuse_other_content_types(content_type):
    from fastapi.testclient import TestClient
    from command_center.service import create_app
    with TestClient(create_app(),client=('127.0.0.1',50000),base_url='http://127.0.0.1') as client:
        headers={} if content_type is None else {'content-type':content_type}
        body=b'{"request_id":"x","map_revision":"unversioned","expected_revision":0,"action":"pause","payload":{}}'
        assert client.post('/api/v2/commands',content=body,headers=headers).status_code==415
        assert client.post('/api/v2/session',content=b'{"token":"x"}',headers=headers).status_code==415
        assert client.app.state.controls.revision==0
        headers={'content-type':'Application/JSON; charset=utf-8'}
        assert client.post('/api/v2/commands',content=body,headers=headers).status_code==202


def test_relative_commissioning_paths_start_at_the_callers_folder(monkeypatch,tmp_path):
    """Like --input. The registry would otherwise join them to the program's own folder."""
    monkeypatch.chdir(tmp_path);seen={}
    launch(monkeypatch,tmp_path,'--calibration-correspondences','data.npz','--commissioning-static-recording','takes/one',seen=seen)
    assert seen['correspondence_files']['measured-input']['path']==tmp_path.resolve()/'data.npz'
    assert seen['sources']['static-input']['input_path']==tmp_path.resolve()/'takes/one'
