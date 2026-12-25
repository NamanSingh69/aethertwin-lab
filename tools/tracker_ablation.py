"""SYNTHETIC ablation of the tracker: record what it is fed once, then replay that through changed trackers.

    python tools/tracker_ablation.py capture --seeds 1 2 3 --out <cache folder>     # network and twin build, ~1 min per case
    python tools/tracker_ablation.py replay --cache <cache folder> --seeds 1 2 3 --planner --out rows.json
    python tools/tracker_ablation.py table rows.json --out summary.json
    python tools/tracker_ablation.py report --cache <held-out cache> --seeds 200 201 --commit <sha> --out report.json

The replay feeds the recorded detections to each tracker variant, so a variant costs seconds and every variant sees the
same input. Generated walkers only (tools/synthetic_walkers.py): no number here is a measurement of real people.
"""
from __future__ import annotations
import argparse
from dataclasses import replace
import json
from pathlib import Path
import pickle
import sys
import tempfile
import time
import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from core.contracts import Detection3D,SemanticClass  # noqa: E402
from tools import mot_scoring as mot  # noqa: E402
from tools import synthetic_walkers as sw  # noqa: E402
from tools import tracking_trials as tt  # noqa: E402
from tracking_and_navigation.geometry import OBB,generalized_iou_3d  # noqa: E402
from tracking_and_navigation.kalman_9dof_tracker import KalmanMultiObjectTracker,_gate,_measurement,transition_and_noise  # noqa: E402

FED=('end_to_end','given_segmentation','ideal_detections');PERSON=int(SemanticClass.HUMAN_PEDESTRIAN)


class VariantTracker(KalmanMultiObjectTracker):
    """The tracker with one switch per hypothesis; with every switch off it is the shipped tracker (a test holds it to that).

    height_noise    standard deviation of the measured height, in gate, cost and update (None: position_noise).
    height_in_gate  False: gate and cost look at x, y (and flow) only; the update still uses the height.
    flow_in_gate    False: gate and cost look at the position only.
    merge_m         one detection for same-class detections whose centres are this close on the ground plane (0: off).
    hide_tentative  do not publish a track seen once.          hide_coast_s  do not publish one unseen for longer.
    hide_beside_m   do not publish an unseen track this close (ground plane) to one measured in this sweep.
    """
    def __init__(self,height_noise=None,height_in_gate=True,flow_in_gate=True,merge_m=0.,hide_tentative=False,hide_coast_s=None,hide_beside_m=0.,**kwargs):
        super().__init__(**kwargs);self.height_noise=self.position_noise if height_noise is None else height_noise
        self.height_in_gate=height_in_gate;self.flow_in_gate=flow_in_gate;self.merge_m=merge_m
        self.hide_tentative=hide_tentative;self.hide_coast_s=hide_coast_s;self.hide_beside_m=hide_beside_m

    def _measure(self,d,dt):
        z,H,R=_measurement(d,dt,self.dimension,self.position_noise);R[2,2]=self.height_noise**2;return z,H,R

    def _create(self,d,timestamp,dt):
        t=super()._create(d,timestamp,dt);t.covariance[2,2]=self.height_noise**2;return t

    def update(self,detections,timestamp,dt=.1):
        detections=merged(detections,self.merge_m) if self.merge_m else list(detections)
        elapsed=dt if self.timestamp is None else timestamp-self.timestamp
        self.tracks=[t for t in self.tracks if timestamp-t.last_seen<=self.max_age]
        F,Q=transition_and_noise(elapsed,self.model,self.process_noise)
        for t in self.tracks:t.x=F@t.x;t.covariance=F@t.covariance@F.T+Q;t.missed+=1
        cost=np.full((len(self.tracks),len(detections)),1e9);measured=[self._measure(d,dt) for d in detections]
        for i,t in enumerate(self.tracks):
            a=OBB(t.x[:3],np.maximum(t.detection.size,.01)/2,t.detection.rotation)
            for j,d in enumerate(detections):
                z,H,R=measured[j];use=[k for k in range(len(z)) if (k!=2 or self.height_in_gate) and (k<3 or self.flow_in_gate)]
                residual=(z-H@t.x)[use];S=(H@t.covariance@H.T+R)[np.ix_(use,use)];mahal=float(residual@np.linalg.solve(S,residual))
                if mahal>_gate(float(self.gate_probability),len(use)):continue
                b=OBB(d.position,np.maximum(d.size,.01)/2,d.rotation);norm=np.linalg.norm(t.embedding)*np.linalg.norm(d.embedding)
                cosine=(1-float(t.embedding@d.embedding)/norm) if norm>1e-12 and len(t.embedding)==len(d.embedding) else 1.
                cost[i,j]=self.weights@[np.sqrt(max(mahal,0)),1-generalized_iou_3d(a,b),cosine]
        taken=set()
        if cost.size:
            ranked=cost+1e4*np.array([t.hits<2 for t in self.tracks])[:,None] if self.established_first else cost
            for i,j in zip(*linear_sum_assignment(ranked)):
                if cost[i,j]>=1e8:continue
                t=self.tracks[i];d=detections[j];z,H,R=measured[j];S=H@t.covariance@H.T+R;K=np.linalg.solve(S,H@t.covariance).T
                t.x=t.x+K@(z-H@t.x);A=np.eye(self.dimension)-K@H;t.covariance=A@t.covariance@A.T+K@R@K.T;t.covariance=(t.covariance+t.covariance.T)/2
                p=np.asarray(d.class_probs,dtype=float);p=p/p.sum();t.probabilities=.75*t.probabilities+.25*p
                t.embedding=.75*t.embedding+.25*d.embedding;t.detection=d;t.last_seen=timestamp;t.hits+=1;t.missed=0;taken.add(j)
        self.tracks.extend(self._create(d,timestamp,dt) for j,d in enumerate(detections) if j not in taken);self.timestamp=timestamp
        seen=[t.x[:2] for t in self.tracks if not t.missed]
        def shown(t):
            if t.hits<self.min_hits or (self.hide_tentative and t.hits<2):return False
            if t.missed and self.hide_coast_s is not None and timestamp-t.last_seen>self.hide_coast_s:return False
            return not (t.missed and self.hide_beside_m and any(np.hypot(*(t.x[:2]-p))<=self.hide_beside_m for p in seen))
        return [self._snapshot(t) for t in self.tracks if shown(t)]


