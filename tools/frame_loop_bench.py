"""Per-frame time of LabPipeline.process on recorded sweeps, as a parked LiDAR-only live run sees them, without sensors or service.

    <.venv-gpu python> tools/frame_loop_bench.py --recording %USERPROFILE%/aethertwin_rec/self_mask_parked \
        --twin %USERPROFILE%/aethertwin_twin_static --frames 150 --stages --out run.json [--root <other checkout>] [--load]

A replayed recording on this laptop, NOT a live run: no transport, web server or browser. --encoder adds the service's real
scene-encoder thread; --load adds a thread that decodes the same camera images and builds the same frames at the sensor
rate (12 Hz), a stand-in for the receiver. The frames are read from disk before the clock starts.
- Every second sweep is processed and the IMU of the skipped one is merged in, like the newest-sweep policy on 5 Nov 2026.
- --stages times the inner functions and synchronises the GPU at their borders; off, nothing extra runs in the frame.
- --root runs another checkout of the repository with this same script: old and new are compared by alternating it.
- "digest" hashes what the frame reports (voxels, colours, flow, tracks, risk, pose). Equal digests mean equal results.
"""
from __future__ import annotations
import argparse,hashlib,json,os,sys,tempfile,threading,time
from dataclasses import replace
from pathlib import Path


def parse(argv=None):
    home=Path(os.environ.get('USERPROFILE',str(Path.home())));p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--recording',type=Path,default=home/'aethertwin_rec/self_mask_parked');p.add_argument('--twin',type=Path,default=home/'aethertwin_twin_static')
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--config',default='config/profiles/hotspot.yaml')
    p.add_argument('--frames',type=int,default=150);p.add_argument('--warm',type=int,default=15,help='first frames left out of the statistics (reported apart)')
    p.add_argument('--every',type=int,default=2);p.add_argument('--pace',type=float,default=0.,help='seconds between frame starts, 0 = back to back')
    p.add_argument('--device',default='cuda');p.add_argument('--threads',type=int,default=4);p.add_argument('--stages',action='store_true');p.add_argument('--load',action='store_true')
    p.add_argument('--encoder',action='store_true',help='publish every state to the real scene-encoder thread, as the service does')
    p.add_argument('--set',action='append',default=[],help='section.key=json value');p.add_argument('--out',type=Path);return p.parse_args(argv)


def sweeps(path,every):
    """Every n-th recorded sweep with all IMU samples since the previous one (BufferedAcquisition does this live)."""
    from ingestion.recorder_replayer import ReplaySource
    held={}
    for index,frame in enumerate(ReplaySource(path)):
        held.update({s.timestamp:s for s in frame.imu_samples})
        if index%every:continue
        yield replace(frame,imu_samples=tuple(held[t] for t in sorted(held)))
        end=frame.timestamp+frame.sweep_duration;held={t:s for t,s in held.items() if t>=end-.02}


class Stages:
    """Inclusive times of inner functions. The GPU is synchronised before each clock read, so its work is booked where it was started."""
    def __init__(self,torch):self.torch=torch;self.now={};self.rows=[]
    def sync(self):
        if self.torch.cuda.is_available():self.torch.cuda.synchronize()
    def wrap(self,owner,name,label):
        if not hasattr(owner,name):return
        inner=getattr(owner,name)
        def timed(*a,**k):
            self.sync();began=time.perf_counter()
            try:return inner(*a,**k)
            finally:self.sync();self.now[label]=self.now.get(label,0.)+1000*(time.perf_counter()-began)
        setattr(owner,name,timed)
    def frame(self):self.rows.append(self.now);self.now={}


