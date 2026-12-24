"""One command from a bring-up recording of calibration-target holds to an accepted camera-LiDAR calibration file.

Real session (laptop, after `tools/record_raw.py --config config/profiles/hotspot.yaml --bringup --duration 300
--output D:/aethertwin/rec/calib_targets` while the monitor is moved through 12-20 holds of ~3 s each):

    .venv\\Scripts\\python.exe tools/calibrate_rig.py D:/aethertwin/rec/calib_targets --cols 7 --rows 5 --square 0.04062
        --board-size 0.543 0.324 --initial-guess 0.15,0.0,-0.05 --output config/calibration_extrinsics_640x400.json

--square and --board-size are what tools/screen_checkerboard.html prints (square width, and the
monitor's whole front face, in metres; the pattern is centred on that face). --initial-guess is the camera's
optical centre in the LiDAR frame (x forward, y left, z up, metres) from a tape measure, or a JSON file with
T_lidar_camera; it only finds and labels the board in the cloud and never enters the corner values.

With `--target holes` the target is the four-hole foam board of tools/calibration_board.py instead of the monitor
(tools/extract_hole_targets.py): no --cols/--rows/--square/--board-size, poses of ~10 s each with a wall 0.3 m or
more behind the board, --board-measured for its tape-measured positions, --preset carton for the smaller cardboard
board (give it whenever the sheets were printed with it). Each pose gives four hole centres; the
acceptance gates below are the same, plus at least four fitted poses whatever the flags say.

Steps:
 1. find the still holds in the recording once (tools/extract_calibration_targets.py detection);
 2. pass 1: board corners searched around the tape guess with the extractor's wide margins; solve
    (ingestion.calibration.calibrate_camera_lidar: RANSAC PnP, LM refinement, six-DoF observability gate);
 3. pass 2: the same holds searched again around the pass-1 result with tight margins, which keeps clutter next
    to the board (floor, stand, desk, people) out; the held-out holds stay the same; solve again;
 4. acceptance, all of which must pass or nothing is written (exit 2): enough accepted and held-out holds,
    six observed degrees of freedom within the conditioning limit, training RMSE and RANSAC inlier share,
    held-out corner error (median and max, pixels), a result within a gross-error bound of the tape guess,
    and passes 1 and 2 agreeing;
 5. write the solver's calibration JSON (K and distortion = the recorded factory intrinsics, T_lidar_camera,
    image_size, measured, calibration_id, covariance) with a `rig_calibration` provenance block, in the format
    `ingestion.live_source.load_measured_calibration` reads. An existing file is replaced only with --force,
    and its bytes are archived first in <name>.history/<sha256>.json.
`measured: true` needs the recording's capture_report.json to name real devices via the Pi capture node; a
synthetic or unlabelled recording is refused, or with --rehearsal written as `measured: false` (live mode rejects
it). The pass reports, NPZ files and acceptance.json go to --workdir (default <recording>_calibration/), also on
failure. The printed next steps copy the file to the Pi and restart the node without --bringup.
"""
from __future__ import annotations
import argparse,copy,hashlib,json,subprocess,sys
from datetime import datetime,timezone
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import calibration_board as cb,extract_calibration_targets as targets,extract_hole_targets as holes  # noqa: E402

REAL_LABEL='real devices via the Pi capture node'


def recording_provenance(recording):
    """(is_real_rig_recording, summary) from the recording's capture_report.json (written by tools/record_raw.py)."""
    path=Path(recording)/'capture_report.json'
    if not path.is_file():return False,{'capture_report':None,'why':'no capture_report.json: cannot show the frames came from the rig'}
    report=json.loads(path.read_text(encoding='utf-8'));devices=((report.get('node_identity') or {}).get('devices') or {})
    real=report.get('label')==REAL_LABEL and not devices.get('synthetic') and not report.get('error')
    return real,{'capture_report':str(path),'label':report.get('label'),'date_utc':report.get('date_utc'),'frames':report.get('frames'),
                 'bringup_uncalibrated':report.get('bringup_uncalibrated'),'error':report.get('error'),
                 'node_devices':{k:devices.get(k) for k in ('synthetic','bringup','lidar','camera') if k in devices},
                 'why':None if real else 'capture report does not name real devices via the Pi capture node'}


