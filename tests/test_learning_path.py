"""docs/learn: every experiment runs and shows what its lesson claims, and every name in a lesson exists.

The lessons are read before a viva, so a wrong path, a renamed function or a number that the script does not print
would be repeated to the faculty. Each output block in a lesson is compared with the script's real output.
"""
import ast
import functools
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1];LEARN=ROOT/'docs/learn'
LESSONS={'01-poses-and-frames.md':'poses.py','02-deskew.md':'deskew.py','03-scan-matching-icp.md':'icp.py',
    '04-occupancy-and-unseen.md':'occupancy.py','05-tracking-people.md':'tracking.py','06-measuring-honestly.md':'measuring.py'}
SECTIONS=('The idea','Worked example by hand','Where it lives in the code','Experiment','Viva questions','Change one thing and predict')
SECONDS=60;MEGABYTES=500


@functools.lru_cache(maxsize=None)
def run(script,*flags):
    """(text output without the JSON line, result dict, peak memory in MB) of one experiment."""
    done=subprocess.run([sys.executable,str(ROOT/'tools/learn'/script),'--json',*flags],cwd=ROOT,capture_output=True,
        text=True,encoding='utf-8',timeout=SECONDS)
    assert done.returncode==0,done.stderr[-2000:]
    lines=done.stdout.rstrip('\n').split('\n')
    peak=float(re.search(r'peak_mb=([0-9.]+)',done.stderr).group(1))
    return '\n'.join(lines[:-1]),json.loads(lines[-1]),peak


def lesson(name):return (LEARN/name).read_text(encoding='utf-8')


def blocks(text):
    """(info string, body) of every fenced block, in order."""
    return [(m.group(1).strip(),m.group(2)) for m in re.finditer(r'^```([^\n]*)\n(.*?)^```',text,re.M|re.S)]


@pytest.mark.parametrize('name,script',LESSONS.items())
def test_experiment_is_small_quick_and_deterministic(name,script):
    text,result,peak=run(script)
    assert 'LOOK AT' in text and result
    assert peak<MEGABYTES
    run.cache_clear();again,same,_=run(script)
    assert (again,same)==(text,result)


@pytest.mark.parametrize('name,script',LESSONS.items())
def test_lesson_has_its_parts(name,script):
    text=lesson(name)
    assert [h for h in re.findall(r'^## (.+)$',text,re.M) if h in SECTIONS]==list(SECTIONS)
    questions=re.findall(r'^### (Q\d.*)$',text,re.M)
    assert len(questions)==3 and sum('weakness' in q for q in questions)==1
    assert f'python tools/learn/{script}' in text and 'explainer' in text


@pytest.mark.parametrize('name,script',LESSONS.items())
def test_every_output_block_is_what_the_script_prints(name,script):
    """A ```sh block holding one experiment command, then a ```text block: every line of it is printed by that command."""
    found=blocks(lesson(name));checked=0
    for (info,body),(next_info,expected) in zip(found,found[1:]):
        if info!='sh' or next_info!='text':continue
        words=shlex.split(body.strip())
        assert words[:2]==['python',f'tools/learn/{script}']
        printed=run(script,*words[2:])[0].split('\n')
        for line in filter(str.strip,expected.split('\n')):assert line in printed,f'{name}: {line!r} is not printed by {body.strip()}'
        checked+=1
    assert checked>=2,'the experiment and the changed run both need an output block'


def test_poses_order_matters_and_a_twist_is_an_arc():
    result=run('poses.py')[1]
    assert result['world_point']==pytest.approx([2.,2.])
    assert result['back_in_cart']==pytest.approx([1.,0.])
    assert result['wrong_order_error_m']>.1
    assert result['arc_end']==pytest.approx([.6366,.6366],abs=1e-4)
    assert run('poses.py','--turn-deg','180')[1]['arc_end']==pytest.approx([0.,.6366],abs=1e-4)


def test_deskew_straightens_the_wall():
    result=run('deskew.py')[1]
    assert result['raw_wall_error_m']>.2
    assert result['deskewed_wall_error_m']<.002
    assert .03<result['no_velocity_wall_error_m']<.06
    assert result['turn_only_shift_m']==pytest.approx(.7846,abs=1e-3)
    faster=run('deskew.py','--speed','1.0')[1]
    assert faster['no_velocity_wall_error_m']==pytest.approx(2*result['no_velocity_wall_error_m'],rel=.05)


def test_icp_recovers_a_corner_and_lies_in_a_corridor():
    result=run('icp.py')[1]
    corner,corridor=result['corner'],result['corridor']
    assert corner['position_error_m']<.02
    assert corridor['along_error_m']>.15 and corridor['across_error_m']<.02
    # the lie: the numbers that look like quality are as good as in the corner
    assert corridor['fitness']>.95 and corridor['rmse_m']<.02 and corridor['rank']==6
    assert corridor['weakest_direction_share']<corner['weakest_direction_share']/5
    assert result['graph_accepts'] and result['graph_error_m']>.15        # the moving path does not notice
    assert result['parked_reason'].startswith('ambiguous')               # the parked start does
    assert run('icp.py','--pillar')[1]['corridor']['along_error_m']<.03


