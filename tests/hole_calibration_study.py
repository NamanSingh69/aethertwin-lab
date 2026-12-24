"""SYNTHETIC error study of the four-hole board calibration (not collected by pytest; run by hand).

    python tests/hole_calibration_study.py run --condition dense-1cm --seeds 100 101 --out study.jsonl
    python tests/hole_calibration_study.py table study.jsonl
    python tests/hole_calibration_study.py boards --seeds 100 101 --out reports/calibration_board/results.jsonl
    python tests/hole_calibration_study.py board-table reports/calibration_board/results.jsonl

`boards` compares other boards than the foam one (smaller, smaller holes, cardboard faults); it skips sessions already in
--out and starts no new one after --budget seconds, so it can be run again until it says nothing is left.

Each seed is one session: fourteen random board poses of a board built with 2 mm errors, its holds found and
extracted exactly as tools/calibrate_rig.py does them (the same build, two passes, the same gates at their defaults),
scored against the true camera pose. Photos and clouds go straight into holds instead of through a recording file;
tests/test_calibrate_rig_holes.py covers the recording path. Thresholds were tuned on seeds below 100; report only
seeds 100 and above.
"""
import argparse,json,sys,tempfile,time
from dataclasses import replace
from pathlib import Path
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from hole_board_synth import (K,DIST,W,H,DARK,SPARSE_STEP,as_built,background_image,board_placement,in_view,photograph,ragged,random_poses,render,
                              scene,true_extrinsics)
from test_calibrate_rig import TAPE_GUESS,rotation_error
from tools import calibrate_rig,calibration_board,extract_hole_targets as holes

# name: (range noise sigma m, scan-line grid degrees or None, give the tool the as-built measurements)
CONDITIONS={'dense-1cm':(.01,None,False),'dense-2cm':(.02,None,False),'sparse-1cm':(.01,SPARSE_STEP,False),
            'sparse-2cm':(.02,SPARSE_STEP,False),'sparse-2cm-measured':(.02,SPARSE_STEP,True),
            'sparse-3cm':(.03,SPARSE_STEP,False)}  # beyond the stated sensor noise: where does it stop working?
POSES=14

# Other boards (the `boards` command). The smaller ones stand nearer (their markers must still be read) and so go
# further left and right, or too few sessions reach the 0.2 m position spread the calibration asks for.
_layout=calibration_board._layout
calibration_board.PRESETS.update({'study-600':replace(calibration_board.BoardGeometry(),width=.6,height=.48,hole_radius=.06,holes=_layout(.12,.09),
                                                      markers=_layout(.245,.185),marker_size=.09),
                                  'study-r80':calibration_board.BoardGeometry(hole_radius=.08),'study-r60':calibration_board.BoardGeometry(hole_radius=.06)})
# (nearest, farthest distance in m; largest bearing in degrees) the board is placed at.
PLACES={'standard':((1.4,3.),24.),'study-r80':((1.4,3.),24.),'study-r60':((1.4,3.),24.),'carton':((1.1,2.5),30.),'study-600':((.9,2.),30.)}
# Cardboard faults: ragged edges (m), bend across the width (m, either way), and a brown face that loses returns and is
# darker in the picture. None of these values is measured on a real carton.
BROWN={'face':115.,'lost':.4,'noise':.015}
REAL={'rough':.003,'bow':.005,**BROWN};WORST={'rough':.006,'bow':.01,**BROWN}
BOARDS={'standard':{},'size-800x640':{'preset':'carton'},'size-600x480':{'preset':'study-600'},
        'radius-80':{'preset':'study-r80'},'radius-60':{'preset':'study-r60'},
        'rough-3mm':{'rough':.003},'rough-6mm':{'rough':.006},'bow-5mm':{'bow':.005},'bow-10mm':{'bow':.01},'brown':BROWN,
        'centres-5mm':{'error':.005},  # holes and markers 5 mm off and not measured
        'cardboard-1000x800':REAL,'cardboard-800x640':{'preset':'carton',**REAL},'cardboard-600x480':{'preset':'study-600',**REAL},
        'worst-1000x800':WORST,'worst-800x640':{'preset':'carton',**WORST},
        # Mistakes that must be refused.
        'carton-preset-forgotten':{'built':'carton'},'carton-holes-100mm':{'preset':'carton','radius':.1},
        'carton-marker-15mm':{'preset':'carton','marker':.015}}


