"""tools/verify_workflows.py with a fake subprocess: where its evidence may be written (no workflow is run)."""
import json
from pathlib import Path
from types import SimpleNamespace
from tools import verify_workflows


def test_evidence_may_be_written_outside_the_repository(tmp_path,monkeypatch):
    codes=[1,0,0,0,0]
    monkeypatch.setattr(verify_workflows.subprocess,'run',lambda command,**kw:SimpleNamespace(returncode=codes.pop(0)))
    monkeypatch.setattr(verify_workflows,'source_hashes',lambda:{})
    run=lambda *extra:verify_workflows.main(['--output',str(tmp_path/'out'),'--report',str(tmp_path/'report.json'),'--group','learning',*extra])
    checks=lambda:json.loads((tmp_path/'report.json').read_text(encoding='utf-8'))['checks']
    assert run()==2 and Path(checks()['pretrain']['log'])==tmp_path/'out'/'pretrain.log'
    assert run('--resume')==0 and all(c['passed'] for c in checks().values())
    assert Path(checks()['pretrain']['previous_attempts'][0]['log'])==tmp_path/'out'/'pretrain.attempt-1.log'
