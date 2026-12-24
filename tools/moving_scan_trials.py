"""How far a moving commissioning scan may be pushed: turn rate, LiDAR height and seat tilt against the built path.
All trials are SYNTHETIC: a rigid cart in a room of boxes, no vibration, no wheel slip, no camera.
They rank conditions; they do not predict the error in the lab.
The IMU is ideal, or with --imu-error has the ASSUMED errors in IMU_ERROR (not measured on the L2).

    python tools/moving_scan_trials.py --seeds 300 301 302 --out a.jsonl
    python tools/moving_scan_trials.py --table a.jsonl b.jsonl

The cart stands, drives legs of about 1.2 m at 0.35 m/s, stops 2 s at every corner and turns on the spot at the given
peak rate until it is back at the start. The real builder makes the twin. Reported per scan: the largest and the final
position error against the truth, measured from the first pose, and whether the builder finished.
Seeds below 300 were used for other trials; report seeds 300 and above only.
"""
import argparse,json,sys,time
from pathlib import Path
import numpy as np
from scipy.spatial.transform import Rotation

sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.path.insert(0,str(Path(__file__).resolve().parent))
from core.se3_math import inverse
from relocalization_trials import SCAN_S,make_room,open_floor,pose_error,sweep

CONDITIONS={'slow turns':(30.,.09,0.),'limit':(60.,.09,0.),'5 Nov turns':(109.,.09,0.),'raised':(30.,.20,0.),
    'raised, tilted':(30.,.20,15.),'raised, tilted, fast':(109.,.20,15.)}  # peak deg/s, LiDAR height m, seat tilt deg
SPEED=.35;STOP_S=2.
IMU_ERROR={'gyro_bias_dps':.3,'gyro_scale':.01,'gyro_noise_dps':.2,'accel_bias':.05,'accel_noise':.05,'late_s':.02}  # assumed


def smooth(u):
    """Fraction covered and its rate and second derivative at u in 0..1: starts and ends at rest."""
    return u*u*(3-2*u),6*u*(1-u),6-12*u


def corners(rng,size,boxes,height,leg=1.2):
    """A square loop whose sides stay clear of furniture (the start corner is repeated at the end), and its first heading."""
    for _ in range(6000):
        start=np.array([rng.uniform(.5,size[0]-.5),rng.uniform(.5,size[1]-.5),height]);heading=rng.uniform(-np.pi,np.pi);points=[start]
        for k in range(4):points.append(points[-1]+leg*np.array([np.cos(heading+k*np.pi/2),np.sin(heading+k*np.pi/2),0]))
        if all(open_floor(a+(b-a)*s,size,boxes) for a,b in zip(points,points[1:]) for s in np.linspace(0,1,8)):return points,heading
    raise RuntimeError('no open loop in this room')


def path(points,heading,peak,laps=1):
    """state(t) -> (position, yaw, yaw rate, acceleration) and the duration. Turns of 90 deg peak at `peak` deg/s."""
    drive=float(np.linalg.norm(points[1]-points[0]))*1.5/SPEED;turn=1.5*90/peak;parts=[];t=0.
    def add(seconds,a,b,yaw0,yaw1):
        nonlocal t
        parts.append((t,seconds,a,b,yaw0,yaw1));t+=seconds
    add(3.,points[0],points[0],heading,heading)
    points=[*points[:4]*laps,points[0]]
    for k in range(4*laps):
        yaw=heading+k*np.pi/2;add(drive,points[k],points[k+1],yaw,yaw);add(STOP_S,points[k+1],points[k+1],yaw,yaw)
        add(turn,points[k+1],points[k+1],yaw,yaw+np.pi/2);add(STOP_S,points[k+1],points[k+1],yaw+np.pi/2,yaw+np.pi/2)
    starts=np.array([p[0] for p in parts])
    def state(at):
        begin,seconds,a,b,yaw0,yaw1=parts[max(0,int(np.searchsorted(starts,at,side='right'))-1)]
        s,v,acceleration=smooth(float(np.clip((at-begin)/seconds,0,1)))
        return a+(b-a)*s,yaw0+(yaw1-yaw0)*s,(yaw1-yaw0)*v/seconds,(b-a)*acceleration/seconds**2
    return state,t