def instrument(stages,pipeline):
    import core.pipeline as cp,perception_ml.inference_engine as ie
    for owner,name,label in ((pipeline.occupancy,'voxelize_and_update','occ.update'),(pipeline.occupancy,'_apply_evidence','occ.evidence'),
        (pipeline.occupancy,'_observed_values','occ.observed'),(pipeline.occupancy,'prune_expired','occ.prune'),(pipeline.occupancy,'query','prep.occupancy_query'),
        (cp,'fuse_frame','loc.fuse_frame'),(cp,'evolve_frame','loc.evolve_frame'),
        (ie,'prepare_frame','perc.prepare'),(ie,'project_camera','prep.project_camera'),(ie,'voxel_features','prep.voxel_features'),
        (ie,'build_spatial_index_pack','prep.spatial_index'),(ie,'eigen_descriptors','prep.eigen'),(pipeline.inference.model.camera,'forward','prep.camera_cnn'),
        (pipeline.inference,'_forward','perc.model'),(pipeline.inference,'infer','perc.infer'),(cp,'detections_from_prediction','perc.detections'),
        (pipeline.diff,'distances','prep.twin_distance'),(pipeline.diff,'foreground_mask','det.foreground'),(cp,'cluster_points','det.cluster'),
        (pipeline.tracker,'update','perc.tracker'),(pipeline.risk,'evaluate','perc.risk_evaluate'),(pipeline.heatmap,'update','perc.heatmap'),
        (cp,'TwinMasterFrameState','after.state')):stages.wrap(owner,name,label)
    from slam_and_twin.imu_deskew import ContinuousTimeIMUDeskewer as D
    stages.wrap(D,'deskew_frame','loc.deskew_frame');stages.wrap(D,'deskew_sweep','loc.deskew_sweep');stages.wrap(D,'correct_state','loc.correct_state')


def receiver_load(frame,stop):
    """Stand-in for the live receiver: decode one camera image and build one frame per sweep, on its own thread."""
    import cv2,numpy as np,zlib
    depth=zlib.compress((np.asarray(frame.depth)*1000).astype('<u2').tobytes(),1) if frame.depth is not None else None
    ok,color=cv2.imencode('.jpg',np.asarray(frame.rgb)) if frame.rgb is not None else (False,None);shape=None if frame.depth is None else frame.depth.shape
    from core.contracts import IMUSample
    def run():
        due=time.perf_counter()
        while not stop.is_set():
            fields={'imu_samples':tuple(IMUSample(s.timestamp,np.array(s.gyro),np.array(s.accel)) for s in frame.imu_samples)}
            if ok:fields.update(rgb=cv2.imdecode(color,cv2.IMREAD_COLOR),depth=np.frombuffer(zlib.decompress(depth),'<u2').reshape(shape).astype(np.float32)*.001)
            for _ in range(3):replace(frame,**fields)  # the driver, the synchroniser and the acquisition queue each rebuild it
            due+=.0836;time.sleep(max(0.,due-time.perf_counter()))
    thread=threading.Thread(target=run,name='receiver-load',daemon=True);thread.start();return thread


def digest(state,h):
    import numpy as np
    for value in (state.sensor_pose_world,state.voxel_centers,state.voxel_colors,state.voxel_flow_vectors,state.floor_risk_values,state.traffic_heatmap_2d):h.update(np.ascontiguousarray(value).tobytes())
    for e in state.entities:
        h.update(repr((e.track_id,int(e.semantic_class),e.state_kind)).encode())
        for value in (e.position,e.velocity,e.class_probs,e.obb_corners,e.covariance):h.update(np.ascontiguousarray(value).tobytes())


