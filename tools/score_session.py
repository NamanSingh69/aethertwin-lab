"""All scores of one lab session on one page: the after-session commands of docs/LAB_DAY.md, run from one session file.

    python tools/score_session.py --example reports/lab_jan27/session.json     # write an example, then fill it in
    python tools/score_session.py reports/lab_jan27/session.json
    python tools/score_session.py reports/lab_jan27/session.json --reuse --skip stable

Runs score_landmarks, score_tracks (default and stable_people), change_report and room_survey as subprocesses, one after
the other, and reads the latency trial sheet. Writes session_scores.html (prints on A4) and session_scores.json into the
session's output folder, beside each tool's own files and logs. Relative paths are taken from the repository root, as in
the runbook. A missing input gives "not measured" with the reason, never a blank or a zero; exit code 2 of the change
report or the survey is "refused". One failing tool does not stop the others.

Parts (for --skip; "tracks" and "stable" name groups): landmarks, tracks_empty_parked, tracks_empty, tracks_walk,
tracks_crossing, tracks_radial, tracks_empty_stable, tracks_walk_stable, tracks_crossing_stable, latency, change_report,
survey. --reuse keeps a result on disk when its command and inputs have not changed (and says so on the page); a result
made by hand with the runbook's own command is taken as it is and labelled so.

Exit code 0: page written. 1: page written, but a tool failed. 2: the session file is wrong.
"""
from __future__ import annotations
import argparse,csv,hashlib,html,json,math,os,subprocess,sys,time
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from tools.score_landmarks import InputError,read_twin  # noqa: E402

PAGE='session_scores';RECORD='session_runs.json'
WALK_PARTS={'empty':(0,60),'walk':(60,120),'crossing':(180,90),'radial':(270,90)}  # start and length, s (step 9 of the runbook)
STABLE_CONFIG='config/profiles/hotspot_stable_people.yaml'
TITLES={'landmarks':'Taped spans against the twin','tracks_empty_parked':'Tracking: empty room, parked recording',
    'tracks_empty':'Tracking: empty part of the walks','tracks_walk':'Tracking: one walker','tracks_crossing':'Tracking: two people crossing',
    'tracks_radial':'Tracking: range on the radial line','tracks_empty_stable':'Tracking (stable_people): empty part of the walks',
    'tracks_walk_stable':'Tracking (stable_people): one walker','tracks_crossing_stable':'Tracking (stable_people): two people crossing',
    'latency':'World-to-screen latency','change_report':'Change report','survey':'Room survey'}
PARTS=tuple(TITLES)
GROUPS={'tracks':tuple(p for p in PARTS if p.startswith('tracks')),'stable':tuple(p for p in PARTS if p.endswith('_stable'))}
NEEDS_WORD=('refused','not measured')

HELP={'title':'heading of the page',
    'link':'how the Pi was connected: "Wi-Fi" or "wired"; shown on every result',
    'synthetic':'true only for made-up (simulated) inputs; the page is then marked',
    'lidar_only':'true on the LiDAR-only path (step 5 gave no accepted calibration), false on the calibrated path',
    'calibration':'calibrated path: the accepted calibration file; LiDAR-only: null',
    'lidar_height_m':'<LIDAR_H> of step 2, metres; needed for a change pair made of recordings',
    'recordings':'empty_parked: self_mask_jan27 (step 4), or empty_room_jan27 if the twin was built from the self mask; walks: step 9',
    'empty_parked_seconds':'how much of the parked empty recording to score (120 if step 4 was cut)',
    'walk_parts':'when each part of the walk recording really started (s) and how long it lasted; null for a part not walked',
    'twin':'the twin used at the lab (aethertwin_twin_jan27, or _2 if step 7 was repeated)',
    'lines':'taped walk and crossing line ends "x1,y1,x2,y2" in twin metres (picked in the mesh); null if not picked',
    'spans':'tape sheet: name,from,to,tape1_mm,tape2_mm[,note]','points':'the same features picked in mesh.ply: name,x,y,z (metres)',
    'latency':'sheet: CSV trial,frames[,note]: frames from foot over the line to the warning on screen, empty if not readable; fps of the camera',
    'change_pair':'the two parked recordings (or twin folders) of "Only with spare time"; null if not made',
    'tracks_config':'leave null (the tracker scores with config/profiles/hotspot.yaml)','stable_config':'the second tracker profile',
    'output':'folder for the page, the tool results and their logs'}
