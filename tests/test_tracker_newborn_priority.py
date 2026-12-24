"""A track seen once must not take the next detection from an established one that can still claim it (found with the
SYNTHETIC tracking trials, tools/tracking_trials.py). A newborn's covariance comes from broad priors, so its Mahalanobis
distance to anything near is small: after one detection outside the established track's gate (which a 99 % gate does to
1 % of good detections), a later detection inside both gates went to the newborn, the walker's identity moved with it and
the old track coasted on as a second person. The fix is opt-in (tracking.established_first), off by default."""
from pathlib import Path

import numpy as np
import pytest

from core.configuration import load_config
from core.contracts import Detection3D
from tracking_and_navigation.kalman_9dof_tracker import KalmanMultiObjectTracker

ROOT=Path(__file__).resolve().parents[1]
DT=.0836


def det(x,y=0.):
    p=np.array([x,y,.9]);return Detection3D(p,np.array([1.2,.4,.2]),np.eye(3),np.eye(7)[2],np.zeros(3),np.zeros(4),p[None],np.zeros(10),False,0.)


def measured(entities):return {e.track_id:e.position[0] for e in entities if e.state_kind=='measurement_updated'}


def feed(tracker,xs):
    for i,x in enumerate(xs):out=tracker.update([det(x)],10+i*DT,DT)
    return out


@pytest.mark.parametrize('model',['ca','cv'])
def test_one_stray_detection_does_not_move_the_identity_to_a_new_track(model):
    tracker=KalmanMultiObjectTracker(model=model,established_first=True)
    assert list(measured(feed(tracker,[0.]*12)))==[1]
    stray=tracker.update([det(.44)],10+12*DT,DT)
    assert list(measured(stray))==[2]  # outside the established track's gate: a new track, as before
    # .24 m from the person's track, inside its gate, and .20 m from the one seen once: the person keeps the identity.
    back=tracker.update([det(.24)],10+13*DT,DT)
    assert list(measured(back))==[1]


@pytest.mark.parametrize('model',['ca','cv'])
def test_a_track_seen_once_still_takes_a_detection_no_established_track_can_reach(model):
    tracker=KalmanMultiObjectTracker(model=model,established_first=True);feed(tracker,[0.]*6)
    tracker.update([det(0.),det(3.)],10+6*DT,DT)
    out=tracker.update([det(0.),det(3.05)],10+7*DT,DT)
    assert set(measured(out))=={1,2} and measured(out)[2]==pytest.approx(3.,abs=.1)


def test_off_by_default_the_newborn_still_takes_it_and_every_profile_leaves_it_off():
    tracker=KalmanMultiObjectTracker();feed(tracker,[0.]*12)
    tracker.update([det(.44)],10+12*DT,DT)
    assert list(measured(tracker.update([det(.24)],10+13*DT,DT)))==[2]
    for path in [ROOT/'config/system_config.yaml',*sorted((ROOT/'config/profiles').glob('*.yaml'))]:
        assert load_config(path)['tracking'].get('established_first') is False,path.name
