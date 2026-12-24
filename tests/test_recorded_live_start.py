"""A live start with --record: the source is open while the twin is copied, then reading starts. Frames must flow and
what piled up during the copy must not be shown or recorded as live (real transport and acquisition, loopback)."""
import time

import core.bounded_acquisition as ba
import core.recording
import ingestion.live_source as ls
from ingestion import raw_transport as rt
from ingestion.capture_node import CaptureServer,SyntheticDevices
from test_source_selection import rig,select,Source,Closable  # noqa: F401  (rig is a fixture)

REAL_BUFFERED,REAL_OPEN=ba.BufferedAcquisition,ls.open_live_source
COPY_SECONDS=3.


class Recorder(Closable):
    def __init__(self):super().__init__();self.times=[]
    def write(self,frame):self.times.append(frame.timestamp);return True


def test_frames_flow_and_none_is_stale_after_a_slow_twin_copy_at_30_images_a_second(rig,monkeypatch,tmp_path):
    monkeypatch.setattr(ba,'BufferedAcquisition',REAL_BUFFERED);monkeypatch.setattr(ls,'open_live_source',REAL_OPEN)
    recorder=Recorder();copied=[]
    def slow_copy(*a,**k):time.sleep(COPY_SECONDS);copied.append(rt.host_monotonic());return recorder
    monkeypatch.setattr(core.recording,'start_raw_recording',slow_copy)
    key=bytes(range(32));key_file=tmp_path/'node.key';key_file.write_text(key.hex()+'\n');key_file.chmod(0o600)
    server=CaptureServer(SyntheticDevices(seed=1,width=160,height=100,points=300,imu_hz=250,lidar_hz=12,camera_fps=30),key,
                         bind='127.0.0.1',port=0,allowed_peers=['127.0.0.1']).start()
    r=rig.make('sim',Source('sim'),record=True)
    r.original_config={'planning':{},'simulation':{},'mapping':{},'live':{'source':'remote','capture_host':'127.0.0.1',
        'capture_port':server.address[1],'capture_key_file':str(key_file),'capture_bringup':True,'allow_synthetic_capture':True,
        'camera_width':160,'camera_height':100}}
    try:
        select(r,'live')
        ages=[]
        for _ in range(15):frame=next(r.iterator);ages.append(rt.host_monotonic()-frame.timestamp)
        assert max(ages)<1.5,ages
        assert recorder.times and min(recorder.times)>copied[0]-1.
    finally:
        if r.source is not None:r.source.close()
        server.close()