EXAMPLE={'title':'Lab session of 5 January 2027','link':'Wi-Fi','synthetic':False,'lidar_only':False,
    'calibration':'config/calibration_extrinsics_640x400.json','lidar_height_m':None,
    'recordings':{'empty_parked':'~/aethertwin_rec/self_mask_jan27','walks':'~/aethertwin_rec/walks_jan27'},'empty_parked_seconds':300,
    'walk_parts':{k:{'start_s':a,'seconds':b} for k,(a,b) in WALK_PARTS.items()},'twin':'~/aethertwin_twin_jan27',
    'lines':{'walk':None,'cross':None},'spans':'reports/lab_jan27/spans.csv','points':'reports/lab_jan27/points.txt',
    'latency':{'sheet':'reports/lab_jan27/latency.csv','fps':240},
    'change_pair':{'before':'~/aethertwin_rec/change_before_jan27','after':'~/aethertwin_rec/change_after_jan27'},
    'tracks_config':None,'stable_config':STABLE_CONFIG,'output':'reports/lab_jan27'}


class SessionError(ValueError):pass


def _keys(value,allowed,where):
    if not isinstance(value,dict):raise SessionError(f'{where} must be a JSON object')
    value={k:v for k,v in value.items() if not str(k).startswith('_')};unknown=sorted(set(value)-set(allowed))
    if unknown:raise SessionError(f'{where}: unknown key(s) {", ".join(unknown)}; known: {", ".join(allowed)}')
    return value


def _path(value,where):
    if value is None or value=='':return None
    if not isinstance(value,str):raise SessionError(f'{where} must be a path (text) or null')
    return Path(os.path.expanduser(os.path.expandvars(value.replace('$env:USERPROFILE','~')))).as_posix()


def _number(value,where,optional=False):
    if value is None and optional:return None
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:raise SessionError(f'{where} must be a number of at least 0')
    return value


def load_session(path):
    """The session file, checked and with defaults filled in. A mistyped key is an error: it would otherwise read as
    'not measured' for a reason that is not true."""
    try:raw=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError,UnicodeError,json.JSONDecodeError) as error:raise SessionError(f'{path}: {error}') from None
    s=_keys(raw,tuple(HELP),'session file')
    for name in ('lidar_only','synthetic'):
        if name in s and not isinstance(s[name],bool):raise SessionError(f'{name} must be true or false')
    if 'lidar_only' not in s:raise SessionError('lidar_only must be set (true or false): it decides the commands and the labels')
    out={'title':str(s.get('title') or 'Session scores'),'link':str(s.get('link') or 'Wi-Fi'),'synthetic':s.get('synthetic',False),'lidar_only':s['lidar_only']}
    out['calibration']=_path(s.get('calibration'),'calibration')
    if out['calibration'] and out['lidar_only']:raise SessionError('calibration and lidar_only exclude each other: set calibration to null on the LiDAR-only path')
    out['lidar_height_m']=_number(s.get('lidar_height_m'),'lidar_height_m',True)
    recordings=_keys(s.get('recordings') or {},('empty_parked','walks'),'recordings')
    out['recordings']={k:_path(recordings.get(k),f'recordings.{k}') for k in ('empty_parked','walks')}
    seconds=s.get('empty_parked_seconds');out['empty_parked_seconds']=300 if seconds is None else _number(seconds,'empty_parked_seconds')
    parts=_keys(s.get('walk_parts') or {},tuple(WALK_PARTS),'walk_parts');out['walk_parts']={}
    for name,(start,length) in WALK_PARTS.items():
        if name in parts and parts[name] is None:out['walk_parts'][name]=None;continue
        given=_keys(parts.get(name,{}),('start_s','seconds'),f'walk_parts.{name}')
        out['walk_parts'][name]={'start_s':_number(given.get('start_s',start),f'walk_parts.{name}.start_s'),'seconds':_number(given.get('seconds',length),f'walk_parts.{name}.seconds')}
    out['twin']=_path(s.get('twin'),'twin')
    lines=_keys(s.get('lines') or {},('walk','cross'),'lines');out['lines']={}
    for name in ('walk','cross'):
        text=lines.get(name)
        if text in (None,''):out['lines'][name]=None;continue
        try:values=[float(v) for v in str(text).split(',')]
        except ValueError:values=[]
        if len(values)!=4 or not all(map(math.isfinite,values)):raise SessionError(f'lines.{name} must be "x1,y1,x2,y2" in twin metres or null, got {text!r}')
        out['lines'][name]=str(text).replace(' ','')
    out['spans']=_path(s.get('spans'),'spans');out['points']=_path(s.get('points'),'points')
    latency=_keys(s.get('latency') or {},('sheet','fps'),'latency')
    out['latency']={'sheet':_path(latency.get('sheet'),'latency.sheet'),'fps':_number(latency.get('fps',240),'latency.fps')}
    if not out['latency']['fps']>0:raise SessionError('latency.fps must be above 0')
    pair=_keys(s.get('change_pair') or {},('before','after'),'change_pair')
    out['change_pair']={k:_path(pair.get(k),f'change_pair.{k}') for k in ('before','after')}
    out['tracks_config']=_path(s.get('tracks_config'),'tracks_config');out['stable_config']=_path(s.get('stable_config'),'stable_config') or STABLE_CONFIG
    out['output']=_path(s.get('output'),'output') or 'reports/lab_jan27'
    target=(ROOT/out['output']).resolve()
    for name,value in (('twin',out['twin']),*((f'recordings.{k}',v) for k,v in out['recordings'].items()),*((f'change_pair.{k}',v) for k,v in out['change_pair'].items())):
        if value and (ROOT/value).resolve() in (target,*target.parents):raise SessionError(f'output folder is inside {name}: twins and recordings are only read')
    return out