def main(argv=None):
    a=parse(argv);root=a.root.resolve();sys.path[:0]=[str(root)]
    os.environ.setdefault('OMP_NUM_THREADS',str(a.threads));os.environ.setdefault('MKL_NUM_THREADS',str(a.threads))
    import numpy as np,psutil,torch
    import itertools
    torch.set_num_threads(a.threads)
    from core.configuration import load_config
    from core.pipeline import LabPipeline,load_commissioned_assets
    from core.resources import freeze_startup_heap
    cfg=load_config(root/a.config);cfg.update(input_mode='live',device=a.device)
    for item in a.set:
        path,value=item.split('=',1);section,key=path.split('.');cfg[section][key]=json.loads(value)
    twin,static,grid=load_commissioned_assets(a.twin)
    cfg['planning'].update(start=None,goal=None,bounds=[v for pair in zip(grid.origin,grid.upper) for v in pair]);cfg.setdefault('geofences',[])
    cfg['live'].update(parked=True,capture_bringup=True,parked_relocalize=True);prior=np.asarray(twin.poses[-1])
    hub=None;stages=Stages(torch) if a.stages else None;ms=[];modules=[];shas=[];h=hashlib.sha256();stop=threading.Event();wall=[]
    with tempfile.TemporaryDirectory(prefix='aethertwin-bench-') as cache:
        cfg['mapping']['runtime_cache_root']=cache;pipeline=LabPipeline(cfg,root/cfg['perception']['checkpoint'],twin,static,grid,False)
        try:
            freeze_startup_heap()
            if stages:instrument(stages,pipeline)
            frames=list(itertools.islice(sweeps(a.recording,a.every),a.frames))
            if a.encoder:
                from command_center.service import SceneHub
                hub=SceneHub(cfg['mapping']['voxel_size']).start()
            due=time.perf_counter()
            for index,frame in enumerate(frames):
                frame=replace(frame,sensor_pose_world=prior,calibration=None)
                if index==0 and a.load:receiver_load(frame,stop)
                time.sleep(max(0.,due-time.perf_counter()));due=max(due,time.perf_counter())+a.pace
                began=time.perf_counter();state=pipeline.process(frame);wall.append(1000*(time.perf_counter()-began))
                if hub is not None:hub.publish(state)
                ms.append(state.diagnostics['processing_ms']);modules.append(dict(state.diagnostics['module_ms']));digest(state,h);shas.append(h.hexdigest()[:12])
                if stages:stages.frame()
            parked=pipeline._parked_localization
        finally:
            stop.set()
            if hub is not None:hub.close()
            pipeline.close()
    def stats(v):v=np.asarray(v,float);return {'p50':round(float(np.percentile(v,50)),2),'p95':round(float(np.percentile(v,95)),2),'max':round(float(v.max()),2)}
    keys=list(modules[-1]);result={'kind':'replayed recording on a shared laptop, NOT a live run','root':root.name,'recording':a.recording.name,'twin':a.twin.name,'device':a.device,
        'frames':len(ms),'warm':a.warm,'every':a.every,'pace_s':a.pace,'load':a.load,'encoder':a.encoder,'synchronised_stages':a.stages,'set':a.set,'free_ram_mb':round(psutil.virtual_memory().available/2**20),
        'rss_mb':round(psutil.Process().memory_info().rss/2**20),'other_cpu_percent':psutil.cpu_percent(.3),
        'frame_ms':stats(ms[a.warm:]),'call_ms':stats(wall[a.warm:]),'module_ms':{k:stats([m[k] for m in modules[a.warm:]]) for k in keys},
        'first_frames':[{'ms':round(x),**{k:round(v,1) for k,v in m.items()}} for x,m in zip(ms[:a.warm],modules[:a.warm])],
        'slowest':[{'frame':int(i),'ms':round(ms[i]),**{k:round(v,1) for k,v in modules[i].items()}} for i in np.argsort(-np.asarray(ms))[:5]],
        'parked':None if parked is None else {k:parked.get(k) for k in ('accepted','fitness','elapsed_s')},'digest':shas[-1],'digest_first_20':shas[min(19,len(shas)-1)]}
    if stages:
        labels=sorted({k for row in stages.rows for k in row});result['stage_ms']={k:stats([row.get(k,0.) for row in stages.rows[a.warm:]]) for k in labels}
    if a.out:a.out.write_text(json.dumps(result,indent=1),encoding='utf-8')
    print(json.dumps(result,indent=1));return 0


if __name__=='__main__':raise SystemExit(main())
