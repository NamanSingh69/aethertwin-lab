"""Room size, floor area, ceiling height and free floor from a twin, each with an allowance or "not known".

Points are floor-frame metres (floor at z=0, z up). sensors are the places the twin was recorded from. rays are
(origin, hits) pairs: without them nothing says which floor a measuring ray crossed, so free floor is not known.
The room is taken to be a four-walled box of any heading. A wall is the outermost upright surface seen both low down
and close under the ceiling. Points past a wall, a ceiling that goes on behind one or a wall hardly seen: no size at
all. A corner with nothing measured near it at any height, or an unseen part that is very large or bounded by
full-height surfaces: length and width stand (between the walls found), floor area and free floor are not known. Unseen floor is "not seen", never "free": free floor is a lower bound with an upper one.
"""
import html
import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree
from .change_report import scan_bend

# Allowances (metres) behind every "+/-": a rough two-sigma, checked on synthetic rooms only.
MAX_LEAN=8.         # degrees a ceiling may lean before it is taken for something else than a level ceiling
RANGE_SIGMA=.015;FLOOR_SIGMA={'measured_floor':.01}
MIN_SEEN=.35        # share of a wall's length that must be seen before its distance counts
UNSEEN_PART=.8      # m2 in one piece inside the outline with no point and no ray over it: looked at closely
UNSEEN_ANY=.25      # share of the outline one unseen piece may reach before nothing explains it
STEP_FACE=.7        # metres of full-height surface beside an unseen piece: a step in the wall, not a shadow
CORNER=.7           # something (at any height) must be measured this close to every corner
CORNER_SEEN=.35     # nothing this close, and a surface as high as the room standing off both walls beside it: a cut-off corner
BENT_M=.1;BENT_DEG=1.5  # stretches of the recording may disagree by this much about the same walls; more is a bent map
STRETCHES=8         # parts of the recording, in time order, that are laid on each other to find a bend
DOUBLED=(.1,.7)     # metres inside a wall where a second surface up to the ceiling means the wall is there twice
DOUBLED_LENGTH=1.   # metres of it along the wall
PAST_WALLS=.6       # m2 in one piece of points past the walls: these are not the walls
CLEARANCE=.3        # a ray must cross a floor cell below this height for the cell to count as seen
CELL=.05
NAMES=('length_m','width_m','ceiling_height_m','floor_area_m2','free_floor_area_m2')


def drop_strays(points,voxel):
    """Points with at least three neighbours: single mixed pixels and reflections go."""
    return points[cKDTree(points).query_ball_point(points,max(.2,2.5*voxel),return_length=True)>=4]


def _thin(points,cell):
    _,first=np.unique(np.floor(points/cell).astype(np.int64),axis=0,return_index=True)
    return points[np.sort(first)]


def _plane(points,keep):
    """z = ax + by + c over points near the kept ones, trimmed until it settles; (coefficients, robust spread)."""
    A=np.c_[points[:,:2],np.ones(len(points))];spread=.03
    for _ in range(8):
        c=np.linalg.lstsq(A[keep],points[keep,2],rcond=None)[0];residual=points[:,2]-A@c
        spread=1.4826*float(np.median(np.abs(residual[keep])));keep=np.abs(residual)<=max(.03,2.5*spread)
    return c,spread


def _areal(xy,cell=.3):
    """Filled 2x2 blocks of cells: a surface has many, the outline that walls leave in a height slice has few."""
    keys=np.floor(xy/cell).astype(np.int64);keys-=keys.min(0);grid=np.zeros(keys.max(0)+2,bool);grid[keys[:,0],keys[:,1]]=True
    return int((grid[:-1,:-1]&grid[1:,:-1]&grid[:-1,1:]&grid[1:,1:]).sum())


def find_ceiling(points,sensor_z,seed=0):
    """(a, b, c, spread) of the highest level surface of at least about a square metre, or None."""
    high=points[points[:,2]>max(1.8,sensor_z+1.)]
    if len(high)<60:return None
    rng=np.random.default_rng(seed);sample=high[rng.permutation(len(high))[:5000]];found=[]
    for _ in range(300):
        a=sample[rng.integers(len(sample))];near=sample[np.linalg.norm(sample[:,:2]-a[:2],axis=1)<2.]
        if len(near)<3:continue
        b,c=near[rng.integers(len(near),size=2)];n=np.cross(b-a,c-a);size=np.linalg.norm(n)
        if size<.05 or abs(n[2])<size*np.cos(np.radians(MAX_LEAN)):continue
        inliers=np.abs((sample-a)@(n/size))<.04
        if inliers.sum()<40:continue
        found.append((float(np.median(sample[inliers,2])),_areal(sample[inliers,:2]),inliers))
    if not found:return None
    best=max(score for _,score,_ in found)
    if best<8:return None
    _,_,inliers=max((f for f in found if f[1]>=max(8,.3*best)),key=lambda f:(f[0],f[1]))
    c,spread=_plane(sample,inliers)
    if np.hypot(c[0],c[1])>np.tan(np.radians(MAX_LEAN)):return None
    return float(c[0]),float(c[1]),float(c[2]),spread


