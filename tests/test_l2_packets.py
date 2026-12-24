"""ingestion/l2_packets.py against packets built here from the maker's published layout (unitree_lidar_protocol.h) and an
independent, plain-loop copy of its conversion (parseFromPacketToPointCloud). SYNTHETIC: no L2 has been read with it."""
import math,socket,struct,time,zlib
import numpy as np
import pytest
from ingestion.l2_packets import L2PacketReader,parse_datagram

PARAM=dict(a=.045,b=.011,theta=.02,alpha=-.03,beta=.012,xi=.41,range_bias=-3.,range_scale=.001)


def packet(kind,body,crc='body',damage=False):
    header=b'\x55\xaa\x05\x0a'+struct.pack('<II',kind,len(body)+24);value=zlib.crc32(body if crc=='body' else header+body)
    return header+body+struct.pack('<II2s2s',value^(1 if damage else 0),0,b'\0\0',b'\x00\xff')


def point_packet(seq,stamp,ranges,intensity,theta0=.3,step=7.7e-6,**kw):
    p=PARAM;n=len(ranges)
    body=struct.pack('<IIII',seq,1020,int(stamp),int(round((stamp%1)*1e9)))+struct.pack('<IIfffffff',11,12,.5,0.,0.,41.25,0.,0.,float('nan'))
    body+=struct.pack('<8f',p['a'],p['b'],p['theta'],p['alpha'],p['beta'],p['xi'],p['range_bias'],p['range_scale'])
    body+=struct.pack('<8fI',theta0,1e-4,.0023,.05,30.,-1.5,.0104,step,n)
    body+=np.r_[ranges,np.zeros(300-n)].astype('<u2').tobytes()+np.r_[intensity,np.zeros(300-n)].astype('u1').tobytes()
    assert len(body)==1020;return packet(102,body,**kw)


def imu_packet(seq,stamp,gyro=(.1,.2,.3),accel=(0.,0.,9.8),**kw):
    return packet(104,struct.pack('<IIII',seq,56,int(stamp),int(round((stamp%1)*1e9)))+struct.pack('<4f3f3f',1,0,0,0,*gyro,*accel),**kw)


def by_hand(ranges,intensity,theta0=.3,step=7.7e-6):
    p=PARAM;sb,cb,sx,cx=math.sin(p['beta']),math.cos(p['beta']),math.sin(p['xi']),math.cos(p['xi']);out=[]
    for j,r in enumerate(ranges):
        r=float(r);
        if r<1:continue
        d=p['range_scale']*(r+p['range_bias'])
        if not .1<=d<=30:continue
        al=-1.5+p['alpha']+j*.0104;th=theta0+p['theta']+j*1e-4
        A=(-cb*sx+sb*cx*math.sin(al))*d+p['b'];B=math.cos(al)*cx*d;C=(sb*sx+cb*cx*math.sin(al))*d
        out.append((math.cos(th)*A-math.sin(th)*B,math.sin(th)*A+math.cos(th)*B,C+p['a'],intensity[j],j*step))
    return np.array(out)


def test_points_equal_the_published_conversion():
    rng=np.random.default_rng(1);ranges=rng.integers(0,31000,300);ranges[:5]=0;intensity=rng.integers(0,255,300)
    kind,data=parse_datagram(point_packet(4,12.5,ranges,intensity))[0];want=by_hand(ranges,intensity)
    assert kind=='points' and data['stamp']==12.5 and data['seq']==4 and data['points'].shape==(len(want),6)
    np.testing.assert_allclose(data['points'][:,:3],want[:,:3],atol=2e-5);np.testing.assert_array_equal(data['points'][:,3],want[:,3])
    np.testing.assert_allclose(data['points'][:,4],want[:,4],atol=1e-9)


class Wire:
    """A stand-in L2 on loopback."""
    def __init__(self,**kw):
        self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);self.sock.bind(('127.0.0.1',0))
        self.reader=L2PacketReader('127.0.0.1','127.0.0.1',self.sock.getsockname()[1],0,18,**kw);self.to=self.reader.address
    def send(self,*packets):
        for p in packets:self.sock.sendto(p,self.to)
    def poll(self,want=1,seconds=2.):
        out=[];end=time.monotonic()+seconds
        while time.monotonic()<end and len(out)<want:
            got=self.reader.poll()
            if got is not None:out.append(got)
        return out
    def close(self):self.reader.close();self.sock.close()


@pytest.fixture
def wire():
    w=Wire();yield w;w.close()


def sweep(first=0,start=100.,**kw):return [point_packet(first+i,start+i*300*7.7e-6,np.full(300,2000+i),np.full(300,9),**kw) for i in range(18)]


def test_eighteen_packets_make_one_sweep_with_times_from_the_first(wire):
    wire.send(imu_packet(0,99.9),*sweep());imu,cloud=wire.poll(2)
    assert imu['type']=='imu' and imu['timestamp']==pytest.approx(99.9) and np.allclose(imu['gyro'],[.1,.2,.3]) and np.allclose(imu['accel'],[0,0,9.8])
    assert cloud['type']=='cloud' and cloud['timestamp']==pytest.approx(100.) and cloud['points'].shape==(5400,6)
    health=wire.reader.status()['sensor'];assert health['up_period']==11 and health['apd_temperature']==41.25 and health['imu_temperature'] is None
    t=cloud['points'][:,4];assert (np.diff(t)>0).all() and cloud['duration']==pytest.approx(5399*7.7e-6,rel=1e-3)==pytest.approx(float(t[-1]))


