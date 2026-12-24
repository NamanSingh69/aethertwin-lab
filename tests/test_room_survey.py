"""Room survey from a twin: size, height, floor and free floor, or "not known". SYNTHETIC rooms of known size."""
import json,re,sys
from pathlib import Path
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import room_survey_trials as trials
import room_survey as cli
from slam_and_twin.room_survey import survey_room,render_page

SIZE=np.array([6.,4.5,2.8]);TABLE=(2.5,2.,0,3.5,2.8,.8);CUPBOARD=(0,1.,0,.6,2.6,2.)
DECLARED={'method':'declared_lidar_height','declared_lidar_height_m':trials.HEIGHT}


def surveyed(boxes=(TABLE,CUPBOARD),stations=4,size=SIZE,seed=1,rays=True,**scan):
    points,sensors,measured,_=trials.scan(seed,size,boxes,stations,sweeps=8,**scan)
    return survey_room(points,sensors,measured if rays else None,floor=DECLARED)


def value(report,key):return report['results'][key]['value']


def test_a_turned_furnished_room_is_measured_within_a_few_centimetres():
    report,_=surveyed(yaw=33)
    assert value(report,'length_m')==pytest.approx(6.,abs=.06) and value(report,'width_m')==pytest.approx(4.5,abs=.06)
    assert value(report,'ceiling_height_m')==pytest.approx(2.8,abs=.05)
    assert value(report,'floor_area_m2')==pytest.approx(27.,abs=.6)
    for key in ('length_m','width_m','ceiling_height_m','floor_area_m2'):assert 0<report['results'][key]['uncertainty']<1.5
    assert len(report['walls'])==4 and all(0<w['seen_length_fraction']<=1 for w in report['walls'])


def test_a_leaning_twin_is_levelled_by_its_ceiling():
    report,_=surveyed(tilt_deg=2.5)
    assert value(report,'ceiling_height_m')==pytest.approx(2.8,abs=.06)
    assert value(report,'length_m')==pytest.approx(6.,abs=.08) and value(report,'width_m')==pytest.approx(4.5,abs=.08)


def test_stray_returns_beyond_the_walls_do_not_move_them():
    report,_=surveyed(stray=.02)
    assert value(report,'length_m')==pytest.approx(6.,abs=.08) and value(report,'width_m')==pytest.approx(4.5,abs=.08)


@pytest.mark.parametrize('seed',[3,4])
def test_an_l_shaped_room_gets_no_floor_area(seed):
    notch=(4.,2.6,0,6.,4.5,2.8)
    report,_=surveyed(boxes=(TABLE,notch),seed=seed)
    for key in ('floor_area_m2','free_floor_area_m2'):
        assert value(report,key) is None and report['results'][key]['reason']
    assert report['outline']['status']!='rectangular'
    for key,truth in (('length_m',6.),('width_m',4.5)):  # the outermost extent, or nothing: never another figure
        assert value(report,key) is None or value(report,key)==pytest.approx(truth,abs=.1)


def cut_corners(size,side,step=.04):
    """Four corners cut off at 45 degrees, each as a stair of full-height blocks a few centimetres deep."""
    out=[]
    for x in np.arange(0,side,step):
        w=x+step;d=side-x-step/2
        for cx,cy in ((0,0),(0,1),(1,0),(1,1)):
            x0,x1=(x,w) if not cx else (size[0]-w,size[0]-x);y0,y1=(0,d) if not cy else (size[1]-d,size[1]);out.append((x0,y0,0,x1,y1,size[2]))
    return out


@pytest.mark.parametrize('stations',[1,4])
def test_cut_off_corners_give_no_floor_area(stations):
    report,plan=surveyed(boxes=(TABLE,*cut_corners(SIZE,.8)),stations=stations)
    assert value(report,'floor_area_m2') is None and 'corner' in report['results']['floor_area_m2']['reason']
    assert 'corner' in render_page(report,plan)


@pytest.mark.parametrize('rays',[True,False])
@pytest.mark.parametrize('bend',[(2,.3,2.),(2,.5,3.),(1,.2,1.5)])
def test_a_bent_map_with_doubled_walls_gets_no_size(bend,rays):
    """Two of four stations are laid down off, as in a map from a path that drifted: the outer copy of a wall is not the wall."""
    report,plan=surveyed(bend=bend,rays=rays)
    for key,truth in (('length_m',6.),('width_m',4.5),('floor_area_m2',27.)):
        assert value(report,key) is None,(key,value(report,key))
    assert 'bent' in report['outline']['reason'] and 'bent' in render_page(report,plan)


def test_the_page_says_that_a_bent_map_can_mislead():
    report,plan=surveyed(stations=1);assert value(report,'length_m') and 'bent' in render_page(report,plan)


def test_cupboards_up_to_the_ceiling_are_not_taken_for_a_doubled_wall():
    """A row of them 0.6 m deep stands along half of a wall: no ray ever went through its front."""
    report,_=surveyed(boxes=(TABLE,(0,.3,0,.6,2.6,2.8)))
    assert value(report,'length_m')==pytest.approx(6.,abs=.06) and 'bent' not in report['outline']['reason']


