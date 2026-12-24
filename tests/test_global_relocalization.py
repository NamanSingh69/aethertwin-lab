"""Prior-free relocalization for a parked rig (gravity fixes roll and pitch) and the opt-in bump re-check.
Synthetic rooms only (tools/relocalization_trials.py); nothing here was measured in a real room."""
import copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
import yaml
from core.se3_math import se3_exp,inverse,transform_points
from slam_and_twin.global_relocalization import TwinSearchIndex,global_relocalize,ParkedRecheck,TwinEvidence,pose_evidence
from tools import relocalization_trials as trials

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def room():
    size,boxes=trials.make_room(1)
    return size,boxes,trials.commission(1,size,boxes)


def draw(room,trial,level='normal'):
    size,boxes,_=room;rng=np.random.default_rng([1,trial,13])
    truth=trials.station_pose(rng,size,boxes)
    cloud,up=trials.scan_at(rng,truth,size,trials.changed_clutter(rng,size,boxes,truth[:3,3],level))
    return truth,cloud,up


def test_a_station_is_found_anywhere_in_the_twin_without_a_prior(room):
    index=TwinSearchIndex(room[2])
    for trial in (0,1,2):
        truth,cloud,up=draw(room,trial)
        result=global_relocalize(cloud,index,up)
        assert result['accepted'],result.get('reason')
        metres,degrees=trials.pose_error(result['pose'],truth)
        assert metres<.1 and degrees<1.
        assert result['score']>result['second_score'] and result['candidates'][0]['score']==result['score']
        scores=[c['score'] for c in result['candidates']];assert scores==sorted(scores,reverse=True)


def test_the_search_is_deterministic(room):
    _,cloud,up=draw(room,3)
    a=global_relocalize(cloud,TwinSearchIndex(room[2]),up);b=global_relocalize(cloud,TwinSearchIndex(room[2]),up)
    assert a['accepted']==b['accepted'];np.testing.assert_allclose(a['candidates'][0]['pose'],b['candidates'][0]['pose'],atol=1e-6)


def test_a_symmetric_room_is_refused_as_ambiguous():
    size,boxes=trials.make_room(2,symmetric=True);twin=TwinSearchIndex(trials.commission(2,size,boxes))
    for trial in (0,1):
        rng=np.random.default_rng([2,trial,13]);truth=trials.station_pose(rng,size,boxes)
        cloud,up=trials.scan_at(rng,truth,size,boxes)
        result=global_relocalize(cloud,twin,up)
        assert result['accepted'] is False and result['pose'] is None and 'ambiguous' in result['reason']


def test_a_scan_of_another_room_and_an_empty_scan_are_refused(room):
    index=TwinSearchIndex(room[2])
    size,boxes=trials.make_room(5);rng=np.random.default_rng(5);truth=trials.station_pose(rng,size,boxes)
    cloud,up=trials.scan_at(rng,truth,size,boxes)
    for scan in (cloud,cloud[:5]):
        result=global_relocalize(scan,index,up)
        assert result['accepted'] is False and result['pose'] is None and result['reason']


def recheck_run(room,poses,**options):
    """Offer 4 sweeps from each true pose as one check; the station stays where it was first localized."""
    size,boxes,twin=room;rng=np.random.default_rng(9);check=ParkedRecheck(every_s=1.,**options);station=poses[0];states=[];now=0.
    try:
        check.update(now-1.,np.empty((0,3)),station,lambda:twin)  # the first check is due one interval after this
        for pose,furniture in poses[1]:
            for _ in range(4):
                states.append(check.update(now,trials.sweep(rng,pose[:3,3],pose[:3,:3],size,furniture),station,lambda:twin));now+=.1
            check.wait();now+=1.;states.append(check.update(now,np.empty((0,3)),station,lambda:twin))
    finally:check.close()
    return check,states


def test_a_bumped_station_is_reported_only_after_consecutive_checks_and_never_moved(room):
    size,boxes,_=room;station,_,_=draw(room,0);bumped=station@se3_exp([0,0,np.radians(6),.25,0,0])
    here=(station,boxes);there=(bumped,boxes);held=station.copy()
    check,states=recheck_run(room,(station,[here,there,there,here]))
    assert all(states) and check.report['consecutive']==0 and check.report['checks']==4  # two bumped checks are not enough
    check,states=recheck_run(room,(station,[here,there,there,there,here]))
    assert states[0] is True and states[-1] is False and check.report['status']=='moved'  # a moved rig stays invalid
    assert check.report['delta_m']>.1 and 'moved' in check.report['reason'] and 'start Live again' in check.report['reason'] and check.report['check_ms']>0
    np.testing.assert_array_equal(station,held)


