"""The paper for the lab day, made from docs/LAB_DAY.md so that it cannot disagree with the runbook.

    python tools/paper_kit.py --output <folder>/lab_day_paper.pdf

Writes one A4 PDF: a sheet per person (their steps with clock times, what to do, the go/no-go line), the measurement
form, the floor tape plan, and the fallbacks with the cut order and the "never cut" list (fallback table from
docs/PRE_LAB_PLAN.md). The installed Chrome prints it; the HTML stays beside the PDF for printing by hand. Commands are
left out: they are typed at the laptop, where the runbook itself is open.

The runbook is read by its structure (headings, field names, tables), not by its sentences. When that structure changes
the tool stops and says what it did not find, instead of printing paper with a hole in it.
"""
from __future__ import annotations
import argparse,hashlib,html,os,re,shutil,subprocess,sys,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
LINES=('Start mark','Walk line','Crossing line','Radial line','Trigger line')


class RunbookError(ValueError):pass


def _need(found,what):
    if not found:raise RunbookError(f'not found: {what}. The runbook\'s format changed; update tools/paper_kit.py with it')
    return found


# --- reading ---------------------------------------------------------------------------------------------------------

def _inline(text):
    """Escaped text with `code`, **bold**, *italic*; a link keeps its words."""
    kept=[]
    def keep(match):kept.append(f'<code>{html.escape(match[1])}</code>');return f'\x00{len(kept)-1}\x00'
    text=html.escape(re.sub(r'`([^`]*)`',keep,re.sub(r'\[([^\]]*)\]\([^)]*\)',r'\1',text)))
    text=re.sub(r'\*\*(.+?)\*\*',r'<b>\1</b>',text);text=re.sub(r'(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])',r'<i>\1</i>',text)
    return re.sub('\x00(\\d+)\x00',lambda m:kept[int(m[1])],text)


def _cells(line):return [c.strip() for c in line.strip().strip('|').split('|')]


def _table(text,header):
    """The body rows of the table with exactly these column names."""
    lines=text.split('\n')
    for i,line in enumerate(lines):
        if line.startswith('|') and _cells(line)==header:
            rows=[]
            for row in lines[i+2:]:
                if not row.startswith('|'):break
                rows.append(_cells(row))
            return _need(rows,f'rows in the table {" | ".join(header)}')
    return None


def markdown(text):
    """The subset of markdown the runbook's steps use, as HTML. Command blocks are left out."""
    out=[];block=[];kind=None;fenced=False
    def flush():
        nonlocal block,kind
        if kind=='p':
            line=' '.join(block)
            if not re.fullmatch(r'\*[^*]+:\*',line):out.append(f'<p>{_inline(line)}</p>')  # a lone "*Calibrated:*" labels a command
        elif kind in ('ol','ul'):out.append(f'<{kind}>'+''.join(f'<li>{_inline(item)}</li>' for item in block)+f'</{kind}>')
        elif kind=='table':
            rows=[_cells(r) for r in block if not set(r)<=set('|-: ')]
            out.append('<table class="grid">'+''.join('<tr>'+''.join(f'<{"th" if i==0 else "td"}>{_inline(c)}</{"th" if i==0 else "td"}>' for c in row)+'</tr>' for i,row in enumerate(rows))+'</table>')
        block=[];kind=None
    for raw in text.split('\n'):
        line=raw.strip()
        if line.startswith('```'):
            if not fenced:
                flush()
                if out and out[-1].endswith(':</p>'):out[-1]=out[-1][:-5]+' (on the laptop, LAB_DAY.md).</p>'  # the commands it announces are not on paper
            fenced=not fenced;continue
        if fenced:continue
        item=re.match(r'(\d+\.|-) +(.*)',raw)
        if not line:
            if kind not in ('ol','ul'):flush()
        elif item:
            wanted='ul' if item[1]=='-' else 'ol'
            if kind!=wanted:flush();kind=wanted
            block.append(item[2])
        elif kind in ('ol','ul') and raw.startswith(' '):block[-1]+=' '+line
        elif line.startswith('|'):
            if kind!='table':flush();kind='table'
            block.append(line)
        else:
            if kind!='p':flush();kind='p'
            block.append(line)
    flush();return ''.join(out)


def _field(body,name,step):
    found=re.search(rf'^\*\*{re.escape(name)}:\*\*[ \t]*(.*?)(?=\n[ \t]*\n|\n\*\*|\Z)',body,re.M|re.S)
    if not found:raise RunbookError(f'step {step}: no **{name}:** line')
    return ' '.join(found[1].split())


