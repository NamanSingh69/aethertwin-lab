"""Short spoken cues for the person pushing the cart, in the Windows built-in voice (System.Speech, offline).

    python tools/speak.py --test      # says every phrase once, to try it at home

tools/record_raw.py uses it for --motion mobile on Windows (--quiet turns it off). One hidden PowerShell process stays
open and is fed one phrase at a time. Only one phrase can wait: a newer one takes its place, and nothing milder takes
the place of a waiting stop. If speech is not available the cues are dropped silently; the screen text is unaffected.
"""
from __future__ import annotations
import argparse,atexit,os,subprocess,sys,threading
from pathlib import Path

HOLD,GO,STOP,SLOWER='hold still','go','stop, hold still','turn slower'
LINK,BACK,DONE,FAILED='link lost, stop','hold still, then go','finished','recording failed, stop'
PHRASES=(HOLD,GO,STOP,SLOWER,LINK,BACK,DONE,FAILED)
URGENT=frozenset((STOP,LINK,BACK,DONE,FAILED))
# How each line of record_raw.Coach starts (after its bell character).
STARTS=(('HOLD STILL',HOLD),('GO:',GO),('STOP and HOLD',STOP),('LINK to',LINK),('NO ',STOP),('TURN SLOWER',SLOWER))
SCRIPT="""$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SetOutputToDefaultAudioDevice()
$voice.Rate=1
$voice.Volume=VOLUME
[Console]::Out.WriteLine('ready')
while($null -ne ($line=[Console]::In.ReadLine())){$voice.Speak($line);[Console]::Out.WriteLine('ok')}"""


def phrase_for(line):
    """The phrase for one coach line, or None."""
    text=line.lstrip('\a')
    for start,phrase in STARTS:
        if text.startswith(start):return phrase
    return BACK if 'back: hold still' in text else None


def wanted(motion,quiet,windows=None):
    return (os.name=='nt' if windows is None else windows) and motion=='mobile' and not quiet


def voice_command(volume=100):
    shell=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    return [str(shell),'-NoProfile','-NonInteractive','-Command',SCRIPT.replace('VOLUME',str(int(volume)))]


class Speaker:
    """say() only leaves a phrase in a slot and returns; a thread of its own starts the voice process and talks to it."""
    def __init__(self,command=None,volume=100):
        self.command=command or voice_command(volume);self.cv=threading.Condition()
        self.waiting=None;self.busy=False;self.closing=False;self.dead=False;self.process=None;self.spoken=0
        self.thread=threading.Thread(target=self._run,name='speech',daemon=True);self.thread.start();atexit.register(self.close)
    def say(self,phrase):
        with self.cv:
            if phrase is None or self.closing or self.dead or (self.waiting in URGENT and phrase not in URGENT):return
            self.waiting=phrase;self.cv.notify_all()
    def wait_idle(self,timeout):
        """True once nothing is waiting or being said; False on timeout or without speech."""
        with self.cv:return self.cv.wait_for(lambda:self.dead or (self.waiting is None and not self.busy),timeout) and not self.dead
    def _run(self):
        try:
            # The child ends by itself when its input closes, also if this process is killed.
            self.process=subprocess.Popen(self.command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if self.process.stdout.readline().strip()!=b'ready':return
            while True:
                with self.cv:
                    self.cv.wait_for(lambda:self.waiting is not None or self.closing)
                    phrase,self.waiting=self.waiting,None;self.busy=phrase is not None
                if phrase is None:return
                self.process.stdin.write(phrase.encode('ascii')+b'\n');self.process.stdin.flush()
                if self.process.stdout.readline().strip()!=b'ok':return
                with self.cv:self.spoken+=1;self.busy=False;self.cv.notify_all()
        except (OSError,ValueError):pass
        finally:
            with self.cv:self.dead=True;self.busy=False;self.waiting=None;self.cv.notify_all()
            self._end_child()
    def _end_child(self):
        process=self.process
        if process is None:return
        try:process.stdin.close()
        except OSError:pass
        try:process.wait(5)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        process.stdout.close()
    def close(self,timeout=12.):
        """Say what is still waiting, then end the voice process; a voice that hangs is killed."""
        with self.cv:self.closing=True;self.cv.notify_all()
        self.thread.join(timeout)
        if self.thread.is_alive() and self.process is not None:self.process.kill();self.thread.join(5)
        atexit.unregister(self.close)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0]);p.add_argument('--test',action='store_true',help='Say every phrase once')
    if not p.parse_args(argv).test:p.print_help();return 2
    speaker=Speaker()
    for phrase in PHRASES:
        print(phrase,flush=True);speaker.say(phrase)
        if not speaker.wait_idle(20.):break
    complete=speaker.spoken==len(PHRASES);speaker.close()
    if not complete:print('No speech: the Windows voice or an audio output is not available.')
    return 0 if complete else 1


if __name__=='__main__':sys.exit(main())
