"""tools/score_session.py: one session file in, the after-session tools run, one page of scores out.

Most tests replace the tools with a stub that writes what each tool writes; one runs the real landmark scorer and change
report on SYNTHETIC inputs. None of this says anything about a real room.
"""
import json,re,shlex,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
NOT=re.compile(r'not measured: \S')


def mod():
    from tools import score_session
    return score_session


def inputs(tmp_path,**extra):
    """A session file whose every input exists (empty stand-ins: the stub tools never read them)."""
    for name in ('empty','walks','twin','before','after'):(tmp_path/name).mkdir(exist_ok=True)
    (tmp_path/'twin'/'bundle_manifest.json').write_text(json.dumps({'map_revision':'r1','source_provenance':{'any_synthetic':False,'calibrations':[]}}),encoding='utf-8')
    (tmp_path/'spans.csv').write_text('name,from,to,tape1_mm,tape2_mm\ndoor,A,B,900,902\n',encoding='utf-8')
    (tmp_path/'points.txt').write_text('name,x,y,z\nA,0,0,1\nB,0.91,0,1\n',encoding='utf-8')
    (tmp_path/'latency.csv').write_text('trial,frames,note\n1,24,\n2,36,\n3,48,\n4,,hidden by the walker\n5,60,\n',encoding='utf-8')
    p=lambda name:(tmp_path/name).as_posix()
    session={'title':'Test session','link':'Wi-Fi','lidar_only':True,'lidar_height_m':.2,'calibration':None,
        'recordings':{'empty_parked':p('empty'),'walks':p('walks')},'twin':p('twin'),'lines':{'walk':'-1,2,4,2','cross':'1,0,1,4'},
        'spans':p('spans.csv'),'points':p('points.txt'),'latency':{'sheet':p('latency.csv'),'fps':240},
        'change_pair':{'before':p('before'),'after':p('after')},'output':p('out'),**extra}
    path=tmp_path/'session.json';path.write_text(json.dumps(session),encoding='utf-8');return path


def option(argv,flag):
    for i,word in enumerate(argv):
        if word==flag:return argv[i+1]
        if word.startswith(flag+'='):return word.split('=',1)[1]


class Stub:
    """Writes what each tool writes, in its format; codes={part of an output path: exit code} makes one fail."""
    def __init__(self,codes={},refusal='the scans do not fit as rigid bodies',synthetic=False,silent=()):
        self.calls=[];self.codes=codes;self.refusal=refusal;self.synthetic=synthetic;self.silent=silent

    def __call__(self,argv,log):
        self.calls.append(argv);script=Path(argv[0]).stem;code=0
        out=Path(option(argv,'--output') or option(argv,'--out'))
        for key,value in self.codes.items():
            if key in out.as_posix():code=value
        if any(key in out.as_posix() for key in self.silent):return code,'Traceback\nMemoryError: out of memory'
        def put(path,data):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(data),encoding='utf-8')
        if script=='score_tracks':
            if code:return code,'ValueError: No frames inside the requested window'
            mode=option(argv,'--mode');metrics={'frames':100,'duration_s':10.,'confirmed_tracks':2,'fp_tracks':0,'frames_with_fp':0,'fp_tracks_per_min':0.,
                'longest_fp_track_s':0.,'person_fp_tracks':0,'distinct_person_ids':2,'id_switches':1,'fragments':1,'longest_gap_s':1.5,
                'fraction_one_person':.75,'fraction_no_person':.2,'fraction_several_people':.05,'fraction_two_people':.5,'max_simultaneous':2,
                'max_range_m':4.25,'min_frames':5,'last_continuous_range_m':3.5}
            if option(argv,'--line'):metrics.update(lateral_samples=90,lateral_median_m=.12,lateral_p95_m=.3)  # as the tool: only with a line
            put(out,{'tool':'score_tracks','mode':mode,'metrics':metrics,'does_not_show':['No per-frame ground truth.'],
                'provenance':{'synthetic':self.synthetic,'lidar_only':'--lidar-only' in argv,'config':'hotspot.yaml'}})
        elif script=='score_landmarks':
            if code==1:return code,'error'
            row={'name':'door','from':'A','to':'B','tape_mean_mm':901.,'twin_mm':910.,'signed_error_mm':9.,'status':'scored','tape_flagged':False}
            summary={'n':1,'bias_mm':9.,'rmse_mm':9.,'max_abs_mm':9.,'mean_abs_mm':9.}
            put(out,{'tool':'tools/score_landmarks.py','spans':[row],'summary':{'all':summary,'clean':summary,'over_3m':{'n':0,'rmse_mm':None,'bias_mm':None,'max_abs_mm':None,'mean_abs_mm':None}},
                'missing_points':['C'] if code==2 else [],'warnings':[],'honesty':'Span lengths compare the twin with a tape.','twin':{'any_synthetic':self.synthetic}})
        elif script=='change_report':
            report={'before':'before','after':'after','evidence':('SYNTHETIC scans.' if self.synthetic else 'Real scans.'),'limits':['A limit.']}
            if code==2:report['refused']=self.refusal
            elif code:return code,'change report: cannot read'
            else:report.update(moved=[{'size':[.5,.5,.8]}],appeared=[],disappeared=[],unseen_share=.12,later_unseen_share=.05)
            put(out/'change_report.json',report)
        elif script=='room_survey':
            if code:return code,'room_survey.py: error: --out must be outside the scan folder'
            value=lambda v:{'value':v,'uncertainty':.05}
            put(out/'survey.json',{'results':{'length_m':value(8.01),'width_m':value(5.6),'ceiling_height_m':{'value':None,'reason':'too little ceiling was seen'},
                'floor_area_m2':value(44.8),'free_floor_area_m2':{**value(30.),'at_most_m2':33.,'occupied_m2':8.,'not_seen_m2':3.}},'walls':[],'notes':['A survey note.']})
        return code,''


