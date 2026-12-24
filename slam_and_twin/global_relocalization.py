"""Prior-free relocalization of a rig at rest against the twin, and a bump re-check for parked runs.

Gravity from the IMU at rest fixes roll and pitch, which leaves x, y, z and yaw. Deterministic, three steps:
(1) exhaustive coarse correlation of the levelled scan with the twin's 0.2 m occupancy at every yaw step (FFT gives
every x, y, z shift at once); (2) each distinct peak is refined with point_to_plane_icp; (3) candidates are scored by
the share of scan points that lie on twin surfaces minus the share of rays that would have passed THROUGH one.
If a second distinct pose scores nearly as well, the answer is a refusal: a wrong accept is far worse than none.
"""
from concurrent.futures import ThreadPoolExecutor
import time
import numpy as np
from scipy.fft import rfftn,irfftn,next_fast_len
from scipy.ndimage import distance_transform_edt
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation
from core.se3_math import inverse,se3_log,transform_points
from slam_and_twin.icp_pose_graph import point_to_plane_icp,prepare_reference,covariance_normals

COARSE=.2;FINE=.1                         # m: correlation cells; free-space occupancy cells
WITHIN_HEIGHT=.4                          # m: a search limited to a place also keeps the sensor near its height
YAW_STEP_DEG=3.;KEEP=32                   # yaw resolution; distinct coarse peaks refined
INLIER_M=.1                               # a scan point this close to a twin point is explained by it
MIN_INLIER=.55;MAX_VIOLATION=.2           # below / above these the best pose is not believed
# REAL scans of an unchanged room show .05-.08 see-through; with four people removed since mapping at most .17.
CROSSING_COS=.5                           # a ray counts as passing through a surface only if it meets it this steeply
MARGIN=.07;MARGIN_RATIO=.12               # the best must beat the next distinct pose by max(MARGIN, ratio*best)
MAX_TILT_DEG=5.                           # refinement may not tip the pose further than this from measured gravity


def _voxel_first(points,voxel):
    """One measured point per cell, in input order (deterministic, unlike a hashed centroid filter)."""
    _,first=np.unique(np.floor(points/voxel).astype(np.int64),axis=0,return_index=True)
    return points[np.sort(first)]


def _distinct(a,b,metres,degrees):
    return np.linalg.norm(a[:3,3]-b[:3,3])>metres or np.degrees(Rotation.from_matrix(a[:3,:3].T@b[:3,:3]).magnitude())>degrees


class TwinEvidence:
    """What any pose is checked against: the twin's surfaces as points (nearest distance) and as occupied cells."""
    def __init__(self,map_points):
        points=np.asarray(map_points,float)[:,:3];points=points[np.isfinite(points).all(1)]
        if len(points)<100:raise ValueError('global relocalization needs at least 100 twin points')
        self.points=_voxel_first(points,.04);self.tree=cKDTree(self.points)
        self.origin=self.points.min(0)-[.4,.4,.6];self.upper=self.points.max(0)+.4
        fine=np.ceil((self.upper-self.origin)/FINE).astype(int)+1
        if int(np.prod(fine))>20_000_000:raise ValueError('twin is too large to check a pose against')
        cells=tuple(np.floor((self.points-self.origin)/FINE).astype(int).T)
        self.fine=np.zeros(fine,bool);self.fine[cells]=True
        sparse=_voxel_first(self.points,.06);normals=covariance_normals(sparse)[0]
        self.normal=np.zeros(tuple(fine)+(3,),np.float32);self.normal[cells]=normals[cKDTree(sparse).query(self.points,workers=1)[1]]

    def score(self,scan,rays,pose):
        """(inlier share of scan points, share of rays that pass through a twin surface before their return)."""
        distance,_=self.tree.query(transform_points(pose,scan),distance_upper_bound=INLIER_M,workers=1)
        inlier=float(np.isfinite(distance).mean())
        length=np.linalg.norm(rays,axis=1);direction=(rays/np.maximum(length,1e-9)[:,None])@pose[:3,:3].T
        steps=np.arange(.25,max(float(length.max())-.35,.26),FINE/2)  # two samples through any cell crossed head on
        owner,step=np.nonzero(steps[None]<(length-.35)[:,None])  # stop short of the return itself
        cells=np.floor((pose[:3,3]+direction[owner]*steps[step,None]-self.origin)/FINE).astype(int)
        inside=((cells>=0)&(cells<self.fine.shape)).all(1);hit=np.zeros(len(cells),bool)
        hit[inside]=self.fine[tuple(cells[inside].T)]
        # Grazing hits are not evidence: a ray running along a wall or table top stays in its (noisy) cells without
        # ever having crossed it. On unchanged real scans they were most of a 0.18 see-through share; 0.05 without.
        index=np.flatnonzero(hit);normal=self.normal[tuple(cells[index].T)]
        hit[index]=np.abs(np.einsum('ij,ij->i',normal,direction[owner[index]]))>CROSSING_COS
        crossed=np.bincount(owner[hit],minlength=len(rays))>=2  # two samples: not a grazing touch
        return inlier,float(crossed.mean())


