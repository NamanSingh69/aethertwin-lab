"""What to do on the lab day when a part is not there. Nothing is ordered for it: only lab stock, friends and what is in the building.

    python tools/backup_plan.py                    every part and its replacement
    python tools/backup_plan.py camera pi          the plan for a day without these
    python tools/backup_plan.py --write            docs/BACKUP_PLAN.md, made from the lists below
"""
from __future__ import annotations
import argparse,sys
from pathlib import Path
from typing import NamedTuple

PAGE=Path(__file__).resolve().parents[1]/'docs'/'BACKUP_PLAN.md'
PATHS={'full':'The whole plan of LAB_DAY.md.',
       'LiDAR-only':'Map, room measurements, change report, live tracking of people and the 30-minute run, all from the LiDAR. Lost: calibration, colour, camera detections.',
       'recording only':'All recordings of steps 4, 6 and 9, with their quick checks; the maps and scores come afterwards. Lost: the live run and its latency trials.',
       'no sensor':'No new recording. The day still gives tape measurements, the cart and hole measurements, the room filmed for the photoreal layer, and a demo from the recordings we have.'}


class Way(NamedTuple):
    do:str              # what to do
    path:str='full'     # the best the day can still be
    needs:tuple=()      # other parts of this list it depends on
    tried:str='not tried'


class Part(NamedTuple):
    name:str
    ways:tuple


def W(*a,**k):return Way(*a,**k)


STAND_IN=(W('Another computer with a network port and Wi-Fi reads the L2 (section 1).','LiDAR-only',('other_computer','l2_cable'),'on this laptop with a stand-in sensor; never with the real L2'),
          W('A USB network adapter in the laptop, which then rides on the cart or stands beside it, parked (section 1).','LiDAR-only',('usb_ethernet','l2_cable'),'on this laptop with a stand-in sensor; never with the real L2'))
NO_CAMERA=W('Go on without it: `rig.py node restart --no-camera`, then the LiDAR-only commands. Without this switch a node that cannot open the camera opens nothing.','LiDAR-only',(),'simulated devices, a whole recording; the live service for 45 s on the parked November recording with the camera left out. Not on the rig, not a full run')
PARTS={
 'l2':Part('L2 LiDAR (missing or dead)',(W('The one part without a replacement. Take section 3.','no sensor',(),'the replayed demo: yes'),)),
 'l2_supply':Part('L2 12 V adapter',(W('A regulated 12.0 V supply of 2 A or more, best a lab bench supply set and measured with a multimeter **before** the L2 is connected; plug 3.5 x 1.35 mm. **The polarity is not written down anywhere here: if neither the old adapter\'s label nor a photo of it is at hand, do not connect.** The wrong way round can destroy the one part without a replacement. Never a battery directly, never an unregulated adapter.','full',('bench_supply',)),)),
 'bench_supply':Part('12 V bench supply (only a spare)',(W('Not needed while the L2 adapter works.'),)),
 'l2_cable':Part('L2 network cable',(W('Any network cable from a desktop PC, at most 5 m, plug firm and tied down. On 5 November this link was the suspect: bring two.'),)),
 'pi':Part('Raspberry Pi 5',STAND_IN),
 'sd_card':Part('Pi memory card (or it does not start)',STAND_IN),
 'pi_supply':Part('Pi 27 W supply',(W('The 3 A supply used so far, with the USB current override already set on the Pi. Look at `rig.py status`: "under-voltage" means another supply or a shorter, thicker USB-C cable. A USB-C laptop charger may give only 3 A at 5 V: same rule.','full',(),'the 3 A supply: yes, in November'),)),
 'other_computer':Part('Second computer (only a spare)',(W('Not needed while the Pi works.'),)),
 'usb_ethernet':Part('USB network adapter (only a spare)',(W('Not needed while the Pi works.'),)),
 'camera':Part('Gemini camera (missing or dead)',(NO_CAMERA,)),
 'camera_cable':Part('Camera USB cable',(W('Any USB-C **data** cable (a charging cable shows no camera in `rig.py status`): USB 3 is better, USB 2 is what we used.'),NO_CAMERA)),
 'joint':Part('Rigid joint in place of the ball head',(W('Lock the ball head hard, then fix it: two cable ties crossed over it and epoxy or hot glue, or a wooden block screwed to both sides. Mark it with a pen line across the joint; a broken line means calibrate again.'),NO_CAMERA)),
 'board':Part('Foam board 1000 x 800 mm',(W('The smaller board from one flat, uncreased cardboard panel, **800 x 640 mm** (a television or refrigerator box), or thin plywood: sizes in `docs/HARDWARE_SETUP.md` section 7b, printed and solved with `--preset carton`. A flat panel of 1000 x 800 mm takes the normal layout.','full',('cardboard',),'simulated only: errors 2-8 mm in the sessions with this size; no real cardboard'),
        W('The checkerboard on a flat monitor (step 5, fallback).','full',('monitor',),'on 5 November; the screen was not readable then'),NO_CAMERA)),
 'cardboard':Part('Stiff cardboard or plywood (only a spare)',(W('Not needed while there is a foam board.'),)),
 'monitor':Part('Monitor, hub, HDMI cable (only a spare)',(W('Not needed while there is a board.'),)),
 'printer':Part('3D printer or filament',(W('The mount used on 5 November, tightened and tied down. The new printed mount is an improvement, not a condition.','full',(),'in November'),)),
 'bars':Part('Aluminium bars against tipping',(W('Two straight strips of wood about 30 mm wide, screwed or clamped across under the deck, or 3-5 kg (a bag of books) low and central on the deck.'),
        W('Push from low down, or do not push at all: stop and scan (step 6, fallback).','full',(),'simulated rooms only'))),
 'cart':Part('Cart',(W('Any trolley, office chair base with a plate, or a table on wheels: measure the LiDAR height again, everything else stays the same.'),
        W('No wheels: carry the rig on a stool or small table from mark to mark and stop and scan (step 6, fallback).','full',(),'simulated rooms only'))),
 'tape':Part('Tape measure',(W('A phone\'s measuring app is too coarse. An A4 sheet is 297.0 x 210.0 mm: tape sheets end to end in a line and count them; or a floor tile, measured once with a ruler. Write down which was used.'),)),
 'phone':Part('Phone with 240 frames a second',(W('60 frames a second: each trial is then good to about 17 ms instead of 4 ms, so film 30 trials instead of 20 and state it.'),)),
 'drive':Part('External drive',(W('`tools/backup_recordings.py` spreads a checked copy over several USB sticks or a friend\'s laptop, most important first.','full',(),'tests with small files'),)),
 'helpers':Part('Two helpers',(W('One helper: the operator is also the scribe; leave out the radial walk and take 10 latency trials. Alone: record parked, build, and use stop and scan; no walking trials, because nobody can walk and type at the same time.'),)),
 'hotspot':Part('Laptop Wi-Fi hotspot',(W('A phone\'s hotspot with laptop and Pi joined to it: the Pi has to know that network beforehand, so set it up at home. Otherwise a network cable between laptop and Pi with the USB adapter (`docs/RASPBERRY_PI_WINDOWS.md`).','full',()),)),
 'laptop':Part('Laptop (dead or forgotten)',(W('Another Windows computer takes its place, prepared at home (section 6): it records; maps are built later on the laptop or on it, slowly. No live run.','recording only',('other_computer',)),)),
 'gpu':Part('Laptop\'s graphics card (driver trouble)',(W('Record as planned; recording needs no graphics card. Build and run live with `.venv` instead of `.venv-gpu`: slower, not wrong.'),)),
}