def _level(a,b,pivot):
    """4x4 that turns the ceiling's normal upright about a floor point."""
    n=np.array([-a,-b,1.]);n/=np.linalg.norm(n);axis=np.cross(n,[0,0,1]);s=np.linalg.norm(axis);T=np.eye(4)
    if s>1e-9:
        k=axis/s;K=np.array([[0,-k[2],k[1]],[k[2],0,-k[0]],[-k[1],k[0],0]])
        T[:3,:3]=np.eye(3)+s*K+(1-n[2])*K@K;T[:3,3]=pivot-T[:3,:3]@pivot
    return T


def wall_heading(xy):
    """Heading (radians, 0..90 deg) at which the points pile up most sharply along both axes."""
    if len(xy)>20000:xy=xy[np.linspace(0,len(xy)-1,20000).astype(int)]
    def score(angle):
        total=0.
        for a in (angle,angle+np.pi/2):
            s=xy@[np.cos(a),np.sin(a)];counts=np.bincount(((s-s.min())/.05).astype(int)).astype(float);total+=float((counts**2).sum())
        return total
    best=max(np.radians(np.arange(0,90,1.)),key=score)
    return float(max(best+np.radians(np.arange(-1,1.01,.1)),key=score))


def _length(t,cell=.2):return len(np.unique(np.floor(t/cell).astype(np.int64)))*cell


def _spots(sensors,apart=.3):
    """How many places the twin was recorded from."""
    spots=[]
    for p in sensors:
        if all(np.linalg.norm(p-q)>apart for q in spots):spots.append(p)
    return len(spots)


def find_wall(s,t,z,ceiling):
    """Position of the outermost upright surface along s that is long enough and, with a known ceiling, is seen both
    close under it and well below it (furniture stops short of the ceiling, a beam stops short of the floor)."""
    order=np.argsort(s);s,t,z=s[order],t[order],z[order];need=max(.8,.2*np.ptp(np.quantile(t,[.01,.99])))
    found=[]
    for centre in np.arange(s[-1],s[0]-.03,-.03):
        if found and centre<found[0][0]-.12:break
        i,j=np.searchsorted(s,(centre-.05,centre+.05))
        if j-i<12:continue
        tw,zw=t[i:j],z[i:j]
        if _length(tw)<need:continue
        if ceiling is not None and (_length(tw[zw>ceiling-.4],.1)<.6 or _length(tw[zw<ceiling-.6],.1)<.6):continue
        area=len(np.unique(np.floor(np.c_[tw,zw]/.2).astype(np.int64),axis=0))*.04
        if area>=.6:found.append((float(centre),area,float(np.median(s[i:j]))))
    return max(found,key=lambda f:f[1])[2] if found else None


def fit_wall(across,along,z,start,lo,hi):
    """across = slope*along + offset for the points within 8 cm of the start; (slope, offset, spread, inliers)."""
    inside=(along>lo-.05)&(along<hi+.05);slope,offset=0.,float(start);spread=.02;band=.08
    for _ in range(6):
        near=inside&(np.abs(across-slope*along-offset)<=band)
        if near.sum()<12:break
        # One value per 10 cm patch, so the densely hit part of a wall near the sensor does not decide the line.
        patch=np.floor(np.c_[along[near],z[near]]/.1).astype(np.int64)
        _,index,count=np.unique(patch,axis=0,return_inverse=True,return_counts=True)
        u=np.bincount(index.ravel(),along[near])/count;v=np.bincount(index.ravel(),across[near])/count
        slope,offset=np.polyfit(u,v,1) if np.ptp(u)>.5 else (0.,float(np.median(v)))
        slope=float(np.clip(slope,-.07,.07));spread=1.4826*float(np.median(np.abs(v-slope*u-offset)));band=max(.04,min(.08,2.5*spread))
    near=inside&(np.abs(across-slope*along-offset)<=band)
    return float(slope),float(offset),float(spread),near


def _stretches(rays):
    """The recording cut into at most STRETCHES parts in time order: (points, mean sensor position) each."""
    parts=[part for part in np.array_split(np.arange(len(rays)),min(STRETCHES,len(rays))) if len(part)];clouds=[]
    for part in parts:
        hits=np.concatenate([rays[k][1] for k in part]).astype(float);origins=np.concatenate([np.atleast_2d(rays[k][0]) for k in part]);clouds.append((hits,origins.astype(float).mean(0)))
    return clouds


