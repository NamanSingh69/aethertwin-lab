"""SYNTHETIC tracking trials: generated walkers with known positions through the real parked LabPipeline.

Every number this tool prints or writes is SYNTHETIC (tools/synthetic_walkers.py); it says nothing about real people
or a real room.

    python tools/tracking_trials.py --seeds 100 101 --out trials.json
    python tools/tracking_trials.py --cases one crossing --seeds 100 --out s.json
    python tools/tracking_trials.py --merge a.json b.json --out all.json      # one report from split runs

Each (case, seed) builds a twin from sweeps of the empty room with the real commissioning build (hotspot_build.yaml,
tape LiDAR height), then feeds every sweep of the scene to the real parked, LiDAR-only LabPipeline that a parked
replay uses (hotspot_parked_fast.yaml). Scores are of the published tracks against the walkers' true x, y
(tools/mot_scoring.py), per mode:

  end_to_end            tracks the pipeline publishes as HUMAN_PEDESTRIAN (classifier, clustering, tracker).
  end_to_end_any_class  every published track, whatever its class: detection and tracking without the class.
  given_segmentation    TRACKER-ONLY: which voxels are a walker comes from the ground truth; the pipeline's own novelty
                        filter, clustering and box fit (detections_from_prediction) and a second instance of its tracker
                        run on them. No scene flow, no appearance embedding.
  ideal_detections      CONTROL for the tracker and this harness, not a sensor result: one detection per seen walker at
                        the true position plus noise of exactly the size the tracker assumes (position_noise).
  *_established_first   the same input to a tracker with tracking.established_first on (opt-in, off by default).
  *_stable_people       the same input to a tracker with tracking.stable_people on (opt-in, off by default).
"""
from __future__ import annotations
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
import time
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from core.contracts import SemanticClass  # noqa: E402
from tools import mot_scoring as mot  # noqa: E402
from tools import synthetic_walkers as sw  # noqa: E402

MODES=('end_to_end','end_to_end_any_class','given_segmentation','ideal_detections',
    'end_to_end_established_first','given_segmentation_established_first','ideal_detections_established_first',
    'end_to_end_stable_people','given_segmentation_stable_people','ideal_detections_stable_people')
PERSON=int(SemanticClass.HUMAN_PEDESTRIAN);STATIC=int(SemanticClass.STATIC_STRUCTURE)
CONFIG='config/profiles/hotspot_parked_fast.yaml';BUILD_CONFIG='config/profiles/hotspot_build.yaml'
COMMISSIONING_SWEEPS=40;VISIBLE_RETURNS=5
SPREAD=('recall','mota','idf1','position_error_median_m','false_tracks_per_min')
LIMITS=['SYNTHETIC: generated rooms, walkers, ray casting and noise. No real person, room or sensor was measured.',
    'Walkers are cylinders and a sphere with a simple stride: no arms, bags, chairs, sitting, bending or touching; '
    'they walk straight segments and turn at once.',
    'Ray directions are uniform in azimuth and elevation, not the L2 pattern; no intensity, reflectivity, dropouts, '
    'multi-returns, glass or timing jitter.',
    'The room is the same as when the twin was built (no moved furniture) and the rig never moves, so phantom tracks '
    'from a changed room do not appear here.',
    'The classifier checkpoint (assets/checkpoints/synthetic.pt) was trained on simulator people made of a cylinder and a '
    'sphere, much like these walkers, so its person labels here are optimistic. It was trained with a camera and gets '
    'LiDAR only, as an uncalibrated rig does. End-to-end scores say nothing about how real people would be classed.',
    'Every sweep is processed; a live run processes the latest sweep and drops older ones when it is slower than the sensor.']


def commission(scene,path,log=lambda message:None):
    """Twin of the scene's room without its walkers, by the real commissioning build."""
    from core.configuration import load_config
    from core.pipeline import build_commissioned_assets
    cfg=load_config(ROOT/BUILD_CONFIG);cfg['device']='cpu';cfg['mapping']['lidar_height_m']=sw.LIDAR_HEIGHT
    rng=np.random.default_rng([scene.seed,17])
    def frames():
        for i in range(COMMISSIONING_SWEEPS):
            points,_,offsets=scene.scan(i,rng,walkers=False);yield sw.make_frame(points,offsets,i)
    twin,static,_=build_commissioned_assets(frames(),path,cfg,progress=log)
    static.close();twin.close()