@pytest.mark.parametrize('crc',['body','header'])
def test_either_reading_of_the_checksum_is_learned_and_damage_is_dropped(wire,crc):
    good=sweep(crc=crc);wire.send(*good[:9],point_packet(9,100.02,np.full(300,2000),np.full(300,9),crc=crc,damage=True),*good[9:])
    assert len(wire.poll(1))==1;s=wire.reader.status();assert s['checksum']==crc and s['damaged']==1 and s['sweeps']==1


def test_an_unknown_checksum_does_not_cost_the_recording(wire):
    """The header does not say which bytes the sum covers: a third reading must not silence the sensor on the day."""
    for k in range(4):wire.send(*sweep(18*k,100.+k*.05,damage=True));time.sleep(.02)
    assert wire.poll(2) and wire.reader.status()['checksum']=='not understood'


def test_lost_packets_and_strangers_are_counted_and_a_broken_sweep_is_not_joined(wire):
    a=sweep();stranger=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);stranger.bind(('127.0.0.2',0));stranger.sendto(imu_packet(0,1.),wire.to)
    wire.send(b'junk',*a[:5],*sweep(40,101.));got=wire.poll(1);stranger.close();s=wire.reader.status()
    assert len(got)==1 and got[0]['timestamp']==pytest.approx(101.) and len(got[0]['points'])==5400
    assert s['foreign']==1 and s['malformed']==1 and s['missing']==35


def test_one_counter_for_points_and_motion_data_is_understood_too(wire):
    """The header does not say whether each kind has its own counter."""
    seq=0
    for k in range(4):
        for i in range(18):
            wire.send(point_packet(seq,100.+k*.05+i*.0023,np.full(300,2000),np.full(300,9)),imu_packet(seq+1,100.+k*.05+i*.0023));seq+=2
    got=[g for g in wire.poll(75,1.5) if g['type']=='cloud'];s=wire.reader.status();assert len(got)>=3 and s['counter']=='shared' and s['missing']<=2
    lost=s['missing'];wire.send(*[point_packet(seq+7+i,101.+i*.0023,np.full(300,2000),np.full(300,9)) for i in range(18)]);wire.poll(2,.5);assert wire.reader.status()['missing']>=lost+7


def test_a_counter_that_never_fits_does_not_cost_the_recording(wire):
    for k in range(5):wire.send(*[point_packet(5,100.+k*.05+i*.0023,np.full(300,2000),np.full(300,9)) for i in range(18)]);time.sleep(.02)
    assert len(wire.poll(5,1.))==5 and wire.reader.status()['counter']=='not understood'


def test_a_restarted_sensor_is_counted(wire):
    wire.send(*sweep(500),*sweep(0,3.));assert len(wire.poll(2))==2 and wire.reader.status()['sensor_restarts']==1


def shared_stream(first,start,n=60,step=.0023):
    out=[]
    for i in range(n):out+=[imu_packet(first+2*i,start+i*step),point_packet(first+2*i+1,start+i*step,np.full(300,2000),np.full(300,9))]
    return out


@pytest.mark.parametrize('first,start,what',[(160,100.3,'missing'),(0,2.,'sensor_restarts')])
def test_with_one_counter_a_hole_that_begins_with_motion_data_is_seen_and_not_joined_over(wire,first,start,what):
    wire.send(*shared_stream(0,100.));wire.send(*shared_stream(first,start));clouds=[g for g in wire.poll(200,1.) if g['type']=='cloud'];s=wire.reader.status()
    assert s['counter']=='shared' and s[what]==(40 if what=='missing' else 1) and len(clouds)==6 and all(0<=g['points'][:,4].min() and g['duration']<.05 for g in clouds)


def test_a_repeated_packet_is_not_a_restart_and_spoils_one_sweep_at_most(wire):
    a=sweep();wire.send(*a[:3],a[2],*a[3:],*sweep(18,100.05));got=wire.poll(2,1.);s=wire.reader.status();assert s['sensor_restarts']==0 and s['out_of_order']>=1 and len(got)>=1 and all(g['duration']<.05 for g in got)


def test_a_network_error_is_a_silence_not_a_crash(wire):
    real=wire.reader.sock
    class Pulled:
        def recvfrom(self,n):raise OSError(10050,'network is down')
        def close(self):real.close()
    wire.reader.sock=Pulled();assert wire.reader.poll() is None and wire.reader.status()['socket_errors']==1


def test_values_that_are_not_numbers_never_reach_the_map(wire):
    wire.send(imu_packet(0,1.,gyro=(float('nan'),0,0)),imu_packet(1,1.1));got=wire.poll(1);assert got[0]['timestamp']==pytest.approx(1.1) and wire.reader.status()['malformed']==1


def test_the_driver_makes_frames_from_it():
    from ingestion.lidar_l2_driver import LidarL2Driver
    w=Wire()
    try:
        driver=LidarL2Driver(reader=w.reader,clock_offset=0.,timeout=3.)
        w.send(*[imu_packet(i,99.99+i*.004) for i in range(3)],*sweep(),*[imu_packet(i,100.002+(i-3)*.004) for i in range(3,30)]);frame=driver.next_frame()
        assert frame.lidar_points.shape==(5400,7) and frame.sweep_duration==pytest.approx(.0416,abs=.001) and len(frame.imu_samples)>5
    finally:w.close()
