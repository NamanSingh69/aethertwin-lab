"""The whole lab day on this laptop, without the rig: docs/LAB_DAY.md from step 1 to the scores, led by tools/lab_guide.py.

    python tools/rehearse_day.py --path lidar-only
    python tools/rehearse_day.py --path calibrated
    python tools/rehearse_day.py --faults            # only the planted faults

Every command is the runbook's own. Changed on the way: folders (all output goes into a new folder under
%USERPROFILE%/aethertwin_rehearsals), the Pi (tools/replay_capture_node.py plays an earlier recording over loopback), and the
length of recordings and live runs (--seconds). The calibration target is a simulated board. Commands that only talk to the
Pi, and shutdown, are listed as "not rehearsed". A REHEARSAL: it shows that the commands follow on each other, never that
the rig works. day.json has every command with its exit code and time, summary.md the table.
"""
import argparse,json,os,re,secrets,subprocess,sys,threading,time,urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tools')]
import lab_guide
from rehearse_live import acquire_lock,free_port,release_lock,stop_tree
from tools import rig

HOME=Path(os.environ.get('USERPROFILE',str(Path.home())));MAIN=ROOT if (ROOT/'.venv').exists() else Path(sys.prefix).parent
VALUES={'PI_IP':'127.0.0.1','LIDAR_H':'0.09','CART_L':'0.23','CART_W':'0.15','CART_H':'0.3','OFF_X':'-0.03','OFF_Y':'0.0','SQUARE':'0.04','FACE_W':'0.54','FACE_H':'0.32',
        'WALK_LINE':'-1.0,2.0,4.0,2.0','CROSS_LINE':'1.0,0.0,1.0,4.0'}
CALIBRATION='config/calibration_extrinsics_640x400.json'
# What the Pi plays for each recording of the day: real data of the parked rig, simulated data for the push.
# The push is simulated in the room of the parked one but starts 4.7 m away, so the live run needs a parked cart on the push's own mark:
#   tools/synthesize_mobile_recording.py --template <rec>/wifi_stationary_60s --output <rec>/synthetic_parked_30s --duration 30
#       --waypoints "3.698256,2.991305;3.678457,2.988422" --hold-start 1 --no-vibration
PARKED,PUSH,ON_MARK,ELSEWHERE='wifi_stationary_60s','synthetic_mobile_60s','synthetic_parked_30s','self_mask_parked'


class LocalRig(rig.Rig):
    """rig.py record with a node that is already there."""
    live=False
    def calibration_problem(self):return None
    def node_state(self):return rig.NodeState(active='active',procs=((os.getpid(),'replay' if self.live else 'replay --bringup'),))  # the real class, so that it never lags behind