def voxel_truth(prepared,walker_of_point):
    """True for a voxel when at least half of its returns are on a walker."""
    ids=prepared.point_indices;inv=prepared.voxels.point_to_voxel_idx;v=len(prepared.voxels.voxel_centers)
    return np.bincount(inv,weights=(walker_of_point[ids]>0).astype(float),minlength=v)*2>=np.maximum(np.bincount(inv,minlength=v),1)


def ideal_detections(truth,sigma,rng):
    """One detection per seen walker: the true position with the noise the tracker assumes, a person-sized box."""
    from core.contracts import Detection3D
    out=[]
    for _,x,y,sighted in truth:
        if not sighted:continue
        p=np.array([x,y,.9])+rng.normal(0,sigma,3)
        out.append(Detection3D(p,np.array([1.2,.4,.4]),np.eye(3),np.eye(len(SemanticClass))[PERSON],np.zeros(3),np.zeros(4),p[None],np.zeros(10),False,0.))
    return out


def detection_scatter(out,truth,detections,reach=1.):
    """What the tracker is fed: detections per seen walker (each goes to its nearest walker within reach), their
    horizontal distance from the walker's axis and the height of their centres."""
    counts=[0]*len(truth)
    for d in detections:
        distance=[float(np.hypot(d.position[0]-g[1],d.position[1]-g[2])) for g in truth]
        if distance and min(distance)<=reach:
            i=int(np.argmin(distance));counts[i]+=1;out['errors'].append(distance[i]);out['heights'].setdefault(truth[i][0],[]).append(float(d.position[2]))
    for g,n in zip(truth,counts):
        if g[3]:out['seen_frames'][min(n,2)]+=1


