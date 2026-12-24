"""Is this fresh commissioning scan worth building? A first answer in a few minutes, while people and cart are still in place.

    python tools/quick_scan_check.py %USERPROFILE%/aethertwin_rec/commissioning_jan27

Works out only the path of the cart (coarsely, no map, the camera is not read), corrects it as the full build does, and looks
for what makes a map useless: a hole in the capture, a position that runs away, walls that would let the scans slide, a
path that never comes back, a bent map. Reads the recording, writes nothing (except --json).
Exit code 0: KEEP. 1: KEEP PART, only the first stretch is good; the command to build it is printed. 2: RECORD AGAIN. 3: the check itself broke.
It does not replace tools/recording_qa.py (camera, clocks, turn rate) nor the checks of the full build.
"""
import argparse,json,sys,time,traceback
from pathlib import Path
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ingestion.background_io import read_ahead
from ingestion.recorder_replayer import ReplaySource
from ingestion.sweep_merge import merge_sweeps
from slam_and_twin.change_report import BENT_DEG,BENT_M,bend_unknown,map_bend
from slam_and_twin.imu_static_init import resolve_auto_bias
from slam_and_twin.path_refine import TEAR_M
from slam_and_twin.static_twin_builder import StaticTwinBuilder

SWEEPS=4             # per registered scan, as in hotspot_build.yaml
POINTS=2500          # per scan for the registration (the full build takes 5000)
VOXEL=.15            # m, of the registration
SHORTEST_S=120.      # a first stretch shorter than this is not worth keeping
SILENT_S=1.          # a longer hole ends the good stretch; a few lost sweeps do not, the IMU carries the path over them
BACK_M=.5            # m, the push should end where it began
WEAK_SHARE=.2        # of the scans may lie where the walls would let them slide


def segments(recording):
    """[(first, last+1 frame index, start s, end s)] between holes in the capture, seconds from the start of the recording. Reads no arrays."""
    rows=[]
    for chunk in recording.manifest['chunks']:
        with np.load(recording.path/chunk['file'],allow_pickle=False) as data:rows+=[(m['timestamp'],m['sweep_duration']) for m in json.loads(str(data['metadata_json']))]
    if not rows:raise ValueError('the recording holds no frames')
    times=np.array(rows,float);begin=times[0,0];ends=times.sum(1);cuts=[0,*(np.flatnonzero(times[1:,0]-ends[:-1]>SILENT_S)+1).tolist(),len(rows)]
    return [(a,b,float(times[a,0]-begin),float(ends[b-1]-begin)) for a,b in zip(cuts,cuts[1:])]


def path_of(frames):
    """(poses, coarse clouds, builder report) of the frames; ValueError when the path cannot be followed."""
    bias,_,stream=resolve_auto_bias(frames)
    builder=StaticTwinBuilder(VOXEL,budgets={'registration_points':POINTS},commissioning_mode='mobile',accel_bias=bias);builder.path_only=True;builder.path_refine=True
    builder.build(merge_sweeps(stream,SWEEPS));return builder.poses,builder.path_clouds,builder.report['commissioning']


def judge(poses,clouds,found):
    """(what is wrong with this path, what to look at, numbers)."""
    wrong=[];look=[];refined=found['path_refine'];weak=len(found['weak_direction_scans'])/len(poses);bend=map_bend(clouds.__getitem__,poses)
    away=float(np.linalg.norm(poses[-1][:3,3]-poses[0][:3,3]));length=float(np.linalg.norm(np.diff([p[:3,3] for p in poses],axis=0),axis=1).sum())
    if bend['bent']:wrong.append(f"the map would be bent: places disagree by {bend['worst_m']:.2f} m / {bend['worst_deg']:.1f} deg (limit {BENT_M:g} m / {BENT_DEG:g} deg). Slower, shorter loop")
    if bend_unknown(bend):look.append(bend_unknown(bend)[len('NOTE: '):])
    if refined.get('largest_tear_m',0.)>TEAR_M:look.append(f"the path jumped by {refined['largest_tear_m']:.2f} m somewhere: the full build may not be able to correct that")
    if weak>WEAK_SHARE:look.append(f'{weak:.0%} of the scans could slide along the walls: put boxes along the way')
    if not refined['applied'] and length>3.:look.append(f"the path could not be corrected as a whole: {refined['reason']}")
    if away>BACK_M:look.append(f'the path ends {away:.2f} m from where it began: was the cart back on its mark?')
    return wrong,look,{'path_m':round(length,2),'start_to_end_m':round(away,3),'weak_share':round(weak,3),'bend':bend,'path_refine':refined}


