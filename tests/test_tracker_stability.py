"""Stable person identities (reports/tracking/README.md, all evidence SYNTHETIC): the extra walker case and the capture and
replay of tracker inputs that the ablation uses, and the opt-in tracking.stable_people behaviour."""
from pathlib import Path

import numpy as np
import pytest

from core.configuration import load_config
from core.contracts import Detection3D,SemanticClass
from tools import synthetic_walkers as sw
from tools import tracking_trials as tt
from tracking_and_navigation.kalman_9dof_tracker import KalmanMultiObjectTracker

ROOT=Path(__file__).resolve().parents[1]
DT=.0836;PERSON=int(SemanticClass.HUMAN_PEDESTRIAN);CART=int(SemanticClass.DYNAMIC_ROBOT_CART)


def part(x,low,high,y=0.,cls=PERSON,n=20):
    """A detection on one stretch of an upright body: its box and centre cover only the heights that were hit."""
    p=np.random.default_rng(int(100*(5+x+low))).uniform(-.1,.1,(n,3))+[x,y,0.];p[:,2]=np.linspace(low,high,n);size=np.array([high-low,.2,.2])
    up=np.array([[0,0,1.],[0,1,0],[-1,0,0]]);return Detection3D([x,y,(low+high)/2],np.maximum(size,.1),up,np.eye(7)[cls]*.93+.01,np.zeros(3),np.zeros(4),p,np.zeros(10),False,.01)


def track(scene,**kwargs):
    tracker=KalmanMultiObjectTracker(**kwargs);return [tracker.update(dets,10+i*DT,DT) for i,dets in enumerate(scene)]


def ids(frames):return {e.track_id for f in frames for e in f}


# ---- the extra case: the same walk as 'one', but nobody turns within one sweep ----
def test_smooth_turns_is_an_extra_case_on_the_same_route_as_one():
    assert sw.EXTRA_CASES==('one_smooth',) and 'one_smooth' not in sw.CASES  # the pooled result keeps its eight cases
    t=np.arange(.6,19.4,.01)
    for seed in (1,2,3):
        sharp,smooth=(sw.make_scene(case,seed) for case in ('one','one_smooth'));a,b=sharp.walkers[0],smooth.walkers[0]
        assert np.array_equal(sharp.boxes,smooth.boxes) and (a.height,a.radius)==(b.height,b.radius)
        gap=np.linalg.norm(a.position(t)-b.position(t),axis=1);assert gap.max()<.3 and np.median(gap)<.01
        turn=lambda w:np.linalg.norm(np.diff(w.position(t),n=2,axis=0),axis=1).max()/.01**2  # m/s^2
        assert turn(b)<8<40<turn(a)


# ---- the ablation replays what the pipeline's tracker was fed ----
def test_replaying_the_recorded_input_gives_the_pipelines_own_tracks(tmp_path):
    import torch
    from tools import tracker_ablation as ta
    torch.set_num_threads(1);scene=sw.make_scene('one',1);scene.duration=1.5;tt.commission(scene,tmp_path/'twin')
    sweeps=[];frames,_=tt.run_scene(scene,tmp_path/'twin',capture=sweeps);assert len(sweeps)==18 and sum(len(s[4]['end_to_end']) for s in sweeps)>10
    for mode in ta.FED:
        assert ta.replay(sweeps,mode,ta.VariantTracker)==frames[mode]
        assert ta.replay(sweeps,mode,lambda:ta.VariantTracker(established_first=True))==frames[mode+'_established_first']
        assert ta.replay(sweeps,mode,lambda:KalmanMultiObjectTracker(stable_people=True))==frames[mode+'_stable_people']
    config=tmp_path/'stable.yaml';config.write_text(f"extends: {(ROOT/tt.CONFIG).as_posix()}\ntracking:\n  stable_people: true\n",encoding='utf-8')
    published,_=tt.run_scene(scene,tmp_path/'twin',config=config);assert published['end_to_end']==frames['end_to_end_stable_people']!=frames['end_to_end']


def test_merging_joins_the_parts_of_one_person_only():
    from core.contracts import Detection3D
    from tools.tracker_ablation import merged
    def part(x,z,cls=2,n=20):
        p=np.random.default_rng(int(100*(x+z))).uniform(-.1,.1,(n,3))+[x,0.,z];return Detection3D(p.mean(0),np.full(3,.2),np.eye(3),np.eye(7)[cls],np.zeros(3),np.zeros(4),p,np.zeros(10),False,.01)
    out=merged([part(2.,.4),part(4.,.4),part(2.05,1.2),part(2.,.5,cls=3),part(4.1,1.3),part(2.1,1.6)],.3)
    assert sorted((len(d.points),int(d.class_probs.argmax())) for d in out)==[(20,3),(40,2),(60,2)]