def parse_runbook(text):
    text=text.replace('\r\n','\n')
    section=_need(re.search(r'^\*\*Who does what\*\*.*?\n\n(.*?)\n\n',text,re.M|re.S),'the "Who does what" list')[1]
    roles={m[2]:(m[1].strip(),' '.join(m[3].split())) for m in re.finditer(r'^- \*\*([^*(]+)\((\w)\):\*\*(.*?)(?=\n- |\Z)',section,re.M|re.S)}
    _need(len(roles)>=3,'three people with a letter in the "Who does what" list')
    table=_need(_table(text,['Step','What','Who','Min','Clock']),'the timetable | Step | What | Who | Min | Clock |')
    table={int(r[0]):{'what':r[1],'who':r[2],'minutes':r[3],'clock':r[4]} for r in table}
    parts=re.split(r'^### Step (\d+)\. (.+)$',text,flags=re.M)
    sections=[(int(parts[i]),parts[i+1].strip(),re.split(r'^## ',parts[i+2],maxsplit=1,flags=re.M)[0]) for i in range(1,len(parts),3)]
    numbers=[n for n,_,_ in sections]
    if not numbers or numbers!=list(range(1,len(numbers)+1)) or sorted(table)!=numbers:
        raise RunbookError(f'the step sections ({numbers}) and the timetable ({sorted(table)}) do not list the same steps from 1')
    steps=[]
    for number,title,body in sections:
        who=_field(body,'Who',number);minutes=_field(body,'Minutes',number);go=_field(body,'Go / no-go',number);_field(body,'Good',number)
        todo=_need(re.search(r'^\*\*Minutes:\*\*[^\n]*\n(.*?)^\*\*Good:\*\*',body,re.M|re.S),f'step {number}: the instructions between Minutes and Good')[1]
        both=f'{who}, {table[number]["who"]}'
        people=[r for r in roles if re.search(r'\ball\b',both) or re.search(rf'\b{r}\b',both)]
        _need(people,f'step {number}: a person in its Who line')
        steps.append({'n':number,'title':title,'who':who,'minutes':minutes,'go':go,'todo':todo,'people':people,'clock':table[number]['clock']})
    rows=_need(_table(text,['Placeholder','Meaning','From']),'the placeholder table | Placeholder | Meaning | From |')
    measured=[{'name':name,'meaning':meaning,'source':source} for cell,meaning,source in rows if re.search(r'\bstep \d',source) for name in re.findall(r'<([A-Z_0-9]+)>',cell)]
    _need(measured,'placeholders that come from a step of the day')
    cut=_need(re.search(r'^\*\*If time runs short, cut in this order:\*\*\s*\n(.*?)(?=^\*\*Never|^## )',text,re.M|re.S),'the "cut in this order" list')[1]
    never=' '.join(_need(re.search(r'^\*\*Never cut:\*\*(.*?)(?=\n[ \t]*\n)',text,re.M|re.S),'the "Never cut" paragraph')[1].split())
    return {'roles':roles,'steps':steps,'measured':measured,'cut':cut,'never':never}


def parse_fallbacks(plan):
    body=_need(re.search(r'^## Fallbacks for the day\n(.*?)(?=^## |\Z)',plan.replace('\r\n','\n'),re.M|re.S),'"## Fallbacks for the day" in PRE_LAB_PLAN.md')[1]
    start=_need(re.search(r'^\|',body,re.M),'the Fallbacks table').start()
    end=start+len(_need(re.match(r'(?:\|[^\n]*\n?)+',body[start:]),'the Fallbacks table')[0])
    _need(len(body[start:end].strip().split('\n'))>=3,'rows in the Fallbacks table')
    return body[:start].strip(),body[start:end]


def floor_lines(runbook):
    """The five taped lines of step 3 and the lengths the drawing shows, each read from its own bullet."""
    step=_need([s for s in runbook['steps'] if '**Walk line**' in s['todo']],'a step with a "**Walk line**" bullet')[0]
    text={}
    for name in LINES:
        found=_need(re.search(rf'\*\*{name}\*\*(.*?)(?=\*\*|\n- |\n\n|\Z)',step['todo'],re.S),f'"**{name}**" in step {step["n"]}')
        text[name]=' '.join(found[1].split())
    number=r'([\d.]+\s*[-–]\s*[\d.]+)'
    def read(name,pattern):return _need(re.search(pattern,text[name]),f'the length of the {name} in step {step["n"]}')[1]
    return step,{'walk_long':read('Walk line',number+r' m long'),'walk_from':read('Walk line',number+r' m from'),'waypoint':read('Walk line',r'every ([\d.]+) m'),
                 'mark':read('Radial line',r'every ([\d.]+) m'),'trigger':read('Trigger line',number+r' m in front')}