def merged(detections,reach):
    """Same-class detections with centres within reach on the ground plane become one, its box refitted to all their points."""
    groups=[]
    for d in detections:
        near,apart=[],[]
        for g in groups:(near if any(o.class_probs.argmax()==d.class_probs.argmax() and np.hypot(*(o.position-d.position)[:2])<=reach for o in g) else apart).append(g)
        groups=apart+[[*(o for g in near for o in g),d]]
    out=[]
    for g in groups:
        if len(g)==1:out.append(g[0]);continue
        p=np.concatenate([d.points for d in g]);n=np.array([len(d.points) for d in g],float);n/=n.sum();mean=lambda name:sum(w*getattr(d,name) for w,d in zip(n,g))
        centred=p-p.mean(0);_,basis=np.linalg.eigh(centred.T@centred/max(len(p)-1,1));R=basis[:,::-1].copy()
        if np.linalg.det(R)<0:R[:,-1]*=-1
        local=centred@R;lo=local.min(0);hi=local.max(0)
        out.append(Detection3D(p.mean(0)+(lo+hi)/2@R.T,np.maximum(hi-lo,.10),R,mean('class_probs'),mean('flow'),mean('embedding'),p,mean('eigen'),g[0].flow_valid,float(mean('flow_variance'))))
    return out


def replay(sweeps,mode,make):
    """mot_scoring frames of a fresh tracker fed one recorded mode."""
    tracker=make();frames=[]
    for end,timestamp,dt,truth,fed in sweeps:
        entities=[e for e in tracker.update(fed[mode],timestamp,dt) if mode!='end_to_end' or int(e.semantic_class)==PERSON]
        frames.append((end,truth,[(int(e.track_id),float(e.position[0]),float(e.position[1]),e.state_kind=='predicted') for e in entities]))
    return frames