def test_free_floor_is_only_what_a_ray_crossed():
    report,plan=surveyed(stations=1)
    free=report['results']['free_floor_area_m2'];area=value(report,'floor_area_m2')
    truly_free=27.-.8-.96  # table and cupboard footprints
    assert free['value'] is not None and free['value']<=truly_free+.3
    assert free['not_seen_m2']>0 and free['value']+free['occupied_m2']+free['not_seen_m2']==pytest.approx(area,abs=.3)
    assert free['at_most_m2']==pytest.approx(free['value']+free['not_seen_m2'],abs=.01) and free['at_most_m2']>=truly_free-.5
    assert not (plan['free']&plan['not_seen']).any()


def test_behind_a_low_barrier_nothing_is_called_free():
    barrier=(3.,0,0,3.1,4.5,.6)  # the LiDAR at 9 cm sees over it, never the floor behind it
    size,sensors_side=SIZE,None
    points,sensors,rays,turn=trials.scan(1,size,(barrier,),1,sweeps=8,tilt_deg=0,stray=0)
    report,plan=survey_room(points,sensors,rays,floor=DECLARED)
    room=lambda xy:(np.c_[xy,np.zeros(len(xy))]-turn[:3,3])@turn[:3,:3]
    side=room(sensors[:,:2])[0,0]<3.05;free=room(plan['cell_centres'][plan['free']])
    assert len(free) and not ((free[:,0]>3.2) if side else (free[:,0]<2.9)).any()


def test_without_the_ray_origins_free_floor_is_not_known():
    report,_=surveyed(rays=False)
    assert value(report,'free_floor_area_m2') is None and report['results']['free_floor_area_m2']['reason']


def test_an_empty_list_of_rays_is_the_same_as_none():
    points,sensors,_,_=trials.scan(1,SIZE,(TABLE,),2,sweeps=8)
    report,_=survey_room(points,sensors,[],floor=DECLARED)
    assert value(report,'free_floor_area_m2') is None and value(report,'ceiling_height_m')


def test_without_a_ceiling_the_height_is_not_known():
    points,sensors,rays,_=trials.scan(1,SIZE,(TABLE,),2,sweeps=8,tilt_deg=0,stray=0)
    keep=points[:,2]<2.4
    report,_=survey_room(points[keep],sensors,[(o,h[h[:,2]<2.4]) for o,h in rays],floor=DECLARED)
    assert value(report,'ceiling_height_m') is None and report['results']['ceiling_height_m']['reason']


def test_thin_evidence_gives_not_known_instead_of_a_guess():
    rng=np.random.default_rng(0)
    report,plan=survey_room(rng.uniform((-3,-3,0),(3,3,2.5),(200,3)),np.array([[0,0,.09]]),None,floor=DECLARED)
    assert all(entry['value'] is None and entry['reason'] for entry in report['results'].values())
    assert 'not known' in render_page(report,plan)


def test_a_wall_hidden_from_view_is_not_replaced_by_the_furniture_in_front_of_it():
    screen=(4.8,0,0,4.9,4.5,2.6)  # a screen across the room, the LiDAR on one side of it
    report,_=surveyed(boxes=(screen,),stations=1,seed=2)
    length=value(report,'length_m')
    assert length is None or length==pytest.approx(6.,abs=.1)


def test_tall_furniture_that_stops_short_of_the_ceiling_does_not_hide_the_room_size():
    report,_=surveyed(boxes=((0,1.6,0,.7,2.7,1.9),),stations=1,seed=1)  # across the room from the LiDAR: a small shadow
    assert value(report,'length_m')==pytest.approx(6.,abs=.06) and value(report,'floor_area_m2')==pytest.approx(27.,abs=.6)


def test_refused_walls_give_no_lengths_either():
    report,plan=surveyed(boxes=((4.8,0,0,4.9,4.5,2.6),),stations=1,seed=2)
    assert value(report,'length_m') is None and all(w['length_m'] is None for w in report['walls'])
    assert 'not given' in render_page(report,plan)


def test_one_parked_cart_counts_as_one_recording_position():
    points,sensors,rays,_=trials.scan(1,SIZE,(TABLE,),1,sweeps=8)
    wobble=sensors[0]+np.array([[0,0,0],[.09,0,0],[0,.07,.08],[-.015,-.011,0]])
    assert survey_room(points,wobble,rays,floor=DECLARED)[0]['viewpoints']==1


def saved_twin(tmp_path,stations=1):
    points,sensors,_,_=trials.scan(1,SIZE,(TABLE,),stations,sweeps=8,tilt_deg=0)
    twin=tmp_path/'twin';twin.mkdir();poses=np.tile(np.eye(4),(len(sensors),1,1));poses[:,:3,3]=sensors
    np.savez_compressed(twin/'measured_map.npz',points=points,floor_transform=np.eye(4),poses=poses,voxel_size=.08)
    (twin/'reconstruction.json').write_text(json.dumps({'floor_fit':DECLARED,'preview_complete':True}),encoding='utf-8')
    return twin


