"""SYNTHETIC scenes for the tracking evaluation: a parked upright LiDAR, a furnished room and walking people, with ground truth.

Everything here is generated; nothing is a measurement of a real room or a real person. The sensor follows what the
repo records about the Unitree L2 rig: 83.6 ms sweeps of ~5200 returns (about 12 a second, reports/hardware/pi), only
above its horizon (elevation 0-90 deg), 9.0 cm above the floor (reports/lab). Directions are drawn uniformly in azimuth
and elevation per sweep (as tools/relocalization_trials.py does), not from the L2's real non-repetitive pattern.
A walker is two leg cylinders that stride, a torso cylinder and a head sphere; every return is ray cast against the
walkers where they are at that return's own time, so people occlude each other and the room behind them.

Coordinates are the LiDAR frame: LiDAR at the origin, z up, floor at z = -LIDAR_HEIGHT. Body and box heights are given
above the floor.
"""
from __future__ import annotations
from dataclasses import dataclass,field
from pathlib import Path
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from core.contracts import IMUSample,MultiModalSensorFrame,SensorCapabilities  # noqa: E402
from tools.relocalization_trials import box,cast  # noqa: E402

LIDAR_HEIGHT=.09;SWEEP_SECONDS=.0836;SWEEP_POINTS=5200;RANGE_SIGMA=.008;RANGE_CLIP=.02;START_TIME=10.
CASES=('one','crossing','stand_then_move','occlusion','leave_reenter','four','dropped','empty')
EXTRA_CASES=('one_smooth',)  # reported beside CASES, never pooled with them
TURN_SECONDS=.8  # one_smooth: a change of velocity is spread evenly over this time (a U-turn at 1.3 m/s: 3.3 m/s^2)
ZONE=(1.3,4.6,-2.3,2.3)  # x0,x1,y0,y1 of the open floor the walkers use; furniture stays outside it


@dataclass
class Walker:
    identifier: int
    keys: np.ndarray                       # (k,3): time since the first sweep [s], x, y
    height: float=1.7
    radius: float=.2
    absent: tuple=()                       # (from, to) intervals in which the person is out of the room

    def position(self,times):
        t=np.asarray(times,float);return np.stack([np.interp(t,self.keys[:,0],self.keys[:,1]),np.interp(t,self.keys[:,0],self.keys[:,2])],-1)

    def present(self,times):
        t=np.asarray(times,float);out=np.ones(t.shape,bool)
        for start,end in self.absent:out&=~((t>=start)&(t<end))
        return out

    def parts(self,times):
        """(cylinders [(centres (n,2), radius, z0, z1)], head (centres (n,3), radius)) at the given times."""
        t=np.asarray(times,float);centre=self.position(t);step=self.position(t+.1)-self.position(t-.1)
        speed=np.linalg.norm(step,axis=-1,keepdims=True)/.2
        ahead=np.where(speed>.05,step/np.maximum(speed*.2,1e-9),np.array([1.,0.]));side=ahead[...,::-1]*np.array([-1.,1.])
        # Stride: the feet swing fore and aft with the distance walked (one cycle per 1.4 m), nothing when standing.
        travelled=np.interp(t,self.keys[:,0],np.r_[0,np.cumsum(np.linalg.norm(np.diff(self.keys[:,1:],axis=0),axis=1))])
        swing=(.22*np.sin(2*np.pi*travelled/1.4)*np.clip(speed[...,0],0,1))[...,None]
        scale=self.height/1.7;hip=.85*scale;shoulder=1.5*scale
        cylinders=[(centre+sign*(.1*side+swing*ahead),.07,0.,hip) for sign in (1.,-1.)]+[(centre,self.radius,hip,shoulder)]
        head=np.concatenate([centre,np.full(t.shape+(1,),1.64*scale-LIDAR_HEIGHT)],-1)
        return cylinders,(head,.11*scale)


