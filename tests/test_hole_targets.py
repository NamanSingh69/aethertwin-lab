"""SYNTHETIC checks of the four-hole board extraction: marker pose in the image, hole centres in the LiDAR cloud."""
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from hole_board_synth import (K,DIST,SPARSE_STEP,scene,render,background_image,board_placement,clutter,lidar_cloud,
                              random_poses,true_extrinsics,as_built,box,photograph,ragged)
from test_calibrate_rig import TAPE_GUESS
from tools import calibration_board as cb,extract_hole_targets as eh
from tools.extract_calibration_targets import initial_guess

GEOMETRY=cb.BoardGeometry()


def arguments(*extra):return eh.parser().parse_args(['rec','--output','x.npz','--initial-guess',TAPE_GUESS,*extra])


def predicted(rvec,tvec,geometry=GEOMETRY):
    guess=initial_guess(TAPE_GUESS);camera=geometry.hole_points()@cv2.Rodrigues(rvec)[0].T+tvec
    return camera@guess[:3,:3].T+guess[:3,3]


@pytest.mark.parametrize('distance',[1.4,2.2,3.0])
def test_markers_give_the_hole_centres_in_the_image(distance):
    rng=np.random.default_rng(1);T=true_extrinsics();R,c=board_placement(distance,8,20,5,.03,T,GEOMETRY);R_cl=T[:3,:3].T
    Rc,tc=R_cl@R,R_cl@(c-T[:3,3]);image=photograph(render(Rc,tc,GEOMETRY,background_image(rng)),rng)
    rvec,tvec,rms=eh.board_pose(image,K,DIST,GEOMETRY)
    found=cv2.projectPoints(GEOMETRY.hole_points(),rvec,tvec,K,DIST)[0].reshape(4,2)
    truth=cv2.projectPoints(GEOMETRY.hole_points()@Rc.T+tc,np.zeros(3),np.zeros(3),K,DIST)[0].reshape(4,2)
    assert rms<1. and np.max(np.linalg.norm(found-truth,axis=1))<1.,np.linalg.norm(found-truth,axis=1)


def test_an_image_without_the_board_has_no_pose():
    assert eh.board_pose(np.full((400,640,3),128,np.uint8),K,DIST,GEOMETRY) is None


def extract(seed,pose=None,geometry=GEOMETRY,options={},front=None,boxes_of=None):
    """Hole centres from one synthetic hold, searched from the tape guess around the true-geometry camera pose."""
    rng=np.random.default_rng(seed);T=true_extrinsics();pose=pose or random_poses(rng,1,T,geometry)[0]
    R,c=board_placement(*pose,T,geometry);boxes=clutter(R,c,rng)
    if boxes_of:boxes=boxes_of(R,c,boxes)
    cloud=lidar_cloud(R,c,boxes,geometry,rng,front=front(R,c) if front else (),**options)
    R_cl=T[:3,:3].T;rvec=cv2.Rodrigues(R_cl@R)[0].ravel();tvec=R_cl@(c-T[:3,3])
    centres,quality=eh.lidar_holes(cloud.astype(float),predicted(rvec,tvec),GEOMETRY,arguments(),rng)
    return centres,quality,geometry.hole_points()@R.T+c


@pytest.mark.parametrize('seed,noise,step',[(1,.01,None),(2,.02,None),(3,.01,SPARSE_STEP),(4,.02,SPARSE_STEP),(5,.02,None),(6,.01,None)])
def test_hole_centres_from_noisy_clouds_with_a_cluttered_wall_behind(seed,noise,step):
    centres,quality,truth=extract(seed,options={'noise':noise,'line_step_deg':step})
    assert centres is not None,quality
    error=np.linalg.norm(centres-truth,axis=1);assert np.max(error)<.012,(error,quality)


def along(R,c,hole,offset,forward):
    """A point `forward` metres nearer the rig than hole `hole`, on its line of sight, moved `offset` metres on the board."""
    p=c+R@(GEOMETRY.hole_points()[hole]+[offset,0,0]);return p*(1-forward/np.linalg.norm(p))


@pytest.mark.parametrize('what,offset,forward,half',[('a hand in front',.07,.15,[.05,.09,.005]),
                                                     ('tape over part of the hole',.06,.0,[.05,.09,.001])])
def test_a_partly_covered_hole_rejects_the_pose_instead_of_guessing(what,offset,forward,half):
    centres,quality,_=extract(11,pose=(2.,0,0,0,.05),front=lambda R,c:[box(along(R,c,1,offset,forward),R,half)])
    assert centres is None and 'hole TR' in quality['reason'],(what,quality)


def test_a_hole_with_no_returns_through_part_of_it_is_rejected():
    def drop(R,c,boxes):return [box(c+R@[0,0,.02],R,[.01,.01,.001])]  # nothing behind but the far room wall
    centres,quality,_=extract(12,pose=(2.,0,0,0,.05),boxes_of=drop)
    assert centres is not None,quality
    rng=np.random.default_rng(12);T=true_extrinsics();R,c=board_placement(2.,0,0,0,.05,T,GEOMETRY)
    cloud=lidar_cloud(R,c,clutter(R,c,rng),GEOMETRY,rng).astype(float)
    # A matte black object behind the lower half of one hole returns nothing: remove what was seen through it.
    hole=c+R@GEOMETRY.hole_points()[2];ray=cloud/np.linalg.norm(cloud,axis=1)[:,None];n=R[:,2]
    local=(ray*((c@n)/(ray@n))[:,None]-hole)@R
    black=(np.hypot(local[:,0],local[:,1])<.11)&(local[:,1]>0)&((cloud-c)@n>.15)
    R_cl=T[:3,:3].T;rvec=cv2.Rodrigues(R_cl@R)[0].ravel()
    centres,quality=eh.lidar_holes(cloud[~black],predicted(rvec,R_cl@(c-T[:3,3])),GEOMETRY,arguments(),rng)
    assert centres is None and 'hole BR' in quality['reason'],quality


