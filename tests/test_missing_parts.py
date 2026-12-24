"""A recording must stay possible with the camera, the Pi or the maker's library missing. SYNTHETIC devices over loopback."""
import json,sys,time
import numpy as np
import pytest
import yaml
from core.contracts import IMUSample,MultiModalSensorFrame
from ingestion import capture_node
from ingestion.capture_node import CaptureServer,HardwareDevices,SyntheticDevices
from ingestion.recorder_replayer import ReplaySource
from ingestion.remote_source import IdentityMismatch,RemoteSensorSource
from ingestion.sensor_synchronizer import SensorSynchronizer
from tests.test_raw_transport import KEY,FakeReader
from tests import test_rig as rigs

W,H=64,48


@pytest.fixture
def blind():
    """A node without a camera."""
    server=CaptureServer(SyntheticDevices(seed=1,width=W,height=H,points=500,camera=False),KEY,bind='127.0.0.1',port=0,allowed_peers=('127.0.0.1',));server.start()
    yield server;server.close()


def config(server,tmp_path,**live):
    from core.configuration import load_config
    key=tmp_path/'node.key';key.write_text(KEY.hex());key.chmod(0o600);c=load_config('config/system_config.yaml')
    c['live'].update(capture_host='127.0.0.1',capture_port=server.address[1],capture_key_file=str(key),capture_ping_interval_seconds=.1,camera_width=W,camera_height=H,**live)
    path=tmp_path/'lab.yaml';path.write_text(yaml.safe_dump(c));return path


def test_a_recording_without_a_camera_is_complete_and_says_nothing_is_silent(blind,tmp_path,capsys):
    from tools.record_raw import main as record_raw
    out=tmp_path/'rec';assert record_raw(['--config',str(config(blind,tmp_path)),'--output',str(out),'--duration','3','--bringup','--allow-synthetic','--status-seconds','1'])==0
    report=json.loads((out/'capture_report.json').read_text());assert report['frames']>=15 and report['error'] is None and not report['stream_gaps'] and report['camera']=='none'
    assert 'camera frames' not in capsys.readouterr().out
    replay=ReplaySource(out);frames=list(replay);replay.close()
    assert len(frames)==report['frames'] and all(f.rgb is None and f.depth is None and len(f.imu_samples)>=2 and len(f.lidar_points)==500 for f in frames)
    ends=[f.timestamp+f.sweep_duration for f in frames];assert all(a<b for a,b in zip(ends,ends[1:]))


def test_a_calibrated_host_refuses_a_node_without_a_camera():
    from ingestion import raw_transport as rt
    src=object.__new__(RemoteSensorSource);src.allow_synthetic=True;src.bringup=False;src.calibration_identity={'sha256':'x'}
    with pytest.raises(IdentityMismatch,match='no camera'):
        src._verify({'protocol':rt.PROTOCOL,'protocol_version':rt.VERSION,'devices':{'synthetic':True,'camera':None},'calibration':{'sha256':'x'}})


def sweep(k,cover=True):
    t=k*.1;stop=t+(.11 if cover else .03);return MultiModalSensorFrame(k,t,np.zeros((3,7),np.float32),tuple(IMUSample(x,np.zeros(3),np.ones(3)) for x in np.arange(t-.004,stop,.004)),sweep_duration=.08)


def test_without_a_camera_a_sweep_only_waits_for_its_motion_data():
    sync=SensorSynchronizer();sync.camera_required=False
    sync.push_lidar(sweep(0,cover=False));assert sync.synchronize() is None
    for x in np.arange(.03,.12,.004):sync.push_imu(IMUSample(x,np.zeros(3),np.ones(3)))
    got=sync.synchronize();assert got.frame_id==0 and got.rgb is None and got.imu_samples[-1].timestamp>=.08
    strict=SensorSynchronizer();strict.push_lidar(sweep(0));assert strict.synchronize() is None  # with a camera nothing changes


def test_a_sweep_whose_motion_data_never_came_does_not_hold_up_the_next():
    sync=SensorSynchronizer();sync.camera_required=False;bad=sweep(0);bad=MultiModalSensorFrame(0,0.,bad.lidar_points,bad.imu_samples[10:],sweep_duration=.08)
    sync.push_lidar(bad);sync.push_lidar(sweep(1));assert sync.synchronize().frame_id==1 and sync.dropped==1


