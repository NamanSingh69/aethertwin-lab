"""docs/LAB_DAY.md is followed by students at the rig, so every command in it must be one the repository accepts.

Each command in a ```powershell or ```sh block is checked against the real argument parser of the script it names
(the script's main() runs only as far as parse_args: nothing is executed), and every config or repository file it
reads must exist. The step sections and the front-page timetable must agree. This is a check of names and syntax:
it says nothing about what a command does on the rig.
"""
import argparse,importlib,importlib.util,re,shlex,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1];RUNBOOK=ROOT/'docs/LAB_DAY.md'
PAGES=(RUNBOOK,ROOT/'docs/LAB_HELP.md',ROOT/'docs/SCORING.md')  # the runbook and what was moved out of it
# Stand-ins for the <PLACEHOLDERS> the runbook defines in its own table; any other name fails.
PLACEHOLDERS={'PI_IP':'192.168.137.37','LIDAR_H':'0.2','CART_L':'0.23','CART_W':'0.15','CART_H':'0.3','OFF_X':'-0.075','OFF_Y':'0.0',
              'CAM_GUESS':'0.21,0.0,0.025','SQUARE':'0.04','FACE_W':'0.54','FACE_H':'0.32','WALK_LINE':'-1.0,2.0,4.0,2.0',
              'CROSS_LINE':'1.0,0.0,1.0,4.0','DRIVE':'E:'}
PYTHONS=('.venv\\Scripts\\python.exe','.venv-gpu\\Scripts\\python.exe')
# Files a command writes, or that the team creates at the lab; everything else under these folders must exist now.
MADE_ON_THE_DAY={'config/calibration_extrinsics_640x400.json','reports/lab_jan27/spans.csv','reports/lab_jan27/points.txt'}
REPO_FOLDERS=('config/','tools/','docs/','deployment/','hardware_mount/','tests/')
# Programs that are not part of the repository: Windows' own.
EXTERNAL=('Copy-Item','New-Item','Get-Content','(Get-Content')
STEP_FIELDS=('Purpose','Who','Minutes','Good','Go / no-go','Fallback')


class _Parsed(Exception):pass


def blocks(text):
    return [(m[1],m[2].splitlines()) for m in re.finditer(r'^```(powershell|sh)[ \t]*\n(.*?)^```',text.replace('\r\n','\n'),re.S|re.M)]


def commands(text):
    return [(lang,line.strip()) for lang,lines in blocks(text) for line in lines if line.strip() and not line.lstrip().startswith('#')]


def load(script):
    name=script[:-3].replace('/','.')
    if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
    spec=importlib.util.spec_from_file_location('runbook_'+name.replace('.','_'),ROOT/script)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module);return module


def parse_only(script,argv):
    """Problem text if the script's own parser refuses argv, else None. Nothing after parse_args runs."""
    original=argparse.ArgumentParser.parse_args
    def stop(self,args=None,namespace=None):
        original(self,args,namespace);raise _Parsed
    module=load(script)
    argparse.ArgumentParser.parse_args=stop
    try:module.main(argv)
    except _Parsed:return None
    except SystemExit as error:return f'{script} refuses {argv} (exit {error.code})'
    finally:argparse.ArgumentParser.parse_args=original
    return f'{script}: main() never parsed its arguments'


def problems(lang,line):
    """What is wrong with one runbook command: a list of strings, empty when the repository accepts it."""
    unknown=[name for name in re.findall(r'<([A-Za-z0-9_]+)>',line) if name not in PLACEHOLDERS]
    if unknown:return [f'unknown placeholder {unknown} in: {line}']
    found=[]
    if re.search(r'%[A-Za-z_]+%',line):found.append(f'%VAR% is not expanded by PowerShell or Git Bash: {line}')
    if line.endswith(('^','`','\\')):found.append(f'continued line (write one command per line): {line}')
    text=re.sub(r'<([A-Za-z0-9_]+)>',lambda m:PLACEHOLDERS[m[1]],line)
    words=[w for w in shlex.split(text.replace('\\','/'),comments=True)]
    for word in words:
        value=word.split('=',1)[1] if word.startswith('--') and '=' in word else word
        if value.startswith(REPO_FOLDERS) and value not in MADE_ON_THE_DAY and not (ROOT/value).exists():found.append(f'no such file {value}: {line}')
    if words[0].startswith(EXTERNAL):return found
    if lang=='sh':
        rest=[w for w in words if '=' not in w or w.startswith('-')]
        if rest[:2]!=['bash','deployment/lab/lab_sync.sh'] or len(rest)<3:return found+[f'unknown Git Bash command: {line}']
        if not re.search(rf'^\s*{re.escape(rest[2])}\)',(ROOT/'deployment/lab/lab_sync.sh').read_text(encoding='utf-8'),re.M):
            found.append(f'lab_sync.sh has no sub-command {rest[2]}: {line}')
        return found
    if words[0] not in [p.replace('\\','/') for p in PYTHONS]:return found+[f'unknown command: {line}']
    if words[1]=='-m':script=words[2].replace('.','/')+'/__main__.py';argv=words[3:]
    else:script=words[1];argv=words[2:]
    if not (ROOT/script).is_file():return found+[f'no such script {script}: {line}']
    refused=parse_only(script,argv)
    return found+([f'{refused}: {line}'] if refused else [])


