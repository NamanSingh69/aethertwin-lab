import sys
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import lab_preflight as lp


def test_exit_code_is_the_worst_status(monkeypatch,capsys):
    monkeypatch.setattr(lp,'CHECKS',(lambda:[lp.result('a','PASS','ok')],));assert lp.main([])==0
    monkeypatch.setattr(lp,'CHECKS',(lambda:[lp.result('a','PASS','ok'),lp.result('b','WARN','hm','do x')],));assert lp.main([])==1
    def broken():raise RuntimeError('boom')
    monkeypatch.setattr(lp,'CHECKS',(broken,));assert lp.main([])==2 and 'boom' in capsys.readouterr().out


def test_disk_check_thresholds(tmp_path):
    assert lp.check_disk(tmp_path,need_gb=0.001)[0]['status']=='PASS'
    assert lp.check_disk(tmp_path,need_gb=10**9)[0]['status']=='FAIL'


def test_the_capture_key_is_checked_for_presence_and_never_read(monkeypatch):
    opened=[];real=Path.read_text;real_bytes=Path.read_bytes
    def guard(self,*a,**k):
        if self.name.endswith('.key'):opened.append(self)
        return real(self,*a,**k)
    def guard_bytes(self,*a,**k):
        if self.name.endswith('.key'):opened.append(self)
        return real_bytes(self,*a,**k)
    monkeypatch.setattr(Path,'read_text',guard);monkeypatch.setattr(Path,'read_bytes',guard_bytes)
    monkeypatch.setattr(lp,'run',lambda cmd,timeout=120:(0,'640 4'))
    names=[r['check'] for r in lp.check_config()]
    assert 'Capture stream key (presence only)' in names and not opened


GB=2**30
BEST='ded574b5-45a0-4f42-8737-46345c09c238';BALANCED='00000000-0000-0000-0000-000000000000'
PLAN='Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)'
def overlay(guid):return f'HKEY_LOCAL_MACHINE\\X\n    ActiveOverlayAcPowerScheme    REG_SZ    {guid}'
def idle(ac,dc=600):
    return ('  Minimum Possible Setting: 0x00000000\n  Maximum Possible Setting: 0xffffffff\n  Possible Settings increment: 0x00000001\n'
            f'  Current AC Power Setting Index: 0x{ac:08x}\n  Current DC Power Setting Index: 0x{dc:08x}')


class Calls:
    """Stands in for lab_preflight.run: answers by a word in the command and remembers what was asked."""
    def __init__(self,**answers):self.answers=answers;self.seen=[]
    def __call__(self,cmd,timeout=120):
        line=' '.join(cmd);self.seen.append(line)
        for word,answer in self.answers.items():
            if word in line:return answer if isinstance(answer,tuple) else (0,answer)
        return 1,'not found'


def only(rows):
    assert len(rows)==1;return rows[0]


def test_free_memory_passes_from_4_gb_and_only_warns_below():
    assert only(lp.check_memory(lambda:4*GB))['status']=='PASS'
    for free in (3.9,2.5,.5):
        row=only(lp.check_memory(lambda free=free:free*GB));assert row['status']=='WARN' and 'close other apps' in row['fix']
    def broken():raise OSError('no counters')
    row=only(lp.check_memory(broken));assert row['status']=='WARN' and 'could not be read' in row['detail']


def test_power_mode_wants_best_performance():
    good=only(lp.check_power_mode(Calls(getactivescheme=PLAN,ActiveOverlayAcPowerScheme=overlay(BEST)),windows=True))
    assert good['status']=='PASS' and 'Best performance' in good['detail'] and not good['fix']
    row=only(lp.check_power_mode(Calls(getactivescheme=PLAN,ActiveOverlayAcPowerScheme=overlay(BALANCED)),windows=True))
    assert row['status']=='WARN' and 'Balanced' in row['detail'] and 'Best performance' in row['fix']
    high='Power Scheme GUID: 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  (High performance)'
    assert only(lp.check_power_mode(Calls(getactivescheme=high),windows=True))['status']=='PASS'
    row=only(lp.check_power_mode(Calls(),windows=True));assert row['status']=='WARN' and 'could not be read' in row['detail']


@pytest.mark.parametrize('seconds,status',[(0,'PASS'),(7200,'PASS'),(3600,'WARN'),(300,'WARN')])
def test_sleep_on_mains_warns_when_the_pc_would_sleep_within_an_hour(seconds,status):
    calls=Calls(STANDBYIDLE=idle(seconds,dc=60),VIDEOIDLE=idle(600))
    row=only(lp.check_sleep(calls,windows=True));assert row['status']==status and bool(row['fix'])==(status=='WARN')
    assert 'screen off after 10 min' in row['detail']


def test_sleep_that_cannot_be_read_is_a_warning():
    for calls in (Calls(),Calls(STANDBYIDLE=idle(0)),Calls(STANDBYIDLE='no numbers here',VIDEOIDLE=idle(0))):
        row=only(lp.check_sleep(calls,windows=True));assert row['status']=='WARN' and 'could not be read' in row['detail'] and row['fix']


@pytest.mark.parametrize('text,status,word',[('state=On\nband=FiveGigahertz','PASS','5 GHz'),('state=On\nband=TwoPointFourGigahertz','WARN','2.4 GHz'),
    ('state=On\nband=Auto','WARN','Auto'),('state=On','WARN','could not be read'),('state=Off\nband=FiveGigahertz','WARN','off'),
    ('state=Unknown\nband=Auto','WARN','Unknown'),('','WARN','could not be read')])
def test_mobile_hotspot_state_and_band(text,status,word):
    row=only(lp.check_hotspot(Calls(powershell=text),windows=True));assert row['status']==status and word in row['detail']


def test_the_new_checks_only_read_and_never_raise_or_pretend_off_windows():
    calls=Calls(getactivescheme=PLAN,STANDBYIDLE=idle(0),VIDEOIDLE=idle(0),powershell='state=On\nband=Auto',ActiveOverlay=overlay(BEST))
    for check in (lp.check_power_mode,lp.check_sleep,lp.check_hotspot):check(calls,windows=True)
    asked=' '.join(calls.seen).lower()
    assert calls.seen and not [w for w in ('/change','/set','reg add','reg delete','starttetheringasync','stoptetheringasync','configureaccesspoint','passphrase','ssid') if w in asked]
    def explode(cmd,timeout=120):raise ValueError('bad output')
    for check in (lp.check_power_mode,lp.check_sleep,lp.check_hotspot):
        for row in (only(check(explode,windows=True)),only(check(explode,windows=False))):
            assert row['status']=='WARN' and 'could not be read' in row['detail'] and row['fix']
    assert {lp.check_memory,lp.check_power_mode,lp.check_sleep,lp.check_hotspot}<=set(lp.CHECKS)
