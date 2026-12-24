"""What changed in a room between two scans that share one frame.

A scan is a list of looks (points (N,3), sensor position (3,) or one per point (N,3)): one place the LiDAR stood, or one
stretch of time. A surface is only called gone when later rays went THROUGH its place, and only called new when earlier
rays went through it. Everything else that has no counterpart is unseen, never a change. What came or went while its own
scan was running (somebody walking) is not a change either. The two scans must already be aligned to a few centimetres.
"""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
import zipfile,zlib
import numpy as np
from scipy import ndimage
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from core.se3_math import transform_points
from .icp_pose_graph import ICPReference,covariance_normals,prepare_reference
from .global_relocalization import _settle,_voxel_first,usable_returns


@contextmanager
def readable(name):
    """Turn whatever a missing, damaged or cut short file raises while it is read into one sentence with the scan's name."""
    try:yield
    except (OSError,ValueError,KeyError,IndexError,TypeError,AttributeError,EOFError,NotImplementedError,zipfile.BadZipFile,zlib.error) as error:
        if isinstance(error,ValueError) and str(error).startswith(('Recording is still active','Recording is incomplete')):raise ValueError(f'{name}: {error}') from error
        why=' '.join(str(error).split())[:160];raise ValueError(f'{name}: a file of this scan is missing, damaged or cut short ({type(error).__name__}: {why})') from error


def scan_around(folder):
    """The saved twin or recording that `folder` is or lies in, else None: scans are only read, whichever they are."""
    folder=Path(folder).resolve()
    return next((f for f in (folder,*folder.parents) if (f/'measured_map.npz').is_file() or (f/'manifest.json').is_file()),None)


CELL=.10          # m, grid of the comparison
SAME=.15          # m, a surface this near in the other scan is the same surface
SHORT=.20         # m, a ray says nothing about the last stretch before its return
MAX_RAYS=250000   # rays followed per scan, spread evenly over its returns; 60000 missed boxes with under 200 returns on them
MIN_RAYS=3        # rays that must cross a place before it counts as seen through
MIN_CELLS=6       # smaller groups are noise
CROSSING=.5       # |cos| between a ray and the surface normal above which it goes through the surface, not along it
ACROSS=.25        # share of a group that rays must have crossed so; the normals of single cells at an edge are not reliable
BENT_M=.17;BENT_DEG=2.  # two places of one scan may disagree by this much about the same surfaces; more is a bent scan
PAIR_SEEN=.45     # share of one place's points that must lie on the other's surfaces before the pair says anything
PAIR_GAIN=.05     # and laying them on each other again must raise that share by this much before it counts as a bend
PASSING=.5        # a surface that this share of its own scan's looks saw away was only passing
MOST_UNSEEN=20    # pieces of later surface in unseen places that are listed
STATIONS=6        # places of a scan that are looked at, spread over the room
PLACES=10         # with those spread over time: a path that comes back to its start may come back in the wrong place
APART_M=.5        # m, places nearer to each other than this are one viewpoint
MOVED_SIZE=.6     # a pair is one moved object when the smaller has at least this share of the larger's cells


def _cells(points,origin):return np.floor((points-origin)/CELL).astype(np.int64)


