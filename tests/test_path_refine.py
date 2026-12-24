"""The whole-path correction of a commissioning scan, and the warning about a bent one. SYNTHETIC rooms."""
import sys
from pathlib import Path
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import change_trials as trials
from core.se3_math import inverse,transform_points

SIZE=np.array([7.,6.,2.8]);BOXES=np.array([(2.6,2.4,0,3.4,3.2,.9),(5.6,4.4,0,6.4,5.2,1.4),(.2,4.6,0,.9,5.6,1.9)],float)


def loop(count=72,seed=0):
    """One round through the room back to the start: (clouds in their own frames, true poses)."""
    rng=np.random.default_rng(seed);corner=np.array([(1.2,1.2),(5.4,1.2),(5.2,3.9),(1.6,4.),(1.2,1.2)]);u=np.linspace(0,4,count)
    where=np.c_[np.interp(u,range(5),corner[:,0]),np.interp(u,range(5),corner[:,1]),np.full(count,.4)];poses=[];clouds=[]
    for k,(points,_) in enumerate(trials.scan_room(rng,SIZE,BOXES,list(where))):
        T=np.eye(4);T[:3,:3]=Rotation.from_euler('z',2*np.pi*k/count).as_matrix();T[:3,3]=where[k];poses.append(T);clouds.append(transform_points(inverse(T),points))
    return clouds,poses


def drifted(poses,metres,degrees):
    """The same path with an error that grows evenly from nothing to this much at the end."""
    out=[]
    for k,T in enumerate(poses):
        s=k/(len(poses)-1);E=np.eye(4);E[:3,:3]=Rotation.from_euler('z',s*degrees,degrees=True).as_matrix();E[:3,3]=[s*metres,-.4*s*metres,0];centre=np.eye(4);centre[:3,3]=T[:3,3]
        out.append(centre@E@inverse(centre)@T)
    return out


def worst(poses,truth):return max(np.linalg.norm(a[:3,3]-b[:3,3]) for a,b in zip(poses,truth))


@pytest.fixture(scope='module')
def scan():return loop()


def test_a_path_that_drifted_is_brought_back(scan):
    from slam_and_twin.path_refine import refine_path
    clouds,truth=scan;bent=drifted(truth,.3,2.);assert worst(bent,truth)>.3
    fixed,report=refine_path(clouds,bent)
    assert report['applied'] and report['loops']>=2 and worst(fixed,truth)<.08
    np.testing.assert_allclose(fixed[0],bent[0],atol=1e-9)


def test_a_true_path_stays_where_it_is(scan):
    from slam_and_twin.path_refine import refine_path
    clouds,truth=scan;fixed,report=refine_path(clouds,truth);assert worst(fixed,truth)<.03


def test_a_path_that_never_comes_back_is_left_alone(scan):
    from slam_and_twin.path_refine import refine_path
    clouds,truth=scan;fixed,report=refine_path(clouds[:20],truth[:20])
    assert not report['applied'] and report['reason'] and all(np.array_equal(a,b) for a,b in zip(fixed,truth))


def test_a_correction_that_would_tear_the_path_is_refused(scan,monkeypatch):
    import slam_and_twin.path_refine as module
    clouds,truth=scan;bent=drifted(truth,.3,2.);monkeypatch.setattr(module,'TEAR_M',.001);fixed,report=module.refine_path(clouds,bent)
    assert not report['applied'] and 'tear' in report['reason'] and all(np.array_equal(a,b) for a,b in zip(fixed,bent))


def test_a_coarse_path_may_be_moved_further(scan):
    from slam_and_twin.path_refine import refine_path
    clouds,truth=scan;jumped=[T.copy() for T in truth]
    for T in jumped[40:]:T[:3,3]+=[.25,.1,0]
    away=lambda poses:worst([p for k,p in enumerate(poses) if not 36<=k<44],[p for k,p in enumerate(truth) if not 36<=k<44])  # the scans beside the jump are blended
    assert away(refine_path(clouds,jumped,tear_m=.4)[0])<.08 and away(refine_path(clouds,jumped)[0])>.1


def test_nothing_is_blended_across_a_capture_gap(scan):
    """After a gap the scans may stand elsewhere: the step between the two sides moves in one piece, not smeared over scans."""
    from slam_and_twin.path_refine import _submaps,refine_path
    assert [list(p) for p in _submaps(20,[9],8)]==[list(range(9)),list(range(9,20))]
    clouds,truth=scan;moved=[T.copy() for T in truth]
    for T in moved[40:]:T[:3,3]+=[.25,.1,0]
    fixed,report=refine_path(clouds,moved,breaks=[40]);assert report['applied'] and worst(fixed,truth)<.08


@pytest.mark.parametrize('metres,degrees,bent',[(0.,0.,False),(.35,2.5,True)])
def test_the_map_itself_says_whether_it_is_bent(scan,metres,degrees,bent):
    from slam_and_twin.change_report import bend_line,map_bend
    clouds,truth=scan;result=map_bend(clouds.__getitem__,drifted(truth,metres,degrees));assert result['bent'] is bent
    line=bend_line({'commissioning':{'bend':result}});assert (line is None)!=bent
    if bent:assert line.startswith('WARNING: this map is bent') and 'record' in line.lower()


def test_a_report_without_the_check_says_nothing():
    from slam_and_twin.change_report import bend_line
    assert bend_line({}) is None and bend_line({'commissioning':{}}) is None


def test_a_long_drift_is_followed_while_it_grows():
    """A real cart parked for ten minutes crept 1.2 m in the path: more than one comparison can find, a little at every stretch."""
    from slam_and_twin.path_refine import MAX_LOOP_M,refine_path
    rng=np.random.default_rng(1);T=np.eye(4);T[:3,3]=[3.,2.,.4];truth=[T]*160
    clouds=[transform_points(inverse(T),p) for p,_ in trials.scan_room(rng,SIZE,BOXES,[T[:3,3]]*160)];bent=drifted(truth,2.5*MAX_LOOP_M,8.)
    fixed,report=refine_path(clouds,bent);assert report['applied'] and worst(fixed,truth)<.08,report


def test_a_place_with_few_walls_still_counts_when_the_view_holds_it(scan,monkeypatch):
    """The real bench room scores .013, under the limit for a bare corridor, yet sliding by 0.3 m clearly fits worse there."""
    import slam_and_twin.path_refine as module
    clouds,truth=scan;bent=drifted(truth,.3,2.);monkeypatch.setattr(module,'WEAK',.9);fixed,report=module.refine_path(clouds,bent)
    assert report['applied'] and worst(fixed,truth)<.08
