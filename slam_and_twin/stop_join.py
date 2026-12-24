"""Join parked stops of the cart into one map frame: the second way to map a room when a pushed scan fails.

Gravity and the taped LiDAR height leave x, y and heading open for each stop. A stop is searched for in everything joined
so far (global_relocalize, which refuses look-alikes), near the stop recorded before it. When all are placed, every pair that
shares a view is registered once more and one pose graph settles them. Nothing here uses the IMU between the stops, so a
LiDAR that went silent while the cart was being pushed does no harm. Tested on simulated rooms only.
"""
import numpy as np
import open3d as o3d
from core.se3_math import inverse,transform_points
from .change_report import scan_bend
from .global_relocalization import TwinEvidence,TwinSearchIndex,_level,_voxel_first,scan_and_rays,global_relocalize,usable_returns
from .icp_pose_graph import point_to_plane_icp,prepare_reference

REACH_M=2.5          # a stop is searched for within this distance of the one before it (the marks are 1 to 1.5 m apart)
AGREED=.8;BELOW=.1   # of what a stop saw, this much must be where the other stops saw something, and at most this much less than for the usual
                     # stop; in simulated rooms true stops had .97 to 1.0, stops from another room .65 and .80
SETTLED_M=.15;SETTLED_DEG=2.   # the last registration may move a stop by this much against its neighbours
MIN_FITNESS=.35;MAX_RMSE=.12


def _settle_all(clouds,poses):
    """Every overlapping pair once more, then one pose graph over all stops. Returns (poses, pairs used)."""
    geometry=[prepare_reference(c,.12) for c in clouds];registration=o3d.pipelines.registration;graph=registration.PoseGraph();pairs=0;linked={0}
    for T in poses:graph.nodes.append(registration.PoseGraphNode(T))
    for j in range(len(poses)):
        for i in range(j):
            guess=inverse(poses[i])@poses[j]
            T,found=point_to_plane_icp(None,None,guess,max_distance=.3,voxel=.12,reference=geometry[i],source_reference=geometry[j])
            moved=np.linalg.norm((inverse(guess)@T)[:3,3])
            if found['fitness']<MIN_FITNESS or found['rmse']>MAX_RMSE or found['information_rank']<6 or moved>.3:continue
            graph.edges.append(registration.PoseGraphEdge(j,i,T,found['information'],uncertain=False));pairs+=1
            if i in linked or j in linked:linked|={i,j}
    if len(linked)<len(poses):return [T.copy() for T in poses],pairs  # somebody hangs on nothing: keep the search result, which was checked
    registration.global_optimization(graph,registration.GlobalOptimizationLevenbergMarquardt(),registration.GlobalOptimizationConvergenceCriteria(),
        registration.GlobalOptimizationOption(max_correspondence_distance=.12,edge_prune_threshold=.25,preference_loop_closure=1.,reference_node=0))
    return [np.asarray(node.pose).copy() for node in graph.nodes],pairs


def join_stops(stops,lidar_height):
    """stops: [(cloud (N,3) in the LiDAR frame, up in the LiDAR frame)] in the order they were made.

    Returns {'accepted', 'reason', 'poses': {stop: floor_T_lidar}, 'left_out': {stop: reason}, 'bend', 'pairs'}; poses put z=0 on the
    floor and the first stop at x=y=0. A stop that fits nowhere, or in two places, is left out by name and never guessed."""
    found=_join(stops,lidar_height,());strangers={}
    while found['accepted']:
        share={k:_agreed(k,found['poses'],stops) for k in found['poses'] if k};worst=min(share,key=share.get)
        if share[worst]>=max(AGREED,np.median(list(share.values()))-BELOW):break
        # It may have drawn others to the wrong place: join again without it.
        strangers[worst]=f'only {share[worst]:.0%} of what it saw is where the other stops saw something';found=_join(stops,lidar_height,strangers)
    return {**found,'left_out':{**found['left_out'],**strangers}}


def _agreed(k,poses,stops):
    """Share of stop k's returns that the other stops explain."""
    others=TwinEvidence(_voxel_first(np.concatenate([transform_points(poses[j],usable_returns(stops[j][0])) for j in poses if j!=k]),.05))
    return others.score(*scan_and_rays(usable_returns(stops[k][0])),poses[k])[0]


def _join(stops,lidar_height,without):
    clouds=[usable_returns(c) for c,_ in stops];ups=[np.asarray(u,float) for _,u in stops];out={'accepted':False,'reason':None,'poses':{},'left_out':{},'bend':None,'pairs':0}
    if len(stops)<2:return {**out,'reason':'at least two stops are needed'}
    first=_level(ups[0]);first[2,3]=float(lidar_height);poses={0:first};waiting=[k for k in range(1,len(stops)) if k not in without];why={}
    while waiting:
        placed=False;index=TwinSearchIndex(_voxel_first(np.concatenate([transform_points(poses[k],clouds[k]) for k in sorted(poses)]),.05))
        for k in list(waiting):
            near=min(poses,key=lambda other:(abs(other-k),other));centre=poses[near][:3,3];found=global_relocalize(clouds[k],index,ups[k],(centre,REACH_M*abs(near-k)))
            if not found['accepted']:why[k]=found['reason'];continue
            pose=found['pose'];off=abs(pose[2,3]-float(lidar_height))
            if off>.15:why[k]=f'it would stand {off:.2f} m above or below the floor';continue
            poses[k]=pose;waiting.remove(k);placed=True;break  # the next search sees this stop too
        if not placed:break
    out['left_out']={k:why[k] for k in waiting};order=sorted(poses)
    if len(order)<2:return {**out,'reason':'no stop could be joined to the first: '+(why[waiting[0]] if waiting else '')}
    settled,out['pairs']=_settle_all([clouds[k] for k in order],[poses[k] for k in order])
    # The graph may tip the whole map a little; gravity at the first stop is the better witness.
    fix=first@inverse(settled[0]);settled=[fix@T for T in settled]
    moves=[inverse(poses[k])@T for k,T in zip(order,settled)];shift=max(float(np.linalg.norm(m[:3,3])) for m in moves);turn=max(float(np.degrees(np.arccos(np.clip((np.trace(m[:3,:3])-1)/2,-1,1)))) for m in moves)
    if shift>SETTLED_M or turn>SETTLED_DEG:return {**out,'reason':f'the stops do not fit together: settling them moved one by {shift:.2f} m / {turn:.1f} deg'}
    bend=scan_bend([(transform_points(T,clouds[k]),T[:3,3]) for k,T in zip(order,settled)]);out['bend']=bend
    if bend['bent']:return {**out,'reason':f"the stops do not fit together: two of them disagree by {bend['worst_m']:.2f} m / {bend['worst_deg']:.1f} deg about the same walls"}
    if 2*len(order)<=len(stops):return {**out,'reason':f'only {len(order)} of {len(stops)} stops could be joined'}
    return {**out,'accepted':True,'poses':dict(zip(order,settled))}
