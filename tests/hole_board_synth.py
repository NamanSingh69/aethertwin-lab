"""SYNTHETIC scenes for the four-hole calibration board (no hardware, no real data): shared by the tests and the study.

The L2 is modelled from its published scan rates (64,000 points/s, vertical mirror 216.3 Hz, head 5.55 Hz), upright:
slanted scan lines over elevations 0-90 degrees only, accumulated for the hold time. `line_step_deg` snaps the lines
to a coarser azimuth grid (repeating lines, about 2 cm apart at 2 m) as the sparse case. Range noise is Gaussian along
the ray, the foam board has a thickness (rays can strike a hole's inner wall), and part of the returns at a hole rim are
"mixed pixels" at a random range between board and background. Behind the board: a wall, shelves and boxes. The camera
is the Gemini 336L at 640x400 with the factory intrinsics, JPEG colour. The real L2's pattern, range bias, intensity
dependence and mixed-pixel behaviour have NOT been measured: nothing here is evidence about the sensors.
"""
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from test_calibrate_rig import K,DIST,W,H,camera_rays,photograph,rot,true_extrinsics,box
from tools import calibration_board as cb

FLOOR=-.09                      # the L2 sits 9 cm above the floor on the cart
RATE=64000;MIRROR_HZ=216.3;HEAD_HZ=5.55
HOLD_S=10.;THICKNESS=.01
SPARSE_STEP=.57                 # degrees: 2 cm between scan lines at 2 m


def l2_directions(rng,seconds=HOLD_S,line_step_deg=None,toward=None,window_deg=None):
    """Unit rays of `seconds` of scanning, optionally only those within `window_deg` of the `toward` direction."""
    n=int(RATE*seconds);t=np.arange(n)/RATE+rng.uniform(0,100.)
    cycle=t*MIRROR_HZ;line=np.floor(cycle);el=(cycle-line)*np.pi/2
    start=np.mod(line*(360.*HEAD_HZ/MIRROR_HZ),360.)
    if line_step_deg:start=np.round(start/line_step_deg)*line_step_deg
    az=np.radians(start+(cycle-line)*360.*HEAD_HZ/MIRROR_HZ)
    az=az+rng.normal(0,np.radians(.03),n);el=np.abs(el+rng.normal(0,np.radians(.03),n))
    if toward is not None:
        horizontal=np.arctan2(toward[1],toward[0]);near=np.abs(np.angle(np.exp(1j*(az-horizontal))))<=np.radians(window_deg);az,el=az[near],el[near]
    return np.c_[np.cos(el)*np.cos(az),np.cos(el)*np.sin(az),np.sin(el)]


def cast(dirs,boxes):
    """Nearest hit of rays from the LiDAR origin on scene boxes inside an 8.5 x 6 x 2.7 m room."""
    room=np.array([[-2.5,6.],[-3.,3.],[FLOOR,FLOOR+2.7]]);safe=np.where(np.abs(dirs)<1e-12,1e-12,dirs)
    t=np.min(np.where(safe>0,room[:,1]/safe,room[:,0]/safe),axis=1)
    for c,A,h in boxes:
        o=-c@A;d=dirs@A;d=np.where(np.abs(d)<1e-12,1e-12,d);t1=(-h-o)/d;t2=(h-o)/d
        near=np.max(np.minimum(t1,t2),axis=1);far=np.min(np.maximum(t1,t2),axis=1);hit=(far>=near)&(near>.05)
        t=np.where(hit&(near<t),near,t)
    return t


def as_built(rng,error=.002):
    """A board as cut and glued: every centre moved `error` metres in a random direction, radius off by up to `error`."""
    nominal=cb.BoardGeometry()
    def move(points):
        angle=rng.uniform(0,2*np.pi,4);return tuple((float(x+error*np.cos(a)),float(y+error*np.sin(a))) for (x,y),a in zip(points,angle))
    return cb.BoardGeometry(holes=move(nominal.holes),markers=move(nominal.markers),hole_radius=float(nominal.hole_radius+rng.uniform(-error,error)))


