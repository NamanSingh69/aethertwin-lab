"""Lesson 2 (docs/learn/02-deskew.md): one LiDAR sweep taken while the sensor turns and moves, deskewed or not.

    python tools/learn/deskew.py
    python tools/learn/deskew.py --speed 1.0

A flat wall stands at x = 5 m. The sensor starts at the origin, drives towards it and turns about its own vertical
axis. The IMU samples are exact (no noise, no bias), so what is left over is what each method cannot know.
"""
import _common
import numpy as np
from core.contracts import IMUSample
from core.se3_math import so3_exp_batch
from slam_and_twin.imu_deskew import ContinuousTimeIMUDeskewer

SWEEP=.1;WALL=5.;GRAVITY=9.80665


def one_sweep(turn_deg,speed,count=2000):
    """(points as the sensor records them: x y z intensity . . time, the true end rotation, the true end position)."""
    t=np.linspace(0,SWEEP,count);y=np.linspace(-2,2,count)  # the beam crosses the wall from one side to the other
    truth=np.c_[np.full(count,WALL),y,np.full(count,.5)]
    R=so3_exp_batch(np.c_[np.zeros(count),np.zeros(count),np.radians(turn_deg)*t]);position=np.c_[speed*t,0*t,0*t]
    local=np.einsum('nji,nj->ni',R,truth-position)  # each return in the sensor frame of ITS OWN instant
    points=np.c_[local,np.ones((count,3)),t]
    return points,R[-1],position[-1]


def wall_error(local_end,R_end,p_end):
    """Largest distance from the wall, after placing sweep-end-frame points in the world with the TRUE end pose."""
    return float(np.abs((local_end@R_end.T+p_end)[:,0]-WALL).max())


def deskew(points,turn_deg,speed):
    rate=np.radians(turn_deg)
    imu=[IMUSample(float(t),[0,0,rate],[0,0,GRAVITY]) for t in np.linspace(0,SWEEP,26)]  # 250 Hz
    # The IMU gives turn rate and acceleration. It does not give speed: the caller has to carry that in.
    deskewer=ContinuousTimeIMUDeskewer(initial_velocity=[speed,0,0])
    return deskewer.deskew_sweep(points,imu,0.,SWEEP)[:,:3]


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--turn',type=float,default=90.,help='degrees per second (default 90)')
    p.add_argument('--speed',type=float,default=.5,help='metres per second towards the wall (default 0.5)')
    args=p.parse_args(argv)
    points,R_end,p_end=one_sweep(args.turn,args.speed)
    raw=wall_error(points[:,:3],R_end,p_end)  # no deskew: every return treated as if taken at the sweep's end
    good=wall_error(deskew(points,args.turn,args.speed),R_end,p_end)
    blind=wall_error(deskew(points,args.turn,0.),R_end,p_end)
    shift=float(2*5*np.sin(np.radians(args.turn*SWEEP)/2))
    print(f'LOOK AT: a flat wall, one {SWEEP:g} s sweep, turning {args.turn:g} deg/s and driving {args.speed:g} m/s.')
    print(f'  turn only: a return 5 m away, taken at the start and placed with the end pose, moves {shift:.3f} m')
    print(f'  no deskew: the wall is off by up to                        {raw:.3f} m')
    print(f'  deskewed with the IMU and the right starting speed          {good:.3f} m')
    print(f'  deskewed with the IMU but the speed unknown (taken as 0)    {blind:.3f} m')
    _common.finish(args,{'raw_wall_error_m':raw,'deskewed_wall_error_m':good,'no_velocity_wall_error_m':blind,'turn_only_shift_m':shift})


if __name__=='__main__':main()