def board_session(spec,seed):
    """(board as built, keyword arguments of `scene`, (distances, bearing)) of one session with a board of BOARDS."""
    preset=spec.get('preset','standard');built=spec.get('built',preset);extra=np.random.default_rng([seed,1])
    geometry=as_built(np.random.default_rng(seed),spec.get('error',.002),calibration_board.PRESETS[built])
    if 'radius' in spec:geometry=replace(geometry,hole_radius=spec['radius'])
    if 'marker' in spec:geometry=replace(geometry,markers=((geometry.markers[0][0]+spec['marker'],geometry.markers[0][1]),*geometry.markers[1:]))
    look={k:spec[k] for k in ('face','lost') if k in spec}
    if 'rough' in spec:look['rough']=ragged(extra,spec['rough'])
    if 'bow' in spec:look['bow']=float(extra.choice([-1,1])*spec['bow'])
    return geometry,look,PLACES[built]


def session(condition,seed,folder):
    spec=BOARDS.get(condition) if condition not in CONDITIONS else None
    noise,step,measured=CONDITIONS[condition] if spec is None else (spec.get('noise',.01),None,False)
    rng=np.random.default_rng(seed);T=true_extrinsics();geometry=as_built(rng);look={};place=((1.4,3.),24.)
    if spec is not None:geometry,look,place=board_session(spec,seed)
    argv=[str(folder/'none'),'--output',str(folder/'cal.json'),'--target','holes','--initial-guess',TAPE_GUESS]
    if spec is not None:argv+=['--preset',spec.get('preset','standard')]
    if measured:
        path=folder/'board.json'
        path.write_text(json.dumps({'holes_mm':(1000*np.array(geometry.holes)).tolist(),'markers_mm':(1000*np.array(geometry.markers)).tolist(),
                                    'hole_radius_mm':1000*geometry.hole_radius}));argv+=['--board-measured',str(path)]
    args=calibrate_rig.parser().parse_args(argv);known=calibration_board.load_geometry(args.board_measured,args.preset);found=[];truths={}
    for index,pose in enumerate(random_poses(rng,POSES,T,geometry,*place)):
        image,cloud,truth,*_=scene(pose,T,geometry,rng,noise=noise,line_step_deg=step,**look);seen=holes.board_pose(image,K,DIST,known,offsets=True)
        if seen is None or seen[2]>args.max_reprojection_px:continue
        truths[len(found)]=truth;found.append({'poses':[seen],'clouds':[cloud],'first_frame':index})
    detected=(K,DIST,[W,H],'synthetic');guess=calibrate_rig.targets.initial_guess(TAPE_GUESS)
    first=calibrate_rig.run_pass('pass1',found,detected,args,guess,folder,False);final=first
    if first['calibration'] is not None:
        final=calibrate_rig.run_pass('pass2',found,detected,calibrate_rig.pass2_args(args),first['calibration'].T_lidar_camera,folder,False,
                                     validation_holds=set(first['summary']['validation_holds']))
    checks=calibrate_rig.evaluate(final,first,guess,args);report=final['summary']['holds']
    record={'condition':condition,'seed':seed,'poses':POSES,'marker_poses':len(found),'accepted':final['summary']['holds_accepted'],
            'rejected':[h['reason'] for h in report if not h['accepted']]+['markers not found']*(POSES-len(found)),
            'failed':[c['check'] for c in checks if not c['passed']],
            'spread_m':next((round(c['value'],3) for c in checks if c['check']=='fitted board positions spread m'),None)}
    if final['calibration'] is not None:
        E=final['calibration'].T_lidar_camera;arrays=final['arrays'];centre=[]
        record.update(translation_mm=1000*float(np.linalg.norm(E[:3,3]-T[:3,3])),rotation_deg=rotation_error(E,T))
        for key,name in (('training_holds','lidar_points'),('validation_holds','validation_lidar_points')):
            if name in arrays:centre+=(1000*np.linalg.norm(arrays[name]-np.vstack([truths[i] for i in final['summary'][key]]),axis=1)).round(2).tolist()
        record['centre_mm']=centre
    return record


