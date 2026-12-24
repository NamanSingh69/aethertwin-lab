"""The comparison has to feed every method the same sweeps in the right units. None of this needs the optional packages."""
import subprocess,sys,types
from pathlib import Path
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'))
import moving_scan_trials as trials
import odometry_comparison as comparison


@pytest.fixture(scope='module')
def loop():
    frames,truth=trials.recording(200,109.,.09,0.,points=400);return frames,truth,comparison.split_scans(frames,truth)


def result(poses,at,**more):return {'poses':poses,'at':np.asarray(at),'seconds':1.,'dropped':0,'reason':'',**more}


def test_the_sweeps_hold_exactly_the_returns_of_the_scans(loop):
    frames,truth,data=loop
    assert len(data['starts'])==4*len(frames) and data['first'][-1]==sum(len(f.lidar_points) for f in frames)
    np.testing.assert_array_equal(data['points'],np.concatenate([f.lidar_points[:,:3] for f in frames]))  # already in time order
    for a,b,start,end in zip(data['first'],data['first'][1:],data['starts'],data['ends']):
        assert data['times'][a:b].min()>=start and data['times'][a:b].max()<=end+1e-9
    assert (np.diff(data['imu'][:,0])>0).all()
    np.testing.assert_allclose(data['ends'][data['truth_at']],[f.timestamp+f.sweep_duration for f in frames])


def test_merging_sweeps_keeps_every_return_and_the_time_of_the_last_end(loop):
    data=loop[2]
    for merge in (1,3,4):
        groups=list(comparison.scans(data,merge))
        assert sum(len(g[0]) for g in groups)==len(data['points']) and groups[-1][4]==len(data['starts'])-1
        assert all(g[3]==data['ends'][g[4]] for g in groups)


def fake_rko(monkeypatch,calls,fail=()):
    class InputError(Exception):pass
    class LIO:
        def __init__(self,config):self.count=0
        def add_imu_measurement(self,acceleration,angular_velocity,time,extrinsic):calls.append(('imu',time,acceleration,angular_velocity,extrinsic))
        def register_scan(self,scan,timestamps,start_time_ns,end_time_ns):
            self.count+=1;calls.append(('scan',end_time_ns,len(scan),timestamps,start_time_ns))
            if self.count in fail:raise InputError('too few points')
        def pose(self):T=np.eye(4);T[0,3]=self.count;return T
    package=types.ModuleType('rko_lio');config=types.ModuleType('rko_lio.config');lio=types.ModuleType('rko_lio.lio');config.LIOConfig=dict;lio.LIO=LIO
    for name,module in (('rko_lio',package),('rko_lio.config',config),('rko_lio.lio',lio)):monkeypatch.setitem(sys.modules,name,module)


def test_rko_gets_acceleration_first_in_nanoseconds_and_never_a_scan_before_its_imu(loop,monkeypatch):
    data=loop[2];calls=[];fake_rko(monkeypatch,calls,fail=(3,));poses,at,dropped=comparison.run_rko(data,{'merge':2})
    assert dropped==1 and len(poses)==len(at)==len(data['starts'])//2 and at[0]==1
    imu=[c for c in calls if c[0]=='imu'];np.testing.assert_allclose(imu[0][2],data['imu'][0,4:7]);np.testing.assert_allclose(imu[0][3],data['imu'][0,1:4])
    assert imu[0][2][2]==pytest.approx(9.8,abs=.1) and imu[0][1]==int(comparison.CLOCK0*1e9)
    latest=0
    for call in calls:
        if call[0]=='imu':assert call[1]>latest-1;continue  # an IMU sample after a scan is newer than the scan's end
        assert (call[3]>=call[4]).all() and (call[3]<=call[1]).all() and call[1]>latest;latest=call[1]
    assert calls[-1][1]==pytest.approx((data['ends'][-1]+comparison.CLOCK0)*1e9,abs=2)


