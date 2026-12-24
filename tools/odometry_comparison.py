"""The project's map builder against open-source LiDAR odometry on the same sweeps (reports/odometry/README.md).

    python tools/odometry_comparison.py --check --odometry-python <venv>/Scripts/python.exe
    python tools/odometry_comparison.py --seeds 200 201 --out tune.jsonl --odometry-python ...   # SYNTHETIC loops
    python tools/odometry_comparison.py --recording %USERPROFILE%/aethertwin_rec/synthetic_mobile_60s --work C:/new_folder --out r.jsonl
    python tools/odometry_comparison.py --table a.jsonl b.jsonl

Methods: builder (StaticTwinBuilder, four sweeps per scan, sees the whole recording), rko-lio (LiDAR and IMU) and
kiss-icp (LiDAR only). The last two are optional and are in no lock file of this project. Install them from PyPI into an
environment of their own and name its Python with --odometry-python:

    py -3.12 -m venv C:/somewhere/venv-odometry
    C:/somewhere/venv-odometry/Scripts/python.exe -m pip install rko-lio==0.4.3 kiss-icp==1.3.0

Every method gets the same returns with the same times and the same IMU samples. A pose is that of the LiDAR at the END of
a sweep. Errors count from the first scored pose, as in moving_scan_trials.py. Settings were chosen on seeds below 300
only; report seeds 300 and above. A recording without ground_truth.npz gets no error, only the figures of unscored().
This file is also the worker in the other environment, so its top level imports nothing but numpy.
"""
import argparse,importlib.util,json,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tools'))
PACKAGES={'rko-lio':'rko_lio','kiss-icp':'kiss_icp'};METHODS=('builder',*PACKAGES)
GROUP=4            # sweeps per builder scan; every method is scored at the ends of these groups
LOST_M=.5          # a path that is ever this far off counts as lost
CLOCK0=1000.       # seconds added to all times: rko-lio takes a time of zero for "no scan yet"
# 'shipped' is the package's own default. 'indoor' was chosen on seeds 200, 201 and 202; it FAILS on real parked L2 data (reports/odometry/README.md).
SETTINGS={'rko-lio':{'shipped':{},'indoor':{'voxel_size':.15,'min_range':.6,'max_range':30.}},
    'kiss-icp':{'shipped':{},'indoor':{'voxel_size':.25,'min_range':.6,'max_range':30.}}}


class MissingPackage(RuntimeError):pass


# ---- one input for every method -------------------------------------------------------------------------------------

def pack(points,times,starts,ends,imu,imu_to_lidar=None,truth=None,truth_at=None):
    """Sweeps as flat arrays. points/times: one array per sweep, times absolute (s). imu: (t, gyro xyz, accel xyz) rows."""
    imu=np.asarray(imu,float);_,first=np.unique(imu[:,0],return_index=True)
    data={'points':np.concatenate([p[:,:3] for p in points]),'times':np.concatenate(times).astype(np.float64),
        'first':np.r_[0,np.cumsum([len(p) for p in points])],'starts':np.asarray(starts,float),'ends':np.asarray(ends,float),
        'imu':imu[first],'imu_to_lidar':np.eye(4) if imu_to_lidar is None else np.asarray(imu_to_lidar,float)}
    if truth is not None:data.update(truth=np.asarray(truth,float),truth_at=np.asarray(truth_at,int))
    return data


def imu_rows(frames):return [(s.timestamp,*s.gyro,*s.accel) for f in frames for s in f.imu_samples]


CORRIDOR='bare corridor';CORRIDOR_TURN=60.;CORRIDOR_M=6.


def corridor(seed,height=.09):
    """A corridor of 30 m without furniture: stand, drive 6 m along its middle part, stop, turn round on the spot, stop."""
    from moving_scan_trials import SPEED,STOP_S,smooth
    rng=np.random.default_rng([seed,61]);size=np.array([30.,rng.uniform(1.8,2.6),rng.uniform(2.5,3.)]);way=rng.choice((-1.,1.))
    start=np.array([15-way*CORRIDOR_M/2,size[1]*rng.uniform(.4,.6),height]);move=np.array([way*CORRIDOR_M,0,0]);yaw=0. if way>0 else np.pi
    drive=CORRIDOR_M*1.5/SPEED;turn=1.5*180/CORRIDOR_TURN;begin=3.+drive+STOP_S
    def state(t):
        s,v,a=smooth(float(np.clip((t-3.)/drive,0,1)));r,w,_=smooth(float(np.clip((t-begin)/turn,0,1)))
        return start+move*s,yaw+np.pi*r,np.pi*w/turn,move*a/drive**2*(0<=t-3.<=drive)
    return size,np.zeros((0,6)),state,begin+turn+STOP_S


