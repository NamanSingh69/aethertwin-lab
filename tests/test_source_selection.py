"""select_source must not destroy the running source for one that does not open (the capture node holds one session)."""
import sys,types
from types import SimpleNamespace
import numpy as np
import pytest

from command_center import runtime as rm


class Source:
    def __init__(self,name,terminal=False):self.name=name;self.terminal=terminal;self.closed=False
    def __iter__(self):return self
    def __next__(self):raise StopIteration
    def __len__(self):return 3
    def close(self):self.closed=True


class Closable:
    def __init__(self,*a,**k):self.closed=False
    def close(self):self.closed=True


@pytest.fixture
def rig(tmp_path,monkeypatch):
    """A BrowserRuntime whose pipeline, assets and live devices are fakes; `opens` scripts what each live open does."""
    opens=[];recorders=[]
    pipeline=types.ModuleType('core.pipeline')
    twin=SimpleNamespace(poses=[np.eye(4)]);grid=SimpleNamespace(origin=np.zeros(3),upper=np.ones(3))
    pipeline.load_commissioned_assets=lambda path:(twin,Closable(),grid)
    pipeline.build_commissioned_assets=None;pipeline.LabPipeline=lambda *a,**k:Closable()
    pipeline.read_commissioning_provenance=lambda path:{'live_reference_eligible':True}
    monkeypatch.setitem(sys.modules,'core.pipeline',pipeline)
    import core.bounded_acquisition,core.recording,ingestion.live_source
    class Buffered(Source):
        def __init__(self,live,**k):
            if live.name=='unbufferable':raise RuntimeError('no node')
            super().__init__(live.name);self.live=live;self.sink=k['raw_sink']
        def start(self):return self
        def close(self):self.closed=True;self.live.close()
    def open_live(config,root):
        step=opens.pop(0)
        if isinstance(step,Exception):raise step
        return Source(step)
    def start_recording(path,*a,**k):
        assert not path.exists(),'a recording segment folder was reused'
        path.mkdir(parents=True);recorder=Closable();recorder.path=path;recorders.append(recorder);return recorder
    monkeypatch.setattr(core.bounded_acquisition,'BufferedAcquisition',Buffered)
    monkeypatch.setattr(ingestion.live_source,'open_live_source',open_live)
    monkeypatch.setattr(core.recording,'start_raw_recording',start_recording)
    monkeypatch.setattr(core.recording,'tree_bytes',lambda path:0)
    monkeypatch.setattr(rm,'export_twin_assets',lambda *a,**k:{})
    monkeypatch.setattr(rm,'file_revision',lambda path:'rev')
    import core.resources
    monkeypatch.setattr(core.resources,'freeze_startup_heap',lambda:None)
    checkpoint=tmp_path/'model.pt';checkpoint.write_bytes(b'x')
    config={'live':{'capture_bringup':True},'planning':{},'simulation':{},'mapping':{}}

    def make(mode,source,record=False):
        r=object.__new__(rm.BrowserRuntime)
        r.original_config=config;r.checkpoint=checkpoint;r.requested_twin=tmp_path;r.root=tmp_path;r.output=tmp_path/'out'
        r.asset_root=tmp_path/'assets';r.asset_root.mkdir(exist_ok=True);r.recordings={}
        r.record_root=tmp_path/'raw' if record else None;r._record_segment=0;r.recorder=Closable() if record else None
        r._stop=__import__('threading').Event();r.duration=None;r.max_frames=None;r.mode=mode;r.source=source;r.pipeline=Closable();r.iterator=iter(source);r.halo=None;r.controls=None
        r.recording_id='sample';r.live_reopener=None;r.frame_errors=rm.FrameErrorPolicy();r.error=None;r.completed=False;r.source_active=True;r.paused=False
        if mode=='live':
            def reopen():return rm_open_previous(opens,Buffered,r.recorder)
            r.live_reopener=rm.LiveSourceReopener(reopen)
        return r
    return SimpleNamespace(make=make,opens=opens,recorders=recorders)


def rm_open_previous(opens,buffered,sink):
    """The previous live source's own opener, as _open left it on the reopener."""
    step=opens.pop(0)
    if isinstance(step,Exception):raise step
    return buffered(Source(step),raw_sink=sink)


def select(runtime,source):runtime._apply(SimpleNamespace(action='select_source',payload={'source':source}))


def test_a_live_source_that_does_not_open_leaves_the_running_source_alone(rig):
    old=Source('sim');r=rig.make('sim',old);old_pipeline=r.pipeline;rig.opens.append(RuntimeError('Pi does not answer'))
    with pytest.raises(RuntimeError,match='Pi does not answer'):select(r,'live')
    assert r.source is old and not old.closed and not old_pipeline.closed and r.mode=='sim' and r.source_active