def cast_cylinder(directions,centres,radius,z0,z1):
    """Range to a finite upright cylinder (side and bottom cap) from the origin, one centre per ray; z0, z1 above the floor."""
    d=directions[:,:2];a=np.einsum('ij,ij->i',d,d);b=np.einsum('ij,ij->i',d,centres);c=np.einsum('ij,ij->i',centres,centres)-radius**2
    disc=b*b-a*c;z0=z0-LIDAR_HEIGHT;z1=z1-LIDAR_HEIGHT
    with np.errstate(invalid='ignore',divide='ignore'):
        side=(b-np.sqrt(np.maximum(disc,0)))/np.maximum(a,1e-12);z=side*directions[:,2]
        side=np.where((disc>=0)&(side>.05)&(z>=z0)&(z<=z1),side,np.inf)
        cap=z0/np.where(np.abs(directions[:,2])<1e-9,1e-9,directions[:,2])
        cap=np.where((cap>.05)&(np.linalg.norm(cap[:,None]*d-centres,axis=1)<=radius),cap,np.inf)
    return np.minimum(side,cap)


def cast_sphere(directions,centres,radius):
    b=np.einsum('ij,ij->i',directions,centres);disc=b*b-np.einsum('ij,ij->i',centres,centres)+radius**2
    hit=b-np.sqrt(np.maximum(disc,0));return np.where((disc>=0)&(hit>.05),hit,np.inf)


@dataclass
class Scene:
    case: str
    seed: int
    duration: float
    bounds: tuple                          # x0,x1,y0,y1,ceiling height above the floor
    boxes: np.ndarray                      # (n,6) x0,y0,z0,x1,y1,z1 (x, y in the LiDAR frame, z above the floor)
    walkers: list=field(default_factory=list)
    dropped: tuple=()                      # sweep indices that never reach the pipeline

    @property
    def sweep_count(self):return int(round(self.duration/SWEEP_SECONDS))

    def sweep_indices(self):
        gone=set(self.dropped);return [i for i in range(self.sweep_count) if i not in gone]

    def times(self,index,count=SWEEP_POINTS):return index*SWEEP_SECONDS+np.arange(count)*(SWEEP_SECONDS/count)

    def scan(self,index,rng,count=SWEEP_POINTS,walkers=True):
        """(points (n,3) LiDAR frame, walker id of each return or 0, time offset of each return within the sweep)."""
        azimuth=rng.uniform(-np.pi,np.pi,count);elevation=rng.uniform(0,np.pi/2,count)
        d=np.c_[np.cos(elevation)*np.cos(azimuth),np.cos(elevation)*np.sin(azimuth),np.sin(elevation)]
        x0,x1,y0,y1,top=self.bounds;origin=np.array([-x0,-y0,LIDAR_HEIGHT])
        shifted=self.boxes+np.array([-x0,-y0,0,-x0,-y0,0])
        ranges=cast(origin,d,np.array([x1-x0,y1-y0,top]),shifted);owner=np.zeros(count,int);times=self.times(index,count)
        for w in self.walkers if walkers else ():
            cylinders,(head,head_radius)=w.parts(times)
            hit=cast_sphere(d,head,head_radius)
            for centres,radius,z0,z1 in cylinders:hit=np.minimum(hit,cast_cylinder(d,centres,radius,z0,z1))
            closer=(hit<ranges)&w.present(times);ranges=np.where(closer,hit,ranges);owner[closer]=w.identifier
        ranges=ranges+np.clip(rng.normal(0,RANGE_SIGMA,count),-RANGE_CLIP,RANGE_CLIP);keep=ranges>.05
        return d[keep]*ranges[keep,None],owner[keep],(times-index*SWEEP_SECONDS)[keep]

    def truth(self,index):
        """Walkers in the room at the END of the sweep (the time the pipeline stamps it): [(id, x, y)] LiDAR frame."""
        end=(index+1)*SWEEP_SECONDS
        return [(w.identifier,*map(float,w.position(end))) for w in self.walkers if bool(w.present(end))]


def make_frame(points,offsets,index):
    """A raw parked sweep as a recording holds it (LiDAR-only, still IMU at about 251 Hz)."""
    t0=START_TIME+index*SWEEP_SECONDS;n=len(points)
    imu=tuple(IMUSample(float(t),np.zeros(3),np.array([0.,0.,9.80665])) for t in np.linspace(t0,t0+SWEEP_SECONDS,22))
    cloud=np.c_[points,np.full(n,.5),np.ones(n),np.ones(n),offsets].astype(np.float32)
    return MultiModalSensorFrame(index,t0,cloud,imu,sweep_duration=SWEEP_SECONDS,
        capabilities=SensorCapabilities('synthetic-l2',False,True,True,False),diagnostics={'synthetic':True})


