"""tools/lab_guide.py runs the commands of docs/LAB_DAY.md and no others, asks each number once, and resumes."""
import json,random,re,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT/'tests'))
import lab_guide as tool
from test_lab_runbook import PLACEHOLDERS,commands

TEXT=(ROOT/'docs/LAB_DAY.md').read_text(encoding='utf-8')
VALUES={**PLACEHOLDERS}


class Day:
    """A made-up operator: answers from a function, commands only written down."""
    def __init__(self,tmp_path,answer=lambda q:None,code=lambda line:2 if 'join_stops' in line else 0,there=()):
        self.asked=[];self.said=[];self.ran=[];self.clock=1000.;self.answer=answer;self.code=code
        def ask(q):
            self.asked.append(q)
            if len(self.asked)>2000:raise AssertionError(f'asked for ever: {q}')
            given=self.answer(q)
            if given is not None:return given
            if '[a] for all' in q:return 'o'
            if '[u] use' in q:return 'k'
            name=re.search(r'(\w+) = $',q)
            return VALUES[name[1]] if name else 'l' if 'LiDAR-only' in q else 'y' if q.startswith(('[y]','Only if')) else ''
        def run(lang,line):self.ran.append(line);self.clock+=60;return self.code(line)
        self.make=lambda:tool.Guide(state=tmp_path/'g.json',ask=ask,say=lambda t:self.said.append(t),run=run,now=lambda:self.clock,exists=lambda p:p.name in there)


def expected(path):
    """Every command of the steps and the two sections after them, on one path, straight from the markdown."""
    other='*Calibrated:*' if path=='l' else '*LiDAR-only:*';text=re.split(r'^## The steps$',TEXT.replace('\r\n','\n'),flags=re.M)[1]
    text=re.sub(re.escape(other)+r'\s*```\w+\n.*?^```','',text,flags=re.S|re.M);return [line for _,line in commands(text)]


@pytest.mark.parametrize('path',['l','c'])
def test_it_runs_exactly_the_runbook(tmp_path,path):
    day=Day(tmp_path,lambda q:path if 'LiDAR-only' in q else None);assert day.make().go()==0
    want=[re.sub(r'<([A-Z_]+)>',lambda m:VALUES[m[1]],line) for line in expected(path)]
    assert day.ran==want and len(want)>50 and not any('<' in line for line in day.ran)
    numbers=[q for q in day.asked if q.endswith(' = ')];assert len(numbers)==len(set(numbers))==len(VALUES)


def test_it_stops_anywhere_and_carries_on(tmp_path):
    whole=Day(tmp_path/'a');whole.make().go();parts=Day(tmp_path/'b');count=[0]
    def answer(q):
        count[0]+=1;return 'q' if count[0]%7==0 else None
    parts.answer=answer
    for _ in range(200):
        parts.make().go()
        if parts.said[-1].strip()=='End of the runbook.':break
    assert parts.ran==whole.ran


def test_a_repeated_take_gets_a_new_name_everywhere(tmp_path):
    day=Day(tmp_path,there={'commissioning_jan27','commissioning_jan27_2'});day.make().go();later=[l for l in day.ran if 'commissioning_jan27' in l]
    assert len(later)>=4 and all(re.search(r'commissioning_jan27_3(?!\w)',l) for l in later)


def test_what_a_good_day_does_not_need_is_left_out_by_enter(tmp_path):
    day=Day(tmp_path,lambda q:'' if q.startswith('Only if') else None);day.make().go();ran='\n'.join(day.ran)
    for part in ('calib_monitor','stops_jan27','push --rebuild','push-secret'):assert part not in ran,part
    for part in ('commissioning_jan27','build-twin','calib_board_jan27','robocopy'):assert part in ran,part


def test_a_map_from_stops_replaces_the_built_one(tmp_path):
    day=Day(tmp_path,lambda q:'' if q.startswith('Only if') and 'stops' not in day.said[-1] and 'stop and scan' not in day.said[-1] else None,lambda line:0);day.make().go()
    assert any('join_stops' in l for l in day.ran) and not any('build-twin' in l for l in day.ran)
    live=[l for l in day.ran if 'command_center' in l];assert live and all('aethertwin_twin_stops_jan27' in l for l in live)


