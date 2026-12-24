"""Measured multi-station registration, RGB-D TSDF and oriented-cloud Poisson."""
from pathlib import Path
from dataclasses import replace
import copy
import json
import numpy as np
import open3d as o3d
import cv2
from core.se3_math import transform_points,inverse,so3_exp
from .icp_pose_graph import HELD_GAIN,slide_cost,as_cloud,ICPPoseGraph,point_to_plane_icp,global_registration
from .global_relocalization import gap_join,_voxel_first
from .imu_deskew import ContinuousTimeIMUDeskewer
from .path_refine import refine_path
from ingestion.recorder_replayer import FrameRecorder,FrameReplaySequence,frame_nbytes
from ingestion.background_io import WriteBehind,read_ahead
from .tiled_reconstruction import DiskPointCloud,TSDFTileArchive,reconstruct_tsdf_tiles


# A segment start this long after the previous sweep is a hole in the capture, not jitter.
MAX_HOLE_SECONDS=.05


def stationary_capture_declared(frame):
    """Operator/station calibration declaration, never inferred from zero gyro."""
    return bool(frame.diagnostics.get('commissioning_stationary',False)) or (
        bool(frame.diagnostics.get('pose_prior_valid',False)) and
        frame.diagnostics.get('pose_prior_source')=='commissioning station calibration')


GAP_JOIN_WORDS={'clear':'the join is clearly the best match','ambiguous':'the join is AMBIGUOUS',
    'no_match':'the join DOES NOT MATCH','not_checked':'the join COULD NOT BE CHECKED'}


MAX_FLOOR_LEAN=2.  # degrees between a measured floor and gravity from the resting IMU
MAX_SPEED=4.  # m/s between two scans of a moving commissioning; a brisk walk is 2
WEAK_DIRECTION=.03  # synthetic: rooms score 0.12 and more, a bare corridor of 12 m 0.06, of 20 m 0.02, of 40 m 0.005


def weak_direction_line(report):
    """The warning about scans that could slide along the room (a long bare corridor) or up and down (too little ceiling), or None."""
    found=report.get('commissioning',{});scans=found.get('weak_direction_scans')
    if not scans:return None
    if 2*len(found.get('weak_direction_vertical',[]))>len(scans):
        return (f'WARNING: {len(scans)} scans (first {scans[0]}, last {scans[-1]}) could slide up or down: too little of the ceiling was seen. '
            'Heights are not reliable. Keep the space above the scanner clear and record again.')
    return (f'WARNING: {len(scans)} scans (first {scans[0]}, last {scans[-1]}) could slide in one direction: the walls there look the same all along. '
        'Lengths along that direction are not reliable. Put boxes along the way and record again.')


def level_line(report):
    """The warning about a map whose level was only assumed (no measured floor, no gravity from the IMU), or None."""
    fit=report.get('floor_fit') or {}
    if fit.get('method')!='declared_lidar_height' or fit.get('up_direction')=='gravity':return None
    return ('WARNING: no floor was measured and gravity from the IMU was not used, so the map assumes the scanner was level: if it leaned, '
        'the whole map leans as much. Build with live.imu_accel_bias: auto from a recording that starts with 3 s of standing still.')


def gap_join_lines(report):
    """What a build says about its capture gaps, one printable line each (from report or reconstruction.json)."""
    lines=[]
    for gap in report.get('commissioning',{}).get('capture_gaps',[]):
        join=gap.get('join')
        if join is None:continue
        head=f"GAP CHECK: {gap['seconds']:.1f} s capture gap before scan {gap['scan']}: {GAP_JOIN_WORDS[join['verdict']]}"
        shift='' if join.get('settled_m') is None else f"; alone, this scan would shift {join['settled_m']:.2f} m"  # absent in reports from before it was measured
        if join['verdict']=='clear':lines.append(f"{head} (searched everywhere within {join['reach_m']:.1f} m{shift}).")
        else:lines.append(f"WARNING: {head}: {join['reason']}. Check the map there against the room; preferably record again.")
    return lines


