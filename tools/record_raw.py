"""Record raw synchronised frames from the Pi capture node, without the processing pipeline.

Use it for the transport evidence recordings (1- and 10-minute, stationary and moving) and, with
--bringup, for calibration-target captures before any calibration exists. It writes a normal
recording (replayable with ReplaySource) plus capture_report.json with the transport counters,
the node identity and this host's environment. A recording that could not keep up is marked
incomplete (recording_status.json) and the tool exits non-zero; frames are never invented.
While it records it says on a timer, not per frame, when a stream has gone silent, when the cart turns too fast and, for
--motion mobile, when to hold still. A stream that stops is waited out for --max-gap seconds and listed in the report.
On Windows a mobile recording also says these cues aloud (tools/speak.py); --quiet turns the voice off.

    python tools/record_raw.py --output D:/aethertwin/rec/stationary_60s --duration 60 --motion stationary
    python tools/record_raw.py --output D:/aethertwin/rec/calib_targets --duration 300 --bringup
"""
from __future__ import annotations
import argparse,json,os,platform,sys,threading,time
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools import speak as speech


class Coach:
    """What the person pushing the cart needs to hear. Fed by the recording loop, read by a timer thread."""
    SILENT_S=1.;REPEAT_S=2.
    def __init__(self,motion,duration,hold=10.,turn_limit=60.):
        self.mobile=motion=='mobile' and duration>=3*hold;self.duration=duration;self.hold=hold;self.turn_limit=turn_limit
        self.phase=None;self.silent={};self.turn=0.;self.turn_said=-1e9;self.max_turn=0.;self.fast=self.sweeps=0
    def frame(self,frame):
        # The mean over a sweep: motor vibration averages out, a turn does not.
        import numpy as np
        if not len(frame.imu_samples):return
        rate=float(np.degrees(np.linalg.norm(np.mean([s.gyro for s in frame.imu_samples],axis=0))))
        self.sweeps+=1;self.fast+=rate>self.turn_limit;self.max_turn=max(self.max_turn,rate);self.turn=max(self.turn,rate)
    def lines(self,elapsed,ages,link='streaming'):
        from ingestion.remote_source import STREAM_NAMES
        out=[]
        if link!='streaming':
            down=min((a for a in ages.values() if a is not None),default=None);ages={'link':down}
        if self.mobile:
            phase='hold' if elapsed<self.hold else 'go' if elapsed<self.duration-self.hold else 'end'
            if phase!=self.phase:
                self.phase=phase;out.append({'hold':f'HOLD STILL on the start mark for {self.hold:.0f} s',
                    'go':'GO: slow walking pace, slow turns; stop for 2 s at every corner',
                    'end':f'STOP and HOLD STILL for the last {self.hold:.0f} s (on the start mark if this is a loop)'}[phase])
        for stream,age in ages.items():
            if age is not None and age>self.SILENT_S:
                if elapsed-self.silent.get(stream,-1e9)>=self.REPEAT_S:
                    self.silent[stream]=elapsed;cable={'camera':'camera USB cable'}.get(stream,'L2 power and network cables')
                    if stream=='link':out.append(f'\aLINK to the Pi lost for {age:.0f} s: STOP the cart and hold still; bring the laptop closer');continue
                    out.append(f'\aNO {STREAM_NAMES[stream]} for {age:.0f} s: STOP the cart and hold still; if it lasts, check the {cable}')
            elif stream!='link' and self.silent.pop(stream,None) is not None:out.append(f'{STREAM_NAMES[stream]} are back: hold still for 2 s, then go on')
        if link=='streaming' and self.silent.pop('link',None) is not None:out.append('The link is back: hold still for 2 s, then go on')
        turn,self.turn=self.turn,0.
        if turn>self.turn_limit and elapsed-self.turn_said>=self.REPEAT_S:
            self.turn_said=elapsed;out.append(f'\aTURN SLOWER: {turn:.0f} deg/s (limit {self.turn_limit:.0f})')
        return out
    def summary(self):
        return {'turn_rate_limit_deg_s':self.turn_limit,'max_turn_rate_deg_s':self.max_turn,'sweeps_over_limit':int(self.fast),'sweeps':self.sweeps}


