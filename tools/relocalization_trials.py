"""Trials of prior-free relocalization and of the parked start decision (slam_and_twin/global_relocalization.py).
All trials are SYNTHETIC (they say nothing about a real room) except --real.

    python tools/relocalization_trials.py --seeds 100 101 --trials 10
    python tools/relocalization_trials.py --symmetric --seeds 100 --trials 10
    python tools/relocalization_trials.py --merge a.json b.json        # one table from split runs
    python tools/relocalization_trials.py --starts one --seeds 500 --per-band 10 --out s.json   # parked starts 0-1 m off
    python tools/relocalization_trials.py --starts-table s*.json [--margin M --min-inlier I]
    python tools/relocalization_trials.py --real extract.npz [--groups 0 8]  # real scans; no ground truth
    python tools/relocalization_trials.py --gaps --seeds 200 201   # the builder's join check after a capture gap
    python tools/relocalization_trials.py --gaps-table r*.txt [--margin M --min-inlier I]

--real reads an .npz made from a recording of a rig that stood still where its twin was built: cloud_<i>, imu_<i>
(t, gyro, accel) per 4-sweep group, other_<i> scans from a different place, twin_points (floor frame),
floor_transform, station (the twin's last commissioning pose, raw frame) and imu_to_lidar.

Each seed is one furnished room. Its twin is what a parked-height L2 sees from a few commissioning stations; each
trial draws a station and yaw, then changes the clutter (boxes moved, removed, added; people) before sweeping.
Sweeps: L2 upright field of view (elevation 0-90 deg), ~5200 returns, Gaussian noise clipped at 2 cm, a gravity
estimate up to 1.5 deg off. A WRONG accept is any accepted pose 10 cm or 1 deg or more from the truth.
Seeds below 100 were used for tuning; report seeds 100 and above only.
"""
import argparse,json,sys,time
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.se3_math import inverse,transform_points
from slam_and_twin.global_relocalization import (TwinEvidence,TwinSearchIndex,global_relocalize,parked_global_search,
    parked_fits,parked_decision,scan_and_rays,usable_returns,PARKED_MARGIN,PARKED_MIN_INLIER)
from slam_and_twin.icp_pose_graph import prepare_reference

HEIGHT=.09;SWEEP_POINTS=5200
CLUTTER={'none':(0,0,0),'normal':(2,3,2),'heavy':(5,6,4)}  # boxes moved or removed, boxes added, people


def box(x,y,z0,sx,sy,sz):return np.array([x-sx/2,y-sy/2,z0,x+sx/2,y+sy/2,z0+sz],float)


def make_room(seed,symmetric=False):
    """(size (3,), furniture boxes (N,6)). Room corner at the origin, floor z=0. symmetric: 180 deg about its centre."""
    rng=np.random.default_rng([seed,7]);size=np.array([rng.uniform(7,10),rng.uniform(5,7.5),rng.uniform(2.7,3.3)])
    boxes=[]
    for _ in range(4 if symmetric else 11):
        sx,sy=rng.uniform(.3,1.6),rng.uniform(.3,.9);sz=rng.uniform(.4,2.2)
        side=rng.integers(3)  # against an x wall, against a y wall, or free standing
        x=rng.uniform(sx/2,size[0]-sx/2);y=rng.uniform(sy/2,size[1]-sy/2)
        if side==0:x=sx/2 if rng.random()<.5 else size[0]-sx/2
        elif side==1:y=sy/2 if rng.random()<.5 else size[1]-sy/2
        boxes.append(box(x,y,0,sx,sy,sz))
    if symmetric:
        boxes+=[np.array([size[0]-b[3],size[1]-b[4],b[2],size[0]-b[0],size[1]-b[1],b[5]]) for b in list(boxes)]
    else:  # pillar and ceiling beam: structure that clutter changes do not move
        boxes+=[box(rng.uniform(1,size[0]-1),.15,0,.3,.3,size[2]),box(rng.uniform(1,size[0]-1),size[1]/2,size[2]-.25,.2,size[1],.25)]
    return size,np.array(boxes)