def rectify_rgbd_for_tsdf(rgb,depth,calibration):
    """Rectify Brown images for pinhole TSDF; navigation retains original rays.

    Keep the measured K and optical frame. Nearest-neighbor depth resampling
    preserves invalid pixels and does not interpolate holes into measurements.
    RGB is bilinear only for visual surface color, never occupancy evidence.
    """
    rgb=np.asarray(rgb);depth=np.asarray(depth,dtype=np.float32)
    if rgb.shape[:2]!=depth.shape:raise ValueError('TSDF RGB/depth dimensions differ')
    if not np.any(calibration.distortion):
        return rgb.copy(),depth.copy(),{'rectified':False,'valid_input_pixels':int(np.count_nonzero(depth>0)),'valid_output_pixels':int(np.count_nonzero(depth>0))}
    h,w=depth.shape
    map_x,map_y=cv2.initUndistortRectifyMap(calibration.K,calibration.distortion,np.eye(3),calibration.K,(w,h),cv2.CV_32FC1)
    rectified_rgb=cv2.remap(rgb,map_x,map_y,cv2.INTER_LINEAR,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    rectified_depth=cv2.remap(depth,map_x,map_y,cv2.INTER_NEAREST,borderMode=cv2.BORDER_CONSTANT,borderValue=0)
    return rectified_rgb,rectified_depth,{'rectified':True,'method':'Brown_to_same_K_pinhole',
        'depth_interpolation':'nearest_preserving_invalid','K_rescaled':False,
        'valid_input_pixels':int(np.count_nonzero(depth>0)),'valid_output_pixels':int(np.count_nonzero(rectified_depth>0))}


def _floor_from_normal(n,d,extra):
    axis=np.cross(n,[0,0,1]);theta=np.arccos(np.clip(n[2],-1,1))
    R=np.eye(3) if np.linalg.norm(axis)<1e-10 else so3_exp(axis/np.linalg.norm(axis)*theta)
    T=np.eye(4);T[:3,:3]=R;T[2,3]=d
    return T,{'normal':n.tolist(),'offset':d,'height_before_alignment':float(-d/n[2]),**extra}


def fit_floor_transform(points,normals=None,voxel_size=.08,*,sensor_positions=None,declared_lidar_height=None,gravity_up=None):
    """Find a low gravity-horizontal support plane, independent of scanner height.

    This assumes a gravity-aligned initial world z direction. A missing/weak
    measured support plane is an error; it cannot justify treating z=0 as floor.

    With sensor_positions, a floor must lie below every sensor position: an upright Unitree L2 returns nothing
    below its horizon (real bench data: elevations 0..90 deg), so its lowest horizontal surface is a ceiling or
    soffit. If no measured floor qualifies, declared_lidar_height (tape-measured LiDAR origin height, metres)
    places the floor that far below the median sensor position along gravity_up (default world +z); the report
    says method 'declared_lidar_height', measured False. Neither available: ValueError naming mapping.lidar_height_m.
    """
    p=np.asarray(points,dtype=float)[:,:3]
    sensors=None if sensor_positions is None else np.asarray(sensor_positions,float).reshape(-1,3)
    up=np.array([0.,0.,1.]) if gravity_up is None else np.asarray(gravity_up,float)/np.linalg.norm(gravity_up)
    def declared(reason):
        if declared_lidar_height is None or sensors is None or not len(sensors):
            raise ValueError(f"{reason}; set mapping.lidar_height_m (build-twin --lidar-height) to the tape-measured LiDAR height above the floor")
        height=float(declared_lidar_height)
        if not .05<=height<=3.:raise ValueError('Declared LiDAR height must lie in [0.05, 3] m')
        n=up if up[2]>0 else -up;base=float(np.median(sensors@n))
        return _floor_from_normal(n,height-base,{'method':'declared_lidar_height','measured':False,'declared_lidar_height_m':height,'up_direction':'assumed' if gravity_up is None else 'gravity',
            'reason_no_measured_floor':reason,'support_points':0})
    if len(p)<30:raise ValueError("Floor calibration requires at least 30 measured points")
    if normals is None:
        cloud=as_cloud(p,0);cloud.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=max(.35,4*voxel_size),max_nn=40));normals=np.asarray(cloud.normals)
    horizontal=p[np.abs(np.asarray(normals)@up)>.85]  # heights below are along up: exactly z when no gravity is known
    if sensors is not None and len(sensors):
        # A floor is clearly below the LiDAR (>= 5 cm under the lowest sensor position); anything higher is not floor.
        horizontal=horizontal[horizontal@up<(sensors@up).min()-.05]
    if len(horizontal)<20:
        if sensors is not None:return declared('No measured horizontal support below the sensor (an upright L2 does not see the floor)')
        raise ValueError("No measured gravity-horizontal floor support")
    # The low quantile avoids below-floor outliers while rejecting upper bench
    # surfaces. Heights are relative, so scanner-origin recordings at -1.6m work.
    cutoff=np.quantile(horizontal@up,.35)+max(.05,voxel_size)
    candidate=horizontal[horizontal@up<=cutoff]
    plane,inliers=as_cloud(candidate,0).segment_plane(max(.025,voxel_size*.2),3,500)
    n=np.asarray(plane[:3]);d=float(plane[3])
    if n[2]<0:n=-n;d=-d
    support=candidate[inliers]
    if n[2]<.9 or len(support)<20:
        if sensors is not None:return declared('Measured floor candidate failed gravity/support checks')
        raise ValueError("Floor fit failed gravity/support checks")
    if sensors is not None and len(sensors):
        # 5 Nov cart: 42 returns gave a 'floor' 4 cm above the LiDAR and 3.7 degrees off gravity, and the map leaned with it.
        off=0. if gravity_up is None else float(np.degrees(np.arccos(np.clip(n@up,-1,1))))
        if np.median(sensors@n)+d<.05:return declared('The fitted floor would pass above the LiDAR')
        if off>MAX_FLOOR_LEAN:return declared(f'The fitted floor leans {off:.1f} degrees from gravity')
    support_span=np.ptp(support[:,:2],axis=0);scene_span=np.maximum(np.ptp(p[:,:2],axis=0),1e-6)
    if min(support_span)<.5 or np.prod(support_span)<.15*np.prod(scene_span):
        if sensors is not None:return declared('Measured floor has insufficient spatial coverage')
        raise ValueError("Floor fit has insufficient measured spatial coverage")
    extra={'method':'measured_floor','measured':True,'support_points':len(support)}
    if sensors is not None and len(sensors) and declared_lidar_height is not None:
        extra['declared_minus_measured_m']=float(declared_lidar_height)-float(np.median(sensors@n)+d)  # tape vs fitted height
    return _floor_from_normal(n,d,extra)