def in_view(R,t,geometry,margin=4):
    """Every hole centre and marker corner of board pose (R,t in the camera frame) falls inside the image."""
    points=np.vstack([geometry.hole_points()]+[geometry.marker_corners(i) for i in range(4)])@R.T+t
    if np.any(points[:,2]<.3):return False
    pixels=cv2.projectPoints(points,np.zeros(3),np.zeros(3),K,DIST)[0].reshape(-1,2)
    return bool(np.all((pixels>margin)&(pixels<np.array([W,H])-margin)))


def board_placement(distance,bearing,yaw,tilt,lift,T,geometry,roll=0.):
    """(R_lidar_board, centre_lidar): the board's lowest edge is `lift` metres above the LiDAR horizon.
    `roll` turns it in its own plane (180: used upside down)."""
    camera=T[:3,3];b=np.radians(bearing);phi=np.radians(bearing+yaw)
    z=np.array([np.cos(phi),np.sin(phi),0.]);x=np.array([np.sin(phi),-np.cos(phi),0.]);R=np.c_[x,np.cross(z,x),z]@rot('x',-tilt)@rot('z',roll)
    centre=np.r_[camera[:2]+distance*np.array([np.cos(b),np.sin(b)]),lift+geometry.height/2*np.cos(np.radians(tilt))]
    return R,centre


def random_poses(rng,count,T,geometry,distances=(1.4,3.)):
    """Board placements that keep all markers and holes in the image (the camera limits how near the board can be)."""
    poses=[];R_cl=T[:3,:3].T
    while len(poses)<count:
        pose=(rng.uniform(*distances),rng.uniform(-24,24),rng.uniform(-35,35),rng.uniform(-12,15),rng.uniform(.02,.12))
        R,c=board_placement(*pose,T,geometry)
        if in_view(R_cl@R,R_cl@(c-T[:3,3]),geometry):poses.append(pose)
    return poses


def clutter(R,centre,rng,depth=None):
    """A wall 0.4-1.5 m behind the board with shelves, a cabinet and boxes; a stool under the board holds it."""
    away=np.array([R[0,2],R[1,2],0.]);away/=np.linalg.norm(away);side=np.array([away[1],-away[0],0.]);A=np.c_[side,away,[0,0,1.]]
    depth=rng.uniform(.4,1.5) if depth is None else depth;wall=centre+depth*away
    boxes=[box(np.r_[wall[:2],FLOOR+1.2],A,[2.,.03,1.2])]
    for _ in range(6):
        offset=side*rng.uniform(-1.,1.)+away*(depth-rng.uniform(.06,min(.3,depth-.15)))
        boxes.append(box(np.r_[(centre+offset)[:2],rng.uniform(0,1.1)],A,[rng.uniform(.05,.3),rng.uniform(.02,.05),rng.uniform(.02,.2)]))
    bottom=centre[2]-.4
    if bottom-FLOOR>.02:boxes.append(box(np.r_[(centre+.05*away)[:2],(bottom+FLOOR)/2],A,[.15,.1,(bottom-FLOOR)/2]))
    return boxes