def usable_returns(scan_points):
    cloud=np.asarray(scan_points,float).reshape(-1,np.shape(scan_points)[-1])[:,:3]
    length=np.linalg.norm(cloud,axis=1)
    return cloud[np.isfinite(length)&(length>.1)&(length<25.)]


def scan_and_rays(cloud):
    """The points a pose is scored on (one per 0.1 m) and up to 900 rays for the see-through test."""
    return _voxel_first(cloud,.1),cloud[np.linspace(0,len(cloud)-1,min(len(cloud),900)).astype(int)]


# The parked start (parked_fits + parked_decision, on by default) accepts only what these checks allow. SYNTHETIC,
# 600 starts 0-1 m off on new seeds: 1 accept outside 10 cm / 1 deg (5 cm, 1.3 deg), 15 refused. REAL (no ground truth,
# the cart stood still): 104 of 108 starts accepted within 6 cm of the station, 4 starts 0.95 m off refused as ties.
def pose_evidence(cloud,map_points,map_T_lidar):
    """How well ANY pose, however it was found, explains a scan: {'inlier', 'violation', 'reason' (None if believable)}."""
    twin=map_points if isinstance(map_points,TwinEvidence) else TwinEvidence(map_points)
    cloud=usable_returns(cloud)
    if not len(cloud):return {'inlier':0.,'violation':0.,'reason':'no usable returns to check against the twin'}
    inlier,violation=twin.score(*scan_and_rays(cloud),map_T_lidar)
    return {'inlier':round(inlier,4),'violation':round(violation,4),'reason':evidence_reason(inlier,violation)}


def evidence_reason(inlier,violation,min_inlier=MIN_INLIER):
    if inlier<min_inlier:return f"too little overlap with the twin: {inlier:.0%} of the scan is explained (need {min_inlier:.0%})"
    if violation>MAX_VIOLATION:return f"{violation:.0%} of the rays would pass through a twin surface"
    return None