def test_the_node_opens_the_lidar_without_touching_a_camera(monkeypatch):
    monkeypatch.setitem(sys.modules,'pyorbbecsdk',None);reader=FakeReader([])
    devices=HardwareDevices({'camera_width':W,'camera_height':H},reader=reader,bringup=True,with_camera=False)
    assert devices.identity()['camera'] is None and devices.identity()['bringup'] is True;devices.close();assert reader.closed
    with pytest.raises(ValueError,match='bring-up'):HardwareDevices({},reader=reader,with_camera=False)


def test_without_the_makers_library_the_packets_are_read_directly_and_it_says_so(monkeypatch):
    from ingestion import l2_packets
    monkeypatch.setitem(sys.modules,'lab_sensors_native',None);made=[]
    class Reader(FakeReader):
        def __init__(self,*a):super().__init__([]);made.append(a)
        def status(self):return {'sweeps':0}
    monkeypatch.setattr(l2_packets,'L2PacketReader',Reader);live={'lidar_ip':'192.168.1.62','host_ip':'192.168.1.2','lidar_port':6101,'host_port':6201,'camera_width':W,'camera_height':H}
    devices=HardwareDevices(live,bringup=True,with_camera=False);devices.close()
    assert made==[('192.168.1.62','192.168.1.2',6101,6201,18)] and 'not yet tried' in devices.identity()['lidar']['reader']
    with pytest.raises(RuntimeError,match='native'):HardwareDevices({**live,'lidar_reader':'sdk'},bringup=True,with_camera=False)


def test_the_flag_is_kept_apart_from_the_calibrated_mode(capsys):
    with pytest.raises(SystemExit):capture_node.main(['--no-camera','--synthetic','--generate-key'])
    from tools.rig import service_defaults
    base='AETHERTWIN_CAPTURE_ARGS=--spool x --bringup\n'
    assert service_defaults(base,live=False,camera=False)=='AETHERTWIN_CAPTURE_ARGS=--spool x --bringup --no-camera\n'
    assert service_defaults('AETHERTWIN_CAPTURE_ARGS=--bringup --no-camera\n',live=False)=='AETHERTWIN_CAPTURE_ARGS=--bringup\n'
    assert service_defaults('AETHERTWIN_CAPTURE_ARGS=--bringup --no-camera\n',live=True)=='AETHERTWIN_CAPTURE_ARGS=\n'


def test_our_own_reader_on_the_pi_is_a_choice_that_a_plain_restart_undoes(tmp_path):
    from tools.rig import service_defaults,summarize_log
    assert service_defaults('AETHERTWIN_CAPTURE_ARGS=--bringup\n',live=False,own=True)=='AETHERTWIN_CAPTURE_ARGS=--bringup --own-reader\n'
    assert service_defaults('AETHERTWIN_CAPTURE_ARGS=--bringup --own-reader\n',live=False)=='AETHERTWIN_CAPTURE_ARGS=--bringup\n'
    r,_=rigs.make(tmp_path,rigs.FakeRunner());assert '--bringup --own-reader' in r.start_command(own=True)
    line={'event':'status','uptime_seconds':60,'l2_reader':{'lines':900,'missing':3,'damaged':0,'sensor':{'up_period':11,'down_period':12,'apd_temperature':41.2,'dirty_index':.5}}}
    assert 'missing 3' in summarize_log([json.dumps(line)]) and '41.2' in summarize_log([json.dumps(line)])


def test_a_missing_camera_stays_missing_until_told_otherwise(tmp_path):
    """The runbook's LiDAR-only path types a plain `node restart`: it must not look for the camera again."""
    r,out=rigs.make(tmp_path,rigs.FakeRunner());asked=[];code=[0]
    from tools.rig import NodeState
    r.node_state=lambda:NodeState(service=True);r.service_start=lambda state,live,restart=False,camera=True,own=False:asked.append(camera) or code[0]
    r.node_start(camera=False);r.node_start(restart=True);assert asked==[False,False] and '--camera' in out[-1]
    assert r.node_start(live=True)==2  # refused, no calibration: the camera is still missing
    code[0]=1;r.node_start(camera=True);code[0]=0;r.node_start();assert asked[2:]==[True,False]  # looked for it, not found
    r.node_start(camera=True);r.node_start();assert asked[4:]==[True,True]


def test_a_start_that_changes_nothing_remembers_nothing_and_a_recording_says_there_is_no_camera(tmp_path):
    from tools.rig import NodeState
    r,out=rigs.make(tmp_path,rigs.FakeRunner());r.node_state=lambda:NodeState(procs=(('5','x --bringup'),));assert r.node_start(camera=False)==2 and not r.load_state().get('no_camera')
    r.node_state=lambda:NodeState(procs=(('5','x --bringup --no-camera'),));r.record('x',60);assert any('NO CAMERA' in line for line in out)


