"""Lesson 5 (docs/learn/05-tracking-people.md): the project's Kalman tracker on hand-made detections of people.

    python tools/learn/tracking.py
    python tools/learn/tracking.py --max-age 2.0

The detections are SYNTHETIC points fed straight to the tracker: no LiDAR, clustering or classifier in between.
"""
import _common
import numpy as np
from core.contracts import Detection3D,SemanticClass
from tracking_and_navigation.kalman_9dof_tracker import KalmanMultiObjectTracker

PERSON=int(SemanticClass.HUMAN_PEDESTRIAN);DT=.1
# Scatter of the height of a person's detection centre in the simulated scenes: the median over the runs of
# diagnostics.given_detections.centre_height_std_m in reports/tracking/synthetic_trials_seeds_100_109.json.
HEIGHT_SCATTER=.25


def person(x,y,z):
    p=np.array([x,y,z],float)
    return Detection3D(p,np.array([.4,.4,1.2]),np.eye(3),np.eye(len(SemanticClass))[PERSON],np.zeros(3),np.zeros(4),p[None],np.zeros(10),False,0.)


def one_update():
    """Two detections, 0.1 s and 0.10 m apart, through a constant-velocity tracker; and the same by hand."""
    tracker=KalmanMultiObjectTracker(model='cv',position_noise=.08,process_noise=.8)
    tracker.update([person(0,0,.9)],0.,DT);tracked=tracker.update([person(.1,0,.9)],DT,DT)[0]
    measured=.08**2                              # R: variance of one detection
    predicted=measured+DT**2*1.+.8*DT**3/3       # P: old position + unknown speed (variance 1) + process noise
    gain=predicted/(predicted+measured)          # K
    return gain,gain*.1,float(tracked.position[0])


def walk(times,positions,seen,max_age=1.,stable=False):
    """Track ids that appear over one walker's run. seen: False where the walker is hidden."""
    tracker=KalmanMultiObjectTracker(max_age=max_age,stable_people=stable);ids=[]
    for t,p,visible in zip(times,positions,seen):
        for entity in tracker.update([person(*p)] if visible else [],float(t),DT):
            if entity.state_kind=='measurement_updated' and entity.track_id not in ids:ids.append(entity.track_id)
    return len(ids)


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--max-age',type=float,default=1.,help='seconds a track lives without a detection (default 1)')
    args=p.parse_args(argv)
    gain,by_hand,tracked=one_update()
    print('LOOK AT 1: one update. A track starts at x = 0; 0.1 s later a detection says x = 0.10 m.')
    print(f'  by hand: gain {gain:.4f}, new x = gain * 0.10 = {by_hand:.5f} m')
    print(f'  tracker: new x = {tracked:.5f} m')

    # A walker at 1 m/s along x, 3 cm of noise, hidden for a while in the middle.
    times=np.arange(60)*DT;noise=np.random.default_rng(1).normal(0,.03,(60,3))
    path=np.c_[times,0*times,0*times+.9]+noise
    hidden=lambda seconds:~((times>=2.95)&(times<2.95+seconds))
    short,long=walk(times,path,hidden(.5),args.max_age),walk(times,path,hidden(1.5),args.max_age)
    print(f'LOOK AT 2: a walker hidden part of the way, max_age {args.max_age:g} s. Track ids used for this one person:')
    print(f'  hidden 0.5 s: {short}')
    print(f'  hidden 1.5 s: {long}')

    # The same walker, always seen, but the centre height jumps with the part of the body that was hit.
    uneven=path.copy();uneven[:,2]=.9+np.random.default_rng(2).normal(0,HEIGHT_SCATTER,60)
    seen=np.ones(60,bool);shipped,stable=walk(times,uneven,seen,args.max_age),walk(times,uneven,seen,args.max_age,True)
    print(f'LOOK AT 3: never hidden, but detected height scatters by {HEIGHT_SCATTER} m. Track ids used:')
    print(f'  tracker as shipped       : {shipped}')
    print(f'  with stable_people on    : {stable}')
    _common.finish(args,{'hand_x_m':by_hand,'tracker_x_m':tracked,'ids_short_gap':short,'ids_long_gap':long,
        'ids_height_as_shipped':shipped,'ids_height_stable_people':stable})


if __name__=='__main__':main()