def _doubled(wall,across,along,z,top,lo,hi):
    """Metres along a wall where a second surface as high as the room stands a little inside it."""
    inside=-wall['sign']*(across-wall['slope']*along-wall['offset']);near=(inside>DOUBLED[0])&(inside<DOUBLED[1])&(along>lo+DOUBLED[1])&(along<hi-DOUBLED[1])
    bins=np.floor(along[near]/.2).astype(int);height=z[near]
    if not len(bins):return 0.
    bins-=bins.min();count=lambda keep:np.bincount(bins[keep],minlength=bins.max()+1)
    return float(((count(height>top-.45)>=2)&(count(height<top-.8)>=2)).sum()*.2)


class Grid:
    def __init__(self,low,high,cell):
        self.low=np.asarray(low,float);self.cell=float(cell);self.shape=tuple(np.maximum(1,np.ceil((np.asarray(high)-self.low)/cell).astype(int)))
    def centres(self):
        x,y=[self.low[i]+(np.arange(self.shape[i])+.5)*self.cell for i in (0,1)]
        return np.stack(np.meshgrid(x,y,indexing='ij'),-1)
    def index(self,q):
        """Flat cell index of each 2-D point, -1 outside."""
        k=np.floor((q-self.low)/self.cell).astype(np.int64);ok=((k>=0)&(k<self.shape)).all(-1)
        return np.where(ok,k[...,0]*self.shape[1]+k[...,1],-1)
    def count(self,q):
        i=self.index(q);return np.bincount(i[i>=0],minlength=self.shape[0]*self.shape[1]).reshape(self.shape)

    def crossings(self,rays,turn,margin,below=None):
        """Rays passing over each cell (once per ray), stopping margin short of the return; below: only the part
        of a ray lower than that height."""
        total=self.shape[0]*self.shape[1];out=np.zeros(total,np.int64)
        for origin,hits in rays:
            origin=np.broadcast_to(origin,hits.shape)
            for start in range(0,len(hits),2000):
                o=origin[start:start+2000].astype(float);p=hits[start:start+2000].astype(float);d=p-o
                first=np.zeros(len(d));last=1-margin/np.maximum(np.linalg.norm(d,axis=1),1e-6)
                if below is not None:
                    with np.errstate(divide='ignore',invalid='ignore'):at=(below-o[:,2])/d[:,2]
                    last=np.where(d[:,2]>0,np.minimum(last,at),last);first=np.where(d[:,2]<0,np.maximum(first,at),first)
                    last=np.where((d[:,2]==0)&(o[:,2]>below),-1,last)
                keep=(last>first)&(p[:,2]>-.15)  # a return from under the floor is a reflection
                if not keep.any():continue
                o,d,first,last=o[keep],d[keep],first[keep],last[keep]
                steps=int(np.ceil((np.linalg.norm(d[:,:2],axis=1)*(last-first)).max()/(.7*self.cell)))+2
                t=first[:,None]+(last-first)[:,None]*np.linspace(0,1,steps)
                q=(o[:,None,:2]+t[...,None]*d[:,None,:2])@turn
                i=self.index(q);keys=(np.arange(len(d))[:,None]*total+i)[i>=0]
                out+=np.bincount(np.unique(keys)%total,minlength=total)
        return out.reshape(self.shape)


def _largest(mask,cell):
    """Area of the largest connected piece of a mask, and that piece."""
    labels,n=ndimage.label(mask,structure=np.ones((3,3)))
    if not n:return 0.,mask&False
    sizes=np.bincount(labels.ravel())[1:];best=int(np.argmax(sizes))
    return float(sizes[best]*cell**2),labels==best+1


def _inside(q,walls,margin=0.):
    """Cells or points inside the four fitted lines, margin metres in from each."""
    out=np.ones(q.shape[:-1],bool)
    for w in walls:
        a=w['axis'];out&=w['sign']*(q[...,a]-w['slope']*q[...,1-a]-w['offset'])<=-margin
    return out


def _not_known(reason):return {'value':None,'uncertainty':None,'reason':reason}


def _known(value,uncertainty,**extra):return {'value':round(float(value),3),'uncertainty':round(float(uncertainty),3),**extra}


