"""After a capture gap the build says whether the join is clearly the best match, ambiguous, or does not match
(slam_and_twin/global_relocalization.gap_join). Synthetic rooms only; nothing here was measured in a real room."""
import json
import numpy as np
import pytest
from scipy.spatial.transform import Rotation
from core.se3_math import inverse,transform_points
from slam_and_twin import static_twin_builder
from slam_and_twin.global_relocalization import gap_join,gap_verdict,global_relocalize,TwinSearchIndex
from slam_and_twin.static_twin_builder import StaticTwinBuilder,gap_join_lines
from tools import relocalization_trials as trials


def shifted(pose,x=0.,y=0.):
    out=pose.copy();out[:3,3]+=[x,y,0];return out


@pytest.fixture(scope='module')
def room():
    size,boxes=trials.make_room(1);points=trials.commission(1,size,boxes)
    rng=np.random.default_rng([1,0,13]);truth=trials.station_pose(rng,size,boxes);cloud,_=trials.scan_at(rng,truth,size,boxes)
    return points,truth,cloud


def test_the_right_place_is_clearly_the_best(room):
    points,truth,cloud=room
    found=gap_join(cloud,points,truth,shifted(truth,.8),3.)
    assert found['verdict']=='clear' and found['reason'] is None,found
    assert found['settled_m']<.05
    assert found['moved_m']==pytest.approx(.8,abs=.01) and found['reach_m']==pytest.approx(3.3) and found['inlier']>.8
    json.dumps(found)  # it goes into reconstruction.json


def test_a_clear_join_says_how_far_the_scan_would_still_shift(room):
    points,truth,cloud=room
    found=gap_join(cloud,points,shifted(truth,.2),truth,3.)
    assert found['settled_m']==pytest.approx(.2,abs=.05)
    line=gap_join_lines({'commissioning':{'capture_gaps':[{'seconds':3.,'scan':4,'join':{**found,'verdict':'clear'}}]}})[0]
    assert '0.2' in line and 'shift' in line


def test_a_join_one_metre_off_is_reported_with_where_the_scan_fits(room):
    points,truth,cloud=room
    found=gap_join(cloud,points,shifted(truth,1.),truth,3.)
    assert found['verdict']=='no_match' and found['rival_m']==pytest.approx(1.,abs=.1),found


def test_a_join_farther_than_the_cart_can_walk_does_not_match(room):
    points,truth,cloud=room
    found=gap_join(cloud,points,truth,shifted(truth,3.),1.)
    assert found['verdict']=='no_match' and 'could have moved' in found['reason'] and found['moved_m']>found['reach_m'],found


def test_in_a_symmetric_room_the_mirror_place_counts_only_if_the_cart_could_reach_it():
    size,boxes=trials.make_room(2,symmetric=True);points=trials.commission(2,size,boxes)
    rng=np.random.default_rng([2,0,13]);truth=trials.station_pose(rng,size,boxes);cloud,_=trials.scan_at(rng,truth,size,boxes)
    mirror=truth.copy();mirror[:3,3]=[size[0]-truth[0,3],size[1]-truth[1,3],truth[2,3]]
    apart=float(np.linalg.norm(mirror[:3,3]-truth[:3,3]));assert apart>2.
    near=gap_join(cloud,points,truth,truth,apart+1.)
    assert near['verdict']=='ambiguous' and near['rival_m']==pytest.approx(apart,abs=.15) and near['rival_deg']>170,near
    far=gap_join(cloud,points,truth,truth,max(apart/2-.3,.2))
    assert far['verdict']=='clear',far


def test_a_scan_that_cannot_be_checked_says_so(room):
    points,truth,_=room
    found=gap_join(np.ones((20,3)),points,truth,truth,3.)
    assert found['verdict']=='not_checked' and found['reason']


def test_the_verdict_is_a_pure_function_of_the_numbers():
    base={'moved_m':1.,'reach_m':3.,'inlier':.9,'violation':.02,'score':.88,'constrained':True,'rival_score':None,'rival_m':None,'rival_deg':None}
    assert gap_verdict(base)==('clear',None)
    assert gap_verdict({**base,'rival_score':.5,'rival_m':2.,'rival_deg':0.})[0]=='clear'
    verdict,reason=gap_verdict({**base,'rival_score':.87,'rival_m':2.,'rival_deg':0.});assert verdict=='ambiguous' and '2.00 m' in reason
    verdict,reason=gap_verdict({**base,'rival_score':.99,'rival_m':2.,'rival_deg':0.});assert verdict=='no_match' and '2.00 m' in reason
    # Tuning seeds: wrong joins one desk or a half turn off led the true place by up to .063 (partly mapped), so a tie is .07 wide.
    assert gap_verdict({**base,'rival_score':.817,'rival_m':1.6,'rival_deg':0.})[0]=='ambiguous'
    assert gap_verdict({**base,'inlier':.2,'score':.18})[0]=='no_match'
    assert gap_verdict({**base,'constrained':False})[0]=='ambiguous'