def _crossings(scan,wanted,origin,shape,max_rays=None,normal=None):
    """How many rays crossed each wanted cell (M,3) before their return. With the surface normal of each cell, only rays
    that meet the surface steeply: one that runs along it stays in the open part of the cell and never went through.
    wanted None: every cell of the grid, in the order of np.ravel_multi_index."""
    total=int(np.prod(shape)) if wanted is None else len(wanted)
    if wanted is not None:row=np.full(int(np.prod(shape)),-1,np.int32);row[np.ravel_multi_index(wanted.T,shape)]=np.arange(total)
    counts=np.zeros(total,np.int64);share=max(1,int(np.ceil(sum(len(p) for p,_ in scan)/(max_rays or MAX_RAYS))))
    for points,sensor in scan:
        sensor=np.broadcast_to(sensor,points.shape)[::share];rays=points[::share]-sensor;length=np.linalg.norm(rays,axis=1);direction=rays/np.maximum(length,1e-9)[:,None]
        for start in range(0,len(rays),4000):
            block=slice(start,start+4000);steps=np.arange(.1,max(float(length[block].max())-SHORT,.11),CELL/2)
            owner,step=np.nonzero(steps[None]<(length[block]-SHORT)[:,None])
            cells=_cells(sensor[block][owner]+direction[block][owner]*steps[step,None],origin);inside=((cells>=0)&(cells<shape)).all(1);owner=owner[inside]
            target=np.ravel_multi_index(cells[inside].T,shape)
            if wanted is not None:target=row[target];wants=target>=0;target,owner=target[wants],owner[wants]
            if normal is not None:steep=np.abs(np.einsum('ij,ij->i',normal[target],direction[block][owner]))>CROSSING;target,owner=target[steep],owner[steep]
            np.add.at(counts,np.unique(owner.astype(np.int64)*total+target)%total,1)
    return counts


def faces(reference,poses,*stands):
    """The points of a prepared cloud whose surface shows the same side to its own place and to one of the others. From the two
    sides of a wall two faces are seen, a wall's thickness apart; laid on each other they look like a shift of the scan.
    poses: where the cloud's own place stood, in the cloud's frame; stands: (3,) or (N,3) in the same frame."""
    front=np.einsum('ij,ij->i',np.asarray(poses,float)-reference.points,reference.normals);keep=np.zeros(len(front),bool)
    for stand in np.vstack(stands):keep|=front*np.einsum('ij,ij->i',stand-reference.points,reference.normals)>0
    return ICPReference(reference.points[keep],reference.normals[keep],reference.quality[keep],cKDTree(reference.points[keep]),reference.input_count)


def scan_bend(places,most_m=BENT_M,most_deg=BENT_DEG):
    """How far the places of ONE scan disagree about where the same surfaces are: the mark of a path that drifted.

    places: (points (N,3), sensor position (3,)) in the scan's frame. Every pair is laid on each other again, starting from
    where the scan put them; whatever they then shift by is an error of the scan. Only surfaces that show both places the same
    side are used, or the two faces of a wall would pass for a shift. A changed room cannot cause it, because both
    places saw the same one. Pairs that see too little in common say nothing: 'parts' counts the groups of places that no pair
    connects, 'part_of' the group of each place, and a bend between two such parts stays unknown. JSON-ready."""
    ready=[]
    for points,sensor in places:
        try:ready.append((prepare_reference(points,.12),np.asarray(sensor,float)))
        except ValueError:ready.append(None)  # nothing flat enough in view to compare
    worst=[0.,0.];pairs=0;linked=np.eye(len(ready),dtype=bool);bent=False
    for i in (i for i,place in enumerate(ready) if place):
        for j in (j for j in range(i) if ready[j]):
            (whole,here),(other,there)=ready[i],ready[j];reference,source=faces(whole,here,there),faces(other,there,here)
            share=lambda T:float(np.isfinite(reference.tree.query(transform_points(T,source.points),distance_upper_bound=.12)[0]).sum())/len(other.points)
            if min(len(reference.points),len(source.points))<6:continue
            try:T,fit=_settle(None,SimpleNamespace(reference=reference),source,np.eye(4))
            except ValueError:continue
            after=share(T)
            if fit['information_rank']<6 or after<PAIR_SEEN:continue
            pairs+=1;linked[i,j]=linked[j,i]=True;middle=(here+there)/2
            metres=float(np.linalg.norm(T[:3,:3]@middle+T[:3,3]-middle));degrees=float(np.degrees(np.arccos(np.clip((np.trace(T[:3,:3])-1)/2,-1,1))))
            off=metres>most_m or degrees>most_deg
            if off and after<share(np.eye(4))+PAIR_GAIN:continue  # it slid along something without fitting better
            bent|=off;worst=[max(worst[0],metres),max(worst[1],degrees)]
    parts,part_of=connected_components(linked) if ready else (0,np.zeros(0,int))
    return {'bent':bent,'worst_m':round(worst[0],3),'worst_deg':round(worst[1],2),'pairs':pairs,'places':len(places),'parts':int(parts),'part_of':part_of.tolist()}


