"""Spoken push cues (tools/speak.py). The voice is replaced by a stand-in child process or object: nothing is heard."""
import subprocess,sys,threading,time
import pytest

from tools import speak
from tools.record_raw import Coach

# Stands in for the PowerShell voice: same "ready" / "ok" lines, and it writes down what it was asked to say.
CHILD="""import sys,time
print('ready',flush=True)
for line in sys.stdin:
    open(sys.argv[1],'a').write(line)
    time.sleep(float(sys.argv[2]))
    print('ok',flush=True)
"""


def voice(tmp_path,seconds=0.):
    heard=tmp_path/'heard.txt';heard.write_text('')
    return speak.Speaker(command=[sys.executable,'-c',CHILD,str(heard),str(seconds)]),lambda:heard.read_text().splitlines()


def wait_for(condition,seconds=10.):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if condition():return True
        time.sleep(.01)
    return False


def test_every_line_the_coach_can_say_has_a_short_phrase():
    ok={'cloud':.05,'imu':.01,'camera':.05};silent={'cloud':3.,'imu':3.,'camera':3.}
    coach=Coach('mobile',60.);phase=[coach.lines(t,ok)[0] for t in (0.,11.,55.)]
    assert [speak.phrase_for(line) for line in phase]==['hold still','go','stop, hold still']
    assert {speak.phrase_for(line) for line in coach.lines(56.,silent)}=={'stop, hold still'}
    assert {speak.phrase_for(line) for line in coach.lines(58.,ok)}=={'hold still, then go'}
    link=coach.lines(59.,silent,link='reconnecting');assert [speak.phrase_for(line) for line in link]==['link lost, stop']
    assert speak.phrase_for(coach.lines(59.5,ok)[0])=='hold still, then go'
    coach.turn=90.;assert [speak.phrase_for(line) for line in coach.lines(59.8,ok)]==['turn slower']
    assert speak.phrase_for('anything else') is None
    assert all(len(phrase.split())<=4 and phrase in speak.PHRASES for phrase in ('turn slower','stop, hold still','go','link lost, stop','finished'))


def test_phrases_that_wait_are_replaced_not_queued(tmp_path):
    speaker,heard=voice(tmp_path,.5)
    try:
        speaker.say('hold still');assert wait_for(lambda:heard()==['hold still'])
        for phrase in ('go','turn slower','go'):speaker.say(phrase)
        assert speaker.wait_idle(10.) and heard()==['hold still','go']
    finally:speaker.close()


def test_a_stop_replaces_what_waits_and_nothing_milder_replaces_it(tmp_path):
    speaker,heard=voice(tmp_path,.5)
    try:
        speaker.say('go');assert wait_for(lambda:heard()==['go'])
        for phrase in ('turn slower','stop, hold still','turn slower','go',None):speaker.say(phrase)
        assert speaker.wait_idle(10.) and heard()==['go','stop, hold still']
    finally:speaker.close()


def test_close_says_the_last_phrase_and_leaves_no_child(tmp_path):
    speaker,heard=voice(tmp_path,.2);speaker.say('finished');speaker.close()
    assert heard()==['finished'] and speaker.process.poll() is not None and not speaker.thread.is_alive()
    speaker.say('go');speaker.close();assert heard()==['finished']


def test_a_stuck_voice_never_blocks_the_caller_and_is_killed(tmp_path):
    speaker,heard=voice(tmp_path,600.)
    speaker.say('go');assert wait_for(lambda:heard()==['go'])
    started=time.monotonic()
    for _ in range(1000):speaker.say('turn slower')
    assert time.monotonic()-started<.5
    speaker.close(timeout=1.);assert speaker.process.poll() is not None and not speaker.thread.is_alive()


@pytest.mark.parametrize('command',[['no-such-voice-program'],[sys.executable,'-c','raise SystemExit(1)'],[sys.executable,'-c',"print('ready')"]])
def test_speech_that_is_unavailable_dies_quietly(command,capsys):
    speaker=speak.Speaker(command=command)
    for phrase in ('go','stop, hold still','finished'):speaker.say(phrase);time.sleep(.1)
    speaker.close(timeout=5.)
    assert not speaker.thread.is_alive() and (speaker.process is None or speaker.process.poll() is not None) and capsys.readouterr()==('','')


def test_speech_is_for_a_pushed_cart_on_windows_unless_quiet():
    assert speak.wanted('mobile',False,windows=True)
    assert not speak.wanted('mobile',True,windows=True) and not speak.wanted('stationary',False,windows=True) and not speak.wanted('mobile',False,windows=False)


def test_the_test_command_says_every_phrase(tmp_path,monkeypatch,capsys):
    heard=tmp_path/'heard.txt'
    monkeypatch.setattr(speak,'voice_command',lambda volume=100:[sys.executable,'-c',CHILD,str(heard),'0'])
    assert speak.main(['--test'])==0 and heard.read_text().splitlines()==list(speak.PHRASES)
    monkeypatch.setattr(speak,'voice_command',lambda volume=100:['no-such-voice-program'])
    assert speak.main(['--test'])==1 and 'No speech' in capsys.readouterr().out


class Stub:
    """Takes the place of Speaker inside record_raw."""
    made=[]
    def __init__(self):self.said=[];self.closed=False;Stub.made.append(self)
    def say(self,phrase):self.said.append((phrase,threading.current_thread().name))
    def close(self):self.closed=True


@pytest.mark.parametrize('quiet',[False,True])
def test_recording_speaks_from_the_coach_thread_and_quiet_turns_it_off(tmp_path,capsys,monkeypatch,quiet):
    import yaml
    from core.configuration import load_config
    from ingestion import raw_transport as rt
    from tests.test_capture_gap import Outage
    from tests.test_raw_transport import KEY,W,H,node
    from tools.record_raw import main
    Stub.made=[];monkeypatch.setattr(speak,'Speaker',Stub);real=speak.wanted
    monkeypatch.setattr(speak,'wanted',lambda motion,quiet:real(motion,quiet,windows=True))
    key=tmp_path/'node.key';key.write_text(KEY.hex());key.chmod(0o600);server,_=node();outage=Outage(server,'cloud',2.5)
    config=load_config('config/system_config.yaml')
    config['live'].update(capture_host='127.0.0.1',capture_port=server.address[1],capture_key_file=str(key),camera_width=W,camera_height=H,
                          capture_sync_timeout_seconds=.3,capture_sync_retries=1)
    path=tmp_path/'lab.yaml';path.write_text(yaml.safe_dump(config))
    timer=threading.Timer(1.5,lambda:outage.start(rt.host_monotonic()+.1));timer.start()
    try:code=main(['--config',str(path),'--output',str(tmp_path/'rec'),'--duration','6','--motion','mobile','--bringup','--allow-synthetic',
                   *(['--quiet'] if quiet else [])])
    finally:timer.cancel();server.close()
    text=capsys.readouterr().out;assert code==0 and '>>> ' in text and 'NO LiDAR points' in text
    if quiet:assert not Stub.made;return
    (stub,)=Stub.made;phrases=[phrase for phrase,_ in stub.said]
    assert 'stop, hold still' in phrases and phrases[-1]=='finished' and stub.closed
    assert {thread for _,thread in stub.said[:-1]}=={'push-coach'}