def test_occupancy_evidence_unseen_and_change():
    result=run('occupancy.py')[1]
    assert result['cell_values']==pytest.approx([.85,.433,.0243,-.3761],abs=1e-3)
    assert result['behind_wall_known'] is False and result['planner_blocks_unseen'] is True
    assert result['removed']['disappeared']==1
    assert result['hidden']['disappeared']==0 and result['hidden']['unseen_share']>0
    assert result['free_forgotten_after_s']==pytest.approx(3.5)
    assert run('occupancy.py','--decay','0.96')[1]['free_forgotten_after_s']<2


def test_tracking_gain_occlusion_and_split_tracks():
    result=run('tracking.py')[1]
    assert result['tracker_x_m']==pytest.approx(result['hand_x_m'],abs=1e-9)
    assert result['ids_short_gap']==1 and result['ids_long_gap']==2
    assert result['ids_height_as_shipped']>=3 and result['ids_height_stable_people']<result['ids_height_as_shipped']
    assert run('tracking.py','--max-age','2.0')[1]['ids_long_gap']==1


def test_measuring_public_scores_flatter_the_winner():
    result=run('measuring.py')[1]
    assert result['own_scan_flagged']==0 and result['fresh_scan_flagged']>.1          # in-sample says nothing
    assert result['public_gain']>result['heldout_gain']                               # choosing flatters
    assert result['baseline_max']-result['baseline_min']>10*abs(result['public_gain'])  # noise is bigger than the gain
    assert result['best_open']!=result['best_wall']                                   # the scene decides the answer
    one=run('measuring.py','--public','1')[1]
    assert one['public_gain']>0 and one['heldout_gain']<-.1


# ---- names -----------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def defined(path):
    """Names a Python file defines: functions, classes, 'Class.method' and module-level variables."""
    names=set();tree=ast.parse((ROOT/path).read_text(encoding='utf-8'))
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.ClassDef)):names.add(node.name)
        if isinstance(node,ast.ClassDef):
            names|={f'{node.name}.{child.name}' for child in node.body if isinstance(child,ast.FunctionDef)}
        if isinstance(node,ast.Assign):names|={t.id for target in node.targets for t in ast.walk(target) if isinstance(t,ast.Name)}
    return names


@functools.lru_cache(maxsize=1)
def words_in_the_code():
    """Every identifier the repository's Python and YAML use: for settings and fields named without their file."""
    words=set()
    for folder in ('core','ingestion','slam_and_twin','perception_ml','tracking_and_navigation','command_center','tools','config'):
        for path in (ROOT/folder).rglob('*'):
            if path.suffix in ('.py','.yaml'):words|=set(re.findall(r'[A-Za-z_]\w+',path.read_text(encoding='utf-8')))
    return words


def test_readme_lists_every_lesson_in_order_with_a_time():
    text=lesson('README.md')
    rows=re.findall(r'^\|\s*\d\s*\|\s*\[[^\]]+\]\(([^)]+)\)\s*\|\s*(\d+) min',text,re.M)
    assert [name for name,_ in rows]==list(LESSONS) and all(int(m)>0 for _,m in rows)
    assert 'Know first' in text


@pytest.mark.parametrize('name',['README.md',*LESSONS])
def test_every_path_function_and_link_exists(name):
    text=lesson(name)
    for target in re.findall(r'\]\(([^)\s]+)\)',text):
        if target.startswith('http'):continue
        assert (LEARN/target.split('#')[0]).exists(),f'{name}: broken link {target}'
    prose=re.sub(r'^```.*?^```','',text,flags=re.M|re.S)
    for token in re.findall(r'`([^`\n]+)`',prose):
        if '::' in token:
            path,symbol=token.split('::')
            assert (ROOT/path).is_file() and symbol in defined(path),f'{name}: {token} does not exist'
        elif '/' in token and re.fullmatch(r'[\w./-]+',token):
            assert (ROOT/token).exists(),f'{name}: path {token} does not exist'
        elif re.fullmatch(r'[A-Za-z]\w*(\.\w+)*(\(\))?',token) and ('_' in token or token.endswith('()')):
            for part in token.removesuffix('()').split('.'):assert part in words_in_the_code(),f'{name}: {token} is not in the code'
    for info,body in blocks(text):
        for path in re.findall(r'\b(?:tools|docs|tests)/[\w./-]+\.\w+',body):assert (ROOT/path).exists(),f'{name}: {path}'


def test_the_lessons_name_their_code():
    for name in LESSONS:
        section=lesson(name).split('## Where it lives in the code')[1].split('\n## ')[0]
        assert len(re.findall(r'`[\w./-]+\.py::[\w.]+`',section))>=2,name
