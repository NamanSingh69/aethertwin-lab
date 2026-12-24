"""The first verdict on a fresh commissioning scan. SYNTHETIC pushes in a room of boxes."""
import json,sys
from dataclasses import replace
from pathlib import Path
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import moving_scan_trials as push
import quick_scan_check as tool
from slam_and_twin.change_report import bend_line
from ingestion.recorder_replayer import FrameRecorder,ReplaySource,first_seconds


def record(path,frames):
    with FrameRecorder(path) as out:
        for f in frames:out.write(replace(f,sensor_pose_world=np.eye(4)))
    (path/'capture_report.json').write_text(json.dumps({'error':None,'recorder':{'complete':True}}))  # as tools/record_raw.py leaves it
    return path


@pytest.fixture(scope='module')
def frames():return push.recording(320,60.,.09,0.,points=5200,sweeps=1,imu_error=push.IMU_ERROR)[0]


def test_a_good_push_is_kept(tmp_path,frames):
    out=tool.check(record(tmp_path/'good',frames));assert out['verdict']=='keep' and out['reasons']==[] and out['start_to_end_m']<.1 and 4<out['path_m']<8
    assert out['path_refine']['applied'] and not out['bend']['bent']


def test_a_few_lost_sweeps_do_not_end_a_scan(tmp_path,frames):
    lost={100,300,301,450};kept=[];waiting=()
    for k,f in enumerate(frames):  # the IMU of a lost sweep comes with the next one, as in ingestion/sensor_synchronizer.py
        if k in lost:waiting+=tuple(f.imu_samples);continue
        times={s.timestamp:s for s in (*waiting,*f.imu_samples)};kept.append(replace(f,imu_samples=tuple(times[t] for t in sorted(times))));waiting=()
    out=tool.check(record(tmp_path/'lost',kept));assert out['verdict']=='keep' and out['gaps']==[] and out['start_to_end_m']<.1,out['reasons']


def test_after_a_dropout_the_first_part_can_be_kept_or_not(tmp_path,frames,monkeypatch):
    cut=len(frames)//2;hole=[*frames[:cut],*[replace(f,timestamp=f.timestamp+9.6,imu_samples=tuple(replace(s,timestamp=s.timestamp+9.6) for s in f.imu_samples),diagnostics={**f.diagnostics,'segment_start':k==0}) for k,f in enumerate(frames[cut:])]]
    path=record(tmp_path/'hole',hole);out=tool.check(path);assert out['verdict']=='record again' and out['gaps'][0]['seconds']==pytest.approx(9.6,abs=.2) and 'no LiDAR data' in out['reasons'][0]
    monkeypatch.setattr(tool,'SHORTEST_S',5.);out=tool.check(path);assert out['verdict']=='keep part'
    kept=list(first_seconds(ReplaySource(path),out['good_until_s']+.05));assert len(kept)==cut


def test_a_scan_without_enough_to_see_is_recorded_again(tmp_path,frames):
    cut=len(frames)//2;path=record(tmp_path/'blind',[replace(f,lidar_points=f.lidar_points[:8] if cut<=k<cut+60 else f.lidar_points) for k,f in enumerate(frames)])
    out=tool.check(path);json.dumps(out);assert out['verdict']=='record again' and out['good_until_s']==0.


def test_a_really_drifting_path_is_called_bent(tmp_path,frames):
    narrow=[replace(f,lidar_points=f.lidar_points[np.abs(np.arctan2(f.lidar_points[:,1],f.lidar_points[:,0]))<.35]) for f in frames]
    out=tool.check(record(tmp_path/'narrow',narrow));assert out['verdict']=='record again',out


def test_a_push_that_broke_off_is_not_kept_whole(tmp_path,frames,monkeypatch):
    path=record(tmp_path/'broke',frames[:len(frames)//2]);report=path/'capture_report.json'
    for made,said in (({'error':'node stopped answering'},'node stopped'),({'error':None,'recorder':{'error':'disk budget'}},'disk budget'),({'error':None,'duration_requested_s':600.},'of the 600 s')):
        report.write_text(json.dumps(made));out=tool.check(path);assert out['verdict']=='record again' and said in out['reasons'][-1]
    monkeypatch.setattr(tool,'SHORTEST_S',5.);out=tool.check(path);assert out['verdict']=='keep part' and out['good_until_s']>5
    report.unlink();out=tool.check(path);assert out['verdict']=='keep part' and 'capture_report' in out['reasons'][-1]
    monkeypatch.undo();assert tool.check(path)['verdict']=='record again'


@pytest.mark.parametrize('made,said',[('.recording.lock','crashed'),('recording_status.json','incomplete')])
def test_a_recorder_that_died_means_record_again_not_a_broken_check(tmp_path,frames,capsys,made,said):
    path=record(tmp_path/'died',frames[:40]);(path/made).write_text('{"complete": false}')
    assert tool.main([str(path)])==2;text=capsys.readouterr().out;assert text.startswith('RECORD AGAIN') and said in text and 'BROKE' not in text


def test_an_unchecked_bend_is_said(monkeypatch):
    bend={'bent':False,'worst_m':0.,'worst_deg':0.,'pairs':0,'places':3,'parts':3,'part_of':[0,1,2]};monkeypatch.setattr(tool,'map_bend',lambda *a:bend)
    wrong,look,_=tool.judge([np.eye(4)]*4,[None]*4,{'path_refine':{'applied':True},'weak_direction_scans':[]});assert not wrong and 'could NOT be ruled out' in look[0]
    assert bend_line({'commissioning':{'bend':bend}}).startswith('NOTE') and bend_line({'commissioning':{'bend':{**bend,'places':1,'parts':1}}}) is None


def test_a_broken_check_has_its_own_exit_code(tmp_path,monkeypatch):
    (tmp_path/'manifest.json').write_text('{}');monkeypatch.setattr(tool,'check',lambda *a:1/0);assert tool.main([str(tmp_path)])==3


def test_a_bent_path_is_recorded_again(monkeypatch,frames):
    bend={'bent':True,'worst_m':.3,'worst_deg':1.,'pairs':3,'places':4,'parts':1,'part_of':[0]*4};monkeypatch.setattr(tool,'map_bend',lambda *a:bend)
    wrong,look,_=tool.judge([np.eye(4)]*4,[None]*4,{'path_refine':{'applied':False,'reason':'x'},'weak_direction_scans':[1,2]})
    assert 'bent' in wrong[0] and any('slide' in line for line in look)


def test_exit_codes_tell_a_script_what_to_do(tmp_path,monkeypatch,capsys):
    (tmp_path/'manifest.json').write_text('{}')
    for verdict,code in (('keep',0),('keep part',1),('record again',2)):
        monkeypatch.setattr(tool,'check',lambda *a:{'recording':'r','verdict':verdict,'seconds':300.,'check_s':1.,'reasons':[],'look_at':[],'good_until_s':150.});monkeypatch.setattr(sys,'argv',['x',str(tmp_path)]);assert tool.main()==code
    assert '--until-seconds' in capsys.readouterr().out