def test_an_unconfirmable_view_invalidates_and_a_later_match_restores(room):
    size,boxes,_=room;station,_,_=draw(room,0);x,y,_=station[:3,3]
    boxed=np.array([trials.box(x+dx,y+dy,0,sx,sy,3.5) for dx,dy,sx,sy in ((.3,0,.1,.7),(-.3,0,.1,.7),(0,.3,.7,.1),(0,-.3,.7,.1))])
    here=(station,boxes);hidden=(station,np.r_[boxes,boxed])
    check,states=recheck_run(room,(station,[here,hidden,hidden,hidden]))
    assert states[-1] is False and check.report['status']=='unconfirmed'
    check,states=recheck_run(room,(station,[here,hidden,hidden,hidden,here]))
    assert states[-1] is True and check.report['status']=='ok'


def parked_run(offset,frames_count=6,later=None,room=None,restart_at=None,**live):
    """A parked pipeline fed simulator frames whose prior is `offset` from the truth. room=(size,boxes,points,truth):
    the twin and the sweeps come from that synthetic room instead, with a non-identity floor transform."""
    torch=pytest.importorskip('torch')
    from core.pipeline import LabPipeline,load_commissioned_assets
    from ingestion.synthetic_lab_simulator import SyntheticLabSimulator
    config=yaml.safe_load((ROOT/'config/system_config.yaml').read_text(encoding='utf-8'));config['device']='cpu'
    config['live'].update(parked_relocalize=True,**live)
    twin,static,grid=load_commissioned_assets(ROOT/f"assets/twin_seed{config['seed']}")
    source=SyntheticLabSimulator(config['seed'],config,mobile=False)
    try:frames=[source.next_frame() for _ in range(frames_count)]
    finally:source.close()
    if room is None:
        truth=frames[0].sensor_pose_world.copy();shifted=[replace(f,sensor_pose_world=truth@offset) for f in frames]
    else:
        size,boxes,points,truth=room;rng=np.random.default_rng(3);prior=offset@truth  # offset: a turn and shift in the world
        floor=se3_exp([0,0,.5,1.,-2.,0]);twin.floor_transform=floor;twin.points=transform_points(floor,points)
        def at_rest(frame):
            returns=trials.sweep(rng,truth[:3,3],truth[:3,:3],size,boxes);data=np.zeros((len(returns),7),np.float32)
            data[:,:3]=returns;data[:,3]=.5;data[:,4:6]=1;data[:,6]=np.linspace(0,frame.sweep_duration,len(returns))
            accel=frame.imu_to_lidar[:3,:3].T@truth[:3,:3].T@[0,0,9.80665]
            return replace(frame,sensor_pose_world=prior,lidar_points=data,beam_ids=None,return_metadata_valid=False,lidar_origins=None,painted_features=None,
                rgb=None,depth=None,calibration=None,camera_timestamp=None,camera_pose_in_lidar=None,gemini_rgbd_cloud=None,
                rplidar_s2_points=None,rplidar_timestamp=None,
                imu_samples=tuple(replace(s,accel=accel,gyro=np.zeros(3)) for s in frame.imu_samples))
        shifted=[at_rest(f) for f in frames];truth=floor@truth
    if later is not None:  # the rig is bumped from frame later[0] on: the same world seen from truth@later[1]
        for i in range(later[0],len(shifted)):
            points=shifted[i].lidar_points.copy();points[:,:3]=transform_points(inverse(later[1]),points[:,:3])
            shifted[i]=replace(shifted[i],lidar_points=points)
    threads=torch.get_num_threads();torch.set_num_threads(min(2,threads))
    pipeline=LabPipeline(copy.deepcopy(config),ROOT/config['perception']['checkpoint'],twin,static,grid)
    try:
        states=[]
        for i,f in enumerate(shifted):
            if i==restart_at:pipeline.restart_parked_localization()  # the operator selects Live again
            states.append(pipeline.process(f))
            if getattr(pipeline,'_recheck',None) is not None:pipeline._recheck.wait()
    finally:pipeline.close();torch.set_num_threads(threads)
    return truth,states


FAR=se3_exp([0,0,0,3.,0,0])


def test_global_relocalization_is_off_by_default_and_changes_nothing():
    _,states=parked_run(FAR)
    report=states[-1].diagnostics['parked_localization']
    assert report['accepted'] is False and set(report)<={'sweeps','attempts','accepted','prior_pose','reason','fitness','rmse_m','information_rank','correction_m','correction_deg','inlier','violation',
        'score','rival_score','cross_check','elapsed_s'}
    assert 'parked_recheck' not in states[-1].diagnostics


