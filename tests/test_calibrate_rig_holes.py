"""SYNTHETIC end-to-end run of tools/calibrate_rig.py --target holes, with every acceptance gate at its default."""
import json
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from hole_board_synth import (K,DIST,as_built,random_poses,record_holes,true_extrinsics)
from test_calibrate_rig import TAPE_GUESS,capture_report,rotation_error
from tools import calibrate_rig,calibration_board as cb

ARGS=['--target','holes','--initial-guess',TAPE_GUESS]


@pytest.fixture(scope='module')
def session(tmp_path_factory):
    """Fourteen poses of a board built with 2 mm errors (and not measured), through the whole tool."""
    base=tmp_path_factory.mktemp('holes');T=true_extrinsics();rng=np.random.default_rng(7);geometry=as_built(rng)
    recording=base/'holes_rec';record_holes(recording,T,geometry,random_poses(rng,14,T,geometry),rng);capture_report(recording)
    output=base/'cal.json';detect=calibrate_rig.holes.detect_holds;cache={}
    def remember(rec,args):cache['holds']=detect(rec,args);return cache['holds']
    calibrate_rig.holes.detect_holds=remember
    try:code=calibrate_rig.main([str(recording),*ARGS,'--output',str(output)])
    finally:calibrate_rig.holes.detect_holds=detect
    return {'base':base,'recording':recording,'output':output,'T':T,'code':code,'holds':cache['holds']}


def test_board_holds_recover_the_extrinsics_through_the_unchanged_gates(session):
    assert session['code']==0,(session['base']/'holes_rec_calibration'/'acceptance.json').read_text()
    data=json.loads(session['output'].read_text(encoding='utf-8'));T=np.array(data['T_lidar_camera']);truth=session['T']
    angle=rotation_error(T,truth);shift=float(np.linalg.norm(T[:3,3]-truth[:3,3]));assert angle<.5 and shift<.012,(angle,shift)
    rig=data['rig_calibration'];assert rig['target']['kind'].startswith('four-hole') and rig['acceptance']['passed']
    holds=rig['holds'];assert holds['accepted']>=10 and len(holds['validation'])>=2 and rig['holdout']['corners']>=8
    names=[c['check'] for c in rig['acceptance']['checks']]
    assert {'accepted holds','held-out holds','six-DoF observability','training RMSE px','RANSAC inlier share','held-out median px',
            'held-out max px','distance from the tape guess m','rotation from the nominal axes deg','pass 1 to pass 2 change mm'}<=set(names)
    assert data['measured'] is True
    np.testing.assert_array_equal(np.array(data['K']),K);np.testing.assert_array_equal(np.array(data['distortion']),DIST)


def test_too_few_poses_write_nothing_whatever_the_flags(session,tmp_path,monkeypatch):
    found,*rest=session['holds']
    monkeypatch.setattr(calibrate_rig.holes,'detect_holds',lambda recording,args:(found[:4],*rest))
    output=tmp_path/'cal.json';run=lambda *extra:calibrate_rig.main([str(session['recording']),*ARGS,'--output',str(output),'--workdir',str(tmp_path/'w'),*extra])
    assert run()==2 and not output.exists()  # the default minimum of ten accepted holds stands
    assert run('--min-holds','4','--min-validation-holds','1')==2 and not output.exists()  # four poses leave only three to fit
    checks=json.loads((tmp_path/'w'/'acceptance.json').read_text())['checks']
    assert 'board poses fitted' in [c['check'] for c in checks if not c['passed']]


def test_each_target_asks_for_its_own_options(tmp_path,capsys):
    with pytest.raises(SystemExit):calibrate_rig.main([str(tmp_path),'--output',str(tmp_path/'c.json')])
    assert '--square' in capsys.readouterr().err


@pytest.mark.parametrize('preset',['standard','carton'])
def test_the_marker_advice_gives_the_spacing_of_the_board_in_use(preset):
    args=calibrate_rig.parser().parse_args(['rec','--output','x.json','--preset',preset,*ARGS])
    final={'summary':{'holds_accepted':0,'validation_holds':[],'training_holds':[],'holds':[]},'calibration':None,'report':None,'error':'none'}
    advice={c['check']:c.get('advice') for c in calibrate_rig.evaluate(final,final,np.eye(4),args)}['marker placement mm']
    assert f'({cb.marker_to_hole_mm(cb.PRESETS[preset])[0]:.0f} mm)' in advice


@pytest.mark.parametrize('preset,where',[('standard','Board on a chair seat: at least 1.7-2.2 m away'),('carton','Carton board on a low box: 1.2-2.2 m away (from 1.4 m when turned)')])
def test_a_refused_session_says_where_to_stand_the_board_in_use(preset,where,tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(calibrate_rig.holes,'detect_holds',lambda recording,args:([],K,DIST,[640,400],'synthetic'))
    assert calibrate_rig.main([str(tmp_path/'rec'),*ARGS,'--preset',preset,'--output',str(tmp_path/'cal.json'),'--rehearsal'])==2
    assert where in capsys.readouterr().err


def test_a_forgotten_preset_is_suspected_before_anyone_records_again():
    from types import SimpleNamespace as N
    from tools.calibrate_rig import preset_hint
    assert 'again with --preset carton' in preset_hint(N(target='holes',preset='standard'),0,12) and 'without --preset' in preset_hint(N(target='holes',preset='carton'),0,12)
    assert preset_hint(N(target='holes',preset='standard'),3,12) is preset_hint(N(target='screen',preset='standard'),0,12) is None