class Day:
    def __init__(self,out,path,seconds,recordings,port=None):
        self.out=out;self.path=path;self.seconds=seconds;self.recordings=recordings;self.rows=[];self.short=False;self.node=None;self.port=free_port();self.http=free_port()
        for name in ('home/aethertwin_rec','drive','reports','config','artifacts'):(out/name).mkdir(parents=True)
        self.key=out/'capture.key';self.key.write_text(secrets.token_hex(32)+'\n',encoding='ascii');self.config=out/'hotspot.yaml';self.write_config(self.config)
        self.rig=LocalRig('replay@127.0.0.1',config=self.config,rec_root=out/'home/aethertwin_rec');self.python=sys.executable
        gpu=MAIN/'.venv-gpu/Scripts/python.exe';self.gpu=str(gpu) if gpu.is_file() else self.python
    def write_config(self,path,**recording):
        lines=[f"extends: {(ROOT/'config/profiles/hotspot.yaml').as_posix()}",'live:',f'  calibration: {(self.out/CALIBRATION).as_posix()}',f'  capture_key_file: {self.key.as_posix()}',
            '  allow_synthetic_capture: true',f'  capture_port: {self.port}',*(['recording:']+[f'  {k}: {v}' for k,v in recording.items()] if recording else [])]
        path.write_text('\n'.join(lines)+'\n',encoding='utf-8')

    # ---- the stand-in for the Pi
    def start_node(self,recording,live=False,*extra):
        self.stop_node();log=(self.out/'node.log').open('a')
        self.node=subprocess.Popen([self.python,'-B',str(ROOT/'tools/replay_capture_node.py'),'--recording',str(recording),'--key-file',str(self.key),'--port',str(self.port),'--wait-for-host',
            *(['--calibration',str(self.out/CALIBRATION)] if live else []),*extra],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT);log.close();time.sleep(4)
    def stop_node(self):
        if self.node is not None:stop_tree(self.node.pid);self.node=None

    # ---- commands
    def local(self,line):
        """The runbook's line with the rehearsal's folders and pythons."""
        for old,new in (('$env:USERPROFILE',str(self.out/'home')),('.venv-gpu\\Scripts\\python.exe',f"& '{self.gpu}'"),('.venv\\Scripts\\python.exe',f"& '{self.python}'"),
                ('reports\\lab_jan27',str(self.out/'reports')),('reports/lab_jan27',(self.out/'reports').as_posix()),('reports/change_report/jan27_parked',(self.out/'reports/change').as_posix()),
                (CALIBRATION,(self.out/CALIBRATION).as_posix()),('artifacts\\jan27',str(self.out/'artifacts/jan27')),('artifacts/jan27',(self.out/'artifacts/jan27').as_posix()),
                ('Copy-Item config\\',f"Copy-Item {self.out/'config'}\\"),('config/profiles/hotspot.yaml',self.config.as_posix()),('<DRIVE>',str(self.out/'drive'))):line=line.replace(old,new)
        return line
    def run(self,lang,line):
        """Called by the guide in place of its own run. Returns the exit code."""
        began=time.time();how='ran';words=line.split()
        if 'tools/rig.py' in line:
            if words[2]=='record':code=self.record(words[3:])
            else:how='not rehearsed: talks to the Pi';code=0
        elif lang=='sh':how='not rehearsed: copies to the Pi';code=0
        elif 'tools/speak.py' in line:how='not rehearsed: speaks aloud';code=0
        elif lab_guide.service(line):code,how=self.live(self.local(line))
        elif 'tools/score_tracks.py' in line:how='not run on its own: score_session.py runs the same scores below';code=0
        else:
            if 'session.json' in line and '--example' not in line:self.fill_spans();self.fill_session()
            code=lab_guide.run(lang,self.local(line))
        self.rows.append({'step':self.guide.state['step'],'command':line,'how':how,'exit':code,'seconds':round(time.time()-began,1)});self.save();return code
    def record(self,words):
        p=argparse.ArgumentParser();p.add_argument('name');p.add_argument('--duration',type=float);p.add_argument('--motion',default='stationary');p.add_argument('--live',action='store_true');a=p.parse_args(words)
        if a.name.startswith('calib_board'):
            simulated_board(self.rig.rec_root/a.name);return 0  # the target was never recorded with the rig
        push=a.name.startswith(('commissioning','stops'));self.start_node(self.recordings/(PUSH if push else PARKED),a.live);self.rig.live=a.live
        try:return self.rig.record(a.name,min(a.duration,self.seconds),a.motion,a.live,quiet=True)
        finally:self.stop_node()
    def live(self,line,twin=None,recording=None):
        """The live service in place of its window: started, watched, and its start read from the event list."""
        import psutil
        seconds=min(float(re.search(r'--duration (\d+)',line)[1]),1.5*self.seconds);line=re.sub(r'--duration \d+',f'--duration {seconds:g}',line).replace(' --open-browser','').replace('--port 8090',f'--port {self.http}')
        waited=time.time()
        while (free:=psutil.virtual_memory().available/2**30)<2.2:  # the service needs about 1.7 GB; other programs may finish
            if time.time()-waited>600:return 1,f'NOT RUN: only {free:.1f} GB of memory free'
            time.sleep(5)
        self.start_node(recording or self.recordings/ON_MARK,'--lidar-only' not in line);log=(self.out/'service.log').open('a')
        child=subprocess.Popen(['powershell','-NoProfile','-Command',line+'; exit $LASTEXITCODE'],cwd=ROOT,stdout=log,stderr=subprocess.STDOUT);log.close();events=[];valid=False;ms=[];ended=None;limit=time.time()+seconds+240
        try:
            while child.poll() is None and time.time()<limit and ended is None:
                time.sleep(3)
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{self.http}/api/v2/state',timeout=5) as r:state=json.loads(r.read())
                except Exception:continue
                for text in re.findall(r'\[LOCALIZATION\] start[^"]*',json.dumps(state)):
                    if text not in events:events.append(text);print('  EVENT '+text,flush=True)
                valid=bool((state.get('validity') or {}).get('localization'));value=(state.get('diagnostics') or {}).get('processing_ms');ms+=[] if value is None else [value]
                # --duration ends the run, not the service: the viewer stays open until Ctrl+C (command_center/__main__.py).
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{self.http}/api/v2/health',timeout=5) as r:runtime=json.loads(r.read()).get('runtime') or {}
                except Exception:continue
                if runtime.get('completed') or runtime.get('error'):ended=0 if runtime.get('completed') and not runtime.get('error') else 1
            code=child.poll() if ended is None else ended
        finally:stop_tree(child.pid);self.stop_node()
        self.last_live={'localized_at_end':valid,'events':events,'processing_ms_median':sorted(ms)[len(ms)//2] if ms else None}
        return (1 if code is None else code),f"ran {seconds:g} s; localized at the end: {valid}; events: {len(events)}"+(f'; {self.last_live["processing_ms_median"]:.0f} ms a frame' if ms else '')
    def fill_spans(self):
        """Two spans between mesh points, 'taped' 5 mm longer than the map has them. SIMULATED: shows that the scoring runs."""
        import numpy as np,open3d as o3d
        points=np.asarray(o3d.io.read_triangle_mesh(str(self.out/'home/aethertwin_twin_jan27/mesh.ply')).vertices);a,b=points[points[:,0].argmin()],points[points[:,0].argmax()];c=points[points[:,1].argmax()]
        (self.out/'reports/points.txt').write_text('name,x,y,z\n'+''.join(f"{n},{','.join(f'{v:.4f}' for v in p)}\n" for n,p in zip('ABC',(a,b,c))),encoding='utf-8')
        (self.out/'reports/spans.csv').write_text('name,from,to,tape1_mm,tape2_mm,note\n'+''.join(f'{n},{n[0]},{n[1]},{1000*np.linalg.norm(p-q)+5:.0f},{1000*np.linalg.norm(p-q)+5:.0f},SIMULATED\n' for n,p,q in (('AB',a,b),('BC',b,c))),encoding='utf-8')
    def fill_session(self):
        path=self.out/'reports/session.json';s=json.loads(path.read_text(encoding='utf-8'));home=(self.out/'home').as_posix()
        s=json.loads(json.dumps(s).replace('~/',home+'/').replace('reports/lab_jan27',(self.out/'reports').as_posix()).replace(CALIBRATION,(self.out/CALIBRATION).as_posix()))
        s.update(synthetic=True,lidar_only=self.path!='calibrated',lidar_height_m=.09,empty_parked_seconds=min(30,self.seconds))
        if s['lidar_only']:s['calibration']=None
        s['walk_parts']={'empty':{'start_s':0,'seconds':20},'walk':{'start_s':20,'seconds':20},'crossing':None,'radial':None};path.write_text(json.dumps(s,indent=2),encoding='utf-8')

    # ---- whole day
    def go(self):
        """Every step through the guide, answered as a good day would be."""
        asked=[]
        def ask(question):
            asked.append(question);name=re.search(r'(\w+) = $',question)
            if name:return 'E:' if name[1]=='DRIVE' else self.guess if name[1]=='CAM_GUESS' else VALUES[name[1]]
            if 'short day' in question:return 's' if self.short else ''
            if self.short and question.startswith('\nNext: '):return 's'  # the map and the scores are made at home
            if 'calibrated, [l]' in question:return self.path[0]
            if question.startswith('Only if'):return 'y' if self.path=='calibrated' and self.accepting() else ''
            return 'y' if question.startswith('[y]') else ''
        self.guess='0.21,0.0,0.025';state=self.out/'reports/guide.json'
        self.guide=lab_guide.Guide(state=state,ask=ask,run=self.run);self.guide.state['values']['DRIVE']='<DRIVE>'
        if self.path=='calibrated':from_board=simulated_guess();self.guess=from_board
        # Preflight says FAIL about a rehearsal's own surroundings; the gate is answered all the same.
        self.guide.go();return self.guide.state['step']==self.guide.steps[-1]['id']
    def accepting(self):
        step=next(s for s in self.guide.steps if s['id']==self.guide.state['step']);block=self.guide.lines(step)[self.guide.state['command']][0];return block['lead'].startswith('**When accepted')
    def save(self):(self.out/'day.json').write_text(json.dumps({'label':'REHEARSAL on recorded and simulated data, not a lab result','path':self.path,'seconds_cap':self.seconds,'rows':self.rows},indent=2),encoding='utf-8')


def simulated_guess():
    sys.path.insert(0,str(ROOT/'tests'))
    from test_calibrate_rig import TAPE_GUESS
    return TAPE_GUESS.split('=')[-1]


def simulated_board(path):
    """Fourteen poses of the four-hole board, as in tests/test_calibrate_rig_holes.py. SIMULATED."""
    sys.path.insert(0,str(ROOT/'tests'))
    import numpy as np
    from hole_board_synth import as_built,random_poses,record_holes,true_extrinsics
    from test_calibrate_rig import capture_report
    T=true_extrinsics();rng=np.random.default_rng(7);geometry=as_built(rng);record_holes(path,T,geometry,random_poses(rng,14,T,geometry),rng);capture_report(path)


def faults(day):
    """Planted faults, one after the other, each with what the runbook says happens."""
    rows=[];root=day.rig.rec_root;seconds=min(45.,day.seconds);python=day.python
    def report(name):
        path=root/name/'capture_report.json';return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    def told(fault,expect,ok,seen):rows.append({'fault':fault,'expected':expect,'as_expected':bool(ok),'seen':seen});print(('OK   ' if ok else 'DIFFERENT ')+fault+': '+seen,flush=True);(day.out/'faults.json').write_text(json.dumps(rows,indent=2),encoding='utf-8')
    def quick(name):
        done=subprocess.run([python,str(ROOT/'tools/quick_scan_check.py'),str(root/name)],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace');return done.returncode,(done.stdout.strip().splitlines() or [''])[0]
    # 1. The link drops during the push and comes back.
    day.start_node(day.recordings/PUSH);cut=threading.Timer(15,lambda:(day.stop_node(),time.sleep(4),day.start_node(day.recordings/PUSH)));cut.start()
    code=day.rig.record('link_lost',seconds,'mobile',quiet=True);cut.join();day.stop_node();r=report('link_lost');verdict=quick('link_lost')
    told('link lost for some seconds','recording goes on after the gap; the quick check does not say KEEP',code==0 and (r.get('transport') or {}).get('segment',0)>=2 and verdict[0]!=0,f"record exit {code}, segments {(r.get('transport') or {}).get('segment')}, {verdict[1]}")
    # 2. The LiDAR falls silent, as on 5 November.
    day.start_node(day.recordings/PUSH,False,'--silence-lidar','15','9.6');code=day.rig.record('lidar_silent',seconds,'mobile',quiet=True);day.stop_node();r=report('lidar_silent');gaps=r.get('stream_gaps') or [];verdict=quick('lidar_silent')
    told('LiDAR silent for 9.6 s','a gap is reported; the quick check does not say KEEP',any(8<g['seconds']<12 for g in gaps) and verdict[0]!=0,f"record exit {code}, gaps {[round(g['seconds'],1) for g in gaps]}, {verdict[1]}")
    # 3. The disk budget runs out.
    kept=day.rig.config;day.write_config(day.out/'small_disk.yaml',max_disk_bytes=20*1024**2);day.rig.config=day.out/'small_disk.yaml';day.start_node(day.recordings/PARKED)
    code=day.rig.record('disk_full',seconds,quiet=True);day.stop_node();day.rig.config=kept;r=report('disk_full')
    told('disk full','the recording stops with an error, exit 1',code==1 and r.get('error'),f"record exit {code}, error: {r.get('error')}; {(r.get('recorder') or {}).get('error')}")
    # 4. The live run is started with the map of another place.
    code,how=day.live(day.local(f'.venv-gpu\\Scripts\\python.exe -m command_center --mode live --config config/profiles/hotspot.yaml --twin {day.wrong_twin} --capture-host 127.0.0.1 --device cuda --parked --lidar-only --port 8090 --duration 150 --output artifacts/jan27_refused'),recording=day.recordings/ELSEWHERE)
    if how.startswith('NOT RUN'):told('start refused','refused, then gave up',False,how)
    else:told('start refused (map of another place)','refused with a reason, never localized',any('refused' in e for e in day.last_live['events']) and not day.last_live['localized_at_end'],how+'; '+' | '.join(day.last_live['events'])[:600])
    return rows


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--path',choices=['lidar-only','calibrated'],default='lidar-only');p.add_argument('--faults',action='store_true');p.add_argument('--short',action='store_true',help='the short day: record, check, back up');p.add_argument('--seconds',type=float,default=57.,help='longest recording; a live run gets half as much again')
    p.add_argument('--recordings',type=Path,default=HOME/'aethertwin_rec');p.add_argument('--wrong-twin',type=Path,help='for --faults: the twin of a place the parked recording was not made in');a=p.parse_args(argv)
    for name in (PARKED,PUSH,ON_MARK,ELSEWHERE):
        if not (a.recordings/name/'manifest.json').is_file():p.error(f'needs the recording {a.recordings/name}')
    if a.faults and not a.wrong_twin:p.error('--faults needs --wrong-twin')
    out=HOME/'aethertwin_rehearsals'/time.strftime('day_%Y%m%d_%H%M%S');acquire_lock(out);day=None
    try:
        day=Day(out,a.path,a.seconds,a.recordings);day.wrong_twin=a.wrong_twin;day.short=a.short;began=time.time();print(f'Rehearsal in {out}',flush=True)
        if a.faults:ok=all(r['as_expected'] for r in faults(day))
        else:
            ok=day.go();table=['# Rehearsal of the lab day: '+a.path+(', the short day' if a.short else ''),'','Recorded and simulated data over loopback. Not a lab result.','','| Step | Command | Exit | Seconds | |','|---|---|---|---|---|']
            table+=[f"| {r['step']} | `{r['command'][:150].replace('|','/')}` | {r['exit']} | {r['seconds']:.0f} | {r['how'] if r['how']!='ran' else ''} |" for r in day.rows];(out/'summary.md').write_text('\n'.join(table)+'\n',encoding='utf-8')
        print(f"{'Reached the end' if ok else 'NOT as planned'} after {(time.time()-began)/60:.0f} min. {out}");return 0 if ok else 1
    finally:
        if day:day.stop_node();day.key.unlink(missing_ok=True)
        release_lock()


if __name__=='__main__':raise SystemExit(main())
