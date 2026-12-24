"""SYNTHETIC error study of the four-hole board calibration (not collected by pytest; run by hand).

    python tests/hole_calibration_study.py run --condition dense-1cm --seeds 100 101 --out study.jsonl
    python tests/hole_calibration_study.py table study.jsonl

Each seed is one session: fourteen random board poses of a board built with 2 mm errors, its holds found and
extracted exactly as tools/calibrate_rig.py does them (the same build, two passes, the same gates at their defaults),
scored against the true camera pose. Photos and clouds go straight into holds instead of through a recording file;
tests/test_calibrate_rig_holes.py covers the recording path. Thresholds were tuned on seeds below 100; report only
seeds 100 and above.
"""
import argparse,json,sys,tempfile
from pathlib import Path
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from hole_board_synth import (K,DIST,W,H,DARK,SPARSE_STEP,as_built,background_image,board_placement,in_view,photograph,random_poses,render,scene,
                              true_extrinsics)
from test_calibrate_rig import TAPE_GUESS,rotation_error
from tools import calibrate_rig,calibration_board,extract_hole_targets as holes

# name: (range noise sigma m, scan-line grid degrees or None, give the tool the as-built measurements)
CONDITIONS={'dense-1cm':(.01,None,False),'dense-2cm':(.02,None,False),'sparse-1cm':(.01,SPARSE_STEP,False),
            'sparse-2cm':(.02,SPARSE_STEP,False),'sparse-2cm-measured':(.02,SPARSE_STEP,True),
            'sparse-3cm':(.03,SPARSE_STEP,False)}  # beyond the stated sensor noise: where does it stop working?
POSES=14


def session(condition,seed,folder):
    noise,step,measured=CONDITIONS[condition];rng=np.random.default_rng(seed);T=true_extrinsics();geometry=as_built(rng)
    argv=[str(folder/'none'),'--output',str(folder/'cal.json'),'--target','holes','--initial-guess',TAPE_GUESS]
    if measured:
        path=folder/'board.json'
        path.write_text(json.dumps({'holes_mm':(1000*np.array(geometry.holes)).tolist(),'markers_mm':(1000*np.array(geometry.markers)).tolist(),
                                    'hole_radius_mm':1000*geometry.hole_radius}));argv+=['--board-measured',str(path)]
    args=calibrate_rig.parser().parse_args(argv);known=calibration_board.load_geometry(args.board_measured);found=[];truths={}
    for index,pose in enumerate(random_poses(rng,POSES,T,geometry)):
        image,cloud,truth,*_=scene(pose,T,geometry,rng,noise=noise,line_step_deg=step);seen=holes.board_pose(image,K,DIST,known,offsets=True)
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
            'failed':[c['check'] for c in checks if not c['passed']]}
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


def marker_rows(seeds,out,photos=3):
    """Photos only (no LiDAR): sessions of POSES board poses, one marker really moved by 0-15 mm along an axis."""
    nominal=calibration_board.BoardGeometry();T=true_extrinsics();R_cl=T[:3,:3].T
    for seed in seeds:
        for blur in MARKER_BLUR:
            for light,level in MARKER_LIGHT:
                for shift in MARKER_SHIFT_MM:
                    rng=np.random.default_rng([seed,int(100*blur),int(100*level),shift]);k=seed%4
                    axis,sign=((0,1),(0,-1),(1,1),(1,-1))[(seed//4+seed)%4];markers=np.array(nominal.markers);markers[k,axis]+=sign*shift/1000
                    real=calibration_board.BoardGeometry(markers=tuple(map(tuple,markers)));rms=[];offsets=[]
                    for pose in random_poses(rng,POSES,T,nominal):
                        R,c=board_placement(*pose,T,nominal);clean=level*render(R_cl@R,R_cl@(c-T[:3,3]),real,background_image(rng),blur)
                        seen=[holes.board_pose(photograph(clean,rng),K,DIST,nominal,offsets=True) for _ in range(photos)]
                        seen=[s for s in seen if s is not None and s[2]<=1.5]
                        if not seen:continue
                        rms.append(float(np.median([s[2] for s in seen])));table=[s[3] for s in seen if s[3] is not None]
                        if table:offsets.append(np.median(table,axis=0).round(3).tolist())
                    with out.open('a') as stream:
                        stream.write(json.dumps({'seed':seed,'blur':blur,'light':light,'shift':shift,'marker':k,'axis':axis,'sign':sign,'rms':rms,'offsets':offsets})+'\n')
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
    spread=sub.add_parser('spread');spread.add_argument('--seed',type=int,required=True);spread.add_argument('--out',type=Path,required=True)
    sub.add_parser('spread-table').add_argument('paths',type=Path,nargs='+')
    marker=sub.add_parser('marker');marker.add_argument('--seeds',type=int,nargs='+',required=True);marker.add_argument('--out',type=Path,required=True)
    chart=sub.add_parser('marker-table');chart.add_argument('paths',type=Path,nargs='+');chart.add_argument('--limits',type=float,nargs='+',default=[8.,4.,6.,10.])
    chart.add_argument('--sigmas',type=float,nargs='+',default=[3.,2.,4.]);chart.add_argument('--blur-limit',type=float,default=1.4)
    args=p.parse_args()
    if args.command=='table':return table(args.path)
    if args.command=='spread':return spread_rows(args.seed,args.out)
    if args.command=='spread-table':return spread_table(args.paths)
    if args.command=='marker':return marker_rows(args.seeds,args.out)
    if args.command=='marker-table':return marker_table(args.paths,args.limits,args.sigmas,args.blur_limit)
    for seed in args.seeds:
        with tempfile.TemporaryDirectory() as folder:record=session(args.condition,seed,Path(folder))
        with args.out.open('a') as stream:stream.write(json.dumps(record)+'\n')
        print(args.condition,seed,record['accepted'],record.get('translation_mm'),record.get('rotation_deg'),record['failed'],flush=True)


if __name__=='__main__':main()
