"""Leads the operator through docs/LAB_DAY.md: types its commands, asks each tape number once, keeps the clock, can be stopped.

    python tools/lab_guide.py                     # start, or carry on where it was stopped
    python tools/lab_guide.py --show 6            # print step 6 with every known value filled in, run nothing
    python tools/lab_guide.py --step 6            # go (back) to a step
    python tools/lab_guide.py --set LIDAR_H=0.093 # correct a value

It holds no command of its own: every line comes from the runbook at the moment it is needed, with only the <PLACEHOLDERS>
filled in and, when a take is repeated, the new name (commissioning_jan27 -> commissioning_jan27_2) in every later command.
Nothing runs without Enter. The live service gets a window of its own, so the run can be watched from here.
Progress is in reports/lab_jan27/guide.json, written after every answer.
"""
import argparse,json,os,re,shutil,subprocess,sys,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUNBOOK=ROOT/'docs/LAB_DAY.md';STATE=ROOT/'reports/lab_jan27/guide.json'
NUMBER=r'-?\d+(\.\d+)?'
FORMS={'PI_IP':r'\d{1,3}(\.\d{1,3}){3}','CAM_GUESS':rf'{NUMBER}(,{NUMBER}){{2}}','WALK_LINE':rf'{NUMBER}(,{NUMBER}){{3}}','CROSS_LINE':rf'{NUMBER}(,{NUMBER}){{3}}','DRIVE':r'[A-Za-z]:'}
BOUNDS={'LIDAR_H':(.05,3),'CART_L':(.05,3),'CART_W':(.05,3),'CART_H':(.05,3),'OFF_X':(-2,2),'OFF_Y':(-2,2),'SQUARE':(.005,.5),'FACE_W':(.1,3),'FACE_H':(.1,3)}  # metres: catches a number typed in cm or mm
CALIBRATED,LIDAR='calibrated','lidar-only'
LATE_MIN=10                 # the cut list is shown from this delay on
ONLY_IF=re.compile(r'^\W*(if\b|monitor fallback|fallback|gap check|when accepted|after a knock)',re.I)  # such a paragraph leads commands that a good day does not need
AFTER=(('After the session (not timed)','A'),('Only with spare time','S'))


class RunbookError(ValueError):pass


def read_runbook(text):
    """[{'id','title','body','minutes','clock' (from, to),'blocks': [{'path','lead','lang','lines'}]}] and the placeholder meanings."""
    text=text.replace('\r\n','\n');table={int(m[1]):(int(m[2]),int(m[3]),int(m[4])) for m in re.finditer(r'^\| (\d+) \|[^|\n]*\|[^|\n]*\| (\d+) \| (\d+)-(\d+) \|',text,re.M)}
    parts=re.split(r'^### Step (\d+)\. (.+)$',text,flags=re.M);steps=[]
    for i in range(1,len(parts),3):
        n=int(parts[i]);body=re.split(r'^## ',parts[i+2],maxsplit=1,flags=re.M)[0]
        if n not in table:raise RunbookError(f'step {n} is not in the timetable')
        steps.append({'id':str(n),'title':parts[i+1].strip(),'body':body,'minutes':table[n][0],'clock':table[n][1:]})
    for heading,name in AFTER:
        found=re.search(rf'^## {re.escape(heading)}\n(.*?)(?=^## |\Z)',text,re.M|re.S)
        if not found:raise RunbookError(f'no section "{heading}"')
        steps.append({'id':name,'title':heading,'body':found[1],'minutes':0,'clock':None})
    if not steps or len(parts)<4:raise RunbookError('no steps found')
    for step in steps:step['blocks']=_blocks(step['body'])
    names={}
    for row in re.finditer(r'^\|((?: ?`<\w+>`)+) \| (.+?) \| (.+?) \|$',text,re.M):
        for name in re.findall(r'<(\w+)>',row[1]):names[name]=f'{row[2]} ({row[3]})'
    used={n for step in steps for b in step['blocks'] for line in b['lines'] for n in re.findall(r'<([A-Z_]+)>',line)}
    if used-set(names):raise RunbookError(f'placeholders without a meaning in the table: {sorted(used-set(names))}')
    return steps,names