def trial(seed,condition,imu_error):
    """(scans, truth, LiDAR height) of one SYNTHETIC run."""
    from moving_scan_trials import CONDITIONS,recording
    if condition==CORRIDOR:return *recording(seed,CORRIDOR_TURN,.09,0.,imu_error=imu_error,scene=corridor(seed)),.09
    return *recording(seed,*CONDITIONS[condition],imu_error=imu_error),CONDITIONS[condition][1]


def split_scans(frames,truth):
    """The loops of moving_scan_trials.py come as scans of GROUP sweeps: the same returns, one sweep at a time."""
    points=[];times=[];starts=[];ends=[]
    for f in frames:
        length=f.sweep_duration/GROUP;at=f.lidar_points[:,6];which=np.minimum((at/length).astype(int),GROUP-1)
        for k in range(GROUP):
            points.append(f.lidar_points[which==k]);times.append(f.timestamp+at[which==k])
            starts.append(f.timestamp+k*length);ends.append(f.timestamp+(k+1)*length)
    return pack(points,times,starts,ends,imu_rows(frames),frames[0].imu_to_lidar,truth,np.arange(len(frames))*GROUP+GROUP-1)


def lidar_only(frame):
    from dataclasses import replace
    return replace(frame,rgb=None,depth=None,calibration=None,painted_features=None,gemini_rgbd_cloud=None)


def load_recording(path):
    """A recording as sweeps, with the truth beside it if there is one."""
    from ingestion.recorder_replayer import ReplaySource
    points=[];times=[];starts=[];ends=[];imu=[];extrinsic=None
    for f in ReplaySource(path):
        points.append(f.lidar_points[:,:3].copy());times.append(f.timestamp+f.lidar_points[:,6].astype(float));starts.append(f.timestamp)
        ends.append(f.timestamp+f.sweep_duration);imu+=imu_rows([f]);extrinsic=f.imu_to_lidar
    truth=None;file=Path(path)/'ground_truth.npz'
    if file.exists():
        with np.load(file) as z:truth=z['poses_sweep_end']
    return pack(points,times,starts,ends,imu,extrinsic,truth,None if truth is None else np.arange(len(truth)))


def scans(data,merge):
    """(points, times, start, end, index of the last sweep) for each group of `merge` consecutive sweeps."""
    n=len(data['starts'])
    for a in range(0,n,merge):
        b=min(a+merge,n);part=slice(data['first'][a],data['first'][b])
        yield data['points'][part],data['times'][part],data['starts'][a],data['ends'][b-1],b-1


# ---- the external packages (these run in their own environment) -----------------------------------------------------

def run_rko(data,settings):
    from rko_lio.config import LIOConfig
    from rko_lio.lio import LIO
    settings=dict(settings);merge=settings.pop('merge',1);lio=LIO(LIOConfig(**{'initialization_phase':True,**settings}))
    ns=lambda t:np.round((np.asarray(t)-data['starts'][0]+CLOCK0)*1e9).astype(np.int64)
    imu=data['imu'];stamps=ns(imu[:,0]);fed=0;poses=[];at=[];dropped=0
    for points,times,start,end,last in scans(data,merge):
        while fed<len(imu) and stamps[fed]<=ns(end):
            lio.add_imu_measurement(imu[fed,4:7],imu[fed,1:4],int(stamps[fed]),data['imu_to_lidar']);fed+=1
        try:lio.register_scan(points,ns(times),start_time_ns=int(min(ns(start),ns(times).min())),end_time_ns=int(max(ns(end),ns(times).max())))
        except Exception as error:
            if type(error).__name__!='InputError':raise
            dropped+=1
        poses.append(np.array(lio.pose()));at.append(last)
    return poses,at,dropped