def test_the_command_line_writes_one_page_that_asks_for_nothing_outside(tmp_path,capsys):
    twin=saved_twin(tmp_path);before={p.name:p.read_bytes() for p in twin.iterdir()}
    cli.main([str(twin),'--out',str(tmp_path/'out')])
    report=json.loads((tmp_path/'out/survey.json').read_text(encoding='utf-8'));page=(tmp_path/'out/survey.html').read_text(encoding='utf-8')
    assert report['results']['length_m']['value']==pytest.approx(6.,abs=.08)
    assert not re.search(r'https?:|<script|<link|src=|url\(|@import',page) and '<svg' in page and '1 m' in page
    assert 'free' in page and 'not seen' in page and 'declared LiDAR height' in page
    assert {p.name:p.read_bytes() for p in twin.iterdir()}==before
    assert 'length' in capsys.readouterr().out


@pytest.mark.parametrize('damage',('map cut','map without poses','report cut','report missing','frames cut'))
def test_a_damaged_twin_gives_one_clear_message(tmp_path,damage):
    twin=saved_twin(tmp_path);npz=twin/'measured_map.npz';text=twin/'reconstruction.json'
    if damage=='map cut':npz.write_bytes(npz.read_bytes()[:3000])
    elif damage=='map without poses':np.savez_compressed(npz,points=np.zeros((1,3)))
    elif damage=='report cut':text.write_text(text.read_text()[:20])
    elif damage=='report missing':text.unlink()
    else:(twin/'prepared_frames').mkdir();(twin/'prepared_frames/manifest.json').write_text('{"version":')
    with pytest.raises(SystemExit) as stop:cli.main([str(twin),'--out',str(tmp_path/'out')])
    assert str(stop.value).startswith('room survey: twin: ') and 'damaged' in str(stop.value) and '\n' not in str(stop.value)
    assert not (tmp_path/'out').exists()


def test_the_command_line_never_writes_into_the_twin(tmp_path):
    twin=saved_twin(tmp_path)
    with pytest.raises(SystemExit):cli.main([str(twin),'--out',str(twin/'survey')])
    assert not (twin/'survey').exists()


def test_stations_without_their_sweeps_give_no_free_floor(tmp_path):
    twin=saved_twin(tmp_path,stations=3)  # no prepared_frames: which station saw which point is unknown
    cli.main([str(twin),'--out',str(tmp_path/'out')])
    report=json.loads((tmp_path/'out/survey.json').read_text(encoding='utf-8'))
    assert report['results']['free_floor_area_m2']['value'] is None


def test_free_floor_comes_from_each_stations_own_sweeps(tmp_path):
    from core.contracts import MultiModalSensorFrame
    from ingestion.recorder_replayer import FrameRecorder
    points,sensors,rays,_=trials.scan(1,SIZE,(TABLE,),2,sweeps=8,tilt_deg=0)
    twin=tmp_path/'twin';twin.mkdir();poses=np.tile(np.eye(4),(2,1,1));poses[:,:3,3]=sensors;floor=np.eye(4);floor[2,3]=.5
    poses[:,2,3]-=.5  # the twin's poses are in its build frame; floor_transform brings them to the floor
    np.savez_compressed(twin/'measured_map.npz',points=points,floor_transform=floor,poses=poses,voxel_size=.08)
    (twin/'reconstruction.json').write_text(json.dumps({'floor_fit':DECLARED}),encoding='utf-8')
    recorder=FrameRecorder(twin/'prepared_frames')
    for i,(origin,hits) in enumerate(rays):
        local=(hits-origin).astype(float)
        recorder.write(MultiModalSensorFrame(i,i*.1,np.c_[local,np.zeros((len(local),4))],lidar_origins=np.zeros((len(local),3))))
    recorder.close();cli.main([str(twin),'--out',str(tmp_path/'out')])
    free=json.loads((tmp_path/'out/survey.json').read_text(encoding='utf-8'))['results']['free_floor_area_m2']
    truly_free=27.-.8
    assert 10<free['value']<=truly_free+.3 and free['at_most_m2']>=truly_free-.5


def test_the_command_line_never_writes_into_another_scan(tmp_path):
    twin=saved_twin(tmp_path);other=tmp_path/'other';other.mkdir();(other/'measured_map.npz').write_bytes(b'x')
    with pytest.raises(SystemExit):cli.main([str(twin),'--out',str(other)])
    assert [p.name for p in other.iterdir()]==['measured_map.npz']


def test_the_trials_can_state_their_pose_noise():
    calm,rough=(trials.scan(520,*trials.make_survey_room(520)[:2],stations=2,sweeps=1,noise=n)[1] for n in ((0.,0.),(.05,0.)))
    assert np.linalg.norm(calm-rough,axis=1).max()>.02
