"""SYNTHETIC: every refusal of tools/calibrate_rig.py says what to do next (no rendering, no LiDAR data)."""
import json,re
from pathlib import Path
import numpy as np
import pytest

cv2=pytest.importorskip('cv2')
from tools import calibrate_rig,extract_calibration_targets as targets

SOURCE=Path(calibrate_rig.__file__).read_text(encoding='utf-8')


def test_every_check_has_one_sentence_of_advice():
    names=set(re.findall(r"add\('([^']+)'",SOURCE));assert len(names)>15
    assert names<=set(calibrate_rig.ADVICE),names-set(calibrate_rig.ADVICE)
    assert all(text.endswith('.') and len(text)>30 for text in calibrate_rig.ADVICE.values())


@pytest.mark.parametrize('target',['holes','checkerboard'])
def test_a_refusal_prints_the_advice_and_the_right_distances(tmp_path,monkeypatch,capsys,target):
    extractor=calibrate_rig.holes if target=='holes' else calibrate_rig.targets
    K=np.array([[300.,0,320],[0,300,200],[0,0,1]])
    monkeypatch.setattr(extractor,'detect_holds',lambda recording,a:([],K,np.zeros(5),[640,400],'synthetic'))
    sizes=[] if target=='holes' else ['--cols','7','--rows','5','--square','0.04','--board-size','0.5','0.3']
    assert calibrate_rig.main([str(tmp_path/'r'),'--target',target,*sizes,'--output',str(tmp_path/'c.json'),'--rehearsal',
                               '--workdir',str(tmp_path/'w')])==2
    out,err=capsys.readouterr()
    failed=[c for c in json.loads((tmp_path/'w'/'acceptance.json').read_text())['checks'] if not c['passed']]
    assert failed and all(c['advice']==calibrate_rig.ADVICE[c['check']] and c['advice'] in out for c in failed)
    assert '1-2 m' not in err and ('1.7' in err if target=='holes' else '2.5 m' in err),err


def test_a_repeated_board_pose_says_to_move_the_board():
    entry=lambda hold:{'hold':hold,'frames':9,'accepted':True,'board_R':np.eye(3).tolist(),'board_t_m':[0,0,2.]}
    report=[entry(0),entry(1)];targets.count_each_pose_once(report,type('A',(),{'same_pose_m':.1,'same_pose_deg':5.}))
    assert report[1]['reason'].startswith('same board pose as hold 0') and 'move the board' in report[1]['reason']


def test_the_normals_spread_of_single_axis_turning_is_not_zero():
    """What the pose_spread docstring states: turns about one vertical axis lie on an arc, whose bow is the second direction."""
    def spread(half_angle):
        rotations=[cv2.Rodrigues(np.array([0,np.radians(a),0]))[0] for a in np.linspace(-half_angle,half_angle,41)]
        return targets.pose_spread(rotations,np.zeros((41,3)))[0]
    assert 2.5<spread(35)<4 and spread(20)<1.5


def test_next_steps_send_the_operator_to_commissioning_not_to_a_live_run_without_a_twin():
    text=calibrate_rig.next_steps('config/calibration_extrinsics_640x400.json')
    live=[line for line in text.splitlines() if 'command_center' in line]
    assert all('--twin' in line for line in live),live
    assert 'docs/LAB_DAY.md step 6' in text