def _blocks(body):
    out=[];path=None;end=0;lead=''
    for m in re.finditer(r'^```(\w+)[ \t]*\n(.*?)^```',body,re.S|re.M):
        before=body[end:m.start()].strip();end=m.end();label=re.search(r'\*(Calibrated|LiDAR-only):\*\s*$',before)
        if label:path=CALIBRATED if label[1]=='Calibrated' else LIDAR
        elif before:path=None
        if m[1] not in ('powershell','sh'):continue
        words=re.sub(r'\*(Calibrated|LiDAR-only):\*\s*$','',before).strip()
        if words:lead=re.sub(r'\s*\n\s*',' ',words.split('\n\n')[-1])  # blocks with nothing between them share the words before the first
        out.append({'path':path,'lead':lead,'only_if':bool(ONLY_IF.match(lead)),'lang':m[1],'lines':[l.strip() for l in m[2].splitlines() if l.strip()]})
    return out


def section(body,name):
    found=re.search(rf'^\*\*{re.escape(name)}:\*\*(.*?)(?=^\*\*[A-Z][^*\n]*[:.?]\*\*|^```|\Z)',body,re.S|re.M);return re.sub(r'\n(?=\S)',' ',found[1].strip()) if found else ''


def wrong_value(name,value):
    """Why this value cannot be right, or None. Only plain numbers and addresses pass, so a value can never add to a command."""
    if not re.fullmatch(FORMS.get(name,NUMBER),value):return {'PI_IP':'an address such as 192.168.137.37','DRIVE':'a drive such as E:','CAM_GUESS':'three metres such as 0.21,0.0,0.025, no spaces','WALK_LINE':'four metres x1,y1,x2,y2, no spaces','CROSS_LINE':'four metres x1,y1,x2,y2, no spaces'}.get(name,'a number in metres')
    low,high=BOUNDS.get(name,(-1e9,1e9))
    if name in BOUNDS and not low<=float(value)<=high:return f'metres between {low} and {high} (not cm or mm)'


def fill(line,values,renames):
    """The command as it will run. A placeholder without a value stays visible, and is never run."""
    for old,new in renames.items():line=re.sub(rf'(?<![\w]){re.escape(old)}(?![\w])',lambda m:new,line)
    return re.sub(r'<([A-Z_]+)>',lambda m:values.get(m[1],m[0]),line)


def places(line):
    """Folders a command makes and must not find: {name: path}. rig.py record NAME, and --output of a twin."""
    home=Path.home();take=re.search(r'tools/rig\.py record (\w+)',line)
    if take:return {take[1]:home/'aethertwin_rec'/take[1]}
    twin=re.search(r'(?:build-twin|join_stops\.py).*--output \S*\\(aethertwin_twin\w+)',line)
    return {twin[1]:home/twin[1]} if twin else {}


def next_name(name,taken):
    base,number=(re.sub(r'_\d+$','',name),int(re.search(r'_(\d+)$',name)[1])+1) if re.search(r'_\d+$',name) else (name,2)
    while taken(f'{base}_{number}'):number+=1
    return f'{base}_{number}'


def git_bash():
    git=shutil.which('git');found=[p/'bin/bash.exe' for p in (Path(git).resolve().parents if git else ())]
    return next((str(p) for p in found if p.is_file()),None)  # never a plain 'bash': on Windows that may be WSL


def service(line):return ' -m command_center ' in line


def run(lang,line):
    """Exit code; None when the command got a window of its own."""
    if lang=='sh' and not git_bash():print('Git Bash was not found next to git: run this line in Git Bash by hand.');return 1
    if lang=='sh':return subprocess.run([git_bash(),'-c',line],cwd=ROOT).returncode
    if service(line):subprocess.Popen(['powershell','-NoProfile','-NoExit','-Command',line],cwd=ROOT,creationflags=getattr(subprocess,'CREATE_NEW_CONSOLE',0));return None
    # A program's own exit code, not PowerShell's 0 or 1: the runbook gives meanings to 2 and 3.
    child=subprocess.Popen(['powershell','-NoProfile','-Command',line+'; if($null -ne $LASTEXITCODE){exit $LASTEXITCODE}'],cwd=ROOT)
    while True:
        try:return child.wait()
        except KeyboardInterrupt:print('(Ctrl+C went to the command; waiting for it to end)',flush=True)


EDIT=re.compile(r'[\w \-.,:/\\=]+')  # what an operator may type into a command: nothing PowerShell would act on


class Quit(Exception):pass


