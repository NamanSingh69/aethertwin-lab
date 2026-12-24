"""SYNTHETIC: calibrate_rig counts board poses, not holds, and refuses pose sets that cannot carry an extrinsic."""
import dataclasses,json
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from hole_board_synth import K,DIST,W,H,hole_holds,random_poses,true_extrinsics,as_built,record_drifting
from test_calibrate_rig import TAPE_GUESS,ARGS as MONITOR,HOLDS,capture_report,record_session,rotation_error
from tools import calibrate_rig,calibration_board as cb

HOLE_ARGS=['--target','holes','--initial-guess',TAPE_GUESS]


def run(tmp_path,monkeypatch,holds,*args,module='holes'):
    """main() on ready-made holds; returns (exit code, names of failed checks, last pass's report, accepted file or None)."""
    extractor=calibrate_rig.holes if module=='holes' else calibrate_rig.targets
    monkeypatch.setattr(extractor,'detect_holds',lambda recording,a:(holds,K,DIST,[W,H],'synthetic'))
    recording=tmp_path/'rec';capture_report(recording,synthetic=True);work=tmp_path/'w';output=tmp_path/'cal.json'
    code=calibrate_rig.main([str(recording),*(HOLE_ARGS if module=='holes' else MONITOR),'--output',str(output),'--workdir',str(work),'--rehearsal',*args])
    failed=[c['check'] for c in json.loads((work/'acceptance.json').read_text())['checks'] if not c['passed']]
    report=work/'pass2_targets.json';report=report if report.is_file() else work/'pass1_targets.json'
    return code,failed,json.loads(report.read_text()),json.loads(output.read_text()) if output.is_file() else None


def test_one_board_pose_repeated_is_one_pose(tmp_path,monkeypatch):
    rng=np.random.default_rng(3);T=true_extrinsics();geometry=cb.BoardGeometry()
    pose=random_poses(rng,1,T,geometry,(2.,2.6))[0]
    code,failed,report,data=run(tmp_path,monkeypatch,hole_holds(T,geometry,[pose]*14,rng))
    assert code==2 and data is None and 'accepted holds' in failed,failed
    assert report['holds_accepted']==1  # merged when the marker poses agree closely, else counted once
    assert all(h['accepted'] or 'same board pose' in h['reason'] for h in report['holds'])


def test_the_monitor_path_counts_poses_too(tmp_path,monkeypatch):
    T=true_extrinsics();record_session(tmp_path/'one',T,np.random.default_rng(7),holds=[HOLDS[4]],frames_per_hold=168)
    args=calibrate_rig.parser().parse_args([str(tmp_path/'one'),*MONITOR,'--output',str(tmp_path/'x.json')])
    (hold,),*_=calibrate_rig.targets.detect_holds(tmp_path/'one',args)
    split=[{'poses':hold['poses'][i*12:(i+1)*12],'clouds':hold['clouds'][i*12:(i+1)*12],'first_frame':i*13} for i in range(14)]
    code,failed,report,data=run(tmp_path,monkeypatch,split,module='monitor')
    assert code==2 and data is None and 'accepted holds' in failed,failed


def test_a_hold_split_by_a_dropped_frame_is_merged(tmp_path,monkeypatch):
    rng=np.random.default_rng(4);T=true_extrinsics();geometry=cb.BoardGeometry()
    holds=hole_holds(T,geometry,random_poses(rng,12,T,geometry),rng)
    first=holds[0];cloud=first['clouds'][0];order=rng.permutation(len(cloud))
    halves=[{'poses':first['poses'][:60],'clouds':[cloud[order[k::2]]],'first_frame':first['first_frame']+61*k} for k in (0,1)]
    code,failed,report,data=run(tmp_path,monkeypatch,halves+holds[1:])
    assert code==0,failed
    assert report['holds_found']==len(holds) and report['holds'][0]['frames']==120


def test_two_holds_a_few_centimetres_apart_are_one_pose(tmp_path,monkeypatch):
    rng=np.random.default_rng(8);T=true_extrinsics();geometry=cb.BoardGeometry()
    poses=random_poses(rng,12,T,geometry);d,b,yaw,tilt,lift=poses[0]
    code,failed,report,data=run(tmp_path,monkeypatch,hole_holds(T,geometry,poses+[(d+.04,b,yaw,tilt,lift)],rng))
    assert code==0,failed
    assert report['holds_accepted']==12 and sum('same board pose' in h.get('reason','') for h in report['holds'])==1


def test_near_parallel_boards_are_refused_however_many(tmp_path,monkeypatch):
    rng=np.random.default_rng(5);T=true_extrinsics();geometry=cb.BoardGeometry()
    poses=[(d,b,-b,0,.05) for d in (1.7,2.1,2.5,2.9) for b in (-14,0,14)]  # yaw cancels bearing: every board square on
    code,failed,report,data=run(tmp_path,monkeypatch,hole_holds(T,geometry,poses,rng))
    assert code==2 and data is None and 'fitted board normals spread deg' in failed,failed


