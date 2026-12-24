"""tools/change_report.py: two saved scans in, aligned, report and page out. SYNTHETIC rooms in the saved formats."""
import json,re,sys
from pathlib import Path
import numpy as np
import pytest
from scipy.spatial.transform import Rotation

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import change_trials as trials
import relocalization_trials as rooms
from change_report import align,load_scan,main,map_revision,page
from core.contracts import IMUSample,MultiModalSensorFrame
from core.se3_math import inverse
from ingestion.recorder_replayer import FrameRecorder

HEIGHT=.2;SPOTS=((1.2,1.),(6.5,1.2),(4.,4.),(1.4,4.6))
MOVED=(rooms.box(3.,2.4,0,.5,.45,.8),rooms.box(5.4,3.,0,.5,.45,.8))  # the same box before and after


def room():
    """Furniture by hand: no two sides alike, and clear floor at SPOTS and MOVED."""
    b=rooms.box
    return np.array([8.,5.6,2.9]),np.array([b(.35,2.8,0,.7,1.6,1.9),b(2.6,.3,0,1.4,.6,.75),b(7.6,3.6,0,.8,1.,2.1),b(4.6,5.3,0,1.9,.6,1.1),
        b(5.,.25,0,.6,.5,1.6),b(2.5,3.9,0,.9,.6,.6),b(6.2,5.1,0,.4,.4,1.5),b(3.1,.15,0,.3,.3,2.9),b(3.9,2.8,2.65,.2,5.6,.25)])


def stand(x,y,yaw):T=np.eye(4);T[:3,:3]=Rotation.from_euler('z',yaw,degrees=True).as_matrix();T[:3,3]=x,y,HEIGHT;return T


def frame(k,rng,T,size,boxes,sweeps=4,imu=(),**fields):
    p=np.concatenate([rooms.sweep(rng,T[:3,3],T[:3,:3],size,boxes) for _ in range(sweeps)])
    return MultiModalSensorFrame(k,float(k),np.c_[p,np.zeros((len(p),4))].astype(np.float32),tuple(imu),sweep_duration=.1,diagnostics={'synthetic':True},**fields)


def save_twin(path,size,boxes,seed,yaw=0.,spots=SPOTS,frames=True,bend=None):
    """What StaticTwinBuilder.save leaves: the first pose is the origin, the floor transform lifts it. Returns floor_T_room.
    bend: (count, metres, degrees), the last places of the path are written down wrong by that much."""
    rng=np.random.default_rng(seed);stands=[stand(x,y,yaw+40*k) for k,(x,y) in enumerate(spots)];poses=[inverse(stands[0])@T for T in stands]
    if bend:poses=[inverse(stands[0])@M@T for M,T in zip(trials.bent_path(rng,[T[:3,3] for T in stands],bend),stands)]
    floor=np.eye(4);floor[2,3]=HEIGHT;path.mkdir(parents=True)
    np.savez_compressed(path/'measured_map.npz',points=np.zeros((1,3)),floor_transform=floor,poses=np.array(poses),voxel_size=.1)
    if frames:
        with FrameRecorder(path/'prepared_frames',metadata={}) as out:
            for k,T in enumerate(stands):
                f=frame(k,rng,T,size,boxes);out.write(type(f)(**{**vars(f),'lidar_origins':np.zeros((len(f.lidar_points),3))}))
    return floor@inverse(stands[0])


def save_recording(path,size,boxes,seed,T,turning=0.,frames=24):
    rng=np.random.default_rng(seed)
    with FrameRecorder(path,metadata={}) as out:
        for k in range(frames):out.write(frame(k,rng,T,size,boxes,1,[IMUSample(k+t,[0,0,turning],[0,0,9.8]) for t in (.02,.06)]))


@pytest.fixture(scope='module')
def scans(tmp_path_factory):
    root=tmp_path_factory.mktemp('scans');size,fixed=room();old,new=np.array([*fixed,MOVED[0]]),np.array([*fixed,MOVED[1]])
    first=save_twin(root/'monday',size,old,1);second=save_twin(root/'friday',size,new,2,yaw=140.)
    return root,size,old,new,first,second