class Guide:
    def __init__(self,runbook=RUNBOOK,state=STATE,ask=input,say=print,run=run,now=time.time,exists=None):
        text=Path(runbook).read_text(encoding='utf-8');self.steps,self.names=read_runbook(text);self.state_path=Path(state);self.ask=ask;self.say=say;self.run=run;self.now=now
        self.exists=exists or (lambda path:path.exists() and any(path.iterdir()));self.cuts=section_list(text)
        self.state={'version':1,'step':self.steps[0]['id'],'command':0,'started':None,'path':None,'values':{},'renames':{},'log':[]}
        if self.state_path.is_file():
            old=json.loads(self.state_path.read_text(encoding='utf-8'))
            if old.get('version')!=1 or old.get('step') not in {s['id'] for s in self.steps}:raise RunbookError(f'{self.state_path} does not fit this runbook; rename it to start again')
            self.state.update(old)

    def save(self):
        self.state_path.parent.mkdir(parents=True,exist_ok=True);temporary=self.state_path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.state,indent=2),encoding='utf-8');os.replace(temporary,self.state_path)

    def note(self,**entry):self.state['log'].append({'at':time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(self.now())),'step':self.state['step'],**entry});self.save()

    def answer(self,question,allowed):
        while True:
            text=self.ask(question+' ').strip().lower()
            if text=='q':raise Quit
            if text in allowed:return text
            self.say('  Please type one of: '+', '.join(repr(a) if a else 'Enter' for a in allowed)+', or q to stop here')

    def clock(self,step):
        if step['clock'] is None or self.state['started'] is None:return ''
        minutes=(self.now()-self.state['started'])/60;late=minutes-step['clock'][0]
        return f"clock {minutes:.0f} min, planned {step['clock'][0]}-{step['clock'][1]}"+(f', {late:.0f} min LATE' if late>=1 else '')

    def lines(self,step):
        """(block, line) of the commands of this step on the chosen path, comments kept with the line after them."""
        out=[]
        for block in step['blocks']:
            if block['path'] and self.state['path'] and block['path']!=self.state['path']:continue
            out+=[(block,line) for line in block['lines']]
        return out

    def value(self,name):
        while True:
            text=self.ask(f'  {name}: {self.names[name]}\n  {name} = ').strip()
            if text.lower()=='q':raise Quit
            why=wrong_value(name,text)
            if not why:self.state['values'][name]=text;self.save();return
            self.say(f'  That should be {why}.')

    def choose_path(self):
        done=(ROOT/'config/calibration_extrinsics_640x400.json').is_file();self.say(f"\nWhich path from here on? Accepted calibration file: {'there' if done else 'NOT there'}.")
        self.state['path']={'c':CALIBRATED,'l':LIDAR}[self.answer('[c] calibrated, [l] LiDAR-only:',('c','l'))];self.note(path=self.state['path'])

    def edit(self,line):
        """The line with something added at its end, or one part replaced. For KEEP PART and the fallbacks that change an input."""
        while True:
            text=self.ask('  Text to add at the end, or OLD => NEW (Enter: leave it as it was): ').strip();old,arrow,new=(s.strip() for s in text.partition('=>'))
            if not text:return line
            if not EDIT.fullmatch(new if arrow else old):self.say('  Only letters, digits, spaces and _ - . , : / \\ = are possible here.');continue
            if not arrow:return f'{line} {old}'
            # The runbook's name, or what a repeat made of it; whole names only, or commissioning_jan27_2 would keep its _2.
            for name in dict.fromkeys((old,fill(old,{},self.state['renames']))):
                found=re.findall(rf'(?<!\w){re.escape(name)}(?!\w)',line) if name else []
                if len(found)!=1:continue
                # The new name too may have been repeated since, unless this goes back from the repeat to the first take.
                now=fill(new,{},self.state['renames']);now=new if now==name else now
                if now!=new:self.say(f'  {now} is used: the repeat of {new}.')
                root=re.sub(r'_\d+$','',name)
                if root==re.sub(r'_\d+$','',now) and self.answer(f'  [o] {now} for this command only, [a] for all later commands too:',('o','a'))=='a':self.count(root,now)
                return re.sub(rf'(?<!\w){re.escape(name)}(?!\w)',lambda m:now,line)
            self.say(f'  "{old}" must be in the line exactly once, as a whole name.')

    def count(self,root,name):
        """From here on `name` is the recording or map meant by the runbook's `root`."""
        if root==name:self.state['renames'].pop(root,None)
        else:self.state['renames'][root]=name
        self.undo=None;self.save()

    def forget(self):
        """The repeat was not made after all, so the earlier take still counts."""
        if self.undo is not None:self.state['renames']=self.undo;self.undo=None;self.save()

    def command(self,step,index,block,raw,line=None):
        """Run, skip or go to the gate. Returns False when the rest of the step is skipped. line: the final command, when it runs again."""
        if raw.startswith('#'):self.say(f'\n  {raw[1:].strip()}');return True
        for name in re.findall(r'<([A-Z_]+)>',raw):
            if name not in self.state['values']:self.value(name)
        self.undo=None;kept=self.state.get('edited')
        if line is None and kept and kept['at']==[step['id'],index]:
            self.say(f"\n  You had changed this command to:\n  > {kept['line']}")
            if self.answer("[Enter] use it, [o] the runbook's own:",('','o'))=='':line=kept['line']
        line=line or fill(raw,self.state['values'],self.state['renames'])
        if 'build-twin' in line and 'aethertwin_twin_stops' in line:
            self.say('\n  The map is already there, from stop and scan (step 6): the build is not needed.')
            if self.answer('[Enter] leave the build out, [y] build all the same:',('','y'))=='':self.note(command=line,skipped=True);return True
        while True:
            line=self.free_name(line);self.say(f'\n  > {line}'+('\n    (opens its own window; stop it there with Ctrl+C)' if service(line) else ''))
            try:reply=self.answer('[Enter] run, [s] skip, [g] skip to the gate, [e] change this line:',('','s','g','e'))
            except Quit:self.forget();raise
            if reply!='e':break
            changed=self.edit(line)
            if changed!=line:self.state['edited']={'at':[step['id'],index],'line':changed};self.note(edited=line,to=changed);line=changed
        if reply:self.forget()
        if reply=='g':self.note(command=line,skipped=True);return False
        if reply=='s':self.note(command=line,skipped=True);return True
        began=self.now();code=self.run(block['lang'],line);self.note(command=line,exit=code,seconds=round(self.now()-began,1))
        takes=[re.search(r'tools/rig\.py record (\w+)',text) for text in (raw,line)]
        if all(takes):
            meant,new=fill(takes[0][1],{},self.state['renames']),takes[1][1]
            if new!=meant and self.exists(Path.home()/'aethertwin_rec'/new) and self.answer(f'  Later commands use {meant}. [u] use {new} instead, [k] keep {meant}:',('u','k'))=='u':self.count(takes[0][1],new)
        made=re.search(r'(?:build-twin|join_stops\.py).*--output \S*\\(aethertwin_twin\w+)',line)
        if code==0 and made and fill('aethertwin_twin_jan27',{},self.state['renames'])!=made[1]:
            self.state['renames']['aethertwin_twin_jan27']=made[1];self.save();self.say(f'  This map, {made[1]}, is used from here on.')
        self.say('  started in its own window' if code is None else f'  exit {code}'+('' if code==0 else '  <- not 0: read what it says; the gate below tells what counts'))
        if code and self.answer('[Enter] go on, [r] run it again:',('','r'))=='r':return self.command(step,index,block,raw,line)
        return True

    def free_name(self,line):
        for name,path in places(line).items():
            if self.exists(path):
                new=next_name(name,lambda n:self.exists(path.with_name(n)));self.say(f'\n  {name} is already there. A repeat would be called {new}, and so in every later command.')
                if self.answer(f'[Enter] use {new}, [k] keep {name}:',('','k'))=='':
                    root=next((old for old,now in self.state['renames'].items() if now==name),name);self.undo=dict(self.state['renames']) if self.undo is None else self.undo;self.state['renames'][root]=new;self.save();line=re.sub(rf'(?<![\w]){re.escape(name)}(?![\w])',lambda m:new,line)
        return line

    def do(self,step):
        number=int(step['id']) if step['id'].isdigit() else 99
        if self.state['started'] is None:self.state['started']=self.now()
        if self.state['path'] is None and number>=6:self.choose_path()
        self.say(f"\n{'='*78}\n{('Step '+step['id']) if number<99 else 'Section'}: {step['title']}   {self.clock(step)}\n{'='*78}")
        for name in ('Purpose','Who'):
            if section(step['body'],name):self.say(f"{name}: {section(step['body'],name)}")
        late=0 if step['clock'] is None else (self.now()-self.state['started'])/60-step['clock'][0]
        if late>=LATE_MIN and self.cuts:self.say(f'\n{late:.0f} minutes late. Cut in this order:\n{self.cuts}')
        self.say(f'What to do by hand is in docs/LAB_DAY.md, {"step "+step["id"] if number<99 else step["title"]}.');self.note(begin=step['title'],clock=self.clock(step));shown=None
        commands=self.lines(step)
        while self.state['command']<len(commands):
            index=self.state['command'];block,raw=commands[index]
            if block is not shown:
                if block['lead']:self.say(f"\n{block['lead']}")
                shown=block
                if block['only_if'] and self.answer('Only if that applies. [Enter] leave it out, [y] do it:',('','y'))=='':
                    self.note(left_out=block['lines'][0])
                    while self.state['command']<len(commands) and commands[self.state['command']][0] is block:self.state['command']+=1
                    self.save();continue
            go_on=self.command(step,index,block,raw);self.state.pop('edited',None);self.state['command']=index+1 if go_on else len(commands);self.save()
        if number==99:return
        while True:
            self.say(f"\nGOOD: {section(step['body'],'Good')}\nGO / NO-GO: {section(step['body'],'Go / no-go')}")
            reply=self.answer('[y] go on, [r] do this step again, [f] show the fallback:',('y','r','f'))
            if reply=='f':self.say(f"\nFALLBACK: {section(step['body'],'Fallback')}");self.note(fallback_shown=True);continue
            self.note(gate='go' if reply=='y' else 'again')
            if reply=='r':self.state['command']=0;self.save();return self.do(step)
            return

    def go(self):
        try:
            for k in range([s['id'] for s in self.steps].index(self.state['step']),len(self.steps)):
                step=self.steps[k]
                if self.state['step']!=step['id']:self.state.update(step=step['id'],command=0);self.save()
                if step['clock'] is None and self.answer(f"\nNext: {step['title']}. [Enter] do it now, [s] skip:",('','s'))=='s':continue
                self.do(step)
        except (Quit,EOFError,KeyboardInterrupt):self.save();self.say(f"\nStopped at step {self.state['step']}. The same command carries on from here.");return 0
        self.say('\nEnd of the runbook.');return 0

    def show(self,step):
        for block,line in self.lines(step):self.say(fill(line,self.state['values'],self.state['renames']))