def test_a_camera_that_did_not_open_stays_remembered_as_missing_without_the_service_too(tmp_path):
    from tools.rig import NodeState
    log='running\n{"event": "device_open_failed", "device": "camera"}\n{"event": "listening"}\n'
    class R(rigs.FakeRunner):
        def __call__(self,*a,**k):
            r=super().__call__(*a,**k);return type(r)(0,log,'') if 'echo running' in ' '.join(map(str,a[0])) else r
    r,out=rigs.make(tmp_path,R());r.save_state(no_camera=True);r.sleep=lambda s:None
    r.node_state=lambda:NodeState(procs=());assert r.node_start(camera=True)==1 and r.load_state()['no_camera']
    r.node_state=lambda:NodeState(procs=(('5','x --bringup --no-camera'),));assert r.node_start(camera=True)==2 and r.load_state()['no_camera']


def test_a_scan_without_a_camera_can_pass_the_lidar_only_check():
    from tools.recording_qa import camera_needed
    assert camera_needed('commissioning',False) and not camera_needed('commissioning',True) and camera_needed('calibration',True) and not camera_needed('stationary',False)


def test_a_calibrated_node_never_falls_back_to_the_untried_reader(monkeypatch):
    monkeypatch.setitem(sys.modules,'lab_sensors_native',None)
    with pytest.raises(RuntimeError,match='native'):HardwareDevices({'lidar_ip':'127.0.0.1','host_ip':'127.0.0.1','lidar_port':1,'host_port':0},calibration=(None,{},None))


def test_rig_starts_the_node_without_a_camera(tmp_path):
    r,out=rigs.make(tmp_path,rigs.FakeRunner());assert '--bringup --no-camera' in r.start_command(camera=False)
    assert r.node_start(live=True,camera=False)==2 and 'calibrated' in out[-1]


# Another computer in place of the Pi
def other(tmp_path,bringup=True,camera=True,error=None):
    runner=rigs.FakeRunner();r,out=rigs.make(tmp_path,runner,pi=None)
    def ask(host):
        if error:raise error
        return {'devices':{'bringup':bringup,'camera':{'kind':'x'} if camera else None,'synthetic':False}}
    r.identity=ask;assert r.use('192.168.137.60')==0
    from tools.rig import Rig
    again,out=rigs.make(tmp_path,runner,pi=None);again.identity=ask;return again,out,runner


def test_recording_goes_to_the_other_computer_without_any_login(tmp_path):
    r,out,runner=other(tmp_path,camera=False);assert r.record('x',60)==0
    cmd=runner.calls[-1]['cmd'];assert cmd[cmd.index('--capture-host')+1]=='192.168.137.60' and '--bringup' in cmd and not runner.remotes()


def test_what_only_the_pi_has_is_passed_over_and_the_command_to_type_is_shown(tmp_path):
    r,out,runner=other(tmp_path,error=ConnectionRefusedError('nobody'))
    for step in (r.push,r.status,r.evidence,lambda:r.check(20.)):assert step()==0
    assert r.shutdown(True)==2 and 'use pi' in out[-1]  # the Pi may still be running
    assert r.node_start(restart=True)==2;text='\n'.join(out)
    assert '-m ingestion.capture_node' in text and '--bind 192.168.137.60' in text and '--allow 192.168.137.1' in text and '--bringup --no-camera' in text and not runner.calls


def test_a_node_in_the_wrong_mode_is_noticed_and_the_pi_can_come_back(tmp_path):
    r,out,runner=other(tmp_path,bringup=True);assert r.node_start(live=False)==0
    rigs.measured(tmp_path);assert r.node_start(live=True)==2 and 'LIVE' in out[-1]
    assert r.use('pi')==0 and 'node' not in json.loads((tmp_path/'.local'/'rig.json').read_text())


def test_this_laptop_itself_can_be_the_node(tmp_path):
    r,out=rigs.make(tmp_path,rigs.FakeRunner(),pi=None);assert r.use('127.0.0.1')==0;text='\n'.join(out);assert '.venv\\Scripts\\python.exe -m' in text and '--allow 127.0.0.1' in text and '--bind 127.0.0.1' in text
    assert r.use('8.8.8.8')==2 and r.use('not an address')==2