def _room(seed,cabinet):
    """Bounds and furniture of one seeded room. The open floor (ZONE), the door passage and the LiDAR's surroundings stay
    clear; with cabinet=True a 1.8 m cabinet stands between the LiDAR and the far side of the open floor."""
    rng=np.random.default_rng([seed,11])
    bounds=(-rng.uniform(2.6,3.4),rng.uniform(5.6,6.4),-rng.uniform(3.4,3.8),rng.uniform(3.4,3.8),rng.uniform(2.7,3.3))
    x0,x1,y0,y1,_=bounds;boxes=[]
    keep_clear=[(ZONE[0]-.6,ZONE[1]+.6,ZONE[2]-.6,ZONE[3]+.6),(2.3,3.7,ZONE[3],y1),(-.7,ZONE[0],-.9,.9)]
    while len(boxes)<9:
        sx,sy,sz=rng.uniform(.3,1.4),rng.uniform(.3,.9),rng.uniform(.4,2.)
        x=rng.uniform(x0+sx/2,x1-sx/2);y=rng.uniform(y0+sy/2,y1-sy/2);side=rng.integers(3)
        if side==0:x=x0+sx/2 if rng.random()<.5 else x1-sx/2
        elif side==1:y=y0+sy/2 if rng.random()<.5 else y1-sy/2
        if any(x+sx/2>a and x-sx/2<b and y+sy/2>c and y-sy/2<d for a,b,c,d in keep_clear):continue
        boxes.append(box(x,y,0,sx,sy,sz))
    if cabinet:boxes.append(box(2.,rng.uniform(-.2,.2),0,.4,rng.uniform(.6,1.1),1.8))
    return bounds,np.array(boxes)


def _walk(rng,start,duration,speed,begin=0.,zone=ZONE):
    """Keyframes of a walk at a constant speed through random points of the zone, from begin until past duration."""
    keys=[(0.,*start)]
    if begin>0:keys.append((begin,*start))
    t,p=begin,np.array(start,float)
    while t<duration+.5:
        q=np.array([rng.uniform(zone[0],zone[1]),rng.uniform(zone[2],zone[3])]);length=float(np.linalg.norm(q-p))
        if length<1.2:continue
        t+=length/speed;p=q;keys.append((t,*p))
    return np.array(keys)


def _smooth(keys,seconds=TURN_SECONDS,step=.02):
    """The same walk with every change of velocity spread evenly over `seconds`: a centred moving average of the position."""
    half=int(round(seconds/2/step));t=np.arange(-half,int(np.ceil(keys[-1,0]/step))+half+1)*step
    ones=np.ones(2*half+1)/(2*half+1);path=[np.convolve(np.interp(t,keys[:,0],keys[:,k]),ones,'valid') for k in (1,2)]
    return np.c_[t[half:-half],path[0],path[1]]


def case_index(case):return (CASES+EXTRA_CASES).index(case)


def _point(rng,zone=ZONE):return (rng.uniform(zone[0],zone[1]),rng.uniform(zone[2],zone[3]))


def _closest(walkers,duration):
    t=np.arange(0,duration,.05)
    return min((float(np.linalg.norm(a.position(t)-b.position(t),axis=1).min()) for i,a in enumerate(walkers) for b in walkers[i+1:]),default=np.inf)


def _person(rng,identifier,keys,absent=()):return Walker(identifier,keys,float(rng.uniform(1.55,1.85)),float(rng.uniform(.17,.22)),absent)


