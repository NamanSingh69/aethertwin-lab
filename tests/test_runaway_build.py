"""A build whose position runs away (a bare corridor, where a false slide feeds the next prediction) must stop and say so."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import relocalization_trials as trials
from slam_and_twin.icp_pose_graph import ICPPoseGraph
from slam_and_twin.imu_deskew import ContinuousTimeIMUDeskewer
from slam_and_twin.static_twin_builder import StaticTwinBuilder

ROOM=(np.array([8.,6.,3.]),np.zeros((0,6)))


@pytest.mark.parametrize('metres,stops',[(.02,False),(1.5,True)])
def test_a_speed_no_pushed_cart_reaches_stops_the_build(metres,stops,monkeypatch):
    real=ICPPoseGraph.add_scan
    def sliding(self,points,initial_pose=None):
        pose=real(self,points,initial_pose)
        if len(self.poses)>3:self.poses[-1][0,3]+=metres*(len(self.poses)-3)
        return pose
    monkeypatch.setattr(ICPPoseGraph,'add_scan',sliding)
    frames,_,_=trials.gap_recording(7,'normal',0.,False,scans=(8,1),sweeps=1,room=ROOM)
    builder=StaticTwinBuilder(.10,poisson_depth=5,commissioning_mode='mobile');builder.declared_lidar_height=trials.HEIGHT
    if not stops:builder.build(frames);assert builder.report['commissioning']['mode_counts']['causal_mobile']>=8;return
    with pytest.raises(ValueError,match='ran away') as error:builder.build(frames)
    assert 'm/s' in str(error.value) and 'record again' in str(error.value)


def test_a_correction_of_the_whole_map_is_not_taken_for_speed(monkeypatch):
    real=ICPPoseGraph.optimize;moved=[]
    def corrected(self):
        real(self);shift=.45 if not moved else 0.;moved.append(shift)
        for pose in self.poses:pose[0,3]+=shift
        return [pose.copy() for pose in self.poses]
    monkeypatch.setattr(ICPPoseGraph,'optimize',corrected)
    frames,_,_=trials.gap_recording(7,'normal',0.,False,scans=(8,1),sweeps=1,room=ROOM);speeds=[];correct=ContinuousTimeIMUDeskewer.correct_state
    monkeypatch.setattr(ContinuousTimeIMUDeskewer,'correct_state',lambda self,pose,velocity:(speeds.append(float(np.linalg.norm(velocity))),correct(self,pose,velocity))[1])
    builder=StaticTwinBuilder(.10,poisson_depth=5,commissioning_mode='mobile');builder.declared_lidar_height=trials.HEIGHT;builder.budgets['max_keyframes']=4
    builder.build(frames);assert moved[0]==.45 and max(speeds)<1.  # the cart is pushed at 0.35 m/s