def test_reselecting_a_healthy_live_source_changes_nothing(rig):
    old=Source('node');r=rig.make('live',old);rig.opens.append('second session')
    with pytest.raises(ValueError,match='already selected'):select(r,'live')
    assert r.source is old and not old.closed and rig.opens==['second session']


def test_a_failed_live_reselect_reopens_the_previous_source_and_says_so(rig):
    old=Source('node',terminal=True);r=rig.make('live',old);rig.opens.extend([RuntimeError('Pi does not answer'),'again'])
    with pytest.raises(RuntimeError,match='Pi does not answer.*previous live source was reopened'):select(r,'live')
    assert old.closed and r.source.name=='again' and not r.source.closed and r.mode=='live' and r.source_active
    assert r.iterator is r.source


def test_when_the_previous_source_cannot_be_reopened_either_the_loop_keeps_a_dead_source_to_retry(rig):
    old=Source('node',terminal=True);r=rig.make('live',old)
    rig.opens.extend([RuntimeError('Pi does not answer'),RuntimeError('still gone')])
    with pytest.raises(RuntimeError,match='could not be reopened.*still gone'):select(r,'live')
    assert old.closed and r.source is not old and r.source.terminal and not r.source_active
    with pytest.raises(RuntimeError,match='not open'):next(r.iterator)
    rig.opens.append('back')  # the ordinary reopen path recovers it
    assert r.live_reopener.maybe_reopen(r.source,now=100.).name=='back'


def test_a_failed_select_keeps_the_old_recording_open_and_never_reuses_a_segment_folder(rig):
    old=Source('sim');r=rig.make('sim',old,record=True);old_recorder=r.recorder
    rig.opens.extend(['unbufferable','node'])
    with pytest.raises(RuntimeError,match='no node'):select(r,'live')
    assert r.recorder is old_recorder and not old_recorder.closed and not old.closed and rig.recorders[0].closed
    select(r,'live')
    assert r.mode=='live' and old.closed and old_recorder.closed and r.recorder is rig.recorders[1]
    assert rig.recorders[0].path!=rig.recorders[1].path and r.source.sink is rig.recorders[1]


def run_loop(r,turns=8):
    """The real pipeline thread body for a few turns (it cannot hang: the control drain stops it)."""
    import threading
    counter=iter(range(turns));r._stop=threading.Event()
    r.controls=SimpleNamespace(drain=lambda apply:next(counter,None) is None and r._stop.set(),status=lambda:{})
    r.duration=None;r.steps=0;r.max_frames=None;r.pipeline=None;r._run()


def test_a_spent_reopen_budget_is_renewed_by_the_operator_and_the_cause_stays_visible(rig,monkeypatch):
    def no_sweep_yet(self):raise TimeoutError('no sweep yet')
    monkeypatch.setattr(Source,'__next__',no_sweep_yet)
    old=Source('node',terminal=True);r=rig.make('live',old);r.live_reopener.spent=r.live_reopener.max_reopens
    r.error='RuntimeError: the link died';r.paused=True
    rig.opens.extend([RuntimeError('Pi does not answer'),RuntimeError('still gone'),'back'])
    with pytest.raises(RuntimeError,match='could not be reopened'):select(r,'live')
    assert r.error=='RuntimeError: the link died' and not r.live_reopener.exhausted
    run_loop(r)
    assert rig.opens==[] and r.source.name=='back' and r.error is None and r.source_active and not r.paused


def test_a_lost_source_shows_the_selection_error_until_a_source_is_open(rig):
    r=rig.make('live',Source('node',terminal=True))
    rig.opens.extend([RuntimeError('Pi does not answer'),RuntimeError('still gone')]+[RuntimeError('later')]*30)
    with pytest.raises(RuntimeError):select(r,'live')
    assert 'Pi does not answer' in r.error and 'still gone' in r.error
    cause=r.error;r.live_reopener.backoff=0.;run_loop(r,turns=4)
    assert r.error==cause and not r.source_active


def test_a_live_source_that_does_not_open_copies_no_twin_into_a_new_segment(rig,tmp_path):
    r=rig.make('sim',Source('sim'),record=True);rig.opens.append(RuntimeError('Pi does not answer'))
    with pytest.raises(RuntimeError,match='Pi does not answer'):select(r,'live')
    assert rig.recorders==[] and r._record_segment==0 and not (tmp_path/'raw').exists()


def test_a_shutdown_during_a_failed_reselect_does_not_open_the_source_again(rig,monkeypatch):
    r=rig.make('live',Source('node',terminal=True))
    def closing(config,root):
        r._stop.set();raise RuntimeError('Pi does not answer')   # close() was called while the open was waiting
    monkeypatch.setattr(sys.modules['ingestion.live_source'],'open_live_source',closing)
    rig.opens.append('must stay unused')
    with pytest.raises(RuntimeError,match='Pi does not answer'):select(r,'live')
    assert rig.opens==['must stay unused'] and r.source is None