def run_scene(scene,twin_path,config=CONFIG,capture=None):
    """({mode: frames for mot_scoring}, diagnostics) of one scene through the real pipeline. capture: a list that gets the
    tracker's input per sweep, (end, timestamp, dt, truth, {mode: detections}), for replay through other trackers."""
    from core.pipeline import load_commissioned_assets,detections_from_prediction
    from tools.export_showcase import replay_config,parked_pipeline,replay_frame,_close_assets
    cfg,mobile=replay_config(ROOT/config,'cpu',True)
    twin=static=pipeline=None;rng=np.random.default_rng([scene.seed,19,sw.case_index(scene.case)])
    frames={mode:[] for mode in MODES};seen={};tracker_call={}
    classes=np.zeros(len(SemanticClass),int);walker={'voxels':0,'novel':0,'person_and_novel':0};static_person_novel=0
    visible=present=0;took=[];parked=None;boxes={'seen_frames':[0,0,0],'errors':[],'heights':{}}
    try:
        twin,static,grid=load_commissioned_assets(twin_path)
        pipeline,station,_=parked_pipeline(cfg,Path(twin_path),twin,static,grid,mobile,ROOT/cfg['perception']['checkpoint'])
        # Every other tracker is a copy of the pipeline's own, taken before its first frame.
        others={}
        for mode in MODES:
            if mode in ('end_to_end','end_to_end_any_class'):continue
            others[mode]=copy.deepcopy(pipeline.tracker);others[mode].established_first=mode.endswith('established_first');others[mode].stable_people=mode.endswith('stable_people')
        infer=pipeline.inference.infer;update=pipeline.tracker.update;noise=np.random.default_rng([scene.seed,23,sw.case_index(scene.case)])
        def watch_infer(frame,world_points,*args,**kwargs):
            out=infer(frame,world_points,*args,**kwargs);seen.update(out=out,points=len(world_points));return out
        def watch_update(detections,timestamp,dt=.1):
            tracker_call.update(detections=list(detections),timestamp=timestamp,dt=dt);return update(detections,timestamp,dt)
        pipeline.inference.infer=watch_infer;pipeline.tracker.update=watch_update
        for index in scene.sweep_indices():
            points,owner,offsets=scene.scan(index,rng)
            frame=replay_frame(sw.make_frame(points,offsets,index),station,True,None)
            began=time.perf_counter();state=pipeline.process(frame);took.append(time.perf_counter()-began)
            prepared,probs,flow,embedding=seen['out']
            if seen['points']!=len(owner):raise RuntimeError('The pipeline changed the number of returns: the truth no longer lines up')
            pose=np.asarray(state.sensor_pose_world);parked=state.diagnostics.get('parked_localization')
            truth=[]
            for identifier,x,y in scene.truth(index):
                world=pose[:3,:3]@[x,y,0.]+pose[:3,3];sighted=int((owner==identifier).sum())>=VISIBLE_RETURNS
                truth.append((identifier,float(world[0]),float(world[1]),sighted));present+=1;visible+=sighted
            is_walker=voxel_truth(prepared,owner);novel=pipeline.diff.foreground_mask(prepared.voxels.voxel_centers,origin=pose[:3,3])
            label=probs.argmax(1);sure=probs.max(1)>=pipeline.config['perception']['confidence_threshold']
            classes+=np.bincount(label[is_walker],minlength=len(classes))
            walker['voxels']+=int(is_walker.sum());walker['novel']+=int((is_walker&novel).sum())
            walker['person_and_novel']+=int((is_walker&novel&sure&(label==PERSON)).sum())
            static_person_novel+=int((~is_walker&novel&sure&(label==PERSON)).sum())
            oracle=np.zeros_like(probs);oracle[np.arange(len(oracle)),np.where(is_walker,PERSON,STATIC)]=1.
            given=detections_from_prediction(prepared,oracle,np.zeros_like(flow),np.zeros_like(embedding),pipeline.diff,pipeline.config,False,pose[:3,3])
            detection_scatter(boxes,truth,given)
            ideal=ideal_detections(truth,pipeline.tracker.position_noise,noise)
            fed={'end_to_end':tracker_call['detections'],'given_segmentation':given,'ideal_detections':ideal}
            if capture is not None:capture.append(((index+1)*sw.SWEEP_SECONDS,tracker_call['timestamp'],tracker_call['dt'],truth,fed))
            rows={}
            for mode,tracker in others.items():
                rows[mode]=tracker.update(fed[mode.removesuffix('_established_first').removesuffix('_stable_people')],tracker_call['timestamp'],tracker_call['dt'])
            rows['end_to_end']=state.entities;rows['end_to_end_any_class']=state.entities
            for mode in ('end_to_end','end_to_end_established_first','end_to_end_stable_people'):rows[mode]=[e for e in rows[mode] if int(e.semantic_class)==PERSON]
            end=(index+1)*sw.SWEEP_SECONDS
            for mode,entities in rows.items():
                frames[mode].append((end,truth,[(int(e.track_id),float(e.position[0]),float(e.position[1]),e.state_kind=='predicted') for e in entities]))
    finally:_close_assets(pipeline,static,twin)
    diagnostics={'sweeps_processed':len(took),'sweeps_dropped':len(scene.dropped),'walker_frames':present,'walker_frames_visible':visible,
        'walker_voxels':walker['voxels'],'walker_voxels_novel':walker['novel'],'walker_voxels_classed_person_and_novel':walker['person_and_novel'],
        'static_voxels_classed_person_and_novel':static_person_novel,
        'walker_voxel_classes':{c.name:int(classes[int(c)]) for c in SemanticClass},
        'parked_localization':None if parked is None else {key:parked[key] for key in ('accepted','attempts','correction_m','correction_deg','reason') if key in parked},
        'process_ms_median':round(1000*float(np.median(took)),1)}
    heights=[z-np.mean(v) for v in boxes['heights'].values() for z in v]
    diagnostics['given_detections']={'seen_walker_frames_with_0_1_2plus':boxes['seen_frames'],
        'horizontal_error_median_m':round(float(np.median(boxes['errors'])),3) if boxes['errors'] else None,
        'centre_height_std_m':round(float(np.std(heights)),3) if heights else None}
    return frames,diagnostics


def run_trials(cases,seeds,work,log=lambda text:print(text,flush=True)):
    """One record per (case, seed): scores per mode (with the matched errors, for pooling) and diagnostics."""
    runs=[];built=set()
    for seed in seeds:
        for case in cases:
            scene=sw.make_scene(case,seed);started=time.monotonic()
            twin=Path(work)/f"twin_{seed}{'_cabinet' if case=='occlusion' else ''}"
            if twin not in built:commission(scene,twin);built.add(twin)
            frames,diagnostics=run_scene(scene,twin)
            scores={mode:mot.score(frames[mode]) for mode in MODES}
            for score in scores.values():score['errors']=[round(e,3) for e in score['errors']]
            runs.append({'case':case,'seed':seed,'scores':scores,'diagnostics':diagnostics})
            e2e,given=scores['end_to_end'],scores['given_segmentation']
            log(f"SYNTHETIC {case} seed {seed}: end-to-end MOTA {_show(e2e['mota'])} IDF1 {_show(e2e['idf1'])}; "
                f"given segmentation MOTA {_show(given['mota'])} IDF1 {_show(given['idf1'])}; {time.monotonic()-started:.0f} s")
    return runs


def _show(value):return '-' if value is None else f'{value:.2f}'