def recording(seed,peak,height,tilt,points=5200,sweeps=4,imu_error=None,scene=None,laps=1,leg=1.2):
    """(frames, true LiDAR pose at each scan's end). The tilt leans the sensor forward about its own y axis.
    scene: (size, boxes, state, seconds) instead of the square loop in a furnished room."""
    from core.contracts import IMUSample,MultiModalSensorFrame
    rng=np.random.default_rng([seed,int(peak),int(height*100),int(tilt),57])
    if scene is None:size,boxes=make_room(seed);state,seconds=path(*corners(np.random.default_rng([seed,58]),size,boxes,height,leg),peak,laps)
    else:size,boxes,state,seconds=scene
    seat=Rotation.from_euler('y',tilt,degrees=True)
    def pose(t):
        position,yaw,rate,acceleration=state(t);T=np.eye(4);T[:3,:3]=(Rotation.from_euler('z',yaw)*seat).as_matrix();T[:3,3]=position
        return T,T[:3,:3].T@[0,0,rate],T[:3,:3].T@(acceleration+[0,0,9.80665])
    e={**dict.fromkeys(IMU_ERROR,0.),**(imu_error or {})};side=rng.choice((-1.,1.),6)  # which way each axis is biased
    def sample(t):
        _,gyro,accel=pose(max(0.,t-e['late_s']))  # a late stamp: what is reported for t happened late_s earlier
        gyro=gyro*(1+e['gyro_scale'])+np.radians(side[:3]*e['gyro_bias_dps']+rng.normal(0,1,3)*e['gyro_noise_dps'])
        return IMUSample(t,gyro,accel+side[3:]*e['accel_bias']+rng.normal(0,1,3)*e['accel_noise'])
    frames=[];truth=[];n=4*sweeps
    for index in range(int(seconds/SCAN_S)):
        start=index*SCAN_S;parts=[]
        for k in range(n):
            offset=(k+.5)*SCAN_S/n;T,_,_=pose(start+offset);cloud=sweep(rng,T[:3,3],T[:3,:3],size,boxes,points//4)
            parts.append(np.c_[cloud,np.ones((len(cloud),3)),np.full(len(cloud),offset)])
        imu=tuple(sample(t) for t in np.linspace(start,start+SCAN_S,34))
        frames.append(MultiModalSensorFrame(index,start,np.concatenate(parts),imu,sensor_pose_world=pose(0)[0],
            sweep_duration=SCAN_S,diagnostics={'pose_prior_valid':False,'segment_start':False,'synthetic':True}))
        truth.append(pose(start+SCAN_S)[0])
    return frames,truth


def path_errors(poses,truth):
    """Error of every pose against the truth once the first poses are laid on each other: (metres, degrees) arrays."""
    fix=truth[0]@inverse(poses[0]);return np.array([pose_error(fix@p,t) for p,t in zip(poses,truth)]).T


def run_trial(seed,condition,imu_error=None,refine=False,laps=1,leg=1.2):
    from slam_and_twin.change_report import map_bend
    from slam_and_twin.static_twin_builder import StaticTwinBuilder
    peak,height,tilt=CONDITIONS[condition];frames,truth=recording(seed,peak,height,tilt,imu_error=imu_error,laps=laps,leg=leg);row={'seed':seed,'condition':condition,'scans':len(frames),'imu_error':bool(imu_error),'refine':refine,'laps':laps,'leg':leg}
    builder=StaticTwinBuilder(.10,poisson_depth=5,budgets={'max_in_memory_frames':4000,'max_in_memory_bytes':1024**3})
    builder.path_refine=refine;builder.declared_lidar_height=height;began=time.perf_counter()
    try:builder.build(frames)
    except (ValueError,RuntimeError) as error:return {**row,'built':False,'reason':str(error)[:160]}
    metres,degrees=path_errors(builder.poses,truth);bend=map_bend(lambda k:builder.prepared_frames[k].lidar_points,builder.poses)
    row.update(correction=builder.report['commissioning'].get('path_refine'),bent=bend['bent'],bend_m=bend['worst_m'],bend_deg=bend['worst_deg'])
    return {**row,'built':True,'max_m':float(metres.max()),'final_m':float(metres[-1]),'max_deg':float(degrees.max()),'build_s':time.perf_counter()-began}


def table(rows):
    """Per condition: scans built, and of those how many stayed within 10 cm and 2 deg, with the median and worst error."""
    out={}
    for name in CONDITIONS:
        group=[r for r in rows if r['condition']==name];built=[r for r in group if r['built']]
        if not group:continue
        out[name]={'scans':len(group),'built':len(built),'good':sum(r['max_m']<.1 and r['max_deg']<2 for r in built)}
        if built:out[name].update(max_m_median=round(float(np.median([r['max_m'] for r in built])),3),max_m_worst=round(max(r['max_m'] for r in built),3),
            max_deg_worst=round(max(r['max_deg'] for r in built),2),final_m_median=round(float(np.median([r['final_m'] for r in built])),3))
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seeds',type=int,nargs='+',default=[]);p.add_argument('--conditions',nargs='+',choices=list(CONDITIONS),default=list(CONDITIONS))
    p.add_argument('--imu-error',action='store_true',help='use the assumed errors in IMU_ERROR')
    p.add_argument('--refine',action='store_true',help='correct the whole path after the last scan, as hotspot_build.yaml does')
    p.add_argument('--laps',type=int,default=1);p.add_argument('--leg',type=float,default=1.2,help='m, side of the square loop')
    p.add_argument('--out',type=Path);p.add_argument('--table',type=Path,nargs='+');a=p.parse_args()
    rows=[json.loads(line) for file in a.table or [] for line in file.read_text(encoding='utf-8').splitlines()]
    for seed in a.seeds:
        for condition in a.conditions:
            row=run_trial(seed,condition,IMU_ERROR if a.imu_error else None,a.refine,a.laps,a.leg);rows.append(row);print(json.dumps(row),flush=True)
            if a.out:
                with a.out.open('a',encoding='utf-8') as f:f.write(json.dumps(row)+'\n')
    print('SYNTHETIC');[print(f'{name}: {values}') for name,values in table(rows).items()]


if __name__=='__main__':main()
