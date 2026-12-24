"""The moving-scan simulator has to be right before its verdicts mean anything."""
import sys
from pathlib import Path
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import moving_scan_trials as trials


def loop(peak):
    points=[np.array(p,float) for p in ((0,0,.2),(1.2,0,.2),(1.2,1.2,.2),(0,1.2,.2),(0,0,.2))]
    return trials.path(points,0.,peak)


@pytest.mark.parametrize('peak',[30.,109.])
def test_the_turns_peak_at_the_stated_rate_and_the_cart_returns(peak):
    state,seconds=loop(peak);times=np.linspace(0,seconds,20000);rates=np.degrees([state(t)[2] for t in times])
    assert rates.max()==pytest.approx(peak,rel=.01) and rates.min()>=0
    np.testing.assert_allclose(state(seconds)[0],state(0)[0],atol=1e-9)
    assert state(seconds)[1]==pytest.approx(2*np.pi)
    speeds=np.linalg.norm(np.diff([state(t)[0] for t in times],axis=0),axis=1)/np.diff(times)
    assert speeds.max()==pytest.approx(trials.SPEED,rel=.01)


def test_the_imu_and_the_poses_describe_the_same_tilted_motion():
    frames,truth=trials.recording(300,60.,.2,15.,points=400,sweeps=1);rotation=frames[0].sensor_pose_world[:3,:3]
    assert np.degrees(np.arccos(rotation[2,2]))==pytest.approx(15.,abs=1e-6)
    for frame,end in zip(frames,truth):
        samples=frame.imu_samples;dt=samples[1].timestamp-samples[0].timestamp
        for a,b in zip(samples,samples[1:]):rotation=rotation@Rotation.from_rotvec((a.gyro+b.gyro)/2*dt).as_matrix()
        assert np.degrees(Rotation.from_matrix(rotation.T@end[:3,:3]).magnitude())<.1
    still=np.asarray(frames[0].imu_samples[0].accel)
    np.testing.assert_allclose(rotation@still,[0,0,9.80665],atol=.05)


def test_the_assumed_imu_errors_reach_the_samples_and_leave_the_scans_alone():
    clean,_=trials.recording(300,109.,.09,0.,points=400,sweeps=1)
    late,_=trials.recording(300,109.,.09,0.,points=400,sweeps=1,imu_error={'late_s':.02})
    biased,_=trials.recording(300,109.,.09,0.,points=400,sweeps=1,imu_error={'gyro_bias_dps':.3,'gyro_scale':.01})
    rate=lambda frames:np.degrees([s.gyro[2] for f in frames for s in f.imu_samples])
    stamps=np.array([s.timestamp for f in clean for s in f.imu_samples])
    np.testing.assert_allclose(rate(late)[5:],np.interp(stamps-.02,stamps,rate(clean))[5:],atol=2.)
    assert np.abs(rate(late)-rate(clean)).max()>4
    assert abs(rate(biased)[0])==pytest.approx(.3) and rate(biased).max()==pytest.approx(109*1.01,abs=.6)


def test_every_scan_shows_the_same_room_from_its_true_pose():
    size,_=trials.make_room(300);frames,truth=trials.recording(300,30.,.2,15.,points=400,sweeps=1)
    for frame,pose in list(zip(frames,truth))[:6]:  # the cart stands still for these
        world=frame.lidar_points[:,:3]@pose[:3,:3].T+pose[:3,3]
        assert (world>-.05).all() and (world<size+.05).all()


def test_errors_are_measured_from_the_first_pose_and_the_table_counts_failures():
    truth=[np.eye(4) for _ in range(3)];poses=[np.eye(4) for _ in range(3)]
    for T in poses:T[0,3]+=5.
    poses[2][1,3]+=.3
    metres,degrees=trials.path_errors(poses,truth)
    np.testing.assert_allclose(metres,[0,0,.3],atol=1e-9);np.testing.assert_allclose(degrees,0,atol=1e-6)
    rows=[{'condition':'limit','built':True,'max_m':.05,'final_m':.01,'max_deg':.5},{'condition':'limit','built':True,'max_m':.4,'final_m':.3,'max_deg':.5},
        {'condition':'limit','built':False,'reason':'x'}]
    assert {k:trials.table(rows)['limit'][k] for k in ('scans','built','good')}=={'scans':3,'built':2,'good':1}
