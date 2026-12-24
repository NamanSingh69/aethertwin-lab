"""The optional second copy of the raw data on the capture node (--spool) and its recovery into a recording.
Loopback with the labelled synthetic node only; never run on a Pi or with the sensors."""
import errno,json,threading,time
from pathlib import Path
import numpy as np
import pytest
import yaml

from core.configuration import load_config
from ingestion import capture_node as cn
from ingestion.recorder_replayer import ReplaySource
from ingestion.spool import Spool,read_records,spool_files
from ingestion import raw_transport as rt
from tests.test_raw_transport import KEY,W,H,calibration,node,source,wait_for  # noqa: F401 (fixture)
from tools import recording_qa,recover_spool

ROOT=Path(__file__).resolve().parents[1]


def make_spool(directory,**options):return Spool(directory,**{'min_free_bytes':0,**options})


def profile(tmp_path,calibration):
    config=load_config(str(ROOT/'config/system_config.yaml'));config['live'].update(calibration=str(calibration),camera_width=W,camera_height=H)
    path=tmp_path/'lab.yaml';path.write_text(yaml.safe_dump(config));return path


def recover(tmp_path,calibration,*extra,name='recovered'):
    out=tmp_path/name
    code=recover_spool.main([str(tmp_path/'spool'),'--output',str(out),'--config',str(profile(tmp_path,calibration)),'--motion','stationary','--allow-synthetic',*extra])
    return code,out


def replayed(out):
    replay=ReplaySource(out)
    try:return list(replay)
    finally:replay.close()


def record_over_loopback(tmp_path,calibration,count=25,after=0.):
    """What the receiver got from a node that also spools; `after` keeps the node running once the host has gone."""
    spool=make_spool(tmp_path/'spool');server,_=node(spool=spool);src=source(server,calibration)
    try:
        live=[next(src) for _ in range(count)];src.close()
        if after:time.sleep(after)
    finally:src.close();server.close()
    return live,spool


def test_the_recovered_recording_matches_what_the_receiver_recorded(tmp_path,calibration):
    live,spool=record_over_loopback(tmp_path,calibration)
    assert spool.status()['written']>0 and not any(v for k,v in spool.status().items() if k.startswith('dropped'))
    code,out=recover(tmp_path,calibration);assert code==0
    frames={f.frame_id:f for f in replayed(out)};both=[f for f in live if f.frame_id in frames];assert len(both)==len(live)  # the last one too
    offsets=[]
    for f in both:
        g=frames[f.frame_id];offsets.append(f.timestamp-g.timestamp)
        assert np.array_equal(f.lidar_points,g.lidar_points) and np.array_equal(f.depth,g.depth) and np.array_equal(f.rgb,g.rgb)
        assert f.raw_timestamps['camera_device_us']==g.raw_timestamps['camera_device_us'] and f.sweep_duration==pytest.approx(g.sweep_duration,abs=1e-6)
        # The IMU inside the sweep is the same. Samples on its edges and after it depend on rounding and arrival order, live too.
        a,b=(np.array([s.gyro for s in x.imu_samples if .001<s.timestamp-x.timestamp<x.sweep_duration-.001]) for x in (f,g))
        assert len(a)>=15 and np.array_equal(a,b) and all(x.imu_samples[-1].timestamp>=x.timestamp+x.sweep_duration-1e-6 for x in (f,g))
        assert g.calibration.calibration_id=='loopback-test' and g.diagnostics['recovered_from_pi_copy']
    assert np.std(offsets)<.002  # one clock: the node's, without the host mapping
    manifest=json.loads((out/'manifest.json').read_text());report=json.loads((out/'capture_report.json').read_text())
    assert manifest['metadata']['recovered_from_pi_copy'] and manifest['metadata']['motion_mode']=='stationary'
    assert 'RECOVERED from the Pi copy' in report['label'] and 'SYNTHETIC' in report['label'] and report['transport']['imu_sequence_breaks']==0
    recording_qa.main([str(out),'--purpose','stationary','--json',str(tmp_path/'qa.json')])
    checks={c['check']:c['status'] for c in json.loads((tmp_path/'qa.json').read_text())['checks']}
    assert 'recording readable' not in checks and 'recorder complete' not in checks and 'capture error' not in checks and 'capture report' not in checks
    for path in (tmp_path/'spool').iterdir():
        data=path.read_bytes();assert KEY not in data and KEY.hex().encode() not in data


def test_the_copy_goes_on_after_the_host_is_gone(tmp_path,calibration):
    live,_=record_over_loopback(tmp_path,calibration,count=8,after=1.5)
    code,out=recover(tmp_path,calibration);frames=replayed(out)
    assert code==0 and len(frames)>=len(live)+8 and max(f.frame_id for f in frames)>max(f.frame_id for f in live)+8