def survey_room(points,sensors,rays=None,*,floor=None,voxel=.08,max_rays=600000):
    """(report, plan). report is JSON-ready; plan holds the arrays the page is drawn from. See the module text."""
    points=np.asarray(points,float).reshape(-1,3);points=points[np.isfinite(points).all(1)]
    sensors=np.asarray(sensors,float).reshape(-1,3);floor=dict(floor or {});method=floor.get('method','unknown')
    results={name:_not_known('too few measured points') for name in NAMES}
    report={'schema':1,'results':results,'walls':[],'outline':{'status':'not_confirmed','reason':'too few measured points'},
        'floor':{'method':method,'declared_lidar_height_m':floor.get('declared_lidar_height_m')},'viewpoints':_spots(sensors),
        'measured_points':len(points),'level_correction_deg':None,'bend':None,'notes':[]}
    plan={'points':np.empty((0,2)),'sensors':np.empty((0,2)),'walls':[],'free':None}
    if len(points)>=4:points=drop_strays(points,voxel)
    plan.update(points=points[:,:2],sensors=sensors[:,:2])
    if len(points)<500 or not len(sensors):return report,plan
    rays=rays or None
    if rays is not None:
        total=sum(len(h) for _,h in rays);step=max(1,int(np.ceil(total/max_rays)))
        rays=[(np.asarray(o,np.float32) if np.ndim(o)==1 else np.asarray(o,np.float32)[::step],np.asarray(h,np.float32)[::step]) for o,h in rays]
    ceiling=find_ceiling(points,float(np.median(sensors[:,2])));height=None
    if ceiling is None:results['ceiling_height_m']=_not_known('no level surface overhead was measured')
    else:
        a,b,c,spread=ceiling;pivot=np.r_[sensors[0,:2],0];T=_level(a,b,pivot)
        move=lambda p:p@T[:3,:3].T+T[:3,3]
        height=float(move(np.array([[pivot[0],pivot[1],a*pivot[0]+b*pivot[1]+c]]))[0,2])
        points,sensors=move(points),move(sensors)
        if rays is not None:rays=[(move(o).astype(np.float32),move(h).astype(np.float32)) for o,h in rays]
        report['level_correction_deg']=round(float(np.degrees(np.arctan(np.hypot(a,b)))),2)
        allowance=2*np.sqrt(FLOOR_SIGMA.get(method,.012)**2+(.5*spread)**2+RANGE_SIGMA**2)
        results['ceiling_height_m']=_known(height,allowance)
    # The plan shows what stands: overhead points would hide the walls and furniture under an even speckle.
    plan.update(points=points[points[:,2]<(height-.2 if height else np.inf),:2],sensors=sensors[:,:2])
    band=points[(points[:,2]>.3)&(points[:,2]<(height-.12 if height else np.inf))]
    if len(band)<200:
        for name in NAMES:
            if name!='ceiling_height_m':results[name]=_not_known('too few points on upright surfaces')
        report['outline']['reason']='too few points on upright surfaces';return report,plan
    heading=wall_heading(_thin(band,.05)[:,:2]);turn=np.array([[np.cos(heading),-np.sin(heading)],[np.sin(heading),np.cos(heading)]])
    q=band[:,:2]@turn;z=band[:,2];sides=((0,1),(1,1),(0,-1),(1,-1))
    starts=[find_wall(sign*q[:,axis],q[:,1-axis],z,height) for axis,sign in sides]
    missing=sum(s is None for s in starts)
    if not missing and min(starts[0]+starts[2],starts[1]+starts[3])<1.:missing=2  # both sides of an axis on one surface
    if missing:
        reason=f'{missing} of 4 walls were not found (seen from low down to close under the ceiling)'
        for name in NAMES:
            if name!='ceiling_height_m':results[name]=_not_known(reason)
        report['outline']['reason']=reason;plan.update(turn=turn);return report,plan
    position={side:side[1]*start for side,start in zip(sides,starts)}
    walls=[]
    for axis,sign in sides:
        lo,hi=position[(1-axis,-1)],position[(1-axis,1)]
        slope,offset,spread,near=fit_wall(q[:,axis],q[:,1-axis],z,position[(axis,sign)],lo,hi)
        walls.append({'axis':axis,'sign':sign,'slope':slope,'offset':offset,'spread':spread,'along':q[near,1-axis],'z':z[near]})
    def corner(u,v):  # u: a wall across axis 0 (x = slope*y + offset), v: across axis 1
        x=(u['slope']*v['offset']+u['offset'])/(1-u['slope']*v['slope']);return np.array([x,v['slope']*x+v['offset']])
    xp,yp,xm,ym=walls;corners=np.array([corner(xp,yp),corner(xm,yp),corner(xm,ym),corner(xp,ym)])
    ends={(0,1):(corners[3],corners[0]),(1,1):(corners[1],corners[0]),(0,-1):(corners[2],corners[1]),(1,-1):(corners[2],corners[3])}
    top=height-.1 if height else float(np.quantile(z,.995))
    for name,w in zip('ABCD',walls):
        a,b=ends[(w['axis'],w['sign'])];t0,t1=sorted((a[1-w['axis']],b[1-w['axis']]));columns=max(1,int(round((t1-t0)/.2)));rows=max(1,int(round((top-.1)/.2)))
        i=np.floor((w['along']-t0)/(t1-t0)*columns).astype(int);j=np.floor((w['z']-.1)/(top-.1)*rows).astype(int);ok=(i>=0)&(i<columns)&(j>=0)&(j<rows)
        seen=np.zeros((columns,rows),bool);seen[i[ok],j[ok]]=True;w['columns']=seen.any(1)
        report['walls'].append({'name':name,'length_m':round(float(np.linalg.norm(a-b)),3),'seen_length_fraction':round(float(seen.any(1).mean()),3),
            'seen_surface_fraction':round(float(seen.mean()),3),'spread_m':round(w['spread'],3)})
        w.update(name=name,ends=(a,b))
    plan.update(walls=walls,turn=turn,corners=corners)
    # Is this really a four-walled room? Nothing past the walls, and no unexplained hole inside them.
    low,high=corners.min(0),corners.max(0);every=points[:,:2]@turn
    wide=Grid(every.min(0)-.1,every.max(0)+.1,.2);past=(wide.count(every)>=2)&~_inside(wide.centres(),walls,-.3)
    past_area=_largest(past,wide.cell)[0]
    grid=Grid(low,high,.1);seen=grid.count(every)>0
    if rays is not None:seen|=grid.crossings(rays,turn,.1)>=3
    inner=_inside(grid.centres(),walls,.15)
    hole_area,hole=_largest(inner&~ndimage.binary_dilation(seen),grid.cell)
    # A shadow ends behind furniture that stops short of the ceiling; a step in the wall shows a face that reaches it.
    step_face=0.
    if height and hole_area>=UNSEEN_PART:
        tall=(grid.count(every[points[:,2]>height-.15])>0)&(grid.count(every[(points[:,2]>.05)&(points[:,2]<height-.6)])>0)
        step_face=float((tall&_inside(grid.centres(),walls,.25)&ndimage.binary_dilation(hole,iterations=3)).sum()*grid.cell)
    bare=int(sum((np.linalg.norm(every-c,axis=1)<CORNER).sum()<5 for c in corners))  # a cut-off corner has nothing at all
    # Laid down off, one part of the recording leaves a second copy of the walls, and the outermost copy is no wall.
    bend=scan_bend(_stretches(rays),BENT_M,BENT_DEG) if rays is not None and report['viewpoints']>1 and len(rays)>1 else None;report['bend']=bend
    checked=report['viewpoints']==1 or bend is not None and bend['parts']==1
    doubled=[] if checked else [w['name'] for w in walls if _doubled(w,q[:,w['axis']],q[:,1-w['axis']],z,height or top,low[1-w['axis']],high[1-w['axis']])>=DOUBLED_LENGTH]
    if not checked:report['notes'].append('Whether this map is bent could not be checked fully: '+('the twin does not keep what each place saw.' if bend is None else f"{bend['parts']} parts of the recording share too little view."))
    high_up=every[np.abs(points[:,2]-(height or top)+.25)<.15];off=np.min([-w['sign']*(high_up[:,w['axis']]-w['slope']*high_up[:,1-w['axis']]-w['offset']) for w in walls],axis=0)
    cut=int(sum((np.linalg.norm(every-c,axis=1)<CORNER_SEEN).sum()<5 and ((np.linalg.norm(high_up-c,axis=1)<.9)&(off>.12)).sum()>=5 for c in corners))
    sensors_in=bool(_inside(sensors[:,:2]@turn,walls).all())
    # A wall ends the ceiling too: a ceiling seen going on past it means a screen or partition that stops short.
    over=_thin(points[np.abs(points[:,2]-height)<.06],.05)[:,:2]@turn if height else np.empty((0,2));open_above=[]
    for w in walls:
        a=w['axis'];past_by=w['sign']*(over[:,a]-w['slope']*over[:,1-a]-w['offset']);t=over[(past_by>.06)&(past_by<1.),1-a]
        if len(t) and (np.unique(np.floor(t/.1),return_counts=True)[1]>=2).sum()>=6:open_above.append(w['name'])
    # reason: these are not the walls, or too little of one was seen: no size at all. gap: the walls hold, but what
    # lies between them is not confirmed: length and width stand, floor area and free floor do not.
    reason=gap=None
    if bend and bend['bent']:reason=f"the map is bent: parts of the recording disagree by up to {bend['worst_m']:.2f} m / {bend['worst_deg']:.1f} deg about where the same walls are. Record the room again more slowly"
    elif doubled:reason=f"a second surface as high as the room stands just inside wall {', '.join(doubled)}: the map may be bent, with this wall in it twice"
    elif open_above:reason=f"the ceiling goes on past wall {', '.join(open_above)}: a screen or partition that stops short of it, not a wall"
    elif not sensors_in:reason='a recording position lies outside the fitted walls'
    elif past_area>=PAST_WALLS:reason=f'measured points lie past the fitted walls ({past_area:.1f} m2 in one piece): not a four-walled room, or a wall is hidden'
    short=[w for w in report['walls'] if w['seen_length_fraction']<MIN_SEEN]
    if reason is None and short:reason='too little of wall '+', '.join(f"{w['name']} ({w['seen_length_fraction']:.0%})" for w in short)+' was seen'
    if bare:gap=f'nothing was measured near {bare} of the corners: the room may not be rectangular (L-shaped?) or they are hidden'
    elif cut:gap=f'{cut} of the corners look cut off or filled up to the ceiling: the room is not a plain rectangle'
    elif step_face>=STEP_FACE:gap=f'{hole_area:.1f} m2 inside the outline lies behind a full-height surface: the room is not rectangular (L-shaped?) or a tall object hides that part'
    elif hole_area>=max(UNSEEN_PART,UNSEEN_ANY*grid.shape[0]*grid.shape[1]*grid.cell**2):gap=f'{hole_area:.1f} m2 inside the outline was never seen'
    report['outline']={'status':'not_confirmed' if reason or gap else 'rectangular','reason':reason or gap or '',
        'unseen_piece_m2':round(hole_area,2),'past_walls_m2':round(past_area,2)}
    if reason:
        for name in NAMES:
            if name!='ceiling_height_m':results[name]=_not_known(reason)
        for wall in report['walls']:wall['length_m']=None
        plan['confirmed']=False;return report,plan
    spans=[]
    for axis,(plus,minus) in ((0,(xp,xm)),(1,(yp,ym))):
        middle=(low+high)[1-axis]/2;at=lambda w:w['slope']*middle+w['offset']
        span=(at(plus)-at(minus))/np.sqrt(1+((plus['slope']+minus['slope'])/2)**2)
        parts=[(.5*w['spread'])**2+RANGE_SIGMA**2+(.02*(1-w['columns'].mean()))**2 for w in (plus,minus)]
        spans.append((float(span),float(2*np.sqrt(sum(parts)))))
    (long,long_u),(short_side,short_u)=sorted(spans,reverse=True)
    results['length_m']=_known(long,long_u);results['width_m']=_known(short_side,short_u)
    if gap:
        for name in ('length_m','width_m'):results[name]['note']='between the outermost walls found; the outline is not confirmed'
        results['floor_area_m2']=_not_known(gap);results['free_floor_area_m2']=_not_known(gap);return report,plan
    x,y=corners.T;area=.5*abs(float(x@np.roll(y,1)-y@np.roll(x,1)))
    results['floor_area_m2']=_known(area,np.hypot(long*short_u,short_side*long_u))
    if rays is None:results['free_floor_area_m2']=_not_known('the twin does not keep where each return was measured from');return report,plan
    fine=Grid(low,high,CELL);centres=fine.centres();inside=_inside(centres,walls)
    hits=np.concatenate([h for _,h in rays]).astype(float);stands=np.zeros(fine.shape,int)
    for cloud,least in ((hits,3),(points,1)):
        keep=(cloud[:,2]>.03)&(cloud[:,2]<2.);flat=cloud[keep,:2]@turn;flat=flat[_inside(flat,walls,.08)]
        stands+=(fine.count(flat)>=least)
    occupied=inside&(stands>0);free=inside&~occupied&(fine.crossings(rays,turn,.06,below=CLEARANCE)>=2);unseen=inside&~occupied&~free
    scale=area/max(1,inside.sum());free_area,occupied_area,unseen_area=(float(m.sum()*scale) for m in (free,occupied,unseen))
    plan.update(free=free,occupied=occupied,not_seen=unseen,inside=inside,cell_centres=centres@turn.T,grid=fine)
    if unseen_area>.6*area:
        results['free_floor_area_m2']=_not_known(f'{unseen_area/area:.0%} of the floor was not seen')
    else:
        edge=int((free&~ndimage.binary_erosion(free)).sum())
        results['free_floor_area_m2']=_known(free_area,.5*edge*scale)
    results['free_floor_area_m2'].update(at_most_m2=round(free_area+unseen_area,3),not_seen_m2=round(unseen_area,3),occupied_m2=round(occupied_area,3))
    return report,plan