def cast(origin,directions,size,boxes):
    """Range along each ray to the nearest box face, else to the room shell (seen from inside)."""
    with np.errstate(divide='ignore',invalid='ignore'):
        inverse_d=1/np.where(np.abs(directions)<1e-12,1e-12,directions)
        shell=np.maximum((0-origin)*inverse_d,(size-origin)*inverse_d).min(1)
        if len(boxes):
            a=(boxes[None,:,:3]-origin)*inverse_d[:,None];b=(boxes[None,:,3:]-origin)*inverse_d[:,None]
            near=np.minimum(a,b).max(2);far=np.maximum(a,b).min(2)
            shell=np.minimum(shell,np.where((near<=far)&(near>.05),near,np.inf).min(1))
    return shell


def sweep(rng,position,rotation,size,boxes,count=SWEEP_POINTS):
    """Returns in the LiDAR frame."""
    azimuth=rng.uniform(-np.pi,np.pi,count);elevation=rng.uniform(0,np.pi/2,count)
    local=np.c_[np.cos(elevation)*np.cos(azimuth),np.cos(elevation)*np.sin(azimuth),np.sin(elevation)]
    ranges=cast(position,local@rotation.T,size,boxes)+np.clip(rng.normal(0,.008,count),-.02,.02)
    return local[ranges>.05]*ranges[ranges>.05,None]


def free_station(rng,size,boxes,z=HEIGHT,clearance=.3):
    for _ in range(1000):
        p=np.array([rng.uniform(.4,size[0]-.4),rng.uniform(.4,size[1]-.4),z])
        inside=(p[:2]>boxes[:,:2]-clearance).all(1)&(p[:2]<boxes[:,3:5]+clearance).all(1)&(boxes[:,2]<z+clearance)
        if not inside.any():return p
    raise RuntimeError('no free station in this room')


def station_pose(rng,size,boxes):
    position=free_station(rng,size,boxes)
    tilt=Rotation.from_euler('xy',rng.uniform(-2,2,2),degrees=True)
    T=np.eye(4);T[:3,:3]=(Rotation.from_euler('z',rng.uniform(-180,180),degrees=True)*tilt).as_matrix();T[:3,3]=position
    return T


def commission(seed,size,boxes,stations=14):
    """Twin points (map frame, z up): sweeps from several stations, 3 cm cells. Each station is placed with a
    registration error (2 cm, 0.3 deg, standard deviation per axis), so the twin is not a perfect copy of the room."""
    rng=np.random.default_rng([seed,11]);points=[]
    for _ in range(stations):
        T=station_pose(rng,size,boxes)
        rotation=Rotation.from_rotvec(np.radians(rng.normal(0,.3,3))).as_matrix()@T[:3,:3];position=T[:3,3]+rng.normal(0,.02,3)
        for _ in range(3):points.append(sweep(rng,T[:3,3],T[:3,:3],size,boxes)@rotation.T+position)
    points=np.concatenate(points);_,first=np.unique(np.floor(points/.03).astype(np.int64),axis=0,return_index=True)
    return points[np.sort(first)]


def commission_station(seed,size,boxes,pose,sweeps=40):
    """A twin recorded from ONE parked station, as the 2026-11-05 lab twin was: only what that spot can see."""
    rng=np.random.default_rng([seed,11])
    points=np.concatenate([sweep(rng,pose[:3,3],pose[:3,:3],size,boxes) for _ in range(sweeps)])@pose[:3,:3].T+pose[:3,3]
    _,first=np.unique(np.floor(points/.03).astype(np.int64),axis=0,return_index=True)
    return points[np.sort(first)]


