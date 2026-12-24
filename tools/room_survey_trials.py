"""Score the room survey on SYNTHETIC rooms of known size (furnished rooms of relocalization_trials, turned in the twin frame).

    python tools/room_survey_trials.py --seeds 0 1 2 [--stations 1] [--notch] [--out rows.json]
    python tools/room_survey_trials.py --seeds 520-539 --stations 4 --bend 2 0.3 2      (a map from a path that drifted)
    python tools/room_survey_trials.py --seeds 520-539 --cupboards | --chamfer 0.8      (rows of cupboards; cut-off corners)

The twin is what an upright L2 at 9 cm sees: 8 cm voxel centroids, range noise, a registration error per station, a
slightly wrong floor level and tilt, and 0.3 percent stray returns. Seeds below 520 were used for tuning; report 520-539.
None of this says anything about a real room.
"""
import argparse,json,sys
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.path.insert(0,str(Path(__file__).resolve().parent))
from change_trials import bent_path
from relocalization_trials import box,free_station,make_room,sweep
from slam_and_twin.room_survey import survey_room

HEIGHT=.09;VOXEL=.08


def centroids(points,voxel=VOXEL):
    _,inverse_index,counts=np.unique(np.floor(points/voxel).astype(np.int64),axis=0,return_inverse=True,return_counts=True)
    return np.stack([np.bincount(inverse_index.ravel(),points[:,i]) for i in range(3)],1)/counts[:,None]


def scan(seed,size,boxes,stations=1,sweeps=20,yaw=None,tilt_deg=None,stray=.003,height=HEIGHT,bend=None,noise=(.012,.2)):
    """(points, sensors, rays, turn) in a twin frame: the room turned by a random yaw and shifted. rays is one
    (origin, hits) pair per station; turn takes room coordinates to the twin frame. bend: see change_trials.bent_path.
    noise: sigma per axis of every station's pose error, metres and degrees (none for a single station)."""
    rng=np.random.default_rng([seed,83]);size=np.asarray(size,float);boxes=np.asarray(boxes,float).reshape(-1,6)
    turn=np.eye(4);turn[:3,:3]=Rotation.from_euler('z',rng.uniform(-180,180) if yaw is None else yaw,degrees=True).as_matrix()
    turn[:3,3]=(*rng.uniform(-3,3,2),0)
    lean=rng.uniform(0,1.) if tilt_deg is None else tilt_deg;axis=rng.uniform(-np.pi,np.pi)
    wrong=Rotation.from_rotvec(np.radians(lean)*np.array([np.cos(axis),np.sin(axis),0])).as_matrix();drop=rng.normal(0,.004)
    clear=[free_station(rng,size,boxes,height) for _ in range(stations)];pivot=clear[0]*[1,1,0];rays=[];sensors=[]
    moves=bent_path(np.random.default_rng([seed,101]),clear,bend) if bend else [np.eye(4)]*stations
    for p,off in zip(clear,moves):
        lean_rig=Rotation.from_euler('xy',rng.uniform(-2,2,2),degrees=True)
        R=(Rotation.from_euler('z',rng.uniform(-180,180),degrees=True)*lean_rig).as_matrix()
        local=np.concatenate([sweep(rng,p,R,size,boxes) for _ in range(sweeps)])
        bad=rng.random(len(local))<stray;local[bad]*=rng.uniform(.4,1.8,(int(bad.sum()),1))  # mixed pixels, glass
        shift=np.zeros(3) if stations==1 else rng.normal(0,noise[0],3)
        spin=np.eye(3) if stations==1 else Rotation.from_rotvec(np.radians(rng.normal(0,noise[1],3))).as_matrix()
        hits,origin=((q@off[:3,:3].T+off[:3,3]-pivot)@wrong.T+pivot+[0,0,drop] for q in (local@(spin@R).T+p+shift,p+shift))
        rays.append(((origin@turn[:3,:3].T+turn[:3,3]).astype(np.float32),(hits@turn[:3,:3].T+turn[:3,3]).astype(np.float32)))
        sensors.append(rays[-1][0])
    points=centroids(np.concatenate([hits for _,hits in rays]).astype(float))
    return points,np.array(sensors,float),rays,turn


