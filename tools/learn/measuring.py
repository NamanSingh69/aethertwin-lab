"""Lesson 6 (docs/learn/06-measuring-honestly.md): held-out data, baseline, noise, and what synthetic data decides.

    python tools/learn/measuring.py
    python tools/learn/measuring.py --public 8

The subject is one setting of the project's novelty filter: tau0, how far a return must be from the stored twin to
count as something new (slam_and_twin/spatial_diff_engine.py). Everything here is SYNTHETIC. "Public" seeds are
rooms a setting is chosen on; "held-out" seeds are rooms looked at only after choosing. The score is F1 over returns:
1 means every return on the new object was flagged and nothing else.

Each room gets one new object: in even-numbered rooms a person-sized box standing in the open, in odd-numbered rooms
an 18 cm deep cabinet against a wall.
"""
import _common
import numpy as np
from core.configuration import load_config
from relocalization_trials import box,free_station,make_room,sweep
from slam_and_twin.spatial_diff_engine import SpatialDiffEngine

MAPPING=load_config(_common.ROOT/'config/system_config.yaml')['mapping']
SHIPPED=MAPPING['tau0']                            # 0.14 m: the baseline every choice is compared with
CANDIDATES=(.10,.12,SHIPPED,.16,.18)               # all reasonable: what tuning looks like late in a project
TABLE=(.02,.06,.10,.12,SHIPPED,.16,.18,.22)
PUBLIC_POOL=range(100,124);HELD_OUT=range(200,224)


def room(seed):
    """(twin points, a fresh scan of the unchanged room, a scan with the new object, which returns are on it,
    the sensor position, a direction for a misaligned scan)."""
    rng=np.random.default_rng([seed,6]);size,fixed=make_room(seed);place=free_station(rng,size,fixed,.2)
    scan=lambda boxes,sweeps:np.concatenate([sweep(rng,place,np.eye(3),size,boxes) for _ in range(sweeps)])+place
    twin=scan(fixed,3);empty=scan(fixed,1)
    for _ in range(500):
        if seed%2:  # a cabinet against the nearer end wall
            x=.09 if place[0]<size[0]/2 else size[0]-.09;new=box(x,place[1]+rng.uniform(-1.5,1.5),0,.18,.6,1.2)
        else:       # something standing in the open
            angle=rng.uniform(-np.pi,np.pi);x,y=place[:2]+rng.uniform(.8,2.5)*np.array([np.cos(angle),np.sin(angle)])
            new=box(x,y,0,.45,.3,1.7)
        inside=new[0]>=0 and new[3]<=size[0] and new[1]>.1 and new[4]<size[1]-.1
        if inside and (np.maximum(new[:2]-fixed[:,3:5],fixed[:,:2]-new[3:5]).max(1)>.1).all():break
    else:raise RuntimeError('no free place for the new object')
    points=scan(np.vstack([fixed,new]),1)
    on_it=((points>=new[:3]-.03)&(points<=new[3:]+.03)).all(1)
    angle=rng.uniform(-np.pi,np.pi)
    return twin,empty,points,on_it,place,np.array([np.cos(angle),np.sin(angle),0])


def f1(flagged,truth):
    return 2*int((flagged&truth).sum())/max(1,int(flagged.sum())+int(truth.sum()))