def changed_clutter(rng,size,boxes,station,level):
    moved,added,people=CLUTTER[level];boxes=list(boxes)
    for _ in range(moved):
        i=int(rng.integers(max(1,len(boxes)-2)));b=boxes.pop(i)
        if rng.random()<.5:
            shift=rng.uniform(-.7,.7,2);boxes.insert(0,b+np.r_[shift,0,shift,0])
    def clear(b):return not ((station[:2]>b[:2]-.25).all() and (station[:2]<b[3:5]+.25).all())
    for kind in ['box']*added+['person']*people:
        for _ in range(100):
            x,y=rng.uniform(.3,size[0]-.3),rng.uniform(.3,size[1]-.3)
            if kind=='person':x,y=np.clip(station[:2]+rng.uniform(.6,2.5)*np.array([np.cos(a:=rng.uniform(-np.pi,np.pi)),np.sin(a)]),.3,size[:2]-.3)
            new=box(x,y,0,.45,.3,rng.uniform(1.55,1.85)) if kind=='person' else box(x,y,0,*rng.uniform(.25,.8,3))
            if clear(new):boxes.append(new);break
    return np.array(boxes)


def scan_at(rng,pose,size,boxes,sweeps=4):
    """(merged sweeps in the LiDAR frame, gravity up in the LiDAR frame with up to 1.5 deg error)."""
    cloud=np.concatenate([sweep(rng,pose[:3,3],pose[:3,:3],size,boxes) for _ in range(sweeps)])
    axis=rng.normal(size=3);axis/=np.linalg.norm(axis)
    up=Rotation.from_rotvec(axis*np.radians(rng.uniform(0,1.5))).apply(pose[:3,:3].T@[0,0,1])
    return cloud,up


# A recording with one capture gap, for the builder's join check (StaticTwinBuilder.build). SYNTHETIC like the rest.
SCAN_S=1/3;DESK_PITCH=(1.4,1.6);KINDS=('normal','desks','symmetric')


def make_desk_room(seed):
    """Rows of identical desks (top, two sides, back panel, monitor) and one cupboard: the walls tell repeats apart."""
    rng=np.random.default_rng([seed,7]);size=np.array([rng.uniform(9,11),rng.uniform(7,8),rng.uniform(2.8,3.2)]);boxes=[]
    for x in np.arange(1.2,size[0]-2.2,DESK_PITCH[0]):
        for y in np.arange(1.2,size[1]-1.4,DESK_PITCH[1]):
            boxes+=[box(x+.6,y+.3,.72,1.2,.6,.04),box(x+.02,y+.3,0,.04,.6,.72),box(x+1.18,y+.3,0,.04,.6,.72),
                    box(x+.6,y+.58,.3,1.12,.03,.42),box(x+.6,y+.45,.76,.5,.08,.35)]
    boxes.append(box(size[0]-.3,rng.uniform(1,size[1]-1),0,.6,.9,1.9))
    return size,np.array(boxes)


def open_floor(point,size,boxes,clearance=.2):
    """A pushed cart can stand here: inside the room and not under or against anything lower than 1 m."""
    inside=(point[:2]>boxes[:,:2]-clearance).all(1)&(point[:2]<boxes[:,3:5]+clearance).all(1)&(boxes[:,2]<1.)
    return bool((point[:2]>.35).all() and (point[:2]<size[:2]-.35).all() and not inside.any())


def _travel(t,end,speed):
    """(distance, speed, acceleration) along the path: rest, 1 s speeding up, cruise, 1 s slowing, rest."""
    up,down=.67,end-1.33
    if t<up:return 0.,0.,0.
    if t<up+1:return speed*(t-up)**2/2,speed*(t-up),speed
    if t<down:return speed*(.5+t-up-1),speed,0.
    s=speed*(.5+down-up-1)
    if t<down+1:u=t-down;return s+speed*(u-u*u/2),speed*(1-u),-speed
    return s+speed/2,0.,0.