def test_the_pipeline_labels_a_refused_global_search_and_keeps_the_prior():
    _,states=parked_run(FAR,global_relocalize=True)  # the simulator room repeats itself: two stations explain the scan
    report=states[-1].diagnostics['parked_localization']
    assert report['method']=='global_search' and report['accepted'] is False and 'ambiguous' in report['reason'] and report['prior_reason']
    assert states[-1].validity['localization'] is False
    np.testing.assert_allclose(states[-1].sensor_pose_world,states[0].sensor_pose_world,atol=1e-9)


def test_a_station_far_from_the_prior_is_recovered_by_the_labelled_global_search(room):
    station,_,_=draw(room,0)
    truth,states=parked_run(se3_exp([0,0,np.radians(100),2.,1.,0]),room=(*room,station),global_relocalize=True)
    report=states[-1].diagnostics['parked_localization']
    assert report['method']=='global_search' and report['prior_reason'] and report['global']['elapsed_s']>0
    assert report['accepted'],report['global'].get('reason')
    metres,degrees=trials.pose_error(states[-1].sensor_pose_world,truth)
    assert metres<.1 and degrees<1. and states[-1].validity['localization'] is True


def test_the_pipeline_recheck_invalidates_a_bumped_parked_run_without_jumping():
    bump=se3_exp([0,0,np.radians(8),.3,0,0])
    _,states=parked_run(np.eye(4),frames_count=30,later=(12,bump),parked_recheck_seconds=.1,parked_recheck_strikes=2,global_relocalize=True)
    assert states[8].validity['localization'] is True and states[-1].validity['localization'] is False
    assert states[-1].diagnostics['parked_recheck']['status'] in ('moved','unconfirmed')
    assert states[-1].diagnostics['parked_localization']['method']=='prior_icp'  # a moved rig is not searched for again
    np.testing.assert_allclose(states[-1].sensor_pose_world,states[8].sensor_pose_world,atol=1e-9)


FALSE_ACCEPT=se3_exp([0,0,np.radians(70),3.,0,0])  # the simulator room: prior ICP converges 3.4 m and 90 deg wrong


def test_a_wrong_prior_based_fit_is_not_accepted():
    truth,states=parked_run(FALSE_ACCEPT)
    report=states[-1].diagnostics['parked_localization']
    assert report['accepted'] is False,(trials.pose_error(states[-1].sensor_pose_world,truth),dict(report))
    assert 'twin' in report['reason'] and 0<=report['inlier']<=1 and 0<=report['violation']<=1
    assert states[-1].validity['localization'] is False
    np.testing.assert_allclose(states[-1].sensor_pose_world,states[0].sensor_pose_world,atol=1e-9)


def test_a_rejected_fit_goes_on_to_the_global_search():
    _,states=parked_run(FALSE_ACCEPT,global_relocalize=True)
    report=states[-1].diagnostics['parked_localization']
    assert report['method']=='global_search' and report['accepted'] is False and 'twin' in report['prior_reason']


def sheet(a,b,c):
    u,v=np.meshgrid(a,b);return c(u.ravel(),v.ravel())


def test_a_ray_that_only_grazes_a_surface_is_not_a_see_through():
    scan=np.random.default_rng(0).uniform(-1,1,(300,3));step=np.arange(-6,6,.03)
    azimuth=np.linspace(-np.pi,np.pi,400,endpoint=False)
    table=sheet(step,step,lambda x,y:np.c_[x,y,np.full_like(x,.2)])  # horizontal, just above the sensor
    low=np.radians(4);rays=5*np.c_[np.cos(low)*np.cos(azimuth),np.cos(low)*np.sin(azimuth),np.full(len(azimuth),np.sin(low))]
    assert TwinEvidence(table).score(scan,rays,np.eye(4))[1]<.05  # shallow: noise, not evidence of a wrong pose
    wall=sheet(step,np.arange(-1,2,.03),lambda y,z:np.c_[np.full_like(y,2.),y,z])
    ahead=np.linspace(-.5,.5,100);head_on=4*np.c_[np.cos(ahead),np.sin(ahead),np.zeros(100)]
    assert TwinEvidence(wall).score(scan,head_on,np.eye(4))[1]>.95