class TwinSearchIndex(TwinEvidence):
    """Everything derived from the twin alone, built once. map_points are in a frame whose z axis is up."""
    def __init__(self,map_points):
        super().__init__(map_points)
        self.reference=prepare_reference(self.points,.12)
        shape=np.ceil((self.upper-self.origin)/COARSE).astype(int)+1
        if int(np.prod(shape))>4_000_000:raise ValueError('twin is too large for an exhaustive search')
        occupied=np.zeros(shape,bool);occupied[tuple(np.floor((self.points-self.origin)/COARSE).astype(int).T)]=True
        self.shape=tuple(int(v) for v in shape)
        self.field=np.exp(-.5*(distance_transform_edt(~occupied)*COARSE/.14)**2).astype(np.float32)
        self._spectra={}

    def spectrum(self,size):
        if size not in self._spectra:self._spectra[size]=rfftn(self.field,size,workers=2)
        return self._spectra[size]

    def coarse_peaks(self,levelled,within=None):
        """Distinct (score, map_T_level) peaks over every yaw step and every x, y, z cell of the twin's box.
        within=(centre, radius): only cells within that horizontal distance and WITHIN_HEIGHT of the centre's height."""
        allowed=None
        if within is not None:
            centre,radius=within;x,y,z=(self.origin[a]+(np.arange(self.shape[a])+.5)*COARSE for a in range(3))
            near=np.hypot(x[:,None]-centre[0],y[None,:]-centre[1])<=radius+COARSE
            allowed=np.flatnonzero((near[:,:,None]&(np.abs(z-centre[2])<=WITHIN_HEIGHT)[None,None,:]).ravel())
            if not len(allowed):return []
        scan=_voxel_first(levelled,COARSE);radius=int(np.ceil(np.linalg.norm(scan,axis=1).max()/COARSE))+2
        size=tuple(next_fast_len(n+radius,real=True) for n in self.shape);spectrum=self.spectrum(size);found=[]
        for yaw in np.arange(0.,360.,YAW_STEP_DEG):
            rotation=Rotation.from_euler('z',yaw,degrees=True).as_matrix()
            # The sensor sits at a cell centre, so a point lands (t + .5 + p/cell) cells from the origin.
            cells=np.floor(scan@rotation.T/COARSE+.5).astype(int)
            kernel=np.zeros(size,np.float32);np.add.at(kernel,tuple((cells%size).T),1.)
            score=irfftn(spectrum*np.conj(rfftn(kernel,workers=2)),size,workers=2)[:self.shape[0],:self.shape[1],:self.shape[2]].ravel()/len(cells)
            pool=score if allowed is None else score[allowed]
            top=np.argpartition(pool,-min(60,len(pool)))[-min(60,len(pool)):]
            if allowed is not None:top=allowed[top]
            for flat in top:found.append((float(score[flat]),float(yaw),int(flat)))
        found.sort(key=lambda item:(-item[0],item[1],item[2]));peaks=[]
        for score,yaw,flat in found:
            T=np.eye(4);T[:3,:3]=Rotation.from_euler('z',yaw,degrees=True).as_matrix()
            T[:3,3]=self.origin+(np.array(np.unravel_index(flat,self.shape))+.5)*COARSE
            if all(_distinct(T,other,.5,10.) for _,other in peaks):
                peaks.append((score,T))
                if len(peaks)>=KEEP:break
        return peaks


def _level(up):
    """4x4 minimal rotation taking the direction up to +z."""
    up=np.asarray(up,float)/np.linalg.norm(up);axis=np.cross(up,[0,0,1]);sine=np.linalg.norm(axis);level=np.eye(4)
    if sine>1e-9:level[:3,:3]=Rotation.from_rotvec(axis/sine*np.arctan2(sine,up[2])).as_matrix()
    elif up[2]<0:level[:3,:3]=np.diag([1.,-1.,-1.])
    return level


def _settle(cloud,twin,source,pose):
    """Two-stage ICP of a scan against the twin from a starting pose: (pose, diagnostics)."""
    for distance,iterations in ((.45,15),(.15,10)):
        pose,diag=point_to_plane_icp(cloud,None,pose,max_distance=distance,iterations=iterations,voxel=.12,reference=twin.reference,source_reference=source)
    return pose,diag


def global_relocalize(scan_points,twin,up_lidar,within=None):
    """Find map_T_lidar for a scan taken at rest, with no prior pose.

    scan_points: LiDAR frame (merged sweeps). twin: a TwinSearchIndex (or its z-up map points). up_lidar: gravity
    "up" in the LiDAR frame. within=(centre, radius): search only there (TwinSearchIndex.coarse_peaks).
    Returns {accepted, pose (None unless accepted), reason, score, second_score, candidates (ranked, distinct), elapsed_s}.
    """
    started=time.perf_counter()
    def answer(reason=None,candidates=(),score=None,second=None):
        return {'accepted':reason is None,'pose':candidates[0]['pose'].copy() if reason is None else None,'reason':reason,
                'score':score,'second_score':second,'candidates':list(candidates),'elapsed_s':time.perf_counter()-started}
    cloud=usable_returns(scan_points)
    if len(cloud)<500:return answer('too few returns to search the twin')
    up=np.asarray(up_lidar,float);norm=np.linalg.norm(up)
    if up.shape!=(3,) or not np.isfinite(norm) or norm<1e-6:return answer('no gravity direction')
    up=up/norm
    if not isinstance(twin,TwinSearchIndex):twin=TwinSearchIndex(twin)
    level=_level(up);levelled=transform_points(level,cloud)
    scan,rays=scan_and_rays(cloud)
    try:source=prepare_reference(cloud,.12)
    except ValueError as error:return answer(str(error))
    refined=[]
    for coarse,T in twin.coarse_peaks(levelled,within):
        try:pose,diag=_settle(cloud,twin,source,T@level)
        except ValueError:continue
        tilt=float(np.degrees(np.arccos(np.clip((pose[:3,:3]@up)[2],-1,1))))
        if tilt>MAX_TILT_DEG:continue
        inlier,violation=twin.score(scan,rays,pose)
        refined.append({'pose':pose,'score':round(inlier-violation,4),'inlier':inlier,'violation':violation,'coarse':coarse,
                        'rmse_m':float(diag['rmse']),'information_rank':int(diag['information_rank']),'tilt_deg':tilt})
    refined.sort(key=lambda c:-c['score']);candidates=[]
    for c in refined:
        if all(_distinct(c['pose'],kept['pose'],.25,8.) for kept in candidates):candidates.append(c)
    if not candidates:return answer('no candidate pose survives refinement')
    best=candidates[0];second=candidates[1]['score'] if len(candidates)>1 else 0.
    needed=max(MARGIN,MARGIN_RATIO*best['score'])
    reason=evidence_reason(best['inlier'],best['violation'])
    if reason:pass
    elif best['information_rank']<6:reason='the pose is not constrained in every direction'
    elif best['score']-second<needed:
        other=candidates[1]['pose']
        reason=(f"ambiguous: another pose {np.linalg.norm(other[:3,3]-best['pose'][:3,3]):.2f} m away scores {second:.3f} "
                f"against {best['score']:.3f} (symmetric or repeated geometry, or too little overlap)")
    else:reason=None
    return answer(reason,candidates,best['score'],second)