def _spread(positions,count):
    """Indices of up to `count` places at least APART_M from each other, each the farthest from those before it."""
    chosen=[0]
    while len(chosen)<count:
        gap=np.linalg.norm(positions[:,None]-positions[chosen],axis=2).min(1)
        if gap.max()<APART_M:break
        chosen.append(int(gap.argmax()))
    return chosen


def _places(positions):
    """(indices of the places to check, how many of them are viewpoints of their own): spread over the room first, then over time."""
    chosen=_spread(positions,STATIONS);viewpoints=len(chosen);count=len(positions)
    if viewpoints>=3:chosen+=[k for k in dict.fromkeys(np.linspace(count-1,0,PLACES).round().astype(int).tolist()) if k not in chosen][:PLACES-viewpoints]
    return chosen,viewpoints


def map_bend(cloud,poses):
    """scan_bend for a finished map: cloud(i) gives the returns of scan i in its own frame, poses[i] where that scan stood."""
    poses=np.asarray(poses,float).reshape(-1,4,4);chosen,_=_places(poses[:,:3,3])
    return scan_bend([(transform_points(poses[k],usable_returns(cloud(k))),poses[k][:3,3]) for k in chosen])


def bend_unknown(bend):
    """What the check for a bend could not see, or None. A scan from one place has nothing to compare and nothing to bend."""
    if bend['bent'] or bend['places']<2 or bend['pairs'] and bend['parts']<2:return None
    return (f"NOTE: a bend could NOT be ruled out: the places of the scan fall into {bend['parts']} parts that see too little in common to be compared. "
        'Look at the map where they meet.')


def bend_line(report):
    """The warning of a build about its own bent map, or None (also for reports from before the check)."""
    bend=(report.get('commissioning') or {}).get('bend')
    if not bend:return None
    if not bend['bent']:return bend_unknown(bend)
    return (f"WARNING: this map is bent: places of the scan disagree by up to {bend['worst_m']:.2f} m / {bend['worst_deg']:.1f} deg about where the same walls are "
        f"(limit {BENT_M:g} m / {BENT_DEG:g} deg). Do not use it for the live run; record the scan again, slower and in a shorter loop.")


def _passing(groups,scan,origin,shape):
    """For each group of a scan's own cells: did it stand there for only part of that scan? A look says it was away when
    it sees through more of the group than it hits. One edge seen past says nothing, hence the quarter."""
    here,away=np.zeros(len(groups),int),np.zeros(len(groups),int)
    for look in scan if groups else ():
        grid=np.zeros(shape,bool);grid[tuple(_cells(look[0],origin).T)]=True;grid=ndimage.binary_dilation(grid,np.ones((3,3,3)))
        through=np.split(_crossings([look],np.concatenate(groups),origin,shape,20000)>=MIN_RAYS,np.cumsum([len(g) for g in groups])[:-1])
        for k,cells in enumerate(groups):
            hit=grid[tuple(cells.T)];empty=int((through[k]&~hit).sum());gone=empty>hit.sum() and empty>=max(MIN_CELLS,len(hit)/4)
            away[k]+=gone;here[k]+=not gone and hit.any()
    return away>=PASSING*np.maximum(away+here,1)