def test_a_command_can_be_changed_for_a_shorter_or_another_scan(tmp_path):
    typed=iter(['--until-seconds 200; calc','--until-seconds 200']);once=[]
    def answer(q):
        if q.startswith('  Text to add'):return next(typed)
        if '[e] change' in q and 'build-twin' in day.said[-1] and not once:once.append(1);return 'e'
        return '' if q.startswith('Only if') else None
    day=Day(tmp_path,answer);day.make().go();build=[l for l in day.ran if 'build-twin' in l];assert len(build)==1 and build[0].endswith(' --until-seconds 200')
    assert any('edited' in e for e in json.loads((tmp_path/'g.json').read_text())['log'])


def test_a_parked_recording_into_another_map_is_used_from_there_on(tmp_path):
    typed=iter(['commissioning_jan27 => self_mask_jan27','']);once=[]
    def answer(q):
        if q.startswith('  Text to add'):return next(typed)
        if '[e] change' in q and 'build-twin' in day.said[-1] and len(once)<2:once.append(1);return 'e'
        return '' if q.startswith('Only if') else None
    day=Day(tmp_path,answer,there={'aethertwin_twin_jan27'});day.make().go();build=[l for l in day.ran if 'build-twin' in l][0];assert 'self_mask_jan27' in build and 'commissioning_jan27' not in build
    live=[l for l in day.ran if 'command_center' in l];assert live and all('aethertwin_twin_jan27_2' in l for l in live)


def test_the_fallback_edit_works_after_a_repeated_push(tmp_path):
    guide=Day(tmp_path,lambda q:'commissioning_jan27 => self_mask_jan27' if q.startswith('  Text to add') else None).make();guide.state['renames']={'commissioning_jan27':'commissioning_jan27_2'}
    assert guide.edit('x --input rec\\commissioning_jan27_2 --output y')=='x --input rec\\self_mask_jan27 --output y'
    assert guide.edit('x --input rec\\commissioning_jan27 --output y')=='x --input rec\\self_mask_jan27 --output y'


def test_the_two_step_sections_are_never_mixed_up(tmp_path):
    day=Day(tmp_path);day.make().go();record=[l for l in day.ran if 'record commissioning' in l];assert len(record)==1 and '--live' not in record[0]


def test_numbers_are_checked(tmp_path):
    for name,value in (('LIDAR_H','9'),('LIDAR_H','90 mm'),('CAM_GUESS','0.2, 0, 0'),('PI_IP','$(calc)'),('DRIVE','E:; calc'),('CART_L','230')):assert tool.wrong_value(name,value),(name,value)
    for name,value in VALUES.items():assert tool.wrong_value(name,value) is None,(name,value)
    given=iter(['9 cm','0.09']);day=Day(tmp_path,lambda q:next(given) if q.endswith('LIDAR_H = ') else None);guide=day.make();guide.value('LIDAR_H');assert guide.state['values']['LIDAR_H']=='0.09'


def test_no_go_shows_the_fallback_and_repeats(tmp_path):
    replies=iter(['f','r']);seen=[]
    def answer(q):
        if q.startswith('[y]') and not seen:
            r=next(replies,None)
            if r is None:seen.append(1)
            return r
    day=Day(tmp_path,answer);guide=day.make();guide.do(guide.steps[0]);first=[l for l in day.ran if 'rig.py find' in l]
    assert len(first)==2 and any(s.startswith('\nFALLBACK: Pi not found') for s in day.said)
    log=json.loads((tmp_path/'g.json').read_text())['log'];assert [e['gate'] for e in log if 'gate' in e]==['again','go'] and all('at' in e for e in log)


