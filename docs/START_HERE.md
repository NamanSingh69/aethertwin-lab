# Start here

The whole project on one page: what works, what is left, and what to do on the lab day. Last updated 25 December 2026.

AetherTwin puts a LiDAR and a depth camera on a hand-pushed cart, builds a 3D map of a room from them, and shows people moving in that
map live in a browser.

## Where it stands

| | |
|---|---|
| **Shown on the real rig** (November) | Sensor data over Wi-Fi, a parked recording, a map from it, a 15-minute live run with the LiDAR only (typically 140 ms per frame) |
| **Works in simulation or on replayed recordings only** | Mapping while the cart moves, camera calibration, people tracking scores, finding what changed in a room, measuring a room, some backups for a missing part (the others are untried: column "Tried" in [`BACKUP_PLAN.md`](BACKUP_PLAN.md)) |
| **Not done yet** | A good moving scan, a calibrated camera, sizes checked with a tape, a 30-minute run |

The lab day is there to move things from the second and third row into the first.

## On the lab day

Start this on the laptop and follow it. It types the commands, asks for each tape value once, and carries on where it was stopped:

```powershell
.venv\Scripts\python.exe tools/lab_guide.py
```

It first asks which day it is:

| | Short day, about 1 h 45 min | Full day, about 3 h 15 min |
|---|---|---|
| **Do** | connect, measure, mark the floor, record parked, push the scan, **tape 6-10 distances**, record people walking, back up | the same, and calibrate the camera, build the map there, run live for 30 minutes |
| **You go home with** | every recording for a map with sizes and tracking scores | that, and colour, the live demo and its speed |
| **Take it when** | you start late, helpers are missing or the rig gives trouble | everything works by minute 65 |

You can change your mind on the way: stop the guide with `q`, then start it with `--day short` or `--day full`.
It goes back for what the live run needs and does not repeat what is done.

**Three rules**

1. **Record first, compute later.** A good recording can be worked on at home; a missed one means another trip.
2. **Do not leave the room before the quick check says `KEEP`** and the backup says every file has a second copy.
3. **Something is missing or breaks:** [`BACKUP_PLAN.md`](BACKUP_PLAN.md).

## After it

1. Short day: build the map at home; the guide offers it when you start it again. Then fill in one form and let one command make all scores: "After the
   session" in [`LAB_DAY.md`](LAB_DAY.md).
2. Replace "simulated" by measured numbers in the README, the website and the poster.
3. Export a new replay from the January scan. Anything public waits for the owner's yes.

## Which page for what

| Page | For |
|---|---|
| [`LAB_DAY.md`](LAB_DAY.md) | every step of the day: who, how long, what is good, what to do if not |
| [`BACKUP_PLAN.md`](BACKUP_PLAN.md) | a part is missing or dies |
| [`LAB_HELP.md`](LAB_HELP.md) | what a message of the map build or the live start means |
| [`PRE_LAB_PLAN.md`](PRE_LAB_PLAN.md) | risks, open errands, the fallbacks at a glance |
| [`HARDWARE_SETUP.md`](HARDWARE_SETUP.md), [`PARTS_LIST.md`](PARTS_LIST.md) | wiring, the calibration board, parts |
| [`SCORING.md`](SCORING.md) | one score by itself |
| [`DEMO.md`](DEMO.md) | showing it to someone |
| [`../NEXT_AGENT.md`](../NEXT_AGENT.md), [`../CLAUDE.md`](../CLAUDE.md) | working on the software |
