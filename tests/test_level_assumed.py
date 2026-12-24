"""With no floor measured and no gravity used, a build assumes the scanner was level. The map then leans as the scanner did."""
import sys
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import relocalization_trials as trials
from slam_and_twin.static_twin_builder import StaticTwinBuilder,fit_floor_transform,level_line

ROOM=(np.array([8.,6.,3.]),np.zeros((0,6)))


@pytest.mark.parametrize('gravity',[None,(.07,0,.9975)])
def test_the_report_says_when_level_is_only_assumed(gravity):
    frames,_,_=trials.gap_recording(7,'normal',0.,False,scans=(4,1),sweeps=1,room=ROOM)
    builder=StaticTwinBuilder(.10,poisson_depth=5);builder.declared_lidar_height=trials.HEIGHT;builder.gravity_up=gravity;builder.build(frames)
    fit=builder.report['floor_fit'];line=level_line(builder.report)
    assert fit['method']=='declared_lidar_height' and fit['up_direction']==('assumed' if gravity is None else 'gravity')
    assert (line is not None)==(gravity is None)
    if gravity is None:assert line.startswith('WARNING')


@pytest.mark.parametrize('up',['assumed','gravity'])
def test_the_build_command_ends_with_the_warning(up,monkeypatch,tmp_path,capsys):
    import main,core.pipeline,ingestion.recorder_replayer as rr
    twin=SimpleNamespace(report={'floor_fit':{'method':'declared_lidar_height','up_direction':up}})
    monkeypatch.setattr(rr,'ReplaySource',lambda path:SimpleNamespace(close=lambda:None))
    for module in (main,core.pipeline):monkeypatch.setattr(module,'build_commissioned_assets',lambda *a,**k:(twin,),raising=False)
    monkeypatch.setattr(sys,'argv',['main.py','--mode','build-twin','--input',str(tmp_path),'--output',str(tmp_path/'out')])
    assert not main.main() and ('assumes the scanner was level' in capsys.readouterr().out)==(up=='assumed')


def test_a_measured_floor_needs_no_warning():
    g=np.random.default_rng(0);floor=np.c_[g.uniform(-3,3,(4000,2)),g.normal(-1,.004,4000)]
    report=fit_floor_transform(floor,np.tile([0.,0.,1.],(4000,1)),sensor_positions=np.zeros((1,3)))[1]
    assert report['method']=='measured_floor' and level_line({'floor_fit':report}) is None


def test_an_older_report_is_judged_by_its_method():
    assert level_line({'floor_fit':{'method':'declared_lidar_height'}}).startswith('WARNING') and level_line({}) is None


UP=np.array([.0581,.0461,.9972])/np.linalg.norm([.0581,.0461,.9972])  # the 5 Nov cart: 4.25 degrees


def slab(normal,height,n=4000,size=3.,seed=0):
    """Points and normals on a plane through height*normal."""
    normal=np.asarray(normal,float)/np.linalg.norm(normal);g=np.random.default_rng(seed);a=np.cross(normal,[0,1,0]);a/=np.linalg.norm(a);b=np.cross(normal,a)
    uv=g.uniform(-size,size,(n,2));return uv[:,:1]*a+uv[:,1:]*b+(height+g.normal(0,.004,(n,1)))*normal,np.tile(normal,(n,1))


def test_a_floor_that_disagrees_with_gravity_is_not_a_floor():
    points,normals=slab([0,0,1],-.3)  # level in the scanner's own frame, but the scanner leans
    T,report=fit_floor_transform(points,normals,sensor_positions=np.zeros((1,3)),declared_lidar_height=.09,gravity_up=UP)
    assert report['method']=='declared_lidar_height' and report['up_direction']=='gravity' and 'gravity' in report['reason_no_measured_floor']
    assert np.allclose(T[:3,:3]@UP,[0,0,1],atol=1e-6) and np.isclose(T[2,3],.09)


def test_a_floor_that_passes_above_the_scanner_is_not_a_floor():
    n=np.array([.0,.25,.968]);points,normals=slab(n,.05,size=6.)  # its low side dips under the scanner's horizon, as on 5 November
    T,report=fit_floor_transform(points,normals,sensor_positions=np.zeros((1,3)),declared_lidar_height=.09)
    assert report['method']=='declared_lidar_height' and 'above' in report['reason_no_measured_floor']


def test_the_true_floor_of_a_leaning_scanner_is_measured():
    points,normals=slab(UP,-.3);T,report=fit_floor_transform(points,normals,sensor_positions=np.zeros((1,3)),declared_lidar_height=.3,gravity_up=UP)
    assert report['method']=='measured_floor' and np.degrees(np.arccos((T[:3,:3]@UP)[2]))<.3 and abs(T[2,3]-.3)<.01