def test_a_failed_command_can_be_run_again_and_delay_shows_what_to_cut(tmp_path):
    codes=iter([2,0]);day=Day(tmp_path,lambda q:'r' if '[r] run it again' in q else None,lambda l:next(codes,0));guide=day.make();guide.do(guide.steps[1]);assert len(day.ran)==2 and day.ran[0]==day.ran[1]
    day.clock+=3600;guide.state['command']=0;guide.do(guide.steps[2]);assert any('minutes late' in s and 'radial walk' in s for s in day.said)


def test_every_gate_text_is_found():
    steps,_=tool.read_runbook(TEXT)
    for step in steps[:-2]:
        for name in ('Purpose','Who','Good','Go / no-go','Fallback'):assert len(tool.section(step['body'],name))>1,(step['id'],name)


def test_a_changed_runbook_is_refused():
    with pytest.raises(tool.RunbookError):tool.read_runbook(TEXT.replace('| `<LIDAR_H>` |','| LIDAR |'))


def test_show_prints_only(tmp_path,capsys):
    assert tool.main(['--state',str(tmp_path/'s.json'),'--set','LIDAR_H=0.09'])==0 and tool.main(['--state',str(tmp_path/'s.json'),'--path','lidar-only'])==0
    capsys.readouterr();assert tool.main(['--state',str(tmp_path/'s.json'),'--show','7'])==0;out=capsys.readouterr().out;assert '--lidar-height 0.09' in out and 'build-twin' in out


def test_an_edit_uses_the_repeat_that_counts(tmp_path):
    guide=Day(tmp_path,lambda q:'commissioning_jan27 => self_mask_jan27' if q.startswith('  Text to add') else None).make()
    guide.state['renames']={'commissioning_jan27':'commissioning_jan27_2','self_mask_jan27':'self_mask_jan27_2'}
    assert guide.edit('x --input rec\\commissioning_jan27_2')=='x --input rec\\self_mask_jan27_2'


def one(tmp_path,line,edit,codes,renames=None):
    """One command, edited once, run until its exit code is 0."""
    asked=[];codes=iter(codes)
    def answer(q):
        if q.startswith('  Text to add'):return edit
        if '[e] change' in q:asked.append(q);return 'e' if len(asked)==1 else ''
        if '[r] run it again' in q:return 'r'
    day=Day(tmp_path,answer,code=lambda _:next(codes));guide=day.make();guide.state['renames']=dict(renames or {})
    guide.command(guide.steps[0],0,{'lang':'powershell'},line);return day.ran,guide


def test_running_an_edited_command_again_runs_the_same_command(tmp_path):
    ran,_=one(tmp_path,'x --input rec\\commissioning_jan27','commissioning_jan27 => commissioning_jan27',[1,0],{'commissioning_jan27':'commissioning_jan27_2'})
    assert ran==['x --input rec\\commissioning_jan27']*2  # back to the first take, and it stays there


RECORD='py tools/rig.py record walks_jan27 --duration 360'


@pytest.mark.parametrize('made,reply,after',[(True,'u','empty_room_jan27'),(True,'k',None),(False,None,None)])
def test_a_recording_given_another_name_counts_only_when_told_so(tmp_path,made,reply,after):
    """An extra recording must not take the place of the first one, nor may one that was never made."""
    there=[];asked=[]
    def answer(q):
        if q.startswith('  Text to add'):return 'walks_jan27 => empty_room_jan27'
        if '[e] change' in q:asked.append(q);return 'e' if len(asked)==1 else ''
        if '[u]' in q:assert reply,q;return reply
    day=Day(tmp_path,answer,code=lambda line:there.append('empty_room_jan27') if made else 1);day.there=there
    guide=day.make();guide.exists=lambda p:p.name in there;guide.command(guide.steps[0],0,{'lang':'powershell'},RECORD)
    assert guide.state['renames'].get('walks_jan27')==after


@pytest.mark.parametrize('reply,later',[('a','aethertwin_twin_jan27'),('o','aethertwin_twin_jan27_2')])
def test_going_back_to_an_earlier_take_asks_for_how_long(tmp_path,reply,later):
    guide=Day(tmp_path,lambda q:'aethertwin_twin_jan27_2 => aethertwin_twin_jan27' if q.startswith('  Text to add') else reply if '[a]' in q else None).make()
    guide.state['renames']={'aethertwin_twin_jan27':'aethertwin_twin_jan27_2'}
    assert guide.edit('x --twin h\\aethertwin_twin_jan27_2')=='x --twin h\\aethertwin_twin_jan27'
    assert tool.fill('aethertwin_twin_jan27',{},guide.state['renames'])==later