def make_scene(case,seed):
    """The seeded scene of a case; the room depends on the seed (and on the cabinet of the occlusion case) only."""
    if case=='one_smooth':
        scene=make_scene('one',seed);scene.case=case;walker=scene.walkers[0];walker.keys=_smooth(walker.keys);return scene
    if case not in CASES:raise ValueError(f'Unknown case {case}')
    rng=np.random.default_rng([seed,13,CASES.index(case)]);bounds,boxes=_room(seed,case=='occlusion')
    walkers=[];dropped=();duration={'one':20.,'crossing':10.,'stand_then_move':18.,'occlusion':16.,'leave_reenter':20.,'four':18.,'dropped':18.,'empty':20.}[case]
    speed=lambda:float(rng.uniform(.6,1.3))
    if case=='one':walkers=[_person(rng,1,_walk(rng,_point(rng),duration,speed()))]
    elif case=='crossing':
        # Two straight paths that cross; rejected until the bodies pass each other without touching, but closely.
        while True:
            x=rng.uniform(1.8,4.2,4);y=rng.uniform(1.8,2.3);v=rng.uniform(.7,1.2,2);lead=rng.uniform(0,1.2)
            a=np.array([x[0],-y]);b=np.array([x[1],y]);c=np.array([x[2],y]);d=np.array([x[3],-y])
            la=np.linalg.norm(b-a);lc=np.linalg.norm(d-c)
            walkers=[_person(rng,1,np.array([(0,*a),(la/v[0],*b),(duration+1,*b)])),
                     _person(rng,2,np.array([(0,*c),(lead,*c),(lead+lc/v[1],*d),(duration+1,*d)]))]
            if .45<=_closest(walkers,duration)<=.8 and (x[0]-x[2])*(x[1]-x[3])<0:break
    elif case=='stand_then_move':
        walkers=[_person(rng,1,_walk(rng,_point(rng),duration,speed(),begin=float(rng.uniform(7,9))))]
    elif case=='occlusion':
        # Back and forth behind the cabinet.
        x=rng.uniform(3.2,4.4);v=speed();y=2.1;keys=[(0.,x,-y)];t=0.;side=1
        while t<duration+.5:t+=2*y/v;keys.append((t,x,side*y));side=-side
        walkers=[_person(rng,1,np.array(keys))]
    elif case=='leave_reenter':
        # Out through a door in the far side wall, away for some seconds, back in through it.
        door=np.array([rng.uniform(2.7,3.3),bounds[3]-.35]);start=np.array(_point(rng));back=np.array(_point(rng));v=speed()
        out=float(rng.uniform(3,5));gone=out+np.linalg.norm(door-start)/v;away=float(rng.uniform(3,6));back_at=gone+away
        keys=[(0.,*start),(out,*start),(gone,*door),(back_at,*door),(back_at+np.linalg.norm(back-door)/v,*back)]
        tail=_walk(rng,back,max(duration-keys[-1][0],1.),v)
        keys+=[(keys[-1][0]+row[0],row[1],row[2]) for row in tail[1:]]
        walkers=[_person(rng,1,np.array(keys),absent=((float(gone),float(back_at)),))]
    elif case in ('four','dropped'):
        count=4 if case=='four' else 2
        # Four people share the floor by quarters that overlap by 0.7 m (four free walks over all of it would collide).
        x0,x1,y0,y1=ZONE;mx,my=(x0+x1)/2,(y0+y1)/2
        quarters=[(a,b,c,d) for a,b in ((x0,mx+.35),(mx-.35,x1)) for c,d in ((y0,my+.35),(my-.35,y1))]
        for i in range(count):
            zone=quarters[i] if count==4 else ZONE
            for _ in range(1000):
                candidate=_person(rng,i+1,_walk(rng,_point(rng,zone),duration,speed(),zone=zone))
                if _closest(walkers+[candidate],duration)>=.45:break
            else:raise ValueError(f'No non-touching walks for {case} seed {seed}')
            walkers.append(candidate)
    scene=Scene(case,seed,duration,bounds,boxes,walkers)
    if case=='dropped':
        n=scene.sweep_count;gone=set(np.flatnonzero(rng.random(n)<.25).tolist())
        for seconds in (.6,1.5):  # two holes in the capture: shorter and longer than the tracker's 1 s memory
            first=int(rng.integers(n//6,n-int(seconds/SWEEP_SECONDS)-4));gone|=set(range(first,first+int(round(seconds/SWEEP_SECONDS))))
        scene.dropped=tuple(sorted(int(i) for i in gone))
    return scene