def run_kiss(data,settings):
    from kiss_icp.config import KISSConfig
    from kiss_icp.kiss_icp import KissICP
    settings=dict(settings);merge=settings.pop('merge',1);config=KISSConfig();config.registration.max_num_threads=1
    config.data.max_range=settings.pop('max_range',config.data.max_range);config.data.min_range=settings.pop('min_range',config.data.min_range)
    config.mapping.voxel_size=settings.pop('voxel_size',config.data.max_range/100)
    for key in ('initial_threshold','min_motion_th'):
        if key in settings:setattr(config.adaptive_threshold,key,settings.pop(key))
    if settings:raise ValueError(f'unknown kiss-icp settings: {sorted(settings)}')
    odometry=KissICP(config);poses=[];at=[]
    for points,times,_,_,last in scans(data,merge):
        odometry.register_frame(points.astype(np.float64),times-times.min());poses.append(np.array(odometry.last_pose));at.append(last)
    return poses,at,0


def work(method,source,target,settings):
    """In the other environment: run one package on one input file."""
    with np.load(source) as z:data={k:z[k] for k in z.files}
    began=time.perf_counter()
    try:poses,at,dropped=(run_rko if method=='rko-lio' else run_kiss)(data,settings);reason=''
    except Exception as error:poses,at,dropped,reason=[],[],0,f'{type(error).__name__}: {error}'[:200]
    np.savez(target,poses=np.array(poses).reshape(-1,4,4),at=np.array(at,int),dropped=dropped,seconds=time.perf_counter()-began,reason=reason)


def require(method,python):
    """Raise MissingPackage, with what to install, unless `python` can import the package."""
    module=PACKAGES[method]
    if python is None:found=importlib.util.find_spec(module) is not None
    else:
        try:found=subprocess.run([str(python),'-c',f'import {module}'],capture_output=True).returncode==0
        except OSError:found=False
    if not found:
        raise MissingPackage(f'{method} is not installed in {python or sys.executable}. It is optional and not in this project\'s lock files: '
            f'make a separate environment, "pip install {method}" there, and pass its Python with --odometry-python.')


def run_external(method,data,settings,python=None):
    require(method,python)
    with tempfile.TemporaryDirectory() as folder:
        source=Path(folder)/'in.npz';target=Path(folder)/'out.npz';np.savez(source,**data)
        done=subprocess.run([str(python or sys.executable),str(Path(__file__).resolve()),'--worker',method,str(source),str(target),json.dumps(settings)],capture_output=True,text=True)
        if not target.exists():return {'poses':[],'at':np.empty(0,int),'seconds':0.,'dropped':0,'reason':f'worker ended with code {done.returncode}: {done.stderr[-160:]}'}
        with np.load(target) as z:return {'poses':list(z['poses']),'at':z['at'],'seconds':float(z['seconds']),'dropped':int(z['dropped']),'reason':str(z['reason'])}


# ---- the project's builder ------------------------------------------------------------------------------------------

def run_builder(scan_frames,at,storage=None,accel_bias=None,gravity_up=None,height=.09,voxel=.10,depth=5):
    """Poses at the end of each scan. The time is that of the whole build, meshes included."""
    from slam_and_twin.static_twin_builder import StaticTwinBuilder
    budgets=None if storage else {'max_in_memory_frames':400,'max_in_memory_bytes':1024**3};reason=''
    builder=StaticTwinBuilder(voxel,poisson_depth=depth,storage_path=storage,budgets=budgets,accel_bias=accel_bias)
    builder.declared_lidar_height=height;builder.gravity_up=gravity_up;began=time.perf_counter()
    try:builder.build(scan_frames)
    except (ValueError,RuntimeError) as error:reason=f'{type(error).__name__}: {error}'[:200]
    seconds=time.perf_counter()-began;poses=[] if reason else list(builder.poses)
    if storage:builder.close()
    return {'poses':poses,'at':np.asarray(at(len(poses)) if callable(at) else at,int),'seconds':seconds,'dropped':0,'reason':reason,
        'weak_scans':None if reason else len(builder.report['commissioning']['weak_direction_scans'])}