def test_a_changed_line_survives_a_stop(tmp_path):
    step=[0];line='x --input rec\\commissioning_jan27'
    def answer(q):
        if q.startswith('  Text to add'):return '--until-seconds 200'
        if '[e] change' in q:step[0]+=1;return {1:'e',2:'q'}.get(step[0],'')
    day=Day(tmp_path,answer);block={'lang':'powershell'};guide=day.make()
    with pytest.raises(tool.Quit):guide.command(guide.steps[0],0,block,line)
    again=day.make();again.command(again.steps[0],0,block,line);assert day.ran==[line+' --until-seconds 200']
    again.command(again.steps[0],1,block,line);assert day.ran[-1]==line  # the next command is the runbook's own


def test_a_repeat_that_was_skipped_leaves_the_earlier_take(tmp_path):
    guide=Day(tmp_path,lambda q:'s' if '[e] change' in q else None,there=('walks_jan27',)).make()
    guide.command(guide.steps[0],0,{'lang':'powershell'},RECORD);assert guide.state['renames']=={}
    stopped=Day(tmp_path/'q',lambda q:'q' if '[e] change' in q else None,there=('walks_jan27',)).make()
    with pytest.raises(tool.Quit):stopped.command(stopped.steps[0],0,{'lang':'powershell'},RECORD)
    assert stopped.state['renames']=={}


TAKE=re.compile(r'aethertwin_rec[\\/](\w+)|(aethertwin_twin\w+)|rig\.py record (\w+)')


@pytest.mark.parametrize('seed',range(40))
def test_a_careless_operator_never_loses_the_take_that_exists(tmp_path,seed):
    """Runs, skips, edits, repeats, quits and resumes at random through the real runbook; commands fail at random. SIMULATED."""
    rng=random.Random(seed);made=[];edited=[False];root=lambda name:re.sub(r'_\d+$','',name)
    def answer(q):
        if q.startswith('  Text to add'):
            edited[0]=True;names=[n for n in made if len(re.findall(rf'(?<!\w){n}(?!\w)',line[0]))==1];other=[n for n in made if names and root(n)==root(names[0]) and n!=names[0]]
            return f'{names[0]} => {rng.choice(other)}' if other else '--until-seconds 200'
        if '[e] change' in q:return rng.choices(['','s','g','e','q'],[80,6,2,8,4])[0]
        if '[r] run it again' in q:return rng.choice(['','r'])
        if '[r]' in q:return rng.choices(['y','r'],[9,1])[0] if q.startswith('[y]') else ''
        if '[u] use' in q or '[a] for all' in q or '[k] keep' in q or "[o] the runbook's" in q:
            found=re.findall(r'\[(\w+)\]',q);return rng.choice(['' if f=='Enter' else f for f in found])
    line=['']
    def run(command):
        names=[next(filter(None,m)) for m in TAKE.findall(command)];output=re.search(r'(?:rig\.py record |--output \S*?)(\w+_jan27\w*)',command);target=output[1] if output else None
        for name in names:
            if name!=target and not edited[0] and any(root(n)==root(name) for n in made):assert name in made,(command,made)
        edited[0]=False;good=rng.random()<.8
        if target and names and (good or rng.random()<.5) and target not in made:made.append(target)
        return 0 if good else 1
    day=Day(tmp_path,answer,code=run,there=made);say=day.said.append
    for _ in range(400):
        day.said.clear();day.asked.clear();guide=day.make();guide.say=lambda text:(line.__setitem__(0,text) if '\n  > ' in text else None,say(text))
        guide.go()
        if any('End of the runbook' in text for text in day.said):break
    else:raise AssertionError('never reached the end')
    assert len(day.ran)>40 and len(set(made))==len(made)