def refused(why):
    """What the operator reads when the recorder takes no more frames: a full disk is not a slow laptop."""
    if why and 'No space left' in why:return f'the disk is full ({why}): free some space, then record again'
    if why and 'disk budget' in why:return f'{why}: free some space or raise recording.max_disk_bytes in the profile, then record again'
    return f"recording could not keep up ({why or 'see recording_status.json'}): close other programs, then record again"


def finish(output,report):
    """Print the result, then write capture_report.json. The operator reads the reason also when the disk has no room for the report."""
    error=report['error'];status=report['transport'];error=refused(error) if error and 'No space left' in error and 'disk is full' not in error else error;report['error']=error
    print(json.dumps({k:report[k] for k in ('label','frames','frames_hz','error')}|{'segments':status['segment'],'stream_gaps':[[g['stream'],round(g['seconds'],1)] for g in report['stream_gaps']],'camera_missing':status['camera_missing'],
        'cloud_missing':status['cloud_missing'],'imu_breaks':status['imu_sequence_breaks']},default=str),flush=True)
    try:(output/'capture_report.json').write_text(json.dumps(report,indent=2,default=str),encoding='utf-8')
    except OSError as exc:
        (output/'capture_report.json').unlink(missing_ok=True);print(f'capture_report.json could not be written: {refused(str(exc)) if "No space left" in str(exc) else exc}',flush=True);return False
    return error is None and bool(report['recorder']['complete'])