def test_two_twins_in_different_frames_give_one_moved_box(scans,tmp_path):
    root,size,old,new,first,second=scans
    assert main([str(root/'monday'),str(root/'friday'),'--output',str(tmp_path)])==0
    report=json.loads((tmp_path/'change_report.json').read_text(encoding='utf-8'))
    assert report['frame']=='twin floor frame, metres, z up' and (report['before'],report['after'])==('monday','friday')
    assert report['appeared']==[] and report['disappeared']==[] and len(report['moved'])==1 and 0<=report['unseen_share']<.5
    move=report['moved'][0];where=lambda box,key:np.testing.assert_allclose(move[key][:2],(first@np.r_[(box[:3]+box[3:])/2,1])[:2],atol=.2)
    where(MOVED[0],'from');where(MOVED[1],'to');assert move['distance']==pytest.approx(np.hypot(2.4,.6),abs=.2)
    a=report['alignment'];metres,degrees=rooms.pose_error(np.array(a['after_to_before']),first@inverse(second))
    assert a['accepted'] and metres<.05 and degrees<.5 and a['match_share']>.8 and a['viewpoints_checked']>=3 and a['worst_shift_m']<.1
    assert 'SYNTHETIC' in report['evidence']
    html=(tmp_path/'change_report.html').read_text(encoding='utf-8')
    assert '<svg' in html and '@page' in html and 'monday' in html and '2.4' in html and 'could not see' in html
    assert not re.search(r'https?:|//[a-z]|\bsrc=|<link|<script|@import|url\((?!#)',html)


def test_a_scan_of_another_room_is_refused_and_lists_no_changes(scans,tmp_path):
    root,*_=scans;size,boxes=rooms.make_room(5);save_twin(tmp_path/'elsewhere',size,np.array(boxes),4,spots=((1.,1.),(1.4,1.2)))
    (tmp_path/'out').mkdir();(tmp_path/'out/change_report.json').write_text('{"appeared":[1]}')  # an earlier report must not survive as the current one
    assert main([str(root/'monday'),str(tmp_path/'elsewhere'),'--output',str(tmp_path/'out')])==2
    report=json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'))
    assert report['refused'] and not report['alignment']['accepted'] and not {'appeared','disappeared','moved','unseen_share'}&set(report)
    assert 'No report' in (tmp_path/'out/change_report.html').read_text(encoding='utf-8')


@pytest.mark.parametrize('bent',('monday','friday'))
@pytest.mark.parametrize('bend',((2,.3,3.),(2,.6,5.),(1,1.,8.)))
def test_a_bent_scan_is_refused_whichever_of_the_two_it_is(scans,tmp_path,bent,bend):
    """The room did not change, but part of one path is laid down off, as in a moving scan that drifted."""
    root,size,old,*_=scans;wrong=tmp_path/'bent';save_twin(wrong,size,old,3,yaw=50.,bend=bend)
    pair=(wrong,root/'monday') if bent=='monday' else (root/'monday',wrong)
    assert main([*map(str,pair),'--output',str(tmp_path/'out')])==2
    report=json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'))
    assert 'bent' in report['refused'] and ('earlier' if bent=='monday' else 'later') in report['refused'] and 'appeared' not in report


def test_a_path_that_comes_back_to_its_start_in_the_wrong_place_is_refused(scans,tmp_path):
    """Its last frames stand beside the first ones, so places chosen only by distance would leave them out."""
    root,size,old,*_=scans;loop=(*SPOTS[:3],(3.,4.4),(1.4,1.2),(1.25,1.05));save_twin(tmp_path/'loop',size,old,3,spots=loop,bend=(2,.35,2.))
    result=align(load_scan(root/'monday'),load_scan(tmp_path/'loop'));assert not result['accepted'] and 'bent' in result['reason']


def test_a_bent_part_that_shares_no_view_with_the_rest_is_refused():
    """The later scan goes on through a door. What it saw behind the door can be laid on nothing, and it is laid down 0.3 m off."""
    row=trials.run_trial(434,changed=False,full=True,larger=True,bend=(4,.3,3.))
    assert 'cannot be told apart' in row['refused'] and row['false']==0


def test_a_look_alike_place_in_a_new_part_does_not_refuse_the_scan():
    """A place behind the door is found where the first room only looks alike. The later scan as a whole tells which is right."""
    row=trials.run_trial(434,changed=False,full=True,larger=.5)
    assert row.get('refused') is None and row['align_error_m']<.05 and row['false']==0 and row['places_not_checked']>0


