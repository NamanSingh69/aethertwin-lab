"""What changed between two scans of one room, in one frame. SYNTHETIC rooms with written-down changes."""
import sys
from pathlib import Path
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import change_trials as trials
from slam_and_twin.change_report import _crossings,change_report,scan_bend


def views(boxes,stations,seed=0,size=np.array([6.,5.,2.8])):
    return trials.scan_room(np.random.default_rng(seed),size,np.array(boxes,float).reshape(-1,6),stations)

STATIONS=[np.array(p) for p in ((1.,1.,.5),(5.,1.,.5),(3.,4.2,.5))]
TABLE=(2.5,2.2,0,3.3,2.8,.8);CRATE=(4.2,2.6,0,4.7,3.1,.6)


def test_an_unchanged_room_has_no_changes():
    report=change_report(views([TABLE],STATIONS,1),views([TABLE],STATIONS,2))
    assert report['appeared']==[] and report['disappeared']==[] and report['moved']==[]


def test_a_new_and_a_missing_object_are_found_where_they_are():
    new=change_report(views([TABLE],STATIONS,1),views([TABLE,CRATE],STATIONS,2))
    assert len(new['appeared'])==1 and new['disappeared']==[]
    np.testing.assert_allclose(new['appeared'][0]['centre'][:2],[4.45,2.85],atol=.15)
    gone=change_report(views([TABLE,CRATE],STATIONS,1),views([TABLE],STATIONS,2))
    assert len(gone['disappeared'])==1 and gone['appeared']==[]


def test_an_object_carried_elsewhere_is_one_move():
    there=np.array(CRATE)+[-3.4,.9,0,-3.4,.9,0]
    report=change_report(views([TABLE,CRATE],STATIONS,1),views([TABLE,there],STATIONS,2))
    assert len(report['moved'])==1 and report['appeared']==[] and report['disappeared']==[]
    assert report['moved'][0]['distance']==pytest.approx(np.hypot(3.4,.9),abs=.2)


def test_what_the_second_scan_could_not_see_is_unseen_and_not_gone():
    one=[np.array([1.,2.85,.3])];screen=(3.,1.5,0,3.1,4.5,2.7)  # a wall-like screen now hides the crate
    report=change_report(views([CRATE],one,1),views([screen],one,2))
    assert report['disappeared']==[] and report['unseen_share']>.2


@pytest.mark.parametrize('push',(.5,.8))
def test_what_the_first_scan_could_not_see_is_reported_and_not_dropped(push):
    """Pushed straight away from the only viewpoint, an object stands in its own old shadow: gone, but nothing "appeared"."""
    one=[np.array([1.,2.85,.3])];box=np.array([3.,2.6,0,3.5,3.1,.8]);pushed=box+[push,0,0,push,0,0]
    report=change_report(views([box],one,1),views([pushed],one,2))
    assert len(report['disappeared'])==1 and report['appeared']==report['moved']==[] and 0<report['later_unseen_share']<.1
    assert any(abs(g['centre'][0]-g['size'][0]/2-pushed[0])<.15 and abs(g['centre'][1]-2.85)<.2 for g in report['later_unseen'])
    same=change_report(views([box],one,1),views([box],one,2));assert same['later_unseen_share']<.005 and same['later_unseen']==[]


def test_scans_without_points_are_refused():
    with pytest.raises(ValueError):change_report([],views([TABLE],STATIONS))


def test_following_the_rays_for_every_cell_gives_the_counts_of_the_chosen_cells():
    scan=views([TABLE],STATIONS,3);origin=np.array([-.3,-.3,-.3]);shape=(66,56,34);rng=np.random.default_rng(0)
    cells=np.unique(rng.integers(0,shape,(3000,3)),axis=0);everywhere=_crossings(scan,None,origin,shape).reshape(shape)
    chosen=_crossings(scan,cells,origin,shape);assert chosen.sum()>1000;np.testing.assert_array_equal(everywhere[tuple(cells.T)],chosen)


def test_places_of_one_scan_that_disagree_are_a_bent_scan():
    places=[(p,s) for p,s in views([TABLE,CRATE],STATIONS,1)];straight=scan_bend(places)
    assert not straight['bent'] and straight['worst_m']<.03 and straight['pairs']==3 and straight['parts']==1
    shifted=[*places[:2],(places[2][0]+[.25,0,0],places[2][1]+[.25,0,0])];bent=scan_bend(shifted)
    assert bent['bent'] and bent['worst_m']==pytest.approx(.25,abs=.04)
    assert scan_bend(places[:1])=={'bent':False,'worst_m':0.,'worst_deg':0.,'pairs':0,'places':1,'parts':1,'part_of':[0]}


def test_places_that_see_nothing_in_common_are_not_called_straight_or_bent():
    here,there=views([TABLE],STATIONS[:1],1)[0],views([CRATE],STATIONS[1:2],2)[0]
    result=scan_bend([here,(there[0]+[40.,0,0],there[1]+[40.,0,0])]);assert not result['bent'] and result['pairs']==0 and result['parts']==2


def test_somebody_walking_during_a_scan_is_not_a_change():
    people=[(1.9,2.6,0,2.3,3.,1.7),(3.6,1.2,0,4.,1.6,1.7),(4.4,3.4,0,4.8,3.8,1.7)];walked=[look for k,(p,s) in enumerate(zip(people,STATIONS)) for look in views([TABLE,p],[s],k)]
    still=views([TABLE],STATIONS,9)
    for before,after in ((walked,still),(still,walked)):
        report=change_report(before,after);assert report['appeared']==[] and report['disappeared']==[] and report['moved']==[]
    report=change_report(walked,views([TABLE,CRATE],STATIONS,5))  # and it hides no real change
    assert len(report['appeared'])==1 and report['disappeared']==[]


def test_one_look_may_hold_returns_measured_from_a_moving_sensor():
    before,after=views([TABLE],STATIONS,1),views([TABLE,CRATE],STATIONS,2)
    def merged(scan):return [(np.concatenate([p for p,_ in scan]),np.concatenate([np.broadcast_to(s,p.shape) for p,s in scan]))]
    a,b=change_report(before,after),change_report(merged(before),merged(after))
    assert [g['centre'] for g in a['appeared']]==[g['centre'] for g in b['appeared']] and b['disappeared']==[]


def test_rays_that_run_along_a_face_have_not_seen_through_it():
    cupboard=(3.,.2,0,4.6,.93,1.2)  # the first scan stands almost in the plane of its front, the second before it
    before=views([cupboard],[np.array([1.,.95,.5])],1);after=views([cupboard],[np.array([3.8,3.5,.5])],2)
    report=change_report(before,after);assert report['appeared']==[] and report['disappeared']==[]


def test_a_box_drawn_into_real_looks_stops_exactly_the_rays_that_meet_it():
    looks=views([],STATIONS[:1],1);b=np.array(CRATE,float);new,view,returns=trials.draw_box(np.random.default_rng(0),looks,b)
    moved=np.linalg.norm(new[0][0]-looks[0][0],axis=1)>1e-9;on=new[0][0][moved]
    assert view==1. and moved.sum()==returns>5 and ((on>b[:3]-.03)&(on<b[3:]+.03)).all()