def gap_recording(seed,kind,gap_s,moved,scans=(20,4),sweeps=4,points=SWEEP_POINTS,room=None):
    """(frames, true pose at each scan's end, index of the first scan after the gap). One frame is one merged scan of
    `sweeps` sweeps. The cart is pushed about 1.6 m, nothing is recorded for gap_s, and during that time it either
    stands (moved False) or is pushed on (up to 0.8 m/s, or by exactly one desk in the desk room) and turned."""
    from core.contracts import IMUSample,MultiModalSensorFrame
    size,boxes=room if room is not None else make_desk_room(seed) if kind=='desks' else make_room(seed,kind=='symmetric')
    rng=np.random.default_rng([seed,KINDS.index(kind),int(round(gap_s*10)),int(moved),41]);end=scans[0]*SCAN_S;speed=.35
    length=_travel(end,end,speed)[0]
    for _ in range(4000):
        origin=np.array([rng.uniform(.5,size[0]-.5),rng.uniform(.5,size[1]-.5),HEIGHT]);heading=rng.uniform(-np.pi,np.pi)
        along=np.array([np.cos(heading),np.sin(heading),0])
        if all(open_floor(origin+along*s,size,boxes) for s in np.linspace(0,length,20)):break
    else:raise RuntimeError('no open path in this room')
    yaw0=rng.uniform(-np.pi,np.pi)
    def pose(position,yaw):
        T=np.eye(4);T[:3,:3]=Rotation.from_euler('z',yaw).as_matrix();T[:3,3]=position;return T
    def pushed(t):
        s,v,a=_travel(t,end,speed)
        return pose(origin+along*s,yaw0+.15*s),.15*v,along*a
    last,_,_=pushed(end);stop=last[:3,3];yaw=yaw0+.15*length;there,turn=stop,yaw;onward=np.zeros(3)
    if moved:
        for attempt in range(4000):
            if kind=='desks' and attempt<200 and rng.random()<.5:
                axis=rng.integers(2);step=np.zeros(3);step[axis]=DESK_PITCH[axis]*rng.choice((-1,1))
                if np.linalg.norm(step)>gap_s+SCAN_S:continue
            else:
                angle=rng.uniform(-np.pi,np.pi);step=rng.uniform(.5,1)*min(.8*gap_s,3.5)*np.array([np.cos(angle),np.sin(angle),0])
            if open_floor(stop+step,size,boxes):break
        else:raise RuntimeError('no place to push the cart to')
        there=stop+step;turn=yaw+np.radians(rng.uniform(-30,30))
        direction=step/np.linalg.norm(step)
        if rng.random()<.5 and all(open_floor(there+direction*s,size,boxes) for s in (.2,.4)):onward=.3*direction  # still moving
    resume=end+gap_s
    def after(t):return pose(there+onward*(t-resume),turn),0.,np.zeros(3)
    frames=[];truth=[]
    for index in range(sum(scans)):
        state=pushed if index<scans[0] else after
        start=index*SCAN_S if index<scans[0] else resume+(index-scans[0])*SCAN_S;parts=[]
        for k in range(4*sweeps):
            offset=(k+.5)*SCAN_S/(4*sweeps);T=state(start+offset)[0]
            cloud=sweep(rng,T[:3,3],T[:3,:3],size,boxes,points//4)
            parts.append(np.c_[cloud,np.ones((len(cloud),3)),np.full(len(cloud),offset)])
        imu=[]
        for t in np.linspace(start,start+SCAN_S,34):
            T,rate,acceleration=state(t);imu.append(IMUSample(t,[0,0,rate],T[:3,:3].T@(acceleration+[0,0,9.80665])))
        frames.append(MultiModalSensorFrame(index,start,np.concatenate(parts),tuple(imu),sensor_pose_world=pushed(0)[0],
            sweep_duration=SCAN_S,diagnostics={'pose_prior_valid':False,'segment_start':index==scans[0],'synthetic':True}))
        truth.append(state(start+SCAN_S)[0])
    return frames,truth,scans[0]


def run_gap_trial(seed,kind,gap_s,moved,**options):
    """Build the recording with the real builder and say how wrong its join is and what it reported."""
    from slam_and_twin.static_twin_builder import StaticTwinBuilder
    frames,truth,first=gap_recording(seed,kind,gap_s,moved,**options)
    builder=StaticTwinBuilder(.10,poisson_depth=5,budgets={'max_in_memory_frames':64,'max_in_memory_bytes':256*1024**2})
    builder.declared_lidar_height=HEIGHT;began=time.perf_counter();builder.build(frames);seconds=time.perf_counter()-began
    drift=truth[first-1]@inverse(builder.poses[first-1]);metres,degrees=pose_error(drift@builder.poses[first],truth[first])
    gap=builder.report['commissioning']['capture_gaps'][0]
    return {'seed':seed,'kind':kind,'gap_s':gap_s,'moved':bool(moved),'error_m':metres,'error_deg':degrees,
            'walked_m':float(np.linalg.norm(truth[first][:3,3]-truth[first-1][:3,3])),'build_s':seconds,'join':gap.get('join')}


def gap_table(rows,margin=None,min_inlier=None):
    """Counts per room kind and gap length. A join is wrong at the distance that counts as another place (25 cm or
    8 deg), right under 10 cm and 2 deg, and 'off' in between. Flagged: any verdict but 'clear'."""
    from slam_and_twin.global_relocalization import gap_verdict,GAP_MARGIN,GAP_MIN_INLIER
    margin=GAP_MARGIN if margin is None else margin;min_inlier=GAP_MIN_INLIER if min_inlier is None else min_inlier
    def count(group):
        out={'joins':len(group),'wrong':0,'caught':0,'missed':0,'right':0,'false_flags':0,'off':0,'off_flagged':0}
        for row in group:
            join=row['join'];flagged=join['verdict']=='not_checked' or gap_verdict(join,margin,min_inlier)[0]!='clear'
            if row['error_m']>=.25 or row['error_deg']>=8:out['wrong']+=1;out['caught' if flagged else 'missed']+=1
            elif row['error_m']<.1 and row['error_deg']<2:out['right']+=1;out['false_flags']+=flagged
            else:out['off']+=1;out['off_flagged']+=flagged
        return out
    keys=sorted({(r['kind'],r['gap_s']) for r in rows})
    out={f'{kind}, {gap:g} s':count([r for r in rows if (r['kind'],r['gap_s'])==(kind,gap)]) for kind,gap in keys}
    for moved,name in ((False,'stood'),(True,'pushed on')):
        group=[r for r in rows if r['moved']==moved]
        if group:out[f'all, cart {name} in the gap']=count(group)
    if rows:
        out['all']=count(rows)
        for name,values in (('check s',[r['join']['check_s'] for r in rows]),('build s',[r['build_s'] for r in rows])):
            out[f'{name} p50/max']=[round(float(np.median(values)),1),round(float(max(values)),1)]
    return out


def pose_error(estimate,truth):
    return float(np.linalg.norm(estimate[:3,3]-truth[:3,3])),float(np.degrees(Rotation.from_matrix(truth[:3,:3].T@estimate[:3,:3]).magnitude()))


def run_seed(seed,trials,levels,symmetric=False,log=print):
    size,boxes=make_room(seed,symmetric);index=TwinSearchIndex(commission(seed,size,boxes));rows=[]
    for trial in range(trials):
        level=levels[trial%len(levels)];rng=np.random.default_rng([seed,trial,13])
        truth=station_pose(rng,size,boxes)
        cloud,up=scan_at(rng,truth,size,changed_clutter(rng,size,boxes,truth[:3,3],level))
        started=time.perf_counter();result=global_relocalize(cloud,index,up);seconds=time.perf_counter()-started
        best=result['candidates'][0] if result['candidates'] else None
        metres,degrees=pose_error(best['pose'],truth) if best else (float('nan'),float('nan'))
        row={'seed':seed,'trial':trial,'level':level,'symmetric':symmetric,'accepted':result['accepted'],'error_m':metres,'error_deg':degrees,
             'inlier':best['inlier'] if best else 0.,'score':result.get('score'),'second':result.get('second_score'),'seconds':seconds,'reason':result.get('reason')}
        rows.append(row)
        log(f"SYNTHETIC seed {seed} trial {trial:2d} {level:6s} {'ACCEPT' if row['accepted'] else 'refuse'} {metres:6.3f} m {degrees:6.2f} deg "
            f"inlier {row['inlier']:.2f} score {row['score']} second {row['second']} {seconds:.1f} s {row['reason'] or ''}")
    return rows


def offset_prior(truth,metres,heading,yaw):
    prior=truth.copy();prior[:3,3]+=metres*np.array([np.cos(heading),np.sin(heading),0])
    prior[:3,:3]=Rotation.from_euler('z',yaw,degrees=True).as_matrix()@truth[:3,:3]
    return prior


def run_real(path,first,last,log=print):
    """REAL scans, no ground truth: the only reference is that the rig stood still where the twin was built.
    Every start goes through the pipeline's own decision, including its comparison with the whole-twin search."""
    data=np.load(path,allow_pickle=False);floor=data['floor_transform'];station=data['station']
    raw=transform_points(inverse(floor),data['twin_points']);evidence=TwinEvidence(raw);reference=prepare_reference(raw,.12)
    index=TwinSearchIndex(data['twin_points'])
    groups=[name for name in data.files if name.startswith(('cloud_','other_'))][first:last]
    offsets={'prior=station':(0,0,0)}
    for heading,name in ((0,'+x'),(np.pi,'-x'),(np.pi/2,'+y'),(-np.pi/2,'-y')):
        offsets[f'0.3 m {name} +10 deg']=(.3,heading,10);offsets[f'0.95 m {name} -18 deg']=(.95,heading,-18)
    for name in groups:
        lab=name.startswith('cloud');i=name.split('_')[1];cloud=np.asarray(data[name],float);label=f"REAL {'lab' if lab else 'OTHER PLACE'} group {i}"
        imu=[type('S',(),{'gyro':row[1:4],'accel':row[4:7]}) for row in data[('imu_' if lab else 'otherimu_')+i]]
        found,report,poses=parked_global_search(cloud,imu,data['imu_to_lidar'],floor,index)
        away='' if found is None else 'from station %.3f m %.2f deg'%pose_error(found,station)
        log(f"{label} search {'ACCEPT' if report['accepted'] else 'refuse'} score {report.get('score')} second {report.get('second_score')} "
            f"{report['elapsed_s']:.1f} s {away} {report.get('reason') or ''}")
        scan,rays=scan_and_rays(usable_returns(cloud));rivals=[(float(np.subtract(*evidence.score(scan,rays,q))),q) for q in poses]
        for offset,values in offsets.items():
            if not lab and offset!='prior=station':continue
            began=time.perf_counter();fits=parked_fits(cloud,reference,evidence,offset_prior(station,*values));pose,reason,rival=parked_decision(fits,rivals)
            best=fits[0] if fits else {'inlier':0,'violation':0}
            where='' if pose is None else 'from station %.3f m %.2f deg'%pose_error(pose,station)
            log(f"{label} {offset:20s} {'ACCEPT' if pose is not None else 'refuse'} inlier {best['inlier']:.3f} see-through {best['violation']:.3f} "
                f"rival {rival} {time.perf_counter()-began:.1f} s {where} {reason or ''}")


BANDS=((0.,.3),(.3,.6),(.6,1.))


def run_starts(seed,maps,per_band,log=print):
    """Parked starts through the pipeline's own decision. maps: 'one' (twin from one parked station, which is also the
    prior, and the cart re-parked in a distance band around it) or '14' (14 stations; the prior is off the truth)."""
    size,boxes=make_room(seed);start=station_pose(np.random.default_rng([seed,3]),size,boxes)
    points=commission_station(seed,size,boxes,start) if maps=='one' else commission(seed,size,boxes)
    index=TwinSearchIndex(points);evidence=TwinEvidence(points);reference=prepare_reference(points,.12);rows=[]
    for band,(low,high) in enumerate(BANDS):
        for trial in range(per_band):
            rng=np.random.default_rng([seed,band,trial,29 if maps=='one' else 31])
            for _ in range(100):
                distance=rng.uniform(low,high);heading=rng.uniform(-np.pi,np.pi);yaw=rng.uniform(-20,20)
                if maps=='one':
                    truth=offset_prior(start,distance,heading,yaw);prior=start;x=truth[:2,3]
                    inside=((x>boxes[:,:2]-.2)&(x<boxes[:,3:5]+.2)).all(1)&(boxes[:,2]<.4)
                    if (x>.3).all() and (x<size[:2]-.3).all() and not inside.any():break
                else:
                    truth=station_pose(rng,size,boxes);prior=offset_prior(truth,distance,heading,yaw);break
            else:continue
            level=('none','normal','heavy')[trial%3]
            cloud,up=scan_at(rng,truth,size,changed_clutter(rng,size,boxes,truth[:3,3],level))
            began=time.perf_counter();fits=parked_fits(cloud,reference,evidence,prior);rivals=[]
            if parked_decision(fits,margin=0.,min_inlier=.3)[0] is not None:  # the loosest setting a table may use
                found=global_relocalize(cloud,index,up);scan,rays=scan_and_rays(usable_returns(cloud))
                rivals=[(float(np.subtract(*evidence.score(scan,rays,c['pose']))),c['pose']) for c in found['candidates']]
            keep=('score','inlier','violation','correction_m','correction_deg')
            rows.append({'seed':seed,'maps':maps,'band':band,'level':level,'seconds':time.perf_counter()-began,'truth':truth.tolist(),
                'fits':[{**{k:f[k] for k in keep},'pose':f['pose'].tolist()} for f in fits[:4]],'rivals':[(s,p.tolist()) for s,p in rivals[:8]]})
    return rows


def decide(row,margin,min_inlier):
    """'right', 'refused' or 'wrong' for one recorded start."""
    fits=[{**f,'pose':np.array(f['pose'])} for f in row['fits']]
    pose,_,_=parked_decision(fits,[(s,np.array(p)) for s,p in row['rivals']],margin,min_inlier)
    if pose is None:return 'refused'
    metres,degrees=pose_error(pose,np.array(row['truth']))
    return 'right' if metres<.1 and degrees<1 else 'wrong'


def starts_table(rows,margin=PARKED_MARGIN,min_inlier=PARKED_MIN_INLIER):
    out={}
    for maps in sorted({r['maps'] for r in rows}):
        for band,(low,high) in enumerate(BANDS):
            group=[r for r in rows if r['maps']==maps and r['band']==band]
            if not group:continue
            verdicts=[decide(r,margin,min_inlier) for r in group]
            out[f'{maps}-station map, {low:g}-{high:g} m']={'starts':len(group),**{v:verdicts.count(v) for v in ('right','refused','wrong')}}
    return out


def table(rows):
    """Counts per (room kind, seed) and in total."""
    def count(group):
        accepted=[r for r in group if r['accepted']]
        fine=sum(r['error_m']<.1 and r['error_deg']<1 for r in accepted);coarse=sum(r['error_m']<2 and r['error_deg']<5 for r in accepted)
        best_right=sum(r['error_m']<.1 and r['error_deg']<1 for r in group)
        return {'trials':len(group),'ok_10cm_1deg':fine,'ok_2m_5deg':coarse,'refused':len(group)-len(accepted),
                'wrong_accepts':len(accepted)-fine,'wrong_beyond_2m_5deg':len(accepted)-coarse,'best_candidate_right':best_right}
    keys=sorted({(r['symmetric'],r['seed']) for r in rows})
    out={f"{'symmetric ' if s else ''}seed {seed}":count([r for r in rows if (r['symmetric'],r['seed'])==(s,seed)]) for s,seed in keys}
    for symmetric,name in ((False,'all asymmetric'),(True,'all symmetric')):
        group=[r for r in rows if r['symmetric']==symmetric]
        if group:out[name]=count(group)
    if rows:
        seconds=[r['seconds'] for r in rows];out['seconds p50/max']=[round(float(np.median(seconds)),2),round(float(max(seconds)),2)]
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--seeds',type=int,nargs='+',default=[100]);parser.add_argument('--trials',type=int,default=10)
    parser.add_argument('--levels',nargs='+',choices=CLUTTER,default=['none','normal','normal','heavy'])
    parser.add_argument('--starts',choices=('one','14'));parser.add_argument('--per-band',type=int,default=10);parser.add_argument('--starts-table',nargs='+')
    parser.add_argument('--margin',type=float);parser.add_argument('--min-inlier',type=float)
    parser.add_argument('--gaps',action='store_true');parser.add_argument('--kinds',nargs='+',choices=KINDS,default=list(KINDS))
    parser.add_argument('--gap-lengths',type=float,nargs='+',default=[1.,3.,10.]);parser.add_argument('--gaps-table',nargs='+')
    parser.add_argument('--real');parser.add_argument('--groups',type=int,nargs=2,default=(0,99))
    parser.add_argument('--symmetric',action='store_true');parser.add_argument('--out');parser.add_argument('--merge',nargs='+')
    args=parser.parse_args()
    if args.real:return run_real(args.real,*args.groups)
    if args.gaps or args.gaps_table:
        rows=[]
        if args.gaps:
            for seed in args.seeds:
                for kind in args.kinds:
                    for gap in args.gap_lengths:
                        for moved in (False,True):
                            rows.append(run_gap_trial(seed,kind,gap,moved));print('ROW '+json.dumps({**rows[-1],'synthetic':True}),flush=True)
        else:  # the ROW lines of earlier runs, decided again with these thresholds
            rows=[json.loads(line[4:]) for path in args.gaps_table for line in Path(path).read_text(encoding='utf-8',errors='replace').splitlines() if line.startswith('ROW ')]
        for name,value in gap_table(rows,args.margin,args.min_inlier).items():print(f'SYNTHETIC {name}: {value}')
        return
    if args.margin is None:args.margin=PARKED_MARGIN
    if args.min_inlier is None:args.min_inlier=PARKED_MIN_INLIER
    if args.starts or args.starts_table:
        if args.starts:rows=[r for seed in args.seeds for r in run_starts(seed,args.starts,args.per_band)]
        else:rows=[r for path in args.starts_table for r in json.loads(Path(path).read_text(encoding='utf-8'))['rows']]
        for name,value in starts_table(rows,args.margin,args.min_inlier).items():print(f'SYNTHETIC {name}: {value}')
        seconds=[r['seconds'] for r in rows];print(f'SYNTHETIC start seconds p50/max {np.median(seconds):.1f}/{max(seconds):.1f}')
        if args.out:Path(args.out).write_text(json.dumps({'synthetic':True,'rows':rows}),encoding='utf-8')
        return
    if args.merge:rows=[r for path in args.merge for r in json.loads(Path(path).read_text(encoding='utf-8'))['rows']]
    else:rows=[r for seed in args.seeds for r in run_seed(seed,args.trials,args.levels,args.symmetric)]
    summary=table(rows)
    for name,value in summary.items():print(f'SYNTHETIC {name}: {value}')
    if args.out:Path(args.out).write_text(json.dumps({'synthetic':True,'summary':summary,'rows':rows},indent=1),encoding='utf-8')


if __name__=='__main__':main()