def summarise(results):
    """Pooled scores of several runs and the spread of the per-run values [min, median, max]."""
    out=mot.pool(results);del out['errors'];spread={}
    for key in SPREAD:
        values=[r[key] for r in results if r[key] is not None]
        spread[key]=[float(min(values)),float(np.median(values)),float(max(values))] if values else None
    out.update(runs=len(results),per_run_min_median_max=spread);return out


def _round(value):
    if isinstance(value,dict):return {k:_round(v) for k,v in value.items()}
    if isinstance(value,list):return [_round(v) for v in value]
    return round(value,4) if isinstance(value,float) else value


def build_report(runs,commit=None):
    from tools.export_showcase import short_commit
    runs=sorted(runs,key=lambda r:(sw.case_index(r['case']),r['seed']))
    keys=[(r['case'],r['seed']) for r in runs]
    if len(set(keys))!=len(keys):raise ValueError('A (case, seed) appears twice: split runs must not overlap')
    cases=[c for c in sw.CASES+sw.EXTRA_CASES if any(r['case']==c for r in runs)]
    by_case={c:{mode:summarise([r['scores'][mode] for r in runs if r['case']==c]) for mode in MODES} for c in cases}
    pooled=[r for r in runs if r['case'] in sw.CASES] or runs  # an extra case is reported beside the others, not pooled
    overall={mode:summarise([r['scores'][mode] for r in pooled]) for mode in MODES}
    return _round({'tool':'tracking_trials','version':1,'synthetic':True,'label':'SYNTHETIC: not a measurement of real people, rooms or sensors',
        'commit':commit or short_commit(),'seeds':sorted({r['seed'] for r in runs}),
        'parameters':{'match_m':mot.MATCH_M,'sweep_seconds':sw.SWEEP_SECONDS,'returns_per_sweep':sw.SWEEP_POINTS,'range_sigma_m':sw.RANGE_SIGMA,
            'lidar_height_m':sw.LIDAR_HEIGHT,'visible_returns':VISIBLE_RETURNS,'commissioning_sweeps':COMMISSIONING_SWEEPS,
            'config':CONFIG,'build_config':BUILD_CONFIG,'established_first':'off except in the *_established_first modes','stable_people':'off except in the *_stable_people modes'},
        'does_not_show':LIMITS,'by_case':by_case,'overall':overall,
        'runs':[{**r,'scores':{mode:{k:v for k,v in s.items() if k!='errors'} for mode,s in r['scores'].items()}} for r in runs]})


def table(report):
    lines=['SYNTHETIC (generated walkers; not real people)',
           f"{'case':16s} {'mode':36s} {'recall':>6s} {'MOTA':>6s} {'IDF1':>6s} {'IDsw':>5s} {'frag':>5s} {'false/min':>9s} {'err med m':>9s}"]
    for case,modes in [*report['by_case'].items(),('ALL',report['overall'])]:
        for mode,m in modes.items():
            lines.append(f"{case:16s} {mode:36s} {_show(m['recall']):>6s} {_show(m['mota']):>6s} {_show(m['idf1']):>6s} {m['id_switches']:>5d} "
                         f"{m['fragments']:>5d} {_show(m['false_tracks_per_min']):>9s} {_show(m['position_error_median_m']):>9s}")
    return '\n'.join(lines)


def _write(path,value):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    Path(path).write_text(json.dumps(value,separators=(',',':'),allow_nan=False)+'\n',encoding='utf-8',newline='\n')


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--cases',nargs='+',choices=sw.CASES+sw.EXTRA_CASES,default=list(sw.CASES))
    p.add_argument('--seeds',nargs='+',type=int,default=[100])
    p.add_argument('--out',type=Path,help='report JSON')
    p.add_argument('--runs-out',type=Path,help='per-run records with the matched errors, for --merge')
    p.add_argument('--merge',nargs='+',type=Path,help='--runs-out files of split runs: report them together')
    p.add_argument('--threads',type=int,default=1);p.add_argument('--commit',help='commit of the code that ran (a copy without its own history)')
    a=p.parse_args(argv)
    if a.merge:runs=[r for path in a.merge for r in json.loads(path.read_text(encoding='utf-8'))]
    else:
        import torch
        torch.set_num_threads(a.threads)
        with tempfile.TemporaryDirectory(prefix='aethertwin-tracking-') as work:runs=run_trials(a.cases,a.seeds,work)
    if a.runs_out:_write(a.runs_out,runs)
    report=build_report(runs,a.commit)
    if a.out:_write(a.out,report)
    print(table(report))
    return report


if __name__=='__main__':main()