def free_floor(size,boxes,step=.02):
    gx=np.arange(step/2,size[0],step);gy=np.arange(step/2,size[1],step);used=np.zeros((len(gx),len(gy)),bool)
    for b in boxes:
        if b[2]<2.:used[np.ix_((gx>b[0])&(gx<b[3]),(gy>b[1])&(gy<b[4]))]=True
    return float((~used).sum()*step*step)


def make_survey_room(seed,notch=False,side=None):
    """(size, boxes, truth). notch: one corner is cut away by a full-height block, so the room is L-shaped;
    side (low, high) sets the cut's sides in metres."""
    size,boxes=make_room(seed);cut=0.
    if notch:
        rng=np.random.default_rng([seed,89]);w=rng.uniform(1.5,.45*size[0]);d=rng.uniform(1.5,.45*size[1])
        if side:w,d=rng.uniform(*side,2)
        x=0 if rng.random()<.5 else size[0]-w;y=0 if rng.random()<.5 else size[1]-d
        block=np.array([x,y,0,x+w,y+d,size[2]]);boxes=np.vstack([boxes,block]);cut=w*d
    truth={'length_m':float(max(size[:2])),'width_m':float(min(size[:2])),'ceiling_height_m':float(size[2]),
        'floor_area_m2':float(size[0]*size[1]-cut),'free_floor_area_m2':free_floor(size,boxes)}
    return size,boxes,truth


def chamfers(size,side,step=.04):
    """Four corners cut off at 45 degrees, each as a stair of full-height blocks."""
    out=[]
    for x in np.arange(0,side,step):
        d=side-x-step/2
        for right in (0,1):
            for back in (0,1):
                x0=size[0]-x-step if right else x;y0=size[1]-d if back else 0;out.append((x0,y0,0,x0+step,y0+d,size[2]))
    return np.array(out)


def cupboards(rng,size):
    """A row 0.35 to 0.6 m deep along half of a long wall, up to 5 cm under the ceiling: the hard case for a doubled wall."""
    depth=rng.uniform(.35,.6);start=rng.uniform(.1,.4)*size[0];return np.array([[start,0,0,start+.5*size[0],depth,size[2]-.05]])


def run_trial(seed,stations=1,notch=False,side=None,bend=None,chamfer=None,cupboard=False,rays_kept=True,noise=(.012,.2)):
    size,boxes,truth=make_survey_room(seed,notch,side)
    if chamfer:boxes=np.vstack([boxes,chamfers(size,chamfer)]);truth['floor_area_m2']-=2*chamfer**2
    if cupboard:boxes=np.vstack([boxes,cupboards(np.random.default_rng([seed,97]),size)])
    truth['free_floor_area_m2']=free_floor(size,boxes)
    points,sensors,rays,turn=scan(seed,size,boxes,stations,bend=bend,noise=noise)
    report,plan=survey_room(points,sensors,rays if rays_kept else None,floor={'method':'declared_lidar_height','declared_lidar_height_m':HEIGHT})
    row={'seed':seed,'stations':stations,'notch':notch,'truth':truth,'results':report['results'],
         'outline':report['outline'],'walls':report['walls'],'bend':report['bend']}
    free=plan.get('free')
    if free is not None:  # of the cells called free, the share where something really stands
        centres=plan['cell_centres'][free];room=(np.c_[centres,np.zeros(len(centres))]-turn[:3,3])@turn[:3,:3]
        low=boxes[boxes[:,2]<2.];inside=np.zeros(len(room),bool)
        for b in low:inside|=(room[:,0]>b[0]+.05)&(room[:,0]<b[3]-.05)&(room[:,1]>b[1]+.05)&(room[:,1]<b[4]-.05)
        row['false_free_fraction']=float(inside.mean()) if len(inside) else 0.
    return row


KEYS=('length_m','width_m','ceiling_height_m','floor_area_m2','free_floor_area_m2')