def parked_global_search(cloud,imu_samples,imu_to_lidar,floor_transform,index,accel_bias=None):
    """Search the whole twin: (station pose in the raw commissioning world or None, JSON-ready report, poses) where
    poses are the ranked candidates in that world."""
    if not imu_samples:return None,{'accepted':False,'reason':'no IMU samples for gravity','elapsed_s':0.},[]
    accel=np.array([s.accel for s in imu_samples],float);gyro=np.array([s.gyro for s in imu_samples],float)
    mean=accel.mean(0)-(0 if accel_bias is None else np.asarray(accel_bias,float))
    if np.linalg.norm(gyro,axis=1).max()>.1 or np.linalg.norm(accel.std(0))>.5 or not 5<np.linalg.norm(mean)<15:
        return None,{'accepted':False,'reason':'the rig was not at rest: gravity is unknown','elapsed_s':0.},[]
    result=global_relocalize(cloud,index,np.asarray(imu_to_lidar,float)[:3,:3]@mean)
    report={key:result[key] for key in ('accepted','reason','score','second_score','elapsed_s')}
    report['candidates']=[{'position_twin':c['pose'][:3,3].round(3).tolist(),'score':c['score'],'inlier':round(c['inlier'],3),
                           'violation':round(c['violation'],3)} for c in result['candidates'][:3]]
    back=inverse(floor_transform)
    return (back@result['pose'] if result['accepted'] else None),report,[back@c['pose'] for c in result['candidates']]


TRUST_M=1.;TRUST_DEG=20.                  # a parked rig may stand this far from the prior (the start mark)
# Starts of the parked fit: the prior first, then shifts and turns that cover the trust region. One ICP run has ended
# 0.5-0.9 m wrong from inside it (synthetic, one-station and 14-station twins).
PARKED_STARTS=[(dx,dy,yaw) for dx,dy in ((0,0),(.6,0),(-.6,0),(0,.6),(0,-.6)) for yaw in (0,-12,12)]
PARKED_MIN_INLIER=.4                      # lower than the search's: the prior and the comparisons below carry the decision
PARKED_MARGIN=.05                         # another pose scoring this close to the best is a tie: refuse


def parked_prior(twin):
    """Where the parked cart is expected: on the mark, where the scan ended. A map of only the first stretch (--until-seconds)
    ends somewhere on the way, so there it is the mark the scan began on."""
    part=((getattr(twin,'report',None) or {}).get('commissioning') or {}).get('until_s') is not None
    return np.asarray(twin.poses[0 if part else -1])


