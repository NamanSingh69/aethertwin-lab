"""What changed in a room between two scans: align the later one to the earlier one, compare, write a report and a page.

    python tools/change_report.py <earlier twin> <later twin> --output reports/my_change
    python tools/change_report.py <earlier twin> <parked recording> --output reports/my_change
    python tools/change_report.py REC REC --before-part 0 0.5 --after-part 0.5 1 --lidar-height 0.09 --output out   # self check

A scan is a folder written by main.py --mode build-twin (it needs prepared_frames, the returns of every scan) or a raw
recording made while the rig stood still. A recording as the EARLIER scan also needs --lidar-height, because nothing in
it says where the floor is. Writes change_report.json and change_report.html (one file, prints on A4). Exit code 2 means
the scans could not be aligned well enough: then no change is listed. Neither scan is written to.
"""
import argparse,html,json,sys
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from command_center.assets import file_revision
from core.se3_math import inverse,transform_points
from ingestion.recorder_replayer import ReplaySource
from slam_and_twin.change_report import change_report,faces,readable,scan_around,scan_bend,_cells as _grid,_crossings,CELL,MIN_RAYS,SAME,BENT_M,BENT_DEG
from slam_and_twin.global_relocalization import (TwinSearchIndex,global_relocalize,evidence_reason,scan_and_rays,usable_returns,
    _distinct,_level,_settle,_voxel_first,INLIER_M,MAX_VIOLATION,MIN_INLIER)
from slam_and_twin.icp_pose_graph import point_to_plane_icp,prepare_reference

FRAME='twin floor frame, metres, z up'
POINTS=400_000            # returns kept per scan, spread evenly over its frames
LOOKS=12                  # stretches of time a scan is cut into (somebody walking is there in only some of them)
STATIONS=6                # places of the later scan that are searched for and checked in the earlier one
PLACES=10                 # with those spread over time: a path that comes back to its start may come back in the wrong place
APART_M=.5                # places nearer to each other than this are one viewpoint
STATION_SWEEPS=8          # raw sweeps merged per place of a recording
STILL_GYRO=.1;STILL_ACCEL=.5;STILL_M=.05;STILL_DEG=1.  # a recording beyond these was not parked (rad/s, m/s2, m, deg)
MAX_SHIFT_M=.10;MAX_SHIFT_DEG=1.5                      # one rigid alignment must fit every checked place this well

MISPLACED=.25             # a place with this share of its view standing where the earlier scan saw empty space does not fit
LOOSE=.02                 # the same for a place that nothing ties to the checked ones: there a bend looks like a change
MIN_SHARED=.3             # share of a place's surfaces that must face an earlier viewpoint before only those are used
LOOK_ALIKE=.04;LOOK_ALIKE_MOST=.08                     # a pose contradicted this little more than the best, and by no more than this, is as good


def _frames(path,name):
    """(return positions (N,3) float64, their sensor positions (N,3), IMU rows, synthetic) per frame; the camera is never decoded."""
    with readable(name):source=ReplaySource(path)
    for chunk in source.manifest['chunks']:
        with readable(name),np.load(source.path/chunk['file'],allow_pickle=False) as data:
            rows=json.loads(str(data['metadata_json']))
            if len(rows)!=int(chunk['frames']):raise ValueError('frame count mismatch inside a chunk')
            for j,fields in enumerate(rows):
                points=data[f'{j}_lidar_points'][:,:3].astype(float);length=np.linalg.norm(points,axis=1);good=np.isfinite(length)&(length>.1)&(length<25.)
                origins=data[f'{j}_lidar_origins'][good] if f'{j}_lidar_origins' in data else np.zeros((int(good.sum()),3))
                yield points[good],origins,data[f'{j}_imu'],bool(fields.get('diagnostics',{}).get('synthetic'))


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


