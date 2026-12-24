"""Camera-LiDAR correspondences from holds of the four-hole board (tools/calibration_board.py).

Image: the ArUco markers give the board pose with the recorded factory intrinsics, and the four hole centres are
projected from it. LiDAR: all sweeps of a hold are accumulated; a plane is fitted near the pose predicted from the
--initial-guess; every ray is moved along itself onto that plane (range noise leaves the in-plane position alone); the
known four-hole layout is found on it (coarse search, then circles of the known radius fitted to the hole rims).
A pose is rejected with a reason, never completed by guesswork, when any hole has returns inside it, something in
front of it, a part through which nothing is seen behind the board, or a rim that disagrees with the layout. So the
board needs a surface behind it (a wall 0.3 m or more back) to return the rays that pass through the holes.

Used through `tools/calibrate_rig.py --target holes`; the CLI below writes the NPZ and report like
tools/extract_calibration_targets.py. SYNTHETIC evidence only so far: never run on the real sensors.
"""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import calibration_board as cb,extract_calibration_targets as targets  # noqa: E402

CELL=.01  # coarse search grid, metres
RIM_BINS=60  # directions around a hole (6 degrees, 1 cm of rim)
TARGET_KIND='four-hole board with ArUco markers (tools/calibration_board.py)'


def fit_markers(found,K,dist,geometry):
    """(rvec,tvec,rms px) of the board pose that best explains the (marker index, 4x2 corners) in `found`, or None."""
    import cv2
    points=np.vstack([geometry.marker_corners(i) for i,_ in found]);pixels=np.vstack([c for _,c in found]).astype(np.float64)
    ok,rvec,tvec=cv2.solvePnP(points,pixels,K,dist,flags=cv2.SOLVEPNP_IPPE)
    if not ok:return None
    rvec,tvec=cv2.solvePnPRefineLM(points,pixels,K,dist,rvec,tvec)
    projected,_=cv2.projectPoints(points,rvec,tvec,K,dist)
    return rvec.reshape(3),tvec.reshape(3),float(np.sqrt(np.mean(np.sum((projected.reshape(-1,2)-pixels)**2,axis=1))))


def leave_one_out(found,K,dist,geometry):
    """Where each of the four markers is seen when the pose comes from the other three: 4x3 rows
    [dx mm, dy mm (board frame, from its declared centre), rms px of the three-marker fit]."""
    import cv2
    rows=np.zeros((4,3))
    for index,corners in found:
        pose=fit_markers([f for f in found if f[0]!=index],K,dist,geometry)
        if pose is None:return None
        R=targets.rotation(pose[0]);rays=np.c_[cv2.undistortPoints(corners.reshape(-1,1,2).astype(np.float64),K,dist).reshape(-1,2),np.ones(4)]
        seen=(rays*((R[:,2]@pose[1])/(rays@R[:,2]))[:,None]-pose[1])@R
        rows[index]=[*(1000*(seen[:,:2].mean(0)-np.array(geometry.markers[index]))),pose[2]]
    return rows


def marker_placement(offsets):
    """Which marker disagrees with its declared place, and by how much, over many board poses.

    A marker glued in the wrong place is wrong by the same board millimetres in every pose, while blur and pixel noise
    change from pose to pose: so the mean offset is judged against its own standard error. Under this near-affine view
    every marker's offset has about the same size when one is wrong; the one named is the one without which the other
    three fit best.
    """
    A=np.asarray(offsets,float)
    if len(A)<2:return None
    k=int(np.argmin(np.median(A[:,:,2],axis=0)));mean=A[:,k,:2].mean(0);se=float(np.linalg.norm(A[:,k,:2].std(0,ddof=1))/np.sqrt(len(A)))
    words=[f"{abs(v):.0f} mm towards {sign}{axis}" for v,axis in zip(mean,'xy') for sign in ['+' if v>0 else '-'] if abs(v)>=.5*np.abs(mean).max()]
    return {'marker':f'id {cb.MARKER_IDS[k]} ({cb.CORNER_NAMES[k]})','mm':float(np.linalg.norm(mean)),'standard_error_mm':se,
            'direction':' and '.join(words),'poses':int(len(A))}