# --- pages -----------------------------------------------------------------------------------------------------------

STYLE='''@page{size:A4;margin:14mm 10mm 10mm;@bottom-right{content:"page " counter(page) " of " counter(pages);font:11pt Arial,sans-serif;color:#000}}
*{box-sizing:border-box}html{background:#fff}body{font:11pt/1.22 Arial,Helvetica,sans-serif;color:#000;background:#fff;margin:0 auto;max-width:190mm}
section{break-before:page}section:first-of-type{break-before:auto}h1{font-size:16pt;margin:0 0 1mm}h2{font-size:12.5pt;margin:3mm 0 1mm}h3{font-size:11.5pt;margin:0 0 0.5mm;border-top:2.5px solid #000;padding-top:1mm}p{margin:0.8mm 0}
ol,ul{margin:0.8mm 0;padding-left:5mm}li{margin:0.2mm 0}code{font-family:Consolas,"Courier New",monospace;font-size:11pt;overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%}.grid th,.grid td{border:1px solid #000;padding:0.6mm 1.2mm;text-align:left;vertical-align:top;font-size:11pt;overflow-wrap:anywhere}
.cols{column-count:2;column-gap:7mm;column-rule:1px solid #000;orphans:2;widows:2}.step{margin:0 0 2.5mm}.cols table{break-inside:avoid}.head,.go{break-inside:avoid}.head{break-after:avoid}
tr{break-inside:avoid}h2{break-after:avoid}.go{border:2px solid #000;padding:0.8mm 1.5mm;margin-top:1mm}.cols .grid th:first-child,.cols .grid td:first-child{white-space:nowrap;width:1%}
.box{display:block;width:100%;height:6.5mm;border:1.5px solid #000}.three{display:flex;gap:2mm}.three>div{flex:1}.fill td{height:8mm}svg{display:block;margin:2mm auto}'''


def _sheet(letter,runbook):
    name,duty=runbook['roles'][letter];title=f'{name} ({letter})';steps=[]
    for s in runbook['steps']:
        if letter not in s['people']:continue
        steps.append(f'<div class="step"><div class="head"><h3>Step {s["n"]}. {_inline(s["title"])}</h3>'
            f'<p><b>Clock {html.escape(s["clock"])} min</b> &nbsp; started ____:____ &nbsp; done [&nbsp;&nbsp;]</p>'
            f'<p><b>Who:</b> {_inline(s["who"])}</p></div>{markdown(s["todo"])}<div class="go"><b>Go / no-go:</b> {_inline(s["go"])}</div></div>')
    # The name runs along the top of every page of the sheet, so a second page cannot be taken for someone else's.
    header=f'@page sheet{letter}{{@top-left{{content:"{title} - lab day sheet";font:bold 11pt Arial,sans-serif;color:#000}}}}#sheet-{letter}{{page:sheet{letter}}}'
    return (f'<section id="sheet-{letter}"><style>{header}</style><h1>{html.escape(title)}</h1><p>{_inline(duty[:1].upper()+duty[1:])}</p>'
            f'<p>Step 1 starts at ____:____. Clock is in minutes from then.</p><div class="cols">{"".join(steps)}</div></section>')


def _grid(head,rows,ident='',widths=()):
    cols=''.join(f'<col style="width:{w}%">' for w in widths)
    return ('<table'+(f' id="{ident}"' if ident else '')+' class="grid fill">'+(f'<colgroup>{cols}</colgroup>' if cols else '')+
            '<thead><tr>'+''.join(f'<th>{h}</th>' for h in head)+'</tr></thead>'+''.join(rows)+'</table>')


BOX='<span class="box"></span>'


