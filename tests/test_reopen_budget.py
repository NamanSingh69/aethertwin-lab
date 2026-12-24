"""The live reopen budget comes back after a period of healthy streaming (it only ever went down before)."""
from dataclasses import dataclass,field
from types import SimpleNamespace

from command_center import runtime as rm


class Source:
    def __init__(self,terminal=False):self.terminal=terminal
    def close(self):pass


def test_healthy_streaming_restores_the_budget_and_an_interruption_restarts_the_period():
    reopener=rm.LiveSourceReopener(Source,max_reopens=1,healthy_reset_seconds=100.)
    assert reopener.maybe_reopen(Source(True),now=0.) is not None and reopener.exhausted
    reopener.healthy(10.);reopener.healthy(109.);assert reopener.exhausted
    assert reopener.maybe_reopen(Source(True),now=109.5) is None       # still out of budget, and the stream is down
    reopener.healthy(120.);reopener.healthy(219.);assert reopener.exhausted
    reopener.healthy(220.);assert not reopener.exhausted
    assert reopener.maybe_reopen(Source(True),now=230.) is not None
    assert reopener.status()['live_source_reopens']==2                 # the reported total is not reset


@dataclass
class Frame:
    diagnostics:dict=field(default_factory=dict)
    sweep_duration:float=0.


def test_the_live_loop_reports_each_good_frame_to_the_reopener(tmp_path):
    r=object.__new__(rm.BrowserRuntime);seen=[]
    r._stop=__import__('threading').Event()
    r.live_reopener=SimpleNamespace(healthy=lambda now:(seen.append(now),r._stop.set()),maybe_reopen=lambda *a:r._stop.set(),exhausted=False)
    turns=iter(range(5))
    r.controls=SimpleNamespace(drain=lambda apply:next(turns,None) is None and r._stop.set(),status=lambda:{})  # never hangs
    r.duration=None;r.error=None;r.completed=False;r.paused=False;r.steps=0;r.max_frames=None;r.mode='live';r.recorder=None
    r.session_id='s';r.current_frame=-1;r.frame_count=None;r.seek_target=None;r.halo=None;r.frame_errors=rm.FrameErrorPolicy()
    r.source=Source();r.iterator=iter([Frame()]);r.output=tmp_path
    r.pipeline=SimpleNamespace(frames=1,process=lambda frame:Frame(),close=lambda:None)
    r.hub=SimpleNamespace(publish=lambda state:None,status=lambda:{})
    r._run()
    assert len(seen)==1