def section_list(text):
    found=re.search(r'^\*\*If time runs short, cut in this order:\*\*\s*\n(.*?)\n\n\*\*',text.replace('\r\n','\n'),re.S|re.M);return found[1].strip() if found else ''


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--show',metavar='STEP',help='print the commands of this step (1-12, A after the session, S spare time) and stop');p.add_argument('--step',metavar='STEP',help='go to this step')
    p.add_argument('--set',metavar='NAME=VALUE',action='append',default=[],help='set or correct a value');p.add_argument('--path',choices=[CALIBRATED,LIDAR],help='set the path');p.add_argument('--state',type=Path,default=STATE);a=p.parse_args(argv)
    try:guide=Guide(state=a.state)
    except (RunbookError,json.JSONDecodeError) as error:print(f'Cannot use the runbook or the saved progress: {error}. Follow docs/LAB_DAY.md by hand.');return 2
    ids={s['id']:s for s in guide.steps}
    for text in a.set:
        name,_,value=text.partition('=');name=name.strip('<> ').upper()
        if name not in guide.names:p.error(f'--set: no placeholder {name}; known: {", ".join(guide.names)}')
        if wrong_value(name,value):p.error(f'--set {name}: should be {wrong_value(name,value)}')
        guide.state['values'][name]=value
    for step in filter(None,(a.show,a.step)):
        if step.upper() not in ids:p.error(f'no step {step}; steps: {", ".join(ids)}')
    if a.path:guide.state['path']=a.path
    if a.show:guide.show(ids[a.show.upper()]);return 0
    if a.step:guide.state.update(step=a.step.upper(),command=0)
    if a.set or a.path or a.step:guide.save()
    if (a.set or a.path) and not a.step:print('Saved.');return 0
    return guide.go()


if __name__=='__main__':raise SystemExit(main())
