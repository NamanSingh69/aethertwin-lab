"""Reads the Unitree L2's own UDP packets, on any computer, without the maker's Linux-only library.

A backup for a day without the Raspberry Pi: a Windows or Linux computer with a network port can then be the capture
node. Layout and conversion follow the maker's published headers (unilidar_sdk2, BSD-3-Clause:
unitree_lidar_protocol.h, unitree_lidar_utilities.h). It only listens: it never sends the sensor a command, so it cannot
change a setting, and the L2 must already be spinning and sending to this computer's address (as it does from power-on,
to 192.168.1.2:6201 in its delivered state).
NOT YET READ FROM A REAL L2: tested on packets built from the headers. The conversion to points agrees with what the
maker's library wrote in our own recording (tools/l2_geometry_check.py: 51,302 points, 99.99 % within 0.1 mm), and other
owners of the sensor report the same packet size and checksum.

Same contract as the native ``L2Reader``: ``poll()`` gives None, an 'imu' or a 'cloud' packet in device time.
"""
from __future__ import annotations
import socket,zlib
import numpy as np

HEAD=np.dtype([('magic','u1',4),('kind','<u4'),('size','<u4')]);TAIL=np.dtype([('crc','<u4'),('check','<u4'),('reserve','u1',2),('end','u1',2)])
INFO=[('seq','<u4'),('payload','<u4'),('sec','<u4'),('nsec','<u4')]
POINTS=np.dtype(INFO+[('up_period','<u4'),('down_period','<u4'),('health','<f4',7),('a','<f4'),('b','<f4'),('theta_bias','<f4'),('alpha_bias','<f4'),('beta','<f4'),('xi','<f4'),
    ('range_bias','<f4'),('range_scale','<f4'),('theta','<f4'),('theta_step','<f4'),('scan_period','<f4'),('range_min','<f4'),('range_max','<f4'),
    ('alpha','<f4'),('alpha_step','<f4'),('time_step','<f4'),('count','<u4'),('ranges','<u2',300),('intensity','u1',300)])
IMU=np.dtype(INFO+[('quaternion','<f4',4),('gyro','<f4',3),('accel','<f4',3)])
assert (HEAD.itemsize,TAIL.itemsize,POINTS.itemsize,IMU.itemsize)==(12,12,1020,56)  # by the field lists; the size comments in the header are out of date
MAGIC=b'\x55\xaa\x05\x0a';END=b'\x00\xff';KIND_POINTS=102;KIND_IMU=104;BODY={KIND_POINTS:POINTS,KIND_IMU:IMU}
# The sensor's own health, sent with every line of points (names as in the header, units not stated there): a silence can
# be read from its last values before and first values after.
HEALTH=('dirty_index','packet_lost_up','packet_lost_down','apd_temperature','apd_voltage','laser_voltage','imu_temperature')
RANGE=(.1,30.)  # metres, as native/bindings.cpp asks of the maker's library
LEARN=40        # packets after which a checksum that fits neither reading is no longer asked for


def _points(d):
    """One line of up to 300 points: x, y, z, intensity, seconds after the packet's stamp, ring (always 1)."""
    n=int(d['count'])
    if n>300:raise ValueError('more points than a packet holds')
    j=np.arange(n);raw=d['ranges'][:n].astype(float);r=float(d['range_scale'])*(raw+float(d['range_bias']))
    keep=(raw>=1)&(r>=max(float(d['range_min']),RANGE[0]))&(r<=min(float(d['range_max']),RANGE[1]));j=j[keep];r=r[keep]
    alpha=float(d['alpha'])+float(d['alpha_bias'])+j*float(d['alpha_step']);theta=float(d['theta'])+float(d['theta_bias'])+j*float(d['theta_step'])
    sb,cb,sx,cx=np.sin(d['beta']),np.cos(d['beta']),np.sin(d['xi']),np.cos(d['xi']);sa=np.sin(alpha)
    A=(-cb*sx+sb*cx*sa)*r+float(d['b']);B=np.cos(alpha)*cx*r;C=(sb*sx+cb*cx*sa)*r;c,s=np.cos(theta),np.sin(theta)
    out=np.c_[c*A-s*B,s*A+c*B,C+float(d['a']),d['intensity'][:n][keep],j*float(d['time_step']),np.ones(len(j))]
    if not np.isfinite(out).all():raise ValueError('values that are not numbers')
    return out


def parse_datagram(data):
    """[(kind, fields)] of the packets in one datagram; ValueError if it is not made of whole L2 packets. Other kinds are passed over."""
    out=[];at=0
    while at<len(data):
        if len(data)-at<HEAD.itemsize:raise ValueError('cut header')
        head=np.frombuffer(data,HEAD,1,at)[0];size=int(head['size']);kind=int(head['kind'])
        if head['magic'].tobytes()!=MAGIC or not HEAD.itemsize+TAIL.itemsize<=size<=len(data)-at:raise ValueError('not an L2 packet')
        tail=np.frombuffer(data,TAIL,1,at+size-TAIL.itemsize)[0]
        if tail['end'].tobytes()!=END:raise ValueError('no packet end')
        if kind in BODY:
            if size!=HEAD.itemsize+BODY[kind].itemsize+TAIL.itemsize:raise ValueError('wrong length for its kind')
            body=data[at+HEAD.itemsize:at+size-TAIL.itemsize];d=np.frombuffer(body,BODY[kind],1)[0];crc=int(tail['crc'])
            fits='body' if zlib.crc32(body)==crc else 'header' if zlib.crc32(data[at:at+size-TAIL.itemsize])==crc else None
            fields={'seq':int(d['seq']),'stamp':int(d['sec'])+1e-9*int(d['nsec']),'checksum':fits,'raw':d}
            if kind==KIND_POINTS:fields['points']=_points(d) if fits else None
            out.append(('points' if kind==KIND_POINTS else 'imu',fields))
        at+=size
    return out