def _missing(wanted):
    """Why a part cannot run, or None. wanted: (session key, path, 'file' or 'folder')."""
    for key,value,kind in wanted:
        if not value:return f'{key} is not set in the session file'
        if not ((ROOT/value).is_file() if kind=='file' else (ROOT/value).is_dir()):return f'{key} not found: {value}'


def plan(session):
    """Every part in page order: {id, argv (None: cannot be built), reason (None: runs), output, inputs}."""
    s=session;out=Path(s['output']);twin=s['twin'];parts=[]
    def add(part,argv,output,wanted,reason=None):
        inputs=[value for _,value,_ in wanted if value];complete=all(value for _,value,_ in wanted)
        parts.append({'id':part,'argv':argv if complete and reason is None else None,'reason':reason or _missing(wanted),'output':(out/output).as_posix(),'inputs':inputs})
    add('landmarks',['tools/score_landmarks.py','--spans',str(s['spans']),'--points',str(s['points']),'--twin',str(twin),
        '--output',(out/'landmarks.json').as_posix(),'--markdown',(out/'landmarks.md').as_posix()],'landmarks.json',
        [('spans',s['spans'],'file'),('points',s['points'],'file'),('twin',twin,'folder')])
    def tracks(part,recording,mode,window,config=None,line=None,calibration=None,reason=None):
        key,path=recording;name=f'{part}.json';wanted=[(f'recordings.{key}',path,'folder'),('twin',twin,'folder')]
        argv=['tools/score_tracks.py']+(['--config',config] if config else [])+['--recording',str(path),'--twin',str(twin),'--mode',mode]
        if window:argv+=(['--start-s',f'{window["start_s"]:g}'] if window.get('start_s') is not None else [])+['--seconds',f'{window["seconds"]:g}']
        if line:argv.append(f'--line={line}')
        if s['lidar_only']:argv.append('--lidar-only')
        if calibration:argv+=['--calibration',calibration];wanted.append(('calibration',calibration,'file'))
        add(part,argv+['--output',(out/name).as_posix()],name,wanted,reason)
    parked=('empty_parked',s['recordings']['empty_parked']);walks=('walks',s['recordings']['walks'])
    needs=None if s['lidar_only'] or s['calibration'] else ('calibration is not set: on the camera path the recording made before calibration '
        'must be scored with it (or lidar_only must be true)')
    tracks('tracks_empty_parked',parked,'empty',{'start_s':None,'seconds':s['empty_parked_seconds']},s['tracks_config'],calibration=s['calibration'],reason=needs)
    for stable in ('','_stable'):
        config=s['stable_config'] if stable else s['tracks_config']
        for mode,line in (('empty',None),('walk','walk'),('crossing','cross'),('radial',None)):
            if stable and mode=='radial':continue
            window=s['walk_parts'][mode]
            tracks(f'tracks_{mode}{stable}',walks,mode,window,config,s['lines'][line] if line else None,
                   reason=None if window else f'walk_parts.{mode} is null: that part was not walked')
    parts.append({'id':'latency','argv':None,'reason':_missing([('latency.sheet',s['latency']['sheet'],'file')]),'output':s['latency']['sheet'],'inputs':[]})
    before,after=s['change_pair']['before'],s['change_pair']['after'];height=s['lidar_height_m']
    recording=before and (ROOT/before).is_dir() and not (ROOT/before/'measured_map.npz').is_file()
    add('change_report',['tools/change_report.py',str(before),str(after)]+([] if height is None else ['--lidar-height',f'{height:g}'])+['--output',(out/'change_report').as_posix()],
        'change_report/change_report.json',[('change_pair.before',before,'folder'),('change_pair.after',after,'folder')],
        'lidar_height_m is not set and the earlier scan is a recording' if recording and height is None else None)
    add('survey',['tools/room_survey.py',str(twin),'--out',(out/'survey').as_posix(),'--title',s['title']],'survey/survey.json',[('twin',twin,'folder')])
    return sorted(parts,key=lambda p:PARTS.index(p['id']))