def _form(runbook):
    rows=[]
    for m in runbook['measured']:
        unit=re.search(r',\s*(mm|cm|m)\b',m['meaning']);parts=re.search(r'`(\w+(?:,\w+)+)`',m['meaning'])
        boxes='<div class="three">'+''.join(f'<div>{html.escape(p)}{BOX}</div>' for p in parts[1].split(','))+'</div>' if parts else BOX
        rows.append(f'<tr id="p-{m["name"]}"><td><code>{m["name"]}</code> {_inline(m["meaning"])}</td><td>{boxes}</td><td>{unit[1] if unit else "-"}</td><td>{_inline(m["source"])}</td></tr>')
    out=['<section id="form"><h1>Measurement form</h1><p>Date: ______________ &nbsp; Written by: ______________</p><h2>Values the commands need</h2>',
         _grid(('Name and meaning','Value','Unit','From'),rows,widths=(50,28,7,15))]
    text=' '.join(s['todo'] for s in runbook['steps'])
    wanted=re.search(r'(\d+)\s*-\s*(\d+) spans',text);count=max(10,int(wanted[2]) if wanted else 10)
    spans=[f'<tr><td>{i}</td>'+'<td></td>'*6+'</tr>' for i in range(1,count+1)]
    out.append('<h2>Tape spans (each taped twice)</h2><p>At or above L2 height, different directions, at least two over 3 m. Photograph both ends.</p>'+
               _grid(('No.','Name','From','To','Tape (mm)','Tape, second reading (mm)','Photos'),spans,'spans',(6,18,17,17,15,17,10)))
    marks=[f'<tr><td>{i}</td><td></td><td>{i}</td><td></td></tr>' for i in range(1,11)]
    out.append('<h2>Floor marks: distance from the start mark</h2>'+_grid(('Walk waypoint','Distance (m)','Radial mark','Distance (m)'),marks,widths=(18,32,18,32)))
    ends=[f'<tr><td>{n}</td><td></td><td></td></tr>' for n in ('Walk line, start','Walk line, end','Crossing line, start','Crossing line, end','Carton edge, far away')]
    out.append('<h2>Line ends, from the L2 with the cart on the start mark</h2>'+_grid(('Point','Ahead (m)','Left (m), right is minus'),ends,'ends',widths=(40,30,30)))
    timed=_need([t for s in runbook['steps'] if (t:=_table(s['todo'],['Seconds','Action']))],'the timed table | Seconds | Action | of the walk recording')[0]
    out.append('<h2>Walk recording: what really happened</h2>'+_grid(('Seconds','Action','Really started at (s)','People'),
        [f'<tr><td>{_inline(a)}</td><td>{_inline(b)}</td><td></td><td></td></tr>' for a,b in timed],widths=(14,54,20,12)))
    out.append('<h2>After the moving scan</h2><p>Cart back on its mark, off by ________ cm; heading off by ________ degrees.</p>')
    out.append('<h2>Room truth (only with spare time)</h2>'+_grid(('Room','Tape (m)','Tape, second reading (m)'),
        [f'<tr><td>{n}</td><td></td><td></td></tr>' for n in ('Length','Width','Ceiling height')],widths=(40,30,30))+'</section>')
    return ''.join(out)


def _floor(runbook):
    step,v=floor_lines(runbook)
    def words(x,y,text,anchor='start',bold=False):
        return f'<text x="{x}" y="{y}" font-size="4.3" text-anchor="{anchor}"{" font-weight=\"bold\"" if bold else ""}>{html.escape(text)}</text>'
    def line(x1,y1,x2,y2,width=1.2,dash=''):
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#000" stroke-width="{width}"{f" stroke-dasharray=\"{dash}\"" if dash else ""}/>'
    draw=[line(20,70,160,70)]+[line(20+i*17.5,67,20+i*17.5,73,.8) for i in range(9)]
    draw+=[words(20,57,'Walk line',bold=True),words(20,63,f'{v["walk_long"]} m long'),words(20,80,f'waypoint every {v["waypoint"]} m')]
    draw+=[line(100,30,100,112),words(103,35,'Crossing line',bold=True),words(103,41,'near the middle')]
    draw+=[line(90,178,25,100)]+[line(90-13*i-2,178-15.6*i+1.7,90-13*i+2,178-15.6*i-1.7,.8) for i in range(1,6)]
    draw+=[words(5,112,'Radial line',bold=True),words(5,118,'mark every'),words(5,124,f'{v["mark"]} m')]
    draw+=[line(150,70,150,178,.5,'2 2'),line(92,178,152,178,.3,'1 2'),words(147,100,f'{v["walk_from"]} m from the L2','end')]
    draw+=[line(75,135,105,135,2),words(109,134,'Trigger line',bold=True),words(109,140,f'{v["trigger"]} m in front'),line(90,137,90,156,.5,'2 2')]
    draw+=['<rect x="80" y="168" width="20" height="28" fill="none" stroke="#000" stroke-width="0.8"/>','<circle cx="90" cy="178" r="3" fill="#000"/>',
           line(90,174,90,158,.8),'<path d="M90 155l-3 6h6z" fill="#000"/>',words(76,184,'cart and L2','end'),words(76,190,'arrow: forward','end')]
    draw+=[line(103,166,103,188,1.8),'<path d="M103 190v9h-11" fill="none" stroke="#000" stroke-width="1.8"/>',
           words(108,183,'Start mark',bold=True),words(108,189,'L of tape at one wheel,'),words(108,195,'line along the side,'),words(108,201,'arrow for the heading')]
    draw.append(words(5,206,'Not to scale.'))
    return (f'<section id="floor"><h1>Floor tape plan (step {step["n"]})</h1><svg viewBox="0 0 170 210" width="158mm" height="195mm" role="img" aria-label="Floor tape plan seen from above" '
            f'font-family="Arial">{"".join(draw)}</svg>{markdown(step["todo"])}</section>')