def test_poses_bunched_in_one_place_are_refused(tmp_path,monkeypatch):
    rng=np.random.default_rng(6);T=true_extrinsics();geometry=cb.BoardGeometry()
    poses=[(2.2+.03*(i%2),0,yaw,tilt,.05) for i,(yaw,tilt) in enumerate((y,t) for y in (-30,-18,-6,6,18,30) for t in (-6,8))]
    code,failed,report,data=run(tmp_path,monkeypatch,hole_holds(T,geometry,poses,rng))
    assert code==2 and data is None and 'fitted board positions spread m' in failed,failed


def test_no_usable_hold_is_a_refusal_not_a_crash(tmp_path,monkeypatch):
    code,failed,report,data=run(tmp_path,monkeypatch,[])
    assert code==2 and data is None and 'accepted holds' in failed,failed


def wrong_and_accepted(data,T):
    """A calibration was written that is over 15 mm or half a degree from the truth."""
    if data is None:return False
    E=np.array(data['T_lidar_camera']);return np.linalg.norm(E[:3,3]-T[:3,3])>.015 or rotation_error(E,T)>.5


@pytest.mark.parametrize('seconds',[1.,5.,7.])
def test_short_holds_never_give_an_accepted_wrong_calibration(tmp_path,monkeypatch,seconds):
    rng=np.random.default_rng(int(30+seconds));T=true_extrinsics();geometry=as_built(rng)
    holds=hole_holds(T,geometry,random_poses(rng,14,T,geometry),rng,seconds=seconds)
    for hold in holds:hold['poses']=hold['poses'][:int(12*seconds)]
    code,failed,report,data=run(tmp_path,monkeypatch,holds)
    assert not wrong_and_accepted(data,T),failed
    if seconds>=7:assert code==0,failed  # 5 s is refused here (the simulated pattern is half filled): refusing is safe


def test_a_slowly_drifting_board_never_gives_an_accepted_wrong_calibration(tmp_path,monkeypatch):
    rng=np.random.default_rng(40);T=true_extrinsics();geometry=as_built(rng);recording=tmp_path/'drift'
    record_drifting(recording,T,geometry,random_poses(rng,13,T,geometry),rng,speed=.006);capture_report(recording,synthetic=True)
    output=tmp_path/'cal.json'
    code=calibrate_rig.main([str(recording),*HOLE_ARGS,'--output',str(output),'--rehearsal'])
    summary=json.loads((tmp_path/'drift_calibration'/'pass1_targets.json').read_text())
    assert summary['holds_found']>13  # the drift did split the placements into several still holds
    assert not wrong_and_accepted(json.loads(output.read_text()) if code==0 else None,T),code


def built_wrong(tmp_path,monkeypatch,markers,**photo):
    """A session with a board whose markers really sit at `markers` while the tool assumes the nominal places."""
    rng=np.random.default_rng(90);T=true_extrinsics();assumed=cb.BoardGeometry();real=dataclasses.replace(assumed,markers=markers)
    holds=hole_holds(T,real,random_poses(rng,14,T,assumed),rng,known=assumed,**photo)
    return run(tmp_path,monkeypatch,holds)


NOMINAL=cb.BoardGeometry().markers


@pytest.mark.parametrize('moved',[.015,.03])
def test_one_marker_out_of_place_is_refused(tmp_path,monkeypatch,moved):
    (x,y),*others=NOMINAL
    code,failed,report,data=built_wrong(tmp_path,monkeypatch,((x+moved,y),*others))
    assert code==2 and data is None and 'marker placement mm' in failed,failed
    placement=next(c for c in json.loads((tmp_path/'w'/'acceptance.json').read_text())['checks'] if c['check']=='marker placement mm')
    # The named marker is a best guess (the moved one in 85 of 144 synthetic cases), so only the size is pinned here.
    value=placement['value'];assert value['marker'].startswith('id ') and 'towards' in value['direction']
    assert abs(value['mm']-1000*moved)<.35*1000*moved and 'all four' in placement['advice'],placement


@pytest.mark.parametrize('blur,light',[(.85,.3),(1.1,.3),(1.1,1.)])
def test_blur_and_dim_light_do_not_condemn_a_correct_board(tmp_path,monkeypatch,blur,light):
    code,failed,report,data=built_wrong(tmp_path,monkeypatch,NOMINAL,blur=blur,light=light)
    # Neither marker check may fire. At 1.1 px some poses are lost altogether, and what is left of this set can then lie
    # too nearly in a line; that refusal is about where the board was held, not about the board.
    assert not [name for name in failed if name.startswith('marker')] and set(failed)<={'fitted board positions spread m'},failed
    assert code==(2 if failed else 0)


@pytest.mark.parametrize('order',[(1,0,3,2),(1,0,2,3)],ids=['mirrored','two ids swapped'])
def test_a_mirrored_or_mislabelled_board_is_refused(tmp_path,monkeypatch,order):
    code,failed,report,data=built_wrong(tmp_path,monkeypatch,tuple(NOMINAL[i] for i in order))
    assert code==2 and data is None,failed