def run_tool(argv,log):
    """(exit code, what it said last). The whole output goes to the log."""
    done=subprocess.run([sys.executable,*argv],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',env={**os.environ,'PYTHONIOENCODING':'utf-8'})
    Path(log).write_text(f'{subprocess.list2cmdline(argv)}\nexit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}',encoding='utf-8')
    return done.returncode,done.stderr.strip() or done.stdout.strip()


def _last(text):
    lines=[l.strip() for l in str(text).splitlines() if l.strip()]
    return lines[-1][:400] if lines else 'it said nothing'


def _sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _fingerprint(path):
    """What tells a changed input from the same one: a file's content; for a scan or twin folder, its index files."""
    path=ROOT/path
    if path.is_file():return _sha(path)
    names=('manifest.json','bundle_manifest.json','reconstruction.json','capture_report.json','measured_map.npz','mesh.ply')
    return [[n,(path/n).stat().st_size,(path/n).stat().st_mtime_ns] for n in names if (path/n).is_file()]


def _plain(value):
    """Strict JSON: a tool's NaN or infinity becomes null."""
    if isinstance(value,dict):return {k:_plain(v) for k,v in value.items()}
    if isinstance(value,list):return [_plain(v) for v in value]
    return None if isinstance(value,float) and not math.isfinite(value) else value


def _read(path):
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    if not isinstance(data,dict):raise ValueError('not a JSON object')
    return _plain(data)


def latency_stats(path,fps):
    """n, median, p95 and range in ms from a CSV trial,frames[,note]. An empty frames cell is a trial that could not be read."""
    with Path(ROOT/path).open(newline='',encoding='utf-8-sig') as stream:
        reader=csv.DictReader(stream);reader.fieldnames=[(h or '').strip().lower() for h in (reader.fieldnames or [])]
        if not {'trial','frames'}<=set(reader.fieldnames):raise ValueError('the latency sheet needs the columns trial and frames')
        frames=[];unread=[];trials=0
        for row in reader:
            trial=(row.get('trial') or '').strip();text=(row.get('frames') or '').strip()
            if not trial and not text:continue
            trials+=1
            if not text:unread.append(trial);continue
            try:value=int(text)
            except ValueError:value=-1
            if value<0:raise ValueError(f'trial {trial}: frames must be a whole number of at least 0, got {text!r}')
            frames.append(value)
    if not frames:raise ValueError('no trial with a readable frame count')
    ms=np.array(frames,float)*1000/fps
    return {'trials':trials,'n':len(frames),'unread':unread,'fps':fps,'frames':frames,'median_ms':float(np.median(ms)),'p95_ms':float(np.percentile(ms,95)),
            'min_ms':float(ms.min()),'max_ms':float(ms.max()),'one_frame_ms':1000/fps}


def _judge(part,code,said,data):
    """(status, reason, data) from a tool's exit code and the result it wrote (None: it wrote none)."""
    if code==2 and part in ('change_report','survey'):return 'refused',str((data or {}).get('refused') or _last(said)),data
    if data is not None and part=='landmarks' and code in (0,2):
        missing=data.get('missing_points') or []
        if not data['summary']['all']['n']:return 'not measured',f'no span could be scored; points missing: {", ".join(missing)}',data
        if code==2:return 'partial',f'spans not scored, points missing: {", ".join(missing)}',data
        return 'measured',None,data
    if data is not None and code==0:return ('refused',str(data['refused']),data) if part=='change_report' and 'refused' in data else ('measured',None,data)
    return 'not measured',(f'the tool failed (exit {code})' if code else 'the tool wrote no result (exit 0)')+f': {_last(said)}',None


def _execute(entry,runner,out,runs,reuse):
    """One tool part. An old result is put aside before the tool runs, so it can never pass for a new one."""
    part=entry['id'];argv=entry['argv'];target=ROOT/entry['output'];record=runs.get(part)
    prints={value:_fingerprint(value) for value in entry['inputs']}
    if reuse and target.is_file():
        by_hand=record is None
        if by_hand or (not record.get('failed') and record.get('argv')==argv and record.get('inputs')==prints and record.get('sha256')==_sha(target)):
            status,reason,data=_judge(part,0 if by_hand else record['exit'],'' if by_hand else record.get('said',''),_read(target))
            written=time.strftime('%d %b %Y %H:%M',time.localtime(target.stat().st_mtime))
            note=f'reused from disk, written {written}'+('; made outside this tool, its command and inputs were not checked' if by_hand else '')
            return {'status':status,'reason':reason,'data':data,'reused':note}
    if target.is_file():os.replace(target,target.with_name(target.name+'.previous'))
    (out/'logs').mkdir(exist_ok=True);print(f'running {part}: {subprocess.list2cmdline(argv)}',flush=True)
    runs[part]={'argv':argv,'failed':True}
    code,said=runner(argv,out/'logs'/f'{part}.log')
    status,reason,data=_judge(part,code,said,_read(target) if target.is_file() else None)
    if data is not None or status=='refused':
        runs[part]={'argv':argv,'inputs':prints,'exit':code,'said':_last(said),'sha256':_sha(target) if target.is_file() else None,'failed':False}
    return {'status':status,'reason':reason,'data':data,'reused':None}


def run_session(session,*,skip=(),reuse=False,runner=run_tool):
    """Run what can be run and write the page. A part that fails for any reason is one 'not measured' line."""
    skipped={p for name in skip for p in GROUPS.get(name,(name,))};unknown=sorted(skipped-set(PARTS))
    if unknown:raise SessionError(f'--skip: unknown part(s) {", ".join(unknown)}; known: {", ".join((*PARTS,*GROUPS))}')
    out=ROOT/session['output'];out.mkdir(parents=True,exist_ok=True)
    try:runs=_read(out/RECORD)
    except (OSError,ValueError):runs={}
    twin,notes=None,[]
    if session['twin'] and (ROOT/session['twin']).is_dir():
        try:twin=read_twin(ROOT/session['twin'])
        except (InputError,OSError,ValueError,TypeError,AttributeError) as error:notes.append(f'The twin\'s own records could not be read: {error}')
    lidar=['LiDAR-only'] if session['lidar_only'] else ['camera path']
    result={'tool':'tools/score_session.py','title':session['title'],'labels':[session['link'],*lidar],'synthetic':session['synthetic'],
        'hardware_verified':False,'written':time.strftime('%d %b %Y %H:%M'),'session':session,'twin':twin,'warnings':notes,'failed':[],'parts':{}}
    if twin:
        if twin.get('lidar_only') is not None and twin['lidar_only']!=session['lidar_only']:
            notes.append(f'The session file says lidar_only {str(session["lidar_only"]).lower()}, the twin was built '+('without' if twin['lidar_only'] else 'with')+' a camera calibration.')
        height,declared=session['lidar_height_m'],twin.get('declared_lidar_height_m')
        if height is not None and declared is not None and abs(height-declared)>.01:notes.append(f'LiDAR height: {height:g} m in the session file, {declared:g} m in the twin.')
    entries=plan(session)
    for entry in entries:
        part=entry['id'];base={'status':'not measured','reason':None,'data':None,'reused':None}
        if part in skipped:base['reason']='skipped on request'
        elif entry['reason']:base['reason']=entry['reason']
        else:
            try:
                if part=='latency':base.update(status='measured',data=latency_stats(entry['output'],session['latency']['fps']))
                else:
                    base=_execute(entry,runner,out,runs,reuse)
                    if base['status']=='not measured':result['failed'].append(part)
            except Exception as error:  # one part never takes the others with it
                base['reason']=f'{type(error).__name__}: {error}'[:400]
                if part!='latency':result['failed'].append(part)
        base['source']=entry['output'] if base['data'] is not None or base['status']=='refused' else None
        base['command']=None if entry['argv'] is None else subprocess.list2cmdline(['python',*entry['argv']])
        base['synthetic']=session['synthetic'] or _synthetic(part,base['data'],twin)
        result['synthetic']=result['synthetic'] or base['synthetic'];result['parts'][part]=base
        data=base['data'] or {}
        if part.startswith('tracks') and (data.get('provenance') or {}).get('lidar_only') not in (None,session['lidar_only']):
            notes.append(f'{part}: the result on disk was made {"without" if data["provenance"]["lidar_only"] else "with"} the camera, unlike the session file.')
        (out/RECORD).write_text(json.dumps(runs,indent=2),encoding='utf-8')
    (out/f'{PAGE}.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    (out/f'{PAGE}.html').write_text(page(result),encoding='utf-8')
    return result


def _synthetic(part,data,twin):
    """Whether this part's result rests on made-up inputs, as far as the files say."""
    if data is None:return False
    if part.startswith('tracks'):return bool((data.get('provenance') or {}).get('synthetic'))
    if part=='change_report':return str(data.get('evidence','')).startswith('SYNTHETIC')
    if part=='landmarks':return bool((data.get('twin') or {}).get('any_synthetic'))
    return part=='survey' and bool((twin or {}).get('any_synthetic'))


# --- page ------------------------------------------------------------------------------------------------------------

STYLE='''@page{size:A4;margin:14mm}*{box-sizing:border-box}body{font:15px/1.45 system-ui,"Segoe UI",sans-serif;color:#111;background:#fff;max-width:900px;margin:24px auto;padding:0 16px}
h1{font-size:25px;margin:0}h2{font-size:17px;margin:22px 0 6px;border-bottom:2px solid #111;padding-bottom:3px}p{margin:6px 0}table{border-collapse:collapse;width:100%;margin:6px 0}
th,td{border-bottom:1px solid #cfd6de;padding:4px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th,td:first-child{overflow-wrap:normal}.tag{font-size:12px;font-weight:600;border:1.5px solid #111;border-radius:4px;padding:0 6px;margin-left:6px;white-space:nowrap}
.warn{border:2px solid #111;padding:8px 12px;margin:12px 0}.miss{font-weight:600}.from,.small{font-size:12px;color:#333;overflow-wrap:anywhere}tr,h2{break-inside:avoid}h2{break-after:avoid}
@media print{body{margin:0;padding:0;max-width:none;font-size:11pt}.from,.small,.tag{font-size:9pt}}'''


def _e(value):return html.escape(str(value))


def _f(value,spec='.1f',unit='',why='no value in the result'):
    return f'not measured: {why}' if value is None else format(value,spec)+unit


def _pct(value):return _f(None if value is None else 100*value,'.0f',' %')


def _table(rows,head=None):
    cells=lambda row,tag:''.join(f'<{tag}>{_e(v)}</{tag}>' for v in row)
    return '<table>'+(f'<tr>{cells(head,"th")}</tr>' if head else '')+''.join(f'<tr>{cells(row,"td")}</tr>' for row in rows)+'</table>'


def _list(lines):return '<ul class="small">'+''.join(f'<li>{_e(l)}</li>' for l in lines)+'</ul>' if lines else ''


def _track_rows(part,data,session):
    m=data['metrics'];mode=data['mode'];seen=m.get('distinct_person_ids');nobody='no person track at all'
    asked=session['empty_parked_seconds'] if part=='tracks_empty_parked' else (session['walk_parts'][mode] or {}).get('seconds')
    rows=[('Seconds asked / scored',f'{_f(asked,"g")} / {_f(m.get("duration_s"),".1f")}'),('Frames',_f(m.get('frames'),'d'))]
    if mode=='empty':
        rows+=[('Phantom person or cart tracks',_f(m.get('fp_tracks'),'d')),('per minute',_f(m.get('fp_tracks_per_min'),'.2f')),
               ('of them person tracks',_f(m.get('person_fp_tracks'),'d')),('Longest phantom track',_f(m.get('longest_fp_track_s'),'.1f',' s')),('Frames with a phantom',_f(m.get('frames_with_fp'),'d'))]
    elif mode in ('walk','crossing'):
        if mode=='walk':rows+=[('Frames with exactly one person',_pct(m.get('fraction_one_person'))),('with nobody',_pct(m.get('fraction_no_person'))),('with several',_pct(m.get('fraction_several_people')))]
        else:rows+=[('Frames with exactly two people',_pct(m.get('fraction_two_people'))),('Most at once',_f(m.get('max_simultaneous'),'d'))]
        for label,key,spec,unit in (('Person ids seen','distinct_person_ids','d',''),('ID switches','id_switches','d',''),('Gaps with nobody tracked','fragments','d',''),('Longest gap','longest_gap_s','.1f',' s')):
            rows.append((label,f'not measured: {nobody}' if not seen and key!='distinct_person_ids' else _f(m.get(key),spec,unit)))
        line=session['lines']['walk' if mode=='walk' else 'cross'];why=f'no {"walk" if mode=="walk" else "cross"} line in the session file' if not line else nobody
        rows+=[('Distance from the taped line, median',_f(m.get('lateral_median_m'),'.2f',' m',why)),('Distance from the taped line, p95',_f(m.get('lateral_p95_m'),'.2f',' m',why))]
    else:
        none=f'none: no person track held for {m.get("min_frames")} frames'
        rows+=[('Farthest sustained range',none if m.get('max_range_m') is None else f'{m["max_range_m"]:.2f} m'),
               ('Range at the end of the longest continuous detection',none if m.get('last_continuous_range_m') is None else f'{m["last_continuous_range_m"]:.2f} m')]
    return rows


def _headline(part,entry,session):
    """The one line of the summary table."""
    status,data=entry['status'],entry['data']
    if status in NEEDS_WORD:return f'{status}: {entry["reason"]}'
    if part=='landmarks':
        a=data['summary']['all'];text=f'{a["n"]} spans, RMSE {_f(a["rmse_mm"],".1f"," mm")}, bias {_f(a["bias_mm"],"+.1f"," mm")}, worst {_f(a["max_abs_mm"],".1f"," mm")}'
        return text+(f'; {entry["reason"]}' if status=='partial' else '')
    if part=='latency':return f'median {data["median_ms"]:.0f} ms, p95 {data["p95_ms"]:.0f} ms, {data["n"]} of {data["trials"]} trials read'
    if part=='change_report':return f'{len(data["moved"])} moved, {len(data["appeared"])} appeared, {len(data["disappeared"])} gone; {data["unseen_share"]:.1%} of the earlier scan not seen again'
    if part=='survey':
        r=data['results'];return 'length '+_survey(r['length_m'],' m')+', width '+_survey(r['width_m'],' m')+', ceiling '+_survey(r['ceiling_height_m'],' m')
    m=data['metrics'];mode=data['mode']
    if mode=='empty':return f'{m["fp_tracks"]} phantom tracks in {_f(m.get("duration_s"),".0f"," s")}'
    if mode=='walk':return f'exactly one person in {_pct(m.get("fraction_one_person"))} of frames, '+(f'{m["id_switches"]} ID switches' if m.get('distinct_person_ids') else 'no person track at all')
    if mode=='crossing':return f'exactly two people in {_pct(m.get("fraction_two_people"))} of frames, '+(f'{m["id_switches"]} ID switches' if m.get('distinct_person_ids') else 'no person track at all')
    return 'no sustained detection' if m.get('max_range_m') is None else f'sustained to {m["max_range_m"]:.2f} m'


def _survey(entry,unit):
    if entry.get('value') is None:return f'not measured: {entry.get("reason","no value")}'
    text=f'{entry["value"]:.2f}{unit}'
    if 'not_seen_m2' in entry:return f'at least {text}, at most {entry["at_most_m2"]:.2f}{unit} (occupied {entry["occupied_m2"]:.2f}, not seen {entry["not_seen_m2"]:.2f})'
    return text+f' +/- {entry["uncertainty"]:.2f}{unit}'+(f' ({entry["note"]})' if 'note' in entry else '')


def _body(part,entry,session):
    status,data=entry['status'],entry['data']
    if status=='refused':
        return f'<p class="miss">refused: {_e(entry["reason"])}</p><p>No list of changes is given, and none can be read from this.</p>' if part=='change_report' else f'<p class="miss">refused: {_e(entry["reason"])}</p>'
    if status=='not measured':return f'<p class="miss">not measured: {_e(entry["reason"])}</p>'
    if part=='landmarks':
        rows=[(r['name'],f'{r["from"]} to {r["to"]}',_f(r.get('tape_mean_mm'),'.1f'),_f(r.get('twin_mm'),'.1f',why='not scored'),_f(r.get('signed_error_mm'),'+.1f',why='not scored'),
               'tapes disagree' if r.get('tape_flagged') else 'ok') for r in data['spans']]
        summary=[(label,s['n'],*(_f(s[k],spec,why='no spans in this group') for k,spec in (('bias_mm','+.1f'),('rmse_mm','.1f'),('max_abs_mm','.1f'))))
                 for label,s in ((l,data['summary'][k]) for l,k in (('All spans','all'),('Without flagged tape pairs','clean'),('Over 3 m','over_3m')))]
        note=f'<p class="miss">{_e(entry["reason"])}</p>' if status=='partial' else ''
        return note+_table(summary,('Group','n','Bias (mm)','RMSE (mm)','Worst (mm)'))+_table(rows,('Span','Points','Tape mean (mm)','Twin (mm)','Error (mm)','Tape'))+_list([*data.get('warnings',()),data.get('honesty','')])
    if part=='latency':
        rows=[('Trials read',f'{data["n"]} of {data["trials"]}'),('Median',f'{data["median_ms"]:.0f} ms'),('95th percentile',f'{data["p95_ms"]:.0f} ms'),
              ('Range',f'{data["min_ms"]:.0f} to {data["max_ms"]:.0f} ms'),('One frame',f'{data["one_frame_ms"]:.1f} ms at {data["fps"]:g} frames a second')]
        if data['unread']:rows.append(('Not readable (left out)','trials '+', '.join(data['unread'])))
        return _table(rows)+_list(['From foot over the line to the warning on screen: sensors, link, processing, browser and screen. Not LED latency and not a safety figure.'])
    if part=='change_report':
        items=[(kind,' x '.join(f'{v:.2f}' for v in g.get('size',[])[:2]),', '.join(f'{v:.2f}' for v in g.get('centre',g.get('to',[]))[:2]))
               for kind,key in (('moved','moved'),('appeared','appeared'),('gone','disappeared')) for g in data[key]]
        return (f'<p>{_e(_headline(part,entry,session))}.</p>'+(_table(items,('What','Size (m)','Position x, y (m)')) if items else '')+
                f'<p>{_e(data.get("evidence",""))}</p>'+_list(data.get('limits',()))+'<p class="small">Plan of the room: change_report.html beside the result.</p>')
    if part=='survey':
        r=data['results'];rows=[(label,_survey(r[key],unit)) for label,key,unit in (('Length','length_m',' m'),('Width','width_m',' m'),('Ceiling height','ceiling_height_m',' m'),
            ('Floor area','floor_area_m2',' m2'),('Free floor','free_floor_area_m2',' m2'))]
        walls=[(w['name'],'not measured: length not given' if w['length_m'] is None else f'{w["length_m"]:.2f} m',f'{w["seen_length_fraction"]:.0%}') for w in data.get('walls',())]
        return (_table(rows)+(_table(walls,('Wall','Between corners','Of the length seen')) if walls else '')+
                _list([*data.get('notes',()),'+/- is an allowance checked on made-up rooms, not an accuracy measured in this room. Check with a tape.']))
    p=data.get('provenance') or {}
    return (_table(_track_rows(part,data,session))+f'<p class="small">Tracker profile {_e(p.get("config","not recorded"))}. Offline replay of the recording; track-level counts, not MOTA/HOTA.</p>'+
            _list(data.get('does_not_show',())))


def _comparison(result):
    parts=result['parts'];rows=[]
    for mode in ('empty','walk','crossing'):
        pair=[parts[f'tracks_{mode}'],parts[f'tracks_{mode}_stable']]
        rows.append((mode,*(_headline(f'tracks_{mode}',p,result['session']) for p in pair),
                     ' and '.join(Path(p['source']).name for p in pair if p['source']) or 'no result file'))
    return ('<h2>Default tracker against stable_people</h2>'+_table(rows,('Part','Default','stable_people','From'))+
            '<p class="small">The runbook turns stable_people on by default only if these show fewer ID switches and no lower share of frames with the right number of people.</p>')


def page(result):
    """One HTML file with nothing to fetch; every text is escaped."""
    session=result['session'];parts=result['parts']
    tags=lambda synthetic:''.join(f'<span class="tag">{_e(t)}</span>' for t in (*result['labels'],*(('SYNTHETIC',) if synthetic else ())))
    out=[f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{_e(result["title"])}</title><style>{STYLE}</style>',
         f'<h1>{_e(result["title"])}</h1><p>{tags(result["synthetic"])}</p>']
    if result['synthetic']:out.append('<div class="warn"><b>SYNTHETIC.</b> At least one input below is made up (simulated). Those figures say nothing about a real room.</div>')
    out.append(f'<p class="small">Written {_e(result["written"])}. hardware_verified stays false. A figure that is missing says why; "refused" means a tool would not give a result.</p>')
    if result['warnings']:out.append('<div class="warn"><b>Check:</b>'+_list(result['warnings'])+'</div>')
    out.append('<h2>Summary</h2>'+_table([(TITLES[k],_headline(k,v,session)+(' [SYNTHETIC]' if v['synthetic'] else ''),v['source'] or 'no result file') for k,v in parts.items()],('Score','Result','From')))
    for part,entry in parts.items():
        out.append(f'<section id="{part}"><h2>{_e(TITLES[part])} {tags(entry["synthetic"])}</h2>')
        if entry['reused']:out.append(f'<p class="small">{_e(entry["reused"])}</p>')
        out.append(_body(part,entry,session))
        if entry['source']:out.append(f'<p class="from">From: {_e(entry["source"])}</p>')
        out.append('</section>')
    out.append(_comparison(result)+'</html>')
    return ''.join(out)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('session',nargs='?',help='session file (JSON)');p.add_argument('--example',metavar='PATH',help='write a documented example session file and stop')
    p.add_argument('--skip',nargs='+',default=[],choices=[*PARTS,*GROUPS],metavar='PART',help='parts not to run')
    p.add_argument('--reuse',action='store_true',help='keep results already on disk when their command and inputs are unchanged')
    a=p.parse_args(argv)
    if a.example:
        try:
            Path(a.example).parent.mkdir(parents=True,exist_ok=True)
            with open(a.example,'x',encoding='utf-8',newline='\n') as stream:stream.write(json.dumps({'_help':HELP,**EXAMPLE},indent=2)+'\n')
        except FileExistsError:print(f'error: {a.example} exists; it is not overwritten',file=sys.stderr);return 2
        print(f'wrote {a.example}: fill it in, then run python tools/score_session.py {a.example}');return 0
    if not a.session:p.error('give a session file, or --example PATH')
    try:session=load_session(a.session);result=run_session(session,skip=a.skip,reuse=a.reuse)
    except SessionError as error:print(f'error: {error}',file=sys.stderr);return 2
    for part,entry in result['parts'].items():print(f'{part}: {entry["status"]}'+(f' ({entry["reason"]})' if entry['reason'] else ''))
    print(f'wrote {Path(session["output"])/(PAGE+".html")} and {PAGE}.json'+(f'; FAILED: {", ".join(result["failed"])}' if result['failed'] else ''))
    return 1 if result['failed'] else 0


if __name__=='__main__':raise SystemExit(main())
