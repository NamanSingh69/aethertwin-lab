import threading
import time
import numpy as np
import pytest
from core.async_recording import AsyncRecorder
from core.bounded_acquisition import frame_bytes
from core.contracts import MultiModalSensorFrame
from ingestion.recorder_replayer import FrameRecorder,ReplaySource


def test_async_recording_preserves_raw_observations_and_flushes_on_close(tmp_path):
    writer=AsyncRecorder(FrameRecorder(tmp_path/'recorded',chunk_size=2),max_frames=8)
    frames=[MultiModalSensorFrame(i,i*.1,np.array([[1+i,0,.5,1,1,1,0]],float)) for i in range(5)]
    for frame in frames:assert writer.write(frame)
    writer.close();replayed=list(ReplaySource(tmp_path/'recorded'))
    assert len(replayed)==5 and writer.status()['complete']
    for before,after in zip(frames,replayed):np.testing.assert_array_equal(before.lidar_points,after.lidar_points)


def test_slow_disk_does_not_block_capture_or_hide_an_incomplete_recording():
    entered=threading.Event();release=threading.Event()
    class SlowSink:
        def __init__(self):self.ids=[]
        def write(self,frame):entered.set();release.wait(2);self.ids.append(frame.frame_id)
        def close(self):pass
    sink=SlowSink();frame=MultiModalSensorFrame(0,0,np.empty((0,7)))
    writer=AsyncRecorder(sink,max_frames=2,max_bytes=2*frame_bytes(frame))
    assert writer.write(frame) and entered.wait(2)
    assert writer.write(frame)
    started=time.monotonic();assert writer.write(frame) is False
    assert time.monotonic()-started<.1
    report=writer.status();assert not report['complete'] and report['dropped_frames']==1
    assert report['queued_bytes']+report['inflight_bytes']<=report['capacity_bytes']
    release.set()
    with pytest.raises(RuntimeError,match='incomplete'):writer.close()
    assert sink.ids==[0,0]


def test_incomplete_recording_evidence_persists_and_requires_explicit_recovery(tmp_path):
    import json
    sink=FrameRecorder(tmp_path/'partial',chunk_size=1)
    entered=threading.Event();release=threading.Event();original=sink.write
    def slow(frame):entered.set();release.wait(2);original(frame)
    sink.write=slow
    writer=AsyncRecorder(sink,max_frames=1)
    frame=MultiModalSensorFrame(0,0,np.array([[1,0,.5,1,1,1,0.]]))
    assert writer.write(frame) and entered.wait(2)
    assert not writer.write(frame)
    release.set()
    with pytest.raises(RuntimeError,match='incomplete'):writer.close()
    status=json.loads((sink.path/'recording_status.json').read_text())
    assert not status['complete'] and status['dropped_frames']==1
    with pytest.raises(ValueError,match='incomplete'):ReplaySource(sink.path)
    assert len(list(ReplaySource(sink.path,allow_incomplete=True)))==1


def test_replay_verifies_a_chunk_digest_before_decoding(tmp_path):
    import json
    with FrameRecorder(tmp_path/'recorded',chunk_size=1) as sink:
        sink.write(MultiModalSensorFrame(0,0,np.empty((0,7))))
    manifest=tmp_path/'recorded/manifest.json'
    data=json.loads(manifest.read_text());data['chunks'][0]['sha256']='0'*64
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError,match='checksum'):list(ReplaySource(manifest.parent))


def test_a_lab_recording_rides_out_a_busy_laptop_for_ten_seconds():
    """640 x 400 colour and depth, 12 frames a second, the disk or processor away for 10 s: nothing is lost. It was 16 frames, 1.3 s."""
    import threading
    from tools.record_raw import queue_limits
    held=threading.Event();written=[]
    class Slow:
        max_buffer_bytes=None
        def write(self,frame):held.wait(20);written.append(frame)
        def close(self):pass
    class Frame:pass
    size=640*400*3+640*400*2+5400*56
    import core.async_recording as module
    real=module.frame_bytes;module.frame_bytes=lambda frame:size
    try:
        limits=queue_limits({'queued_frames':8,'queued_bytes':64*1024**2});recorder=AsyncRecorder(Slow(),required=True,**limits)
        assert all(recorder.write(Frame()) for _ in range(120)) and limits['max_bytes']==256*1024**2;held.set();recorder.close();assert len(written)==120
    finally:held.set();module.frame_bytes=real