def steps(text):
    """[(number, title, body)] of the '### Step N. Title' sections."""
    parts=re.split(r'^### Step (\d+)\. (.+)$',text.replace('\r\n','\n'),flags=re.M)
    return [(int(parts[i]),parts[i+1].strip(),re.split(r'^## ',parts[i+2],maxsplit=1,flags=re.M)[0]) for i in range(1,len(parts),3)]


def timetable(text):
    """{step: (minutes, from, to)} of the front-page table rows '| N | title | who | minutes | a-b |'."""
    return {int(m[1]):(int(m[2]),int(m[3]),int(m[4])) for m in re.finditer(r'^\| (\d+) \|[^|\n]*\|[^|\n]*\| (\d+) \| (\d+)-(\d+) \|',text.replace('\r\n','\n'),re.M)}


def test_every_runbook_command_is_one_the_repository_accepts():
    found=[c for page in PAGES for c in commands(page.read_text(encoding='utf-8'))]
    assert len(found)>=30,'the runbook lost its commands'
    wrong=[problem for lang,line in found for problem in problems(lang,line)]
    assert not wrong,'\n'.join(wrong)


@pytest.mark.parametrize('line,says',[
    ('.venv\\Scripts\\python.exe tools/no_such_tool.py --x','no such script'),
    ('.venv\\Scripts\\python.exe tools/rig.py record take --seconds 5','refuses'),
    ('.venv\\Scripts\\python.exe main.py --mode build-twin --config config/profiles/nope.yaml','no such file'),
    ('.venv\\Scripts\\python.exe -m command_center --mode live --park-it','refuses'),
    ('.venv\\Scripts\\python.exe tools/recording_qa.py %USERPROFILE%/r --purpose mobile','not expanded'),
    ('.venv\\Scripts\\python.exe tools/rig.py node restart --lidar-height <SOMETHING>','unknown placeholder'),
])
def test_the_checker_reports_a_broken_command(line,says):
    assert any(says in problem for problem in problems('powershell',line)),problems('powershell',line)


def test_every_step_is_complete_and_matches_the_timetable():
    text=RUNBOOK.read_text(encoding='utf-8');found=steps(text);table=timetable(text)
    assert [n for n,_,_ in found]==list(range(1,len(found)+1)) and len(found)>=10
    assert sorted(table)==[n for n,_,_ in found]
    clock=0
    for number,title,body in found:
        missing=[f for f in STEP_FIELDS if f'**{f}:**' not in body];assert not missing,f'step {number} ({title}) lacks {missing}'
        minutes=int(re.search(r'\*\*Minutes:\*\* (\d+)',body)[1]);assert table[number]==(minutes,clock,clock+minutes),f'step {number}: table and section disagree'
        clock+=minutes
    assert re.search(rf'\*\*Total: {clock} minutes',text.replace('\r\n','\n'))


@pytest.mark.parametrize('name',['docs/LAB_DAY.md','docs/LAB_HELP.md','docs/SCORING.md','docs/START_HERE.md','docs/PRE_LAB_PLAN.md','docs/history/lab_2026-11.md'])
def test_links_resolve(name):
    path=ROOT/name;text=path.read_text(encoding='utf-8')
    missing=[target for target in re.findall(r'\]\((?!https?:|#)([^)#\s]+)',text) if not (path.parent/target).exists()]
    assert not missing,f'{name}: {missing}'