def chosen(part,missing):
    """The first way whose own needs are there."""
    return next((w for w in PARTS[part].ways if not set(w.needs)&set(missing)),None)


def plan(missing):
    """(path, {part: what to do}) for a day without these parts."""
    missing=list(dict.fromkeys(missing));steps={};order=list(PATHS);worst=0
    for m in missing:
        way=chosen(m,missing)
        if way is None:steps[m]='NONE left with these parts missing. Take section 3 (day without the sensor).';worst=order.index('no sensor');continue
        steps[m]=way.do;worst=max(worst,order.index(way.path))
    return order[worst],steps


HEAD='''# When a part is missing

Nothing will be ordered. This page says what replaces each part, what the day can still give, and what has been tried.
It is made from the lists in `tools/backup_plan.py` (`--write`); for a particular day ask it, for example:

```powershell
.venv\\Scripts\\python.exe tools/backup_plan.py camera pi
```

**Only these can end the recording: no LiDAR; no 12 V for it; nothing that can read it (no Pi, no second computer and no USB
network adapter); no laptop and no second computer.** Everything else has a way round. Ask for these spares first: a second network
cable, a 12 V bench supply, and any computer with a network port.

| Missing | Do this | The day is then | Tried? |
|---|---|---|---|
'''
TAIL='''
The best the day can still be:

'''
SECTIONS='''
## 1. Another computer instead of the Pi

LiDAR and its motion sensor only, no camera. The computer can be a friend's laptop or a lab PC with a network port, or this
laptop with a USB network adapter. It does not need the maker's library: `ingestion/l2_packets.py` reads the packets the
L2 sends by itself, and never sends it anything.

**How far this is proven.** Its conversion gives the same points as the maker's library on our November recording (51,302
points, 99.99 % within 0.1 mm), and the whole chain ran on this laptop with a stand-in sensor. It has **never read a real
L2**. If there are 10 minutes to spare on the day, try it once while the Pi still works.

1. At home, put on a USB stick: a copy of the repository and Python 3.12 for that computer with `numpy` and `pyyaml`
   (nothing else is needed there). The key file `config/capture_node.key` goes to that computer by hand, never by
   chat or mail, and its owner deletes it afterwards.
2. Its network port: fixed address `192.168.1.2`, mask `255.255.255.0`, no gateway. The L2's cable goes into it.
3. Its Wi-Fi joins the laptop's hotspot; `ipconfig` there shows its address, `192.168.137.` and a number.
4. On this laptop (`127.0.0.1` if this laptop itself reads the L2):

```powershell
.venv\\Scripts\\python.exe tools/rig.py use <ADDRESS>
```

5. It prints the command to type on that computer. If Windows asks whether Python may use the network,
   the computer's owner allows it. Points come about 20 s after the L2 gets power.
6. Then as always, LiDAR-only. First a trial of 60 s and its check, before any push:

```powershell
.venv\\Scripts\\python.exe tools/rig.py record stand_in_trial --duration 60 --motion stationary
.venv\\Scripts\\python.exe tools/recording_qa.py $env:USERPROFILE\\aethertwin_rec\\stand_in_trial --purpose stationary
```

**Go back with `rig.py use pi` after a trial.** Until then `status`, `push`, `check`, `evidence` and `shutdown` say "NOT done", and
a Pi that is still running is not shut down.

## 2. Camera missing, or it dies during the day

```powershell
.venv\\Scripts\\python.exe tools/rig.py node restart --no-camera
```

Then the LiDAR-only commands of [`LAB_DAY.md`](LAB_DAY.md) from step 6 on; the recorder no longer waits for or warns about
a camera. It stays that way at every later start, so the runbook's plain `node restart` is right as it stands. When the camera is back:

```powershell
.venv\\Scripts\\python.exe tools/rig.py node restart --camera
```

## 3. A day without the sensor

Two hours, and none of it wasted:

1. Tape the room (length, width, height, each twice) and 10 spans between fixed marks. The ceiling height checks the
   November survey, 3.11 m +/- 0.06 m, which no tape has confirmed.
2. Try the hole gauge and measure the cart, so that the mount can be printed for the next visit.
3. Film the room slowly with a phone for the photoreal layer ([`LAB_APPEARANCE.md`](LAB_APPEARANCE.md)).
4. Demo from the recordings, said to be recorded ([`DEMO.md`](DEMO.md)).

## 4. If the LiDAR goes silent again

On 5 November it sent no points for 9.6 s while its motion sensor went on. That rules out a loss of power (the motion
sensor would have stopped too) and standby (which stops it as well, says the manual). What is left: the sensor paused by itself, or the
packets were lost. Look, in this order: is anything touching the turning head; was it just switched on (the manual: in rooms
between -10 and 30 degrees it first warms itself and sends no points until it is warm enough); are both plugs firm. To find out, let the Pi use the
reader of section 1, which counts lost lines and logs the sensor's own temperature, dirt and motor values:

```powershell
.venv\\Scripts\\python.exe tools/rig.py node restart --own-reader
.venv\\Scripts\\python.exe tools/rig.py node log
```

`missing` going up over a silence means the network lost packets; `restarts` above 0 means the sensor
started afresh; neither means it paused. A plain `node restart`
goes back to the maker's library. Worth 5 parked minutes on the day: it is also the first real test of that reader.

## 5. No drive for the backup

Most important first; inside a folder the newest recording goes first. Places are filled in the order given, and it says what has
only one copy. Use drives other than the laptop's own. When it is done, unplug the sticks, plug them in and run it once more: that
second run reads every copy from the stick itself.

```powershell
.venv\\Scripts\\python.exe tools/backup_recordings.py reports/lab_jan27 $env:USERPROFILE\\aethertwin_twin_jan27 $env:USERPROFILE\\aethertwin_rec --to E:\\aethertwin F:\\aethertwin
```

## 6. A spare for the laptop

Two hours at home, on a friend's Windows computer, and only worth it if one is at hand: copy the repository, make its
Python environment from `requirements-windows.lock` (command in `CLAUDE.md`), copy `config/capture_node.key` and the SSH key by hand,
and run `rig.py find` once with the Pi on. Its hotspot needs the name and password the Pi already knows.
Afterwards the owner deletes both keys from it.
Not tried.
'''