def planner_cover(sweeps,mode,make,radius=.2,horizons=(0.,.5,1.)):
    """Does collision safety still know where people are: [walker-frames, those inside a box the planner avoids, per horizon],
    and the mean number of boxes and their floor area. All classes count, as in SafeCorridorPlanner: the track's box grown by
    the robot's radius and two sigma, moved by its predicted motion; the walker at its true place that much later.
    The first count is what a geofence sees: the walker's axis within `radius` of a bare track box now (no sigma)."""
    from tracking_and_navigation.safe_corridor_planner import SafeCorridorPlanner
    tracker=make();later={round(s[0],4):{g[0]:g[1:3] for g in s[3]} for s in sweeps};planner=SafeCorridorPlanner.__new__(SafeCorridorPlanner);planner.radius=radius
    counts=[[0,0] for _ in range(1+len(horizons))];boxes=0;area=0.
    for end,timestamp,dt,truth,fed in sweeps:
        entities=tracker.update(fed[mode],timestamp,dt);context=planner._dynamic_geometry(entities);boxes+=len(entities)
        bare=planner._dynamic_geometry([replace(e,covariance=None) for e in entities]);clear=SafeCorridorPlanner._dynamic_segment_clear
        for g in truth:p=np.array([g[1],g[2],.625]);counts[0][0]+=1;counts[0][1]+=not clear(p,p,0.,0.,bare)
        if context is not None:area+=float(sum(4*abs(np.linalg.det((R*h)[:2][:,np.argsort(-abs(R[2]))[1:]])) for R,h in zip(context[3],context[4])))
        for k,h in enumerate(horizons):
            ahead=round(h/sw.SWEEP_SECONDS)*sw.SWEEP_SECONDS;there=later.get(round(end+ahead,4),{})
            for g in truth:
                if g[0] not in there:continue
                p=np.array([*there[g[0]],.625]);counts[k+1][0]+=1;counts[k+1][1]+=not clear(p,p,ahead,ahead,context)
    return {'cover':counts,'boxes':boxes,'area':area,'sweeps':len(sweeps)}


VARIANTS={'shipped':{},
    'height noise 0.15':{'height_noise':.15},'height noise 0.25':{'height_noise':.25},'height not in gate':{'height_in_gate':False},
    'established first':{'established_first':True},'join parts 0.3':{'merge_m':.3},
    'hide seen once':{'hide_tentative':True},'hide unseen > 0.3 s':{'hide_coast_s':.3},'hide all unseen':{'hide_coast_s':0.},'hide unseen beside seen':{'hide_beside_m':.5},
    'CA jerk 3':{'process_noise':3.},'CA jerk 10':{'process_noise':10.},'CV accel 0.8':{'model':'cv'},'CV accel 2':{'model':'cv','process_noise':2.},'CV accel 5':{'model':'cv','process_noise':5.},
    'join + height 0.25':{'merge_m':.3,'height_noise':.25},'join + height not in gate':{'merge_m':.3,'height_in_gate':False},
    'height 0.25 + established':{'height_noise':.25,'established_first':True},
    'join + height 0.25 + CV 2':{'merge_m':.3,'height_noise':.25,'model':'cv','process_noise':2.},
    'join + height 0.25 + hide > 0.3 s':{'merge_m':.3,'height_noise':.25,'hide_coast_s':.3},
    'join + height 0.25 + established':{'merge_m':.3,'height_noise':.25,'established_first':True},
    'stable_people (as built)':{'stable_people':True}}


def maker(change):
    """stable_people is the tracker's own setting; every other switch is one of this file's."""
    return (lambda:KalmanMultiObjectTracker(**change)) if 'stable_people' in change else (lambda:VariantTracker(**change))


def run_variants(cache,cases,seeds,variants,modes=FED,cover=False):
    """[{variant, mode, case, seed, score}] of every recorded run."""
    rows=[]
    for case in cases:
        for seed in seeds:
            with (Path(cache)/f'{case}_{seed}.pkl').open('rb') as stream:sweeps=pickle.load(stream)['sweeps']
            for name,change in variants.items():
                make=maker(change)
                for mode in modes:
                    rows.append({'variant':name,'mode':mode,'case':case,'seed':seed,'score':mot.score(replay(sweeps,mode,make))})
                    if cover:rows[-1]['planner']=planner_cover(sweeps,mode,make)
    return rows


