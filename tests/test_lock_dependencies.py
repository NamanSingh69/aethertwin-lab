"""Which locks tools/lock_dependencies.py writes. uv is replaced; the repository's own locks are never touched."""
import runpy,shutil,subprocess,sys
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('arguments,expected',[
    ([],['windows','ubuntu','ubuntu-cuda','windows-cuda']),  # the CUDA locks take their pins from the CPU locks, so those come first
    (['--platform','ubuntu'],['ubuntu']),(['--platform','windows-cuda'],['windows-cuda'])])
def test_all_means_every_lock(monkeypatch,tmp_path,arguments,expected):
    (tmp_path/'tools').mkdir();script=tmp_path/'tools/lock_dependencies.py';shutil.copy(ROOT/'tools/lock_dependencies.py',script)
    for name in ('windows','ubuntu'):(tmp_path/f'requirements-{name}.lock').write_text('numpy==1.0 \\\n')
    written=[]
    def fake_uv(command,cwd,**kwargs):
        name=command[command.index('--output-file')+1];assert Path(cwd)==tmp_path
        written.append(name);(tmp_path/name).write_text('--index-url https://pypi.org/simple\nnumpy==1.0 \\\n');return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess,'run',fake_uv);monkeypatch.setattr(sys,'argv',[str(script),*arguments])
    runpy.run_path(str(script),run_name='__main__')
    assert written==[f'requirements-{name}.lock' for name in expected]