def cut_short(recording,seconds):
    """Why this recording is not the whole push, or None. rig.py writes capture_report.json when a recording ends by itself."""
    path=Path(recording)/'capture_report.json'
    if not path.is_file():return 'there is no capture_report.json: the recorder did not end normally'
    report=json.loads(path.read_text(encoding='utf-8'));recorder=report.get('recorder') or {};asked=report.get('duration_requested_s')
    if report.get('error') or recorder.get('error'):return f"the recording ended with an error: {report.get('error') or recorder['error']}"
    if recorder.get('complete') is False:return 'the recorder did not finish writing'
    if asked and seconds<.9*float(asked):return f'the recording holds {seconds:.0f} s of the {float(asked):.0f} s asked for'


def check(recording,seconds=None):
    """The verdict as JSON-ready dict: {'verdict': 'keep' | 'keep part' | 'record again', 'reasons', 'look_at', 'good_until_s', ...}."""
    started=time.perf_counter()
    try:source=ReplaySource(recording)
    except ValueError as error:
        if not str(error).startswith('Recording is '):raise  # still active, crashed, or incomplete: the scan is at fault, not this check
        return {'recording':Path(recording).name,'seconds':0.,'gaps':[],'reasons':[str(error)],'look_at':[],'good_until_s':0.,'verdict':'record again','check_s':round(time.perf_counter()-started,1)}
    source.skip=('rgb','depth');parts=segments(source);first,last,_,good=parts[0];total=parts[-1][3]
    out={'recording':Path(recording).name,'seconds':round(total,1),'gaps':[{'at_s':round(a[3],1),'seconds':round(b[2]-a[3],1)} for a,b in zip(parts,parts[1:])],'reasons':[],'look_at':[],'good_until_s':None}
    def frames():
        for index,frame in enumerate(source):
            if index>=last or seconds is not None and frame.timestamp-start>seconds:return
            yield frame
    with np.load(source.path/source.manifest['chunks'][0]['file'],allow_pickle=False) as data:start=json.loads(str(data['metadata_json']))[0]['timestamp']
    reader=read_ahead(frames())
    try:poses,clouds,found=path_of(reader)
    except ValueError as error:out['reasons'].append(str(error));wrong=True
    else:
        wrong,look,numbers=judge(poses,clouds,found);out['reasons']+=wrong;out['look_at']+=look;out.update(numbers)
    finally:reader.close()
    out['good_until_s']=0. if wrong else round(good,1)
    for gap in out['gaps']:out['reasons'].append(f"no LiDAR data for {gap['seconds']:.1f} s after {gap['at_s']:.0f} s")
    short=cut_short(recording,total)
    if short:out['reasons'].append(short)
    if not wrong:out['look_at']+=[f"{g['seconds']:.1f} s without data after {g['scan']*SWEEPS*(total/max(len(source),1)):.0f} s" for g in found['capture_gaps']]
    if wrong or good<(SHORTEST_S if short else min(SHORTEST_S,total)):out['verdict']='record again'
    elif out['gaps'] or short:out['verdict']='keep part'
    else:out['verdict']='keep'
    out['check_s']=round(time.perf_counter()-started,1);return out


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('recording',type=Path);p.add_argument('--seconds',type=float,help='look at this much of the recording only');p.add_argument('--json',type=Path);a=p.parse_args(argv)
    if not (a.recording/'manifest.json').is_file():p.error(f'{a.recording} is not a recording (no manifest.json)')
    try:out=check(a.recording,a.seconds)
    except Exception:traceback.print_exc();print('THE CHECK BROKE: this says nothing about the scan. Use recording_qa.py and the full build.');return 3
    print(f"{out['verdict'].upper()}: {out['recording']}, {out['seconds']:.0f} s, checked in {out['check_s']:.0f} s")
    if 'path_m' in out:print(f"  path {out['path_m']:.1f} m, ends {out['start_to_end_m']:.2f} m from its start")
    for line in out['reasons']:print(f'  WRONG: {line}')
    for line in out['look_at']:print(f'  LOOK AT: {line}')
    if out['verdict']=='keep part':print(f"  The first {out['good_until_s']:.0f} s are good. Record again if there is time; if not, build them: add --until-seconds {out['good_until_s']:.0f} to the build command (in lab_guide.py: e at that command) and check that its --input is {out['recording']}")
    if a.json:a.json.write_text(json.dumps(out,indent=2),encoding='utf-8')
    return {'keep':0,'keep part':1,'record again':2}[out['verdict']]


if __name__=='__main__':raise SystemExit(main())
