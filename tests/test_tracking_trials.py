"""The SYNTHETIC tracking trials (tools/synthetic_walkers.py, tools/tracking_trials.py): the generator's geometry and
seeding, and one short scene through the real commissioning build and parked pipeline."""
import json
import numpy as np
import pytest

from tools import mot_scoring as mot
from tools import synthetic_walkers as sw
from tools import tracking_trials as tt

H=sw.LIDAR_HEIGHT


def ray(x,y,z):v=np.array([x,y,z],float);return (v/np.linalg.norm(v))[None]


def test_ray_ranges_to_a_body_are_exact():
    centre=np.array([[3.,0.]])
    assert sw.cast_cylinder(ray(1,0,0),centre,.2,0.,1.8)[0]==pytest.approx(2.8)
    assert np.isinf(sw.cast_cylinder(ray(0,1,0),centre,.2,0.,1.8)[0]) and np.isinf(sw.cast_cylinder(ray(-1,0,0),centre,.2,0.,1.8)[0])
    assert np.isinf(sw.cast_cylinder(ray(1,0,0),centre,.2,.85,1.5)[0])  # passes under a torso
    # From below into the bottom cap of a torso that is almost overhead.
    assert sw.cast_cylinder(ray(.1,0,.76),np.array([[.1,0.]]),.2,.85,1.5)[0]==pytest.approx(np.linalg.norm([.1,0,.76]))
    assert sw.cast_sphere(ray(1,0,0),np.array([[3.,0.,0.]]),.11)[0]==pytest.approx(2.89)


def lone(walkers):return sw.Scene('one',0,2.,(-3.,6.,-3.5,3.5,3.),np.zeros((0,6)),walkers)


def standing(identifier,x,y=0.):return sw.Walker(identifier,np.array([(0.,x,y),(9.,x,y)]))


def test_a_nearer_person_hides_a_farther_one_and_the_room():
    near,far=standing(1,2.),standing(2,3.5)
    both=lone([near,far]).scan(0,np.random.default_rng(1));alone=lone([far]).scan(0,np.random.default_rng(1))
    assert (alone[1]==2).sum()>=15 and (both[1]==1).sum()>(both[1]==2).sum()
    assert (both[1]==2).sum()<.3*(alone[1]==2).sum()
    points,owner,offsets=both
    assert np.hypot(points[owner==1,0]-2,points[owner==1,1]).max()<.6 and points[:,2].min()>-.03  # nothing below the horizon
    assert 4500<len(points)<=sw.SWEEP_POINTS and offsets.min()>=0 and offsets.max()<sw.SWEEP_SECONDS


def test_scenes_are_seeded_and_the_cases_are_what_they_say():
    for case in sw.CASES:
        a,b=sw.make_scene(case,3),sw.make_scene(case,3)
        assert np.array_equal(a.boxes,b.boxes) and a.dropped==b.dropped and len(a.walkers)==len(b.walkers)
        for u,v in zip(a.walkers,b.walkers):assert np.array_equal(u.keys,v.keys) and u.absent==v.absent
    assert not np.array_equal(sw.make_scene('one',3).walkers[0].keys,sw.make_scene('one',4).walkers[0].keys)
    assert [len(sw.make_scene(c,3).walkers) for c in sw.CASES]==[1,2,1,1,1,4,2,0]
    for seed in range(100,110):
        crossing=sw.make_scene('crossing',seed);t=np.arange(0,crossing.duration,.05)
        a,b=(w.position(t) for w in crossing.walkers);gap=np.linalg.norm(a-b,axis=1)
        assert .45<=gap.min()<=.8 and np.sign(a[0,1]-b[0,1])!=np.sign(a[-1,1]-b[-1,1])
        stand=sw.make_scene('stand_then_move',seed).walkers[0]
        assert np.ptp(stand.position(np.arange(0,7,.1)),axis=0).max()==0 and np.ptp(stand.position(np.arange(9,18,.1)),axis=0).max()>.5
        leaver=sw.make_scene('leave_reenter',seed);gone=~leaver.walkers[0].present(np.arange(0,leaver.duration,.1))
        assert 2.5<gone.sum()*.1<6.5 and not gone[0] and not gone[-1]
        dropped=sw.make_scene('dropped',seed);assert .25<len(dropped.dropped)/dropped.sweep_count<.55
        assert len(dropped.sweep_indices())+len(dropped.dropped)==dropped.sweep_count
        four=sw.make_scene('four',seed);assert sw._closest(four.walkers,four.duration)>=.45
        assert sw.make_scene('empty',seed).truth(5)==[]
        # The open floor is free of furniture, so only the occlusion case puts furniture between the LiDAR and a walker.
        boxes=sw.make_scene('one',seed).boxes;x0,x1,y0,y1=sw.ZONE
        assert not ((boxes[:,3]>0)&(boxes[:,0]<x1)&(boxes[:,4]>y0)&(boxes[:,1]<y1)).any()


def test_the_cabinet_hides_the_walker_for_part_of_the_time():
    scene=sw.make_scene('occlusion',100);rng=np.random.default_rng(0)
    returns=np.array([(scene.scan(i,rng)[1]==1).sum() for i in range(0,scene.sweep_count,3)])
    assert .1<(returns<5).mean()<.6 and returns.max()>20


@pytest.fixture(scope='module')
def short_run(tmp_path_factory):
    import torch
    torch.set_num_threads(1)
    scene=sw.make_scene('one',100);scene.duration=3.;twin=tmp_path_factory.mktemp('tracking')/'twin'
    tt.commission(scene,twin);return tt.run_scene(scene,twin)


def test_a_short_scene_through_the_real_pipeline_lines_up_with_its_truth(short_run):
    frames,diagnostics=short_run
    assert set(frames)==set(tt.MODES) and all(len(f)==36 for f in frames.values()) and diagnostics['sweeps_processed']==36
    assert diagnostics['walker_voxels']>100 and diagnostics['walker_voxels_novel']>=.9*diagnostics['walker_voxels']
    assert diagnostics['parked_localization']['accepted'] and diagnostics['parked_localization']['correction_m']<.05
    given=mot.score(frames['given_segmentation'])
    assert given['tp']>.5*given['gt'] and given['position_error_median_m']<.35  # a truth in another frame would match nothing
    any_class=mot.score(frames['end_to_end_any_class']);person=mot.score(frames['end_to_end'])
    assert person['track_positions']<=any_class['track_positions']
    seen=diagnostics['given_detections'];assert sum(seen['seen_walker_frames_with_0_1_2plus'])==diagnostics['walker_frames_visible']
    control=mot.score(frames['ideal_detections_established_first'])
    assert control['recall']>.95 and control['position_error_median_m']<.15  # the harness can score a good input highly


def test_report_is_labelled_synthetic_and_refuses_overlapping_runs(short_run,tmp_path):
    frames,diagnostics=short_run
    runs=[{'case':'one','seed':100,'scores':{mode:mot.score(frames[mode]) for mode in tt.MODES},'diagnostics':diagnostics}]
    path=tmp_path/'runs.json';tt._write(path,runs);out=tmp_path/'report.json'
    report=tt.main(['--merge',str(path),'--out',str(out)])
    assert json.loads(out.read_text(encoding='utf-8'))==report and report['synthetic'] is True and 'SYNTHETIC' in report['label']
    assert 'SYNTHETIC' in tt.table(report) and all('errors' not in s for s in report['runs'][0]['scores'].values())
    assert report['by_case']['one']['given_segmentation']['per_run_min_median_max']['recall'] is not None
    with pytest.raises(ValueError):tt.main(['--merge',str(path),str(path)])
