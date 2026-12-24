"""A stream that stops while the others keep flowing (the L2 stopped sending points for 9.6 s on 5 Nov 2026):
the gap is waited out up to a limit, marked as a new segment, reported, and never bridged with invented data.
Loopback with labelled synthetic devices; no hardware is involved."""
import json,time
from collections import deque
import numpy as np
import pytest

from ingestion.capture_node import SyntheticDevices
from tests.test_raw_transport import calibration,node,source  # noqa: F401 (fixture)


class Outage:
    """Holds back one stream of the node for `seconds` after start(); the L2 then sends one cloud spanning the gap."""
    def __init__(self,server,stream,seconds):
        self.seconds=seconds;self.t0=None;self.held=None;self.long_ids=[];sink=server.sink;original=getattr(sink,stream)
        def cloud(frame_id,stamp,mono,duration,points):
            if self.t0 is None or mono<self.t0:return original(frame_id,stamp,mono,duration,points)
            if mono<self.t0+self.seconds:
                if self.held is None:self.held=(frame_id,stamp,mono,points)
                return
            if self.held is not None:
                i,s,m,p=self.held;self.held=None;p=p.copy();p[-1,4]=mono-m-1e-3;self.long_ids.append(i);original(i,s,m,float(mono-m-1e-3),p)
            original(frame_id,stamp,mono,duration,points)
        def camera(mono,*args,**kwargs):
            if self.t0 is None or not self.t0<=mono<self.t0+self.seconds:original(mono,*args,**kwargs)
        setattr(sink,stream,{'cloud':cloud,'camera':camera}[stream])
    def start(self,after):self.t0=after


# The production retry count (4) with shorter windows.
FAST={'capture_sync_timeout_seconds':.3,'capture_sync_retries':4,'capture_lidar_timeout_seconds':.3}


def run_outage(calibration,stream,seconds,**config):
    server,_=node(SyntheticDevices(seed=1,width=160,height=100,points=300,imu_hz=250.,lidar_hz=12.));outage=Outage(server,stream,seconds)
    src=source(server,calibration,**FAST,**config);out=[]
    try:
        for _ in range(6):last=next(src)
        outage.start(last.timestamp+.2);end=last.timestamp+seconds+1.5
        while True:
            frame=next(src);out.append(frame)
            if frame.timestamp>end:return out,src.client.gap_report(),outage
    finally:src.close();server.close()


@pytest.mark.parametrize('stream',['cloud','camera'])
def test_an_outage_longer_than_the_retries_is_waited_out_and_marked(calibration,stream):
    frames,gaps,outage=run_outage(calibration,stream,2.5,capture_max_stream_gap_seconds=20.)
    starts=[f for f in frames if f.diagnostics['segment_start']];assert len(starts)==1
    # The first frame after the gap carries no motion data from inside the gap, and no smeared sweep gets through.
    assert starts[0].imu_samples[0].timestamp>=starts[0].timestamp-.05 and max(f.sweep_duration for f in frames)<.2
    assert [g['stream'] for g in gaps]==[stream] and gaps[0]['seconds']==pytest.approx(2.5,abs=.4)
    assert not set(outage.long_ids)&{f.frame_id for f in frames}
    assert frames[-1].diagnostics['raw_transport']['stream_gaps']==1


def test_an_outage_beyond_the_limit_ends_with_the_silent_stream_named(calibration):
    started=time.monotonic()
    with pytest.raises(TimeoutError,match='no LiDAR points for'):run_outage(calibration,'cloud',30.,capture_max_stream_gap_seconds=2.)
    assert time.monotonic()-started<12


def test_without_the_option_live_runs_give_up_after_the_retries_as_before(calibration):
    with pytest.raises(TimeoutError,match='no LiDAR points for'):run_outage(calibration,'cloud',30.)


def test_a_short_hiccup_does_not_start_a_segment(calibration):
    frames,gaps,_=run_outage(calibration,'camera',.4,capture_max_stream_gap_seconds=20.)
    assert not gaps and not any(f.diagnostics['segment_start'] for f in frames)


def test_status_gives_the_age_of_every_stream(calibration):
    server,_=node();src=source(server,calibration)
    try:
        next(src);ages=src.status()['stream_age_seconds']
        assert set(ages)=={'imu','cloud','camera'} and all(0<=v<1 for v in ages.values())
    finally:src.close();server.close()


def imu_outage(server,seconds):
    state={'t0':None};original=server.sink.imu
    def imu(stamp,mono,*args):
        if state['t0'] is None or not state['t0']<=mono<state['t0']+seconds:original(stamp,mono,*args)
    server.sink.imu=imu;return state


@pytest.mark.parametrize('limit',[0.,20.])
def test_an_imu_stop_starts_a_segment_and_no_sweep_from_inside_it_comes_out(calibration,limit):
    """No motion data exists for the hole: two samples seconds apart must never be read as a turn."""
    server,_=node(SyntheticDevices(seed=1,width=160,height=100,points=300,imu_hz=250.,lidar_hz=12.));state=imu_outage(server,.9)
    src=source(server,calibration,**FAST,capture_max_stream_gap_seconds=limit);out=[]
    try:
        for _ in range(6):last=next(src)
        state['t0']=last.timestamp+.2;end=last.timestamp+2.5
        while not out or out[-1].timestamp<end:out.append(next(src))
        gaps=src.client.gap_report()
    finally:src.close();server.close()
    assert max(np.max(np.diff([s.timestamp for s in f.imu_samples])) for f in out)<.1
    assert sum(f.diagnostics['segment_start'] for f in out)==1 and [g['stream'] for g in gaps]==['imu'] and gaps[0]['seconds']==pytest.approx(.9,abs=.2)


def test_a_live_run_keeps_the_imu_of_a_point_hole_and_only_reports_it(calibration):
    """Without the recording option the pipeline bridges a 1.2 s hole with its IMU, as before."""
    frames,gaps,_=run_outage(calibration,'cloud',1.2)
    assert not any(f.diagnostics['segment_start'] for f in frames) and [g['stream'] for g in gaps]==['cloud']
    k=next(i for i in range(1,len(frames)) if frames[i].timestamp-frames[i-1].timestamp>.5)
    assert np.max(np.diff([s.timestamp for s in frames[k].imu_samples]))<.05 and frames[k].imu_samples[0].timestamp<=frames[k-1].timestamp+frames[k-1].sweep_duration+.02


def test_a_stream_that_never_started_fails_in_seconds_and_is_named(calibration):
    """Waiting (capture_max_stream_gap_seconds) is for a stream that stops, not for one that was never there."""
    class Silent(SyntheticDevices):  # it says it has a camera and never sends a frame (one that says it has none is another case: test_missing_parts)
        def identity(self):return {**super().identity(),'camera':{'kind':'synthetic'}}
    server,_=node(Silent(seed=1,width=160,height=100,points=300,camera=False))
    src=source(server,calibration,**FAST,capture_max_stream_gap_seconds=20.);src.end_at=time.monotonic()+15.;started=time.monotonic()
    try:
        with pytest.raises(TimeoutError,match='no camera frames'):list(src)
        assert time.monotonic()-started<8.
        time.sleep(1.);open_gap=src.client.gap_report()
    finally:src.close();server.close()
    assert [(g['stream'],g['open']) for g in open_gap]==[('camera',True)] and open_gap[0]['seconds']>1.5