def table(rows):
    lines=[f"{'quantity':22}{'rooms':>6}{'not known':>11}{'median err':>12}{'worst err':>11}{'within +/-':>12}"]
    for key in KEYS[:4]:
        known=[(abs(r['results'][key]['value']-r['truth'][key]),r['results'][key]['uncertainty']) for r in rows if r['results'][key]['value'] is not None]
        errors=np.array([e for e,_ in known]);inside=sum(e<=u for e,u in known)
        cells=f'{np.median(errors):>12.3f}{errors.max():>11.3f}{inside:>8}/{len(known)}' if known else f"{'-':>12}{'-':>11}{'-':>12}"
        lines.append(f'{key:22}{len(rows):>6}{len(rows)-len(known):>11}{cells}')
    # Free floor is a range, not a figure: at least what was seen free, at most that plus what was not seen.
    free=[(r['results'][KEYS[4]],r['truth'][KEYS[4]]) for r in rows if r['results'][KEYS[4]]['value'] is not None]
    lines.append(f'{KEYS[4]:22}{len(rows):>6}{len(rows)-len(free):>11}')
    if free:
        short=[truth-e['value'] for e,truth in free];held=sum(e['value']-e['uncertainty']<=truth<=e['at_most_m2']+e['uncertainty'] for e,truth in free)
        lines.append(f'  truth inside the printed range {held}/{len(free)}; seen free falls short of the truth by median {np.median(short):.2f}, '
            f'worst {max(short):.2f}, least {min(short):.2f} m2; range width median {np.median([e["at_most_m2"]-e["value"] for e,_ in free]):.2f} m2')
    false=[r['false_free_fraction'] for r in rows if 'false_free_fraction' in r]
    if false:lines.append(f'cells called free where something stands: median {np.median(false):.3f}, worst {max(false):.3f} ({len(false)} rooms)')
    return '\n'.join(lines)


def seeds_of(words):
    out=[]
    for word in words:
        first,_,last=word.partition('-');out+=range(int(first),int(last or first)+1)
    return out


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--seeds',nargs='+',required=True);ap.add_argument('--stations',type=int,default=1)
    ap.add_argument('--notch',action='store_true',help='L-shaped rooms: the floor area must be refused');ap.add_argument('--out')
    ap.add_argument('--side',type=float,nargs=2,help='with --notch: range of the cut sides in metres (default 1.5 up to 45%% of the room)')
    ap.add_argument('--each',action='store_true',help='one line per room')
    ap.add_argument('--bend',type=float,nargs=3,metavar=('STATIONS','METRES','DEG'),help='the last STATIONS are off by this much')
    ap.add_argument('--gradual',action='store_true',help='with --bend: the error grows along the path')
    ap.add_argument('--chamfer',type=float,help='all four corners cut off, this many metres along each wall')
    ap.add_argument('--cupboards',action='store_true',help='a row of cupboards almost up to the ceiling along half of a wall')
    ap.add_argument('--no-rays',action='store_true',help='a twin that does not keep what each place saw')
    ap.add_argument('--noise',type=float,nargs=2,default=(.012,.2),metavar=('METRES','DEG'),help='pose error of every station, sigma per axis')
    args=ap.parse_args();rows=[];bend=(int(args.bend[0]),*args.bend[1:],args.gradual) if args.bend else None
    for seed in seeds_of(args.seeds):
        rows.append(run_trial(seed,args.stations,args.notch,args.side,bend,args.chamfer,args.cupboards,not args.no_rays,args.noise))
        if args.each:
            r=rows[-1];bits=[]
            for key in KEYS:
                v=r['results'][key]['value'];bits.append('--' if v is None else f"{v-r['truth'][key]:+.2f}")
            print(seed,*bits,r['outline']['status'],r['outline'].get('reason',''),[w.get('seen_length_fraction') for w in r['walls']],r['bend'] and [r['bend'][k] for k in ('worst_m','worst_deg','parts')],flush=True)
    print(f"SYNTHETIC: {len(rows)} {'L-shaped' if args.notch else 'rectangular'} rooms, {args.stations} station(s), seeds {' '.join(args.seeds)}")
    print(f'pose error of every station: sigma {args.noise[0]} m / {args.noise[1]} deg per axis')
    if bend:print(f'BENT: the last {bend[0]} stations are off by {bend[1]} m / {bend[2]} deg'+(', growing along the path' if bend[3] else ''))
    print(table(rows))
    if args.out:Path(args.out).write_text(json.dumps(rows),encoding='utf-8')


if __name__=='__main__':main()