def _noisy_frames(n):
    rng=np.random.default_rng(5);return [MultiModalSensorFrame(i,i*.1,rng.random((400,7)),rgb=rng.integers(0,60,(40,64,3),dtype=np.uint8),depth=rng.random((40,64)).astype(np.float32)) for i in range(n)]


def test_packing_on_several_cores_gives_the_same_files(tmp_path):
    import json
    for name,workers in (('one',1),('three',3)):
        with FrameRecorder(tmp_path/name,chunk_size=2,compression_level=1,workers=workers) as out:
            for frame in _noisy_frames(23):out.write(frame)
    one,three=(json.loads((tmp_path/n/'manifest.json').read_text()) for n in ('one','three'));assert one['chunks']==three['chunks'] and one['frame_count']==three['frame_count']==23
    for chunk in one['chunks']:assert (tmp_path/'one'/chunk['file']).read_bytes()==(tmp_path/'three'/chunk['file']).read_bytes()
    assert [f.frame_id for f in ReplaySource(tmp_path/'three')]==list(range(23)) and not list((tmp_path/'three').glob('*.tmp')) and not (tmp_path/'three/.recording.lock').exists()


def test_a_full_disk_while_several_cores_pack_keeps_what_was_whole(tmp_path):
    out=FrameRecorder(tmp_path/'r',chunk_size=1,compression_level=1,workers=3,max_disk_bytes=60_000)
    with pytest.raises(RuntimeError,match='disk budget'):
        for frame in _noisy_frames(30):out.write(frame)
        out.close()
    try:out.close()
    except RuntimeError:pass
    kept=list(ReplaySource(tmp_path/'r'));assert kept and [f.frame_id for f in kept]==list(range(len(kept))) and not list((tmp_path/'r').glob('*.tmp')) and not (tmp_path/'r/.recording.lock').exists()


def test_after_a_failure_the_status_counts_only_what_is_on_the_disk(tmp_path):
    import json
    writer=AsyncRecorder(FrameRecorder(tmp_path/'r',chunk_size=1,compression_level=1,workers=3,max_disk_bytes=60_000),max_frames=100)
    for frame in _noisy_frames(30):writer.write(frame)
    with pytest.raises(RuntimeError):writer.close()
    assert json.loads((tmp_path/'r/recording_status.json').read_text())['written_frames']==json.loads((tmp_path/'r/manifest.json').read_text())['frame_count']


def test_a_failed_write_counts_the_frame_it_was_writing():
    entered=threading.Event();release=threading.Event()
    class FullDisk:
        def write(self,frame):
            entered.set();release.wait(5)
            if frame.frame_id==1:raise OSError('No space left on device')
        def close(self):pass
    writer=AsyncRecorder(FullDisk(),max_frames=8);frames=[MultiModalSensorFrame(i,i*.1,np.empty((0,7))) for i in range(4)]
    assert all(writer.write(frame) for frame in frames) and entered.wait(2);release.set()
    with pytest.raises(RuntimeError,match='incomplete'):writer.close()
    report=writer.status();assert not report['complete'] and (report['written_frames'],report['dropped_frames'])==(1,3)


@pytest.mark.parametrize('chunk_size,workers',[(1,1),(4,1),(1,3)])
def test_after_a_full_disk_every_frame_is_either_written_or_dropped(tmp_path,chunk_size,workers):
    writer=AsyncRecorder(FrameRecorder(tmp_path/'r',chunk_size=chunk_size,compression_level=1,workers=workers,max_disk_bytes=60_000),max_frames=100)
    for frame in _noisy_frames(30):writer.write(frame)
    with pytest.raises(RuntimeError):writer.close()
    report=writer.status();assert not report['complete'] and report['written_frames']+report['dropped_frames']==30