def test_the_two_faces_of_a_wall_are_not_a_bend():
    """Places on both sides of a wall 12 cm thick see one face each. Laid on each other they made a straight scan look bent."""
    row=trials.run_trial(442,full=True,larger=True)
    assert row.get('refused') is None and row['found']==4 and row['false']==0


def test_two_places_that_look_alike_the_same_wrong_way_do_not_decide():
    """In this room two places behind the door fit the first room 4.3 m off, and agree. 12 percent of the scan contradicts it."""
    row=trials.run_trial(466,full=True,larger=True)
    assert row['false']==0 and ('refused' in row or row['align_error_m']<.05)


def test_a_larger_later_scan_is_accepted_and_says_what_it_could_not_check(tmp_path):
    """The earlier scan stayed on one side of a wall; the later one went on through the door."""
    size,fixed=room();boxes,wall=trials.partition(size,fixed);near,far=((1.2,1.),(3.4,2.2),(1.4,4.6)),((6.5,1.6),(5.4,4.),(7.2,2.6))
    save_twin(tmp_path/'half',size,boxes,1,spots=near);save_twin(tmp_path/'whole',size,boxes,2,yaw=70.,spots=near[::-1]+far)
    assert main([str(tmp_path/'half'),str(tmp_path/'whole'),'--output',str(tmp_path/'out')])==0
    report=json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'));a=report['alignment']
    assert report['appeared']==report['disappeared']==report['moved']==[] and report['later_unseen_share']>.2
    assert a['places_not_checked']>=2 and a['places_checked']>=3 and any('could not be checked' in line for line in report['limits'])
    assert 'could not be checked' in (tmp_path/'out/change_report.html').read_text(encoding='utf-8')


@pytest.mark.parametrize('opposite',(False,True))
def test_a_room_that_looks_alike_turned_around_is_refused(tmp_path,opposite):
    """From opposite ends the wrong pose even matches better, because the earlier scan covered that side."""
    size,boxes=rooms.make_room(2,symmetric=True);spots=[rooms.free_station(np.random.default_rng(k),size,boxes)[:2] for k in range(3)]
    save_twin(tmp_path/'a',size,boxes,1,spots=spots);save_twin(tmp_path/'b',size,boxes,2,yaw=70.,spots=[size[:2]-s if opposite else s for s in spots[1:]])
    result=align(load_scan(tmp_path/'a'),load_scan(tmp_path/'b'))
    assert not result['accepted'] and 'ambiguous' in result['reason'] and result['after_to_before'] is None


def test_a_parked_recording_is_a_later_scan_and_says_it_is_one_viewpoint(scans,tmp_path):
    root,size,old,new,first,_=scans;T=stand(4.,4.,25.);save_recording(tmp_path/'parked',size,new,6,T)
    assert main([str(root/'monday'),str(tmp_path/'parked'),'--output',str(tmp_path/'out')])==0
    report=json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'))
    assert report['scans']['after']['viewpoints']==1 and any('one place' in line for line in report['limits'])
    assert len(report['moved'])+len(report['appeared'])==1


def test_a_recording_can_be_split_against_itself_and_shows_nothing(tmp_path):
    size,fixed=room();save_recording(tmp_path/'parked',size,fixed,6,stand(4.,4.,25.))
    call=[str(tmp_path/'parked')]*2+['--before-part','0','0.5','--after-part','0.5','1','--output',str(tmp_path/'out')]
    with pytest.raises(SystemExit,match='lidar-height'):main(call)
    assert main(call+['--lidar-height','.2'])==0
    report=json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'))
    assert report['appeared']==report['disappeared']==report['moved']==[] and '0-50 %' in report['before']
    assert 'No change was found' in (tmp_path/'out/change_report.html').read_text(encoding='utf-8')


def test_scans_that_cannot_be_used_say_why(tmp_path):
    size,fixed=room();save_recording(tmp_path/'pushed',size,fixed,6,stand(4.,4.,25.),turning=.4,frames=4)
    with pytest.raises(ValueError,match='moved'):load_scan(tmp_path/'pushed',lidar_height=.2)
    save_twin(tmp_path/'bare',size,fixed,1,frames=False)
    with pytest.raises(ValueError,match='prepared_frames'):load_scan(tmp_path/'bare')
    with pytest.raises(ValueError,match='neither'):load_scan(tmp_path)


