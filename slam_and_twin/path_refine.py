"""Correct the whole path of a commissioning scan once it is complete.

The builder registers each scan against the last few seconds only (max_keyframes), so small errors add up over a long push
and nothing notices that the cart came back to a place it already mapped. Here short stretches of the path become submaps,
stretches that are near in space but far apart in time are registered to each other, and one pose graph spreads the
difference over the path. Synthetic push of 26 m on real L2 timing: largest position error 0.22 m before, 0.05 m after
(reports/moving_scan/README.md). If the result would tear the path between neighbours, the built path is kept.
"""
import numpy as np
import open3d as o3d
from scipy.spatial.transform import Rotation,Slerp
from core.se3_math import inverse,transform_points
from .icp_pose_graph import HELD_GAIN,point_to_plane_icp,prepare_reference,slide_cost

SPAN=8               # scans per submap: about 2.7 s with four L2 sweeps per scan
VOXEL=.12            # m, of the registration geometry
REACH_M=3.           # submaps whose middles are nearer than this are compared
APART=3              # and at least this many submaps lie between them on the path
LOOPS=4              # comparisons per submap, each with another visit of the place
MAX_LOOP_M=.6        # m, a larger shift is outside what the registration can find reliably
MIN_FITNESS=.5;MAX_RMSE=.12;WEAK=.03  # what a comparison has to reach before it counts
TEAR_M=.15;TEAR_DEG=3.                # neighbours may be moved against each other by this much, no more


def _submaps(count,breaks,span):
    """Consecutive scan ranges of about `span` scans; none crosses a break (the first scan after a capture gap)."""
    out=[]
    for a,b in zip([0,*breaks],[*breaks,count]):
        cuts=list(range(a,b,span))
        if len(cuts)>1 and b-cuts[-1]<span//2:cuts.pop()
        out+=[range(i,j) for i,j in zip(cuts,[*cuts[1:],b])]
    return out


def _visits(positions,j):
    """Earlier submaps to compare submap j with: the nearest one of each separate visit to its surroundings."""
    near=[i for i in range(j-APART+1) if np.linalg.norm(positions[i]-positions[j])<REACH_M];groups=[]
    for i in near:
        if groups and i==groups[-1][-1]+1:groups[-1].append(i)
        else:groups.append([i])
    # A slow cart stays within reach for long: the oldest submap of a long visit corrects the most drift.
    chosen=[k for g in groups for k in dict.fromkeys((min(g,key=lambda i:np.linalg.norm(positions[i]-positions[j])),g[0]))]
    return sorted(chosen,key=lambda i:np.linalg.norm(positions[i]-positions[j]))[:LOOPS]


def _degrees(R):return float(np.degrees(Rotation.from_matrix(R).magnitude()))


