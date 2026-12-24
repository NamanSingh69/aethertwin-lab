"""An operator who moved a parked cart re-selects Live: localization restarts, the sensor link stays up."""
import copy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest
import yaml

from command_center import runtime as rm
from core.se3_math import se3_exp,se3_log,inverse

ROOT=Path(__file__).resolve().parents[1]


def live(parked):
    calls=[];r=object.__new__(rm.BrowserRuntime)
    r.duration=None;r.max_frames=None;    r.mode='live';r.error=None;r.completed=False;r.source=SimpleNamespace(terminal=False,close=lambda:pytest.fail('the link was closed'))
    r.original_config={'live':{'parked':True} if parked else {}};r.recording_id='sample'
    r.pipeline=SimpleNamespace(restart_parked_localization=lambda:calls.append('restart'))
    r._open=lambda *a:pytest.fail('the source was reopened')
    return r,calls,lambda:r._apply(SimpleNamespace(action='select_source',payload={'source':'live'}))


def test_reselecting_live_in_a_parked_run_restarts_localization_on_the_same_link():
    _,calls,select=live(parked=True);select();assert calls==['restart']


def test_reselecting_live_in_a_mobile_run_still_changes_nothing():
    _,calls,select=live(parked=False)
    with pytest.raises(ValueError,match='already selected'):select()
    assert calls==[]


def test_a_restarted_parked_pipeline_localizes_again_from_the_commissioning_prior():
    torch=pytest.importorskip('torch')
    from core.pipeline import LabPipeline,load_commissioned_assets
    from ingestion.synthetic_lab_simulator import SyntheticLabSimulator
    config=yaml.safe_load((ROOT/'config/system_config.yaml').read_text(encoding='utf-8'));config['device']='cpu'
    config['live']['parked_relocalize']=True
    twin,static,grid=load_commissioned_assets(ROOT/f"assets/twin_seed{config['seed']}")
    source=SyntheticLabSimulator(config['seed'],config,mobile=False)
    try:frames=[source.next_frame() for _ in range(10)]
    finally:source.close()
    truth=frames[0].sensor_pose_world.copy();prior=truth@se3_exp([0,0,np.radians(4),.2,-.15,0])
    frames=[replace(f,sensor_pose_world=prior) for f in frames]
    threads=torch.get_num_threads();torch.set_num_threads(min(2,threads))
    pipeline=LabPipeline(copy.deepcopy(config),ROOT/config['perception']['checkpoint'],twin,static,grid)
    try:
        before=[pipeline.process(f) for f in frames[:5]]
        pipeline.restart_parked_localization()
        after=[pipeline.process(f) for f in frames[5:]]
    finally:pipeline.close();torch.set_num_threads(threads)
    assert before[-1].validity['localization'] is True
    assert after[0].validity['localization'] is False               # honest until the new registration ran
    np.testing.assert_allclose(after[0].sensor_pose_world,before[0].sensor_pose_world,atol=1e-9)  # as at start-up (map frame)
    report=after[-1].diagnostics['parked_localization']
    assert report['accepted'] is True and report['attempts']==1
    np.testing.assert_allclose(report['prior_pose'],prior,atol=1e-9)
    assert np.linalg.norm(se3_log(inverse(truth)@after[-1].sensor_pose_world)[3:])<.05
