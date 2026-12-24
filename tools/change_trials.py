"""Score the change report on SYNTHETIC rooms: one object removed, one added, one moved, nothing else.

    python tools/change_trials.py --seeds 445 446 447 [--shift 0.03]

    python tools/change_trials.py --full --seeds 445 446 [--symmetric]

    python tools/change_trials.py --full --seeds 445 446 --bend 4 0.3 3 [--gradual] [--bent before] [--larger] [--only unchanged]

    python tools/change_trials.py --drawn-in RECORDING --lidar-height 0.09 --count 40

--shift lays the second scan that many metres off, as an imperfect alignment would. --full goes through the whole of
tools/change_report.py instead: each scan has its own frame and small errors in every pose, and has to be aligned first.
--bend lays the last places of one scan down off, as a path that drifted does; the tool should refuse. --larger lets the
later scan go on through a door into a part the earlier one never saw; the tool should accept.
Seeds below 480 were used while the thresholds were chosen or faults were found; 480-499 gave the table in the README.
--drawn-in splits one REAL recording of a parked rig into halves and shortens the returns of the later half as if a box
stood in the room: real rays, noise and furniture, but a computed object. It shows what one viewpoint can find, and how far.
"""
import argparse,json,sys
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.path.insert(0,str(Path(__file__).resolve().parent))
from relocalization_trials import box,free_station,make_room,sweep
from slam_and_twin.change_report import change_report
from core.se3_math import inverse,transform_points
from scipy.spatial.transform import Rotation


def scan_room(rng,size,boxes,stations,sweeps=6):
    out=[]
    for p in stations:
        points=np.concatenate([sweep(rng,p,np.eye(3),size,boxes) for _ in range(sweeps)])  # what an upright L2 sees: from its height up
        out.append((points+p,p))
    return out


def bent_path(rng,sensors,bend):
    """One 4x4 per place that moves the last `count` of them off, as a drifted path does: they turn about the last good place
    and shift together. bend: (count, metres, degrees), and a true fourth value lets the error grow place by place."""
    count,metres,degrees,*gradual=bend;first=len(sensors)-count;moves=[np.eye(4) for _ in sensors]
    angle=rng.uniform(-np.pi,np.pi);turn=degrees*rng.choice((-1,1));pivot=np.asarray(sensors[first-1],float)
    for k in range(first,len(sensors)):
        share=(k-first+1)/count if any(gradual) else 1.;M=moves[k];M[:3,:3]=Rotation.from_euler('z',share*turn,degrees=True).as_matrix()
        M[:3,3]=pivot-M[:3,:3]@pivot+share*metres*np.array([np.cos(angle),np.sin(angle),0])
    return moves


def as_saved(rng,scan,bend=None):
    """A scan as tools/change_report.py loads it: its own frame, every pose off by 2 cm and 0.3 deg (standard deviation).
    bend: see bent_path."""
    p=scan[0][1];first=np.eye(4);first[:3,:3]=Rotation.from_euler('z',rng.uniform(-180,180),degrees=True).as_matrix();first[:2,3]=p[:2]
    looks=[];stations=[];back=inverse(first);moves=bent_path(rng,[s for _,s in scan],bend) if bend else [np.eye(4)]*len(scan)
    for (points,sensor),off in zip(scan,moves):
        T=back.copy();T[:3,:3]=Rotation.from_rotvec(np.radians(rng.normal(0,.3,3))).as_matrix()@back[:3,:3];T[:3,3]=transform_points(back,sensor[None])[0]+rng.normal(0,.02,3)
        T=back@off@first@T
        looks.append((transform_points(T,points-sensor),np.broadcast_to(T[:3,3],points.shape)));stations.append((points-sensor,T))
    from change_report import _places  # the tool beside this file: the same places it would check
    chosen,viewpoints=_places(np.array([T[:3,3] for _,T in stations]))
    return {'name':'synthetic','kind':'twin','looks':looks,'stations':[stations[k] for k in chosen],'viewpoints':viewpoints,'frames':len(scan),'returns_used':sum(len(p) for p,_ in scan),'synthetic':True},first


def full_report(rng,before,after,bend=None,bent='after'):
    """(report in room coordinates or None, alignment error, reason of a refusal, what the checks saw). bend: of the scan named by bent."""
    from change_report import compare  # the tool beside this file
    (one,room_T_one),(two,room_T_two)=as_saved(rng,before,bend if bent=='before' else None),as_saved(rng,after,bend if bent=='after' else None);report,_=compare(one,two)
    truth=inverse(room_T_one)@room_T_two;estimate=report['alignment']['after_to_before']
    error=None if estimate is None else round(float(np.linalg.norm(np.array(estimate)[:3,3]-truth[:3,3])),3)
    a=report['alignment'];checks={'self_m':[b['worst_m'] for b in a['bend'].values()],'self_deg':[b['worst_deg'] for b in a['bend'].values()],'parts':[b['parts'] for b in a['bend'].values()],'places_not_checked':a['places_not_checked'],'misplaced':a['misplaced_share']}
    if 'refused' in report:return None,error,report['refused'],checks
    for group in (report[k] for k in ('appeared','disappeared','moved')):
        for g in group:
            for key in {'centre','from','to'}&set(g):g[key]=transform_points(room_T_one,np.array([g[key]]))[0].tolist()
    return report,error,None,checks


