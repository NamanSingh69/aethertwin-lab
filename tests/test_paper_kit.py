"""tools/paper_kit.py: the paper for the lab day is made from docs/LAB_DAY.md, so it cannot disagree with the runbook.

The runbook is read here a second time, independently of the tool. A change of its structure must stop the tool; a change
of its wording must not.
"""
import html,re,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
RUNBOOK=(ROOT/'docs/LAB_DAY.md').read_text(encoding='utf-8').replace('\r\n','\n')
PLAN=(ROOT/'docs/PRE_LAB_PLAN.md').read_text(encoding='utf-8').replace('\r\n','\n')


def mod():
    from tools import paper_kit
    return paper_kit


def build(runbook=RUNBOOK,plan=PLAN):return mod().build_html(runbook,plan)


def words(text):
    """Markdown or HTML as plain words, for comparing the two."""
    text=re.sub(r'<style.*?</style>','',text,flags=re.S);text=re.sub(r'\]\([^)]*\)','',text)
    text=html.unescape(re.sub(r'</?[a-z][^<>]*>','',re.sub(r'(</(p|li|h\d|td|th|div|tr|text)>|<br>)','\\1 ',text)))
    return ' '.join(re.sub(r'[`*\[\]]','',text).split())


def section(page,name):
    found=re.search(rf'<section id="{name}".*?</section>',page,re.S);assert found,f'no section {name}';return found[0]


def steps():
    parts=re.split(r'^### Step (\d+)\. (.+)$',RUNBOOK,flags=re.M)
    return [(int(parts[i]),parts[i+1].strip(),re.split(r'^## ',parts[i+2],maxsplit=1,flags=re.M)[0]) for i in range(1,len(parts),3)]


def field(body,name):return re.search(rf'\*\*{re.escape(name)}:\*\*(.*?)(?=\n\n|\Z)',body,re.S)[1].strip()


def test_every_step_is_on_the_sheet_of_everyone_in_its_who_line():
    page=build();found=steps();assert len(found)>=10
    for letter in 'ORS':
        sheet=words(section(page,f'sheet-{letter}'))
        clock={int(m[1]):m[2] for m in re.finditer(r'^\| (\d+) \|[^\n]*\| (\d+-\d+) \|$',RUNBOOK,re.M)}
        for number,title,body in found:
            who=field(body,'Who');named=re.search(rf'\b{letter}\b',who) or re.search(r'\ball\b',who)
            if not named:continue
            assert f'Step {number}. {words(title)}' in sheet,(letter,number)
            assert clock[number] in sheet and words(who) in sheet,(letter,number)
            assert words(field(body,'Go / no-go')) in sheet,(letter,number)
    assert 'Step 11.' not in words(section(page,'sheet-S')),'a step nobody asked the scribe to do'


def test_the_sheets_say_what_to_do_and_leave_the_commands_on_the_laptop():
    page=build();scribe=words(section(page,'sheet-S'));operator=section(page,'sheet-O')
    assert 'Walk line' in scribe and 'Crossing line' in scribe,'what to do in step 3'
    assert 'nobody in the room or in view' in scribe,'the timed table of step 9, which the scribe calls'
    assert '--output reports/lab_jan27' not in page and 'robocopy $env' not in words(operator)
    assert '<LIDAR_H>' not in page and '&lt;LIDAR_H&gt;' in page


def test_every_measured_placeholder_is_on_the_form():
    form=section(build(),'form')
    rows=re.findall(r'^\| ((?:`<[A-Z_]+>` ?)+)\|([^|]*)\| *(step \d+[^|]*)\|$',RUNBOOK,re.M)
    names=[n for cell,_,_ in rows for n in re.findall(r'<([A-Z_]+)>',cell)]
    assert len(names)>=10 and 'WALK_LINE' not in names,'picked after the session, not measured on the day'
    for name in names:
        row=re.search(rf'<tr id="p-{name}".*?</tr>',form,re.S);assert row and 'class="box"' in row[0],name
    assert re.search(r'<tr id="p-LIDAR_H".*?<td>m</td>',form,re.S),'the unit'
    camera=re.search(r'<tr id="p-CAM_GUESS".*?</tr>',form,re.S)[0]
    assert camera.count('class="box"')==3 and all(w in camera for w in ('forward','left','up'))
    spans=re.search(r'<table id="spans".*?</table>',form,re.S)[0]
    assert 'second reading' in words(spans) and 'mm' in words(spans) and len(re.findall(r'<tr',spans))>=11
    assert 'nobody in the room or in view' in words(form),'the parts of step 9 with a box for when each really started'


def test_the_floor_plan_has_the_lines_and_lengths_of_step_3():
    drawing=words(section(build(),'floor'))
    for label in ('Start mark','Walk line','Crossing line','Radial line','Trigger line','6-8 m','1-4 m','every 1 m','every 0.5 m','1.5-2 m'):assert label in drawing,label
    assert '<svg' in section(build(),'floor')
    changed=RUNBOOK.replace('6-8 m long','5-7 m long').replace('1.5-2 m in front','1-1.5 m in front')
    assert changed!=RUNBOOK
    drawing=words(section(build(changed),'floor'));assert '5-7 m' in drawing and '1-1.5 m' in drawing and '6-8 m' not in drawing


