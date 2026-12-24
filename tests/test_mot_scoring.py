"""tools/mot_scoring.py on hand-made tracks whose answers are known by counting."""
import pytest

from tools import mot_scoring as mot


def frames(n,truth,tracks,hz=10.):return [(i/hz,truth(i),tracks(i)) for i in range(n)]


def two(i):return [(1,0.,0.),(2,0.,3.)]


def test_perfect_tracks_with_a_known_offset():
    m=mot.score(frames(10,two,lambda i:[(7,.1,0.),(9,0.,3.2)]))
    assert (m['gt'],m['tp'],m['fp'],m['fn'],m['id_switches'],m['fragments'],m['false_tracks'])==(20,20,0,0,0,0,0)
    assert m['recall']==m['precision']==m['mota']==m['idf1']==1.
    assert m['position_error_mean_m']==pytest.approx(.15) and m['position_error_median_m']==pytest.approx(.15)
    assert m['duration_s']==pytest.approx(1.) and m['track_ids']==2


def test_a_miss_is_a_false_negative_and_one_fragment():
    m=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[] if i in (3,4) else [(7,0.,0.)]))
    assert (m['tp'],m['fn'],m['fp'],m['id_switches'],m['fragments'])==(8,2,0,0,1)
    assert m['mota']==pytest.approx(.8) and m['recall']==pytest.approx(.8) and m['idf1']==pytest.approx(16/18)


def test_a_new_track_id_is_one_switch_and_halves_idf1():
    m=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7 if i<5 else 8,0.,0.)]))
    assert (m['id_switches'],m['fragments'],m['false_tracks'])==(1,0,0)
    assert m['mota']==pytest.approx(.9) and m['idf1']==pytest.approx(.5) and m['ids_per_walker']==pytest.approx(2.)


def test_a_new_id_after_a_gap_is_a_switch_and_a_fragment_and_so_is_one_after_leaving_the_room():
    lost=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,0.,0.)] if i<4 else [] if i<6 else [(8,0.,0.)]))
    assert (lost['id_switches'],lost['fragments'],lost['fn'])==(1,1,2)
    # Out of the room for frames 4-5 and picked up at once on return: a switch, not a fragment (nothing was missed).
    left=mot.score(frames(10,lambda i:[] if i in (4,5) else [(1,0.,0.)],lambda i:[] if i in (4,5) else [(7 if i<4 else 8,0.,0.)]))
    assert (left['gt'],left['id_switches'],left['fragments'],left['fn'])==(8,1,0,0)


def test_swapped_ids_are_two_switches():
    m=mot.score(frames(10,two,lambda i:[(7,0.,0. if i<5 else 3.),(8,0.,3. if i<5 else 0.)]))
    assert (m['tp'],m['id_switches'],m['fp'])==(20,2,0) and m['idf1']==pytest.approx(.5) and m['mota']==pytest.approx(.9)


def test_a_phantom_track_is_false_positives_and_one_false_track():
    m=mot.score(frames(600,lambda i:[(1,0.,0.)],lambda i:[(7,0.,0.)]+([(8,4.,4.)] if i<30 else [])))
    assert (m['fp'],m['false_tracks'],m['id_switches'])==(30,1,0) and m['duration_s']==pytest.approx(60.)
    assert m['false_tracks_per_min']==pytest.approx(1.) and m['precision']==pytest.approx(600/630)
    assert m['mota']==pytest.approx(1-30/600) and m['idf1']==pytest.approx(1200/1230)


def test_outside_the_match_distance_is_a_miss_and_a_false_positive():
    m=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,.6,0.)]))
    assert (m['tp'],m['fp'],m['fn'],m['false_tracks'])==(0,10,10,1) and m['mota']==pytest.approx(-1.) and m['idf1']==0.
    assert m['position_error_mean_m'] is None
    assert mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,.6,0.)]),match_m=1.)['tp']==10


def test_an_existing_match_is_kept_while_it_stays_within_range():
    """CLEAR MOT: a second track coming closer does not take the identity over."""
    m=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,.3,0.)]+([(8,.05,0.)] if i>=5 else [])))
    assert (m['id_switches'],m['tp'],m['fp'])==(0,10,5) and m['position_error_median_m']==pytest.approx(.3)


def test_the_assignment_maximises_the_number_of_matches_first():
    # Track 7 is closest to walker 1 but is walker 2's only candidate: both must be matched.
    m=mot.score([(0.,[(1,0.,0.),(2,.6,0.)],[(7,.2,0.),(8,-.45,0.)])])
    assert (m['tp'],m['fp'],m['fn'])==(2,0,0)


def test_recall_over_the_frames_in_which_the_walker_was_seen():
    m=mot.score(frames(10,lambda i:[(1,0.,0.,i<6)],lambda i:[(7,0.,0.)] if i<6 else []))
    assert m['recall']==pytest.approx(.6) and m['gt_visible']==6 and m['recall_visible']==1.


def test_an_empty_room_has_rates_and_no_ratios():
    m=mot.score(frames(600,lambda i:[],lambda i:[(3,1.,1.)] if i<6 else []))
    assert (m['gt'],m['fp'],m['false_tracks'])==(0,6,1) and m['false_tracks_per_min']==pytest.approx(1.)
    assert m['recall'] is None and m['mota'] is None and m['idf1']==0.
    quiet=mot.score(frames(10,lambda i:[],lambda i:[]))
    assert quiet['false_tracks_per_min']==0 and quiet['idf1'] is None and quiet['precision'] is None


def test_duration_spans_the_holes_of_dropped_sweeps():
    m=mot.score([(t,[],[]) for t in (0.,.1,.2,.3,2.3,2.4)])
    assert m['duration_s']==pytest.approx(2.5)


def test_pooling_adds_counts_and_recomputes_the_ratios():
    a=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,.1,0.)]));b=mot.score(frames(30,lambda i:[(1,0.,0.)],lambda i:[]))
    m=mot.pool([a,b])
    assert (m['gt'],m['tp'],m['fn'])==(40,10,30) and m['recall']==pytest.approx(.25) and m['idf1']==pytest.approx(20/50)
    assert m['position_error_median_m']==pytest.approx(.1) and m['duration_s']==pytest.approx(4.)


def test_a_track_id_listed_twice_in_a_frame_is_refused():
    with pytest.raises(ValueError):mot.score([(0.,[],[(1,0.,0.),(1,1.,1.)])])


def test_false_positives_are_told_apart_as_coasted_or_doubled():
    """A fourth value on a track marks a coasted (predicted) position; a false positive on a walker is a doubled one."""
    m=mot.score(frames(10,lambda i:[(1,0.,0.)],lambda i:[(7,0.,0.,False),(8,.2,0.,False),(9,4.,4.,True),(10,.3,0.,True)]))
    assert (m['fp'],m['fp_predicted'],m['fp_near_walker'])==(30,20,20)
    both=mot.pool([m,m]);assert (both['fp_predicted'],both['fp_near_walker'])==(40,40)
