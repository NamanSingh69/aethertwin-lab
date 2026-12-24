"""tools/backup_plan.py: no missing part, and no two together, leaves the day without a plan."""
import itertools
from pathlib import Path
import pytest
from tools import backup_plan as b
from tests.test_lab_runbook import commands

ROOT=Path(__file__).resolve().parents[1]


def test_every_missing_part_and_every_pair_leaves_something_to_do():
    for n in (1,2):
        for missing in itertools.combinations(b.PARTS,n):
            path,steps=b.plan(missing);assert path in b.PATHS and all(steps[m] for m in missing),missing
            assert not any(s.startswith('NONE') for s in steps.values()) or path=='no sensor',missing


@pytest.mark.parametrize('missing,path',[((),'full'),(('camera',),'LiDAR-only'),(('board',),'full'),(('board','monitor'),'full'),(('board','monitor','cardboard'),'LiDAR-only'),(('pi',),'LiDAR-only'),(('pi','other_computer'),'LiDAR-only'),
    (('pi','other_computer','usb_ethernet'),'no sensor'),(('l2',),'no sensor'),(('l2_supply',),'full'),(('l2_supply','bench_supply'),'no sensor'),(('drive',),'full'),(('sd_card','usb_ethernet','other_computer'),'no sensor'),(('laptop',),'recording only'),(('laptop','other_computer'),'no sensor'),(tuple(b.PARTS),'no sensor')])
def test_the_path_for_the_known_cases(missing,path):assert b.plan(missing)[0]==path


def test_a_substitute_is_never_one_of_the_missing_parts():
    for missing in itertools.combinations(b.PARTS,2):
        for m,text in b.plan(missing)[1].items():
            used=b.chosen(m,set(missing));assert used is None or not set(used.needs)&set(missing)


def parser_accepts(module,argv):
    import argparse
    class Parsed(Exception):pass
    real=argparse.ArgumentParser.parse_args
    def only_parse(self,args=None,namespace=None):real(self,args,namespace);raise Parsed
    with pytest.MonkeyPatch.context() as m:
        m.setattr(argparse.ArgumentParser,'parse_args',only_parse)
        with pytest.raises(Parsed):module.main(argv)


def test_the_page_is_made_from_the_tool_and_its_commands_exist():
    page=(ROOT/'docs/BACKUP_PLAN.md').read_text(encoding='utf-8');assert page==b.page(),'run: python tools/backup_plan.py --write'
    from tools import rig,backup_recordings,recording_qa  # noqa: F401
    typed=[c for _,c in commands(page)];assert any('--no-camera' in c for c in typed) and any('rig.py use' in c for c in typed)
    script=lambda c,name:[x.replace('$env:USERPROFILE','C:/u').replace('\\','/') for x in c.split(f'tools/{name}.py ')[1].split()]
    for c in typed:
        if 'recording_qa' in c:parser_accepts(recording_qa,script(c,'recording_qa'))
        if 'backup_recordings' in c:parser_accepts(backup_recordings,script(c,'backup_recordings'))
        if 'tools/rig.py' in c:rig.build_parser().parse_args(c.split('tools/rig.py ')[1].replace('<ADDRESS>','192.168.137.60').split())


def test_the_runbook_and_the_parts_list_point_to_it():
    for name in ('LAB_DAY.md','PRE_LAB_PLAN.md','PARTS_LIST.md'):assert 'BACKUP_PLAN.md' in (ROOT/'docs'/name).read_text(encoding='utf-8')


def test_the_command_line(capsys):
    assert b.main(['camera','pi'])==0 and 'LiDAR-only' in capsys.readouterr().out
    with pytest.raises(SystemExit):b.main(['nonsense'])
