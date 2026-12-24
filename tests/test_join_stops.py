"""Parked stops joined into one map, and the still moments of a push that broke off. SYNTHETIC rooms."""
import json,sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import join_stops as tool
import moving_scan_trials as push
import stop_trials as trials
from core.contracts import MultiModalSensorFrame
from core.se3_math import inverse
from ingestion.recorder_replayer import FrameRecorder
from slam_and_twin.stop_join import join_stops


@pytest.fixture(scope='module')
def room():
    rng=np.random.default_rng([560,71]);size,boxes=trials.make_room(560);places=trials.stops_in(rng,size,boxes)[:4]
    return [trials.view(rng,p,size,boxes,12) for p in places]


def test_stops_are_joined_where_they_were(room):
    found=join_stops([(c,u) for c,u,_ in room],trials.HEIGHT);assert found['accepted'] and found['left_out']=={} and not found['bend']['bent']
    fix=room[0][2]@inverse(found['poses'][0])
    for k,T in found['poses'].items():assert np.linalg.norm((fix@T)[:3,3]-room[k][2][:3,3])<.05
    assert abs(found['poses'][3][2,3]-trials.HEIGHT)<.05  # 0.3 deg of simulated gravity error over 3 m


def test_a_stop_from_another_room_is_left_out_by_name(room):
    rng=np.random.default_rng(3);other=trials.make_room(5560);stranger=trials.view(rng,trials.stops_in(rng,*other)[0],*other,12)
    found=join_stops([(c,u) for c,u,_ in [*room[:2],stranger,room[2]]],trials.HEIGHT)
    assert 2 in found['left_out'] and 2 not in found['poses'] and found['left_out'][2]


def test_one_stop_is_not_a_map(room):
    found=join_stops([room[0][:2]],trials.HEIGHT);assert not found['accepted'] and found['reason'] and found['poses']=={}


def _seven(xyz):return np.c_[xyz,np.zeros((len(xyz),4))]


def rows(parts):
    """IMU rows of parts (seconds, turn rad/s, shaking m/s2)."""
    t=0.;rng=np.random.default_rng(0)
    for seconds,turn,shake in parts:
        for _ in range(int(seconds/.1)):
            times=np.linspace(t,t+.1,20);yield t,t+.1,np.c_[times,np.zeros((20,2)),np.full(20,turn),rng.normal(0,shake,(20,2)),9.8+rng.normal(0,shake,20)];t+=.1


def test_still_moments_are_found_between_pushes():
    found=tool.still_stretches(rows([(8,0,.15),(6,.5,.4),(7,0,.15),(4,.5,.4),(3,0,.15)]))
    assert len(found)==2 and found[0]==pytest.approx((.5,7.5),abs=.11) and found[1]==pytest.approx((14.5,20.5),abs=.11)


def test_even_rolling_is_not_a_stop():
    """The IMU feels nothing at constant speed; the LiDAR sees the room go by."""
    rng=np.random.default_rng(5);size,boxes=trials.make_room(560);place=trials.stops_in(rng,size,boxes)[0]
    def drive(speed):
        out=[]
        for k in range(60):
            p=place+[speed*k*.1,0,0];out.append(MultiModalSensorFrame(k,k*.1,_seven(trials.sweep(rng,p,np.eye(3),size,boxes)),(),sensor_pose_world=np.eye(4),sweep_duration=.1))
        return out
    assert len(tool.at_rest(drive(0.),5.))==60 and tool.at_rest(drive(.3),5.)==[]


def test_a_broken_push_still_gives_a_map(tmp_path,monkeypatch):
    """The LiDAR frames of the pushing are thrown away; its stops alone make a twin with the cart at its last stop."""
    monkeypatch.setattr(push,'STOP_S',6.);frames,truth=push.recording(561,60.,.09,0.,points=2600,sweeps=1)
    path=tmp_path/'push'
    with FrameRecorder(path) as out:
        for f in frames:out.write(replace(f,sensor_pose_world=np.eye(4)))
    monkeypatch.setattr(sys,'argv',['join_stops.py',str(path),'--lidar-height','0.09','--output',str(tmp_path/'twin'),'--shortest','4']);assert tool.main()==0
    from slam_and_twin.static_twin_builder import StaticTwinBuilder
    twin=StaticTwinBuilder.load(tmp_path/'twin');report=twin.report['commissioning'];assert not report['bend']['bent'] and report['trajectory']['suspect_jumps']==0
    placed=[twin.floor_transform@p for p in twin.poses];real=[]
    for k in range(len(placed)):
        at=float(twin.prepared_frames[k].timestamp);real.append(truth[min(range(len(frames)),key=lambda j:abs(frames[j].timestamp-at))])
    fix=real[0]@inverse(placed[0]);twin.close()
    assert max(np.linalg.norm((fix@p)[:3,3]-r[:3,3]) for p,r in zip(placed,real))<.05 and np.ptp([p[0,3] for p in placed])>1.1


def test_stops_that_do_not_fit_write_nothing(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(tool,'load_stops',lambda *a:[{'name':'one','cloud':np.zeros((600,3)),'up':[0,0,1.]}]);(tmp_path/'r').mkdir();(tmp_path/'r/manifest.json').write_text('{}')
    monkeypatch.setattr(sys,'argv',['join_stops.py',str(tmp_path/'r'),'--lidar-height','0.09','--output',str(tmp_path/'twin')]);assert tool.main()==2
    assert 'REFUSED' in capsys.readouterr().out and not (tmp_path/'twin').exists()