def build_recording(path,storage):
    """As `main.py --mode build-twin --config config/profiles/hotspot_build.yaml --lidar-height 0.09`, without the camera."""
    from ingestion.recorder_replayer import ReplaySource
    from ingestion.sweep_merge import merge_sweeps
    from slam_and_twin.imu_static_init import resolve_auto_bias
    ends=[];count=0
    def merged(stream):
        nonlocal count
        for scan in merge_sweeps(stream,GROUP):count+=scan.diagnostics.get('merged_sweeps',1);ends.append(count-1);yield scan
    bias,report,stream=resolve_auto_bias(lidar_only(f) for f in ReplaySource(path))
    return run_builder(merged(stream),lambda n:ends[:n],storage,bias,report.get('gravity_up_world'),voxel=.08,depth=7)


# ---- figures --------------------------------------------------------------------------------------------------------

def common(result,sweeps):
    """(poses, sweep indices) at the ends of the builder's scans, the instants every method is scored at."""
    wanted=set(range(GROUP-1,sweeps,GROUP))|{sweeps-1}  # a short last group ends with the last sweep
    keep=[i for i,k in enumerate(result['at']) if int(k) in wanted]
    return [np.asarray(result['poses'][i]) for i in keep],[int(result['at'][i]) for i in keep]


def fingerprint(data):
    """The same for two runs only if they were given the same input (rounded: machines differ in the last digits)."""
    return f"{len(data['points'])}/{len(data['imu'])}/{np.abs(data['points']).mean(dtype=np.float64):.7f}/{np.abs(data['imu'][:,1:]).mean():.7f}"


def score(result,data):
    """Errors against the truth, or the reason there are none."""
    n=len(data['starts']);row={'sweeps':n,'ms_per_sweep':1000*result['seconds']/n,'dropped':result['dropped'],'finished':not result['reason'],
        **({'weak_scans':result['weak_scans']} if result.get('weak_scans') is not None else {})}
    if result['reason']:return {**row,'reason':result['reason']}
    from moving_scan_trials import path_errors
    truth={int(k):T for k,T in zip(data['truth_at'],data['truth'])};poses,at=common(result,n);pairs=[(p,truth[k]) for p,k in zip(poses,at) if k in truth]
    if not all(np.isfinite(p).all() for p,_ in pairs):return {**row,'finished':False,'reason':'a pose is not finite'}
    metres,degrees=path_errors([p for p,_ in pairs],[t for _,t in pairs])
    return {**row,'poses':len(pairs),'max_m':float(metres.max()),'final_m':float(metres[-1]),'max_deg':float(degrees.max()),'final_deg':float(degrees[-1]),'lost':bool(metres.max()>LOST_M)}


def turn_within_sweep(data,index,times):
    """Rotation of the LiDAR at each time relative to the sweep's end, from the gyro (bias: mean of the first second)."""
    from scipy.spatial.transform import Rotation
    imu=data['imu'];end=data['ends'][index];still=imu[imu[:,0]<imu[0,0]+1.]
    near=imu[(imu[:,0]>data['starts'][index]-.02)&(imu[:,0]<end+.02)];rate=(near[:,1:4].mean(0)-still[:,1:4].mean(0))@data['imu_to_lidar'][:3,:3].T
    return Rotation.from_rotvec((np.asarray(times)-end)[:,None]*rate)


def place(poses,at,data,min_range=.6,every=5):
    """The last sweep of each group, straightened with the gyro (the same for every method), at the method's poses."""
    out=[]
    for pose,k in zip(poses,at):
        part=slice(data['first'][k],data['first'][k+1]);p=data['points'][part];t=data['times'][part];far=np.linalg.norm(p,axis=1)>min_range
        out.append((turn_within_sweep(data,k,t[far]).apply(p[far])@pose[:3,:3].T+pose[:3,3])[::every])
    return np.concatenate(out)


def sharpness(points,radius=.15,least=8,seed=0,count=20000):
    """Median thickness of the map in cm: the smallest standard deviation of the returns around a return. Smaller is sharper.
    Returns with fewer than `least` neighbours are left out; `supported` says how many had enough."""
    from scipy.spatial import cKDTree
    centre=points[np.random.default_rng(seed).choice(len(points),min(count,len(points)),replace=False)]
    near=cKDTree(points).query_ball_point(centre,radius,workers=1);thick=[np.sqrt(max(np.linalg.eigvalsh(np.cov(points[i].T))[0],0)) for i in near if len(i)>=least]
    return {'thickness_cm':float(100*np.median(thick)) if thick else None,'supported':len(thick)/len(centre)}


