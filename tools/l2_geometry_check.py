"""Does ingestion/l2_packets.py turn angles into points the way the maker's library does? Asked of a real recording.

The recording holds the points of the maker's library, not its packets. So for each line of up to 300 points the two start
angles are fitted (2 numbers), with this sensor's constants held fixed, and what is left over is the disagreement between
the reader's formula and the library (about 450 independent values per line). It does not test the packet layout.

    python tools/l2_geometry_check.py RECORDING [--sweeps 12]        exit 0 only if over 99 % of the points, and over 90 % in every line, agree within 0.1 mm
"""
from __future__ import annotations
import argparse,itertools,json,sys
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
# Of the lab's L2, fitted from two lines of wifi_stationary_60s: a, b (m), beta, xi, turn and mirror step per point (rad)
SENSOR=(.0445,.00659,.01353,.00698,2.1e-4,.01047)


def rays(theta,alpha,sensor=SENSOR):
    """Origin and unit direction of each beam, by the same expressions as l2_packets._points."""
    a,b,beta,xi=sensor[:4];sb,cb,sx,cx=np.sin(beta),np.cos(beta),np.sin(xi),np.cos(xi);sa=np.sin(alpha)
    A,B,C=-cb*sx+sb*cx*sa,np.cos(alpha)*cx,sb*sx+cb*cx*sa;c,s=np.cos(theta),np.sin(theta)
    return np.c_[c*b,s*b,np.full_like(theta,a)],np.c_[c*A-s*B,s*A+c*B,C]


def line_errors(points,j):
    """Distance (m) of each point from the beam the formula gives it, best two start angles and steps."""
    def off(q):
        o,d=rays(q[0]+j*q[2],q[1]+j*q[3]);w=points-o;return (w-(w*d).sum(1)[:,None]*d).ravel()
    grid=[(np.abs(off((t,m,*SENSOR[4:]))).sum(),t,m) for t in np.linspace(0,2*np.pi,48,endpoint=False) for m in np.linspace(-.6,1.2,19)]
    best=None
    for _,t,m in sorted(grid)[:6]:
        r=least_squares(off,(t,m,*SENSOR[4:]),x_scale=(1,1,1e-4,1e-3),loss='soft_l1',f_scale=1e-4,max_nfev=60)  # a stray point of the next line must not bend the fit
        if best is None or r.cost<best.cost:best=r
        if np.median(np.abs(off(best.x)))<2e-5:break
    return np.linalg.norm(off(best.x).reshape(-1,3),axis=1)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0]);p.add_argument('recording',type=Path);p.add_argument('--sweeps',type=int,default=12);a=p.parse_args(argv)
    from ingestion.recorder_replayer import FrameReplaySequence
    view=FrameReplaySequence(a.recording);view.source.skip=('rgb','depth');worst=[]
    every=max(1,len(view)//a.sweeps)
    for i,frame in enumerate(itertools.islice(iter(view),every*a.sweeps)):
        if i%every:continue
        t=frame.lidar_points[:,6].astype(float);d=np.diff(t);slot=t/np.median(d[d>0]);width=(slot.max()+1)/18  # the pauses between lines vary, so 30 slots at each cut stay out
        for k in range(18):
            m=(slot>=k*width+30)&(slot<(k+1)*width-30)
            if m.sum()>=60:worst.append(line_errors(frame.lidar_points[m,:3].astype(float),slot[m]-slot[m][0]))
    points=np.concatenate(worst)*1000;lines=np.array([np.mean(e<1e-4) for e in worst]);good=float(np.mean(points<.1))
    print(json.dumps({'recording':a.recording.name,'lines':len(lines),'points':len(points),'points_within_0.1_mm':round(good,5),'median_mm':round(float(np.median(points)),4),
        'p99_mm':round(float(np.percentile(points,99)),4),'lowest_share_in_a_line':round(float(lines.min()),3)}))
    return 0 if good>.99 and lines.min()>.9 else 1


if __name__=='__main__':raise SystemExit(main())