def test_the_search_can_be_limited_to_where_the_cart_could_be(room):
    points,truth,cloud=room;index=TwinSearchIndex(points)
    result=global_relocalize(cloud,index,truth[:3,:3].T@[0,0,1],within=(truth[:3,3],1.5))
    assert result['candidates']
    # The coarse cells are limited; refinement may end a little outside.
    assert all(np.linalg.norm(c['pose'][:2,3]-truth[:2,3])<2.3 for c in result['candidates'])
    metres,degrees=trials.pose_error(result['candidates'][0]['pose'],truth);assert metres<.1 and degrees<1.


BARE=(np.array([8.,6.,3.]),np.zeros((0,6)))  # walls and ceiling only: turned 180 degrees about its centre it is itself


def build(kind,gap_s=3.,moved=True,seed=7,**options):
    frames,truth,first=trials.gap_recording(seed,kind,gap_s,moved,scans=(12,2),sweeps=1,**options)
    builder=StaticTwinBuilder(.10,poisson_depth=5);builder.declared_lidar_height=trials.HEIGHT
    return builder.build(frames),truth,first


def test_the_builder_reports_and_prints_the_join_after_a_gap(capsys):
    builder,_,first=build('normal')
    commissioning=builder.report['commissioning'];(gap,)=commissioning['capture_gaps'];join=gap['join']
    assert gap['scan']==first and join['verdict']=='clear' and join['check_s']>0 and commissioning['gap_join_warning'] is False,join
    assert join['reach_m']==pytest.approx(3.+1/3+.3,abs=.01)  # walking speed times the time since the last scan, plus slack
    printed=capsys.readouterr().out
    assert 'clearly the best match' in printed and 'WARNING' not in printed
    assert gap_join_lines(builder.report)==[line for line in printed.splitlines() if 'GAP CHECK' in line]


def test_a_join_that_cannot_be_told_apart_warns_and_moves_nothing(capsys,monkeypatch):
    builder,_,_=build('normal',gap_s=10.,moved=False,room=BARE)
    commissioning=builder.report['commissioning'];join=commissioning['capture_gaps'][0]['join']
    assert join['verdict']=='ambiguous' and join['rival_m'] is not None and commissioning['gap_join_warning'] is True,join
    printed=capsys.readouterr().out
    assert 'WARNING' in printed and f"{join['rival_m']:.2f} m away" in printed and 'record again' in printed
    monkeypatch.setattr(static_twin_builder,'gap_join',lambda *a,**k:{'verdict':'clear','reason':None,'reach_m':0.,'check_s':0.})
    unchecked,_,_=build('normal',gap_s=10.,moved=False,room=BARE)
    np.testing.assert_allclose(np.array(builder.poses),np.array(unchecked.poses),atol=1e-8)  # two builds differ by ~5e-11 anyway
    np.testing.assert_allclose(builder.points,unchecked.points,atol=1e-8)


def test_a_check_that_fails_warns_and_the_build_finishes(capsys,monkeypatch):
    monkeypatch.setattr(static_twin_builder,'gap_join',lambda *a,**k:(_ for _ in ()).throw(MemoryError('no room')))
    builder,_,_=build('normal')
    assert builder.report['commissioning']['capture_gaps'][0]['join']['verdict']=='not_checked'
    assert builder.report['commissioning']['gap_join_warning'] is True and 'WARNING' in capsys.readouterr().out


def test_a_recording_without_a_gap_is_not_checked_and_its_report_gains_nothing(capsys,monkeypatch):
    def forbidden(*a,**k):raise AssertionError('no gap, no check')
    monkeypatch.setattr(static_twin_builder,'gap_join',forbidden)
    frames,_,_=trials.gap_recording(7,'normal',3.,True,scans=(8,0),sweeps=1)
    builder=StaticTwinBuilder(.10,poisson_depth=5);builder.declared_lidar_height=trials.HEIGHT;builder.build(frames)
    assert builder.report['commissioning']['capture_gaps']==[] and 'gap_join_warning' not in builder.report['commissioning']
    assert gap_join_lines(builder.report)==[] and 'GAP CHECK' not in capsys.readouterr().out


def test_the_check_reads_the_frames_a_disk_backed_build_wrote(tmp_path):
    frames,_,first=trials.gap_recording(7,'normal',3.,True,scans=(8,2),sweeps=1)
    builder=StaticTwinBuilder(.10,poisson_depth=5,storage_path=tmp_path/'twin');builder.declared_lidar_height=trials.HEIGHT
    try:
        builder.build(frames)
        assert builder.report['commissioning']['capture_gaps'][0]['join']['verdict']=='clear'
    finally:builder.close()