def unscored(result,data,still_s):
    """Figures that need no truth. None of them is an accuracy."""
    n=len(data['starts']);poses,at=common(result,n);p=np.array([T[:3,3] for T in poses]);first=poses[0]
    still=[i for i,k in enumerate(at) if data['ends'][k]-data['starts'][0]<still_s]
    turned=first[:3,:3].T@poses[-1][:3,:3];angle=np.degrees(np.arccos(np.clip((np.trace(turned)-1)/2,-1,1)))
    return {'start_to_end_m':float(np.linalg.norm(p[-1]-p[0])),'start_to_end_deg':float(angle),'path_m':float(np.linalg.norm(np.diff(p,axis=0),axis=1).sum()),
        'largest_step_m':float(np.linalg.norm(np.diff(p,axis=0),axis=1).max()),'parked_wander_m':float(np.linalg.norm(p[still]-p[0],axis=1).max()) if still else None,
        **sharpness(place(poses,at,data))}


# ---- is a pose what we think it is? ---------------------------------------------------------------------------------

WRONG={'accelerometer sign':lambda d:{**d,'imu':d['imu']*[1,1,1,1,-1,-1,-1]},'gyro sign':lambda d:{**d,'imu':d['imu']*[1,-1,-1,-1,1,1,1]},
    'extrinsic inverted':lambda d:{**d,'imu_to_lidar':np.linalg.inv(d['imu_to_lidar'])},
    'times reversed in a sweep':lambda d:{**d,'times':np.concatenate([a+b-d['times'][i:j] for a,b,i,j in zip(d['starts'],d['ends'],d['first'],d['first'][1:])])}}


def turned_imu(data,degrees=(20.,-35.,90.),lever=(.03,-.05,.02)):
    """The same motion as seen by an IMU mounted elsewhere on the rig. data must have its IMU at the LiDAR."""
    from scipy.spatial.transform import Rotation
    T=np.eye(4);T[:3,:3]=Rotation.from_euler('xyz',degrees,degrees=True).as_matrix();T[:3,3]=lever
    t,w,a=data['imu'][:,0],data['imu'][:,1:4],data['imu'][:,4:7];alpha=np.gradient(w,t,axis=0)
    a=a+np.cross(alpha,T[:3,3])+np.cross(w,np.cross(w,T[:3,3]));return {**data,'imu':np.c_[t,w@T[:3,:3],a@T[:3,:3]],'imu_to_lidar':T}


def check(python,name='indoor',seed=200):
    """A slow and a fast loop of a tilted LiDAR with an ideal IMU mounted askew, then the same with one convention broken."""
    from moving_scan_trials import CONDITIONS,recording
    rows=[]
    for condition in ('raised','raised, tilted, fast'):
        frames,truth=recording(seed,*CONDITIONS[condition]);data=turned_imu(split_scans(frames,truth))
        cases={'as intended':data,**({k:f(data) for k,f in WRONG.items()} if 'fast' in condition else {})}
        for method in PACKAGES:
            for case,given in cases.items():
                if method=='kiss-icp' and case in list(WRONG)[:3]:continue  # it never sees the IMU
                row={'check':case,'condition':condition,'method':method,**score(run_external(method,given,SETTINGS[method][name],python),given)};rows.append(row);print(json.dumps(row),flush=True)
    return rows


# ---- runs and table -------------------------------------------------------------------------------------------------