LABELS={'length_m':('Length','m'),'width_m':('Width','m'),'ceiling_height_m':('Ceiling height','m'),
    'floor_area_m2':('Floor area','m&sup2;'),'free_floor_area_m2':('Free floor','m&sup2;')}


def _runs(mask,grid,fill,place):
    """One rect per run of set cells along x."""
    out=[]
    for j in range(grid.shape[1]):
        column=np.r_[False,mask[:,j],False];edges=np.flatnonzero(column[1:]!=column[:-1])
        for a,b in zip(edges[::2],edges[1::2]):
            x,y=place(grid.low+[a*grid.cell,(j+1)*grid.cell])
            out.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{(b-a)*grid.cell:.3f}" height="{grid.cell+.004:.3f}" fill="{fill}"/>')
    return ''.join(out)


def _drawing(plan):
    turn=plan.get('turn',np.eye(2));q=plan['points']@turn;stations=plan['sensors']@turn
    if plan['walls']:low,high=plan['corners'].min(0),plan['corners'].max(0)
    elif len(q):low,high=np.quantile(q,.005,axis=0),np.quantile(q,.995,axis=0)
    else:low,high=np.zeros(2),np.ones(2)
    swap=(high-low)[1]>(high-low)[0]  # the longer side runs across the page
    if swap:
        spin=np.array([[0.,1.],[-1.,0.]]);order=lambda p:np.asarray(p)@spin
    else:order=lambda p:np.asarray(p)
    box=order(np.array([low,high]));low2,high2=box.min(0)-.5,box.max(0)+.5;width,height=high2-low2;height+=.45
    place=lambda p:(float(p[0]-low2[0]),float(high2[1]-p[1]))
    parts=[]
    if plan['free'] is not None:
        grid=plan['grid']
        for key,fill in (('free','#bfe3b4'),('not_seen','#dcdcdc'),('occupied','#6b6b6b')):
            mask=plan[key]
            if swap:  # cell (i,j) of the turned grid
                mask=mask[:,::-1].T;corner=order(np.array([[grid.low[0],grid.low[1]+grid.shape[1]*grid.cell]]))[0]
                turned=Grid(corner,corner+np.array(mask.shape)*grid.cell,grid.cell);turned.shape=mask.shape
                parts.append(_runs(mask,turned,fill,place))
            else:parts.append(_runs(mask,grid,fill,place))
    dots=_thin(np.c_[q,np.zeros(len(q))],max(.06,float(max(width,height))/150))[:,:2] if len(q) else q
    dots=order(dots) if len(dots) else dots
    parts.append('<path fill="none" stroke="#33628c" stroke-width="0.025" stroke-linecap="round" d="'+''.join(
        'M%.2f %.2fh0'%place(p) for p in dots if (p>low2).all() and (p<high2).all())+'"/>')
    middle=order(plan['corners']).mean(0) if plan['walls'] else None
    for w in plan['walls']:
        a,b=w['ends'];axis=w['axis']
        if a[1-axis]>b[1-axis]:a,b=b,a
        columns=w['columns'];n=len(columns)
        for i,seen in enumerate(columns):
            (x1,y1),(x2,y2)=(place(order(a+(b-a)*k/n)) for k in (i,i+1))
            ink='#111' if plan.get('confirmed',True) else '#999'
            style=f'stroke="{ink}" stroke-width="0.06"' if seen else 'stroke="#c0392b" stroke-width="0.03" stroke-dasharray="0.06 0.05"'
            parts.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" {style}/>')
        centre=order((a+b)/2);centre=centre+(centre-middle)/max(1e-6,np.linalg.norm(centre-middle))*.25;x,y=place(centre)
        parts.append(f'<text x="{x:.3f}" y="{y+.07:.3f}" font-size="0.22" text-anchor="middle" font-weight="bold">{w["name"]}</text>')
    for p in (order(stations) if len(stations) else stations):
        x,y=place(p);parts.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="0.07" fill="#e67e22" stroke="#111" stroke-width="0.015"/>')
    base=height-.15
    parts.append(f'<path d="M0.3 {base:.3f}h1M0.3 {base-.08:.3f}v0.16M1.3 {base-.08:.3f}v0.16" stroke="#000" stroke-width="0.03" fill="none"/>'
        f'<text x="0.8" y="{base-.1:.3f}" font-size="0.2" text-anchor="middle">1 m</text>')
    scale=min(180/width,140/height)
    return (f'<svg width="{width*scale:.0f}mm" height="{height*scale:.0f}mm" viewBox="0 0 {width:.3f} {height:.3f}" '
        f'role="img" aria-label="top-down plan of the room">{"".join(parts)}</svg>')