def parked_fits(cloud,reference,evidence,prior):
    """ICP from every start in PARKED_STARTS: the distinct poses reached, best evidence (inlier - violation) first."""
    cloud=usable_returns(cloud);prior=np.asarray(prior,float);found=[]
    try:source=prepare_reference(cloud,.12)
    except ValueError:return []
    scan,rays=scan_and_rays(cloud)
    for dx,dy,yaw in PARKED_STARTS:
        start=prior.copy();start[:3,3]+=[dx,dy,0];start[:3,:3]=Rotation.from_euler('z',yaw,degrees=True).as_matrix()@prior[:3,:3]
        try:pose,diag=point_to_plane_icp(cloud,None,start,max_distance=.45,voxel=.12,reference=reference,source_reference=source)
        except ValueError:continue
        if diag['fitness']<.3 or diag['rmse']>.15 or diag['information_rank']<6:continue
        if not all(_distinct(pose,other['pose'],.1,1.5) for other in found):continue  # the same pose again is not a tie
        inlier,violation=evidence.score(scan,rays,pose);correction=se3_log(inverse(prior)@pose)
        found.append({'pose':pose,'score':round(inlier-violation,4),'inlier':round(inlier,4),'violation':round(violation,4),
                      'fitness':float(diag['fitness']),'rmse_m':float(diag['rmse']),'information_rank':int(diag['information_rank']),
                      'correction_m':float(np.linalg.norm(correction[3:])),'correction_deg':float(np.degrees(np.linalg.norm(correction[:3])))})
    return sorted(found,key=lambda f:-f['score'])


def parked_decision(fits,others=(),margin=PARKED_MARGIN,min_inlier=PARKED_MIN_INLIER):
    """(pose or None, reason, the best rival's score). others: (score, pose) found by the search of the whole twin.

    A rival is any DIFFERENT pose: another fit, or a searched pose. Inside the trust region a near-tie refuses; a
    searched pose far outside it must be clearly better, because the prior already tells symmetric places apart.
    """
    if not fits:return None,'insufficient overlap with the twin',None
    best=fits[0];rival=fits[1]['score'] if len(fits)>1 else None
    if best['correction_m']>TRUST_M or best['correction_deg']>TRUST_DEG:
        return None,f'the pose that best matches the twin is outside the parked trust region ({TRUST_M:g} m, {TRUST_DEG:g} deg): correction exceeds it',rival
    reason=evidence_reason(best['inlier'],best['violation'],min_inlier)
    if reason:return None,'the fitted pose does not match the twin: '+reason,rival
    if rival is not None and best['score']-rival<margin:
        apart=np.linalg.norm(fits[1]['pose'][:3,3]-best['pose'][:3,3])
        return None,f"ambiguous: two poses {apart:.2f} m apart explain the scan almost equally ({best['score']:.2f} and {rival:.2f})",rival
    for score,pose in others:
        if not _distinct(pose,best['pose'],.25,8.):continue
        rival=score if rival is None else max(rival,score);away=np.linalg.norm(pose[:3,3]-best['pose'][:3,3])
        near=not _distinct(pose,best['pose'],TRUST_M,TRUST_DEG)
        if score>best['score']+margin or (near and score>best['score']-margin):
            return None,f"another pose {away:.2f} m away explains the scan as well or better ({score:.2f} against {best['score']:.2f})",rival
    return best['pose'],None,rival


def far_tie(fits,others,margin=PARKED_MARGIN):
    """Distance (m) to the nearest searched pose OUTSIDE the trust region that explains the scan as well as the accepted
    fit, or None. Such a tie does not refuse a start (the start mark decides), but the operator must hear about it."""
    best=fits[0];away=[float(np.linalg.norm(pose[:3,3]-best['pose'][:3,3])) for score,pose in others
        if score>best['score']-margin and _distinct(pose,best['pose'],TRUST_M,TRUST_DEG)]
    return min(away) if away else None


# A hole in a commissioning capture: the builder registers on from a guess. Where could the cart be by then, and is
# the place the builder chose the only one that explains the first scan after the gap? This reads; it never moves a pose.
GAP_WALK_MPS=1.0                          # a pushed cart is not faster (core/pipeline.trajectory_summary allows the same)
GAP_SLACK_M=.3                            # added to the reach: coarse cells, and the pose before the gap
GAP_MARGIN=MARGIN                         # another place scoring this close to the join fits about as well (the search's tie)
GAP_MIN_INLIER=MIN_INLIER                 # below this share of explained points the join does not match
GAP_SAME_M=.25;GAP_SAME_DEG=8.            # closer than this to the join is the join, not another place
GAP_RANGE_M=15.                           # returns, and map beyond the reach, farther than this are left out