def rotation_deg(R):return float(np.degrees(np.arccos(np.clip((np.trace(R)-1)/2,-1,1))))


def holdout(T_lidar_camera,arrays):
    """Held-out corner reprojection with the fitted transform (pixels, and metres at each corner's depth)."""
    import cv2
    if 'validation_lidar_points' not in arrays:return None
    T=np.linalg.inv(T_lidar_camera);camera=arrays['validation_lidar_points']@T[:3,:3].T+T[:3,3]
    projected,_=cv2.projectPoints(camera,np.zeros(3),np.zeros(3),arrays['K'],arrays['distortion'])
    error=np.linalg.norm(projected.reshape(-1,2)-arrays['validation_image_points'],axis=1);metres=error*camera[:,2]/arrays['K'][0,0]
    return {'corners':int(len(error)),'median_px':float(np.median(error)),'rmse_px':float(np.sqrt(np.mean(error**2))),'max_px':float(np.max(error)),
            'median_m_at_depth':float(np.median(metres)),'max_m_at_depth':float(np.max(metres))}


def solve(arrays,measured):
    from ingestion.calibration import calibrate_camera_lidar,CalibrationDegeneracyError
    try:
        calibration,report=calibrate_camera_lidar(arrays['lidar_points'],arrays['image_points'],arrays['K'],arrays['distortion'],None,
                                                  image_size=tuple(int(v) for v in arrays['image_size']),measured=measured)
    except CalibrationDegeneracyError as exc:return None,{'error':str(exc),'diagnostics':exc.diagnostics}
    report['holdout']=holdout(calibration.T_lidar_camera,arrays);return calibration,report


def extractor(args):return holes if args.target=='holes' else targets