def load_scan(path,lidar_height=None,part=(0.,1.)):
    """{'name','kind','looks','stations': [(LiDAR-frame cloud, floor_T_lidar)],'viewpoints','synthetic'} in the scan's floor frame."""
    path=Path(path);twin=(path/'measured_map.npz').is_file();name=path.resolve().name+('' if tuple(part)==(0.,1.) else f' ({part[0]*100:g}-{part[1]*100:g} %)')
    if twin:
        if not (path/'prepared_frames/manifest.json').is_file():
            raise ValueError(f'{name}: this twin keeps no prepared_frames, so nobody can say what each scan saw through. Build it again with main.py --mode build-twin')
        with readable(name),np.load(path/'measured_map.npz',allow_pickle=False) as z:poses=(z['floor_transform']@z['poses']).reshape(-1,4,4)
        folder=path/'prepared_frames'
    elif (path/'manifest.json').is_file():folder=path;poses=None
    else:raise ValueError(f'{name}: neither a saved twin (measured_map.npz) nor a recording (manifest.json)')
    with readable(name):total=len(ReplaySource(folder))
    first,last=int(part[0]*total),int(part[1]*total);count=last-first
    if count<1:raise ValueError(f'{name}: no frames in this part')
    if twin and len(poses)!=total:raise ValueError(f'{name}: {len(poses)} poses for {total} prepared frames')
    if twin:chosen,viewpoints=_places(poses[first:last,:3,3]);merge=1
    else:viewpoints=1;merge=min(STATION_SWEEPS,count);chosen=[0]
    if viewpoints<3:chosen=sorted({*chosen,*np.linspace(0,count-merge,3).astype(int).tolist()})  # one place: check it at three times instead
    clouds={k:[] for k in chosen};looks=[[] for _ in range(min(LOOKS,count))];imu=[];synthetic=False
    for index,(points,origins,samples,made) in enumerate(_frames(folder,name)):
        k=index-first
        if k<0:continue
        if k>=count:break
        synthetic|=made;imu.append(samples)
        for start in chosen:
            if start<=k<start+merge:clouds[start].append(points)
        step=max(1,int(np.ceil(len(points)*count/POINTS)));points,origins=points[k%step::step],origins[k%step::step]
        if twin:points,origins=(transform_points(poses[index],q) for q in (points,origins))
        looks[k*len(looks)//count].append((points,origins))
    if not twin:
        T=_parked_pose(name,np.concatenate(imu),lidar_height,clouds)
        looks=[[(transform_points(T,p),transform_points(T,s)) for p,s in look] for look in looks]
    looks=[(np.concatenate([p for p,_ in look]),np.concatenate([s for _,s in look])) for look in looks]
    stations=[(np.concatenate(clouds[k]),poses[first+k] if twin else T) for k in chosen]
    return {'name':name,'kind':'twin' if twin else 'parked recording','looks':[look for look in looks if len(look[0])],'stations':stations,
        'viewpoints':viewpoints,'frames':count,'returns_used':int(sum(len(p) for p,_ in looks)),'synthetic':synthetic}


def _parked_pose(name,imu,lidar_height,clouds):
    """floor_T_lidar of a rig that stood still, from gravity and the taped height; ValueError if it did not stand still."""
    if not len(imu):raise ValueError(f'{name}: no IMU samples, so up is unknown')
    advice='the rig moved during this recording: build a twin from it first (main.py --mode build-twin)'
    if np.linalg.norm(imu[:,1:4],axis=1).max()>STILL_GYRO or np.linalg.norm(imu[:,4:7].std(0))>STILL_ACCEL:raise ValueError(f'{name}: {advice}')
    start,end=(np.concatenate(clouds[k]) for k in (min(clouds),max(clouds)))
    if max(clouds)>min(clouds):
        T,_=point_to_plane_icp(end,start)
        if _distinct(T,np.eye(4),STILL_M,STILL_DEG):raise ValueError(f'{name}: {advice} (its end lies {np.linalg.norm(T[:3,3]):.2f} m from its start)')
    T=_level(imu[:,4:7].mean(0));T[2,3]=0. if lidar_height is None else float(lidar_height)
    return T


def _contradicted(before,index,points,move):
    """How many of the later points would stand where earlier rays went through. Points in unseen places do not count:
    a wrong pose can match more only because the earlier scan covered that side better."""
    points=transform_points(move,points);points=points[~np.isfinite(index.tree.query(points,distance_upper_bound=SAME)[0])]
    if not hasattr(index,'crossed'):  # followed once per earlier scan, for every cell, and then looked up
        origin=index.points.min(0)-CELL;shape=tuple((np.ceil((index.points.max(0)-origin)/CELL)+2).astype(int))
        index.crossed=origin,shape,(_crossings(before['looks'],None,origin,shape)>=MIN_RAYS).reshape(shape)
    origin,shape,crossed=index.crossed;cells=_grid(points,origin);cells=cells[((cells>=0)&(cells<shape)).all(1)]
    return float(crossed[tuple(cells.T)].sum())


def _look_alikes(before,index,later,found,move):
    """(contradiction of the chosen pose, that of the best clearly different candidate or None, how far away that one is)."""
    points=_voxel_first(later,.1);rate=lambda M,violation:_contradicted(before,index,points,M)/len(points)+violation;best=None
    T=found[0][2];own=rate(move,found[0][3][0]['violation'])
    for candidate in found[0][3]:
        if not _distinct(candidate['pose'],move@T,.5,10.) or candidate['inlier']<.4:continue
        rival=rate(candidate['pose']@inverse(T),candidate['violation'])
        if best is None or rival<best[0]:best=(rival,float(np.linalg.norm(candidate['pose'][:3,3]-(move@T)[:3,3])))
    return own,*(best or (None,None))


def align(before,after):
    """Lay the later scan on the earlier one, or say why that cannot be trusted. JSON-ready.

    Each place of the later scan is searched for in the whole earlier scan with no prior (global_relocalize refuses a
    look-alike). Places that are found must agree on ONE rigid move; that move is refined on all points and checked
    again at every place: how much of the view is explained, and how far the place alone would still shift.
    First each scan is checked against itself (scan_bend): a bent one can fit nothing as a rigid body. A place that lies
    mostly where the earlier scan never saw cannot be checked and is counted, but only if nothing there contradicts it."""
    out={'accepted':False,'reason':None,'after_to_before':None,'moved_m':None,'turned_deg':None,'tilt_deg':None,'match_share':None,'residual_m':None,
         'see_through_share':None,'score':None,'second_score':None,'contradicted':None,'rival_contradicted':None,'places_tried':0,'places_found':0,'viewpoints_checked':0,'worst_shift_m':None,'worst_shift_deg':None,
         'places_checked':0,'places_not_checked':0,'misplaced_share':None,'bend':{}}
    def refuse(reason):out['reason']=reason;return out
    for which,scan in (('earlier',before),('later',after)):
        if scan['kind']!='twin':continue  # a parked rig was already checked for having stood still
        bend=out['bend'][which]=scan_bend([(transform_points(T,usable_returns(cloud)),T[:3,3]) for cloud,T in scan['stations']])
        if bend['bent']:
            return refuse(f"the {which} scan is bent: two of its own places disagree by up to {bend['worst_m']:.2f} m / {bend['worst_deg']:.1f} deg about where the same surfaces are (limit {BENT_M:g} m / {BENT_DEG:g} deg). Record it again more slowly")
    index=TwinSearchIndex(np.concatenate([p for p,_ in before['looks']]));found=[];reasons=[];rates=[]
    sample=_voxel_first(np.concatenate([p for p,_ in after['looks']]),.1);apart=lambda a,b:_distinct(a[1]@b[2],b[1]@b[2],.25,3.)
    for cloud,T in after['stations']:
        result=global_relocalize(cloud,index,T[:3,:3].T@[0,0,1]);out['places_tried']+=1
        if out['score'] is None or result['accepted'] and not found:out.update(score=result['score'],second_score=result['second_score'])
        if not result['accepted']:reasons.append(result['reason']);continue
        found.append((result['score'],result['pose']@inverse(T),T,result['candidates']));rates.append(_contradicted(before,index,sample,found[-1][1])/len(sample))
        if len(found)>1 and min(rates)<=LOOK_ALIKE and any(not apart(a,b) for k,a in enumerate(found) for b in found[:k]):break
    out['places_found']=len(found)
    if not found:return refuse(reasons[0])
    # A place in a part the earlier scan never saw can be found where it only looks alike. The whole later scan tells which.
    right=int(np.argmin(rates));others=[rate for f,rate in zip(found,rates) if apart(f,found[right])]
    if others and (rates[right]>LOOK_ALIKE_MOST or min(others)<rates[right]+2*LOOK_ALIKE):
        return refuse('ambiguous: two places of the later scan were found, but they do not agree on where the scan lies')
    found=[f for f in found if not apart(f,found[right])];out['places_found']=len(found)
    move=max(found,key=lambda f:f[0])[1];later=np.concatenate([p for p,_ in after['looks']])
    try:move,diag=_settle(None,index,prepare_reference(later,.12),move)
    except ValueError as error:return refuse(str(error))
    own,rival,away=_look_alikes(before,index,later,found,move);out.update(contradicted=round(own,3),rival_contradicted=None if rival is None else round(rival,3))
    if rival is not None and rival<(own+LOOK_ALIKE if rival<LOOK_ALIKE_MOST else own-LOOK_ALIKE):
        return refuse(f'ambiguous: another pose {away:.1f} m away is contradicted no more than the best one ({rival:.0%} against {own:.0%}). The room looks alike from both; scan it from both ends each time')
    shift=lambda a,b:(float(np.linalg.norm(a[:3,3]-b[:3,3])),float(np.degrees(np.arccos(np.clip((np.trace(a[:3,:3].T@b[:3,:3])-1)/2,-1,1)))))
    worst=[0.,0.];checked=[];unchecked=[];best=(-np.inf,None);part_of=out['bend'].get('later',{}).get('part_of') or [0]*len(after['stations'])
    for (cloud,T),part in zip(after['stations'],part_of):
        cloud=usable_returns(cloud);inlier,through=index.score(*scan_and_rays(cloud),move@T);best=max(best,(inlier-through,(inlier,through)))
        # Nor do the far sides of walls count: the earlier scan may only have seen the other face.
        source=prepare_reference(cloud,.12);stands=transform_points(inverse(move@T),np.array([t[:3,3] for _,t in before['stations']]))
        shared=faces(source,np.zeros(3),stands);settled,_=_settle(None,index,shared if len(shared.points)>=MIN_SHARED*len(source.points) else source,move@T)
        if inlier<MIN_INLIER and index.score(*scan_and_rays(cloud),settled)[0]<MIN_INLIER:  # not even nearby does it fit
            points=_voxel_first(cloud,.1);misplaced=_contradicted(before,index,points,move@T)/len(points)
            if misplaced>MISPLACED or through>MAX_VIOLATION:
                return refuse(f'a place of the later scan does not fit: {misplaced:.0%} of what it saw would stand where the earlier scan saw empty space. One of the scans is bent, or most of the room has changed')
            unchecked.append((part,misplaced));continue  # mostly somewhere the earlier scan never saw
        worst=np.maximum(worst,shift(settled,move@T));checked.append((part,T[:3,3]))
        if through>MAX_VIOLATION:return refuse('a place of the later scan does not fit: '+evidence_reason(1.,through))
    out.update(places_checked=len(checked),places_not_checked=len(unchecked),misplaced_share=round(max([m for _,m in unchecked] or [0.]),3))
    loose=max([m for part,m in unchecked if part not in {p for p,_ in checked}] or [0.])
    against=_contradicted(before,index,sample,move)/len(sample)
    if unchecked and against>LOOK_ALIKE:
        return refuse(f'{against:.0%} of the later scan would stand where the earlier scan saw empty space, and {len(unchecked)} of its places fit nowhere: it may lie in the wrong place')
    if checked and loose>LOOSE:
        return refuse(f'a part of the later scan shares too little view with the rest to be checked, and {loose:.0%} of what one of its places saw would stand where the earlier scan saw empty space. A bent scan and a changed room cannot be told apart there')
    checked=[p for _,p in checked]
    near=np.isfinite(index.tree.query(transform_points(move,later[::max(1,len(later)//50_000)]),distance_upper_bound=INLIER_M)[0])
    metres,degrees=shift(move,np.eye(4))
    out.update(after_to_before=move.tolist(),moved_m=round(metres,3),turned_deg=round(degrees,2),tilt_deg=round(float(np.degrees(np.arccos(np.clip(move[2,2],-1,1)))),2),
        match_share=round(float(near.mean()),3),residual_m=round(float(diag['rmse']),4),see_through_share=round(best[1][1],3),
        viewpoints_checked=len(_spread(np.array(checked),STATIONS)) if checked else 0,worst_shift_m=round(float(worst[0]),3),worst_shift_deg=round(float(worst[1]),2))
    if not checked:return refuse(evidence_reason(*best[1]) or 'no place of the later scan fits the earlier one')
    if diag['information_rank']<6:return refuse('the scans do not fix each other in every direction')
    if worst[0]>MAX_SHIFT_M or worst[1]>MAX_SHIFT_DEG:
        return refuse(f'the scans do not fit as rigid bodies: one place would still shift {worst[0]:.2f} m / {worst[1]:.1f} deg (limit {MAX_SHIFT_M:g} m / {MAX_SHIFT_DEG:g} deg). One of them is bent; record it again more slowly')
    out['accepted']=True;return out


def compare(before,after):
    """The report of two scans from load_scan, and the later looks laid on the earlier scan (None when refused)."""
    alignment=align(before,after);evidence=('SYNTHETIC scans: this says nothing about a real room.' if before['synthetic'] or after['synthetic'] else
        'Real scans. Positions and sizes were not checked against a tape. The false-alarm rate of this tool is in reports/change_report/README.md.')
    scan=lambda s:{k:s[k] for k in ('name','kind','viewpoints','frames','returns_used')}
    report={'frame':FRAME,'before':before['name'],'after':after['name'],'scans':{'before':scan(before),'after':scan(after)},'alignment':alignment,'evidence':evidence,
        'limits':_limits(before,after,alignment)}
    if not alignment['accepted']:return {'refused':alignment['reason'],**report},None
    move=np.array(alignment['after_to_before']);laid=[(transform_points(move,p),transform_points(move,s)) for p,s in after['looks']]
    return {**change_report(before['looks'],laid),**report},laid


def _limits(before,after,alignment):
    lines=['It was tried on things at least 0.3 m wide and 0.4 m high. Smaller ones may be missed, and so may anything more than about 5 m from every place the LiDAR stood. Anything that moved less than 0.15 m counts as the same.',
        'An upright LiDAR sees nothing below its own height, so low objects near it are missing from both scans.',
        'Somebody who stood or sat still for most of one scan is listed like furniture. Somebody who walked past is left out.',
        'Two separate changes of the same size can be reported as one move.',
        'Scans taken from opposite ends of the room often show small changes that did not happen. Scan both times from about the same places.',
        '"Gone" may mean moved to where the earlier scan could not see, for example straight back from the LiDAR into its own shadow.',
        'A room that looks the same turned around can be laid down the wrong way when much has changed at once. Check that the walls in the plan make sense.']
    one=[s['name'] for s in (before,after) if s['viewpoints']==1]
    if one:lines.insert(0,('Both scans were' if len(one)==2 else f'"{one[0]}" was')+' taken from one place. What furniture hid from there cannot be compared, and what neither scan saw is not in the unseen share.')
    if any(s['kind']=='twin' for s in (before,after)):
        lines.append(f'A bent scan (its path drifted while it was recorded) is refused from about {BENT_M*100:.0f} cm or {BENT_DEG:g} degrees between two of its places. A smaller bend passes, and can show walls and furniture as changes that did not happen.')
    if alignment.get('places_not_checked'):
        lines.insert(0,f"{alignment['places_not_checked']} of {alignment['places_not_checked']+alignment['places_checked']} places of the later scan lie mostly where the earlier scan never saw. Whether the scans fit there could not be checked, so be careful with changes near them.")
    for which,bend in alignment.get('bend',{}).items():
        if bend['parts']>1:lines.append(f"The {which} scan has {bend['parts']} parts that share too little view to be checked against each other. A bend between them can go unnoticed.")
    if (alignment['tilt_deg'] or 0)>2:lines.append(f"The two scans disagree by {alignment['tilt_deg']:.1f} degrees on which way is up, so heights far from the LiDAR lean by that much.")
    return lines


STYLE='''@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font:15px/1.45 system-ui,sans-serif;color:#1c2430;background:#fff;max-width:900px;margin:24px auto;padding:0 16px}
h1{font-size:25px;margin:0}h2{font-size:17px;margin:22px 0 6px}p{margin:6px 0}svg{width:100%;max-height:150mm;border:1px solid #cfd6de;background:#fff}table{border-collapse:collapse;width:100%}
th,td{border-bottom:1px solid #d9dee5;padding:5px 8px;text-align:left}td.n{text-align:right;font-variant-numeric:tabular-nums}.key{display:flex;gap:18px;flex-wrap:wrap;font-size:13px}
.box{border:2px solid #1c2430;padding:10px 14px;margin:14px 0}.appeared{stroke:#0b5fb0}.disappeared{stroke:#b3470b;stroke-dasharray:14 9}.moved{stroke:#6a2c91}
.was{stroke-dasharray:14 9}rect.appeared,rect.disappeared,rect.moved{fill:none;stroke-width:6}tr,svg{break-inside:avoid}@media print{body{margin:0;max-width:none;font-size:12px}}'''


def _cells(points,step=.1):
    keep=points[(points[:,2]>.05)&(points[:,2]<2.)];cells,count=np.unique(np.floor(keep[:,:2]/step).astype(int),axis=0,return_counts=True)
    return cells[count>=3]


def _plan(report,looks,stands):
    """Top view in centimetres, y up: walls and furniture of the earlier scan, and the numbered changes."""
    cells=_cells(np.concatenate([p for p,_ in looks]))*10;marks=[];labels=[];numbered=_numbered(report)
    if not len(cells):cells=np.zeros((1,2),int)
    spots=[g[k] for _,g in numbered for k in ('centre','from','to') if k in g]
    low=np.minimum(np.quantile(cells,.002,axis=0),np.min([100*np.array(c[:2])-60 for c in spots] or [cells[0]],axis=0))-30
    high=np.maximum(np.quantile(cells,.998,axis=0)+10,np.max([100*np.array(c[:2])+60 for c in spots] or [cells[0]],axis=0))+30
    inside=((cells>=low)&(cells<high-10)).all(1);place=lambda p:(100*p[0]-low[0],high[1]-100*p[1]);width,height=high-low;font=max(18,width/38)
    walls=''.join(f'M{x-low[0]:.0f} {high[1]-y-10:.0f}h10v10h-10z' for x,y in cells[inside])
    def outline(kind,centre,size,was=''):
        x,y=place(centre);w,h=(max(100*v,12) for v in size[:2]);return f'<rect class="{kind}{was}" x="{x-w/2:.0f}" y="{y-h/2:.0f}" width="{w:.0f}" height="{h:.0f}"/>'
    for n,(kind,g) in enumerate(numbered,1):
        at=g.get('centre',g.get('to'));x,y=place(at)
        if kind=='moved':
            a,b=place(g['from']);marks.append(outline(kind,g['from'],g['size'],' was')+f'<line class="moved" x1="{a:.0f}" y1="{b:.0f}" x2="{x:.0f}" y2="{y:.0f}" stroke-width="5" marker-end="url(#tip)"/>')
        marks.append(outline(kind,at,g['size']));r=font*.75;y-=50*max(g['size'][1],.12)+r
        while any(np.hypot(x-u,y-v)<2.1*r for u,v in labels):x+=r
        labels.append((x,y));marks.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.0f}" fill="#1c2430"/><text x="{x:.0f}" y="{y+font*.35:.0f}" font-size="{font:.0f}" fill="#fff" text-anchor="middle">{n}</text>')
    for p,sign in ((p,s) for s,places in zip('+x',stands) for p in places):
        x,y=place(p);marks.append(f'<text x="{x:.0f}" y="{y+font*.3:.0f}" font-size="{font:.0f}" fill="#1c2430" text-anchor="middle">{sign}</text>')
    marks.append(f'<path d="M20 {height-26:.0f}v10h100v-10" fill="none" stroke="#1c2430" stroke-width="4"/><text x="130" y="{height-14:.0f}" font-size="{font:.0f}" fill="#1c2430">1 m</text>')
    return (f'<svg viewBox="0 0 {width:.0f} {height:.0f}" role="img" aria-label="Plan of the room from above with {len(numbered)} numbered changes"><defs><marker id="tip" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="5" markerHeight="5" orient="auto"><path d="M0 0L10 5L0 10z" fill="#6a2c91"/></marker></defs><path d="{walls}" fill="#b9c2cc"/>{"".join(marks)}</svg>')


def _numbered(report):return [(kind,g) for kind in ('moved','appeared','disappeared') for g in report.get(kind,())]


def page(report,looks=None,stands=((),())):
    """The report as one HTML file with nothing to fetch."""
    text=lambda v:html.escape(str(v));a=report['alignment'];numbered=_numbered(report);metres=lambda p:', '.join(f'{v:.2f}' for v in p[:2])
    out=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Room change report</title><style>{STYLE}</style>',
        f'<h1>Room change report</h1><p>Earlier scan: <b>{text(report["before"])}</b><br>Later scan: <b>{text(report["after"])}</b></p>']
    if 'refused' in report:out.append(f'<div class="box"><b>No report.</b> The two scans could not be laid on each other well enough, so no change is listed. That does not mean nothing changed.<p>Reason: {text(report["refused"])}</p></div>')
    else:
        words={'moved':'moved','appeared':'appeared','disappeared':'gone'};count=', '.join(f'{len(report[k])} {w}' for k,w in words.items() if report[k])
        out.append(f'<div class="box"><b>{count[0].upper()+count[1:] if count else "No change was found"}.</b> The later scan could not see {report["unseen_share"]:.1%} of the surfaces in the earlier one; nothing is said about those. '
            f'{report["later_unseen_share"]:.1%} of the surfaces in the later scan stand where the earlier one could not see; whether they are new is not known.</div>')
        if looks:out.append('<h2>Plan from above</h2>'+_plan(report,looks,stands)+'<p class="key"><span>Grey: earlier scan, up to 2 m high</span><span>Solid blue: appeared</span><span>Dashed orange: gone</span>'
            '<span>Purple: moved, dashed is where it was</span><span>+ / x: LiDAR in the earlier / later scan</span></p>')
        if numbered:
            out.append('<h2>Changes</h2><table><tr><th>No.</th><th>What</th><th>Position x, y (m)</th><th>Size (m)</th><th>Height (m)</th><th>Moved (m)</th></tr>')
            for n,(kind,g) in enumerate(numbered,1):
                at=g.get('centre',g.get('to'));s=g['size'];where=metres(at) if kind!='moved' else f'{metres(g["from"])} to {metres(at)}'
                out.append(f'<tr><td>{n}</td><td>{words[kind].capitalize()}</td><td>{where}</td><td>{s[0]:.2f} x {s[1]:.2f}</td><td>{max(at[2]-s[2]/2,0):.2f} to {at[2]+s[2]/2:.2f}</td><td class="n">{g.get("distance","")}</td></tr>')
            out.append('</table><p>Sizes cover only the sides the LiDAR saw. Positions are in the floor frame of the earlier scan.</p>')
    out.append('<h2>How well the scans fit</h2>')
    if a.get('match_share') is not None:
        out.append(f'<p>{a["match_share"]:.0%} of the later scan lies within {INLIER_M*100:.0f} cm of a surface in the earlier one; remaining distance to those surfaces {a["residual_m"]*100:.1f} cm (RMS). '
            f'Checked from {a["viewpoints_checked"]} viewpoint{"" if a["viewpoints_checked"]==1 else "s"}; the worst would still shift {a["worst_shift_m"]*100:.1f} cm. This is how well the scans agree, not how accurate they are.</p>')
    else:out.append('<p>No alignment was found.</p>')
    out.append('<h2>What this page cannot tell you</h2><ul>'+''.join(f'<li>{text(line)}</li>' for line in report['limits'])+f'</ul><h2>Evidence</h2><p>{text(report["evidence"])}</p></html>')
    return ''.join(out)


def map_revision(path):
    """What the backend calls the revision of this map (command_center/runtime.py), so the studio can tell whether the report
    belongs to the map it shows. None for a recording."""
    for name in ('bundle_manifest.json','measured_map.npz') if (Path(path)/'measured_map.npz').is_file() else ():
        if (Path(path)/name).is_file():return file_revision(Path(path)/name)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('before',type=Path);p.add_argument('after',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--lidar-height',type=float,help='LiDAR above the floor in metres, when the earlier scan is a recording')
    for name in ('before','after'):p.add_argument(f'--{name}-part',type=float,nargs=2,default=(0.,1.),metavar=('FROM','TO'),help=f'use only this share of the {name} scan, 0 to 1')
    a=p.parse_args(argv);out=a.output.resolve()
    for scan in (a.before.resolve(),a.after.resolve()):
        if out==scan or scan in out.parents:p.error(f'--output must be outside the scan folder {scan.name}: scans are only read')
    if scan_around(out):p.error(f'--output must be outside the scan folder {scan_around(out).name}: scans are only read')
    if not (a.before/'measured_map.npz').is_file() and a.lidar_height is None:raise SystemExit('the earlier scan is a recording: give --lidar-height (tape, floor to LiDAR, metres)')
    try:before,after=load_scan(a.before,a.lidar_height,a.before_part),load_scan(a.after,a.lidar_height,a.after_part);report,laid=compare(before,after)
    except (ValueError,OSError) as error:raise SystemExit(f'change report: {error}')
    revision=map_revision(a.before)
    if revision:report['map_revision']=revision
    a.output.mkdir(parents=True,exist_ok=True);stands=()
    if laid:
        move=np.array(report['alignment']['after_to_before']);stands=[[T[:3,3] for _,T in s['stations'][:s['viewpoints']]] for s in (before,after)];stands[1]=[transform_points(move,q[None])[0] for q in stands[1]]
    (a.output/'change_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8',newline='\n')
    (a.output/'change_report.html').write_text(page(report,laid and before['looks'],stands),encoding='utf-8',newline='\n')
    if 'refused' in report:print('REFUSED, no change is listed:',report['refused']);return 2
    print(f"{len(report['moved'])} moved, {len(report['appeared'])} appeared, {len(report['disappeared'])} gone; {report['unseen_share']:.1%} of the earlier scan not seen again. {a.output/'change_report.html'}")
    return 0


if __name__=='__main__':sys.exit(main())