def refine_path(clouds,poses,breaks=(),tear_m=None):
    """(corrected poses, JSON-ready report). clouds: one (N,3) per scan in its own frame; breaks: scans after a capture gap.
    tear_m: more than TEAR_M for a coarse path (tools/quick_scan_check.py), whose own steps are less sure and which is checked for a bend afterwards.
    The first pose stays where it is. report['applied'] False: the poses are returned as they came, with the reason."""
    tear_m=TEAR_M if tear_m is None else tear_m;poses=[np.asarray(p,float).copy() for p in poses];report={'applied':False,'reason':None,'submaps':0,'loops':0,'loops_refused':0,
        'largest_shift_m':0.,'largest_shift_deg':0.,'largest_tear_m':0.,'largest_tear_deg':0.}
    def keep(reason):report['reason']=reason;return poses,report
    parts=_submaps(len(poses),sorted({int(b) for b in breaks if 0<int(b)<len(poses)}),SPAN);report['submaps']=len(parts)
    if len(parts)<=APART:return keep('the path is too short to come back to a place')
    middle=[p[len(p)//2] for p in parts];base=[poses[m] for m in middle];positions=np.array([T[:3,3] for T in base]);firsts={p[0] for p in parts}&set(breaks)
    try:geometry=[prepare_reference(np.concatenate([transform_points(inverse(poses[m])@poses[i],np.asarray(clouds[i],float)[:,:3]) for i in p]),VOXEL) for p,m in zip(parts,middle)]
    except ValueError as error:return keep(f'a stretch of the path has too few surfaces ({error})')
    graph=o3d.pipelines.registration.PoseGraph();steps=[]
    # The path as corrected so far: a drift that grows for minutes is met while it is still small enough to find.
    now=[base[0]]
    for j in range(1,len(parts)):
        now.append(now[-1]@inverse(base[j-1])@base[j]);positions[j]=now[j][:3,3];oldest=None
        for i in [j-1,*_visits(positions,j)]:
            guess=inverse(now[i])@now[j];T,found=point_to_plane_icp(None,None,guess,voxel=VOXEL,reference=geometry[i],source_reference=geometry[j])
            moved=float(np.linalg.norm((inverse(guess)@T)[:3,3]));good=found['fitness']>MIN_FITNESS and found['rmse']<MAX_RMSE and found['information_rank']==6 and (found['weakest_direction']>WEAK or slide_cost(geometry[i],geometry[j],T,found['weakest_axis'])>=HELD_GAIN)
            if i==j-1:
                # Neighbours share most of their view; where the walls would let them slide, the built step is the better witness.
                # Across a capture gap the built step is itself a guess, so it may give way.
                gap=parts[j][0] in firsts
                if not good or moved>(MAX_LOOP_M if gap else tear_m):T=inverse(base[i])@base[j]
                if not gap:steps.append((i,j,T))
                now[j]=now[i]@T;positions[j]=now[j][:3,3]
            elif not good or moved>MAX_LOOP_M:report['loops_refused']+=1;continue
            else:
                report['loops']+=1
                if oldest is None or i<oldest[0]:oldest=(i,now[i]@T)
            graph.edges.append(o3d.pipelines.registration.PoseGraphEdge(j,i,T,found['information'],uncertain=i!=j-1 or gap))
        if oldest:now[j]=oldest[1];positions[j]=now[j][:3,3]
    if not report['loops']:return keep('no place was seen twice')
    for T in now:graph.nodes.append(o3d.pipelines.registration.PoseGraphNode(T))
    options=o3d.pipelines.registration
    options.global_optimization(graph,options.GlobalOptimizationLevenbergMarquardt(),options.GlobalOptimizationConvergenceCriteria(),
        options.GlobalOptimizationOption(max_correspondence_distance=VOXEL,edge_prune_threshold=.25,preference_loop_closure=1.,reference_node=0))
    after=[np.asarray(node.pose).copy() for node in graph.nodes]
    if not np.isfinite(after).all():return keep('the correction did not converge')
    for i,j,T in steps:
        change=inverse(T)@inverse(after[i])@after[j]
        report['largest_tear_m']=max(report['largest_tear_m'],float(np.linalg.norm(change[:3,3])));report['largest_tear_deg']=max(report['largest_tear_deg'],_degrees(change[:3,:3]))
    if report['largest_tear_m']>tear_m or report['largest_tear_deg']>TEAR_DEG:
        return keep(f"it would tear the path by {report['largest_tear_m']:.2f} m / {report['largest_tear_deg']:.1f} deg between neighbours")
    corrections=np.array([b@inverse(a) for a,b in zip(base,after)]);turn=Slerp(middle,Rotation.from_matrix(corrections[:,:3,:3]));refined=[]
    for i,pose in enumerate(poses):  # each scan moves by a blend of the corrections of the two submaps around it
        at=float(np.clip(i,middle[0],middle[-1]));k=min(int(np.searchsorted(middle,at,side='right'))-1,len(middle)-2);u=(at-middle[k])/(middle[k+1]-middle[k])
        if parts[k+1][0] in firsts:u=float(i>=parts[k+1][0])  # nothing is blended across a capture gap
        T=np.eye(4);T[:3,:3]=(turn(at) if 0<u<1 else Rotation.from_matrix(corrections[k+int(u>=1),:3,:3])).as_matrix()@pose[:3,:3]
        T[:3,3]=(1-u)*transform_points(corrections[k],pose[None,:3,3])[0]+u*transform_points(corrections[k+1],pose[None,:3,3])[0];refined.append(T)
    fix=poses[0]@inverse(refined[0]);refined=[fix@T for T in refined]
    moves=[inverse(a)@b for a,b in zip(poses,refined)]
    report.update(applied=True,largest_shift_m=max(float(np.linalg.norm(m[:3,3])) for m in moves),largest_shift_deg=max(_degrees(m[:3,:3]) for m in moves))
    return refined,report