def test_the_fallbacks_and_the_never_cut_list_are_there():
    page=words(section(build(),'fallbacks'))
    rows=re.findall(r'^\| (.+?) \| (.+?) \| (.+?) \|$',PLAN.split('## Fallbacks for the day')[1].split('\n## ')[0],re.M)
    assert len(rows)>=7
    for row in rows:
        if set(row[0])<=set('-'):continue
        for cell in row:assert words(cell) in page,cell
    never=re.search(r'\*\*Never cut:\*\*(.*?)\n\n',RUNBOOK,re.S)[1]
    assert words(never) in page and 'The radial walk in step 9' in page


def test_new_wording_is_carried_onto_the_paper():
    changed=RUNBOOK.replace('No people in view.','No people in view. A brand new sentence for step six.').replace('**While it builds:**','A new line in step seven.\n\n**While it builds:**')
    assert changed!=RUNBOOK
    page=words(build(changed));assert 'A brand new sentence for step six.' in page and 'A new line in step seven.' in page


@pytest.mark.parametrize('old,new,says',[
    ('**Who:** R pushes','**People:** R pushes','step 6.*Who'),
    ('**Go / no-go:** `RECORD AGAIN`','**Gate:** `RECORD AGAIN`','step 6.*Go / no-go'),
    ('### Step 4. ','### Part 4. ','step'),
    ('| Step | What | Who | Min | Clock |','| Step | What | Who | Minutes |','timetable'),
    ('| Placeholder | Meaning | From |','| Name | Meaning |','placeholder'),
    ('**Who does what**','**Roles**','Who does what'),
    ('**Never cut:**','Keep:','Never cut'),
    ('**Walk line**','Walk line','Walk line'),
    ('**If time runs short, cut in this order:**','Cut:','cut in this order'),
])
def test_a_changed_format_stops_the_tool(old,new,says):
    assert old in RUNBOOK,'the test lost its anchor'
    with pytest.raises(mod().RunbookError,match=says):build(RUNBOOK.replace(old,new,1))


def test_a_plan_without_the_fallback_table_stops_the_tool():
    with pytest.raises(mod().RunbookError,match='Fallbacks'):build(plan=PLAN.replace('## Fallbacks for the day','## Other'))


def test_nothing_is_smaller_than_11_pt_and_the_paper_is_black_on_white():
    page=build()
    sizes=[(float(v),unit) for v,unit in re.findall(r'font(?:-size)?:\s*(?:\d{3} )?([\d.]+)(pt|px|mm|em)',page)]
    assert sizes and all(unit=='pt' and v>=11 for v,unit in sizes),sizes
    drawn=[float(v) for v in re.findall(r'<text[^>]*font-size="([\d.]+)"',page)]
    assert drawn and min(drawn)>=11*25.4/72,'svg units are millimetres'
    assert set(re.findall(r'(?<![-\w])color:\s*(#\w+)',page))<={'#000'} and 'background:#fff' in page


def test_the_pdf_is_printed_by_the_installed_chrome_to_the_path_given(tmp_path):
    seen=[]
    def chrome(command):
        seen.append(command);target=next(w.split('=',1)[1] for w in command if w.startswith('--print-to-pdf='));Path(target).write_bytes(b'%PDF-1.4 stub');return 0
    out=tmp_path/'kit'/'paper.pdf'
    assert mod().main(['--output',str(out),'--chrome',sys.executable],run=chrome)==0
    assert out.read_bytes().startswith(b'%PDF') and out.with_suffix('.html').is_file()
    command=seen[0];assert command[0]==sys.executable and {'--headless','--no-pdf-header-footer'}<=set(command) and command[-1].startswith('file:')
    assert any(w.startswith('--user-data-dir=') for w in command),'never the profile of a Chrome that is open'


def test_without_a_pdf_the_html_stays_and_the_tool_says_so(tmp_path,capsys):
    out=tmp_path/'paper.pdf';out.write_bytes(b'old paper')
    assert mod().main(['--output',str(out),'--chrome',sys.executable],run=lambda command:1)==1
    assert out.with_suffix('.html').is_file() and out.read_bytes()==b'old paper'
    assert 'paper.html' in capsys.readouterr().err
    assert mod().main(['--output',str(tmp_path/'p.pdf'),'--chrome',str(tmp_path/'no_chrome.exe')],run=lambda command:0)==1
    assert mod().main(['--output',str(tmp_path/'p.html')],run=lambda command:0)==2,'the output is the PDF'


def test_a_sentence_that_announces_commands_says_where_they_are():
    for text in ('Run these three:\n\n```powershell\nrig.py push\n```\n','Run these three:\n```sh\nrig.py push\n```\n'):
        out=mod().markdown(text)
        assert 'rig.py push' not in out and 'Run these three (on the laptop, LAB_DAY.md).' in words(out),out
    assert words(mod().markdown('*LiDAR-only:*\n\n```powershell\nx\n```\nAfter it.'))=='After it.','a label of a command goes with the command'


def test_whoever_the_timetable_puts_on_a_step_is_told_what_to_do_in_it():
    # Steps 9 and 10 are "all" in the timetable and need walkers, but their "Who" line does not name the rig hand.
    rig=words(re.search(r'<section id="sheet-R".*?</section>',build(),re.S)[0])
    assert 'one person on the walk line' in rig and 'walks across, 20 times' in rig