def lidar_cloud(R,centre,boxes,geometry,rng,*,noise=.01,line_step_deg=None,seconds=HOLD_S,mixed=.5,front=()):
    """(N,3) accumulated points of one hold around the board. `front`: extra boxes (occluders)."""
    distance=np.linalg.norm(centre)
    dirs=l2_directions(rng,seconds,line_step_deg,toward=centre,window_deg=np.degrees(np.arctan(1./max(.6,np.hypot(*centre[:2])))) )
    dirs=dirs[dirs@(centre/distance)>np.cos(np.arctan(.95/distance))]
    background=cast(dirs,boxes);n=R[:,2];denom=dirs@n;tf=(centre@n)/denom;local=(dirs*tf[:,None]-centre)@R
    holes=np.array(geometry.holes);gap=np.min(np.linalg.norm(local[:,None,:2]-holes[None],axis=2),axis=1)
    inside=(np.abs(local[:,0])<=geometry.width/2)&(np.abs(local[:,1])<=geometry.height/2)&(tf>0)
    on_front=inside&(gap>geometry.hole_radius)
    tb=tf+THICKNESS/denom;back=(dirs*tb[:,None]-centre)@R
    in_wall=inside&~on_front&(np.min(np.linalg.norm(back[:,None,:2]-holes[None],axis=2),axis=1)>geometry.hole_radius)
    t=background.copy();hit=on_front&(tf<background);t[hit]=tf[hit]
    wall=in_wall&(tf<background);t[wall]=(tf[wall]+tb[wall])/2
    rim=inside&(np.abs(gap-geometry.hole_radius)<.004)&(rng.random(len(dirs))<mixed)&(tf<background)
    t[rim]=rng.uniform(tf[rim],np.minimum(background[rim],tf[rim]+1.))
    if len(front):t=np.minimum(t,cast(dirs,list(front)))
    t=t+rng.normal(0,noise,len(t))
    return (dirs*t[:,None]).astype(np.float32)


def render(R,t,geometry,background,blur=.6):
    """Grey image of the board (pose R,t in the camera frame): white face, black markers, holes showing the background."""
    d,ss=camera_rays();n=R[:,2];s=(n@t)/(d@n);local=(d*s[:,None]-t)@R;x,y=local[:,0],local[:,1]
    g=np.full(len(d),np.nan);face=(np.abs(x)<=geometry.width/2)&(np.abs(y)<=geometry.height/2)&(s>0);g[face]=195.
    for hx,hy in geometry.holes:g[face&((x-hx)**2+(y-hy)**2<geometry.hole_radius**2)]=np.nan
    bits={i:cv2.aruco.generateImageMarker(cb.aruco_dictionary(),cb.MARKER_IDS[i],6) for i in range(4)}
    size=geometry.marker_size
    for i,(mx,my) in enumerate(geometry.markers):
        paper=face&(np.abs(x-mx)<=.085)&(np.abs(y-my)<=.085);g[paper]=215.
        u=np.floor((x-mx+size/2)/(size/6)).astype(int);v=np.floor((y-my+size/2)/(size/6)).astype(int)
        cell=face&(u>=0)&(u<6)&(v>=0)&(v<6);g[cell]=np.where(bits[i][v[cell],u[cell]]<128,25.,215.)
    g=g.reshape(H*ss,W*ss)
    g=np.where(np.isnan(g),cv2.resize(background,(W*ss,H*ss),interpolation=cv2.INTER_LINEAR),g)
    return cv2.GaussianBlur(cv2.resize(g.astype(np.float32),(W,H),interpolation=cv2.INTER_AREA),(0,0),blur)


DARK=.3  # scene brightness in a dim room (sensor noise stays, so contrast drops)