def run(tmp_path,stub=None,session=None,**options):
    s=mod();loaded=s.load_session(session or inputs(tmp_path));stub=stub or Stub()
    result=s.run_session(loaded,runner=stub,**options)
    out=Path(loaded['output']);page=(out/'session_scores.html').read_text(encoding='utf-8')
    assert json.loads((out/'session_scores.json').read_text(encoding='utf-8'))==result
    return result,page,stub


def text_of(page):return re.sub(r'\s+',' ',re.sub(r'<[^>]+>',' ',re.sub(r'<style.*?</style>','',page,flags=re.S)))


def part_html(page,part):
    found=re.search(rf'<section id="{part}".*?</section>',page,re.S);assert found,f'no section {part}';return text_of(found[0])


def test_the_example_is_a_session_file_the_tool_accepts(tmp_path,capsys):
    s=mod();path=tmp_path/'example.json'
    assert s.main(['--example',str(path)])==0
    loaded=s.load_session(path)
    written=json.loads(path.read_text(encoding='utf-8'))
    assert written['_help'] and set(written['_help'])>={k for k in written if not k.startswith('_')},'every field is explained'
    assert loaded['walk_parts']=={'empty':{'start_s':0,'seconds':60},'walk':{'start_s':60,'seconds':120},'crossing':{'start_s':180,'seconds':90},'radial':{'start_s':270,'seconds':90}}
    before=path.read_bytes();assert s.main(['--example',str(path)])==2 and path.read_bytes()==before,'never overwrites a filled-in file'


def test_a_mistyped_key_is_an_error_not_a_missing_score(tmp_path):
    s=mod();path=inputs(tmp_path,recordngs={})
    with pytest.raises(s.SessionError,match='recordngs'):s.load_session(path)
    with pytest.raises(s.SessionError,match='walk_parts.*crosing'):s.load_session(inputs(tmp_path,walk_parts={'crosing':{'start_s':1}}))
    with pytest.raises(s.SessionError,match='calibration'):s.load_session(inputs(tmp_path,calibration='c.json'))  # with lidar_only
    assert s.main([str(path)])==2


def runbook_commands(placeholders):
    """{(script, mode or name of the output): (positionals, {flag: value})} of the scoring commands of docs/SCORING.md and the runbook."""
    text='\n'.join((ROOT/'docs'/name).read_text(encoding='utf-8') for name in ('SCORING.md','LAB_DAY.md'));found=[]
    for block in re.findall(r'^```powershell[ \t]*\n(.*?)^```',text.replace('\r\n','\n'),re.S|re.M):
        for line in block.splitlines():
            if not re.search(r'tools/(score_landmarks|score_tracks|change_report)\.py',line):continue
            line=re.sub(r'<([A-Z_]+)>',lambda m:placeholders[m[1]],line.replace('$env:USERPROFILE',Path.home().as_posix()))
            found.append(shlex.split(line.replace('\\','/'))[1:])
    return found


