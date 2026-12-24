"""Two costs of a LiDAR-only live run. The camera network ran on every frame although no return was painted, and its
result was multiplied by zero: it is skipped then, with the same prediction. The first GPU frame took 940 ms (library
start-up): InferenceEngine.warm_up() spends that before the first frame and leaves no state behind."""
from dataclasses import replace
import copy
import numpy as np
import pytest
import torch
from perception_ml.inference_engine import InferenceEngine,prepare_frame
from test_aide2_c43_gpu_prepare import CHECKPOINT,CUDA,ROOT,assert_identical,old_prepare_frame,synthetic_frames,world_rows


class Counted(torch.nn.Module):
    def __init__(self,inner):super().__init__();self.inner=inner;self.calls=0
    def forward(self,x):self.calls+=1;return self.inner(x)


class OldEngine(InferenceEngine):
    """infer() on the verbatim old preparation, which always runs the camera network."""
    @torch.inference_mode()
    def infer(self,frame,world,**k):
        import perception_ml.inference_engine as module
        def old(model,frame,points,*a,gpu_prepare=False,camera_logits=True,**kw):return old_prepare_frame(model,frame,points,*a,**kw)
        new=module.prepare_frame;module.prepare_frame=old
        try:return super().infer(frame,world,**k)
        finally:module.prepare_frame=new


@pytest.fixture(scope='module')
def frames():return synthetic_frames(6)


@pytest.fixture(autouse=True)
def one_thread():
    threads=torch.get_num_threads();torch.set_num_threads(1)
    try:yield
    finally:torch.set_num_threads(threads)


def lidar_only(frame):return replace(frame,calibration=None,camera_pose_in_lidar=None)


def same_prediction(a,b):
    assert_identical(replace(a[0],camera_logits=None),replace(b[0],camera_logits=None))
    for x,y in zip(a[1:],b[1:]):assert x.dtype==y.dtype and np.array_equal(x,y)


def test_the_camera_network_runs_only_when_a_return_is_painted_and_the_prediction_is_the_same(frames):
    new,old=InferenceEngine(CHECKPOINT),OldEngine(CHECKPOINT);new.model.camera=Counted(new.model.camera);expected=0
    for k,frame in enumerate(frames*2):  # painted and unpainted frames in turn: the temporal state must agree too
        frame=replace(frame,frame_id=k+1,timestamp=1.+.1*k);painted=k%3==0;frame=frame if painted else lidar_only(frame)
        world=world_rows(frame);assert frame.rgb is not None and frame.depth is not None
        same_prediction(new.infer(frame,world,already_fused=True),old.infer(frame,world,already_fused=True))
        expected+=painted;assert new.model.camera.calls==expected


def test_prepare_frame_still_returns_the_camera_logits_to_training(frames):
    model=InferenceEngine(CHECKPOINT).model;frame=lidar_only(frames[0]);world=world_rows(frame)
    assert_identical(prepare_frame(model,frame,world),old_prepare_frame(model,frame,world))
    a=prepare_frame(model,frame,world,camera_logits=False);assert a.camera_logits is None
    assert_identical(a,replace(old_prepare_frame(model,frame,world),camera_logits=None))


def test_a_wrong_feature_size_is_still_refused_when_the_network_is_skipped(frames):
    model=InferenceEngine(CHECKPOINT).model;frame=lidar_only(frames[0]);world=world_rows(frame)
    for size in ((40,None),(1,64),(True,64)):
        with pytest.raises(ValueError,match='Camera feature'):prepare_frame(model,frame,world,camera_logits=False,camera_feature_height=size[0],camera_feature_width=size[1])


@pytest.mark.skipif(not CUDA,reason='gpu_prepare needs torch.cuda (run with .venv-gpu)')
def test_the_device_preparation_skips_it_too(frames):
    model=InferenceEngine(CHECKPOINT,device='cuda').model;model.camera=Counted(model.camera);frame=lidar_only(frames[0]);world=world_rows(frame)
    with torch.inference_mode():
        full=prepare_frame(model,frame,world,device='cuda',gpu_prepare=True);assert model.camera.calls==1
        short=prepare_frame(model,frame,world,device='cuda',gpu_prepare=True,camera_logits=False);assert model.camera.calls==1
        assert not full.inputs['camera_features'].any() and torch.equal(full.inputs['camera_features'],short.inputs['camera_features'])
        prepare_frame(model,frames[0],world_rows(frames[0]),device='cuda',gpu_prepare=True,camera_logits=False);assert model.camera.calls==2


def test_a_warmed_engine_predicts_like_a_fresh_one(frames):
    warmed,fresh=InferenceEngine(CHECKPOINT),InferenceEngine(CHECKPOINT);before=np.random.get_state()[1].copy();seed=torch.random.get_rng_state()
    assert warmed.warm_up()>0
    assert (warmed.previous,warmed.last_timestamp,warmed.persistence,warmed.temporal_valid)==(None,None,{},False)
    assert np.array_equal(before,np.random.get_state()[1]) and torch.equal(seed,torch.random.get_rng_state())
    for frame in frames[:3]:
        world=world_rows(frame);same_prediction(warmed.infer(frame,world,already_fused=True),fresh.infer(frame,world,already_fused=True))


def test_warm_up_covers_the_camera_network_and_the_temporal_path():
    engine=InferenceEngine(CHECKPOINT);engine.model.camera=Counted(engine.model.camera);seen=[];forward=engine._forward
    engine._forward=lambda kwargs:(seen.append('coords_prev' in kwargs),forward(kwargs))[1]
    engine.warm_up();assert engine.model.camera.calls==2 and seen==[False,True]


@pytest.mark.parametrize('device',['cpu',pytest.param('cuda',marks=pytest.mark.skipif(not CUDA,reason='needs torch.cuda (run with .venv-gpu)'))])
def test_the_pipeline_warms_the_gpu_once_at_start_and_never_the_cpu(monkeypatch,device):
    from test_aide2_c46_gpu_keepalive import pipeline_parts
    calls=[];monkeypatch.setattr(InferenceEngine,'warm_up',lambda self:calls.append(1) or 0.,raising=False)
    LabPipeline,config,twin,static,grid,_=pipeline_parts();config=copy.deepcopy(config);config['device']=device
    pipeline=LabPipeline(config,ROOT/config['perception']['checkpoint'],twin,static,grid)
    try:assert len(calls)==(device=='cuda')
    finally:pipeline.close()