def _groups(points,through,scan,origin,shape):
    grid=np.zeros(shape,bool);cells=_cells(points,origin);grid[tuple(cells.T)]=True
    labels,count=ndimage.label(grid,np.ones((3,3,3)));owner=labels[tuple(cells.T)];found=[];places=[]
    for k in range(1,count+1):
        members=points[owner==k];own=np.unique(cells[owner==k],axis=0);size=len(own)
        if size<MIN_CELLS or len(np.unique(cells[(owner==k)&through],axis=0))<ACROSS*size:continue
        low,high=members.min(0),members.max(0);places.append(own)
        found.append({'centre':((low+high)/2).round(3).tolist(),'size':(high-low).round(3).tolist(),'cells':size})
    return [g for g,passing in zip(found,_passing(places,scan,origin,shape)) if not passing]


def change_report(before,after):
    """{'appeared','disappeared','moved': lists, 'unseen_share': share of the earlier surface the later scan never saw,
    'later_unseen_share': share of the later surface that stands where the earlier scan never saw, 'later_unseen': the
    largest pieces of it}. Something moved into such a place is only listed as gone: nobody can say it was not there before."""
    before,after=([(np.asarray(p,float)[:,:3],np.asarray(s,float)) for p,s in scan if len(p)] for scan in (before,after))
    if not before or not after:raise ValueError('a change report needs points in both scans')
    old,new=(np.concatenate([p for p,_ in scan]) for scan in (before,after));everything=np.concatenate((old,new))
    origin=everything.min(0)-CELL;shape=tuple((np.ceil((everything.max(0)-origin)/CELL)+2).astype(int))
    if np.prod(shape)>60_000_000:raise ValueError('the scans cover too much space for one change report')
    def lonely(points,other):return points[~np.isfinite(cKDTree(other).query(points,distance_upper_bound=SAME)[0])]
    def crossed(points,own,scan):  # (seen through, seen through steeply) for each point
        if not len(points):return np.zeros((2,0),bool)
        cells,first,back=np.unique(_cells(points,origin),axis=0,return_index=True,return_inverse=True);surface=_voxel_first(own,.05)
        normal=covariance_normals(surface)[0][cKDTree(surface).query(points[first])[1]]
        return np.array([_crossings(scan,cells,origin,shape,normal=n)>=MIN_RAYS for n in (None,normal)])[:,back.ravel()]
    missing,extra=lonely(old,new),lonely(new,old);(seen,through),(clear,across)=crossed(missing,old,after),crossed(extra,new,before)
    gone=_groups(missing[seen],through[seen],before,origin,shape);come=_groups(extra[clear],across[clear],after,origin,shape);moved=[]
    pairs=sorted((float(np.abs(np.subtract(a['size'],b['size'])).max()),i,j) for i,a in enumerate(gone) for j,b in enumerate(come)
        if min(a['cells'],b['cells'])>=MOVED_SIZE*max(a['cells'],b['cells']))
    used=set(),set();hidden=extra[~clear]
    for difference,i,j in pairs:
        if difference>.25 or i in used[0] or j in used[1]:continue
        used[0].add(i);used[1].add(j)
        moved.append({'from':gone[i]['centre'],'to':come[j]['centre'],'size':come[j]['size'],
            'distance':round(float(np.linalg.norm(np.subtract(come[j]['centre'],gone[i]['centre']))),3)})
    cells=lambda points:len(np.unique(_cells(points,origin),axis=0)) if len(points) else 0
    return {'appeared':[g for j,g in enumerate(come) if j not in used[1]],'disappeared':[g for i,g in enumerate(gone) if i not in used[0]],
        'moved':moved,'unseen_share':round(cells(missing[~seen])/max(cells(old),1),3),'later_unseen_share':round(cells(hidden)/max(cells(new),1),3),
        'later_unseen':sorted(_groups(hidden,np.ones(len(hidden),bool),after,origin,shape),key=lambda g:-g['cells'])[:MOST_UNSEEN] if len(hidden) else []}