def shape(argv):
    script=Path(argv[0]).name;positional=[];flags={};words=list(argv[1:])
    while words:
        word=words.pop(0)
        if not word.startswith('--'):positional.append(Path(word).as_posix());continue
        flag,eq,value=word.partition('=')
        if not eq and words and not words[0].startswith('--'):value=words.pop(0)
        flags[flag]=value.replace('\\','/')
    if script=='change_report.py':flags.pop('--output')  # the page keeps its own folder
    return script,tuple(positional),tuple(sorted(flags.items()))


@pytest.mark.parametrize('lidar_only',[True,False])
def test_the_commands_are_the_runbooks(tmp_path,lidar_only):
    s=mod();home=Path.home().as_posix();calibration='config/calibration_extrinsics_640x400.json'
    session={'lidar_only':lidar_only,'calibration':None if lidar_only else calibration,'lidar_height_m':.2,
        'recordings':{'empty_parked':'~/aethertwin_rec/self_mask_jan27','walks':'~/aethertwin_rec/walks_jan27'},'twin':'~/aethertwin_twin_jan27',
        'lines':{'walk':'-1.0,2.0,4.0,2.0','cross':'1.0,0.0,1.0,4.0'},'spans':'reports/lab_jan27/spans.csv','points':'reports/lab_jan27/points.txt',
        'change_pair':{'before':'~/aethertwin_rec/change_before_jan27','after':'~/aethertwin_rec/change_after_jan27'},'output':'reports/lab_jan27'}
    path=tmp_path/'s.json';path.write_text(json.dumps(session),encoding='utf-8')
    built={shape(p['argv']) for p in s.plan(s.load_session(path)) if p['argv'] and p['id']!='survey'}
    expected=set()
    for argv in runbook_commands({'LIDAR_H':'0.2','WALK_LINE':'-1.0,2.0,4.0,2.0','CROSS_LINE':'1.0,0.0,1.0,4.0'}):
        script=Path(argv[0]).name
        if script=='score_tracks.py':  # the runbook says in words: add these on their path
            if lidar_only:argv=argv+['--lidar-only']
            elif any('self_mask' in word for word in argv):argv=argv+['--calibration',calibration]
        expected.add(shape(argv))
    assert len(expected)>=10,'the runbook lost its scoring commands'
    assert built==expected,f'only in the runbook: {expected-built}\nonly in the tool: {built-expected}'
    survey=[p for p in s.plan(s.load_session(path)) if p['id']=='survey'][0]['argv']
    assert survey[:2]==['tools/room_survey.py',f'{home}/aethertwin_twin_jan27'] and option(survey,'--out')=='reports/lab_jan27/survey'


def test_every_score_is_on_the_page_with_the_file_it_came_from(tmp_path):
    result,page,stub=run(tmp_path);parts=result['parts']
    assert len(stub.calls)==11 and {v['status'] for v in parts.values()}=={'measured'}
    for part,data in parts.items():
        assert data['source'] and Path(data['source']).name in part_html(page,part),part
    assert result['labels']==['Wi-Fi','LiDAR-only'] and 'Wi-Fi' in page and 'LiDAR-only' in page
    assert 'SYNTHETIC' not in page and result['synthetic'] is False
    assert '9.0' in part_html(page,'landmarks') and '1 moved' in part_html(page,'change_report') and '8.01' in part_html(page,'survey')
    assert 'not measured: too little ceiling was seen' in part_html(page,'survey')
    assert '75' in part_html(page,'tracks_walk') and '4.25' in part_html(page,'tracks_radial')


def test_latency_statistics_come_from_the_trial_frame_counts(tmp_path):
    result,page,_=run(tmp_path);data=result['parts']['latency']['data']
    assert (data['trials'],data['n'],data['fps'])==(5,4,240)
    assert data['median_ms']==pytest.approx(175.) and data['p95_ms']==pytest.approx(242.5) and (data['min_ms'],data['max_ms'])==(100.,250.)
    text=part_html(page,'latency');assert '175' in text and '4 of 5' in text and 'latency.csv' in text


@pytest.mark.parametrize('rows,says',[('trial,frames\n1,abc\n','trial 1'),('trial,frames\n1,-3\n','trial 1'),('trial,foot\n1,3\n','frames'),('trial,frames\n1,\n','no trial')])
def test_a_bad_latency_sheet_gives_no_figure(tmp_path,rows,says):
    session=inputs(tmp_path);(tmp_path/'latency.csv').write_text(rows,encoding='utf-8')
    result,page,_=run(tmp_path,session=session);part=result['parts']['latency']
    assert part['status']=='not measured' and says in part['reason'] and part['data'] is None


