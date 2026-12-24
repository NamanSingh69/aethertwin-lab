"""The synchroniser must catch up after one stream pauses. Its buffers are short (8 sweeps, 8 images), so waiting on a
sweep whose image will never come used to keep every later sweep out as well: one camera hiccup ended the run."""
import numpy as np
import pytest

from core.contracts import IMUSample,MultiModalSensorFrame
from ingestion.sensor_synchronizer import SensorSynchronizer

SWEEP=1/12


def play(camera_hz,hole,seconds=8.,capacity=8,stream='camera'):
    """Feed sweeps, IMU and images in capture order with a hole in one stream; the sweep-end times that came out."""
    sync=SensorSynchronizer(capacity=capacity,imu_capacity=8192);events=[]
    for k in range(int(seconds/SWEEP)):
        start=k*SWEEP;imu=tuple(IMUSample(t,np.zeros(3),np.array([0,0,9.81])) for t in np.arange(start-.004,start+SWEEP+.008,.004))
        frame=MultiModalSensorFrame(k,start,np.zeros((4,7),np.float32),imu,sweep_duration=SWEEP)
        if not (stream=='cloud' and hole[0]<=start<hole[1]):events.append((start+SWEEP+.01,0,frame))
    for n in range(int(seconds*camera_hz)):
        t=n/camera_hz
        if not (stream=='camera' and hole[0]<=t<hole[1]):events.append((t+.03,1,t))
    out=[]
    for _,kind,item in sorted(events,key=lambda e:e[:2]):
        if kind==0:
            sync.push_lidar(item)
            for s in item.imu_samples:sync.push_imu(s)
        else:sync.push_camera(item,np.zeros((2,2,3),np.uint8),np.zeros((2,2)),None)
        result=sync.synchronize()
        if result is not None:out.append(result.timestamp+result.sweep_duration);assert abs(result.camera_timestamp-out[-1])<=sync.tolerance
    return np.array(out),sync


@pytest.mark.parametrize('camera_hz',[30.,24.,60.])
@pytest.mark.parametrize('pause',[.3,.5,1.,3.])
def test_output_resumes_right_after_a_camera_pause(camera_hz,pause):
    out,_=play(camera_hz,(3.,3.+pause));after=out[out>3.+pause]
    assert len(after) and after[0]<3.+pause+.5
    steady=play(camera_hz,(99.,99.))[0];assert len(after)>=.9*np.sum(steady>3.+pause)  # and it keeps up afterwards


@pytest.mark.parametrize('pause',[.3,1.,3.])
def test_output_resumes_right_after_a_lidar_pause(pause):
    out,_=play(30.,(3.,3.+pause),stream='cloud');after=out[out>3.+pause]
    assert len(after) and after[0]<3.+pause+.5


def test_nothing_changes_without_a_pause():
    """Steady streams: every sweep that has an image within the tolerance comes out, in order, once."""
    out,sync=play(60.,(99.,99.))
    assert np.all(np.diff(out)>0) and len(out)>=8*12-4


def test_a_sweep_whose_image_only_waits_for_imu_is_kept_and_no_sweep_is_lost_to_a_late_lidar():
    """The image may be up to 20 ms after the sweep end; its IMU cover arrives with the next sweep. Later images may already be here."""
    sync=SensorSynchronizer(capacity=8,imu_capacity=8192);n=48;image=lambda k:(k+1)*SWEEP+.015
    def sweep(k):
        start=k*SWEEP;imu=tuple(IMUSample(t,np.zeros(3),np.array([0,0,9.81])) for t in np.arange(start-.004,start+SWEEP+.0041,.004))
        return MultiModalSensorFrame(k,start,np.zeros((4,7),np.float32),imu,sweep_duration=SWEEP)
    out=[]
    for k in range(n):  # the link delivers every sweep one and a half periods after its image: the next image is always buffered first
        sync.push_camera(image(k),np.zeros((2,2,3),np.uint8),np.zeros((2,2)),None)
        if k>=1:
            frame=sweep(k-1);sync.push_lidar(frame)
            for s in frame.imu_samples:sync.push_imu(s)
        while (result:=sync.synchronize()) is not None:out.append(result.frame_id)
    assert out==list(range(n-2)) or out==list(range(n-1))