def run_pass(name,holds,detected,args,guess,workdir,measured,validation_holds=None):
    K,dist,image_size,source=detected
    arrays,summary=extractor(args).build_targets(holds,K,dist,image_size,args,guess,validation_holds=validation_holds,intrinsics_source=source,recording=args.recording)
    (workdir/f'{name}_targets.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
    result={'name':name,'summary':summary,'arrays':arrays,'calibration':None,'report':None}
    if arrays is None:result['error']=summary['error'];return result
    np.savez(workdir/f'{name}_targets.npz',**arrays)
    result['calibration'],result['report']=solve(arrays,measured)
    if result['calibration'] is None:result['error']=result['report']['error']
    return result


def pass2_args(args):
    tight=copy.copy(args);tight.plane_margin=args.pass2_plane_margin;tight.region_margin=args.pass2_region_margin
    tight.max_inplane_deg=args.pass2_max_inplane_deg;tight.hole_search=args.pass2_hole_search;return tight


# What to do next when a check fails, one sentence each (printed under the FAIL line, kept in acceptance.json).
ADVICE={
 'accepted holds':"Record more holds, moving the target to a new place each time, and read each rejected hold's reason in pass*_targets.json.",
 'held-out holds':'Record more holds in new places, because every fourth accepted one is set aside for scoring.',
 'board poses fitted':'Record at least six accepted board poses in different places so that four or more can be fitted.',
 'marker placement mm':'Measure all four marker-centre to hole-centre distances (271 mm) and keep all four markers in view, as the named marker is only the likeliest.',
 'marker blur median px':'Add light, hold the board still and refocus the camera, then record again.',
 'fitted board positions spread m':'Put the target further left, further right, nearer and farther between holds, not along one line.',
 'fitted board normals spread deg':'Turn the target 30 to 40 degrees left and right and tilt it 10 to 20 degrees on several holds.',
 'held-out poses that repeat a fitted pose':'Move the target to a clearly new place before every hold.',
 'solver (six-DoF observability gate)':'Record more accepted holds in clearly different places and orientations.',
 'six-DoF observability':'Record holds that differ more in place, distance and orientation.',
 'training RMSE px':'Check the target measurements and that nothing moved during a hold, then record again.',
 'RANSAC inlier share':'Read the per-hold numbers, check the target measurements and record again with the target held stiller.',
 'held-out corners':'Record more holds so that some can be set aside for scoring.',
 'held-out median px':'Check the target measurements and that camera and LiDAR are fixed to the plate, then record again.',
 'held-out max px':"Find the worst hold in pass*_targets.json and record again with the target flat, still and clear of clutter.",
 'distance from the tape guess m':'Measure the camera position from the LiDAR again with a tape and pass it as --initial-guess.',
 'rotation from the nominal axes deg':'Check that the camera faces the same way as LiDAR +X, or give --initial-guess as a JSON with its real rotation.',
 'pass 1 to pass 2 change mm':'Remove clutter next to the target and record more holds in different places.',
 'pass 1 to pass 2 change deg':'Remove clutter next to the target and record more holds in different orientations.'}


def preset_hint(args,accepted,held):
    """No hold at all accepted looks like the solver expecting the other board: said first, before anyone records again."""
    if args.target!='holes' or accepted or not held:return None
    if args.preset=='carton':return 'FIRST: is this the big board (1000 x 800 mm)? Then run this command again without --preset carton: the recording is good.'
    return 'FIRST: is this the cardboard board (800 x 640 mm)? Then run this command again with --preset carton: the recording is good.'


def evaluate(final,first,guess,args):
    """Acceptance checks for the final pass: a list of {check, value, limit, passed, advice (when failed)}."""
    advice=dict(ADVICE)  # the ruler distance is the one of the board in use
    if args.target=='holes':advice['marker placement mm']=advice['marker placement mm'].replace('271 mm',f'{cb.marker_to_hole_mm(cb.PRESETS[args.preset])[0]:.0f} mm')
    checks=[];add=lambda name,value,limit,passed:checks.append({'check':name,'value':value,'limit':limit,'passed':bool(passed),
                                                                **({} if passed else {'advice':advice[name]})})
    summary=final['summary'];add('accepted holds',summary['holds_accepted'],f">= {args.min_holds}",summary['holds_accepted']>=args.min_holds)
    add('held-out holds',len(summary['validation_holds']),f'>= {args.min_validation_holds}',len(summary['validation_holds'])>=args.min_validation_holds)
    if args.target=='holes':  # four centres a pose: fewer than four poses cannot carry a fit, whatever --min-holds says
        add('board poses fitted',len(summary['training_holds']),'>= 4',len(summary['training_holds'])>=4)
        # Two different faults, told apart over the poses: blur and dim light change from pose to pose, a marker glued in
        # the wrong place is off by the same board millimetres in all of them (every hold of a distinct pose counts).
        seen=[h for h in summary['holds'] if not h.get('reason','').startswith('same board pose')]
        place=holes.marker_placement([h['marker_offsets'] for h in seen if h.get('marker_offsets')])
        add('marker placement mm',place,f'<= {args.max_marker_offset_mm} mm or within {args.marker_offset_sigmas} standard errors, all four markers in >= 4 poses',
            place is not None and place['poses']>=4 and not (place['mm']>args.max_marker_offset_mm and place['mm']>args.marker_offset_sigmas*place['standard_error_mm']))
        blur=[h['pnp_rms_px'] for h in seen];blur=float(np.median(blur)) if blur else None
        add('marker blur median px',blur,f'<= {args.max_marker_rms_px}',blur is not None and blur<=args.max_marker_rms_px)
    # What the pose set can observe. Holds of one pose were already counted once (count_each_pose_once).
    poses={h['hold']:h for h in summary['holds'] if h['accepted']};fitted=[poses[i] for i in summary['training_holds']]
    normals,positions=targets.pose_spread([h['board_R'] for h in fitted],[h['board_t_m'] for h in fitted])
    add('fitted board positions spread m',positions,f'>= {args.min_position_spread_m}',positions>=args.min_position_spread_m)
    add('fitted board normals spread deg',normals,f'>= {args.min_normal_spread_deg}',normals>=args.min_normal_spread_deg)
    twins=[i for i in summary['validation_holds'] if any(np.linalg.norm(np.subtract(poses[i]['board_t_m'],h['board_t_m']))<=args.same_pose_m
           and targets.turn_deg(np.array(poses[i]['board_R']),np.array(h['board_R']))<=args.same_pose_deg for h in fitted)]
    add('held-out poses that repeat a fitted pose',len(twins),'== 0',not twins)
    report=final['report']
    if final['calibration'] is None:
        add('solver (six-DoF observability gate)',final.get('error'),'solved and fully observable',False);return checks
    observability=report['observability']
    add('six-DoF observability',{'rank':observability['scaled_jacobian_rank'],'scaled_condition_number':observability['scaled_jacobian_condition_number']},
        f"rank 6, condition <= {observability['max_scaled_condition_number']:g}",True)  # the solver refuses otherwise
    add('training RMSE px',report['reprojection_point_rmse_pixels'],f'<= {args.max_train_rmse_px}',report['reprojection_point_rmse_pixels']<=args.max_train_rmse_px)
    share=report['inliers']/report['unique_observations'];add('RANSAC inlier share',share,f'>= {args.min_inlier_share}',share>=args.min_inlier_share)
    held=report['holdout']
    if held is None:add('held-out corners',None,'present',False)
    else:
        add('held-out median px',held['median_px'],f'<= {args.max_holdout_median_px}',held['median_px']<=args.max_holdout_median_px)
        add('held-out max px',held['max_px'],f'<= {args.max_holdout_px}',held['max_px']<=args.max_holdout_px)
    T=final['calibration'].T_lidar_camera;shift=float(np.linalg.norm(T[:3,3]-guess[:3,3]));turn=rotation_deg(T[:3,:3]@guess[:3,:3].T)
    add('distance from the tape guess m',shift,f'<= {args.max_guess_deviation_m}',shift<=args.max_guess_deviation_m)
    add('rotation from the nominal axes deg',turn,f'<= {args.max_guess_deviation_deg}',turn<=args.max_guess_deviation_deg)
    if first is not final and first['calibration'] is not None:
        P=first['calibration'].T_lidar_camera;move=float(np.linalg.norm(T[:3,3]-P[:3,3]));spin=rotation_deg(T[:3,:3]@P[:3,:3].T)
        add('pass 1 to pass 2 change mm',1000*move,f'<= {args.max_pass_change_mm}',1000*move<=args.max_pass_change_mm)
        add('pass 1 to pass 2 change deg',spin,f'<= {args.max_pass_change_deg}',spin<=args.max_pass_change_deg)
    return checks


def git_commit():
    try:return subprocess.run(['git','-C',str(ROOT),'rev-parse','HEAD'],capture_output=True,text=True,timeout=10).stdout.strip() or None
    except (OSError,subprocess.SubprocessError):return None


def manifest_sha256(recording):
    path=Path(recording)/'manifest.json'
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def calibration_document(final,first,checks,provenance,args,measured):
    report=dict(final['report']);summary=final['summary']
    def brief(result):
        if result['calibration'] is None:return {'pass':result['name'],'error':result.get('error')}
        r=result['report'];return {'pass':result['name'],'holds_accepted':result['summary']['holds_accepted'],'T_lidar_camera':r['T_lidar_camera'],
            'training_rmse_px':r['reprojection_point_rmse_pixels'],'inliers':r['inliers'],'observations':r['observations'],'holdout':r['holdout']}
    report['rig_calibration']={'schema_version':1,'tool':'tools/calibrate_rig.py','created_utc':datetime.now(timezone.utc).isoformat(),
        'git_commit':git_commit(),'evidence':'measured on the rig from the named recording' if measured else 'REHEARSAL: not a rig measurement; live mode rejects it',
        'recording':str(args.recording),'recording_manifest_sha256':manifest_sha256(args.recording),'recording_provenance':provenance,
        'target':summary.get('target') or {'kind':'screen checkerboard (tools/screen_checkerboard.html), pattern centred on the monitor face',
                  'inner_corners':[args.cols,args.rows],'square_m':args.square,'board_size_m':list(args.board_size)},
        'intrinsics_source':summary['intrinsics_source'],'initial_guess':args.initial_guess,'initial_guess_used_for':summary['initial_guess_used_for'],
        'holds':{'found':summary['holds_found'],'accepted':summary['holds_accepted'],'training':summary['training_holds'],'validation':summary['validation_holds'],
                 'per_hold':[{k:h.get(k) for k in ('hold','first_frame','frames','camera_distance_m','pnp_rms_px',
                              *(('plane_points','plane_rms_m','pattern_score','returns_per_m2','rim_rms_m') if args.target=='holes' else
                                ('plane_inliers','plane_rms_m','extent_ratio','edges_used')),'accepted','reason')} for h in summary['holds']]},
        'holdout':report['holdout'],'passes':[brief(first)]+([brief(final)] if final is not first else []),
        'acceptance':{'passed':all(c['passed'] for c in checks),'checks':checks},
        'covariance_note':'covariance_se3 assumes independent pixel errors; board-edge errors in the LiDAR are correlated, so the held-out error is the better guide'}
    return report


def install(document,output,force):
    """Write `document` at `output`; an existing file needs force and is archived first (as calibrate_camera_lidar does)."""
    from ingestion.calibration import _publish
    output=Path(output)
    if output.exists() and not force:raise FileExistsError(f'{output} exists; pass --force to replace it (the old file is archived in {output.stem}.history/)')
    _publish(document,output);return document['publication']


def parser():
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0],formatter_class=argparse.RawDescriptionHelpFormatter,epilog=__doc__.split('\n',1)[1])
    p.add_argument('recording',type=Path);p.add_argument('--output',type=Path,required=True,help='Calibration JSON to write, e.g. config/calibration_extrinsics_640x400.json')
    p.add_argument('--target',choices=('checkerboard','holes'),default='checkerboard',
                   help='checkerboard: the monitor (needs --cols --rows --square --board-size); holes: tools/calibration_board.py')
    holes.add_arguments(targets.add_target_arguments(p,checkerboard=False))
    p.add_argument('--pass2-hole-search',type=float,default=.06)
    p.add_argument('--workdir',type=Path,help='Pass reports and NPZ files (default: <recording>_calibration next to the recording)')
    p.add_argument('--force',action='store_true',help='Replace an existing output (its bytes are archived first)')
    p.add_argument('--rehearsal',action='store_true',help='Accept a synthetic or unlabelled recording and write measured: false')
    p.add_argument('--single-pass',action='store_true',help='Skip pass 2')
    p.add_argument('--pass2-plane-margin',type=float,default=.06);p.add_argument('--pass2-region-margin',type=float,default=.08)
    p.add_argument('--pass2-max-inplane-deg',type=float,default=5.)
    p.add_argument('--min-holds',type=int,default=10);p.add_argument('--min-validation-holds',type=int,default=2)
    p.add_argument('--max-train-rmse-px',type=float,default=2.);p.add_argument('--min-inlier-share',type=float,default=.75)
    p.add_argument('--max-holdout-median-px',type=float,default=2.);p.add_argument('--max-holdout-px',type=float,default=6.)
    # Synthetic study (tests/hole_calibration_study.py spread): 8 fitted poses spread under 0.1 m in their weaker
    # direction were over 15 mm wrong in 29-53% of sets, at 0.2 m or more in under 2%. Board-normal spread did not
    # change the error there; 2 deg (five times what truly parallel boards measure) only guards against effects the
    # simulation lacks, which parallel boards cannot average out.
    p.add_argument('--min-position-spread-m',type=float,default=.2);p.add_argument('--min-normal-spread-deg',type=float,default=2.)
    # Board poses only (tests/hole_calibration_study.py marker, 0.6-1.1 px blur, normal and dim light; limits chosen on
    # seeds 0-7, rates from seeds 100-111): correct boards refused 3 of 72 sessions for placement, one marker 5 mm out
    # 17, 10 mm out 60, 15 mm out 69. The named marker was the moved one in only 85 of 144. Correct boards fit to at
    # most 1.33 px median, so the pixel limit only stops pictures too poor to use. An offset common to all four markers
    # fits perfectly and no gate can see it.
    p.add_argument('--max-marker-offset-mm',type=float,default=8.);p.add_argument('--marker-offset-sigmas',type=float,default=3.)
    p.add_argument('--max-marker-rms-px',type=float,default=1.4)
    p.add_argument('--max-guess-deviation-m',type=float,default=.15);p.add_argument('--max-guess-deviation-deg',type=float,default=15.)
    p.add_argument('--max-pass-change-mm',type=float,default=20.);p.add_argument('--max-pass-change-deg',type=float,default=1.)
    return p