def test_a_missing_input_says_not_measured_with_the_reason_and_runs_nothing(tmp_path):
    path=tmp_path/'session.json';path.write_text(json.dumps({'lidar_only':True,'output':(tmp_path/'out').as_posix()}),encoding='utf-8')
    result,page,stub=run(tmp_path,session=path)
    assert not stub.calls and len(result['parts'])==12
    for part,data in result['parts'].items():
        assert data['status']=='not measured' and data['reason'] and data['data'] is None,part
        assert NOT.search(part_html(page,part)),part
    gone=inputs(tmp_path,twin=(tmp_path/'no_such_twin').as_posix(),lines={'walk':None,'cross':None})
    result,page,stub=run(tmp_path,session=gone)
    assert 'no_such_twin' in result['parts']['tracks_walk']['reason'] and result['parts']['change_report']['status']=='measured'
    assert [Path(c[0]).stem for c in stub.calls]==['change_report']


def test_without_a_taped_line_the_distance_is_not_measured(tmp_path):
    result,page,stub=run(tmp_path,session=inputs(tmp_path,lines={'walk':None,'cross':None}))
    assert not any(option(c,'--line') for c in stub.calls)
    assert 'not measured: no walk line' in part_html(page,'tracks_walk')


def test_the_camera_path_needs_the_calibration_for_the_recording_made_before_it(tmp_path):
    result,page,stub=run(tmp_path,session=inputs(tmp_path,lidar_only=False))
    assert result['parts']['tracks_empty_parked']['status']=='not measured' and 'calibration' in result['parts']['tracks_empty_parked']['reason']
    assert result['parts']['tracks_walk']['status']=='measured' and 'LiDAR-only' not in result['labels']


@pytest.mark.parametrize('part,key',[('change_report','change_report'),('survey','out/survey')])
def test_exit_code_2_is_a_refusal_never_nothing_changed(tmp_path,part,key):
    result,page,_=run(tmp_path,Stub(codes={key:2}))
    data=result['parts'][part];assert data['status']=='refused' and data['reason']
    text=part_html(page,part);assert f'refused: {data["reason"]}' in text
    assert not re.search(r'nothing changed|no change|\b0 moved|8\.01',text,re.I)


def test_one_failing_tool_does_not_stop_the_others_and_old_results_are_not_shown(tmp_path):
    session=inputs(tmp_path);run(tmp_path,session=session)  # leaves a good result of every tool on disk
    result,page,stub=run(tmp_path,Stub(silent=('tracks_walk.json','change_report')),session=session)
    assert len(stub.calls)==11
    for part in ('tracks_walk','change_report'):
        data=result['parts'][part];assert data['status']=='not measured' and 'MemoryError' in data['reason'] and data['data'] is None
        assert '1 moved' not in part_html(page,part)
    assert result['parts']['survey']['status']=='measured' and result['failed']==['tracks_walk','change_report']


def test_a_crashing_runner_is_one_part_not_the_run(tmp_path):
    def broken(argv,log,stub=Stub()):
        if 'score_landmarks' in argv[0]:raise OSError('cannot start')
        return stub(argv,log)
    result,_,_=run(tmp_path,broken)
    assert 'cannot start' in result['parts']['landmarks']['reason'] and result['parts']['survey']['status']=='measured'


def test_missing_points_are_named_and_the_rest_is_scored(tmp_path):
    result,page,_=run(tmp_path,Stub(codes={'landmarks':2}))
    assert result['parts']['landmarks']['status']=='partial' and 'C' in result['parts']['landmarks']['reason']
    assert 'not scored' in part_html(page,'landmarks') and 'landmarks' not in result['failed']


def test_parts_can_be_skipped_and_results_reused(tmp_path):
    session=inputs(tmp_path)
    result,_,stub=run(tmp_path,session=session,skip=('tracks','survey'))
    assert [Path(c[0]).stem for c in stub.calls]==['score_landmarks','change_report']
    assert result['parts']['survey']['reason']=='skipped on request' and result['parts']['tracks_radial']['status']=='not measured'
    result,page,stub=run(tmp_path,session=session,reuse=True,skip=('stable',))
    assert [Path(c[0]).stem for c in stub.calls]==['score_tracks']*5+['room_survey']
    assert result['parts']['landmarks']['reused'] and 'reused' in part_html(page,'landmarks')
    (tmp_path/'spans.csv').write_text('name,from,to,tape1_mm,tape2_mm\ndoor,A,B,900,903\n',encoding='utf-8')
    _,_,stub=run(tmp_path,session=session,reuse=True,skip=('stable',))
    assert [Path(c[0]).stem for c in stub.calls]==['score_landmarks'],'a changed input is scored again'