def test_the_node_can_be_asked_who_it_is(blind,tmp_path):
    from tools.rig import node_identity
    key=tmp_path/'k';key.write_text(KEY.hex());key.chmod(0o600);assert node_identity('127.0.0.1',blind.address[1],key)['devices']['camera'] is None


def test_a_rehearsal_can_leave_the_camera_out(blind,tmp_path):
    from tools.record_raw import main as record_raw
    from tools.replay_capture_node import ReplayDevices
    seeing=CaptureServer(SyntheticDevices(seed=1,width=W,height=H,points=500),KEY,bind='127.0.0.1',port=0,allowed_peers=('127.0.0.1',));seeing.start();out=tmp_path/'seen'
    try:assert record_raw(['--config',str(config(seeing,tmp_path)),'--output',str(out),'--duration','2','--bringup','--allow-synthetic'])==0
    finally:seeing.close()
    devices=ReplayDevices(out,camera=False);devices.epoch=0.;frame=next(iter(ReplaySource(out)));assert devices.identity()['camera'] is None and frame.rgb is not None
    kinds=[kind for _,kind,_ in devices._events(frame,0.,{'imu':-np.inf,'imu_first':None,'imu_count':0,'camera':-np.inf,'frame_shift':0})];assert 'camera' not in kinds and len(kinds)>2
    with pytest.raises(ValueError):ReplayDevices(out,calibration={'measured':True},camera=False)


def test_a_stand_in_computer_from_the_sensors_packets_to_sweeps_on_the_laptop(tmp_path):
    """The printed command (with this test's interpreter, ports, addresses and key) on a Python without OpenCV, torch or the maker's library; a stand-in L2 sends the packets."""
    import os,shlex,socket,subprocess,threading
    from pathlib import Path
    from tests.test_l2_packets import imu_packet,point_packet
    r,out=rigs.make(tmp_path,rigs.FakeRunner(),pi=None);r.use('127.0.0.1');words=next(line for line in reversed(out) if 'capture_node' in line).split()
    key=tmp_path/'node.key';key.write_text(KEY.hex());key.chmod(0o600);root=Path(capture_node.__file__).parents[1];ports=[]
    for kind in (socket.SOCK_STREAM,socket.SOCK_DGRAM):
        with socket.socket(socket.AF_INET,kind) as s:s.bind(('127.0.0.1',0));ports.append(s.getsockname()[1])
    profile=tmp_path/'stand_in.yaml';profile.write_text(f"extends: {(root/words[words.index('--config')+1]).as_posix()}\nlive:\n  host_ip: 127.0.0.1\n  lidar_ip: 127.0.0.1\n  host_port: {ports[1]}\n")
    words[words.index('--config')+1]=str(profile);bare=tmp_path/'bare';bare.mkdir()
    for name in ('cv2','torch','open3d','scipy','lab_sensors_native','pyorbbecsdk'):(bare/f'{name}.py').write_text('raise ImportError("not on the stand-in computer")')
    done=threading.Event()
    def sensor():
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            start=time.monotonic();line=imu=0;to=('127.0.0.1',ports[1])
            while not done.wait(.002):
                now=time.monotonic()-start
                try:
                    while imu*.004<=now:s.sendto(imu_packet(imu,50.+imu*.004),to);imu+=1
                    while (line+1)*.00232<=now:s.sendto(point_packet(line,50.+line*.00232,np.full(300,2000),np.full(300,9)),to);line+=1
                except OSError:pass  # nobody listens yet
    thread=threading.Thread(target=sensor,daemon=True);log=open(tmp_path/'log','w')
    node=subprocess.Popen([sys.executable,*words[1:],'--key-file',str(key),'--port',str(ports[0])],cwd=root,stdout=log,stderr=log,env={**os.environ,'PYTHONPATH':str(bare)})
    src=None
    try:
        from tools.rig import node_identity
        for _ in range(60):
            time.sleep(.25)
            try:devices=node_identity('127.0.0.1',ports[0],key)['devices'];break
            except OSError:assert node.poll() is None,(tmp_path/'log').read_text()
        assert devices['camera'] is None and devices['bringup'] and 'own packet reader' in devices['lidar']['reader'];thread.start()
        src=RemoteSensorSource({'capture_host':'127.0.0.1','capture_port':ports[0],'capture_bringup':True,'lidar_clock_scale':1.},key=KEY);frames=[next(src) for _ in range(10)]
        assert all(len(f.lidar_points)==5400 and f.rgb is None and len(f.imu_samples)>=8 for f in frames)
    finally:
        if src is not None:src.close()
        node.kill();node.wait();done.set();log.close()