class StaticTwinBuilder:
    def __init__(self,voxel_size=.08,poisson_depth=7,seed=0,initial_velocity=None,commissioning_mode='auto',*,storage_path=None,budgets=None,accel_bias=None):
        if commissioning_mode not in ('auto','mobile','stations'):raise ValueError('commissioning_mode must be auto, mobile or stations')
        self.accel_bias=None if accel_bias is None else np.asarray(accel_bias,float).copy()
        # Floor fallback inputs (fit_floor_transform): tape-measured LiDAR height and gravity up in the build's world.
        self.declared_lidar_height=None;self.gravity_up=None
        # Whole-path correction after the last scan (mapping.commissioning_path_refine): off unless the profile asks for it.
        self.path_refine=False
        # Only the path, no map: for a quick verdict on a fresh scan (tools/quick_scan_check.py). The scans are not kept.
        self.path_only=False;self.path_clouds=[]
        velocity=None if initial_velocity is None else np.asarray(initial_velocity,dtype=float)
        if velocity is not None and (velocity.shape!=(3,) or not np.isfinite(velocity).all()):raise ValueError('Initial velocity prior must be a finite world-frame 3-vector')
        self.initial_velocity=None if velocity is None else velocity.copy();self.commissioning_mode=commissioning_mode;self.prepared_frames=()
        self.storage_path=None if storage_path is None else Path(storage_path).resolve();self.point_store=None;self.tsdf_archive=None
        self.budgets={'max_frames':10000,'max_in_memory_frames':32,'max_in_memory_bytes':128*1024**2,
            'frame_buffer_bytes':32*1024**2,'frame_disk_bytes':64*1024**3,'max_keyframes':32,
            'registration_points':5000,'reconstruction_points':120000,'tile_size':16,
            'max_resident_tiles':32,'max_resident_bytes':64*1024**2,'max_disk_bytes':4*1024**3,
            'sqlite_cache_bytes':2*1024**2,'tsdf_tile_resolution':48,'mesh_preview_vertices':120000,
            'mesh_preview_triangles':240000,'tsdf_disk_bytes':2*1024**3}
        if set(budgets or {})-self.budgets.keys():raise ValueError('Unknown commissioning budget key')
        self.budgets.update(budgets or {})
        for key,value in self.budgets.items():
            if not np.isfinite(value) or int(value)!=value or int(value)<1:raise ValueError('Commissioning resource budgets must be positive integers')
            self.budgets[key]=int(value)
        self.voxel_size=float(voxel_size);self.poisson_depth=int(poisson_depth);self.points=np.empty((0,3));self.mesh=o3d.geometry.TriangleMesh()
        self.poisson_mesh=o3d.geometry.TriangleMesh();self.tsdf_mesh=o3d.geometry.TriangleMesh();self.watertight_mesh=o3d.geometry.TriangleMesh();self.floor_transform=np.eye(4);self.poses=[];self.report={};self.seed=int(seed)
    def build(self,frames):
        if self.storage_path is None and not self.path_only:
            retained=[];size=0
            for frame in frames:
                size+=frame_nbytes(frame)
                if len(retained)>=self.budgets['max_in_memory_frames'] or size>self.budgets['max_in_memory_bytes']:
                    raise ValueError('Direct builder observation budget exceeded; provide storage_path for streaming commissioning')
                retained.append(frame)
            frames=retained
        if self.storage_path is not None:self.storage_path.mkdir(parents=True,exist_ok=True)
        writer=None if self.storage_path is None or self.path_only else WriteBehind(FrameRecorder(self.storage_path/'prepared_frames',chunk_size=4,
            max_buffer_bytes=self.budgets['frame_buffer_bytes'],max_disk_bytes=self.budgets['frame_disk_bytes'],metadata={'coordinate_reference':'lidar_sweep_end'},compression_level=1))
        self.watertight_mesh=o3d.geometry.TriangleMesh()
        o3d.utility.random.seed(self.seed)
        graph=ICPPoseGraph(voxel_size=max(.1,self.voxel_size),max_keyframes=self.budgets['max_keyframes'],**({'max_loop_candidates':0} if self.path_only else {}));clouds=[];coarse_reports=[];prepared=[];preparation=[];self.poses=[]
        carried=None;previous_end=None;previous_pose=None;capture_gaps=[];weak_scans=[];weak_vertical=[];path_clouds=[];calibrated=0;self.uncalibrated_depth=0
        for raw in frames:
            if len(self.poses)>=self.budgets['max_frames']:raise ValueError('Commissioning frame/pose metadata budget exceeded')
            already=raw.diagnostics.get('coordinate_reference')=='lidar_sweep_end'
            # A capture segment that starts late (stopped stream, lost link) has no IMU for the hole: nothing is carried
            # across it, and the scan itself has to say where the cart is now.
            resumed=bool(raw.diagnostics.get('segment_start')) and previous_end is not None and raw.timestamp-previous_end>MAX_HOLE_SECONDS
            if resumed:carried=None;capture_gaps.append({'scan':len(self.poses),'frame_id':int(raw.frame_id),'seconds':float(raw.timestamp-previous_end)})
            station=self.commissioning_mode=='stations' or (self.commissioning_mode=='auto' and stationary_capture_declared(raw))
            mode='prepared' if already else ('independent_station' if station else 'causal_mobile')
            if already:
                if raw.lidar_origins is None:raise ValueError('Already deskewed commissioning requires its per-return acquisition origins')
                if raw.calibration is not None and raw.camera_pose_in_lidar is None:
                    if raw.camera_timestamp is None or abs(raw.camera_timestamp-(raw.timestamp+raw.sweep_duration))>1e-6:
                        raise ValueError('Deskewed commissioning requires the effective capture-time camera pose')
                f=raw;carried=None
            elif station:
                final=bool(raw.diagnostics.get('pose_is_final'))  # placed by tools/join_stops.py from the still stretches: nothing moved, nothing to deskew
                if len(raw.imu_samples)>=2 and not final:
                    independent=ContinuousTimeIMUDeskewer(initial_pose=raw.sensor_pose_world,initial_velocity=np.zeros(3),imu_to_lidar=raw.imu_to_lidar,accel_bias=self.accel_bias)
                    f=independent.deskew_frame(raw)
                else:
                    # Explicit fixed station observations can have no IMU. This
                    # path is a declared at-rest capture, not motion detection.
                    if raw.imu_samples and not final:raise ValueError('Station IMU coverage is incomplete')
                    origins=np.zeros((len(raw.lidar_points),3)) if raw.lidar_origins is None else raw.lidar_origins
                    f=replace(raw,lidar_origins=origins,camera_pose_in_lidar=raw.calibration.T_lidar_camera if raw.calibration is not None else None,
                              diagnostics={**raw.diagnostics,'coordinate_reference':'lidar_sweep_end','commissioning_static_without_imu':True})
                carried=None
            else:
                if carried is None:
                    velocity=self.initial_velocity if previous_pose is None else np.zeros(3)
                    carried=ContinuousTimeIMUDeskewer(initial_pose=raw.sensor_pose_world if previous_pose is None else previous_pose,
                        initial_velocity=velocity,imu_to_lidar=raw.imu_to_lidar,accel_bias=self.accel_bias)
                    if previous_end is not None and not resumed:carried.last_timestamp=previous_end
                elif not np.allclose(carried.imu_to_lidar,raw.imu_to_lidar,atol=1e-10):
                    raise ValueError('IMU extrinsics changed inside causal commissioning sequence')
                f=carried.deskew_frame(raw)
            f=replace(f,diagnostics={**f.diagnostics,'commissioning_preparation_mode':mode})
            calibrated+=f.calibration is not None;self.uncalibrated_depth+=f.depth is not None and f.calibration is None
            cloud=np.asarray(f.lidar_points[:,:3]);full_cloud=cloud
            if len(cloud)>self.budgets['registration_points']:cloud=cloud[np.linspace(0,len(cloud)-1,self.budgets['registration_points']).astype(int)]
            if writer is None and not self.path_only:clouds.append(full_cloud)
            if len(cloud)<10:raise ValueError("Insufficient commissioning returns")
            if f.diagnostics.get('pose_is_final'):graph.poses=[f.sensor_pose_world.copy()]  # placed by tools/join_stops.py, which checked every pair
            elif graph.clouds:
                # Supplied station pose is an initialization, refined against observations.
                guess=f.sensor_pose_world;prior_relative=inverse(graph.poses[-1])@guess
                known_prior=bool(f.diagnostics.get('pose_prior_valid',not np.allclose(guess,np.eye(4))))
                coarse_report={'station':len(self.poses),'prior_declared':known_prior,'method':'causal_imu_prediction' if mode=='causal_mobile' else 'pose_prior'}
                # With a prediction to start from the search was made and thrown away; it is for scans that have none.
                try:
                    if resumed or not known_prior and mode!='causal_mobile':
                        coarse,fitness=global_registration(cloud,graph.clouds[-1]);coarse_report['fpfh_ransac_fitness']=fitness
                        last=graph.keyframe_reference(-1)
                        coarse_refined,coarse_diag=point_to_plane_icp(cloud,None,coarse,voxel=graph.voxel_size,reference=last)
                        prior_refined,prior_diag=point_to_plane_icp(cloud,None,prior_relative,voxel=graph.voxel_size,reference=last)
                        def score(diag):return diag['rmse']/max(diag['fitness'],1e-6)+.1*(1-diag['fitness'])
                        if score(coarse_diag)<score(prior_diag):guess=graph.poses[-1]@coarse_refined;coarse_report['method']='fpfh_ransac'
                except ValueError as error:coarse_report['fpfh_ransac_error']=str(error)
                coarse_reports.append(coarse_report)
                try:graph.add_scan(cloud,guess)
                except ValueError:
                    relative,fitness=global_registration(cloud,graph.clouds[-1])
                    graph.add_scan(cloud,graph.poses[-1]@relative)
            else:graph.add_scan(cloud,f.sensor_pose_world)
            if self.poses and graph.last_diagnostics.get('weakest_direction',1.)<WEAK_DIRECTION and slide_cost(graph.keyframe_reference(-2),graph.keyframe_reference(-1),inverse(graph.poses[-2])@graph.poses[-1],graph.last_diagnostics['weakest_axis'])<HELD_GAIN:
                weak_scans.append(len(self.poses))
                if abs(graph.last_diagnostics['weakest_axis'][2])>.7:weak_vertical.append(len(self.poses))
            if self.path_refine and graph.clouds:path_clouds.append(graph.clouds[-1].astype(np.float32))  # about 30 kB a scan
            localized=graph.poses[-1].copy();end=raw.timestamp+raw.sweep_duration
            if mode=='causal_mobile':
                if previous_end is not None and not resumed:
                    cadence=end-previous_end
                    if cadence<=0:raise ValueError('Causal mobile commissioning must have increasing sweep-end timestamps; use declared independent stations for reset captures')
                    velocity=(localized[:3,3]-self.poses[-1][:3,3])/cadence  # the last pose as it stands after any graph correction
                    if np.linalg.norm(velocity)>MAX_SPEED:
                        raise ValueError(f'The position ran away at scan {len(self.poses)+1}: {np.linalg.norm(velocity):.1f} m/s, faster than a pushed cart (limit {MAX_SPEED:g} m/s). '
                            'The walls there probably look the same all along, or scans are missing. Put boxes along the way and record again')
                else:velocity=carried.velocity
                carried.correct_state(localized,velocity)
            localized_frame=replace(f,sensor_pose_world=localized)
            if self.path_only:pass
            elif writer is None:prepared.append(localized_frame)
            else:writer.write(localized_frame)
            self.poses.append(localized)
            if len(self.poses)%self.budgets['max_keyframes']==0 and graph.clouds and not self.path_only:
                optimized=graph.optimize();self.poses[len(self.poses)-len(optimized):]=optimized
            preparation.append({'frame_id':raw.frame_id,'mode':mode,'per_return_origins':f.lidar_origins is not None,
                'camera_pose_timed':f.camera_pose_in_lidar is not None,'pointwise_deskew_applied':not already and not f.diagnostics.get('commissioning_static_without_imu') and len(raw.imu_samples)>=2})
            previous_end=end;previous_pose=localized
        if not self.poses:raise ValueError('No commissioning scans supplied')
        if writer is not None:writer.close()
        if self.path_only:
            refined=None;self.path_clouds=path_clouds
            if self.path_refine:self.poses,refined=refine_path(path_clouds,self.poses,[gap['scan'] for gap in capture_gaps],tear_m=.4)
            self.report={'commissioning':{'capture_gaps':capture_gaps,'weak_direction_scans':weak_scans,'weak_direction_vertical':weak_vertical,'path_refine':refined}};return self
        # Multi-station loops need not wait for a long mobile odometry history.
        for a in range(len(graph.clouds)):
            for b in range(a+2,len(graph.clouds)):
                initial=inverse(graph.poses[a])@graph.poses[b]
                T,diag=point_to_plane_icp(None,None,initial,voxel=graph.voxel_size,reference=graph.keyframe_reference(a),source_reference=graph.keyframe_reference(b))
                if diag['fitness']>.4 and diag['rmse']<.15:graph.edges.append((a,b,T,diag['information']))
        if graph.clouds:optimized=graph.optimize();self.poses[len(self.poses)-len(optimized):]=optimized
        refined=None
        if self.path_refine and path_clouds:self.poses,refined=refine_path(path_clouds,self.poses,[gap['scan'] for gap in capture_gaps]);path_clouds=[]
        if writer is None:
            self.prepared_frames=tuple(replace(frame,sensor_pose_world=pose) for frame,pose in zip(prepared,self.poses))
            combined=np.concatenate([transform_points(T,p) for T,p in zip(self.poses,clouds)])
            cloud=as_cloud(combined,self.voxel_size)
            if len(cloud.points)>self.budgets['reconstruction_points']:
                raise ValueError('Direct reconstruction point budget exceeded; provide storage_path for complete tiled observations')
        else:
            self.prepared_frames=FrameReplaySequence(self.storage_path/'prepared_frames',self.poses)
            options={key:self.budgets[key] for key in ('tile_size','max_resident_tiles','max_resident_bytes','max_disk_bytes','sqlite_cache_bytes')}
            self.point_store=DiskPointCloud(self.storage_path/'surface_tiles',self.voxel_size,**options)
            lidar=self.prepared_frames.without_images()
            for frame,pose in zip(read_ahead(lidar),self.poses):self.point_store.add(transform_points(pose,frame.lidar_points[:,:3]))
            self.point_store.flush();cloud=as_cloud(self.point_store.sample(self.budgets['reconstruction_points'],self.seed),0)
        if capture_gaps:self._check_gap_joins(capture_gaps)
        self.floor_transform,floor_report=fit_floor_transform(np.asarray(cloud.points),voxel_size=self.voxel_size,
            sensor_positions=np.array([pose[:3,3] for pose in self.poses]),declared_lidar_height=self.declared_lidar_height,gravity_up=self.gravity_up)
        cloud.transform(self.floor_transform)
        if self.point_store is not None:self.point_store.transform=self.floor_transform;self.point_store.flush()
        self.points=np.asarray(cloud.points).copy();cloud.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=self.voxel_size*4,max_nn=30))
        cloud.orient_normals_consistent_tangent_plane(20)
        # Poisson's native worker state can race after other OpenMP consumers
        # have run. Offline single-thread reconstruction is deterministic and
        # avoids the repeated-call crash without changing the reconstruction.
        self.poisson_mesh,density=o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(cloud,depth=self.poisson_depth,n_threads=1)
        # Screened Poisson closes unobserved regions. Preserve this inferred
        # surface separately; never use its imputed closure for collision/free-space.
        closure_scale=1.1;raw_closed=self.poisson_mesh.is_watertight()
        if raw_closed:self.watertight_mesh=copy.deepcopy(self.poisson_mesh)
        else:
            expanded,_=o3d.geometry.TriangleMesh.create_from_point_cloud_poisson(cloud,depth=self.poisson_depth,scale=1.5,n_threads=1)
            if expanded.is_watertight():self.watertight_mesh=expanded;closure_scale=1.5
        density=np.asarray(density)
        if len(density):self.poisson_mesh.remove_vertices_by_mask(density<np.quantile(density,.02))
        self.poisson_mesh=self.poisson_mesh.crop(cloud.get_axis_aligned_bounding_box())
        self.poisson_mesh.compute_vertex_normals()
        volume=None if writer is not None else o3d.pipelines.integration.ScalableTSDFVolume(voxel_length=self.voxel_size,sdf_trunc=4*self.voxel_size,color_type=o3d.pipelines.integration.TSDFVolumeColorType.RGB8)
        integrated=0;rectification=[]
        for frame,pose in (() if writer is not None else zip(self.prepared_frames,self.poses)):
            if frame.depth is None or frame.rgb is None or frame.calibration is None:continue
            rgb,depth,rectified=rectify_rgbd_for_tsdf(frame.rgb,frame.depth,frame.calibration)
            rectification.append({'frame_id':frame.frame_id,**rectified})
            rgbd=o3d.geometry.RGBDImage.create_from_color_and_depth(o3d.geometry.Image(rgb),o3d.geometry.Image(depth),depth_scale=1.,depth_trunc=6.,convert_rgb_to_intensity=False)
            K=frame.calibration.K;h,w=frame.depth.shape
            intrinsic=o3d.camera.PinholeCameraIntrinsic(w,h,K[0,0],K[1,1],K[0,2],K[1,2])
            capture=frame.calibration.T_lidar_camera if frame.camera_pose_in_lidar is None else frame.camera_pose_in_lidar
            Twc=self.floor_transform@pose@capture
            volume.integrate(rgbd,intrinsic,inverse(Twc));integrated+=1
        if writer is None:tsdf=volume.extract_triangle_mesh();tiled_report=None
        else:
            tsdf,tiled_report=reconstruct_tsdf_tiles(self.prepared_frames if calibrated else (),self.poses,self.floor_transform,self.storage_path/'tsdf_tiles',self.voxel_size,
                rectify_rgbd_for_tsdf,tile_resolution=self.budgets['tsdf_tile_resolution'],max_preview_vertices=self.budgets['mesh_preview_vertices'],
                max_preview_triangles=self.budgets['mesh_preview_triangles'],max_disk_bytes=self.budgets['tsdf_disk_bytes'])
            self.tsdf_archive=TSDFTileArchive(self.storage_path/'tsdf_tiles');integrated=tiled_report['frames']
        tsdf.compute_vertex_normals();self.tsdf_mesh=tsdf
        for name in ('poisson_mesh','watertight_mesh'):
            mesh=getattr(self,name)
            target=self.budgets['mesh_preview_triangles']
            if len(mesh.vertices)>self.budgets['mesh_preview_vertices']:
                target=min(target,max(1,int(len(mesh.triangles)*self.budgets['mesh_preview_vertices']/len(mesh.vertices)*.8)))
            if len(mesh.triangles)>target:setattr(self,name,mesh.simplify_quadric_decimation(target))
        # Four sparse viewpoints can yield only small disconnected TSDF fragments.
        # Retain both reconstructions; present the better covered Poisson surface.
        self.mesh=tsdf if len(tsdf.triangles)>=.25*len(self.poisson_mesh.triangles) else self.poisson_mesh
        modes=[step['mode'] for step in preparation]
        velocity_source=('provided_world_prior' if self.initial_velocity is not None else 'assumed_zero_unobservable_mobile_bootstrap') if 'causal_mobile' in modes else (
            'known_zero_at_independent_station_starts' if 'independent_station' in modes else 'externally_prepared_state')
        self.report={'stations':len(self.poses),'measured_points':len(self.points),'display_mesh_source':'tsdf_preview' if self.mesh is self.tsdf_mesh else 'poisson_inferred_preview',
                     'total_measured_surface_voxels':len(self.point_store) if self.point_store is not None else len(self.points),
                     'preview_complete':self.point_store is None or len(self.point_store)<=len(self.points),'tsdf_frames':integrated,'tsdf_triangles':len(tsdf.triangles),'mesh_triangles':len(self.mesh.triangles),'pose_graph_edges':len(graph.edges),
                     'poisson_triangles':len(self.poisson_mesh.triangles),'watertight':self.mesh.is_watertight(),'unknown_space_inferred_free':False,'floor_fit':floor_report,
                     'watertight_visual_mesh':bool(len(self.watertight_mesh.triangles) and self.watertight_mesh.is_watertight()),
                     'watertight_visual_method':'uncropped_screened_poisson','watertight_visual_scale':closure_scale,
                     'watertight_visual_closure_inferred':True,'watertight_visual_is_collision_authority':False,
                     'coarse_registration':coarse_reports,
                     'commissioning':{'requested_mode':self.commissioning_mode,'frames':preparation,'capture_gaps':capture_gaps,'weak_direction_scans':weak_scans,'weak_direction_vertical':weak_vertical,
                         'mode_counts':{mode:modes.count(mode) for mode in sorted(set(modes))},
                         'initial_velocity_world_mps':(np.zeros(3).tolist() if self.initial_velocity is None else self.initial_velocity.tolist()) if 'causal_mobile' in modes else None,
                         'initial_velocity_source':velocity_source,
                         'constant_velocity_observable_from_imu':False,'raw_observations_preserved':True},
                     'tsdf_rectification':rectification,
                     'storage':{'mode':'disk_backed' if writer is not None else 'bounded_direct','budgets':self.budgets,
                         'pose_graph':'sliding_window_globally_anchored','retired_keyframes':graph.dropped_keyframes,
                         'prepared_frame_storage':'prepared_frames' if writer is not None else None,
                         'frame_buffer_peak_bytes':writer.peak_buffer_bytes if writer is not None else size,
                         'surface_tiles':self.point_store.cells.statistics() if self.point_store is not None else None,
                         'tsdf_tiles':tiled_report},
                     'graph':{k:v for k,v in graph.last_diagnostics.items() if np.isscalar(v)}}
        if refined is not None:self.report['commissioning']['path_refine']=refined
        if weak_scans:print(weak_direction_line(self.report),flush=True)
        if capture_gaps:self.report['commissioning']['gap_join_warning']=any(g['join']['verdict']!='clear' for g in capture_gaps)
        return self
    def _check_gap_joins(self,gaps):
        """Say for each capture gap how far its join can be believed (gap_join). Reads the built frames and poses;
        changes neither. The map each scan is compared with holds only what was placed before its gap."""
        up=(0,0,1) if self.gravity_up is None else self.gravity_up
        waiting={gap['scan']:gap for gap in gaps};cells=[]
        for index,(frame,pose) in enumerate(zip(self.prepared_frames if isinstance(self.prepared_frames,tuple) else self.prepared_frames.without_images(),self.poses)):
            if index in waiting:
                gap=waiting.pop(index)
                try:gap['join']=gap_join(frame.lidar_points,np.concatenate(cells),pose,self.poses[index-1],gap['seconds']+frame.sweep_duration,up)
                except (ValueError,MemoryError) as error:gap['join']={'verdict':'not_checked','reason':f'{type(error).__name__}: {error}','check_s':0.}
                print(gap_join_lines({'commissioning':{'capture_gaps':[gap]}})[0],flush=True)
                if not waiting:return
            cells.append(_voxel_first(transform_points(pose,frame.lidar_points[:,:3]),.05))
            if len(cells)>=32:cells=[_voxel_first(np.concatenate(cells),.05)]
    def iter_measured_points(self,bounds=None):
        if self.point_store is not None:yield from self.point_store.iter_points(bounds)
        else:
            points=self.points
            if bounds is not None:
                b=np.asarray(bounds,float);points=points[np.all((points>=b[[0,2,4]])&(points<b[[1,3,5]]),axis=1)]
            for start in range(0,len(points),65536):yield points[start:start+65536]
    def iter_tsdf_meshes(self,bounds=None):
        if self.tsdf_archive is not None:yield from self.tsdf_archive.iter_meshes(bounds)
        elif len(self.tsdf_mesh.vertices):yield self.tsdf_mesh
    def distances(self,points,radius=2.):
        """Exact measured-map residuals within radius; +inf beyond it.

        Default 2 m matches the neural context's existing distance clipping.
        Use radius=None for a slower globally exact streamed search.
        """
        if self.point_store is not None:return self.point_store.distances(points,radius)
        from scipy.spatial import cKDTree
        points=np.asarray(points,float)[:,:3]
        if not len(self.points):return np.full(len(points),np.inf)
        tree=getattr(self,'_distance_tree',None)
        if tree is None:self._distance_tree=cKDTree(self.points);tree=self._distance_tree
        return tree.query(points,k=1,workers=1,distance_upper_bound=np.inf if radius is None else np.nextafter(float(radius),np.inf))[0]
    def load_local_points(self,pose_or_center,radius=8.,max_points=100000):
        """Exact local measured centroids in floor-aligned WORLD coordinates.

        Exceeding the point allowance is a resource error, never a hidden
        downsample or an assertion that this measured region is empty.
        """
        center=np.asarray(pose_or_center,float)
        if center.shape==(4,4):center=center[:3,3]
        if center.shape!=(3,) or not np.isfinite(center).all() or not np.isfinite(radius) or radius<=0 or max_points<1:
            raise ValueError('Invalid local measured-point request')
        lower=center-radius;upper=center+radius;bounds=np.array([lower[0],upper[0],lower[1],upper[1],lower[2],upper[2]])
        chunks=[];count=0
        from .tiled_map import MapBudgetExceeded
        for points in self.iter_measured_points(bounds):
            points=points[np.linalg.norm(points-center,axis=1)<=radius];count+=len(points)
            if count>max_points:raise MapBudgetExceeded('Local ICP measured-point budget exceeded; adjust radius/budget explicitly')
            if len(points):chunks.append(points)
        return np.concatenate(chunks) if chunks else np.empty((0,3))
    def close(self):
        if self.point_store is not None:self.point_store.close()
    def save(self,path):
        path=Path(path);path.mkdir(parents=True,exist_ok=True)
        np.savez_compressed(path/'measured_map.npz',points=self.points,floor_transform=self.floor_transform,poses=np.array(self.poses),voxel_size=self.voxel_size)
        if len(self.mesh.vertices):o3d.io.write_triangle_mesh(str(path/'mesh.ply'),self.mesh)
        if len(self.tsdf_mesh.vertices):o3d.io.write_triangle_mesh(str(path/'tsdf_mesh.ply'),self.tsdf_mesh)
        if len(self.poisson_mesh.vertices):o3d.io.write_triangle_mesh(str(path/'poisson_mesh.ply'),self.poisson_mesh)
        if len(self.watertight_mesh.vertices):o3d.io.write_triangle_mesh(str(path/'watertight_mesh.ply'),self.watertight_mesh)
        elif (path/'watertight_mesh.ply').exists():(path/'watertight_mesh.ply').unlink()
        (path/'reconstruction.json').write_text(json.dumps(self.report,indent=2),encoding='utf-8')
    @classmethod
    def load(cls,path):
        path=Path(path)
        with np.load(path/'measured_map.npz',allow_pickle=False) as z:
            out=cls(float(z['voxel_size']));out.points=z['points'];out.floor_transform=z['floor_transform'];out.poses=list(z['poses'])
        if (path/'mesh.ply').exists():out.mesh=o3d.io.read_triangle_mesh(str(path/'mesh.ply'))
        if (path/'tsdf_mesh.ply').exists():out.tsdf_mesh=o3d.io.read_triangle_mesh(str(path/'tsdf_mesh.ply'))
        if not len(out.mesh.vertices):out.mesh=out.tsdf_mesh
        if (path/'poisson_mesh.ply').exists():out.poisson_mesh=o3d.io.read_triangle_mesh(str(path/'poisson_mesh.ply'))
        if (path/'watertight_mesh.ply').exists():out.watertight_mesh=o3d.io.read_triangle_mesh(str(path/'watertight_mesh.ply'))
        if (path/'surface_tiles/points.json').exists():out.point_store=DiskPointCloud.load(path/'surface_tiles')
        if (path/'tsdf_tiles/manifest.json').exists():out.tsdf_archive=TSDFTileArchive(path/'tsdf_tiles')
        if (path/'prepared_frames/manifest.json').exists():out.prepared_frames=FrameReplaySequence(path/'prepared_frames',out.poses)
        out.report=json.loads((path/'reconstruction.json').read_text(encoding='utf-8'));return out