def gap_verdict(found,margin=GAP_MARGIN,min_inlier=GAP_MIN_INLIER):
    """('clear' | 'ambiguous' | 'no_match', why) from the numbers gap_join measured."""
    if found['moved_m']>found['reach_m']:
        return 'no_match',f"the join puts the cart {found['moved_m']:.2f} m from where it was, but it could have moved at most {found['reach_m']:.2f} m"
    reason=evidence_reason(found['inlier'],found['violation'],min_inlier)
    if reason:return 'no_match',reason
    rival=found['rival_score']
    if rival is not None and rival>found['score']-margin:
        place=f"another place {found['rival_m']:.2f} m away (turned {found['rival_deg']:.0f} deg)"
        if rival>found['score']+margin:return 'no_match',f"{place} fits clearly better ({rival:.2f} against {found['score']:.2f})"
        return 'ambiguous',f"{place} fits about as well ({rival:.2f} against {found['score']:.2f})"
    if not found['constrained']:return 'ambiguous','the scan does not fix the position in every direction'
    return 'clear',None


def gap_join(scan_points,map_points,joined,previous,elapsed_s,up=(0,0,1)):
    """Check the join after a capture gap against everything mapped before it.

    scan_points: the first scan after the gap (LiDAR frame). joined: its pose as built; previous: the last pose before
    the gap; map_points and both poses share one frame in which `up` is up. elapsed_s: from the previous scan's end to
    this scan's end. Every place within GAP_WALK_MPS * elapsed_s of `previous` is searched (global_relocalize) and
    scored as the parked start scores it (inlier share minus see-through share). JSON-ready; see gap_verdict.
    """
    began=time.perf_counter();level=_level(up);joined=level@np.asarray(joined,float);previous=level@np.asarray(previous,float)
    reach=GAP_WALK_MPS*float(elapsed_s)+GAP_SLACK_M;centre=previous[:3,3]
    out={'verdict':'not_checked','reason':None,'reach_m':float(reach),'moved_m':float(np.linalg.norm(joined[:2,3]-centre[:2])),
         'inlier':None,'violation':None,'score':None,'constrained':None,'rival_score':None,'rival_m':None,'rival_deg':None,'settled_m':None,'check_s':0.}
    def done(verdict,reason):
        out.update(verdict=verdict,reason=reason,check_s=round(time.perf_counter()-began,3));return out
    cloud=usable_returns(scan_points);cloud=cloud[np.linalg.norm(cloud,axis=1)<=GAP_RANGE_M]
    if len(cloud)<500:return done('not_checked','too few returns after the gap to search the map')
    points=transform_points(level,np.asarray(map_points,float)[:,:3])
    points=points[(np.hypot(*(points[:,:2]-centre[:2]).T)<=reach+GAP_RANGE_M)&(np.abs(points[:,2]-centre[2])<=GAP_RANGE_M/2)]
    try:index=TwinSearchIndex(points);source=prepare_reference(cloud,.12)
    except ValueError as error:return done('not_checked',str(error))
    scan,rays=scan_and_rays(cloud);inlier,violation=index.score(scan,rays,joined);score=inlier-violation;constrained=True
    others=global_relocalize(cloud,index,previous[:3,:3].T@[0,0,1],within=(centre,reach))['candidates']
    try:
        pose,diag=_settle(cloud,index,source,joined);constrained=diag['information_rank']>=6
        out['settled_m']=round(float(np.linalg.norm(pose[:3,3]-joined[:3,3])),3)
        settled,through=index.score(scan,rays,pose);others=[{'pose':pose,'score':settled-through},*others]
    except ValueError:constrained=False
    rival=None
    for other in others:
        if not _distinct(other['pose'],joined,GAP_SAME_M,GAP_SAME_DEG):score=max(score,other['score'])  # the join, settled
        elif np.linalg.norm(other['pose'][:2,3]-centre[:2])<=reach and (rival is None or other['score']>rival['score']):rival=other
    out.update(inlier=round(inlier,4),violation=round(violation,4),score=round(float(score),4),constrained=bool(constrained))
    if rival is not None:
        out.update(rival_score=round(float(rival['score']),4),rival_m=round(float(np.linalg.norm(rival['pose'][:3,3]-joined[:3,3])),3),
                   rival_deg=round(float(np.degrees(Rotation.from_matrix(joined[:3,:3].T@rival['pose'][:3,:3]).magnitude())),1))
    return done(*gap_verdict(out))