def board_pose(image,K,dist,geometry,offsets=False):
    """(rvec,tvec,rms px) of the board in the camera frame from at least three of its markers, or None.

    With `offsets` a fourth item follows: leave_one_out's table when all four markers are seen, else None.
    """
    import cv2
    gray=cv2.cvtColor(np.asarray(image,np.uint8),cv2.COLOR_RGB2GRAY)
    parameters=cv2.aruco.DetectorParameters();parameters.cornerRefinementMethod=cv2.aruco.CORNER_REFINE_SUBPIX;parameters.cornerRefinementWinSize=3
    # At 3 m a marker is only 15 px wide and its cells 2.5 px: doubling the image makes all four detectable again.
    up=cv2.resize(gray,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
    corners,ids,_=cv2.aruco.ArucoDetector(cb.aruco_dictionary(),parameters).detectMarkers(up)
    if ids is None:return None
    ids=[int(v) for v in np.ravel(ids)];found=[(cb.MARKER_IDS.index(i),(c.reshape(4,2)+.5)/2-.5) for i,c in zip(ids,corners) if i in cb.MARKER_IDS and ids.count(i)==1]
    if len(found)<3:return None
    pose=fit_markers(found,K,dist,geometry)
    if pose is None or not offsets:return pose
    return (*pose,leave_one_out(found,K,dist,geometry) if len(found)==4 else None)


def board_frame(predicted,normal,centre):
    """(origin,x,y) on the fitted plane: the predicted board centre and its right and down directions."""
    origin=predicted.mean(0);origin=origin-((origin-centre)@normal)*normal
    x=(predicted[1]-predicted[0]);x=x-(x@normal)*normal;x/=np.linalg.norm(x);y=np.cross(normal,x)
    if y@(predicted[3]-predicted[0])<0:y=-y
    return origin,x,y


def coarse_search(flat,geometry,args):
    """(score 0-1, theta, shift) of the four-disc layout on the plane: empty discs surrounded by returns."""
    import cv2
    holes=np.array(geometry.holes);r=geometry.hole_radius;outer=1.4*r;reach=float(np.linalg.norm(holes,axis=1).max())+outer
    half=reach+args.hole_search;n=int(np.ceil(2*half/CELL))+1;occupied=np.zeros((n,n),np.float32)
    index=np.round((flat+half)/CELL).astype(int);index=index[np.all((index>=0)&(index<n),axis=1)];occupied[index[:,1],index[:,0]]=1
    occupied=cv2.dilate(occupied,np.ones((3,3),np.uint8))
    m=int(np.ceil(reach/CELL));gx,gy=np.meshgrid(np.arange(-m,m+1)*CELL,np.arange(-m,m+1)*CELL);best=(-1.,0.,np.zeros(2))
    pad=(n-1)//2-m
    for theta in np.radians(np.arange(-args.max_inplane_deg,args.max_inplane_deg+1e-9,1.)):
        c,s=np.cos(theta),np.sin(theta);template=np.zeros(gx.shape,np.float32)
        for hx,hy in holes@np.array([[c,s],[-s,c]]):
            d=np.hypot(gx-hx,gy-hy);disc=d<=.85*r;ring=(d>=1.1*r)&(d<=outer)
            template[ring]+=.25/ring.sum();template[disc]-=.25/disc.sum()
        score=cv2.matchTemplate(occupied,template,cv2.TM_CCORR)
        at=np.unravel_index(int(np.argmax(score)),score.shape)
        if score[at]>best[0]:best=(float(score[at]),float(theta),(np.array([at[1],at[0]])-pad)*CELL)
    return best


def rim_points(flat,centre,radius,bins=RIM_BINS):
    """The innermost return in each direction around a hole: (points, bin index)."""
    d=flat-centre;distance=np.hypot(d[:,0],d[:,1]);near=(distance>radius-.035)&(distance<radius+.045)
    if not near.any():return np.empty((0,2)),np.empty(0,int)
    d,distance,points=d[near],distance[near],flat[near]
    which=(np.floor((np.arctan2(d[:,1],d[:,0])+np.pi)/(2*np.pi)*bins).astype(int))%bins
    order=np.lexsort((distance,which));which,points=which[order],points[order];first=np.r_[True,which[1:]!=which[:-1]]
    return points[first],which[first]


def fit_circle(points,radius,start,iterations=10):
    """Centre of a circle of fixed radius (Huber-weighted Gauss-Newton)."""
    centre=np.array(start,float)
    for _ in range(iterations):
        d=centre-points;length=np.linalg.norm(d,axis=1);residual=length-radius;J=d/length[:,None]
        w=np.minimum(1.,.006/np.maximum(np.abs(residual),1e-9))
        step=np.linalg.lstsq(J*w[:,None],-residual*w,rcond=None)[0];centre+=step
        if np.linalg.norm(step)<1e-6:break
    return centre


def fit_layout(flat,geometry,theta,shift,iterations=8):
    """Refine (theta,shift) of the whole layout on all four rims, with a common rim-radius bias b.

    The innermost return of a direction lies, on average, a little outside the true edge (finite point spacing), so
    the radius is fitted as r + b; the bias is the same all round a hole and does not move its centre.
    """
    holes=np.array(geometry.holes);bias=.004
    for _ in range(iterations):
        c,s=np.cos(theta),np.sin(theta);centres=holes@np.array([[c,s],[-s,c]])+shift
        rims=[rim_points(flat,centre,geometry.hole_radius+bias)[0] for centre in centres]
        if min(len(p) for p in rims)<10:return None
        for _ in range(3):
            c,s=np.cos(theta),np.sin(theta);rows=[];residual=[]
            for hole,points in zip(holes,rims):
                centre=hole@np.array([[c,s],[-s,c]])+shift;d=centre-points;length=np.linalg.norm(d,axis=1);u=d/length[:,None]
                turn=hole@np.array([[-s,c],[-c,-s]])
                rows.append(np.c_[u@turn,u,-np.ones(len(u))]);residual.append(length-geometry.hole_radius-bias)
            J=np.vstack(rows);e=np.concatenate(residual);w=np.minimum(1.,.006/np.maximum(np.abs(e),1e-9))
            step=np.linalg.lstsq(J*w[:,None],-e*w,rcond=None)[0];theta+=step[0];shift=shift+step[1:3];bias+=step[3]
    c,s=np.cos(theta),np.sin(theta);centres=holes@np.array([[c,s],[-s,c]])+shift
    return centres,float(theta),shift,float(bias),float(np.sqrt(np.mean(np.minimum(np.abs(e),.03)**2)))


def check_hole(name,hole,flat,behind,front,density,geometry,bias,args):
    """(problem or None, numbers) for one fitted hole; `density` is on-plane returns per square metre."""
    r=geometry.hole_radius
    def within(points,radius):return points[np.hypot(*(points-hole).T)<radius] if len(points) else points
    core=r-args.hole_edge_margin;expected=density*np.pi*core**2
    filled=len(within(flat,core))/expected;blocked=len(within(front,r))/expected
    seen=within(behind,.8*r);d=seen-hole
    sectors=np.bincount((np.floor((np.arctan2(d[:,1],d[:,0])+np.pi)/(np.pi/4)).astype(int))%8,minlength=8)/(density*np.pi*(.8*r)**2/8)
    rim,which=rim_points(flat,hole,r+bias);rim_ok=np.abs(np.hypot(*(rim-hole).T)-r-bias)<.02;which=np.sort(which[rim_ok])
    coverage=len(which)/RIM_BINS;gap=float(np.max(np.diff(np.r_[which,which[:1]+RIM_BINS]))*360/RIM_BINS) if len(which) else 360.
    free=fit_circle(rim[rim_ok],r+bias,hole) if rim_ok.sum()>=10 else None
    off=None if free is None else float(np.linalg.norm(free-hole))
    numbers={'filled':float(filled),'blocked':float(blocked),'see_through_min_sector':float(sectors.min()),'rim_coverage':float(coverage),
             'rim_gap_deg':gap,'centre_disagreement_m':off}
    problem=None
    if blocked>args.max_hole_filled:problem='something is in front of it'
    elif filled>args.max_hole_filled:problem='it has returns inside (covered, or not a hole)'
    elif sectors.min()<args.min_see_through:problem='nothing is seen through part of it (covered, or nothing behind the board)'
    elif coverage<args.min_rim_coverage or gap>args.max_rim_gap_deg:problem=f'its edge is seen over only {coverage:.0%} of the circle'
    elif off is None or off>args.max_hole_disagreement:problem=f'its own circle centre disagrees with the four-hole layout by {1000*(off or 0):.0f} mm'
    return (None if problem is None else f'hole {name}: {problem}'),numbers


def holes_on_plane(points,predicted,centre,normal,geometry,args):
    """(centres 4x3 or None, quality) for one plane hypothesis."""
    if normal@centre<0:normal=-normal  # away from the sensor
    # Refit on everything near the plane with a noise-adapted threshold.
    origin,x,y=board_frame(predicted,normal,centre);half=np.array([geometry.width,geometry.height])/2
    for _ in range(3):
        signed=(points-centre)@normal;near=np.abs(signed)<=.08
        flat=np.c_[(points-origin)@x,(points-origin)@y];near&=np.all(np.abs(flat)<=half+args.region_margin,axis=1)
        if near.sum()<args.min_points:return None,{'reason':f'only {int(near.sum())} LiDAR points near the board plane'}
        sigma=float(1.4826*np.median(np.abs(signed[near]-np.median(signed[near]))))
        threshold=float(np.clip(3*sigma,args.plane_threshold,.07));inliers=near&(np.abs(signed)<=threshold)
        centre=points[inliers].mean(0);normal=np.linalg.svd(points[inliers]-centre,full_matrices=False)[2][2]
        if normal@centre<0:normal=-normal
        origin,x,y=board_frame(predicted,normal,centre)
    signed=(points-centre)@normal
    moved=points*((normal@centre)/(points@normal))[:,None]  # along each ray onto the plane
    flat=np.c_[(moved-origin)@x,(moved-origin)@y]
    on=flat[np.abs(signed)<=threshold];behind=flat[signed>max(.12,threshold)];front=flat[signed<-threshold-.01]
    score,theta,shift=coarse_search(on,geometry,args)
    quality={'plane_points':int(len(on)),'plane_rms_m':float(np.sqrt(np.mean(np.minimum(signed[np.abs(signed)<=threshold]**2,threshold**2)))),
             'plane_threshold_m':threshold,'pattern_score':score}
    if score<args.min_pattern_score:return None,{**quality,'reason':f'no four-hole pattern on the plane (score {score:.2f})'}
    fitted=fit_layout(on,geometry,theta,shift)
    if fitted is None:return None,{**quality,'reason':'a hole has no visible edge'}
    centres,theta,shift,bias,rms=fitted
    # Returns per square metre on the board face around the holes (the rings the fit relies on).
    r=geometry.hole_radius;area=0;count=0
    for hole in centres:
        d=np.hypot(*(on-hole).T);count+=int(((d>1.1*r)&(d<1.35*r)).sum());area+=np.pi*r*r*(1.35**2-1.1**2)
    density=count/area
    quality.update(inplane_correction_deg=float(np.degrees(theta)),shift_from_guess_m=float(np.linalg.norm(shift)),rim_bias_m=bias,rim_rms_m=rms,
                   returns_per_m2=float(density),holes={})
    if density<args.min_returns_per_m2:  # also keeps the per-hole shares below from dividing by nothing
        return None,{**quality,'reason':f'hole edges cannot be judged with {density:.0f} returns per square metre'}
    problems=[]
    for name,hole in zip(cb.CORNER_NAMES,centres):
        problem,quality['holes'][name]=check_hole(name,hole,on,behind,front,density,geometry,bias,args)
        if problem:problems.append(problem)
    if not args.min_rim_bias<=bias<=args.max_rim_bias:
        problems.append(f'the hole rim sits {1000*bias:+.0f} mm from the declared radius: measure the hole radius, and if it is right, '
                        'save the recording and report this value (a real LiDAR beam may shift the edge)')
    if problems:return None,{**quality,'reason':'; '.join(problems)}
    return np.array([origin+u*x+v*y for u,v in centres]),quality


def lidar_holes(points,predicted,geometry,args,rng):
    """Hole centres in the LiDAR frame, ordered like `predicted` (4x3: TL, TR, BR, BL), or (None, why).

    The guess only says where to look and which hole is which; the centres come from the returns.
    """
    middle=predicted.mean(0);normal=np.cross(predicted[1]-predicted[0],predicted[3]-predicted[0]);normal/=np.linalg.norm(normal)
    if normal@middle<0:normal=-normal
    # Keep every ray that passes the predicted board (with margin), at any range: returns behind it prove a hole.
    along=points@normal;keep=along>.2;points=points[keep]
    crossing=points*((normal@middle)/along[keep])[:,None]
    reach=float(np.hypot(geometry.width,geometry.height))/2+args.region_margin
    points=points[np.linalg.norm(crossing-middle,axis=1)<=reach]
    local=points-middle;candidates=points[(np.abs(local@normal)<=args.plane_margin)&(np.linalg.norm(local,axis=1)<=reach)]
    if len(candidates)<args.min_points:return None,{'reason':f'only {len(candidates)} LiDAR points near the predicted board'}
    gate=np.cos(np.radians(args.max_normal_deg));tried=[];best=None
    for attempt in range(args.max_planes):
        if len(candidates)<args.min_points:break
        sample=candidates if len(candidates)<=6000 else candidates[rng.choice(len(candidates),6000,replace=False)]
        fitted=targets.fit_plane(sample,args.plane_threshold,args.ransac_iterations,rng,accept=lambda n:abs(float(n@normal))>=gate)
        if fitted is None:break
        centre,plane,_=fitted;centres,quality=holes_on_plane(points,predicted,centre,plane,geometry,args)
        quality['plane_attempt']=attempt
        if centres is not None:
            if tried:quality['rejected_planes']=tried
            return centres,quality
        tried.append(f"plane {attempt}: {quality['reason']}")
        if best is None or quality.get('pattern_score',0)>best.get('pattern_score',0):best=quality
        candidates=candidates[np.abs((candidates-centre)@plane)>.05]
    if best is None:return None,{'reason':'no board-like plane (no hole pattern to look for)'}
    return None,{**best,'rejected_planes':tried}


def detect_holds(recording,args):
    """Still board poses seen by the markers: (holds, K, distortion, image_size, intrinsics_source)."""
    geometry=cb.load_geometry(args.board_measured,args.preset)
    return targets.detect_holds(recording,args,pose_of=lambda image,K,dist:board_pose(image,K,dist,geometry,offsets=True))


def build_targets(holds,K,dist,image_size,args,guess,*,validation_holds=None,intrinsics_source=None,recording=None):
    """(arrays or None, summary) like targets.build_targets, with the four hole centres of each accepted hold."""
    import cv2
    rng=np.random.default_rng(args.seed);geometry=cb.load_geometry(args.board_measured,args.preset);model=geometry.hole_points()
    accepted=[];report=[];holds=targets.merge_split_holds(holds,args)
    for index,hold in enumerate(holds):
        rvec=np.median(np.array([p[0] for p in hold['poses']]),axis=0);tvec=np.median(np.array([p[1] for p in hold['poses']]),axis=0)
        image=cv2.projectPoints(model,rvec,tvec,K,dist)[0].reshape(4,2)
        predicted=(model@targets.rotation(rvec).T+tvec)@guess[:3,:3].T+guess[:3,3]
        centres,quality=lidar_holes(np.vstack(hold['clouds']).astype(float),predicted,geometry,args,rng)
        entry={'hold':index,'first_frame':hold['first_frame'],'frames':len(hold['poses']),'camera_distance_m':float(np.linalg.norm(tvec)),
               'pnp_rms_px':float(np.median([p[2] for p in hold['poses']])),'board_R':targets.rotation(rvec).tolist(),'board_t_m':tvec.tolist(),**quality}
        seen=[p[3] for p in hold['poses'] if len(p)>3 and p[3] is not None]
        entry['marker_offsets']=np.median(seen,axis=0).tolist() if seen else None
        inside=bool(np.all((image>=0)&(image<=np.asarray(image_size)-1)))
        if centres is not None and not inside:entry['reason']='a hole centre is outside the image'
        entry['accepted']=centres is not None and inside;report.append(entry)
        if entry['accepted']:accepted.append((index,centres,image))
    targets.count_each_pose_once(report,args);accepted=[a for a in accepted if report[a[0]]['accepted']]
    if validation_holds is None:
        validation_holds={a[0] for i,a in enumerate(accepted) if args.holdout_every and (i+1)%args.holdout_every==0}
    validation=[a for a in accepted if a[0] in validation_holds];training=[a for a in accepted if a[0] not in validation_holds]
    summary={'schema_version':1,'recording':None if recording is None else str(recording),'intrinsics_source':intrinsics_source,
             'target':{'kind':TARGET_KIND,'preset':args.preset,'holes_m':[list(h) for h in geometry.holes],'hole_radius_m':geometry.hole_radius,
                       'markers_m':[list(m) for m in geometry.markers],'marker_size_m':geometry.marker_size,
                       'as_built_file':None if args.board_measured is None else str(args.board_measured)},
             'holds_found':len(holds),'holds_accepted':len(accepted),'training_holds':[a[0] for a in training],
             'validation_holds':[a[0] for a in validation],'initial_guess_used_for':'board search region and hole labelling only','holds':report}
    if len(accepted)<2 or not training:
        summary['error']=f'Only {len(accepted)} usable holds (need >=4 training and 1 held out)';return None,summary
    arrays={'lidar_points':np.vstack([c for _,c,_ in training]),'image_points':np.vstack([p for _,_,p in training]),
            'K':K,'distortion':dist,'image_size':np.asarray(image_size)}
    if validation:
        arrays.update(validation_lidar_points=np.vstack([c for _,c,_ in validation]),validation_image_points=np.vstack([p for _,_,p in validation]))
    summary.update(training_landmarks=int(len(arrays['lidar_points'])),validation_landmarks=int(4*len(validation)))
    return arrays,summary


def add_arguments(p):
    """Options of the four-hole board only; holds and plane options are the shared ones of extract_calibration_targets."""
    p.add_argument('--board-measured',type=Path,help='As-built JSON of the four-hole board, millimetres (tools/calibration_board.py)')
    p.add_argument('--preset',choices=sorted(cb.PRESETS),default='standard',help='Which four-hole board was built (tools/calibration_board.py)')
    p.add_argument('--hole-search',type=float,default=.3,help='Search the hole pattern this far from the predicted place, metres')
    p.add_argument('--min-pattern-score',type=float,default=.3);p.add_argument('--min-returns-per-m2',type=float,default=800.)
    p.add_argument('--hole-edge-margin',type=float,default=.025);p.add_argument('--max-hole-filled',type=float,default=.08)
    p.add_argument('--min-see-through',type=float,default=.15);p.add_argument('--min-rim-coverage',type=float,default=.55)
    # The innermost return lies 3 to 13 mm outside a true rim (32 synthetic poses, dense and sparse scans); a hole
    # 20 mm too small always read below -3 mm, one 15 mm too large 17 mm or more.
    p.add_argument('--min-rim-bias',type=float,default=-.002);p.add_argument('--max-rim-bias',type=float,default=.018)
    p.add_argument('--max-rim-gap-deg',type=float,default=45.);p.add_argument('--max-hole-disagreement',type=float,default=.015)
    return p


def parser():
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('recording',type=Path);p.add_argument('--output',type=Path,required=True,help='Output .npz (a .json report is written next to it)')
    return add_arguments(targets.add_target_arguments(p,checkerboard=False))


def main(argv=None):
    args=parser().parse_args(argv)
    holds,K,dist,image_size,source=detect_holds(args.recording,args)
    arrays,summary=build_targets(holds,K,dist,image_size,args,targets.initial_guess(args.initial_guess),intrinsics_source=source,recording=args.recording)
    args.output.parent.mkdir(parents=True,exist_ok=True);report=args.output.with_suffix('.json')
    report.write_text(json.dumps(summary,indent=2),encoding='utf-8')
    if arrays is None:raise SystemExit(f"{summary['error']}; see {report} for each hold's reason")
    np.savez(args.output,**arrays)
    print(json.dumps({k:summary[k] for k in ('holds_found','holds_accepted','training_landmarks','validation_landmarks','intrinsics_source')}))
    return 0


if __name__=='__main__':sys.exit(main())
