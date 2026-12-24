"""The raw-sensor receiver is bounded in bytes too, and refuses camera frames of another profile before decoding."""
from types import SimpleNamespace
import numpy as np
import pytest

from ingestion import raw_transport as rt
from ingestion import remote_source as rs


def packet(size):return {'type':'cloud','points':np.zeros(size,np.uint8)}


def test_the_receiver_queue_is_bounded_by_bytes_as_well_as_by_count():
    reader=rs.RemoteL2Reader(capacity=100,capacity_bytes=3000)
    assert reader.push(0,packet(1000)) and reader.push(0,packet(1000))
    assert not reader.push(0,packet(1000)) and reader.depth()==2 and 2000<=reader.bytes()<=3000
    assert reader.poll() and reader.push(0,packet(1000))                  # polling frees the bytes
    assert reader.clear()==2 and reader.bytes()==0
    count=rs.RemoteL2Reader(capacity=1,capacity_bytes=10**6)
    assert count.push(0,packet(1)) and not count.push(0,packet(1))        # the count limit still holds


def client(on_packet=lambda segment,p:True,**kwargs):
    return rs.RawSensorClient('127.0.0.1',1,bytes(32),on_packet=on_packet,on_camera=lambda *a:None,
                              on_segment=lambda *a:None,verify_identity=lambda identity:None,**kwargs)


def test_a_packet_that_fits_not_even_an_empty_queue_is_counted_as_dropped():
    c=client(on_packet=lambda segment,p:False);c._deliver(packet(1))
    assert c.status()['receiver_overflows']==1 and c.status()['receiver_dropped_packets']==1


@pytest.mark.parametrize('stream',['depth','color'])
def test_a_camera_frame_of_another_profile_is_refused_at_its_first_fragment(stream,monkeypatch):
    monkeypatch.setattr(rt,'decode_depth',lambda *a:pytest.fail('decoded'))
    c=client(camera_size=(640,400))
    meta={'index':0,'count':2,'seq':1,'bytes':10_000_000,'depth':{'shape':[400,640]},'color':{'shape':[400,640]}}
    meta[stream]={'shape':[4000,6400]}
    with pytest.raises(rt.TransportError,match='configured camera profile'):c._camera(meta,b'x'*100,0.)
    assert c.fragment is None and c.status()['camera_profile_rejected']==1
    ok=dict(meta,depth={'shape':[400,640]},color={'shape':[400,640,3]});c._camera(ok,b'x'*100,0.)
    assert c.fragment is not None


def test_the_expected_frame_size_comes_from_the_calibration_or_else_the_profile():
    profile={'camera_width':1280,'camera_height':800}
    assert rs.expected_camera_size(profile,{'image_size':[640,400]})==(640,400)
    assert rs.expected_camera_size(profile,{})==(1280,800)
    assert rs.expected_camera_size({**profile,'camera_color_width':640,'camera_color_height':400},{})==(640,400)
    assert rs.expected_camera_size({},{}) is None


def test_bring_up_keeps_streaming_when_the_node_sends_another_camera_size():
    """LiDAR-only / bring-up: the camera is not fused, so a size mismatch is reported, not fatal (loopback, end to end)."""
    from ingestion.capture_node import CaptureServer,SyntheticDevices
    key=bytes(range(32))
    server=CaptureServer(SyntheticDevices(seed=1,width=160,height=100,points=300),key,bind='127.0.0.1',port=0,allowed_peers=['127.0.0.1']).start()
    src=None
    try:
        src=rs.RemoteSensorSource({'capture_host':'127.0.0.1','capture_port':server.address[1],'capture_bringup':True,
                                   'allow_synthetic_capture':True,'camera_width':640,'camera_height':400},key=key)
        frames=[next(src) for _ in range(10)]
        status=frames[-1].diagnostics['raw_transport']
        assert status['connections']==1 and status['camera_profile_rejected']==0 and status['camera_profile_mismatch']>=10
        assert '160x100' in status['camera_profile_warning'] and '640x400' in status['camera_profile_warning']
        assert all(f.calibration is None and len(f.lidar_points) for f in frames)
    finally:
        if src is not None:src.close()
        server.close()


@pytest.mark.parametrize('change',[{'depth':{'shape':[4000,6400]}},{'color':{'shape':[0,640]}},{'bytes':40*1024*1024}])
def test_bring_up_still_refuses_absurd_declared_sizes_before_buffering(change):
    c=client(camera_size=(640,400),camera_strict=False)
    meta={'index':0,'count':2,'seq':1,'bytes':1_000_000,'depth':{'shape':[400,640]},'color':{'shape':[400,640]},**change}
    with pytest.raises(rt.TransportError):c._camera(meta,b'x'*100,0.)
    assert c.fragment is None


@pytest.mark.parametrize('damage',[lambda m:m.pop('color'),lambda m:m.pop('depth'),lambda m:m.update(depth=None),lambda m:m['color'].update(shape='x'),lambda m:m['depth'].update(shape=[None,3])])
def test_a_malformed_camera_header_is_a_protocol_error_not_a_crash(damage):
    client=object.__new__(rs.RawSensorClient);client.camera_size=(160,100);client.camera_strict=False;client.camera_warning=None;client.fragment=None
    client.counts={'camera_profile_rejected':0,'camera_profile_mismatch':0,'camera_incomplete':0}
    meta={'index':0,'count':1,'seq':1,'bytes':10,'depth':{'shape':[100,160]},'color':{'shape':[100,160]}};damage(meta)
    with pytest.raises(rt.TransportError):client._camera(meta,b'x'*10,0.)