@pytest.mark.parametrize('scan',('monday','friday'))
@pytest.mark.parametrize('inside',('','out'))
def test_the_report_is_never_written_into_a_scan(scans,scan,inside,capsys):
    root,*_=scans;files=sorted((root/scan).rglob('*'))
    with pytest.raises(SystemExit):main([str(root/'monday'),str(root/'friday'),'--output',str(root/scan/inside)])
    assert sorted((root/scan).rglob('*'))==files and 'only read' in capsys.readouterr().err


def cut(path,share=.5):raw=path.read_bytes();path.write_bytes(raw[:int(share*len(raw))])


@pytest.mark.parametrize('damage',('map cut','map not a map','map without poses','frames cut','frames missing','manifest cut','manifest of something else'))
def test_a_damaged_scan_gives_one_clear_message(scans,tmp_path,damage):
    root,size,old,*_=scans;twin=tmp_path/'hurt';save_twin(twin,size,old,1,spots=SPOTS[:2]);npz=twin/'measured_map.npz';frames=twin/'prepared_frames'
    if damage=='map cut':cut(npz)
    elif damage=='map not a map':npz.write_bytes(b'not a zip file')
    elif damage=='map without poses':np.savez_compressed(npz,points=np.zeros((1,3)))
    elif damage=='manifest cut':cut(frames/'manifest.json')
    elif damage=='manifest of something else':(frames/'manifest.json').write_text('[]')
    else:
        chunk=next(frames.glob('chunk_*.npz'));cut(chunk) if damage=='frames cut' else chunk.unlink()
    for pair in ((twin,root/'monday'),(root/'monday',twin)):
        with pytest.raises(SystemExit) as stop:main([*map(str,pair),'--output',str(tmp_path/'out')])
        assert str(stop.value).startswith('change report: hurt: ') and 'damaged' in str(stop.value) and '\n' not in str(stop.value)
    assert not (tmp_path/'out').exists()


def test_the_report_names_the_map_it_belongs_to(scans,tmp_path):
    """The studio compares it with the revision of the open map, which the backend takes from the same file."""
    from command_center.assets import file_revision
    root,size,old,*_=scans;twin=tmp_path/'twin';save_twin(twin,size,old,1,spots=SPOTS[:2]);save_recording(tmp_path/'parked',size,old,6,stand(4.,4.,25.))
    assert map_revision(twin)==file_revision(twin/'measured_map.npz') and map_revision(tmp_path/'parked') is None
    (twin/'bundle_manifest.json').write_text('{}');main([str(twin),str(tmp_path/'parked'),'--output',str(tmp_path/'out')])
    assert json.loads((tmp_path/'out/change_report.json').read_text(encoding='utf-8'))['map_revision']==file_revision(twin/'bundle_manifest.json')


def test_the_page_warns_about_scans_from_opposite_ends():
    """Unchanged SYNTHETIC rooms scanned from the one end and then from the other listed false changes in 6 of 10."""
    from tools.change_report import _limits
    scan={'name':'a','viewpoints':8,'kind':'twin'};assert any('opposite ends' in line for line in _limits(scan,scan,{'tilt_deg':0.}))


def test_scan_names_are_escaped_on_the_page():
    html=page({'before':'<img src=x>','after':'b','refused':'poor <fit>','alignment':{'accepted':False},'evidence':'e','limits':[]})
    assert '<img' not in html and '&lt;img' in html and 'poor &lt;fit&gt;' in html


@pytest.mark.parametrize('mark',['measured_map.npz','manifest.json'])
def test_the_report_is_never_written_into_any_other_scan(scans,tmp_path,mark,capsys):
    other=tmp_path/'other scan';other.mkdir();(other/mark).write_bytes(b'x')
    with pytest.raises(SystemExit) as stop:main([str(scans[4]),str(scans[5]),'--output',str(other/'report')])
    assert stop.value.code==2 and 'scan folder' in capsys.readouterr().err and not (other/'report').exists()


def test_a_locked_recording_is_not_called_damaged(tmp_path):
    from slam_and_twin.change_report import readable
    from ingestion.recorder_replayer import ReplaySource
    size,fixed=room();save_recording(tmp_path/'rec',size,np.array(fixed),3,stand(1.,1.,0.),frames=2);(tmp_path/'rec/.recording.lock').write_text('')
    with pytest.raises(ValueError) as error:
        with readable('rec'):ReplaySource(tmp_path/'rec')
    text=str(error.value);assert text.startswith('rec: Recording is still active') and 'damaged' not in text and text.endswith('then replay')