def test_an_imu_mounted_elsewhere_feels_the_same_gravity_and_turn(loop):
    data=loop[2];turned=comparison.turned_imu(data);R=turned['imu_to_lidar'][:3,:3]
    np.testing.assert_allclose(turned['imu'][:,1:4]@R.T,data['imu'][:,1:4],atol=1e-9)
    np.testing.assert_allclose(turned['imu'][0,4:7]@R.T,data['imu'][0,4:7],atol=1e-6)  # at rest the lever arm adds nothing


def test_the_corridor_run_is_a_drive_and_a_turn_between_bare_walls():
    frames,truth,height=comparison.trial(200,comparison.CORRIDOR,None);size,boxes,state,seconds=comparison.corridor(200)
    assert len(boxes)==0 and size[0]==30 and height==truth[0][2,3] and seconds>30
    assert np.linalg.norm(truth[-1][:3,3]-truth[0][:3,3])==pytest.approx(comparison.CORRIDOR_M,abs=1e-6)
    assert np.degrees(Rotation.from_matrix(truth[0][:3,:3].T@truth[-1][:3,:3]).magnitude())==pytest.approx(180,abs=1e-3)
    world=np.concatenate([f.lidar_points[:,:3]@T[:3,:3].T+T[:3,3] for f,T in zip(frames[:6],truth)]);assert (world>-.05).all() and (world<size+.05).all()
    times=np.linspace(0,seconds,40000);speed=np.gradient([state(t)[0][0] for t in times],times);felt=np.array([state(t)[3][0] for t in times])
    np.testing.assert_allclose(np.cumsum(felt)*times[1],speed,atol=.01)  # the acceleration the IMU reports is that of the path


def test_the_truth_scores_zero_and_a_lost_or_unfinished_path_is_said_to_be(loop):
    _,truth,data=loop;row=comparison.score(result(truth,data['truth_at']),data)
    assert row['max_m']<1e-9 and row['max_deg']<1e-5 and not row['lost'] and row['poses']==len(truth)
    away=[T.copy() for T in truth];away[-1][0,3]+=.7;row=comparison.score(result(away,data['truth_at']),data)
    assert row['lost'] and row['final_m']==pytest.approx(.7)
    row=comparison.score(result([],[],reason='RegistrationError: x'),data);assert not row['finished'] and 'max_m' not in row
    lines=comparison.table([{'condition':'a','method':'m',**r} for r in (row,comparison.score(result(truth,data['truth_at']),data),comparison.score(result(away,data['truth_at']),data))])
    assert {k:lines[0][k] for k in ('runs','failed','lost','good')}=={'runs':3,'failed':1,'lost':1,'good':1}


def test_methods_with_one_pose_a_sweep_are_scored_at_the_ends_of_the_scans(loop):
    data=loop[2];poses=[np.eye(4) for _ in data['starts']]
    kept,at=comparison.common(result(poses,range(len(poses))),len(poses));assert at==list(data['truth_at']) and len(kept)==len(at)


def test_a_map_of_true_poses_is_sharper_than_one_of_wrong_poses():
    frames,truth=trials.recording(200,109.,.09,0.,points=1600);data=comparison.split_scans(frames,truth);rng=np.random.default_rng(0)
    shaken=[T.copy() for T in truth]
    for T in shaken:T[:3,3]+=rng.normal(0,.05,3);T[:3,:3]=T[:3,:3]@Rotation.from_rotvec(rng.normal(0,.02,3)).as_matrix()
    good,bad=(comparison.sharpness(comparison.place(p,data['truth_at'],data,every=1),count=2000)['thickness_cm'] for p in (truth,shaken))
    assert good<.6*bad


def test_a_missing_package_is_named_with_the_way_to_get_it():
    done=subprocess.run([sys.executable,str(ROOT/'tools/odometry_comparison.py'),'--seeds','200','--methods','rko-lio','--odometry-python',str(ROOT/'no_such_python')],capture_output=True,text=True)
    assert done.returncode==1 and 'pip install rko-lio' in done.stderr and '--odometry-python' in done.stderr and 'Traceback' not in done.stderr


def test_the_optional_packages_stay_out_of_the_lock_files():
    for lock in ROOT.glob('requirements*'):
        text=lock.read_text(encoding='utf-8').lower();assert 'rko' not in text and 'kiss' not in text
