"""Reading ahead and writing behind: the same content, order and errors as the plain loop, and no thread left over."""
import threading,time
import numpy as np
import pytest
from core.contracts import MultiModalSensorFrame
from ingestion.background_io import WriteBehind,read_ahead
from ingestion.recorder_replayer import FrameRecorder,FrameReplaySequence,ReplaySource


def frame(k,images=False):
    rng=np.random.default_rng(k);extra=dict(rgb=rng.integers(0,255,(6,8,3),dtype=np.uint8),depth=rng.random((6,8)).astype(np.float32),camera_timestamp=k*.1) if images else {}
    return MultiModalSensorFrame(k,k*.1,rng.random((30,7)),(),sensor_pose_world=np.eye(4),**extra)


def helpers():return [t for t in threading.enumerate() if t.name in ('read-ahead','write-behind')]


def test_order_errors_and_early_stop():
    assert list(read_ahead(range(100)))==list(range(100)) and list(read_ahead([]))==[]
    def broken():
        yield 1;yield 2;raise KeyError('third')
    seen=[]
    with pytest.raises(KeyError,match='third'):
        for item in read_ahead(broken()):seen.append(item)
    assert seen==[1,2]
    endless=read_ahead(iter(int,1));next(endless);endless.close();assert not helpers()


def test_only_a_few_items_wait_in_memory():
    made=[];source=read_ahead((made.append(k) or k for k in range(50)),depth=3);next(source);time.sleep(.3);assert len(made)<=6;source.close()


def test_a_recording_written_behind_is_the_same_recording(tmp_path):
    frames=[frame(k,True) for k in range(9)]
    for name,wrap in (('plain',lambda r:r),('behind',WriteBehind)):
        writer=wrap(FrameRecorder(tmp_path/name,chunk_size=4,compression_level=1));[writer.write(f) for f in frames];writer.close();assert writer.count==9
    for name in ('manifest.json','chunk_000000.npz','chunk_000002.npz'):
        a,b=((tmp_path/n/name).read_bytes() for n in ('plain','behind'));assert name.endswith('json') or a==b
    for a,b in zip(ReplaySource(tmp_path/'plain'),ReplaySource(tmp_path/'behind')):np.testing.assert_array_equal(a.depth,b.depth)
    assert not helpers()


def test_a_failed_write_is_not_lost(tmp_path):
    writer=WriteBehind(FrameRecorder(tmp_path/'r',chunk_size=1,max_disk_bytes=10))
    with pytest.raises(RuntimeError,match='disk budget'):
        for k in range(20):writer.write(frame(k));time.sleep(.01)
        writer.close()
    try:writer.close()  # the frame that did not fit is still in the recorder, which says so once more
    except RuntimeError as error:assert 'disk budget' in str(error)
    writer.close();assert not helpers()


def test_frames_without_images_keep_everything_else(tmp_path):
    with FrameRecorder(tmp_path/'r',chunk_size=2) as writer:[writer.write(frame(k,True)) for k in range(5)]
    whole=FrameReplaySequence(tmp_path/'r');light=whole.without_images()
    assert len(light)==5 and light[3].depth is None and light[3].rgb is None and whole[3].depth is not None
    for a,b in zip(whole,light):np.testing.assert_array_equal(a.lidar_points,b.lidar_points);assert a.timestamp==b.timestamp and b.rgb is None
