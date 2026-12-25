"""Cost and time limits of tools/modal_bench.py with a stand-in for Modal: nothing is launched."""
import importlib.util,re,sys
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture
def bench(monkeypatch,tmp_path):
    same=lambda *a,**k:lambda target:target
    class Image:
        def __getattr__(self,name):return lambda *a,**k:self
    monkeypatch.setitem(sys.modules,'modal',SimpleNamespace(Image=Image(),App=lambda *a,**k:SimpleNamespace(cls=same,local_entrypoint=same),enter=same,method=same))
    spec=importlib.util.spec_from_file_location('modal_bench_under_test',ROOT/'tools/modal_bench.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    module.calls=[]
    class Remote:
        def __getattr__(self,name):
            def starmap(items):module.calls.extend([name]*len(items));return [{} for _ in items]
            return SimpleNamespace(remote=lambda *a:module.calls.append(name) or {},starmap=starmap)
    module.Bench=SimpleNamespace(with_options=lambda **k:Remote);monkeypatch.setattr(module,'ROOT',tmp_path);return module


@pytest.mark.parametrize('suite',['smoke','latency','pytest','sweep','stability'])
def test_the_upper_bound_covers_every_remote_call(bench,capsys,suite):
    bench.main(suite=suite,gpu='L4',seeds='7,101,102',max_usd=100.)
    shown=float(re.search(r'upper bound \$([0-9.]+)',capsys.readouterr().out)[1])
    assert len(bench.calls)>1 and shown==bench.estimate_usd('L4',bench.TIMEOUT_S,len(bench.calls))


def test_a_run_that_could_cost_more_than_allowed_is_not_launched(bench):
    with pytest.raises(SystemExit,match='exceeds --max-usd'):bench.main(suite='latency',gpu='L4',max_usd=1.)
    assert not bench.calls


@pytest.mark.parametrize('duration',[1200.,1080.,0.,-5.,float('nan')])
def test_a_duration_the_container_cannot_finish_is_refused_before_launch(bench,duration):
    with pytest.raises(SystemExit,match='--duration'):bench.main(suite='stability',gpu='T4',duration=duration,max_usd=100.)
    assert not bench.calls


@pytest.mark.parametrize('suite,duration',[('stability',900.),('smoke',1200.)])
def test_the_default_duration_still_runs_and_other_suites_ignore_it(bench,suite,duration):
    bench.main(suite=suite,gpu='T4',duration=duration,max_usd=100.);assert 'pipeline' in bench.calls
