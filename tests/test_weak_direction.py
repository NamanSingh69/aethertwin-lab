"""A bare corridor lets a scan slide along it without any sign in fitness or RMSE; the build has to say so."""
import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import relocalization_trials as trials
from slam_and_twin.icp_pose_graph import point_to_plane_icp
from slam_and_twin.static_twin_builder import WEAK_DIRECTION,StaticTwinBuilder,weak_direction_line

CORRIDOR=(np.array([30.,2.2,2.7]),np.zeros((0,6)));ROOM=(np.array([8.,6.,3.]),np.zeros((0,6)))


def held(size,boxes,seed=0):
    rng=np.random.default_rng(seed);place=np.array([size[0]*.5,size[1]*.45,.2])
    look=lambda p:np.concatenate([trials.sweep(rng,p,np.eye(3),size,boxes) for _ in range(4)])
    return point_to_plane_icp(look(place+[.1,.02,0]),look(place),np.eye(4),voxel=.1)[1]


def test_a_corridor_scores_far_below_every_room_although_its_fit_is_perfect():
    hall=held(*CORRIDOR);assert hall['fitness']>.95 and hall['information_rank']==6 and hall['weakest_direction']<WEAK_DIRECTION/2
    assert min(held(*trials.make_room(s),seed=s)['weakest_direction'] for s in range(400,406))>3*WEAK_DIRECTION


@pytest.mark.parametrize('space,weak',[(CORRIDOR,True),(ROOM,False)])
def test_the_build_names_the_scans_that_could_slide(space,weak,capsys):
    frames,_,_=trials.gap_recording(7,'normal',0.,False,scans=(8,1),sweeps=1,room=space)
    builder=StaticTwinBuilder(.10,poisson_depth=5);builder.declared_lidar_height=trials.HEIGHT;builder.build(frames)
    found=builder.report['commissioning']['weak_direction_scans'];line=weak_direction_line(builder.report);printed=capsys.readouterr().out
    assert bool(found)==weak and (line is not None)==weak and ('could slide' in printed)==weak
    if weak:assert line.startswith('WARNING') and str(len(found)) in line


def test_a_scan_that_saw_no_ceiling_is_free_to_slide_up_and_not_along_the_walls():
    rng=np.random.default_rng(3);place=np.array([4.,2.7,.2]);look=lambda p:np.concatenate([trials.sweep(rng,p,np.eye(3),*ROOM) for _ in range(4)])
    walls=lambda p:(lambda q:q[q[:,2]+p[2]<2.3])(look(p))
    found=point_to_plane_icp(walls(place+[.1,.02,0]),walls(place),np.eye(4),voxel=.1)[1]
    assert found['weakest_direction']<WEAK_DIRECTION and abs(found['weakest_axis'][2])>.9 and abs(held(*CORRIDOR)['weakest_axis'][0])>.9
    line=weak_direction_line({'commissioning':{'weak_direction_scans':[3,4,5],'weak_direction_vertical':[3,5]}})
    assert line.startswith('WARNING') and 'ceiling' in line and 'boxes' not in line
    assert 'boxes' in weak_direction_line({'commissioning':{'weak_direction_scans':[3,4,5],'weak_direction_vertical':[4]}})


def test_a_report_from_before_this_check_has_nothing_to_say():assert weak_direction_line({'commissioning':{}}) is None
