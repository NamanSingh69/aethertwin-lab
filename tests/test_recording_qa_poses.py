"""SYNTHETIC: the recording check counts board poses as tools/calibrate_rig.py does, not still holds."""
import numpy as np
import pytest

pytest.importorskip('cv2');pytest.importorskip('scipy')
from test_recording_qa import run,write_recording
from tools import recording_qa


def scripted(monkeypatch,poses):
    """The board detector returns runs of five sampled frames per entry of `poses` (x positions, m), a miss between."""
    script=iter([x for pose in poses for x in [pose]*5+[None]])
    def detect(rgb,K,dist,pattern,square):
        x=next(script,None)
        return None if x is None else (np.zeros(3),np.array([x,0.,2.]),.5)
    monkeypatch.setattr(recording_qa,'board_pose_fast',detect)


@pytest.mark.parametrize('poses,distinct',[([0.]*6,1),([0.,.04,.6,0.,.62,.04],2),([0.,.3,.6,.9,1.2,1.5],6)],
                         ids=['one pose six times','two places','six places'])
def test_holds_of_one_board_pose_count_once(tmp_path,monkeypatch,poses,distinct):
    recording=write_recording(tmp_path/'holds')
    # The synthetic recording carries no camera intrinsics; the scripted detector does not use them.
    monkeypatch.setattr(recording_qa.Scan,'calibration_frame',
                        lambda self,f:self.board.append((float(f.timestamp),recording_qa.board_pose_fast(None,None,None,None,None))) if int(f.frame_id)%4==0 else None)
    scripted(monkeypatch,poses)
    code,checks,result=run(recording,'calibration',tmp_path)
    value=checks['checkerboard holds']['value']
    assert value['holds_estimated']==6 and value['board_poses_distinct']==distinct,value
    assert checks['checkerboard holds']['status']=='FAIL'  # under ten poses either way
    assert 'move the monitor' in checks['checkerboard holds']['hint']
