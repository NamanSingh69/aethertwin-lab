"""Turn the capture node's second copy of the raw data (--spool) into a normal recording, on the laptop.

    python tools/recover_spool.py D:/aethertwin/spool_copy --output D:/aethertwin/rec/push_recovered \
        --config config/profiles/hotspot.yaml --motion mobile

The messages go through the receiver's own decoding, sweep assembly and synchronisation (ingestion/remote_source.py),
so the output is read by tools/recording_qa.py and build-twin like any recording, and its metadata says it was recovered
from the Pi copy. Times are the node's monotonic clock: there was no ping exchange to map them onto this laptop's.
Use the same --config (and calibration file) as for recording. Loopback tested only; never used on the rig.
Exit 0 recovered, 1 nothing usable or stopped by an error, 2 refused.
"""
from __future__ import annotations
import argparse,json,sys
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from ingestion import raw_transport as rt
from ingestion.remote_source import ClockJump,RawSensorClient,RemoteL2Reader,RemoteSensorSource
from ingestion.spool import read_records,spool_files


class EndOfSpool(Exception):pass


class SpoolReader(RemoteL2Reader):
    feed=None  # reads one message of the copy into the receiver; False at its end
    def poll(self):
        while not self.depth():
            if not self.feed():raise EndOfSpool
        return super().poll()


class SpoolSource(RemoteSensorSource):
    """The live receiver with the files of the copy in place of the network."""
    reader_class=SpoolReader
    def __init__(self,config,records,identity,root=ROOT):
        self.records=records;self.node_identity=identity
        super().__init__({**config,'capture_lidar_timeout_seconds':1e9},root,key=b'')
    def _connect(self,config,data,root,key):
        self.client=RawSensorClient('pi-copy',0,key,**self._client_options(config,data))
        self._verify(self.node_identity);clock=rt.PeerClock();clock.add(0.,0.,0.,0.);clock.anchor(0.)  # node time is kept as it is
        self.client.clock=clock;self.client.identity=self.node_identity;self.reader.feed=self._feed
        self.client.new_segment('recovered from the Pi copy')
    def _feed(self):
        record=next(self.records,None)
        if record is None:return False
        kind,meta,payload=record;client=self.client
        try:
            if kind==rt.IMU:client._imu(meta,payload,float(np.frombuffer(payload,'<f8').reshape(-1,rt.IMU_COLUMNS)[-1,1]))
            elif kind==rt.CLOUD:client._cloud(meta,payload,float(meta['capture_mono'])+float(meta['duration']))
            elif kind==rt.CAMERA:client._camera(meta,payload,float(meta['capture_mono']))
        except ClockJump as error:client.new_segment(str(error))
        except rt.TransportError as error:
            if client.counts['camera_profile_rejected']:raise  # the wrong --config: every frame would be refused
            client.counts['protocol_errors']+=1;client.new_segment(str(error))
        return True
    def __next__(self):
        try:return super().__next__()
        except EndOfSpool:
            # The last records read may have completed a sweep that was waiting for its image or IMU.
            with self.lock:result=self.sync.synchronize() if self.sync_segment==self.consumer_segment else None
            if result is None:raise StopIteration from None
            return self._finish(result)
    def _finish(self,result):
        frame=super()._finish(result)
        # The live link figures (ages, latency, bandwidth) mean nothing here.
        return replace(frame,diagnostics={**frame.diagnostics,'recovered_from_pi_copy':True,
                                          'raw_transport':{'recovered_from_pi_copy':True,'segment':self.consumer_segment}})