def table(path):
    rows=[json.loads(line) for line in Path(path).read_text().splitlines()]
    three=lambda v:'-' if not len(v) else ' / '.join(f'{x:.2f}' for x in (np.median(v),np.percentile(v,95),np.max(v)))
    print('SYNTHETIC. median / p95 / max; calibration errors over the sessions that passed every gate (only those are written).')
    print('| condition | sessions passing all gates | translation mm | rotation deg | LiDAR hole centre mm | rejected poses | passed but over 15 mm or 0.5 deg |')
    print('|---|---|---|---|---|---|---|')
    for name in CONDITIONS:
        group=[r for r in rows if r['condition']==name]
        if not group:continue
        passed=[r for r in group if not r['failed']];solved=[r for r in group if 'translation_mm' in r];poses=sum(r['poses'] for r in group);rejected=poses-sum(r['accepted'] for r in group)
        print(f"| {name} | {len(passed)}/{len(group)} | {three([r['translation_mm'] for r in passed])} | "
              f"{three([r['rotation_deg'] for r in passed])} | {three([x for r in solved for x in r['centre_mm']])} | {rejected}/{poses} | "
              f"{sum(r['translation_mm']>15 or r['rotation_deg']>.5 for r in passed)} |")
    for r in rows:
        if r['failed']:print('FAILED',r['condition'],r['seed'],r['failed'],r.get('translation_mm'),r.get('rotation_deg'))
    reasons={}
    for r in rows:
        for text in r['rejected']:
            key=text.split(';')[0].split(' (')[0];reasons[key]=reasons.get(key,0)+1
    print('rejection reasons (first of each pose):',json.dumps(reasons))


def boards(names,seeds,out,budget):
    """Run the sessions of BOARDS not yet in `out`, seed by seed, starting none after `budget` seconds."""
    done={(r['condition'],r['seed']) for r in map(json.loads,out.read_text().splitlines())} if out.exists() else set()
    left=[(name,seed) for seed in seeds for name in names if (name,seed) not in done];start=time.monotonic();out.parent.mkdir(parents=True,exist_ok=True)
    while left and time.monotonic()-start<budget:
        name,seed=left.pop(0);began=time.monotonic()
        with tempfile.TemporaryDirectory() as folder:record=session(name,seed,Path(folder))
        record.update(evidence='SIMULATED',seconds=round(time.monotonic()-began,1))
        with out.open('a',newline='\n') as stream:stream.write(json.dumps(record)+'\n')
        print(name,seed,record['accepted'],record.get('translation_mm'),record.get('rotation_deg'),record['failed'],record['seconds'],flush=True)
    print(len(left),'sessions left')


def board_table(path):
    rows=[json.loads(line) for line in Path(path).read_text().splitlines()]
    pair=lambda v,f:'-' if not v else f'{np.median(v):{f}} / {max(v):{f}}'
    print('SIMULATED. Errors against the simulated truth, median / max, over the sessions that passed every gate.')
    print('| board | sessions accepted | poses used | position error mm | angle error deg | accepted but over 15 mm or 0.5 deg | gates that refused |')
    print('|---|---|---|---|---|---|---|')
    for name in BOARDS:
        group=[r for r in rows if r['condition']==name]
        if not group:continue
        passed=[r for r in group if not r['failed']];why={}
        for r in group:
            for check in r['failed']:why[check]=why.get(check,0)+1
        print(f"| {name} | {len(passed)}/{len(group)} | {sum(r['accepted'] for r in group)}/{sum(r['poses'] for r in group)} | "
              f"{pair([r['translation_mm'] for r in passed],'.1f')} | {pair([r['rotation_deg'] for r in passed],'.2f')} | "
              f"{sum(r['translation_mm']>15 or r['rotation_deg']>.5 for r in passed)} | {', '.join(f'{k} {v}' for k,v in why.items()) or '-'} |")