def draw_box(rng,looks,b):
    """(the looks with every ray that would have met box b ending on it, share of the rays aimed at b that reach it, returns on it)."""
    out=[];aimed=reached=0
    for points,sensor in looks:
        rays=points-sensor;length=np.linalg.norm(rays,axis=1);direction=rays/length[:,None];inverse_d=1/np.where(np.abs(direction)<1e-12,1e-12,direction)
        one,two=(b[:3]-sensor)*inverse_d,(b[3:]-sensor)*inverse_d;near,far=np.minimum(one,two).max(1),np.maximum(one,two).min(1)
        aims=(near<=far)&(near>.05);hits=aims&(near<length);aimed+=int(aims.sum());reached+=int(hits.sum())
        new=points.copy();new[hits]=(np.broadcast_to(sensor,points.shape)+direction*(near+np.clip(rng.normal(0,.008,len(near)),-.02,.02))[:,None])[hits];out.append((new,sensor))
    return out,reached/max(aimed,1),reached


def drawn_in(recording,lidar_height,count,seed=0,reach=7.):
    """One row per drawn box: is it found as appeared, and as gone when the halves are swapped?"""
    from change_report import load_scan
    before,after=(load_scan(recording,lidar_height,part)['looks'] for part in ((0.,.5),(.5,1.)));rng=np.random.default_rng([seed,97])
    everything=np.concatenate([p for p,_ in before]);stand=before[0][1][0]
    for _ in range(count):
        for _ in range(5000):
            angle=rng.uniform(-np.pi,np.pi);distance=rng.uniform(.8,reach);b=box(stand[0]+distance*np.cos(angle),stand[1]+distance*np.sin(angle),0,*rng.uniform(.3,.6,2),rng.uniform(.4,.9))
            if ((everything>b[:3]-.1)&(everything<b[3:]+.1)).all(1).any():continue
            changed,view,returns=draw_box(rng,after,b)
            if view>=.5:break
        else:raise RuntimeError('no free place in view of this recording')
        inside=lambda c:bool((np.array(c[:2])>b[:2]-.2).all() and (np.array(c[:2])<b[3:5]+.2).all())
        came,went=change_report(before,changed)['appeared'],change_report(changed,before)['disappeared']
        yield {'distance_m':round(distance,2),'in_view':round(view,2),'returns':returns,'appeared':any(inside(g['centre']) for g in came),'gone':any(inside(g['centre']) for g in went),
            'false':sum(not inside(g['centre']) for g in came+went)}


def partition(size,boxes,at=.6):
    """(the room with a wall across it at this share of its length and a one metre door in it, where that wall is).
    At half the length both parts have the same shape, and a place in one can be found in the other."""
    x=at*size[0];door=size[1]/2;return np.array([*boxes,(x-.06,0,0,x+.06,door-.5,size[2]),(x-.06,door+.5,0,x+.06,size[1],size[2]),(x-.06,door-.5,2.1,x+.06,door+.5,size[2])]),x