def test_a_failed_run_is_not_reused(tmp_path):
    session=inputs(tmp_path);run(tmp_path,session=session);run(tmp_path,Stub(silent=('tracks_walk.json',)),session=session)
    result,_,stub=run(tmp_path,session=session,reuse=True)
    assert len(stub.calls)==1 and result['parts']['tracks_walk']['status']=='measured'


def test_synthetic_inputs_are_marked(tmp_path):
    result,page,_=run(tmp_path,Stub(synthetic=True))
    assert result['synthetic'] is True and 'SYNTHETIC' in text_of(page.split('<section')[0])
    for part in ('landmarks','tracks_walk','change_report'):assert 'SYNTHETIC' in part_html(page,part),part
    result,page,_=run(tmp_path,session=inputs(tmp_path,synthetic=True))
    assert result['synthetic'] is True and 'SYNTHETIC' in part_html(page,'latency')


def test_all_text_on_the_page_is_escaped(tmp_path):
    result,page,_=run(tmp_path,Stub(codes={'change_report':2},refusal='<script>alert(1)</script>'),session=inputs(tmp_path,title='<img src=x> & co',link='<b>wired</b>'))
    assert '<script>' not in page and '<img' not in page and '<b>wired' not in page and '&lt;img src=x&gt; &amp; co' in page


def test_the_output_folder_must_not_be_inside_an_input(tmp_path):
    s=mod();path=inputs(tmp_path,output=(tmp_path/'twin'/'scores').as_posix())
    with pytest.raises(s.SessionError,match='output'):s.load_session(path)


def test_the_real_tools_on_synthetic_inputs(tmp_path):
    sys.path.insert(0,str(ROOT/'tests'));sys.path.insert(0,str(ROOT/'tools'))
    from test_change_report_tool import room,save_recording,stand
    import numpy as np
    size,fixed=room()
    for name,seed in (('before',1),('after',2)):save_recording(tmp_path/name,size,np.array(fixed),seed,stand(4.,4.,0.))
    (tmp_path/'spans.csv').write_text('name,from,to,tape1_mm,tape2_mm\ndoor,A,B,900,902\nwall,A,C,4000,4002\n',encoding='utf-8')
    (tmp_path/'points.txt').write_text('name,x,y,z\nA,0,0,1\nB,0.91,0,1\nC,4.0,0,1\n',encoding='utf-8')
    from room_survey_trials import make_survey_room,scan  # a twin of one made-up room, seen from one spot
    wide,boxes,_=make_survey_room(521);points,sensors,_,_=scan(521,wide,boxes,1);(tmp_path/'twin').mkdir();pose=np.eye(4);pose[:3,3]=sensors[0]
    np.savez_compressed(tmp_path/'twin'/'measured_map.npz',points=points,floor_transform=np.eye(4),poses=pose[None],voxel_size=.08)
    (tmp_path/'twin'/'reconstruction.json').write_text(json.dumps({'floor_fit':{'method':'declared_lidar_height','declared_lidar_height_m':.2},'source_provenance':{'any_synthetic':True,'calibrations':[]}}),encoding='utf-8')
    p=lambda name:(tmp_path/name).as_posix()
    path=tmp_path/'session.json';path.write_text(json.dumps({'synthetic':True,'lidar_only':True,'lidar_height_m':.2,'twin':p('twin'),'spans':p('spans.csv'),'points':p('points.txt'),
        'change_pair':{'before':p('before'),'after':p('after')},'output':p('out')}),encoding='utf-8')
    s=mod();assert s.main([str(path)])==0
    result=json.loads((tmp_path/'out'/'session_scores.json').read_text(encoding='utf-8'));parts=result['parts']
    assert parts['landmarks']['status']=='measured' and parts['landmarks']['data']['summary']['all']['n']==2
    assert parts['change_report']['status']=='measured',parts['change_report']['reason']
    assert parts['change_report']['data']['evidence'].startswith('SYNTHETIC')
    assert parts['survey']['status']=='measured',parts['survey']['reason']
    assert parts['survey']['data']['results']['ceiling_height_m']['value'] and parts['survey']['synthetic']  # one spot: not every wall is seen
    assert parts['tracks_walk']['status']=='not measured' and (tmp_path/'out'/'session_scores.html').is_file()


def test_headings_and_row_labels_are_not_broken_inside_a_word():
    # Seen on the printed page: "Point s", "empt y". Only the long paths in the other cells may break anywhere.
    style=mod().STYLE
    assert style.index('th,td:first-child{overflow-wrap:normal}')>style.index('overflow-wrap:anywhere')