def pooled(rows,variant,mode,cases=sw.CASES):return tt.summarise([r['score'] for r in rows if r['variant']==variant and r['mode']==mode and r['case'] in cases])


def cover(rows,variant,mode,cases=sw.CASES):
    """[zone, now, +0.5 s, +1 s] shares of walker-frames, boxes per sweep and their floor area per sweep (planner_cover)."""
    c=[r['planner'] for r in rows if r['variant']==variant and r['mode']==mode and r['case'] in cases];n=sum(x['sweeps'] for x in c)
    return [*(sum(x['cover'][k][1] for x in c)/max(1,sum(x['cover'][k][0] for x in c)) for k in range(4)),sum(x['boxes'] for x in c)/n,sum(x['area'] for x in c)/n]


def summary(rows):
    """What the README quotes: per variant and mode, the pooled scores with their per-run spread and the planner cover."""
    variants=dict.fromkeys(r['variant'] for r in rows);modes=dict.fromkeys(r['mode'] for r in rows)
    def part(v,m,cases):  # None where nothing was recorded
        mine=[r for r in rows if r['variant']==v and r['mode']==m and r['case'] in cases]
        if not mine:return None
        planner=dict(zip(('zone','now','half_s','one_s','boxes_per_sweep','area_m2_per_sweep'),cover(mine,v,m,cases))) if all('planner' in r for r in mine) else None
        return {'scores':pooled(mine,v,m,cases),'planner':planner}
    return tt._round({'tool':'tracker_ablation','synthetic':True,'label':'SYNTHETIC: not a measurement of real people, rooms or sensors','seeds':sorted({r['seed'] for r in rows}),
        'switches':VARIANTS,'variants':{v:{m:{'eight_cases':part(v,m,sw.CASES),'one_smooth':part(v,m,sw.EXTRA_CASES)} for m in modes} for v in variants}})


def table(rows,cases=sw.CASES):
    rows=[r for r in rows if r['case'] in cases]
    if not rows:return f"no recorded run of {', '.join(cases)}"
    lines=['SYNTHETIC (generated walkers; not real people)',f"{'variant':34s} {'mode':20s} recall   MOTA   IDF1  IDsw  frag false/min err m"]
    for mode in dict.fromkeys(r['mode'] for r in rows):
        for name in dict.fromkeys(r['variant'] for r in rows if r['mode']==mode):
            m=pooled(rows,name,mode,cases)
            lines.append(f"{name:34s} {mode:20s} {m['recall']:6.3f} {m['mota']:6.3f} {m['idf1']:6.3f} {m['id_switches']:5d} {m['fragments']:5d} {m['false_tracks_per_min']:9.1f} {m['position_error_median_m']:5.2f}")
    for mode in dict.fromkeys(r['mode'] for r in rows if 'planner' in r):
        lines.append(f"{'planner cover of walkers, '+mode:55s} zone     now  +0.5 s   +1 s  boxes/sweep  m2/sweep")
        for name in dict.fromkeys(r['variant'] for r in rows if r['mode']==mode and 'planner' in r):
            zone,*share,boxes,area=cover(rows,name,mode,cases);lines.append(f"{name:50s} {zone:9.3f} {share[0]:7.3f} {share[1]:7.3f} {share[2]:6.3f} {boxes:12.2f} {area:9.2f}")
    return '\n'.join(lines)


def capture(cases,seeds,out,log=lambda text:print(text,flush=True)):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='aethertwin-ablation-') as work:
        built=set()
        for seed in seeds:
            for case in cases:
                path=out/f'{case}_{seed}.pkl'
                if path.exists():continue
                scene=sw.make_scene(case,seed);began=time.monotonic();twin=Path(work)/f"twin_{seed}{'_cabinet' if case=='occlusion' else ''}"
                if twin not in built:tt.commission(scene,twin);built.add(twin)
                sweeps=[];frames,diagnostics=tt.run_scene(scene,twin,capture=sweeps)
                part=path.with_suffix('.part')
                with part.open('wb') as stream:pickle.dump({'case':case,'seed':seed,'sweeps':sweeps,'frames':frames,'diagnostics':diagnostics},stream,5)
                part.replace(path);log(f'SYNTHETIC captured {case} seed {seed}: {len(sweeps)} sweeps, {time.monotonic()-began:.0f} s')