def spread_rows(seed,out,trials=4000,fit=8):
    """Solve from many subsets of one board's poses and record how the true error depends on their spread.

    The pool mixes general poses, boards all square to the rig (near-parallel), and boards turned every way in one
    place (bunched). Each trial takes `fit` poses near a random one, within an orientation and a position radius.
    """
    from ingestion.calibration import calibrate_camera_lidar,CalibrationDegeneracyError
    from tools.extract_calibration_targets import pose_spread
    rng=np.random.default_rng(seed);T=true_extrinsics();geometry=as_built(rng);nominal=calibration_board.BoardGeometry()
    args=calibrate_rig.parser().parse_args(['none','--output','none','--target','holes','--initial-guess',TAPE_GUESS])
    guess=calibrate_rig.targets.initial_guess(TAPE_GUESS);R_cl=T[:3,:3].T
    poses=random_poses(rng,30,T,geometry)
    while len(poses)<60:  # square-on everywhere
        d,b=rng.uniform(1.5,3.),rng.uniform(-22,22);pose=(d,b,-b+rng.normal(0,2),rng.normal(0,1),rng.uniform(.02,.12))
        R,c=board_placement(*pose,T,geometry)
        if in_view(R_cl@R,R_cl@(c-T[:3,3]),geometry):poses.append(pose)
    while len(poses)<85:  # bunched in one place
        pose=(rng.uniform(2.1,2.3),rng.uniform(-2,2),rng.uniform(-35,35),rng.uniform(-12,15),.05)
        R,c=board_placement(*pose,T,geometry)
        if in_view(R_cl@R,R_cl@(c-T[:3,3]),geometry):poses.append(pose)
    pool=[]
    for pose in poses:
        image,cloud,*_=scene(pose,T,geometry,rng,noise=.015,line_step_deg=SPARSE_STEP if seed%2 else None)
        seen=holes.board_pose(image,K,DIST,nominal)
        if seen is None:continue
        R=calibrate_rig.targets.rotation(seen[0]);camera=nominal.hole_points()@R.T+seen[1]
        centres,_=holes.lidar_holes(cloud.astype(float),camera@guess[:3,:3].T+guess[:3,3],nominal,args,rng)
        if centres is None:continue
        pool.append((R,seen[1],centres,cv2.projectPoints(nominal.hole_points(),seen[0],seen[1],K,DIST)[0].reshape(4,2)))
    print('pool',len(pool),'of',len(poses),flush=True)
    normals=np.array([p[0][:,2] for p in pool]);centres=np.array([p[1] for p in pool]);done=set()
    with out.open('a') as stream:
        for _ in range(trials):
            anchor=rng.integers(len(pool));turn=rng.choice([3,6,10,15,25,180]);reach=rng.choice([.15,.3,.5,.8,9.])
            near=np.flatnonzero((np.degrees(np.arccos(np.clip(normals@normals[anchor],-1,1)))<=turn)&(np.linalg.norm(centres-centres[anchor],axis=1)<=reach))
            if len(near)<fit:continue
            chosen=tuple(sorted(rng.choice(near,fit,replace=False)))
            if chosen in done:continue
            done.add(chosen)
            try:calibration,_=calibrate_camera_lidar(np.vstack([pool[i][2] for i in chosen]),np.vstack([pool[i][3] for i in chosen]),K,DIST,image_size=(W,H),measured=False)
            except CalibrationDegeneracyError:continue
            E=calibration.T_lidar_camera;deg,metres=pose_spread([pool[i][0] for i in chosen],[pool[i][1] for i in chosen])
            stream.write(json.dumps({'seed':seed,'normals_deg':deg,'positions_m':metres,'translation_mm':1000*float(np.linalg.norm(E[:3,3]-T[:3,3])),
                                     'rotation_deg':rotation_error(E,T)})+'\n')