def page():
    rows=[]
    for part in PARTS.values():
        for i,w in enumerate(part.ways):rows.append(f"| {part.name if i==0 else '... if not'} | {w.do} | {w.path} | {w.tried} |")
    return HEAD+'\n'.join(rows)+'\n'+TAIL+'\n'.join(f'- **{k}:** {v}' for k,v in PATHS.items())+'\n'+SECTIONS


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__.split('\n')[0],formatter_class=argparse.RawDescriptionHelpFormatter,epilog='parts: '+', '.join(PARTS))
    p.add_argument('missing',nargs='*',metavar='PART');p.add_argument('--write',action='store_true');a=p.parse_args(argv)
    if a.write:PAGE.write_text(page(),encoding='utf-8',newline='\n');print(f'Written: {PAGE}');return 0
    if unknown:=[m for m in a.missing if m not in PARTS]:p.error(f"not in the list: {', '.join(unknown)}. Parts: {', '.join(PARTS)}")
    if not a.missing:
        for key,part in PARTS.items():print(f'{key:15} {part.name}: '+' OR '.join(w.do for w in part.ways))
        return 0
    path,steps=plan(a.missing);print(f'The day is then: {path}. {PATHS[path]}\n')
    for m,do in steps.items():print(f'- {PARTS[m].name}: {do}')
    print('\nSections and commands: docs/BACKUP_PLAN.md');return 0


if __name__=='__main__':sys.exit(main())
