"""Lesson 3 (docs/learn/03-scan-matching-icp.md): point-to-plane ICP in a room corner and in a bare corridor.

    python tools/learn/icp.py
    python tools/learn/icp.py --pillar

Both scans are SYNTHETIC points on planes with 5 mm noise. The new scan is displaced by a known amount, so the
error of ICP's answer can be measured. In the real project nothing tells you that error.
"""
import _common
import numpy as np
from core.se3_math import inverse,se3_exp,transform_points
from slam_and_twin.global_relocalization import TwinEvidence,parked_decision,parked_fits
from slam_and_twin.icp_pose_graph import ICPPoseGraph,point_to_plane_icp,prepare_reference

OFFSET=(.2,.1,0.);TURN_DEG=3.


def plane(rng,count,corner,u,v,noise=.005):
    a,b=rng.uniform(0,1,(2,count,1));normal=np.cross(u,v)/np.linalg.norm(np.cross(u,v))
    return np.array(corner)+a*u+b*np.array(v)+normal*rng.normal(0,noise,(count,1))


def corner_room(rng):
    """Floor and two walls that meet at right angles."""
    return np.concatenate([plane(rng,4000,[0,0,0],[4,0,0],[0,4,0]),plane(rng,2000,[0,0,0],[4,0,0],[0,0,2]),
        plane(rng,2000,[0,0,0],[0,4,0],[0,0,2])])


def corridor(rng,start,end,pillar):
    """Floor and two parallel walls along x, 2 m apart. pillar: two 0.4 m faces across the way at x = 4."""
    count=int(1500*(end-start));length=[end-start,0,0]
    parts=[plane(rng,count,[start,0,0],length,[0,2,0]),plane(rng,count//2,[start,0,0],length,[0,0,2]),
        plane(rng,count//2,[start,2,0],length,[0,0,2])]
    if pillar:parts+=[plane(rng,800,[4,0,0],[0,.4,0],[0,0,2]),plane(rng,800,[4,1.6,0],[0,.4,0],[0,0,2])]
    return np.concatenate(parts)


def register(target,source_in_world,truth):
    """Displace the new scan by the inverse of the true pose, ask ICP for the pose, compare."""
    scan=transform_points(inverse(truth),source_in_world)
    estimate,report=point_to_plane_icp(scan,target,voxel=.12,iterations=60)
    error=estimate[:3,3]-truth[:3,3];weights=np.linalg.eigvalsh(report['information'][3:,3:])
    return scan,{'position_error_m':float(np.linalg.norm(error)),'along_error_m':float(abs(error[0])),
        'across_error_m':float(np.linalg.norm(error[1:])),'fitness':report['fitness'],'rmse_m':report['rmse'],
        'rank':report['information_rank'],'weakest_direction_share':float(weights[0]/weights[-1])}


def main(argv=None):
    p=_common.parser(__doc__);p.add_argument('--pillar',action='store_true',help='put a doorframe-like pillar in the corridor')
    args=p.parse_args(argv)
    truth=se3_exp(np.array([0,0,np.radians(TURN_DEG),0,0,0.]));truth[:3,3]=OFFSET
    rngs=lambda:(np.random.default_rng([1,0]),np.random.default_rng([1,1]))
    a,b=rngs();_,room=register(corner_room(a),corner_room(b),truth)
    a,b=rngs();target=corridor(a,0,8,args.pillar);scan,hall=register(target,corridor(b,2,6,args.pillar),truth)
    print(f'LOOK AT: the true offset is {OFFSET[0]:g} m in x, {OFFSET[1]:g} m in y and {TURN_DEG:g} degrees. x runs along the corridor.')
    print(f"  {'':22s}{'corner':>10s}{'corridor':>10s}")
    for label,key,form in (('error along x, m','along_error_m','.3f'),('error across, m','across_error_m','.3f'),
            ('fitness','fitness','.3f'),('RMSE, m','rmse_m','.4f'),('information rank','rank','d'),
            ('weakest/strongest','weakest_direction_share','.4f')):
        print(f'  {label:22s}{room[key]:>10{form}}{hall[key]:>10{form}}')
    # The same scan given to the class the pipeline uses to localise against a stored map: does it refuse?
    graph=ICPPoseGraph(reference_points=target)
    try:pose=graph.add_scan(scan);accepted=True;off=float(np.linalg.norm(pose[:3,3]-truth[:3,3]))
    except ValueError:accepted=False;off=None
    print(f"  ICPPoseGraph.add_scan against the corridor map: {f'accepted, {off:.3f} m from the truth' if accepted else 'refused'}")
    refusal=None
    if not args.pillar:  # only in the bare corridor: these points are not ray cast, so a pillar would hide nothing behind it
        # The parked start tries ICP from many places and refuses when two different answers fit about equally.
        fits=parked_fits(scan,prepare_reference(target,.12),TwinEvidence(target),np.eye(4))
        pose,refusal,_=parked_decision(fits)
        print(f"  the parked-start check on the same scan (parked_fits, parked_decision): {'accepted' if pose is not None else 'refused'}")
        if refusal:print(f'    {refusal}')
    _common.finish(args,{'corner':room,'corridor':hall,'graph_accepts':accepted,'graph_error_m':off,'parked_reason':refusal})


if __name__=='__main__':main()
