"""What the runtime says and does around a re-select, a lost source and a stopped run."""
import threading,time
from types import SimpleNamespace
import pytest

from command_center import runtime as rm
from test_source_selection import rig,select,Source,run_loop  # noqa: F401  (rig is a fixture)


def no_sweep_yet(self):raise TimeoutError('no sweep yet')


def test_a_successful_reselect_starts_the_frame_error_count_again(rig):
    r=rig.make('live',Source('node'));r.error='20 bad sweeps';r.paused=True;r.frame_errors.consecutive=20
    rig.opens.append('fresh');select(r,'live')
    assert r.error is None and r.frame_errors.consecutive==0


@pytest.mark.parametrize('limit',['duration','max_frames'])
def test_a_run_that_reached_its_limit_refuses_a_live_reselect_and_touches_nothing(rig,limit):
    old=Source('node');r=rig.make('live',old);r.completed=True;r.paused=True;rig.opens.append('unused')
    if limit=='duration':r.duration=1.;r._started=time.monotonic()-5.
    else:r.max_frames=3;r.pipeline.frames=3
    with pytest.raises(ValueError,match='restart the service'):select(r,'live')
    assert r.source is old and not old.closed and rig.opens==['unused']


@pytest.mark.parametrize('second',['again',RuntimeError('still gone')])
def test_a_reselect_after_the_source_ended_consumes_or_retries_for_real(rig,second):
    r=rig.make('live',Source('node'));r.completed=True;r.paused=True
    rig.opens.extend([RuntimeError('Pi does not answer'),second])
    with pytest.raises(RuntimeError,match='Pi does not answer'):select(r,'live')
    assert not r.completed and not r.paused


def spin(r,seconds):
    """Loop turns in a fixed time: a waiting loop makes a few dozen, a busy one very many."""
    turns=[0];end=time.monotonic()+seconds;r._stop=threading.Event()
    def drain(apply):
        turns[0]+=1
        if time.monotonic()>end:r._stop.set()
    r.controls=SimpleNamespace(drain=drain,status=lambda:{});r.duration=None;r.steps=0;r.pipeline=None;r._run();return turns[0]


def test_with_reopening_off_a_lost_source_says_so_and_the_loop_waits(rig):
    r=rig.make('live',Source('node',terminal=True));r.live_reopener.max_reopens=0;r.frame_errors.max_consecutive=2
    rig.opens.extend([RuntimeError('x'),RuntimeError('y')])
    with pytest.raises(RuntimeError) as failure:select(r,'live')
    assert 'retrying' not in str(failure.value) and 'select Live again' in str(failure.value)
    assert spin(r,.5)<100


def test_an_operator_pause_survives_the_recovery_of_a_lost_source(rig,monkeypatch):
    monkeypatch.setattr(Source,'__next__',no_sweep_yet)
    r=rig.make('live',Source('node',terminal=True));rig.opens.extend([RuntimeError('x'),RuntimeError('y'),'back'])
    with pytest.raises(RuntimeError):select(r,'live')
    r._apply(SimpleNamespace(action='pause',payload={}))
    run_loop(r)
    assert r.source.name=='back' and r.error is None and r.paused


def test_an_outage_with_failing_reopens_reports_the_source_as_down_without_stopping(rig,monkeypatch):
    def dead(self):raise RuntimeError('acquisition failed')
    monkeypatch.setattr(Source,'__next__',dead)
    r=rig.make('live',Source('node',terminal=True));rig.opens.extend([RuntimeError('gone')]*8);r.live_reopener.backoff=60.
    run_loop(r,turns=2)
    assert r.source_active is False and r.error is None and not r.paused and not r.completed


def test_a_twin_copy_that_fails_partway_does_not_block_the_next_recording(rig,monkeypatch):
    import core.recording
    working=core.recording.start_raw_recording
    def partway(path,*a,**k):path.mkdir(parents=True);raise OSError('disk full while copying the twin')
    r=rig.make('sim',Source('sim'),record=True);rig.opens.extend(['node','node'])
    monkeypatch.setattr(core.recording,'start_raw_recording',partway)
    with pytest.raises(OSError):select(r,'live')
    monkeypatch.setattr(core.recording,'start_raw_recording',working)
    select(r,'live')
    assert r.mode=='live' and r.recorder.path.name=='0001-live'


def test_an_old_source_that_does_not_stop_gets_no_second_source_beside_it(rig):
    old=Source('node',terminal=True);r=rig.make('live',old);rig.opens.append('second')
    def stuck():raise RuntimeError('Sensor acquisition failed to stop')
    old.close=stuck
    with pytest.raises(RuntimeError,match='failed to stop'):select(r,'live')
    assert rig.opens==['second'] and r.source is old and not r.source_active and 'did not stop' in r.error


def test_leaving_a_stuck_live_source_for_a_simulation_completes_the_switch_and_says_so(rig,monkeypatch):
    """Its acquisition thread does not stop: the new source must still be whole, and the old recorder and pipeline closed."""
    from test_source_selection import Closable
    old=Source('node')
    def stuck():raise RuntimeError('Sensor acquisition failed to stop')
    old.close=stuck;r=rig.make('live',old);pipeline=r.pipeline=Closable();r.recorder=recorder=Closable();new=Source('sim')
    r._finish_switch(previous=old,previous_recorder=recorder,previous_pipeline=pipeline)
    assert recorder.closed and pipeline.closed and 'failed to stop' in r.close_warning
    r._finish_switch(previous=new,previous_recorder=None,previous_pipeline=None);assert new.closed and r.close_warning is None


def test_no_live_source_opens_while_an_earlier_one_has_not_stopped(rig,monkeypatch):
    """Live, replay, live again: the capture node holds one session, and the stuck thread may still use it."""
    import ingestion.recorder_replayer as rr
    from pathlib import Path
    class Replay(Source):
        path=Path('.');manifest={'metadata':{}}
        def __init__(self,path):super().__init__('replay')
        def __len__(self):return 7
    monkeypatch.setattr(rr,'ReplaySource',Replay)
    old=Source('node');really_close=old.close;r=rig.make('live',old,record=True);r.recordings={'sample':Path('.')}
    def stuck():raise RuntimeError('Sensor acquisition failed to stop')
    old.close=stuck;select(r,'replay');replay=r.source
    assert r.mode=='replay' and r.frame_count==7 and 'failed to stop' in r.close_warning
    rig.opens.append('second')
    with pytest.raises(RuntimeError,match='earlier live source has not stopped'):select(r,'live')
    assert rig.opens==['second'] and r.source is replay and not replay.closed and r.mode=='replay' and r.close_warning
    old.close=really_close;select(r,'live')
    assert old.closed and rig.opens==[] and r.mode=='live' and r.close_warning is None