def test_missing_board_and_too_few_points_give_a_reason():
    rng=np.random.default_rng(0);guess=predicted(np.zeros(3),np.array([0,-.5,2.]))
    centres,quality=eh.lidar_holes(np.zeros((10,3))+[5,0,1.],guess,GEOMETRY,arguments(),rng)
    assert centres is None and 'LiDAR points' in quality['reason']
    wall=np.c_[np.full(20000,2.),rng.uniform(-1.5,1.5,20000),rng.uniform(0,1.6,20000)]  # a plain wall, no holes
    centres,quality=eh.lidar_holes(wall,guess,GEOMETRY,arguments(),rng)
    assert centres is None and 'hole' in quality['reason'],quality


def test_as_built_errors_of_2_mm_stay_within_a_centimetre():
    rng=np.random.default_rng(21);geometry=as_built(rng)
    centres,quality,truth=extract(21,geometry=geometry,options={'noise':.01})
    assert centres is not None,quality
    assert np.max(np.linalg.norm(centres-truth,axis=1))<.014,np.linalg.norm(centres-truth,axis=1)


@pytest.mark.parametrize('radius',[.08,.115])
def test_a_rim_that_does_not_match_the_hole_radius_rejects_the_pose(radius):
    centres,quality,_=extract(61,geometry=cb.BoardGeometry(hole_radius=radius),options={'noise':.01})
    assert centres is None and 'rim sits' in quality['reason'],quality
    assert 'measure the hole radius' in quality['reason'] and 'save the recording and report' in quality['reason'],quality


def test_a_board_used_upside_down_is_extracted_as_well_as_upright():
    rng=np.random.default_rng(1);T=true_extrinsics();pose=(2.,8,15,5,.05)
    R,c=board_placement(*pose,T,GEOMETRY,roll=180.);R_cl=T[:3,:3].T
    cloud=lidar_cloud(R,c,clutter(R,c,rng),GEOMETRY,rng).astype(float)
    image=photograph(render(R_cl@R,R_cl@(c-T[:3,3]),GEOMETRY,background_image(rng)),rng);rvec,tvec,_=eh.board_pose(image,K,DIST,GEOMETRY)
    centres,quality=eh.lidar_holes(cloud,predicted(rvec,tvec),GEOMETRY,arguments(),rng)
    assert centres is not None,quality
    truth=GEOMETRY.hole_points()@R.T+c
    assert R[2,1]>0 and np.max(np.linalg.norm(centres-truth,axis=1))<.012  # board "down" points up: it is upside down


def carton_hold(seed,preset):
    """One synthetic hold of the carton board, extracted with the tool told it is `preset`."""
    rng=np.random.default_rng(seed);T=true_extrinsics();carton=cb.PRESETS['carton']
    image,cloud,truth,*_=scene((1.6,5,10,5,.05),T,carton,rng,noise=.01)
    assumed=cb.PRESETS[preset];args=arguments('--preset',preset);seen=eh.board_pose(image,K,DIST,assumed)
    assert seen is not None
    centres,quality=eh.lidar_holes(cloud.astype(float),predicted(*seen[:2],geometry=assumed),assumed,args,rng)
    return centres,quality,truth


def test_the_carton_board_is_extracted_with_its_preset_and_refused_without_it():
    centres,quality,truth=carton_hold(5,'carton')
    assert centres is not None,quality
    assert np.max(np.linalg.norm(centres-truth,axis=1))<.012
    centres,quality,_=carton_hold(5,'standard')
    assert centres is None,quality


def test_the_simulator_can_bow_a_board_roughen_its_holes_and_lose_returns():
    T=true_extrinsics();R,c=board_placement(2.,0,0,0,.05,T,GEOMETRY);rough=ragged(np.random.default_rng(2),.006)
    def front(**options):  # returns on the face, board frame; nothing but the room behind
        cloud=lidar_cloud(R,c,[],GEOMETRY,np.random.default_rng(1),noise=0.,mixed=0.,**options).astype(float);local=(cloud-c)@R
        return local[(np.abs(local[:,2])<.03)&(np.abs(local[:,0])<GEOMETRY.width/2)&(np.abs(local[:,1])<GEOMETRY.height/2)]
    flat=front();hole=np.array(GEOMETRY.holes[0]);nearest=lambda p:np.linalg.norm(p[np.abs(p[:,2])<1e-4,:2]-hole,axis=1).min()
    assert nearest(flat)>GEOMETRY.hole_radius-1e-4
    assert GEOMETRY.hole_radius-.0061<nearest(front(rough=rough))<GEOMETRY.hole_radius-.003
    bent=front(bow=-.01);middle=bent[np.abs(bent[:,0])<.02,2];side=bent[np.abs(bent[:,0])>.48,2]
    assert np.median(middle)==pytest.approx(-.01,abs=.001) and np.median(side)==pytest.approx(-.001,abs=.001)
    assert .55<len(front(lost=.4))/len(flat)<.65
    *_,truth,R2,c2,_=scene((2.,0,0,0,.05),T,GEOMETRY,np.random.default_rng(1),bow=.01)
    np.testing.assert_allclose((truth-c2)@R2,GEOMETRY.hole_points()+[0,0,.0084],atol=1e-6)
    built=as_built(np.random.default_rng(3),.005,cb.PRESETS['carton'])  # a carton as cut: the other sizes stay the carton's
    assert (built.width,built.marker_size)==(.8,.12) and np.linalg.norm(np.subtract(built.holes,cb.PRESETS['carton'].holes),axis=1)==pytest.approx([.005]*4)
