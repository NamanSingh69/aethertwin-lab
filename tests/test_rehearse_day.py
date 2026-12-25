"""tools/rehearse_day.py: the runbook's own commands with the rehearsal's folders, and the planted LiDAR silence."""
import re,sys,time
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT/'tools'),str(ROOT/'tests')]
import rehearse_day as tool
import replay_capture_node as node
from core.contracts import IMUSample,MultiModalSensorFrame
from ingestion.recorder_replayer import FrameRecorder
from test_lab_runbook import RUNBOOK,commands


def day(tmp_path):
    (tmp_path/'d').mkdir();return tool.Day(tmp_path/'d','lidar-only',30.,tmp_path)


def test_no_command_can_reach_the_real_folders(tmp_path):
    """Nothing of the owner's recordings, reports or calibration may be written, whatever the runbook says."""
    d=day(tmp_path)
    for lang,line in commands(RUNBOOK.read_text(encoding='utf-8')):
        if lang=='sh' or 'tools/rig.py' in line:continue
        text=d.local(line);assert 'USERPROFILE' not in text and '<DRIVE>' not in text,line
        for real in ('config/calibration_extrinsics_640x400.json','reports/lab_jan27','reports\\lab_jan27','artifacts/jan27','artifacts\\jan27','reports/change_report/jan27'):
            assert all(m.start()>0 and text[m.start()-1] in '/\\' for m in re.finditer(re.escape(real),text)),(real,text)
        assert not re.search(r'Copy-Item config\b',text)


def test_the_capture_key_is_not_in_the_day_record(tmp_path):
    d=day(tmp_path);d.save();key=d.key.read_text().strip();assert len(key)==64 and key not in (d.out/'day.json').read_text() and key not in d.config.read_text()


def test_a_planted_silence_stops_only_the_lidar(tmp_path):
    with FrameRecorder(tmp_path/'r') as out:
        for k in range(20):out.write(MultiModalSensorFrame(k,100+k*.1,np.random.default_rng(k).random((20,7)),tuple(IMUSample(100+k*.1+j*.02,[0,0,0],[0,0,9.8]) for j in range(5)),sensor_pose_world=np.eye(4)))
    seen={'cloud':0,'imu':0}
    class Sink:
        faults=[]
        def imu(self,*a):seen['imu']+=1
        def cloud(self,*a):seen['cloud']+=1
        def camera(self,*a,**k):pass
        def fault(self,*a):self.faults.append(a)
    for silence,clouds in ((None,20),((.5,1.),10)):
        seen.update(cloud=0,imu=0);Sink.faults=[];devices=node.ReplayDevices(tmp_path/'r',loop=False,lead_seconds=.1,silence=silence);devices.start(Sink());deadline=time.monotonic()+20
        while not Sink.faults and time.monotonic()<deadline:time.sleep(.05)
        devices.close();assert seen['imu']==100 and abs(seen['cloud']-clouds)<=1,(silence,seen,Sink.faults)


def test_a_full_disk_is_not_called_a_slow_laptop():
    from tools.record_raw import refused
    assert 'disk is full' in refused('[Errno 28] No space left on device')
    full=refused('Recording disk budget exhausted');assert 'keep up' not in full and 'space' in full
    assert 'keep up' in refused('Recording queue budget exhausted; raw recording is incomplete') and 'recording_status.json' in refused(None)


def test_a_full_disk_is_said_even_when_the_report_has_no_room(tmp_path,monkeypatch,capsys):
    from record_raw import finish
    report={'label':'x','frames':1,'frames_hz':1.,'error':'recorder: [Errno 28] No space left on device','stream_gaps':[],'recorder':{'complete':False},'transport':dict.fromkeys(('segment','camera_missing','cloud_missing','imu_sequence_breaks'),0)}
    def full(*a,**k):raise OSError(28,'No space left on device')
    monkeypatch.setattr(Path,'write_text',full);assert finish(tmp_path,report) is False;said=capsys.readouterr().out
    assert said.count('the disk is full')==2 and 'could not be written' in said and not (tmp_path/'capture_report.json').exists()


def test_the_stand_in_rig_answers_with_the_state_the_real_one_has(tmp_path):
    d=day(tmp_path)
    for live,mode in ((False,'bring-up'),(True,'LIVE')):
        d.rig.live=live;s=d.rig.node_state();assert isinstance(s,tool.rig.NodeState) and s.running and s.camera and s.mode==mode and not s.service
