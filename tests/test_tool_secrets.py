"""rehearse_live leaves no session key and no user paths behind; rig quotes what it sends to the Pi's shell."""
import json,os,shlex,stat,sys
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'tools'))
import rehearse_live as rl
from tools import rig


def test_the_session_key_is_owner_only_and_removed_and_run_json_holds_no_user_paths(tmp_path,monkeypatch):
    seen={};opened=os.open
    def spy(path,flags,mode=0o777,**kwargs):
        if str(path).endswith('loopback.key'):seen['mode']=mode;seen['flags']=flags
        return opened(path,flags,mode,**kwargs)
    monkeypatch.setattr(rl.os,'open',spy)
    monkeypatch.setattr(rl,'acquire_lock',lambda run_dir:None);monkeypatch.setattr(rl,'release_lock',lambda:None)
    class NoStart:
        def __init__(self,cmd,**kwargs):
            key=Path(cmd[cmd.index('--key-file')+1]);seen['key']=key;seen['existed']=key.is_file()
            if os.name=='posix':seen['bits']=stat.S_IMODE(key.stat().st_mode)
            raise OSError('not started in this test')
    class Git:stdout='abc1234\n'
    monkeypatch.setattr(rl.subprocess,'run',lambda *a,**k:Git());monkeypatch.setattr(rl.subprocess,'Popen',NoStart)
    private=tmp_path/'Users'/'someone'
    with pytest.raises(OSError,match='not started'):
        rl.main(['--recording',str(private/'rec_60s'),'--twin',str(private/'lab_twin'),'--calibration',str(private/'cal.json'),
                 '--out-root',str(tmp_path/'out')])
    assert seen['existed'] and seen['mode']==0o600 and seen['flags']&os.O_EXCL and seen.get('bits',0o600)==0o600
    assert not seen['key'].exists()
    (run_json,)=(tmp_path/'out').glob('*/run.json');meta=json.loads(run_json.read_text(encoding='utf-8'))
    assert (meta['recording'],meta['twin'],meta['calibration'])==('rec_60s','lab_twin','cal.json')
    assert 'someone' not in run_json.read_text(encoding='utf-8')


HOSTILE='config/x y;touch pwned.yaml'


def test_rig_quotes_the_config_in_every_remote_command(tmp_path):
    remotes=[]
    def runner(cmd,**kwargs):
        remotes.append(cmd[-1]);return rig.Result(1)
    r=rig.Rig('u@h',runner=runner,out=lambda line:None,root=tmp_path,state=tmp_path/'rig.json',config=HOSTILE)
    assert shlex.split(r.start_command())[2:4]==['--config',HOSTILE]
    r.device_check(5,None)
    (check,)=[c for c in remotes if "pi_device_check" in c];words=shlex.split(check);assert words[words.index('--config')+1]==HOSTILE


def test_rig_quotes_the_calibration_path_and_lidar_address(tmp_path,monkeypatch):
    remotes=[]
    def runner(cmd,**kwargs):
        remotes.append(cmd[-1]);return rig.Result(1)
    rel='config/my cal;x.json';(tmp_path/'config').mkdir();(tmp_path/rel).write_text('{"measured": true}')
    monkeypatch.setattr(rig,'calibration_path',lambda root,config:rel);monkeypatch.setattr(rig,'lidar_ip',lambda root,config:'1.2.3.4;reboot')
    r=rig.Rig('u@h',runner=runner,out=lambda line:None,root=tmp_path,state=tmp_path/'rig.json')
    assert 'missing on the Pi' in r.calibration_problem()
    assert remotes[-1]=="test -f ~/aethertwin/src/'config/my cal;x.json'"
    assert "ping -c 1 -W 1 '1.2.3.4;reboot' " in r.status_script()


def test_host_key_handling_is_explicit_and_documented(tmp_path):
    options=rig.Rig('u@h',state=tmp_path/'rig.json').ssh_options()
    assert rig.HOST_KEY_POLICY=='accept-new' and f'StrictHostKeyChecking={rig.HOST_KEY_POLICY}' in options
    assert 'accept-new' in rig.__doc__ and 'known_hosts' in rig.__doc__


def test_the_rehearsal_lock_is_released_even_if_the_key_cannot_be_removed(tmp_path,monkeypatch):
    released=[];unlink=Path.unlink
    def locked(path,*a,**k):
        if path.name=='loopback.key':raise PermissionError('held open by a scanner')
        return unlink(path,*a,**k)
    monkeypatch.setattr(Path,'unlink',locked)
    monkeypatch.setattr(rl,'acquire_lock',lambda run_dir:None);monkeypatch.setattr(rl,'release_lock',lambda:released.append(1))
    def no_start(*a,**k):raise OSError('not started in this test')
    class Git:stdout='abc1234\n'
    monkeypatch.setattr(rl.subprocess,'run',lambda *a,**k:Git());monkeypatch.setattr(rl.subprocess,'Popen',no_start)
    with pytest.raises(OSError):
        rl.main(['--recording',str(tmp_path/'rec'),'--twin',str(tmp_path/'twin'),'--out-root',str(tmp_path/'out')])
    assert released==[1]