def run_trial(seed,shift=0.,changed=True,stations=8,height=.2,full=False,symmetric=False,bend=None,bent='after',larger=False):
    rng=np.random.default_rng([seed,71]);size,fixed=make_room(seed,symmetric);placed=[]
    if larger:fixed,wall=partition(size,fixed,*([] if larger is True else [larger]))
    for _ in range(4):  # removed, added, moved from, moved to
        while True:
            x,y=rng.uniform(.6,size[0]-.6),rng.uniform(.6,size[1]-.6);b=box(x,y,0,*(rng.uniform(.3,.6,2) if len(placed)<3 else (placed[2][3:5]-placed[2][:2])),0)
            others=np.array(list(fixed)+placed);gap=np.maximum(b[:2]-others[:,3:5],others[:,:2]-b[3:5]).max(1)
            if (gap>.3).all():break
        b[5]=rng.uniform(.4,.9) if len(placed)<3 else placed[2][5];placed.append(b)
    gone,come,start,end=placed;old=np.array([*fixed,gone,start]);new=np.array([*fixed,come,end]) if changed else old
    look=lambda boxes:scan_room(rng,size,boxes,[free_station(rng,size,np.array([*fixed,*placed]),height) for _ in range(stations)])
    if larger:  # the earlier scan stays on one side of a wall; the later one starts there and goes on through the door
        def side(right,count):
            out=[]
            while len(out)<count:
                p=free_station(rng,size,np.array([*fixed,*placed]),height)
                if (p[0]>wall)==right:out.append(p)
            return out
        half=stations//2;before,after=scan_room(rng,size,old,side(False,half)),scan_room(rng,size,new,side(False,stations-half)+side(True,half))
    else:before,after=look(old),look(new)
    angle=rng.uniform(0,2*np.pi);step=shift*np.array([np.cos(angle),np.sin(angle),0])
    error=reason=None
    if full:
        report,error,reason,checks=full_report(rng,before,after,bend,bent)
        checks={**({'bend':bend,'bent':bent} if bend else {}),**checks}
        if report is None:return {'seed':seed,'changed':changed,**checks,'refused':reason,'align_error_m':error,'places':4 if changed else 0,'found':0,'false':0,'unseen_share':None}
    else:report=change_report(before,[(p+step,s+step) for p,s in after])
    centres=[g['centre'] for g in report['disappeared']]+[m['from'] for m in report['moved']],[g['centre'] for g in report['appeared']]+[m['to'] for m in report['moved']]
    inside=lambda c,b:bool((np.array(c[:2])>b[:2]-.2).all() and (np.array(c[:2])<b[3:5]+.2).all())
    truth=([gone,start],[come,end]) if changed else ([],[])
    found=sum(any(inside(c,b) for c in cs) for cs,bs in zip(centres,truth) for b in bs)
    false=sum(not any(inside(c,b) for b in bs) for cs,bs in zip(centres,truth) for c in cs)
    return {'seed':seed,'shift':shift,'changed':changed,'places':4 if changed else 0,'found':found,'false':false,'unseen_share':report['unseen_share'],**({'align_error_m':error,**checks} if full else {})}


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seeds',type=int,nargs='+',default=[430]);p.add_argument('--drawn-in',type=Path);p.add_argument('--lidar-height',type=float,default=0.);p.add_argument('--count',type=int,default=40);p.add_argument('--shift',type=float,default=0.);p.add_argument('--full',action='store_true');p.add_argument('--symmetric',action='store_true')
    p.add_argument('--bend',type=float,nargs=3,metavar=('PLACES','METRES','DEG'),help='with --full: the last PLACES of the bent scan are off by this much');p.add_argument('--gradual',action='store_true',help='the bend grows place by place')
    p.add_argument('--bent',choices=('before','after'),default='after');p.add_argument('--stations',type=int,default=8);p.add_argument('--larger',type=float,nargs='?',const=.6,default=0.,metavar='SHARE',help='with --full: the later scan goes on through a wall at this share of the length into a part the earlier one never saw')
    p.add_argument('--only',choices=('changed','unchanged'));a=p.parse_args();rows=[];bend=(int(a.bend[0]),*a.bend[1:],a.gradual) if a.bend else None
    if a.drawn_in:
        for row in drawn_in(a.drawn_in,a.lidar_height,a.count,a.seeds[0]):rows.append(row);print(json.dumps(row),flush=True)
        for low,high in ((0,2),(2,3),(3,4),(4,5),(5,7)):
            band=[r for r in rows if low<=r['distance_m']<high]
            if band:print(f"REAL recording, drawn-in boxes {low}-{high} m away: {sum(r['appeared'] for r in band)} of {len(band)} found as new, {sum(r['gone'] for r in band)} as gone, {sum(r['false'] for r in band)} false")
        return
    for seed in a.seeds:
        for changed in {'changed':(True,),'unchanged':(False,)}.get(a.only,(True,False)):rows.append(run_trial(seed,a.shift,changed,stations=a.stations,full=a.full,symmetric=a.symmetric,bend=bend,bent=a.bent,larger=a.larger));print(json.dumps(rows[-1]),flush=True)
    places,found,false=(sum(r[k] for r in rows if r['changed']) for k in ('places','found','false'))
    if a.full:
        if bend:print(f"BENT: the last {bend[0]} of {a.stations} places of the scan {a.bent} are off by {bend[1]} m / {bend[2]} deg{', growing' if a.gradual else ''}; {sum('refused' in r for r in rows)} of {len(rows)} refused, {sum('refused' not in r and r['false']>0 for r in rows)} accepted with false changes")
        errors=[r['align_error_m'] for r in rows if 'refused' not in r];print(f"SYNTHETIC, whole tool: {len(rows)-len(errors)} of {len(rows)} refused; alignment error median {np.median(errors or [0]):.3f} m, worst {max(errors or [0]):.3f} m")
        places=sum(r['places'] for r in rows if 'refused' not in r)
    print(f"SYNTHETIC, {'aligned by the tool' if a.full else f'shift {a.shift} m'}: {found} of {places} changed places found, {false} false; unchanged rooms: {sum(r['false'] for r in rows if not r['changed'])} false in {len(a.seeds)}")


if __name__=='__main__':main()