def evaluate(seeds,shift):
    """(F1 [tau0 of TABLE, seed], the same with the scan shifted, flagged share [(tau0 .02 | shipped), (own | fresh)])."""
    exact=np.zeros((len(TABLE),len(seeds)));off=np.zeros_like(exact);alarms=np.zeros((2,2,len(seeds)))
    for j,seed in enumerate(seeds):
        twin,empty,points,on_it,place,direction=room(seed)
        novelty=SpatialDiffEngine(twin,SHIPPED,MAPPING['beta'],MAPPING['floor_epsilon'])
        for i,tau0 in enumerate(TABLE):
            novelty.tau0=tau0
            exact[i,j]=f1(novelty.foreground_mask(points,origin=place),on_it)
            off[i,j]=f1(novelty.foreground_mask(points+shift*direction,origin=place),on_it)
        for i,tau0 in enumerate((.02,SHIPPED)):
            novelty.tau0=tau0
            alarms[i,:,j]=[novelty.foreground_mask(scan,origin=place).mean() for scan in (twin,empty)]
    return exact,off,alarms.mean(2)


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--public',type=int,default=2,help='public rooms per choice (default 2)')
    p.add_argument('--shift',type=float,default=.1,help='metres the misaligned scan lies off the twin (default 0.1)')
    args=p.parse_args(argv)
    if not 1<=args.public<=len(PUBLIC_POOL):p.error(f'--public must be 1 to {len(PUBLIC_POOL)}')
    public,_,_=evaluate(PUBLIC_POOL,args.shift);held,off,alarms=evaluate(HELD_OUT,args.shift)
    rows=[TABLE.index(t) for t in CANDIDATES];base=CANDIDATES.index(SHIPPED);P=public[rows];H=held[rows]

    print('LOOK AT 1, in-sample: share of returns called "new" in a room where nothing changed.')
    for label,row in zip(('tau0 0.02',f'tau0 {SHIPPED:.2f} (shipped)'),alarms):
        print(f"  {label:22s} on the twin's own points {row[0]:7.2%}   on a fresh scan {row[1]:7.2%}")

    shipped=H[base]
    print(f'LOOK AT 2, noise: the shipped setting on {len(HELD_OUT)} held-out rooms, same code, only the room differs.')
    print(f'  F1 from {shipped.min():.3f} to {shipped.max():.3f}, mean {shipped.mean():.3f}, standard deviation {shipped.std(ddof=1):.3f}')

    groups=[slice(i,i+args.public) for i in range(0,len(PUBLIC_POOL)-args.public+1,args.public)]
    winners=[int(np.argmax(P[:,g].mean(1))) for g in groups]
    public_gain=[float(P[w,g].mean()-P[base,g].mean()) for w,g in zip(winners,groups)]
    held_gain=[float(H[w].mean()-shipped.mean()) for w in winners]
    print(f'LOOK AT 3, choosing tau0 among {", ".join(f"{t:.2f}" for t in CANDIDATES)} on {args.public} public room(s), '
          f'{len(groups)} separate times.')
    print(f'  first choice: tau0 {CANDIDATES[winners[0]]:.2f}')
    print(f'  mean gain over the shipped setting on the public rooms that chose it : {np.mean(public_gain):+.3f}')
    print(f'  mean gain of those same choices on the held-out rooms               : {np.mean(held_gain):+.3f}')

    wall=np.array([bool(seed%2) for seed in HELD_OUT])
    table=np.c_[held[:,~wall].mean(1),held[:,wall].mean(1),off[:,~wall].mean(1),off[:,wall].mean(1)]
    print(f'LOOK AT 4, what the scene decides: mean F1 on held-out rooms; "off" = the scan lies {args.shift:g} m off the twin.')
    print('  tau0   in the open   against a wall   open, off   wall, off')
    for tau0,values in zip(TABLE,table):
        print(f'  {tau0:.2f}{values[0]:>14.3f}{values[1]:>17.3f}{values[2]:>12.3f}{values[3]:>12.3f}')
    best=[TABLE[int(np.argmax(table[:,c]))] for c in range(2)]
    print(f'  best tau0: {best[0]:.2f} for objects in the open, {best[1]:.2f} for the cabinet against a wall')
    _common.finish(args,{'own_scan_flagged':float(alarms[0,0]),'fresh_scan_flagged':float(alarms[0,1]),
        'baseline_min':float(shipped.min()),'baseline_max':float(shipped.max()),'public_gain':float(np.mean(public_gain)),
        'heldout_gain':float(np.mean(held_gain)),'best_open':best[0],'best_wall':best[1]})


if __name__=='__main__':main()