def _fallbacks(runbook,rule,table):
    return ('<section id="fallbacks"><h1>If something fails</h1>'+markdown(rule+'\n\n'+table)+'<h2>If time runs short, cut in this order</h2>'+
            markdown(runbook['cut'])+f'<div class="go"><b>Never cut:</b> {_inline(runbook["never"])}</div></section>')


def build_html(runbook_text,plan_text):
    runbook=parse_runbook(runbook_text);rule,table=parse_fallbacks(plan_text)
    stamp=hashlib.sha256(runbook_text.replace('\r\n','\n').encode('utf-8')).hexdigest()[:10]
    body=''.join(_sheet(letter,runbook) for letter in runbook['roles'])+_form(runbook)+_floor(runbook)+_fallbacks(runbook,rule,table)
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>AetherTwin lab day paper</title><style>{STYLE}</style>'
            f'<body>{body}<p>Made from docs/LAB_DAY.md (version {stamp}) on {time.strftime("%d %b %Y")}. If the runbook changes, print again.</p></body></html>')


# --- PDF -------------------------------------------------------------------------------------------------------------

def find_chrome():
    """The installed Chrome (or Edge, or a Chromium on the path)."""
    places=[os.environ.get('AETHERTWIN_CHROME')]
    for base in ('PROGRAMFILES','PROGRAMFILES(X86)','LOCALAPPDATA'):
        if os.environ.get(base):places+=[str(Path(os.environ[base])/p) for p in ('Google/Chrome/Application/chrome.exe','Microsoft/Edge/Application/msedge.exe')]
    places+=[shutil.which(n) for n in ('google-chrome','chromium','chromium-browser','chrome')]
    return next((p for p in places if p and Path(p).is_file()),None)


def run_chrome(command,timeout=120):
    process=subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:return process.wait(timeout)
    except subprocess.TimeoutExpired:
        if os.name=='nt':subprocess.run(['taskkill','/T','/F','/PID',str(process.pid)],capture_output=True)  # this process and its children only
        process.kill();return -1


def print_pdf(source,output,chrome,run):
    """True when output was written. Chrome prints into a fresh folder, so an old file never passes for a new one."""
    with tempfile.TemporaryDirectory(prefix='paper_kit_',ignore_cleanup_errors=True) as scratch:
        made=Path(scratch)/'paper.pdf'
        code=run([chrome,'--headless','--disable-gpu','--no-first-run','--no-pdf-header-footer',f'--user-data-dir={Path(scratch)/"profile"}',
                  f'--print-to-pdf={made}',source.resolve().as_uri()])
        if code!=0 or not made.is_file() or not made.read_bytes().startswith(b'%PDF'):return False
        shutil.move(made,output);return True


def main(argv=None,run=run_chrome):
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--output',type=Path,required=True,help='PDF to write (the HTML goes beside it)')
    p.add_argument('--runbook',type=Path,default=ROOT/'docs/LAB_DAY.md');p.add_argument('--plan',type=Path,default=ROOT/'docs/PRE_LAB_PLAN.md')
    p.add_argument('--chrome',help='Chrome or Edge to print with (default: the installed one)')
    a=p.parse_args(argv)
    if a.output.suffix.lower()!='.pdf':print('error: --output must be a .pdf path',file=sys.stderr);return 2
    try:page=build_html(a.runbook.read_text(encoding='utf-8'),a.plan.read_text(encoding='utf-8'))
    except (RunbookError,OSError) as error:print(f'error: {error}',file=sys.stderr);return 2
    a.output.parent.mkdir(parents=True,exist_ok=True);source=a.output.with_suffix('.html');source.write_text(page,encoding='utf-8')
    chrome=a.chrome or find_chrome()
    if not (chrome and Path(chrome).is_file() and print_pdf(source,a.output,chrome,run)):
        print(f'No PDF was made (no usable Chrome). Open {source} in a browser and print it: A4, scale 100 %.',file=sys.stderr);return 1
    print(f'wrote {a.output} and {source.name}. Print on A4 at 100 %.');return 0


if __name__=='__main__':raise SystemExit(main())