def spread_table(paths):
    rows=[json.loads(line) for path in paths for line in Path(path).read_text().splitlines()]
    for key,other,floor,edges in (('normals_deg','positions_m',.15,(0,1,2,3,4,5,7,10,20,90)),('positions_m','normals_deg',5.,(0,.03,.06,.1,.15,.2,.3,.5,9))):
        print(f'| {key} of the fitted poses (with {other} >= {floor}) | sets | translation mm median / p95 / max | rotation deg median / p95 / max | sets over 15 mm |')
        print('|---|---|---|---|---|')
        for low,high in zip(edges,edges[1:]):
            group=[r for r in rows if low<=r[key]<high and r[other]>=floor]
            if not group:continue
            t=np.array([r['translation_mm'] for r in group]);a=np.array([r['rotation_deg'] for r in group])
            print(f"| {low}-{high} | {len(group)} | {np.median(t):.1f} / {np.percentile(t,95):.1f} / {t.max():.1f} | "
                  f"{np.median(a):.2f} / {np.percentile(a,95):.2f} / {a.max():.2f} | {100*np.mean(t>15):.1f}% |")


MARKER_BLUR=(.6,.85,1.1);MARKER_LIGHT=(('normal',1.),('dark',DARK));MARKER_SHIFT_MM=(0,5,10,15)