def background_image(rng):return cv2.GaussianBlur(rng.uniform(60,170,(H//8,W//8)).astype(np.float32),(0,0),1.5)


def scene(pose,T,geometry,rng,*,roll=0.,blur=.6,light=1.,**cloud_options):
    """One board placement: (rgb photo, cloud, true hole centres in the LiDAR frame, R, centre, boxes)."""
    R,centre=board_placement(*pose,T,geometry,roll);boxes=clutter(R,centre,rng);R_cl=T[:3,:3].T
    image=photograph(light*render(R_cl@R,R_cl@(centre-T[:3,3]),geometry,background_image(rng),blur),rng)
    cloud=lidar_cloud(R,centre,boxes,geometry,rng,**cloud_options)
    return image,cloud,geometry.hole_points()@R.T+centre,R,centre,boxes


def record_holes(path,T,geometry,poses,rng,*,frames_per_hold=20,true_geometry=None,**cloud_options):
    """Bring-up-shaped recording: each pose still (its 10 s of returns split over the frames), a blank frame between."""
    from core.contracts import MultiModalSensorFrame,IMUSample
    from ingestion.recorder_replayer import FrameRecorder
    diagnostics={'camera_calibration_validation':{'bringup_factory_intrinsics_only':True,'color':{'K':K.tolist(),'distortion':DIST.tolist()}},'synthetic':True}
    fid=0;R_cl=T[:3,:3].T;blank=np.full((H,W,3),128,np.uint8)
    with FrameRecorder(path,chunk_size=16,compression_level=1) as recorder:
        def write(rgb,xyz):
            nonlocal fid
            cloud=np.zeros((len(xyz),7),np.float32);cloud[:,:3]=xyz;cloud[:,3]=.5;cloud[:,4:6]=1;cloud[:,6]=np.linspace(0,1/12,len(xyz))
            imu=(IMUSample(fid/12,np.zeros(3),np.zeros(3)),IMUSample((fid+1)/12,np.zeros(3),np.zeros(3)))
            recorder.write(MultiModalSensorFrame(fid,fid/12,cloud,imu,rgb=rgb,sweep_duration=1/12,diagnostics=diagnostics));fid+=1
        for pose in poses:
            R,centre=board_placement(*pose,T,geometry);boxes=clutter(R,centre,rng)
            clean=render(R_cl@R,R_cl@(centre-T[:3,3]),geometry,background_image(rng))
            for part in np.array_split(lidar_cloud(R,centre,boxes,geometry,rng,**cloud_options),frames_per_hold):write(photograph(clean,rng),part)
            write(blank,np.ones((10,3),np.float32))


def hole_holds(T,geometry,poses,rng,*,known=None,**cloud_options):
    """Detected holds for `poses` without a recording file: one photo's marker pose and the hold's accumulated returns."""
    from tools import extract_hole_targets as eh
    holds=[]
    for pose in poses:
        image,cloud,*_=scene(pose,T,geometry,rng,**cloud_options);seen=eh.board_pose(image,K,DIST,known or cb.BoardGeometry(),offsets=True)
        if seen is not None and seen[2]<=1.5:holds.append({'poses':[seen]*120,'clouds':[cloud],'first_frame':121*len(holds)})
    return holds


def record_drifting(path,T,geometry,poses,rng,*,speed,seconds=8.,step=4):
    """Like record_holes, but the board creeps sideways at `speed` m/s all the time it is meant to be still; photo and
    returns are taken together every `step` frames (no camera-to-LiDAR time offset is modelled)."""
    from core.contracts import MultiModalSensorFrame,IMUSample
    from ingestion.recorder_replayer import FrameRecorder
    diagnostics={'camera_calibration_validation':{'bringup_factory_intrinsics_only':True,'color':{'K':K.tolist(),'distortion':DIST.tolist()}},'synthetic':True}
    fid=0;R_cl=T[:3,:3].T;blank=np.full((H,W,3),128,np.uint8)
    with FrameRecorder(path,chunk_size=16,compression_level=1) as recorder:
        def write(rgb,xyz):
            nonlocal fid
            cloud=np.zeros((len(xyz),7),np.float32);cloud[:,:3]=xyz;cloud[:,3]=.5;cloud[:,4:6]=1;cloud[:,6]=np.linspace(0,1/12,len(xyz))
            imu=(IMUSample(fid/12,np.zeros(3),np.zeros(3)),IMUSample((fid+1)/12,np.zeros(3),np.zeros(3)))
            recorder.write(MultiModalSensorFrame(fid,fid/12,cloud,imu,rgb=rgb,sweep_duration=1/12,diagnostics=diagnostics));fid+=1
        for pose in poses:
            R,start=board_placement(*pose,T,geometry);boxes=clutter(R,start,rng);background=background_image(rng)
            for k in range(int(12*seconds)//step):
                centre=start+R[:,0]*speed*(k*step/12-seconds/2)
                clean=render(R_cl@R,R_cl@(centre-T[:3,3]),geometry,background)
                for part in np.array_split(lidar_cloud(R,centre,boxes,geometry,rng,seconds=step/12),step):write(photograph(clean,rng),part)
            write(blank,np.ones((10,3),np.float32))