class ParkedRecheck:
    """Has a localized, parked rig been moved? Every every_s seconds (sensor time) merge `sweeps` sweeps and register
    them against the twin from the held station, on a worker thread. The station is never changed here.

    `strikes` consecutive disagreeing checks make update() return False. A measured displacement stays invalid; a view
    that only could not be confirmed (people around the rig) recovers at the next check that matches.

    It never searches again by itself, live.global_relocalize or not: a rig that was just bumped may still be moving or
    being handled, a search holds the frame loop for seconds, and a new station changes where every later observation
    lands. Localization stays invalid until the operator starts Live again, which localizes a parked rig afresh.
    """
    def __init__(self,every_s,move_m=.1,move_deg=3.,strikes=3,sweeps=4):
        if every_s<=0 or strikes<1 or sweeps<1:raise ValueError('parked re-check needs a positive interval, strikes and sweeps')
        self.every_s=float(every_s);self.move_m=float(move_m);self.move_deg=float(move_deg);self.strikes=int(strikes);self.sweeps=int(sweeps)
        self._worker=ThreadPoolExecutor(1,thread_name_prefix='parked-recheck');self._job=None;self._group=[];self._due=None
        self._measured=None;self._reference=None;self.valid=True
        self.report={'status':'ok','checks':0,'consecutive':0}

    def update(self,timestamp,points,station,measured_points):
        """One frame: returns whether localization still holds. measured_points() (called once) gives raw-world twin points."""
        if self._job is not None and self._job.done():self._apply(self._job.result());self._job=None
        if self._due is None:self._due=timestamp+self.every_s
        if self._job is None and self.report['status']!='moved' and timestamp>=self._due and len(points):
            started=time.perf_counter();self._group.append(np.array(points[:,:3],float))
            if len(self._group)>=self.sweeps:
                if self._measured is None:self._measured=np.asarray(measured_points(),float)
                self._job=self._worker.submit(self._check,np.concatenate(self._group),station.copy())
                self._group=[];self._due=timestamp+self.every_s
            self.report['submit_ms']=1000*(time.perf_counter()-started)
        return self.valid

    def _check(self,cloud,station):
        started=time.perf_counter()
        try:
            if self._reference is None:self._reference=prepare_reference(self._measured,.12)
            pose,diag=point_to_plane_icp(cloud,None,station,max_distance=.45,voxel=.12,reference=self._reference)
            out={'fitness':float(diag['fitness']),'rmse_m':float(diag['rmse']),'delta_m':float(np.linalg.norm(pose[:3,3]-station[:3,3])),
                 'delta_deg':float(np.degrees(Rotation.from_matrix(station[:3,:3].T@pose[:3,:3]).magnitude()))}
            if diag['fitness']<.3 or diag['rmse']>.15 or diag['information_rank']<6:out['verdict']='unconfirmed'
            else:out['verdict']='moved' if out['delta_m']>self.move_m or out['delta_deg']>self.move_deg else 'ok'
        except ValueError:out={'verdict':'unconfirmed'}
        out['check_ms']=1000*(time.perf_counter()-started)
        return out

    def _apply(self,out):
        verdict=out.pop('verdict');report=self.report
        report.update(out,checks=report['checks']+1,last=verdict)
        if report['status']=='moved':return  # latched
        report['consecutive']=0 if verdict=='ok' else report['consecutive']+1
        report['moved_in_a_row']=report.get('moved_in_a_row',0)+1 if verdict=='moved' else 0
        if verdict=='ok':self.valid=True;report['status']='ok';report.pop('reason',None)
        elif report['moved_in_a_row']>=self.strikes:
            # Only measured displacements count towards this: a crowd hiding the twin must not add up to "moved".
            self.valid=False;report['status']='moved'
            report['reason']='the rig has moved since it was localized; localization stays invalid until you start Live again'
        elif report['consecutive']>=self.strikes:
            self.valid=False;report['status']='unconfirmed';report['reason']='the twin can no longer be confirmed from the held station'

    def wait(self):
        """Block until a running check has finished (tests and tools; the live loop only polls)."""
        if self._job is not None:self._job.result()

    def close(self):
        self._worker.shutdown(wait=True,cancel_futures=True)