def table(rows):
    """One line per source, method and settings: runs, finished, lost, good (never over 10 cm or 2 deg) and the errors."""
    groups={}
    for r in rows:
        if 'max_m' in r or 'reason' in r:groups.setdefault((r.get('condition') or r.get('recording') or r.get('check'),r['method'],r.get('settings','')),[]).append(r)
    out=[]
    for (source,method,settings),group in groups.items():
        done=[r for r in group if r['finished']];kept=[r for r in done if not r['lost']];line={'source':source,'method':method,'settings':settings,'runs':len(group),
            'failed':len(group)-len(done),'lost':len(done)-len(kept),'good':sum(r['max_m']<.1 and r['max_deg']<2 for r in done)}
        if done:
            line.update(ms_per_sweep=round(float(np.median([r['ms_per_sweep'] for r in done])),1))
            for key in ('max_m','final_m','max_deg','final_deg'):
                values=[r[key] for r in done];line[key]=(round(float(np.median(values)),3),round(max(values),3))
        out.append(line)
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--seeds',type=int,nargs='+',default=[]);p.add_argument('--conditions',nargs='+');p.add_argument('--ideal-imu',action='store_true',help='loops without the assumed IMU errors')
    p.add_argument('--recording',type=Path);p.add_argument('--still',type=float,default=25.,help='seconds at the start of the recording in which the cart is known to stand')
    p.add_argument('--methods',nargs='+',choices=METHODS,default=list(METHODS));p.add_argument('--settings',nargs='+',default=['shipped','indoor'])
    p.add_argument('--set',nargs='+',default=[],metavar='KEY=VALUE',help='try these settings on top (tuning)');p.add_argument('--check',action='store_true')
    p.add_argument('--odometry-python',type=Path);p.add_argument('--work',type=Path,help='new folder for the build of a recording and the paths');p.add_argument('--out',type=Path)
    p.add_argument('--table',type=Path,nargs='+');p.add_argument('--worker',nargs=4,help=argparse.SUPPRESS);a=p.parse_args()
    if a.worker:return work(a.worker[0],a.worker[1],a.worker[2],json.loads(a.worker[3]))
    if a.table:
        for line in table([json.loads(l) for f in a.table for l in f.read_text(encoding='utf-8').splitlines()]):print(json.dumps(line))
        return
    extra={k:json.loads(v) for k,v in (item.split('=',1) for item in a.set)};external=[m for m in a.methods if m!='builder']
    try:
        for method in external if not a.check else PACKAGES:require(method,a.odometry_python)
    except MissingPackage as error:sys.exit(str(error))
    rows=[]
    def note(row):
        rows.append(row);print(json.dumps(row),flush=True)
        if a.out:
            with a.out.open('a',encoding='utf-8') as f:f.write(json.dumps(row)+'\n')
    if a.check:
        for row in check(a.odometry_python):rows.append(row)
        if a.out:a.out.write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
    variants=lambda method:[(name,{**SETTINGS[method][name],**extra}) for name in a.settings]
    if a.seeds:
        from moving_scan_trials import CONDITIONS,IMU_ERROR
        for seed in a.seeds:
            for condition in a.conditions or (*CONDITIONS,CORRIDOR):
                frames,truth,height=trial(seed,condition,None if a.ideal_imu else IMU_ERROR);data=split_scans(frames,truth)
                base={'synthetic':True,'seed':seed,'condition':condition,'imu_error':not a.ideal_imu,'input':fingerprint(data)}
                if 'builder' in a.methods:note({**base,'method':'builder',**score(run_builder(frames,data['truth_at'],height=height),data)})
                for method in external:
                    for name,settings in variants(method):note({**base,'method':method,'settings':name,**({'set':extra} if extra else {}),**score(run_external(method,data,settings,a.odometry_python),data)})
    if a.recording:
        if a.work is None:sys.exit('--recording needs --work, a new folder')
        a.work.mkdir(parents=True,exist_ok=False);data=load_recording(a.recording);base={'synthetic':'truth' in data,'recording':a.recording.name}
        def report(method,name,result):
            row={**base,'method':method,**({'settings':name} if name else {}),**({'set':extra} if extra else {})}
            if 'truth' in data or result['reason']:row.update(score(result,data))
            else:row.update(sweeps=len(data['starts']),ms_per_sweep=1000*result['seconds']/len(data['starts']),dropped=result['dropped'],finished=True)
            if not result['reason']:
                np.savez(a.work/f'path_{method}_{name}.npz',poses=np.array(result['poses']),at=result['at']);row.update(unscored(result,data,a.still))
            note(row)
        if 'truth' in data:note({**base,'method':'truth',**unscored({'poses':data['truth'],'at':data['truth_at']},data,a.still)})
        for method in external:
            for name,settings in variants(method):report(method,name,run_external(method,data,settings,a.odometry_python))
        if 'builder' in a.methods:report('builder','',build_recording(a.recording,a.work/'build'))
    if a.seeds:print('SYNTHETIC')
    for line in table(rows):print(json.dumps(line))


if __name__=='__main__':main()