def test_a_wrong_fit_from_inside_the_start_range_is_not_accepted():
    size,boxes=trials.make_room(2);station=trials.station_pose(np.random.default_rng([2,3]),size,boxes)
    points=trials.commission_station(2,size,boxes,station)
    prior=trials.offset_prior(station,.8,np.pi/3,0)  # parked 0.8 m off: one ICP run ends 0.67 m wrong
    truth,states=parked_run(prior@inverse(station),room=(size,boxes,points,station))
    report=states[-1].diagnostics['parked_localization']
    metres,_=trials.pose_error(states[-1].sensor_pose_world,truth)
    assert not report['accepted'] or metres<.1,(metres,dict(report))


def test_a_scan_that_sees_through_the_twin_is_refused_however_much_of_it_is_explained(room):
    truth,cloud,_=draw(room,0,'none');x,y,_=truth[:3,3]  # four screens mapped 1 m around the station, since removed
    wide=np.arange(-1.5,1.5,.03);near=np.arange(-1,1,.03);tall=np.arange(0,3,.03)
    screens=[sheet(wide,tall,lambda a,z:np.c_[np.full_like(a,x+side),y+a,z]) for side in (-1.,1.)]
    screens+=[sheet(near,tall,lambda a,z:np.c_[x+a,np.full_like(a,y+side),z]) for side in (-1.,1.)]
    evidence=pose_evidence(cloud,np.concatenate([room[2],*screens]),truth)
    assert evidence['inlier']>.9 and 'pass through' in str(evidence['reason']),evidence


def test_unconfirmed_checks_do_not_count_towards_moved():
    check=ParkedRecheck(1.)
    try:
        for verdict in ('unconfirmed','unconfirmed','moved'):check._apply({'verdict':verdict})
        assert check.valid is False and check.report['status']=='unconfirmed'  # invalid, but recoverable
        check._apply({'verdict':'ok'});assert check.valid is True
        for verdict in ('moved','moved','moved','ok'):check._apply({'verdict':verdict})
        assert check.valid is False and check.report['status']=='moved'
    finally:check.close()


def test_no_sweeps_are_kept_once_the_attempts_are_spent():
    pytest.importorskip('torch')
    from core.pipeline import LabPipeline
    spent=SimpleNamespace(PARKED_ATTEMPTS=5,PARKED_SWEEPS=4,_parked_sweeps=[],_parked_imu=[],_parked_localization={'attempts':5,'accepted':False},config={'live':{}})
    for _ in range(9):LabPipeline._relocalize_parked(spent,SimpleNamespace(lidar_points=np.zeros((10,7)),imu_samples=(1,)))
    assert spent._parked_sweeps==[] and spent._parked_imu==[]


def test_the_last_refused_attempt_says_it_gave_up(monkeypatch):
    from core.pipeline import LabPipeline
    monkeypatch.setattr(LabPipeline,'PARKED_ATTEMPTS',2)
    _,states=parked_run(FAR,frames_count=12)
    told=[text for text in states[-1].active_alerts if text.startswith('[LOCALIZATION]')]
    assert len(told)==2 and 'up to 1 more' in told[0] and 'gave up after 2 attempts' in told[1] and LabPipeline.PARKED_NEXT in told[1]


def test_a_map_too_dense_to_load_is_a_refused_attempt_and_gives_up(monkeypatch):
    from core.pipeline import LabPipeline
    from slam_and_twin.tiled_map import MapBudgetExceeded
    def too_dense(self,pose):raise MapBudgetExceeded('Local ICP measured-point budget exceeded')
    monkeypatch.setattr(LabPipeline,'_parked_twin_points',too_dense);monkeypatch.setattr(LabPipeline,'PARKED_ATTEMPTS',2)
    _,states=parked_run(np.eye(4),frames_count=10)
    report=states[-1].diagnostics['parked_localization']
    assert report['attempts']==2 and report['accepted'] is False and 'budget exceeded' in report['reason']
    assert any('gave up after 2 attempts' in text for text in states[-1].active_alerts)


@pytest.mark.parametrize('error',[MemoryError(),OSError('disk gone'),__import__('sqlite3').DatabaseError('damaged')])
def test_any_failure_to_read_the_map_is_a_refused_attempt_with_a_reason(monkeypatch,error):
    from core.pipeline import LabPipeline
    def broken(self,pose):raise error
    monkeypatch.setattr(LabPipeline,'_parked_twin_points',broken);monkeypatch.setattr(LabPipeline,'PARKED_ATTEMPTS',2)
    _,states=parked_run(np.eye(4),frames_count=10);report=states[-1].diagnostics['parked_localization']
    assert report['attempts']==2 and report['reason']==(str(error) or 'MemoryError')