def next_steps(output):
    name=Path(output).name
    return '\n'.join(['Next steps:',
        f'  1. Copy the same bytes to the Pi (node and laptop compare SHA-256), from Git Bash in the repo:',
        f'       PI=labpi@<pi address from tools/rig.py find> deployment/lab/lab_sync.sh push-secret config/{name}',
        '  2. Restart the capture service WITHOUT --bringup (refused unless the file is on both ends):',
        '       python tools/rig.py node restart --live',
        '  3. Record the commissioning scan with the calibrated node (docs/LAB_DAY.md step 6); live mode needs the twin built from it.',
        '  4. Keep the mount rigid: a knock to the camera or LiDAR voids this calibration (re-record and rerun).'])


def main(argv=None):
    cli=parser();args=cli.parse_args(argv)
    missing=['--'+k.replace('_','-') for k in ('cols','rows','square','board_size') if getattr(args,k) is None]
    if args.target=='checkerboard' and missing:cli.error(f"--target checkerboard needs {' '.join(missing)}")
    real,provenance=recording_provenance(args.recording)
    if not real and not args.rehearsal:
        print(f"Refusing: {provenance['why']}. Record with tools/record_raw.py --bringup, or pass --rehearsal (writes measured: false).",file=sys.stderr);return 2
    measured=bool(real)
    if args.output.exists() and not args.force:print(f'Refusing: {args.output} exists; pass --force (the old file is archived).',file=sys.stderr);return 2
    workdir=args.workdir or args.recording.parent/f'{args.recording.name}_calibration';workdir.mkdir(parents=True,exist_ok=True)
    guess=targets.initial_guess(args.initial_guess)
    holds_found,K,dist,image_size,source=extractor(args).detect_holds(args.recording,args);detected=(K,dist,image_size,source)
    print(f'{len(holds_found)} still holds found',flush=True)
    first=run_pass('pass1',holds_found,detected,args,guess,workdir,measured);final=first
    if first['calibration'] is not None and not args.single_pass:
        final=run_pass('pass2',holds_found,detected,pass2_args(args),first['calibration'].T_lidar_camera,workdir,measured,
                       validation_holds=set(first['summary']['validation_holds']))
    checks=evaluate(final,first,guess,args);accepted=all(c['passed'] for c in checks)
    summary={'accepted':accepted,'measured':measured,'checks':checks,'passes':[{'pass':r['name'],'error':r.get('error'),
             'holds_accepted':r['summary']['holds_accepted'],'T_lidar_camera':None if r['calibration'] is None else r['calibration'].T_lidar_camera.tolist()}
             for r in ([first,final] if final is not first else [first])]}
    (workdir/'acceptance.json').write_text(json.dumps(summary,indent=2,default=str),encoding='utf-8')
    for c in checks:
        print(f"  {'ok  ' if c['passed'] else 'FAIL'} {c['check']}: {c['value'] if not isinstance(c['value'],float) else round(c['value'],4)} ({c['limit']})")
        if not c['passed']:print(f"       -> {c['advice']}")
    if not accepted:
        where=(f'{cb.STAND[args.preset]} (docs/HARDWARE_SETUP.md 7b).' if args.target=='holes' else
               'Screen from about 1 m to 2.5 m, spread left and right (docs/LAB_DAY.md step 5).')
        if hint:=preset_hint(args,final['summary']['holds_accepted'],len(holds_found)):print(hint,file=sys.stderr)
        print(f"NOT accepted: nothing written. Do what the line under each FAIL says; per-hold reasons: {workdir} (pass*_targets.json). {where}",
              file=sys.stderr);return 2
    document=calibration_document(final,first,checks,provenance,args,measured)
    try:install(document,args.output,args.force)
    except FileExistsError as exc:print(f'Refusing: {exc}',file=sys.stderr);return 2
    T=np.asarray(document['T_lidar_camera']);held=document['holdout']
    print(f"Accepted ({'MEASURED' if measured else 'REHEARSAL, measured: false'}): wrote {args.output} ({document['calibration_id']})")
    print(f"  camera in LiDAR frame: {np.round(T[:3,3],4).tolist()} m; held-out median {held['median_px']:.2f} px over {held['corners']} corners")
    if measured:print(next_steps(args.output))
    return 0


if __name__=='__main__':sys.exit(main())