def write_report(cache,seeds,commit,out):
    """Scores of the tracks the pipeline itself published while the cache was recorded, and of the other modes beside it."""
    runs=[];rows=[];cases=sw.CASES+sw.EXTRA_CASES
    for seed in seeds:
        for case in cases:
            with (Path(cache)/f'{case}_{seed}.pkl').open('rb') as stream:record=pickle.load(stream)
            runs.append({'case':case,'seed':seed,'scores':{mode:mot.score(record['frames'][mode]) for mode in tt.MODES},'diagnostics':record['diagnostics']})
            for name,change in (('shipped',{}),('stable people',{'stable_people':True})):
                rows.append({'variant':name,'mode':'end_to_end','case':case,'seed':seed,'planner':planner_cover(record['sweeps'],'end_to_end',maker(change)),'score':runs[-1]['scores']['end_to_end'+('_stable_people' if change else '')]})
    report=tt.build_report(runs,commit);report['planner_cover']=[{k:r[k] for k in ('variant','case','seed','planner')} for r in rows];tt._write(out,report)
    print(tt.table(report));print(table(rows));print('\nonly one_smooth');print(table(rows,sw.EXTRA_CASES));return report


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter);sub=p.add_subparsers(dest='command',required=True)
    c=sub.add_parser('capture');c.add_argument('--cases',nargs='+',choices=sw.CASES+sw.EXTRA_CASES,default=list(sw.CASES+sw.EXTRA_CASES))
    c.add_argument('--seeds',nargs='+',type=int,required=True);c.add_argument('--out',type=Path,required=True)
    v=sub.add_parser('replay');v.add_argument('--cache',type=Path,required=True);v.add_argument('--cases',nargs='+',choices=sw.CASES+sw.EXTRA_CASES,default=list(sw.CASES+sw.EXTRA_CASES))
    v.add_argument('--seeds',nargs='+',type=int,required=True);v.add_argument('--variants',type=json.loads,help='JSON {name: {switch: value}} instead of the built-in list')
    v.add_argument('--planner',action='store_true',help='also score whether the planner still avoids every walker')
    v.add_argument('--modes',nargs='+',choices=FED,default=list(FED));v.add_argument('--out',type=Path)
    q=sub.add_parser('report',help='the tracking_trials report of a cache, all modes, plus the planner cover before and after')
    q.add_argument('--cache',type=Path,required=True);q.add_argument('--seeds',nargs='+',type=int,required=True);q.add_argument('--commit',required=True);q.add_argument('--out',type=Path,required=True)
    m=sub.add_parser('table',help='one table from the --out files of split replays');m.add_argument('rows',nargs='+',type=Path);m.add_argument('--out',type=Path,help='summary JSON')
    a=p.parse_args(argv)
    if a.command=='capture':
        import torch
        torch.set_num_threads(1);capture(a.cases,a.seeds,a.out);return

    if a.command=='report':return write_report(a.cache,a.seeds,a.commit,a.out)
    if a.command=='table':
        rows=[r for path in a.rows for r in json.loads(path.read_text(encoding='utf-8'))];print(table(rows));print("\nonly one_smooth");print(table(rows,sw.EXTRA_CASES))
        if a.out:tt._write(a.out,summary(rows))
        return rows
    rows=run_variants(a.cache,a.cases,a.seeds,a.variants or VARIANTS,a.modes,a.planner)
    print(table(rows));extra=[c for c in a.cases if c in sw.EXTRA_CASES]
    if extra:print(f"\nonly {', '.join(extra)}");print(table(rows,extra))
    if a.out:
        for r in rows:r['score']['errors']=[round(e,3) for e in r['score']['errors']]
        a.out.write_text(json.dumps(rows,separators=(',',':'))+'\n',encoding='utf-8',newline='\n')
    return rows


if __name__=='__main__':main()