def test_a_cut_off_last_record_still_gives_the_earlier_frames(tmp_path,calibration,capsys):
    record_over_loopback(tmp_path,calibration,count=15)
    (files,)=spool_files(tmp_path/'spool').values();whole=list(read_records(files[-1],[]))
    code,out=recover(tmp_path,calibration,name='whole');total=len(replayed(out));assert code==0
    data=files[-1].read_bytes();files[-1].write_bytes(data[:int(len(data)*.7)])
    problems=[];cut=list(read_records(files[-1],problems));assert 0<len(cut)<len(whole) and 'cut off' in problems[0]
    code,out=recover(tmp_path,calibration,name='cut');frames=replayed(out);assert code==0 and 5<=len(frames)<total
    assert 'cut off' in json.loads((out/'capture_report.json').read_text())['spool']['problems'][0]
    damaged=bytearray(data);damaged[len(damaged)//2]^=1;files[-1].write_bytes(damaged)
    problems=[];assert 0<len(list(read_records(files[-1],problems)))<len(whole) and 'damaged' in problems[0]


@pytest.mark.parametrize('trouble',['slow','full','error'])
def test_a_slow_full_or_failing_card_drops_copy_data_and_leaves_the_stream_alone(tmp_path,calibration,trouble):
    spool=make_spool(tmp_path/'spool',queue_bytes=64*1024,**({'free_bytes':lambda:0,'min_free_bytes':1} if trouble=='full' else {}))
    write=spool._write
    def slow(data):time.sleep(.5);write(data)
    def error(data):raise OSError(errno.ENOSPC,'No space left on device')
    if trouble!='full':spool._write={'slow':slow,'error':error}[trouble]
    server,_=node(spool=spool);src=source(server,calibration)
    try:
        frames=[next(src) for _ in range(30)];status=src.status();here=server.status()['outbox']
    finally:src.close();server.close()
    assert len(frames)==30 and status['segment']==1 and status['imu_sequence_breaks']==0 and status['cloud_missing']==0
    assert np.max(np.diff([f.frame_id for f in frames]))==1 and here['clouds_dropped']==0 and here['imu_dropped']==0
    dropped={k:v for k,v in here['spool'].items() if k.startswith('dropped') and v}
    assert dropped and {'slow':'dropped_queue_full','full':'dropped_low_disk','error':'dropped_write_error'}[trouble] in dropped


def test_the_device_side_never_waits_for_the_card(tmp_path):
    spool=make_spool(tmp_path/'spool',queue_bytes=1024**2);release=threading.Event();write=spool._write
    def stuck(data):release.wait(30);write(data)
    spool._write=stuck;spool.start({'protocol':rt.PROTOCOL},'a'*32)
    try:
        started=time.monotonic();points=np.zeros((1000,6),np.float32)
        for i in range(2000):spool.imu(i+1,np.zeros(8));spool.cloud({'seq':i},points)
        assert time.monotonic()-started<2. and spool.status()['queued_bytes']<=1024**2 and spool.status()['dropped_queue_full']>0
    finally:release.set();spool.close()


def test_the_cap_removes_the_oldest_files_of_this_run_only(tmp_path):
    folder=tmp_path/'spool';folder.mkdir();earlier=folder/'spool-000000000000-000000.atsp';earlier.write_bytes(b'x'*100_000)
    spool=make_spool(folder,max_bytes=500_000,file_bytes=100_000);spool.start({'protocol':rt.PROTOCOL},'b'*32);points=np.zeros((1000,6),np.float32)
    for i in range(100):
        spool.cloud({'seq':i},points);assert wait_for(lambda:spool.status()['queued_bytes']==0)
    spool.close()
    assert earlier.exists() and sum(p.stat().st_size for p in folder.iterdir())<=500_000 and spool.status()['rotated_files']>0
    seqs=[meta['seq'] for path in spool_files(folder)['b'*12] for kind,meta,_ in read_records(path,[]) if kind==rt.CLOUD]
    assert seqs[-1]==99 and seqs[0]>0 and seqs==list(range(seqs[0],100))


def test_a_folder_already_at_the_cap_takes_nothing_and_removes_nothing(tmp_path):
    folder=tmp_path/'spool';folder.mkdir();earlier=folder/'spool-000000000000-000000.atsp';earlier.write_bytes(b'x'*300_000)
    spool=make_spool(folder,max_bytes=300_000);spool.start({'protocol':rt.PROTOCOL},'c'*32);spool.cloud({'seq':1},np.zeros((10,6),np.float32));spool.close()
    assert earlier.stat().st_size==300_000 and spool.status()['dropped_cap']==1 and spool.status()['written']==0


def test_an_unusable_folder_is_counted_not_raised(tmp_path):
    blocker=tmp_path/'file';blocker.write_text('x')
    spool=make_spool(blocker/'spool');spool.start({'protocol':rt.PROTOCOL},'d'*32);spool.imu(1,np.zeros(8));spool.close()
    assert spool.status()['dropped_write_error']==1 and spool.status()['last_error']


def test_several_node_runs_are_listed_not_mixed(tmp_path,calibration,capsys):
    for session in ('a','b'):
        spool=make_spool(tmp_path/'spool');spool.start({'protocol':rt.PROTOCOL},session*32);spool.imu(1,np.zeros(8));spool.close()
    code,out=recover(tmp_path,calibration);text=capsys.readouterr().out
    assert code==2 and 'a'*12 in text and 'b'*12 in text and '--session' in text and not out.exists()
    assert recover(tmp_path,calibration,'--session','zz')[0]==2


def test_the_copy_is_off_unless_asked_for(tmp_path,monkeypatch):
    server,_=node()
    try:assert server.spool is None and 'spool' not in server.status()['outbox']
    finally:server.close()
    for path in [*(ROOT/'config').rglob('*.yaml'),*(ROOT/'deployment').rglob('*.service'),*(ROOT/'deployment').rglob('*.sh')]:
        assert '--spool' not in path.read_text(encoding='utf-8',errors='replace') and 'spool:' not in path.read_text(encoding='utf-8',errors='replace')
    made=[];monkeypatch.setattr(cn,'CaptureServer',lambda *a,**k:made.append(k) or (_ for _ in ()).throw(SystemExit(0)))
    key=tmp_path/'node.key';key.write_text(KEY.hex());key.chmod(0o600)
    for extra in ([],['--spool',str(tmp_path/'spool')]):
        with pytest.raises(SystemExit):cn.main(['--config',str(tmp_path/'none.yaml'),'--synthetic','--bind','127.0.0.1','--key-file',str(key),*extra])
    assert made[0]['spool'] is None
    assert made[1]['spool'].max_bytes==8*1024**3 and made[1]['spool'].min_free_bytes==4*1024**3