def queue_limits(options):
    """How far writing may fall behind: 256 MB, about 14 s with the camera. Memory is used only while it is behind; the count of
    frames is no limit of its own (16 frames lost a take to a hiccup of 1.3 s). close() waits for what is still to be written."""
    return {'max_frames':max(4096,int(options.get('queued_frames',8))),'max_bytes':max(256*1024**2,int(options.get('queued_bytes',64*1024**2))),'close_seconds':180.}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--config',type=Path,default=ROOT/'config/system_config.yaml')
    p.add_argument('--output',type=Path,required=True,help='New recording directory (on the desktop SSD)')
    p.add_argument('--duration',type=float,required=True,help='Seconds to record')
    p.add_argument('--motion',choices=['stationary','mobile'],default='stationary')
    p.add_argument('--bringup',action='store_true',help='No calibration yet (calibration-target captures); the node must run --bringup')
    p.add_argument('--capture-host');p.add_argument('--allow-synthetic',action='store_true',help='Accept a --synthetic node (rehearsals only)')
    p.add_argument('--compression-level',type=int,help='Deflate level 0-9 (default: recording.compression_level, else 1)')
    p.add_argument('--status-seconds',type=float,default=5.)
    p.add_argument('--max-gap',type=float,default=120.,help='Seconds to wait for a stream that stops while the link is up (0: give up after the usual retries)')
    p.add_argument('--quiet',action='store_true',help='No spoken cues (--motion mobile on Windows says them aloud)')
    args=p.parse_args(argv)
    from core.configuration import load_config
    from core.async_recording import AsyncRecorder
    from ingestion.live_source import open_live_source
    from ingestion.recorder_replayer import FrameRecorder
    from ingestion.remote_source import STREAM_NAMES,without_camera
    import numpy as np
    config=load_config(args.config);live=dict(config['live']);live['source']='remote'
    live['capture_max_stream_gap_seconds']=args.max_gap
    if args.capture_host:live['capture_host']=args.capture_host
    if args.bringup:live['capture_bringup']=True
    if args.allow_synthetic:live['allow_synthetic_capture']=True
    options=config.get('recording',{})
    level=args.compression_level if args.compression_level is not None else options.get('compression_level',1)
    if args.output.exists() and any(args.output.iterdir()):raise SystemExit(f'{args.output} exists and is not empty; choose a new directory')
    source=open_live_source(live,ROOT)
    identity=source.client.identity or {};reader=str(((identity.get('devices') or {}).get('lidar') or {}).get('reader') or '')
    if reader.startswith('own'):print(f'NOTE: the node reads the L2 with its {reader}: check the first 60 s with recording_qa before trusting it',flush=True)
    metadata={'motion_mode':args.motion,'recording_policy':'synchronized_raw_frames','source':'pi_capture_node',
              'calibration':'none (bring-up: factory intrinsics in frame diagnostics only)' if args.bringup else live.get('calibration'),
              'node_identity':{k:identity.get(k) for k in ('host','node_session','node_version','boot_id','platform','devices','codecs','calibration')}}
    recorder=AsyncRecorder(FrameRecorder(args.output,chunk_size=options.get('chunk_frames',4),max_buffer_bytes=options.get('chunk_bytes',64*1024**2),
        max_disk_bytes=options.get('max_disk_bytes',16*1024**3),metadata=metadata,compression_level=level,workers=3),
        required=True,**queue_limits(options))
    coach=Coach(args.motion,args.duration);done=threading.Event();voice=speech.Speaker() if speech.wanted(args.motion,args.quiet) else None
    def speak():
        while not done.wait(.5):
            for line in coach.lines(time.monotonic()-started,source.client.stream_ages(),source.client.state):
                print('>>> '+line,flush=True)
                if voice:voice.say(speech.phrase_for(line))
    started=last_frame=time.monotonic();source.end_at=started+args.duration+.5;speaker=threading.Thread(target=speak,name='push-coach',daemon=True);speaker.start();last=started;frames=0;timeline=[];error=None;first_ts=last_ts=None
    try:
        for frame in source:
            if not recorder.write(frame):error=refused(recorder.status()['error']);break
            coach.frame(frame);frames+=1;first_ts=frame.timestamp if first_ts is None else first_ts;last_ts=frame.timestamp
            now=last_frame=time.monotonic()
            if now-last>=args.status_seconds:
                last=now;s=source.status()
                row={'t':round(now-started,1),'frames':frames,'segment':s['segment'],'rates_hz':s['rates_hz'],
                     'bandwidth_mb_s':None if s['bandwidth_bytes_per_second'] is None else s['bandwidth_bytes_per_second']/1e6,
                     'camera_missing':s['camera_missing'],'cloud_missing':s['cloud_missing'],'imu_breaks':s['imu_sequence_breaks'],
                     'recorder':recorder.status()}
                timeline.append(row);print(json.dumps({k:row[k] for k in ('t','frames','segment','bandwidth_mb_s','camera_missing','imu_breaks')}),flush=True)
            if now-started>=args.duration:break
    except BaseException as exc:error=f'{type(exc).__name__}: {exc}'
    finally:
        done.set();speaker.join(timeout=2);status=source.status();gaps=source.client.gap_report()
        # The time limit also ends a recording whose data stopped: that is a failure, not a finished recording.
        silent=', '.join(f"{STREAM_NAMES[g['stream']]} still silent after {g['seconds']:.0f} s" for g in gaps if g.get('open'))
        if error is None and silent:error=f'recording ended with {silent}: its last part is missing'
        elif error is None and not frames:error='no synchronized frame was recorded'
        elif error is None and time.monotonic()-last_frame>1.5:error=f'nothing was recorded in the final {time.monotonic()-last_frame:.1f} s: its last part is missing'
        try:source.close()
        except BaseException as exc:error=error or f'close: {exc}'
        behind=recorder.status()['queued_frames']
        if behind>12:print(f'Writing the last {behind} frames: do not close this window',flush=True)
        try:recorder.close()
        except BaseException as exc:error=error or f'recorder: {exc}'
    elapsed=time.monotonic()-started
    import cv2
    report={'schema_version':1,'kind':'raw_capture','date_utc':datetime.now(timezone.utc).isoformat(),
        'label':'real devices via the Pi capture node' if not (identity.get('devices') or {}).get('synthetic') else 'SYNTHETIC node (rehearsal), not a hardware result',
        'bringup_uncalibrated':args.bringup,'camera':'none' if without_camera(identity) else 'present','motion':args.motion,'duration_requested_s':args.duration,'elapsed_s':elapsed,
        'frames':frames,'frames_hz':frames/elapsed if elapsed else None,'sensor_time_span_s':None if first_ts is None else last_ts-first_ts,
        'error':error,'stream_gaps':gaps,'coach':coach.summary(),'recorder':recorder.status(),'transport':status,'timeline':timeline,
        'host':{'name':platform.node(),'platform':platform.platform(),'processor':platform.processor(),'cpu_count':os.cpu_count(),
                'python':platform.python_version(),'numpy':np.__version__,'opencv':cv2.__version__},
        'compression_level':level}
    ok=finish(args.output,report)
    if voice:voice.say(speech.DONE if ok else speech.FAILED);voice.close()
    return 0 if ok else 1


if __name__=='__main__':sys.exit(main())