def _cell(entry,unit):
    if entry['value'] is None:return f'<b>not known</b><br><small>{html.escape(entry["reason"])}</small>'
    text=f'<b>{entry["value"]:.2f} {unit}</b> &plusmn; {entry["uncertainty"]:.2f}'
    if 'note' in entry:text+=f'<br><small>{html.escape(entry["note"])}</small>'
    if 'not_seen_m2' in entry:  # what was seen free is only the least there is
        text=(f'at least <b>{entry["value"]:.2f} {unit}</b> &plusmn; {entry["uncertainty"]:.2f}, at most {entry["at_most_m2"]:.2f} {unit}'
            f'<br><small>occupied {entry["occupied_m2"]:.2f} {unit}, not seen {entry["not_seen_m2"]:.2f} {unit} (not counted as free)</small>')
    return text


def render_page(report,plan,title='Room survey',source=''):
    """One A4 page of HTML with the drawing inside it; it loads nothing from anywhere."""
    method=report['floor']['method'];declared=report['floor'].get('declared_lidar_height_m')
    if method=='measured_floor':floor='Floor: fitted to measured floor points.'
    elif method=='declared_lidar_height' and declared:floor=f'Floor: not seen. Placed from the declared LiDAR height of {declared*100:.1f} cm; a wrong height moves the ceiling height by the same amount.'
    else:floor='Floor: the twin does not say how its floor was set.'
    unsure=[] if plan.get('confirmed',True) else ['The grey lines are candidate walls that did not pass the checks; no size is read from them.']
    notes=[floor,*unsure,f'Recording positions: {report["viewpoints"]} (orange). Hidden places are not seen from them.',
        f'Free floor means: a measuring ray crossed the spot lower than {CLEARANCE*100:.0f} cm and nothing was measured standing there. Things lower than that ray can be missed. Floor that was not seen is never counted as free.',
        'The room is read as four walls under a level ceiling. Glass, mirrors and open doors can mislead. A step or alcove with sides under about 0.7 m, or a corner cut off by less than about 0.5 m, can go unnoticed and is then counted as floor.',
        f'A bent map (the path drifted while the room was scanned) gives wrong sizes. It is refused from about {BENT_M*100:.0f} cm or {BENT_DEG:g} degrees between parts of the recording; a smaller bend passes.',
        '&plusmn; is an allowance checked on made-up (synthetic) rooms, not an accuracy measured in this room. Check with a tape before relying on a figure.',
        *map(html.escape,report['notes'])]
    rows=''.join(f'<tr><th>{LABELS[k][0]}</th><td>{_cell(report["results"][k],LABELS[k][1])}</td></tr>' for k in NAMES)
    walls=''.join(f'<tr><th>{w["name"]}</th><td>{"not given" if w["length_m"] is None else format(w["length_m"],".2f")+" m"}</td><td>{w["seen_length_fraction"]:.0%}</td><td>{w["seen_surface_fraction"]:.0%}</td></tr>' for w in report['walls'])
    walls=f'<table><tr><th>Wall</th><th>between corners</th><th>length seen</th><th>surface seen</th></tr>{walls}</table>' if walls else '<p>Walls: not known.</p>'
    key=('<p class="key"><i style="background:#bfe3b4"></i>free <i style="background:#6b6b6b"></i>occupied <i style="background:#dcdcdc"></i>not seen '
        '<i style="background:#33628c"></i>measured below the ceiling <i style="background:#111"></i>wall seen <i style="background:#c0392b"></i>wall not seen (dashed)</p>')
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
        f'<title>{html.escape(title)}</title><style>@page{{size:A4;margin:10mm}}body{{font:10pt/1.3 sans-serif;margin:0 auto;max-width:190mm;color:#111}}'
        'h1{font-size:15pt;margin:0 0 2mm}table{border-collapse:collapse;width:100%;margin:2mm 0}th,td{border:1px solid #999;padding:0.8mm 2mm;text-align:left;vertical-align:top}'
        'small{font-size:8pt;color:#444}svg{display:block;margin:2mm auto}ul{font-size:8pt;padding-left:4mm;margin:1mm 0}.key{font-size:8pt;margin:0}'
        '.key i{display:inline-block;width:3mm;height:3mm;margin:0 1mm 0 3mm;-webkit-print-color-adjust:exact;print-color-adjust:exact}</style>'
        f'<body><h1>{html.escape(title)}</h1>{f"<small>{html.escape(source)}</small>" if source else ""}<table>{rows}</table>'
        f'{_drawing(plan)}{key}{walls}<ul>{"".join(f"<li>{n}</li>" for n in notes)}</ul></body></html>')