def marker_rows(seeds,out,photos=3,preset='standard',blurs=MARKER_BLUR,lights=MARKER_LIGHT,shifts=MARKER_SHIFT_MM):
    """Photos only (no LiDAR): sessions of POSES board poses, one marker really moved by 0-15 mm along an axis.
    A board other than 'standard' stands where PLACES puts it and has the brown face of cardboard."""
    nominal=calibration_board.PRESETS[preset];T=true_extrinsics();R_cl=T[:3,:3].T;face=195. if preset=='standard' else BROWN['face']
    for seed in seeds:
        for blur in blurs:
            for light,level in lights:
                for shift in shifts:
                    rng=np.random.default_rng([seed,int(100*blur),int(100*level),shift]);k=seed%4
                    axis,sign=((0,1),(0,-1),(1,1),(1,-1))[(seed//4+seed)%4];markers=np.array(nominal.markers);markers[k,axis]+=sign*shift/1000
                    real=replace(nominal,markers=tuple(map(tuple,markers)));rms=[];offsets=[]
                    for pose in random_poses(rng,POSES,T,nominal,*PLACES[preset]):
                        R,c=board_placement(*pose,T,nominal);clean=level*render(R_cl@R,R_cl@(c-T[:3,3]),real,background_image(rng),blur,face=face)
                        seen=[holes.board_pose(photograph(clean,rng),K,DIST,nominal,offsets=True) for _ in range(photos)]
                        seen=[s for s in seen if s is not None and s[2]<=1.5]
                        if not seen:continue
                        rms.append(float(np.median([s[2] for s in seen])));table=[s[3] for s in seen if s[3] is not None]
                        if table:offsets.append(np.median(table,axis=0).round(3).tolist())
                    with out.open('a',newline='\n') as stream:
                        stream.write(json.dumps({'preset':preset,'seed':seed,'blur':blur,'light':light,'shift':shift,'marker':k,'axis':axis,'sign':sign,'rms':rms,'offsets':offsets})+'\n')
        print('marker seed',seed,'done',flush=True)


def marker_table(paths,limits,sigmas,blur_limit):
    rows=[json.loads(line) for path in paths for line in Path(path).read_text().splitlines()]
    found=[holes.marker_placement(r['offsets']) for r in rows]
    def refused(r,f,limit,z):return f is None or (f['mm']>limit and f['mm']>z*f['standard_error_mm'])
    print('SYNTHETIC. Candidate limits: share of sessions refused for marker placement, all blurs and light together.')
    print('| limit mm | x standard error | correct board refused | 5 mm out | 10 mm out | 15 mm out |');print('|---|---|---|---|---|---|')
    for limit in limits:
        for z in sigmas:
            cells=[]
            for shift in MARKER_SHIFT_MM:
                group=[refused(r,f,limit,z) for r,f in zip(rows,found) if r['shift']==shift];cells.append(f'{sum(group)}/{len(group)}')
            print(f"| {limit} | {z} | {' | '.join(cells)} |")
    print(f'\n| blur px | light | session median rms px, correct board (min-max) | old 0.8 px rule refused | over {blur_limit} px | '
          f'refused at limit {limits[0]} mm, {sigmas[0]} se: 0 / 5 / 10 / 15 mm | right marker named at 10, 15 mm |')
    print('|---|---|---|---|---|---|---|')
    for blur in MARKER_BLUR:
        for light,_ in MARKER_LIGHT:
            cell=[(r,f) for r,f in zip(rows,found) if r['blur']==blur and r['light']==light]
            good=[float(np.median(r['rms'])) for r,_ in cell if r['shift']==0]
            rates=[f"{sum(refused(r,f,limits[0],sigmas[0]) for r,f in cell if r['shift']==s)}/{sum(r['shift']==s for r,_ in cell)}" for s in MARKER_SHIFT_MM]
            named=[f is not None and f['marker'].startswith(f"id {r['marker']} ") for r,f in cell if r['shift']>=10]
            print(f"| {blur} | {light} | {min(good):.2f}-{max(good):.2f} | {sum(v>.8 for v in good)}/{len(good)} | {sum(v>blur_limit for v in good)}/{len(good)} | "
                  f"{' / '.join(rates)} | {sum(named)}/{len(named)} |")


def main():
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0]);sub=p.add_subparsers(dest='command',required=True)
    run=sub.add_parser('run');run.add_argument('--condition',choices=CONDITIONS,required=True);run.add_argument('--seeds',type=int,nargs='+',required=True)
    run.add_argument('--out',type=Path,required=True)
    sub.add_parser('table').add_argument('path',type=Path)
    many=sub.add_parser('boards');many.add_argument('--only',nargs='+',choices=BOARDS,default=list(BOARDS));many.add_argument('--seeds',type=int,nargs='+',required=True)
    many.add_argument('--out',type=Path,required=True);many.add_argument('--budget',type=float,default=150.)
    sub.add_parser('board-table').add_argument('path',type=Path)
    spread=sub.add_parser('spread');spread.add_argument('--seed',type=int,required=True);spread.add_argument('--out',type=Path,required=True)
    sub.add_parser('spread-table').add_argument('paths',type=Path,nargs='+')
    marker=sub.add_parser('marker');marker.add_argument('--seeds',type=int,nargs='+',required=True);marker.add_argument('--out',type=Path,required=True)
    marker.add_argument('--preset',choices=sorted(PLACES),default='standard');marker.add_argument('--blurs',type=float,nargs='+',default=list(MARKER_BLUR))
    marker.add_argument('--shifts',type=int,nargs='+',default=list(MARKER_SHIFT_MM));marker.add_argument('--no-dark',action='store_true')
    chart=sub.add_parser('marker-table');chart.add_argument('paths',type=Path,nargs='+');chart.add_argument('--limits',type=float,nargs='+',default=[8.,4.,6.,10.])
    chart.add_argument('--sigmas',type=float,nargs='+',default=[3.,2.,4.]);chart.add_argument('--blur-limit',type=float,default=1.4)
    args=p.parse_args()
    if args.command=='table':return table(args.path)
    if args.command=='boards':return boards(args.only,args.seeds,args.out,args.budget)
    if args.command=='board-table':return board_table(args.path)
    if args.command=='spread':return spread_rows(args.seed,args.out)
    if args.command=='spread-table':return spread_table(args.paths)
    if args.command=='marker':return marker_rows(args.seeds,args.out,preset=args.preset,blurs=args.blurs,lights=MARKER_LIGHT[:1] if args.no_dark else MARKER_LIGHT,shifts=args.shifts)
    if args.command=='marker-table':return marker_table(args.paths,args.limits,args.sigmas,args.blur_limit)
    for seed in args.seeds:
        with tempfile.TemporaryDirectory() as folder:record=session(args.condition,seed,Path(folder))
        with args.out.open('a') as stream:stream.write(json.dumps(record)+'\n')
        print(args.condition,seed,record['accepted'],record.get('translation_mm'),record.get('rotation_deg'),record['failed'],flush=True)


if __name__=='__main__':main()