# ---- tracking.stable_people ----
def uneven_walk(frames=60):
    """One walker at 1 m/s; every sweep hits another stretch of the body, so the centre height scatters by about 0.25 m."""
    rng=np.random.default_rng(4);return [[part(1.5+DT*i,low:=rng.uniform(0,.9),low+rng.uniform(.4,.8))] for i in range(frames)]


def test_a_walker_seen_at_changing_heights_keeps_one_track():
    scene=uneven_walk();assert .2<np.std([f[0].position[2] for f in scene])<.35
    assert len(ids(track(scene)))>1  # as shipped: the height jumps out of the gate and a new track starts
    stable=track(scene,stable_people=True);assert ids(stable)=={1} and all(len(f)==1 for f in stable)


def test_legs_and_torso_of_one_person_are_one_track_that_covers_both():
    scene=[[part(2.,0.,.6),part(2.12,1.1,1.7)] for _ in range(5)]
    assert all(len(f)==2 for f in track(scene))
    for (one,) in track(scene,stable_people=True):assert one.bbox_min[2]<.05 and one.bbox_max[2]>1.65 and len(one.member_points)==40


def test_two_people_side_by_side_and_parts_of_other_objects_are_not_joined():
    people=[[part(2.,0.,1.6),part(2.,.1,1.7,y=.45)] for _ in range(5)];carts=[[part(2.,0.,.4,cls=CART),part(2.05,1.1,1.5,cls=CART)] for _ in range(5)]
    for scene in (people,carts):assert all(len(f)==2 for f in track(scene,stable_people=True))


def test_only_people_get_the_wider_height():
    cart=lambda **k:track([[part(2.+DT*i,0.,.5+.02*(i%2),cls=CART)] for i in range(12)],**k)
    for a,b in zip(cart(),cart(stable_people=True)):assert np.array_equal(a[0].position,b[0].position) and np.array_equal(a[0].covariance,b[0].covariance)


def test_collision_safety_still_gets_people_seen_once_and_people_unseen_for_a_second():
    from tracking_and_navigation.safe_corridor_planner import SafeCorridorPlanner
    planner=SafeCorridorPlanner.__new__(SafeCorridorPlanner);planner.radius=.2
    blocked=lambda entities,x:not planner._dynamic_segment_clear(np.array([x,0,.625]),np.array([x,0,.625]),0.,0.,planner._dynamic_geometry(entities))
    tracker=KalmanMultiObjectTracker(stable_people=True);first=tracker.update([part(2.,0.,1.6)],10,DT);assert blocked(first,2.) and not blocked(first,4.)
    for i in range(1,12):tracker.update([part(2.,0.,1.6)],10+i*DT,DT)
    unseen=tracker.update([],10+11*DT+.95,DT);assert [e.state_kind for e in unseen]==['predicted'] and blocked(unseen,2.)


def test_stable_people_is_off_by_default_everywhere():
    assert KalmanMultiObjectTracker().stable_people is False
    for path in [ROOT/'config/system_config.yaml',*sorted((ROOT/'config/profiles').glob('*.yaml'))]:
        named=path.name=='hotspot_stable_people.yaml'  # the one profile that exists to compare the setting on a real walk
        assert load_config(path)['tracking'].get('stable_people') is named,path.name


def test_the_comparison_profile_changes_only_stable_people():
    profiles=ROOT/'config/profiles'
    usual,steady=load_config(profiles/'hotspot.yaml'),load_config(profiles/'hotspot_stable_people.yaml')
    assert usual['tracking'].pop('stable_people') is False and steady['tracking'].pop('stable_people') is True
    assert usual==steady


# ---- the tables of a replay with only some of the cases ----
@pytest.mark.parametrize('case,missing',[('one','one_smooth'),('one_smooth','one')])
@pytest.mark.parametrize('planner',[False,True])
def test_the_ablation_tables_do_not_need_every_case(tmp_path,capsys,case,missing,planner):
    import json
    from tools import mot_scoring,tracker_ablation as ta
    row={'variant':'shipped','mode':'end_to_end','case':case,'seed':1,'score':mot_scoring.score([(i*DT,[(1,1.,0.,True)],[(7,1.,.1,False)]) for i in range(5)])}
    if planner:row['planner']={'cover':[[5,5]]*4,'boxes':5,'area':1.,'sweeps':5}
    rows=tmp_path/'rows.json';rows.write_text(json.dumps([row]),encoding='utf-8');out=tmp_path/'summary.json'
    ta.main(['table',str(rows),'--out',str(out)]);text=capsys.readouterr().out
    assert text.count('shipped')==(2 if planner else 1) and 'no recorded run' in text and missing in text
    result=json.loads(out.read_text(encoding='utf-8'))['variants']['shipped']['end_to_end'];ran,empty=('eight_cases','one_smooth') if case=='one' else ('one_smooth','eight_cases')
    assert result[ran]['scores']['recall']==1 and (result[ran]['planner'] is not None)==planner and result[empty] is None