def records_of(files,problems):
    for path in files:yield from read_records(path,problems)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('spool',type=Path,help='Folder copied from the node')
    p.add_argument('--output',type=Path,required=True,help='New recording directory')
    p.add_argument('--config',type=Path,default=ROOT/'config/system_config.yaml')
    p.add_argument('--motion',choices=['stationary','mobile'],required=True,help='As it was recorded: the build depends on it')
    p.add_argument('--session',help='Which node run, when the folder holds several')
    p.add_argument('--bringup',action='store_true',help='No calibration (implied when the node ran --bringup)')
    p.add_argument('--allow-synthetic',action='store_true',help='Accept a --synthetic node (rehearsals only)')
    p.add_argument('--max-gap',type=float,default=120.,help='As in record_raw.py: a stopped stream starts a new segment (0: only report it)')
    args=p.parse_args(argv)
    from core.configuration import load_config
    from ingestion.recorder_replayer import FrameRecorder
    sessions=spool_files(args.spool);chosen=[s for s in sessions if s.startswith(args.session or '')]
    if len(chosen)!=1:
        print(f'{args.spool}: {len(sessions)} node run(s) in the folder; choose one with --session'+('' if sessions else ' (no spool files)'))
        for session,files in sessions.items():print(f'  {session}: {len(files)} file(s), {sum(f.stat().st_size for f in files)/1024**2:.1f} MB')
        return 2
    session=chosen[0];files=sessions[session]
    identity=next((meta for path in files for kind,meta,_ in read_records(path,[]) if kind==rt.IDENTITY),None)
    if identity is None:print('No readable node identity in these files: nothing to recover');return 2
    if args.output.exists() and any(args.output.iterdir()):print(f'{args.output} exists and is not empty; choose a new directory');return 2
    config=load_config(args.config);live=dict(config['live']);devices=identity.get('devices') or {};problems=[]
    live['capture_max_stream_gap_seconds']=args.max_gap;bringup=bool(args.bringup or devices.get('bringup'))
    live['capture_bringup']=bringup
    if args.allow_synthetic:live['allow_synthetic_capture']=True
    try:source=SpoolSource(live,records_of(files,problems),identity)
    except (OSError,ValueError,KeyError) as error:print(f'Cannot recover: {error}');return 2
    options=config.get('recording',{});synthetic=bool(devices.get('synthetic'))
    label='RECOVERED from the Pi copy (capture node spool); '+('SYNTHETIC node (rehearsal), not a hardware result' if synthetic else 'real devices')
    metadata={'motion_mode':args.motion,'recording_policy':'synchronized_raw_frames','source':'pi_capture_node_spool','recovered_from_pi_copy':True,
              'label':label,'clock':'capture node monotonic seconds, not mapped to the processing host',
              'calibration':'none (bring-up)' if bringup else live.get('calibration'),
              'node_identity':{k:identity.get(k) for k in ('host','node_session','node_version','boot_id','platform','devices','codecs','calibration')}}
    recorder=FrameRecorder(args.output,chunk_size=options.get('chunk_frames',4),max_buffer_bytes=options.get('chunk_bytes',64*1024**2),
                           metadata=metadata,compression_level=options.get('compression_level',1))
    frames=0;error=None
    try:
        for frame in source:recorder.write(frame);frames+=1
    except Exception as exc:error=f'{type(exc).__name__}: {exc}'
    finally:
        counts=dict(source.client.counts);gaps=list(source.client.stream_gaps);source.close()
        try:recorder.close()
        except Exception as exc:error=error or f'recorder: {exc}'
    if error is None and not frames:error='no synchronized frame could be recovered'
    numbers=[int(path.stem.rsplit('-',1)[1]) for path in files]
    status={'schema_version':1,'written_frames':recorder.count,'dropped_frames':0,'complete':error is None,'error':error}
    report={'schema_version':1,'kind':'recovered_capture','date_utc':datetime.now(timezone.utc).isoformat(),'label':label,
            'recovered_from_pi_copy':True,'bringup_uncalibrated':bringup,'motion':args.motion,'frames':frames,'error':error,
            'stream_gaps':gaps,'recorder':status,'transport':{**counts,'recovered_from_pi_copy':True},
            'spool':{'session':session,'files':len(files),'missing_files':max(numbers)+1-len(numbers),'problems':problems}}
    (args.output/'recording_status.json').write_text(json.dumps(status,indent=2),encoding='utf-8')
    (args.output/'capture_report.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
    print(json.dumps({'label':label,'frames':frames,'segments':counts['segments'],'error':error,**report['spool']}))
    return 0 if error is None else 1


if __name__=='__main__':sys.exit(main())