class L2PacketReader:
    """``L2Reader`` in plain Python. Damaged packets are dropped; a sweep with a missing line is dropped, never joined."""
    def __init__(self,lidar_ip='192.168.1.62',local_ip='192.168.1.2',lidar_port=6101,local_port=6201,scan_lines=18):
        self.lidar_ip=str(lidar_ip);self.scan_lines=int(scan_lines);self.lines=[];self.first=None;self.expected=None;self.frame_id=0;self.ready=[];self.closed=False
        self.checksum=None;self.unfit=0;self.sensor={};self.last_seq=self.last_stamp=self.line_stamp=None;self.votes={'own':0,'shared':0,'neither':0}
        self.counts={'datagrams':0,'imu':0,'lines':0,'sweeps':0,'missing':0,'out_of_order':0,'sensor_restarts':0,'socket_errors':0,'damaged':0,'malformed':0,'foreign':0}
        self.sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,4*1024*1024);self.sock.bind((str(local_ip),int(local_port)));self.sock.setblocking(False)
        except OSError as exc:
            self.sock.close();raise RuntimeError(f'Cannot listen for the L2 on {local_ip}:{local_port} ({exc}). Give this computer\'s network port the fixed address {local_ip}, mask 255.255.255.0') from exc
        self.address=self.sock.getsockname()
    def _accept(self,fields):
        fits=fields['checksum']
        if fits:self.checksum=fits;self.unfit=0;return True
        self.unfit+=1
        if self.checksum in (None,'not understood') and self.unfit>=LEARN:self.checksum='not understood';return True
        self.counts['damaged']+=1;return False
    @property
    def counter(self):
        """Whether points have a counter of their own or share one with the motion data (the header does not say), learned from the packets."""
        v=self.votes
        if v['neither']>=LEARN and v['neither']>5*(v['own']+v['shared']):return 'not understood'  # then no line can be called missing
        return 'shared' if v['shared']>v['own'] else 'own' if v['own'] else None
    def _follow(self,seq,stamp,is_points):
        """Count what was lost or began again, from every packet; a sweep is only ever joined over an unbroken stretch of time."""
        if self.last_stamp is not None and stamp<self.last_stamp-1.:self.counts['sensor_restarts']+=1;self.expected=self.last_seq=None;self.lines=[]
        after=None if self.last_seq is None else (self.last_seq+1)&0xffffffff
        if is_points and self.expected is not None and after is not None:
            own,shared=seq==self.expected,seq==after
            if own!=shared:self.votes['own' if own else 'shared']+=1
            elif not own:self.votes['neither']+=1
        counter=self.counter;due=after if counter=='shared' else self.expected if is_points else None
        if due is not None and seq!=due and counter!='not understood':
            if seq>due:self.counts['missing']+=seq-due;self.lines=[]
            else:self.counts['out_of_order']+=1  # a repeated or late packet; the time stamps below decide about the sweep
        self.last_seq=seq;self.last_stamp=stamp
        if is_points:self.expected=(seq+1)&0xffffffff
    def _line(self,f):
        self.counts['lines']+=1;raw=f['raw']
        self.sensor={'up_period':int(raw['up_period']),'down_period':int(raw['down_period']),**{k:round(float(v),3) if np.isfinite(v) else None for k,v in zip(HEALTH,raw['health'])}}
        step=f['stamp']-self.line_stamp if self.lines else 0.
        if self.lines and not 0<step<1.5*300*float(raw['time_step']):self.lines=[]  # a hole, a repeat or a step back; real lines follow every 300 to 320 points
        self.line_stamp=f['stamp']
        if not self.lines:self.first=f['stamp']
        points=f['points'];points[:,4]+=f['stamp']-self.first;self.lines.append(points)
        if len(self.lines)<self.scan_lines:return
        points=np.concatenate(self.lines).astype(np.float32);self.lines=[];self.frame_id+=1;self.counts['sweeps']+=1
        self.ready.append({'type':'cloud','timestamp':self.first,'frame_id':self.frame_id,'duration':float(points[:,4].max()) if len(points) else 0.,'points':points})
    def poll(self):
        if self.closed:raise RuntimeError('L2 reader is closed')
        while not self.ready:
            try:data,peer=self.sock.recvfrom(65536)
            except (BlockingIOError,ConnectionResetError):return None  # Windows reports an earlier unreachable port this way
            except OSError:self.counts['socket_errors']+=1;return None  # cable or adapter pulled: a silence, which the node reports as one
            self.counts['datagrams']+=1
            if peer[0]!=self.lidar_ip:self.counts['foreign']+=1;continue
            try:
                for kind,f in parse_datagram(data):
                    if not self._accept(f):continue
                    self._follow(f['seq'],f['stamp'],kind=='points')
                    if kind=='points':
                        if f['points'] is None:f['points']=_points(f['raw'])
                        self._line(f);continue
                    gyro,accel=np.array(f['raw']['gyro']),np.array(f['raw']['accel'])
                    if not (np.isfinite(gyro).all() and np.isfinite(accel).all()):raise ValueError('values that are not numbers')
                    self.counts['imu']+=1;self.ready.append({'type':'imu','timestamp':f['stamp'],'gyro':gyro,'accel':accel})
            except ValueError:self.counts['malformed']+=1
        return self.ready.pop(0)
    def status(self):return {**self.counts,'checksum':self.checksum,'counter':self.counter,'sensor':self.sensor}
    def close(self):
        if not self.closed:self.closed=True;self.sock.close()