def test_a_search_that_runs_out_of_memory_names_the_reason(monkeypatch):
    import core.pipeline as pipeline
    def starved(points):raise MemoryError()
    monkeypatch.setattr(pipeline,'TwinSearchIndex',starved)
    _,states=parked_run(np.eye(4),frames_count=10)
    assert states[-1].diagnostics['parked_localization']['cross_check']['reason']=='MemoryError'


def test_the_rig_profiles_can_load_a_moving_scans_map_around_the_cart():
    from core.configuration import load_config
    for name in ('hotspot','hotspot_parked_fast','hotspot_stable_people'):  # one station: 57,256 points within 8 m on 5 Nov
        assert load_config(ROOT/f'config/profiles/{name}.yaml')['mapping']['localization_max_points']>=1000000


def test_selecting_live_again_clears_a_bump():
    bump=se3_exp([0,0,np.radians(8),.3,0,0])
    _,states=parked_run(np.eye(4),frames_count=44,later=(12,bump),restart_at=30,parked_recheck_seconds=.1,parked_recheck_strikes=2)
    assert states[29].validity['localization'] is False
    assert any(text.startswith('[LOCALIZATION]') and 'start mark' in text for text in states[29].active_alerts)
    left=[text for text in states[-1].active_alerts if text.startswith('[LOCALIZATION]')]
    assert not any('start 1:' in text or 'has moved' in text for text in left)  # the old warning goes with the old station
    assert all('fits as well' in text for text in left)  # the simulator room repeats itself, and the new start says so
    assert states[-1].validity['localization'] is True,dict(states[-1].diagnostics['parked_localization'])
    assert states[-1].diagnostics['parked_recheck']['status']=='ok'


def test_the_studio_is_told_why_a_start_was_refused_and_what_to_do():
    _,states=parked_run(FAR)
    told=[text for text in states[-1].active_alerts if text.startswith('[LOCALIZATION]')]
    assert len(told)==1 and states[-1].diagnostics['parked_localization']['reason'] in told[0]
    assert 'start mark' in told[0] and 'select Live again' in told[0] and 'new map' in told[0]
    assert 'tries up to 4 more times' in told[0]  # 6 frames: one attempt; moving the cart now would spoil the next


def test_an_accepted_start_in_a_symmetric_room_warns_that_another_place_fits():
    size,boxes=trials.make_room(2,symmetric=True);station=trials.station_pose(np.random.default_rng([2,0,13]),size,boxes)
    _,states=parked_run(np.eye(4),room=(size,boxes,trials.commission(2,size,boxes),station))
    report=states[-1].diagnostics['parked_localization']
    assert report['accepted'],dict(report)
    assert report['cross_check']['far_tie_m']>1.
    told=[text for text in states[-1].active_alerts if text.startswith('[LOCALIZATION]')]
    assert len(told)==1 and 'accepted' in told[0] and 'fits as well' in told[0] and 'start mark' in told[0]


def test_an_accepted_start_that_could_not_be_compared_says_so(monkeypatch):
    from core.pipeline import LabPipeline
    monkeypatch.setattr(LabPipeline,'_parked_search',lambda *a:(None,{'accepted':False,'reason':'the rig was not at rest: gravity is unknown','elapsed_s':0.},[]))
    _,states=parked_run(np.eye(4))
    assert states[-1].diagnostics['parked_localization']['accepted'] is True
    told=[text for text in states[-1].active_alerts if text.startswith('[LOCALIZATION]')]
    assert len(told)==1 and 'not compared' in told[0] and 'not at rest' in told[0]


def test_a_hidden_view_asks_to_step_away_and_recovery_is_announced():
    from core.pipeline import LabPipeline
    check=ParkedRecheck(1.);log=[]
    pipeline=SimpleNamespace(_recheck=check,_recheck_told='ok',PARKED_NEXT=LabPipeline.PARKED_NEXT,_tell_operator=log.append)
    def seen(*verdicts):
        for verdict in verdicts:check._apply({'verdict':verdict});LabPipeline._tell_recheck(pipeline)
    try:
        seen('unconfirmed','unconfirmed');assert log==[]
        seen('unconfirmed','unconfirmed');assert len(log)==1 and 'Step away' in log[0] and 'by itself' in log[0]
        seen('ok','ok');assert len(log)==2 and 'confirmed again' in log[1]
        seen(*['unconfirmed']*3);assert len(log)==3 and log[2]!=log[0]  # the studio shows each distinct text once
        seen(*['moved']*4);assert len(log)==4 and 'has moved' in log[3] and LabPipeline.PARKED_NEXT in log[3]
    finally:check.close()
