# Lab day runbook (session around 5 January 2027)

This is the one runbook for the next session at the rig. Past sessions and their measured figures are in
[`history/lab_2026-11.md`](history/lab_2026-11.md) and [`../reports/lab/README.md`](../reports/lab/README.md).
`hardware_verified` stays `false`: nothing here has been shown to work end to end on the rig.

## Front page

**Goal.** By the end: a twin of the room from a moving scan, a measured camera-LiDAR calibration (or a run labelled
LiDAR-only), a 30-minute parked live run with latency trials, checks against a tape measure and floor marks, and all
raw data backed up. Each result is labelled Wi-Fi, and LiDAR-only if it was.

**Who does what** (three people; a fourth helps in steps 9 and 10):

- **Operator (O):** the laptop. Types every command (or has the Claude Code agent run them), reads each gate aloud.
- **Rig hand (R):** cables, mount, cart, calibration board. The only one who touches the rig.
- **Scribe (S):** tape measure, floor tape, photos, the written sheet of numbers, stopwatch against this table.

**Bring** (part list and prices: [`PARTS_LIST.md`](PARTS_LIST.md); **a part is missing or dies: [`BACKUP_PLAN.md`](BACKUP_PLAN.md)**, or ask
`tools/backup_plan.py camera pi`):

- Laptop and charger (SSH key `~/.ssh/aethertwin_ed25519` on it); cart with Pi 5, Pi supply (official 27 W if bought),
  L2 and its adapter, L2 Ethernet cable, Gemini 336L and its USB cable, floor power strip.
- Calibration board, built (foam board 1000 x 800 mm, printed markers, four holes), and a box 10-20 cm high.
  Fallback: desktop monitor, USB-C hub, HDMI cable.
- Tape measure, ruler, masking tape, paper, cable ties, screws, thread-locker, 2-3 cartons, the printed mount parts
  if they exist, a rigid replacement for the camera's ball head.
- A phone with 240 fps slow motion and a stand; a second phone; an external drive for backup.

**Order and times.** The minutes are a plan, not a measurement: book extra time.

| Step | What | Who | Min | Clock |
|---|---|---|---|---|
| 1 | Arrive: laptop, Pi power, L2 cable | O, R | 15 | 0-15 |
| 2 | Hole gauge, measure, mount | R, S, O | 25 | 15-40 |
| 3 | Floor tape and start mark | S | 10 | 40-50 |
| 4 | Parked self-mask and IMU bias | O, R | 15 | 50-65 |
| 5 | Camera-LiDAR calibration (gate at minute 95) | all | 30 | 65-95 |
| 6 | Moving commissioning scan and its check | all | 15 | 95-110 |
| 7 | Build the twin; tape the spans meanwhile | O, S | 25 | 110-135 |
| 8 | Parked start | O, R | 8 | 135-143 |
| 9 | Walking-person and empty-room recordings | all | 12 | 143-155 |
| 10 | 30-minute run, first part: latency trials | all | 10 | 155-165 |
| 11 | 30-minute run, rest | O | 20 | 165-185 |
| 12 | Back up the recordings | O | 10 | 185-195 |

**Total: 195 minutes** (3 h 15 min).

**If time runs short, cut in this order:**

1. The radial walk in step 9 (record only 270 s).
2. Tape spans in step 7: 6 instead of 10.
3. Latency trials in step 10: 10 instead of 20.
4. The parked recording in step 4: 120 s instead of 300 s.
5. The commissioning scan in step 6: 300 s instead of 600 s (300 s is the least the recording check accepts).
6. The monitor fallback in step 5: go straight to LiDAR-only.
7. The run in steps 10-11: 15 minutes (`--duration 900`). Call it a 15-minute run; it is not the measured
   30-minute run that `hardware_verified` needs.

**Never cut:** the tape measurements and start mark, the L2 cable check, the push ending on the start mark, the
parked-start check, the backup.

## Before the day (at home, not timed)

Open work and errands before the day, with fallbacks: [`PRE_LAB_PLAN.md`](PRE_LAB_PLAN.md).

- Bring the laptop's main checkout (the folder that has `.venv`, `.venv-gpu`, `config/capture_node.key` and
  `.local/rig.json`) to the commit you will use. Every command in this file runs from that folder.
- Print the board sheets and build the board: [`HARDWARE_SETUP.md`](HARDWARE_SETUP.md) section 7b. No foam board: a smaller one from flat
  cardboard, 800 x 640 mm; its sheets come from the command below with `--preset carton` added.

```powershell
New-Item -ItemType Directory -Force reports\lab_jan27
.venv\Scripts\python.exe tools/calibration_board.py --output reports/lab_jan27/calibration_board_A4.pdf
.venv\Scripts\python.exe tools/paper_kit.py --output reports/lab_jan27/lab_day_paper.pdf
.venv\Scripts\python.exe tools/speak.py --test
```

- `lab_day_paper.pdf` is the paper for the day (a part for each person, the measurement form, the floor tape plan): print it.
  `speak.py --test` says every push command once: check that the laptop is loud enough for the far end of the room.
- The printed mount (`hardware_mount/v2/`) is possible only if `1_hole_gauge_x1` was printed and the cart measured
  beforehand ([`PRINT_NOTES.txt`](../hardware_mount/v2/PRINT_NOTES.txt): do not print the rest until then).

## How to read the commands

- `powershell` blocks: PowerShell, in the main checkout. `sh` blocks: a **Git Bash** window in the same folder.
- Replace each `<NAME>` with your own value. A command pasted with `<NAME>` still in it fails.

| Placeholder | Meaning | From |
|---|---|---|
| `<PI_IP>` | the Pi's address on the hotspot | step 1, `rig.py find` |
| `<LIDAR_H>` | height of the L2 window centre above the floor, m | step 2 |
| `<CART_L>` `<CART_W>` `<CART_H>` | cart outer length, width, height, m | step 2 |
| `<OFF_X>` `<OFF_Y>` | L2 centre from the footprint centre, m (forward, left; behind or right is negative) | step 2 |
| `<CAM_GUESS>` | camera lens from the L2 centre as `forward,left,up`, m, no spaces | step 2 |
| `<SQUARE>` `<FACE_W>` `<FACE_H>` | monitor fallback: square and screen face size, m | step 5 |
| `<WALK_LINE>` `<CROSS_LINE>` | taped line ends `x1,y1,x2,y2` in twin metres | after the session |
| `<DRIVE>` | the external drive, for example `E:` | step 12 |

- Recordings go to `$env:USERPROFILE\aethertwin_rec\<name>`, about 0.6 GB a minute, never into git. The recorder
  refuses a folder that is not empty: to repeat a take, add `_2` to the name and use that name from then on.
- **The guide types them for you.** `tools/lab_guide.py` reads this file, asks each placeholder once, runs the commands in order, shows
  the gate, the fallback and the clock, and carries on where it was stopped. Everything can still be typed by hand.

```powershell
.venv\Scripts\python.exe tools/lab_guide.py
```

- **Two paths.** Commands marked *calibrated* apply when step 5 wrote an accepted file; *LiDAR-only* otherwise.
  Stay on one path from step 6 to the end.

## The steps

### Step 1. Arrive: laptop, Pi power, L2 cable

**Purpose:** find a fault in the laptop, the Pi's power or the L2's cable before it costs a recording.

**Who:** O at the laptop; R powers the rig and handles cables.

**Minutes:** 15

Turn on the laptop's Mobile Hotspot (5 GHz if offered), plug the laptop into mains, power the Pi from its own wall
supply (never a PC USB port) and the L2 from its own adapter. Fix both L2 plugs to the frame so the cart cannot tug
them: on 5 November the L2 sent nothing for about 9.6 s while IMU and camera went on, cause unknown
(`reports/lab/README.md`).

```powershell
New-Item -ItemType Directory -Force reports\lab_jan27
.venv\Scripts\python.exe tools/lab_preflight.py --json reports/lab_jan27/preflight.json
.venv\Scripts\python.exe tools/rig.py find
.venv\Scripts\python.exe tools/rig.py push
.venv\Scripts\python.exe tools/rig.py node restart
.venv\Scripts\python.exe tools/rig.py status
.venv\Scripts\python.exe tools/rig.py check --stop-node --seconds 20
# R now pulls gently on both L2 plugs and shakes the cables while this records:
.venv\Scripts\python.exe tools/rig.py record cable_check_jan27 --duration 60
```

If `push` says `native/` changed, run these three:

```powershell
.venv\Scripts\python.exe tools/rig.py node stop
.venv\Scripts\python.exe tools/rig.py push --rebuild
.venv\Scripts\python.exe tools/rig.py node start
```

**Good:** preflight has no `FAIL` (exit 0, or 1 with warnings read; it also looks at free memory, power mode, sleep and the hotspot). `status` shows power `ok (0x0)`, `eth0 carrier
up` with a ping `ok`, one Orbbec device, and the Pi at the local commit. The recording prints `error: None` and no
`gap:` line.

**Go / no-go:** go only with power `ok (0x0)` and no gap. Any under-voltage (`0x50000` means it happened since boot)
or gap: fix, reboot the Pi if it was power, repeat.

**Fallback:** Pi not found: read its lease on the hotspot page and add `--pi labpi@<PI_IP>` after `rig.py`. Pi dead or missing: another computer
reads the L2 ([`BACKUP_PLAN.md`](BACKUP_PLAN.md) section 1). Camera missing: `rig.py node restart --no-camera`, then LiDAR-only.
Power fault: the official 5 A supply. Gap again: change the L2 Ethernet cable or plug. Camera missing: reseat its
cable, then `rig.py node restart --camera`.

### Step 2. Hole gauge, measure, mount

**Purpose:** a rigid sensor mount and the tape numbers that every later step uses.

**Who:** R mounts; S measures, writes and photographs; O runs the device check at the end.

**Minutes:** 25

**Decide at the start, in one minute.** Use the printed v2 mount only if its parts and metal are here, printed, and
were sized from a measured cart. Otherwise do not wait for a printer: use the current mount, replace the camera's
ball head with a rigid joint (or lock it and draw a witness line across the joint), and go on. **After any knock to
the camera or L2, or a moved witness line, repeat step 5.**

If only the gauge is here, use it now for a later print: LiDAR hole circle and rotation (design: 51 mm, 22.5 or
67.5 degrees) and camera rear holes (95 mm apart). Measure the rest of the list in `hardware_mount/v2/PRINT_NOTES.txt`
with S: deck holes, deck 216 x 102 x 3 mm, deck top 55 mm above the floor, wheels (30 mm behind middle, 65 mm
diameter, 24 mm wide, 128 mm apart), caster 80 mm ahead, space under the deck, cart mass 300 g and battery 450 g
(145 x 50 x 40 mm). Those are the design's guesses from photos; write what you find. The slots absorb only +-3 mm of
skid height; other differences mean the parts need redesigning (the repository holds only the exported print files).

Then:

1. Keep the L2 upright, dome up. With the printed mount use `4_lidar_seat_level`; the software has not been tried
   with the 15-degree seat. The L2 sees nothing below its own height.
2. Put an arrow for forward (+X) on the plate. Fix the Pi so no cable pulls on a sensor.
3. Without anti-tip bars the cart tips at an estimated 2-2.4 N push ([`PARTS_LIST.md`](PARTS_LIST.md)): push low and
   gently. The arithmetic behind it is simulated, not measured on the cart.
4. S tapes and writes: `<LIDAR_H>`, `<CART_L>` `<CART_W>` `<CART_H>`, `<OFF_X>` `<OFF_Y>`, `<CAM_GUESS>`. Three photos
   with a ruler in frame. Measure again: last session's numbers belong to the old mount
   (`reports/lab/rig_measurements.md`).

```powershell
.venv\Scripts\python.exe tools/rig.py check --stop-node --seconds 20
```

**Good:** nothing on the plate moves by hand; every placeholder of step 2 has a number; the check reports L2 sweeps
(about 12 a second) and camera frames with no error.

**Go / no-go:** go when the joint between camera and L2 cannot move and `<LIDAR_H>` is written down.

**Fallback:** the joint cannot be made rigid: skip step 5 and take the LiDAR-only path.

### Step 3. Floor tape and start mark

**Purpose:** ground truth for the return-to-start error, the walks and the latency trials.

**Who:** S, with R placing the cart.

**Minutes:** 10

- **Start mark** where the live run will watch from: an L of tape around one wheel and a line along the cart's side,
  so the cart returns to the same place and heading. Add an arrow on the floor for the way the cart faces. Choose a spot that does not look like another (not one of a row
  of identical desks).
- **Walk line** 6-8 m long, 1-4 m from the L2, a waypoint every 1 m.
- **Crossing line** crossing it near the middle. **Radial line** straight out from the L2, a mark every 0.5 m.
- **Trigger line**, short, 1.5-2 m in front of the cart.
- 2-3 cartons or cabinets 1-3 m ahead, at and above L2 height, at different angles (not one flat wall).

**Good:** S has the distance from the start mark to each waypoint and mark on paper.

**Go / no-go:** go when the cart sits on the start mark and can be put back there without guessing.

**Fallback:** little space: a shorter walk line and no radial line.

**Command:** none.

### Step 4. Parked self-mask and IMU bias

**Purpose:** find returns from the cart itself, the IMU bias as mounted, a second opinion on the camera position,
and an empty-room recording the twin is not built from.

**Who:** O records; R parks the cart, then everyone leaves.

**Minutes:** 15

Cart on the start mark, cords flat, nothing else within 0.8 m of the L2, nobody in the room (the L2 sees all round).

```powershell
.venv\Scripts\python.exe tools/rig.py record self_mask_jan27 --duration 300 --motion stationary
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --purpose self_mask
.venv\Scripts\python.exe tools/suggest_self_mask.py $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --lidar-height <LIDAR_H> --robot-size <CART_L> <CART_W> <CART_H> --lidar-offset <OFF_X> <OFF_Y> --output reports/lab_jan27/self_mask_suggestion.json
.venv\Scripts\python.exe tools/imu_bias_from_recording.py $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --output reports/lab_jan27/imu_bias_mounted.json
.venv\Scripts\python.exe tools/targetless_extrinsics.py $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --initial-guess="<CAM_GUESS>" --output reports/lab_jan27/targetless.json
```

**Good:** the recording check ends `PASS` or `WARN`, with `cart stayed still` not `FAIL` (accelerometer-only
"shaking" warnings with a start-to-end offset under 0.1 m are acceptable). The bias tool exits 0. The self-mask tool
exits 0 with boxes, or exit 1 with `nothing to suggest`, which is a normal result for a body below the L2. The
targetless tool exits 0 only for `PLAUSIBLE`; any other verdict is exit 1 and stops nothing.

**Go / no-go:** go if the recording check has no `FAIL`.

**Fallback:** `FAIL`: fix what its hint says and record `self_mask_jan27_2`. Boxes proposed: do not edit the config
at the lab; keep the JSON for review. Targetless not `PLAUSIBLE`: use the tape `<CAM_GUESS>` in step 5.

### Step 5. Camera-LiDAR calibration

**Purpose:** measure where the camera sits in the LiDAR frame, so colour and depth can be fused. It must be measured
at 640x400, the hotspot profile's size.

**Who:** R moves the target; O records and solves; S keeps time and everyone else out of view.

**Minutes:** 30

**First choice: the four-hole board.** It has only ever run on simulated data
([`HARDWARE_SETUP.md`](HARDWARE_SETUP.md) section 7b).

1. **Ruler check, before anything.** From each marker's centre to the centre of the hole nearest it: **271 mm**
   (215 mm across, 165 mm down), within 2 mm, all four. An error common to all four markers passes every software
   gate and shifts the result (simulation: 5 mm gave 8.5 mm error). Fix the board, or write the measured positions
   to `board.json` (format in section 7b) and add `--board-measured board.json` to the `calibrate_rig.py` command.
2. Board upright on the low box, wholly above the L2's height, a wall 0.3 to about 1.5 m behind it, hands and stands
   out of the holes. Distance from the camera on a low box: about 1.2-1.4 m square-on, 1.4-1.7 m turned 35 degrees,
   at most 3 m (computed for a level camera within 7 cm of the L2's height, section 7b).
3. 14 poses, **at least 10 different positions**, each held still at least 7 s (about 10 s is safer; in simulation
   5 s was refused and 7 s passed). Move across the floor, left to right and near to far, so board centres spread at
   least 0.2 m in two directions; also turn up to 35 and tilt up to 15 degrees. Holds within 10 cm and 5 degrees of
   each other count once.

**Cardboard board (800 x 640 mm, simulated only):** the ruler check is **207 mm** (165 across, 125 down), not 271. Stand it on a low box
1.2-2.2 m from the camera (from 1.4 m when turned) and go well to the left and right of the picture. Add `--preset carton` to the `calibrate_rig.py` command below
(in the guide: `e`, then change the end of the command); without it every pose is refused. The recording stays good: run it again.

```powershell
.venv\Scripts\python.exe tools/rig.py node restart --camera
.venv\Scripts\python.exe tools/rig.py record calib_board_jan27 --duration 420 --motion stationary
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\calib_board_jan27 --purpose calibration --target holes
.venv\Scripts\python.exe tools/calibrate_rig.py $env:USERPROFILE\aethertwin_rec\calib_board_jan27 --target holes --initial-guess="<CAM_GUESS>" --output config/calibration_extrinsics_640x400.json
```

The recording check does not count board poses (it warns so); `calibrate_rig.py` does.

**Monitor fallback** (board rejected twice, or no board). Monitor on the laptop through the hub, Windows scaling
100 %, browser zoom 100 %. Open `tools/screen_checkerboard.html` on it, type in the tape sizes of the lit picture and
the frame, press **Show target**, check "across 7 squares" with the tape, and take `<SQUARE>`, `<FACE_W>`,
`<FACE_H>` from **Copy numbers for Claude**. Monitor at least 0.3 m from walls, whole screen above L2 height, about
1-2.5 m away. 12-20 holds of about 3 s, each in a new place, swivelled 30-40 degrees both ways and tilted back 10-20
on several.

```powershell
.venv\Scripts\python.exe tools/rig.py record calib_monitor_jan27 --duration 300 --motion stationary
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\calib_monitor_jan27 --purpose calibration --cols 7 --rows 5 --square <SQUARE>
.venv\Scripts\python.exe tools/calibrate_rig.py $env:USERPROFILE\aethertwin_rec\calib_monitor_jan27 --cols 7 --rows 5 --square <SQUARE> --board-size <FACE_W> <FACE_H> --initial-guess="<CAM_GUESS>" --output config/calibration_extrinsics_640x400.json
```

**When accepted:** copy the file to the Pi (Git Bash), restart the node in live mode, and compare with step 4.

```sh
PI=labpi@<PI_IP> bash deployment/lab/lab_sync.sh push-secret config/calibration_extrinsics_640x400.json
```

```powershell
.venv\Scripts\python.exe tools/rig.py node restart --live
.venv\Scripts\python.exe tools/targetless_extrinsics.py $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --initial-guess="<CAM_GUESS>" --compare config/calibration_extrinsics_640x400.json --output reports/lab_jan27/targetless_compare.json
```

**Good:** `Accepted (MEASURED)` and exit 0: at least 10 holds with 2 held out, training error at most 2 px, held-out
median at most 2 px and maximum at most 6 px, within 0.15 m and 15 degrees of the tape. The printed
`camera in LiDAR frame` agrees with the tape (a tape catches errors of 2 cm and more). `node restart --live` succeeds.

**After a knock** to the camera or L2: repeat this step, adding `--force` to `calibrate_rig.py` (the old file is kept
in a `.history` folder), then steps 6 and 7 again if the scan was already made.

**Go / no-go:** **at minute 95 stop**, accepted or not: no more holds, no forcing, no loosened limits. A refused
run writes nothing and says what to change under each `FAIL`; per-hold reasons are in `pass*_targets.json` in the
`_calibration` folder beside the recording.

**Fallback:** **LiDAR-only.** Leave the node in bring-up mode (`rig.py node restart`) and take the LiDAR-only commands
from step 6 on. The camera is not fused; label every later result LiDAR-only. This is the path 5 November took.

### Step 6. Moving commissioning scan and its check

**Purpose:** the raw scan the room's twin is built from. The only earlier push failed (stopped after 81 s, turns up to
109 degrees a second).

**Who:** R pushes; O reads the laptop's warnings aloud; S keeps the floor clear.

**Minutes:** 15

No people in view. Plan a loop **around the room**, past furniture and into corners, ending on the start mark with the
same heading. Do not spin on the spot. Cords limit the range: decide the loop before recording.

The laptop leads the push, on screen and aloud (`--quiet` switches the voice off): `HOLD STILL` (first 10 s), `GO` (walking pace or slower, slow turns, 2 s stop at every
corner), `STOP and HOLD STILL` (last 10 s, on the start mark). `TURN SLOWER`: the limit is 60 degrees a second.
`NO LiDAR points`, `NO camera frames` or `LINK to the Pi lost`: **stop at once**, hold still until it says they are
back, plus 2 s; bring the laptop closer. The map has to guess any distance pushed through a gap.

*Calibrated:*

```powershell
.venv\Scripts\python.exe tools/rig.py node restart --live
.venv\Scripts\python.exe tools/rig.py record commissioning_jan27 --duration 600 --motion mobile --live
.venv\Scripts\python.exe tools/quick_scan_check.py $env:USERPROFILE\aethertwin_rec\commissioning_jan27
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\commissioning_jan27 --purpose commissioning
```

*LiDAR-only:*

```powershell
.venv\Scripts\python.exe tools/rig.py node restart
.venv\Scripts\python.exe tools/rig.py record commissioning_jan27 --duration 600 --motion mobile
.venv\Scripts\python.exe tools/quick_scan_check.py $env:USERPROFILE\aethertwin_rec\commissioning_jan27
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\commissioning_jan27 --purpose commissioning --lidar-only
```

**The quick check answers first** (3 to 4 minutes for 600 s): it works out the path of the cart without making a map.

- `KEEP`: go on with the recording check.
- `KEEP PART`: data stopped, or a gap came, after a first stretch that is good and at least 2 minutes long. Record again if there is time. If
  there is not, this counts as go, whatever the recording check says about the gap: at the build command of step 7 type `e` in the guide
  and add the `--until-seconds N` it prints. `--input` must name this recording: if you recorded again since, type `e` once more and go
  back to it, for example `commissioning_jan27_2 => commissioning_jan27`. That map ends on the way, so its start-to-end distance in step 7 may be large; the
  cart still parks on the start mark in step 8.
- `RECORD AGAIN`: do it now. It says why.
- A `LOOK AT` line about a jump or about sliding: record again if there is time, also after `KEEP`.
- `THE CHECK BROKE` (exit 3): it says nothing about the scan. Go on with the recording check.

On November's recordings it says `KEEP` for the parked ones (10 minutes checked in under 3) and `RECORD AGAIN` for the failed push. It has not seen a good real push yet.

**Good:** the quick check says `KEEP`, `error: None`, no `gap:` line, check without `FAIL` (about 3 minutes for 600 s), `max angular rate` `PASS`,
`start and end look alike` `PASS`, and the cart really back on its mark (S writes how close).

**Go / no-go:** `RECORD AGAIN` or any `FAIL` means record again now, while people and cart are in place (`KEEP PART`: see above).

**Fallback:** record `commissioning_jan27_2` (slower, shorter loop, fewer turns). If two pushes fail: **stop and scan**. Mark 9 places
with tape, 1 to 1.5 m apart (never over 2.5 m) on a round through the room, the first and the last on the start mark. Stand **20 s** at each without touching the cart (not the 2 s the
voice asks for),
then push on to the next; S tapes the distance from each mark to the next. What happens between the marks does not matter, not even a gap.

*Calibrated:*

```powershell
.venv\Scripts\python.exe tools/rig.py record stops_jan27 --duration 420 --motion mobile --live
.venv\Scripts\python.exe tools/join_stops.py $env:USERPROFILE\aethertwin_rec\stops_jan27 --lidar-height <LIDAR_H> --output $env:USERPROFILE\aethertwin_twin_stops_jan27
```

*LiDAR-only:*

```powershell
.venv\Scripts\python.exe tools/rig.py record stops_jan27 --duration 420 --motion mobile
.venv\Scripts\python.exe tools/join_stops.py $env:USERPROFILE\aethertwin_rec\stops_jan27 --lidar-height <LIDAR_H> --output $env:USERPROFILE\aethertwin_twin_stops_jan27
```

It lists where it found each stop: compare with the tape. `LEFT OUT` names a stop that fits nowhere or in two places; at least the last one, on
the start mark, must be in. `REFUSED` (exit 2) means no map; exit 3 is a wrong command. The result is a finished twin: use `aethertwin_twin_stops_jan27` in place of
`aethertwin_twin_jan27` from step 8 on. Tested on simulated rooms and a parked recording only.

If that fails too, build step 7 from one parked recording as on 5 November (in the guide: `e` at the build, then
`commissioning_jan27 => self_mask_jan27`): LiDAR-only, `self_mask_jan27`; calibrated, first
`rig.py record parked_live_jan27 --duration 120 --live` with the cart on the mark. That twin covers only what the L2
sees from the start mark.

### Step 7. Build the twin; tape the spans meanwhile

**Purpose:** the map the live run localizes against, and independent distances to check it.

**Who:** O builds; S and R tape.

**Minutes:** 25

About 13 minutes for a 600 s scan on this laptop (793 s on 24 December: parked, LiDAR-only) and about 17 with the camera
(1003 s on 25 December: SIMULATED, one 60 s lap repeated ten times; one run each). Use
`hotspot_build.yaml` only: with one sweep per scan a rig that never moved drifted 13.7 m
([history](history/lab_2026-11.md)). A second build into the same `--output` overwrites it: use a new name.

```powershell
.venv\Scripts\python.exe main.py --mode build-twin --config config/profiles/hotspot_build.yaml --input $env:USERPROFILE\aethertwin_rec\commissioning_jan27 --output $env:USERPROFILE\aethertwin_twin_jan27 --lidar-height <LIDAR_H>
(Get-Content $env:USERPROFILE\aethertwin_twin_jan27\bundle_manifest.json | ConvertFrom-Json).source_provenance
(Get-Content $env:USERPROFILE\aethertwin_twin_jan27\reconstruction.json | ConvertFrom-Json).floor_fit
```

**Gap check** (only if the scan in step 6 had a `gap:`): after each gap the builder searches every place the cart
could have walked to (1 m/s) for one that explains the next scan as well as the place it chose. It prints one
`GAP CHECK:` line per gap, and again as the last lines of the build. A good one reads `the join is clearly the best
match`, and how far the scan would still shift by itself: more than 0.10 m deserves a look at the map there. A warning looks like this (the numbers are an example):

```text
WARNING: GAP CHECK: 9.6 s capture gap before scan 42: the join is AMBIGUOUS: another place 1.40 m away (turned 0 deg) fits about as well (0.81 against 0.83). Check the map there against the room; preferably record again.
```

Instead of `AMBIGUOUS` it may say `DOES NOT MATCH` or `COULD NOT BE CHECKED`; the text after it says why. The build
still finishes and the pose is the one it would have chosen without the check. Also ask the report:

```powershell
(Get-Content $env:USERPROFILE\aethertwin_twin_jan27\reconstruction.json | ConvertFrom-Json).commissioning.gap_join_warning
```

`True`: a gap needs a look. `False`: every gap is clear. No output: there was no gap. On a warning, **record again**
(step 6, a new name such as `commissioning_jan27_2`) while the cart and people are in place. Only if that cannot be
done, keep the map after comparing it with the room where the gap was (doubled or shifted walls and desks) and with
the taped spans. A clear result is evidence, not proof: it was tested in simulated rooms only.

**Is the map bent?** The build first corrects the path wherever the cart saw the same place twice, and says so:
`Path correction: moved scans by up to 0.20 m / 1.9 deg (17 places seen again)`. More than about 0.5 m deserves a look at the map. Then it lays the
places of the finished map on each other. If they do not fit it ends with

```text
WARNING: this map is bent: places of the scan disagree by up to 0.31 m / 2.4 deg about where the same walls are (limit 0.17 m / 2 deg). Do not use it for the live run; record the scan again, slower and in a shorter loop.
```

Do that: record again (step 6), or stop and scan.
`NOTE: a bend could NOT be ruled out` means parts of the room see too little of each other to compare: look at the map where they meet.

**Two other warnings the build may end with:**

`WARNING: <n> scans ... could slide in one direction` means a long bare stretch: lengths along it are not reliable. Stand a few
boxes or chairs along the way (they stay put during the scan) and record again. If it says `could slide up or down`, too little ceiling was seen: heights
are not reliable; keep the space above the scanner clear.
If the build stops with `The position ran away at scan <n>`, the same thing went further: no map is written. Record again.

`WARNING: no floor was measured and gravity from the IMU was not used` means the map leans as much as the scanner did (the
5 November map leans about 4 degrees for this reason). Record again and stand still for the first 3 seconds.

**While it builds:** S and R tape 6-10 spans between crisp features **at or above L2 height** (door width, wall to
wall at shoulder height, window corners, cupboard top edge), in different directions, at least two over 3 m. Tape
each twice; write name, from, to, both readings in mm; photograph both ends.

**Good:** the line `Trajectory: N scans, path P m, start to end E m` has a small E (the cart really ended where it
began, so E is the return-to-start error of the built path, after loop closure, not raw drift), no `WARNING:` about
steps over 0.5 m, and a path P near the distance pushed. `floor_fit.method` is `declared_lidar_height`, or a measured floor below the sensor.
Provenance: *calibrated* needs `live_reference_eligible : True`; *LiDAR-only* needs
`lidar_only_reference_eligible : True`.

**Go / no-go:** go only if there is no `this map is bent`, the eligibility line for your path is `True`, `gap_join_warning` is not `True` (or you have
compared the map as above) and the map looks like the room.

**Fallback:** wrong map (walls doubled, large E, jumps): build from the parked recording (step 6 fallback) into
`aethertwin_twin_jan27_2` and use that name from here on. Build crash: keep the message and the recording, and use
the parked recording too.

### Step 8. Parked start

**Purpose:** check that the live pipeline finds the cart's place in the twin before the measured run.

**Who:** O; R checks by eye that the cart stands on the start mark, and moves it if a start is refused.

**Minutes:** 8

**Free memory first:** the service needs about 1.6 GB and the studio's browser more. Close every other app (chat and coding
assistants, other browser windows) and check that Task Manager shows at least 4 GB available. On 23 December two rehearsals had
to be stopped because the laptop ran out: Windows moved the service out of memory and frames became slow.

Cart on the start mark. It may be up to 1 m and 20 degrees from the pose where the scan ended (began, for a map
built with `--until-seconds`). The GPU clocks down
between live frames: Windows power mode *Best performance*, and in NVIDIA Control Panel, *Prefer maximum
performance* for the real `python.exe` behind the venv (`%LOCALAPPDATA%\Programs\Python\Python312\python.exe`; the
venv's own is a launcher stub); laptop on mains, sleep off.

**As soon as the studio page appears, open the events drawer** (the `N events` button in the bottom bar, or key `e`)
and keep it open: it is closed by default, and the reasons for a refused or doubtful start are shown only there.

*Calibrated:*

```powershell
.venv-gpu\Scripts\python.exe -m command_center --mode live --config config/profiles/hotspot.yaml --twin $env:USERPROFILE\aethertwin_twin_jan27 --capture-host <PI_IP> --device cuda --parked --port 8090 --duration 900 --output artifacts/jan27_parked --open-browser
```

*LiDAR-only:*

```powershell
.venv-gpu\Scripts\python.exe -m command_center --mode live --config config/profiles/hotspot.yaml --twin $env:USERPROFILE\aethertwin_twin_jan27 --capture-host <PI_IP> --device cuda --parked --lidar-only --port 8090 --duration 900 --output artifacts/jan27_parked --open-browser
```

The commands use port 8090 because Windows has blocked 8080 on this laptop before (`SHOWCASE_PLAN.md`).

**Good:** the warning `Localization invalid` goes away, no `refused` line is left without a later `accepted` line, and
the live points lie on the walls of the twin. **The picture freezes during each attempt**, up to
about 40 s with the small November map and perhaps longer with a larger one; the studio may say the data are stale. Do not
restart. There are up to five attempts. The command runs for at most 15 minutes, which leaves time for all five and one
more round after **Live** is selected again; stop it with Ctrl+C (once) as soon as the start is good.

**Go / no-go:** go when localized **and** R has looked: the cart stands on the start mark, facing the marked way. Look
every time: in a room that looks alike from two places, a start can be accepted at the wrong one with the points still
on the walls (seen in simulation only). Then stop the service with Ctrl+C in its window (step 9 records from the node).

**What the event list says.** Each line begins `[LOCALIZATION] start N:`. No such line and no warning means the first
attempt was accepted.

| Line says | Meaning | Do |
|---|---|---|
| `refused, <reason>` | written at the first refused attempt; the service goes on trying | leave the cart still and wait for an `accepted` or a `gave up` line (allow four minutes) |
| `gave up after 5 attempts, <reason>` | it has stopped trying | cart on the start mark, select **Live** again in the source selector. Furniture changed since mapping: new map (steps 6 and 7) |
| `accepted on attempt K.` | accepted after a refusal in the same start | the check by eye above |
| `accepted on attempt K, but a place N m away fits as well (the room looks alike there)` | the accepted pose may be the wrong one of the two | **stop until** R confirms the cart is on the start mark, facing the marked way |
| `accepted on attempt K, but not compared with the rest of the map (<reason>)` | the whole-room comparison could not run | the same: **stop until** R confirms it |

| The reason in a `refused` line says | Do |
|---|---|
| `outside the parked trust region` | the cart is more than 1 m or 20 degrees from where the scan ended (with `--until-seconds`: began): put it on the mark |
| `does not match the twin` | furniture moved, or the wrong twin: check `--twin`; if the room changed, repeat steps 6 and 7 |
| `ambiguous` or `another pose ... explains the scan` | the place looks like another: clear people, restore the room; if it stays, move the start mark, then repeat steps 6 and 7 |
| `budget exceeded` | the map near the cart is too dense to load: raise `mapping.localization_max_points` in `config/profiles/hotspot.yaml`, start the service again |
| `insufficient overlap` | check the L2 is streaming (`rig.py status`) and the mount did not move |
| anything else | select Live once more; then treat it as never accepted |

**After acceptance** a knock is **not** detected, because the re-check is off by default: select Live again after any
touch. Only if someone turned it on (`live.parked_recheck_seconds`; no profile does) can two more lines appear:

| Line says | Do |
|---|---|
| `check K: ... perhaps people or objects hide the room` | step away from the cart and wait; it recovers by itself and writes `the station is confirmed again`. Only if it does not: start mark, then Live again |
| `check K: the rig has moved since it was localized` | cart on the start mark, then Live again |

**Fallback:** never accepted: do steps 9 and 12 now (raw recordings need no live service), and report that there was
no live run.

### Step 9. Walking-person and empty-room recordings

**Purpose:** recordings with known movement for tracking scores, taken on the taped lines; scored after the session.

**Who:** S calls the times; one then two walkers; O records; nobody else in view.

**Minutes:** 12

Cart on the start mark, untouched. One 360 s recording, by the recorder's clock:

| Seconds | Action |
|---|---|
| 0-60 | nobody in the room or in view (empty room) |
| 60-180 | one person on the walk line, one waypoint every 2 s, 3 s still at each end, 3 passes |
| 180-270 | two people: one on the walk line, one on the crossing line, meeting near the crossing, 5 crossings |
| 270-360 | one person out along the radial line in 0.5 m steps, 3 s still on each mark |

*Calibrated:*

```powershell
.venv\Scripts\python.exe tools/rig.py record walks_jan27 --duration 360 --motion stationary --live
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\walks_jan27 --purpose stationary
```

*LiDAR-only:*

```powershell
.venv\Scripts\python.exe tools/rig.py record walks_jan27 --duration 360 --motion stationary
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\walks_jan27 --purpose stationary
```

The empty-room false-positive baseline is `self_mask_jan27` (step 4). If the twin was built from it (step 6
fallback), record another with the room empty: `rig.py record empty_room_jan27 --duration 300` (add `--live` when
calibrated). A recording the twin was built from cannot show false positives.

**Good:** `error: None`, no `gap:` line, no `FAIL`; S has noted when each part really started and how many people.

**Go / no-go:** go on either way; repeat only if a gap or `FAIL` hit the walking parts and there is time.

**Fallback:** short of time: stop after the crossings (`--duration 270`).

### Step 10. The 30-minute run, first part: latency trials

**Purpose:** start the measured run and time world-to-display latency with a phone.

**Who:** O starts and draws the zone; S films; one walker.

**Minutes:** 10

Set a second phone to film the laptop screen for the whole run (no screen recorder, no `--record`: both load the run
being measured).

*Calibrated:*

```powershell
.venv-gpu\Scripts\python.exe -m command_center --mode live --config config/profiles/hotspot.yaml --twin $env:USERPROFILE\aethertwin_twin_jan27 --capture-host <PI_IP> --device cuda --parked --port 8090 --duration 1800 --output artifacts/jan27_run30 --open-browser
```

*LiDAR-only:*

```powershell
.venv-gpu\Scripts\python.exe -m command_center --mode live --config config/profiles/hotspot.yaml --twin $env:USERPROFILE\aethertwin_twin_jan27 --capture-host <PI_IP> --device cuda --parked --lidar-only --port 8090 --duration 1800 --output artifacts/jan27_run30 --open-browser
```

Open the events drawer as in step 8. Minutes 0-3: nobody in view; O and R check the parked start (step 8's gate) and O draws a warning zone over the trigger
line. Minutes 3-10: put the trigger line **and** the screen in one 240 fps shot. Decide which on-screen change counts
(virtual halo leaving clear, or the track entering the zone) and keep it. The walker stands 1 m behind the line for
3 s, walks across, 20 times. Later: latency = frames from foot over the line to the warning x 1000 / 240 ms. It
covers sensors, Wi-Fi, processing, browser and screen; it is not LED latency and not a safety figure.

**Good:** the change shows on screen in every trial and both are readable in the clip (check one clip at once).

**Go / no-go:** go on with the run whatever the latency is.

**Fallback:** screen unreadable or the change never shows (as on 5 November): try one more camera position, then drop
the trials and keep the run.

### Step 11. The 30-minute run, rest

**Purpose:** latency, memory, drops and temperatures over 30 minutes on these devices over Wi-Fi.

**Who:** O watches; everyone else moves normally. Nobody touches the cart or builds anything on the laptop.

**Minutes:** 20

O writes down about every 5 minutes: event list, Pi power and temperature, laptop GPU temperature.

```powershell
.venv\Scripts\python.exe tools/rig.py status
(Get-Content artifacts\jan27_run30\progress.json | ConvertFrom-Json) | Select-Object frames, wall_seconds, dropped_snapshots, processing_latency_ms, rss_mb | Format-List
```

**Good:** `wall_seconds` near 1800, localization still valid, no error banner, memory not climbing, Pi power
`ok (0x0)`. Report p50 and p95 as they are. For scale: p50 140 ms in the 5 November LiDAR-only lab run
(`reports/lab/README.md`); the 35 ms target has not been met.

**Go / no-go:** the run counts as a 30-minute run only if it reached 1800 s with a valid parked start.

**Fallback:** it stops early: read the error, restart with `--duration 900`, and call it a 15-minute run.

### Step 12. Back up the recordings

**Purpose:** the raw recordings exist only on the laptop.

**Who:** O.

**Minutes:** 10

Stop the live service (Ctrl+C), then copy to the external drive. The second command of each pair only lists what
differs.

```powershell
robocopy $env:USERPROFILE\aethertwin_rec <DRIVE>\aethertwin_backup\2027-01\aethertwin_rec /E /R:2 /W:5
robocopy $env:USERPROFILE\aethertwin_rec <DRIVE>\aethertwin_backup\2027-01\aethertwin_rec /E /L /R:2 /W:5
robocopy $env:USERPROFILE\aethertwin_twin_jan27 <DRIVE>\aethertwin_backup\2027-01\aethertwin_twin_jan27 /E /R:2 /W:5
robocopy reports\lab_jan27 <DRIVE>\aethertwin_backup\2027-01\reports_lab_jan27 /E /R:2 /W:5
robocopy artifacts\jan27_run30 <DRIVE>\aethertwin_backup\2027-01\jan27_run30 /E /R:2 /W:5
robocopy config <DRIVE>\aethertwin_backup\2027-01\config calibration_extrinsics_640x400.json /R:2 /W:5
.venv\Scripts\python.exe tools/rig.py evidence
.venv\Scripts\python.exe tools/rig.py shutdown
```

Never add `/MIR` or `/PURGE`: they delete on the destination. The `config` line copies only the calibration file
(if there is one), never the capture key.

**Good:** `robocopy` exit code 1 after a copy, 0 on the `/L` pass (nothing left to copy). Also photograph the
scribe's sheet.

**Go / no-go:** do not leave, or reuse the laptop disk, before the `/L` pass exits 0.

**Fallback:** no drive, or one too small: `tools/backup_recordings.py` spreads a checked copy over several USB sticks or a friend's laptop
([`BACKUP_PLAN.md`](BACKUP_PLAN.md) section 5). Nothing at all: copy them that evening; delete nothing.

## After the session (not timed)

- Copy each recording's `capture_report.json` into `reports/lab_jan27/` and write up what was measured, labelled
  Wi-Fi and, where it applies, LiDAR-only. Commit the reports, never the recordings or the key.
- **Spans:** in a point-picking viewer (for example CloudCompare, not part of this repository) open the twin's
  `mesh.ply`, pick each feature, save `name,x,y,z` to `reports/lab_jan27/points.txt`, and type the tape sheet into
  `reports/lab_jan27/spans.csv` (`name,from,to,tape1_mm,tape2_mm[,note]`). The CloudCompare export format has not been
  checked against a real export.

```powershell
.venv\Scripts\python.exe tools/score_landmarks.py --spans reports/lab_jan27/spans.csv --points reports/lab_jan27/points.txt --twin $env:USERPROFILE\aethertwin_twin_jan27 --output reports/lab_jan27/landmarks.json --markdown reports/lab_jan27/landmarks.md
```

- **Tracking** (add `--lidar-only` to each on that path; when calibrated add
  `--calibration config/calibration_extrinsics_640x400.json` to the `self_mask_jan27` line, which was recorded before
  calibration). Keep `--line=` with the equals sign: a negative first number is otherwise refused.

```powershell
.venv\Scripts\python.exe tools/score_tracks.py --recording $env:USERPROFILE\aethertwin_rec\self_mask_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode empty --seconds 300 --output reports/lab_jan27/tracks_empty_parked.json
.venv\Scripts\python.exe tools/score_tracks.py --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode empty --start-s 0 --seconds 60 --output reports/lab_jan27/tracks_empty.json
.venv\Scripts\python.exe tools/score_tracks.py --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode walk --start-s 60 --seconds 120 --line="<WALK_LINE>" --output reports/lab_jan27/tracks_walk.json
.venv\Scripts\python.exe tools/score_tracks.py --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode crossing --start-s 180 --seconds 90 --line="<CROSS_LINE>" --output reports/lab_jan27/tracks_crossing.json
.venv\Scripts\python.exe tools/score_tracks.py --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode radial --start-s 270 --seconds 90 --output reports/lab_jan27/tracks_radial.json
```

  **Then score the same walks with the steadier tracker** (`tracking.stable_people`, off by default). On simulated walkers
  it cut identity switches from 716 to 271 (`reports/tracking/README.md`); no real walk has been tried. Turn it on by
  default only if these three show fewer ID switches and no lower share of frames with the right number of people.

```powershell
.venv\Scripts\python.exe tools/score_tracks.py --config config/profiles/hotspot_stable_people.yaml --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode empty --start-s 0 --seconds 60 --output reports/lab_jan27/tracks_empty_stable.json
.venv\Scripts\python.exe tools/score_tracks.py --config config/profiles/hotspot_stable_people.yaml --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode walk --start-s 60 --seconds 120 --line="<WALK_LINE>" --output reports/lab_jan27/tracks_walk_stable.json
.venv\Scripts\python.exe tools/score_tracks.py --config config/profiles/hotspot_stable_people.yaml --recording $env:USERPROFILE\aethertwin_rec\walks_jan27 --twin $env:USERPROFILE\aethertwin_twin_jan27 --mode crossing --start-s 180 --seconds 90 --line="<CROSS_LINE>" --output reports/lab_jan27/tracks_crossing_stable.json
```

  Report them as track-level counts from one room, one session and K people, not as benchmark scores.
- Propose a `hardware_status` change only for the exact configuration that completed step 11.

- **All of it on one page.** Instead of the commands above, fill in one file and let one command run them all. It takes about an hour for a full session
  (4 s per second of recording in the rehearsal). A missing input is reported as
  `not measured`, never as a zero. Latency trials go into `reports/lab_jan27/latency.csv` (`trial,frames[,note]`).

```powershell
.venv\Scripts\python.exe tools/score_session.py --example reports/lab_jan27/session.json
.venv\Scripts\python.exe tools/score_session.py reports/lab_jan27/session.json
```

## Only with spare time

- **Truth for the change report** (about 10 minutes parked, 25 more for the second loop). Do the parked pair first: a scan pushed
  around can come out bent, and the tool then refuses it (a simulated one did, 0.22 m off).
  1. Cart on the start mark, everybody out of view: record `before`.
  2. Move three objects at least 40 cm high that stand in clear view within 5 m of the cart. Write down which, and measure how far.
  3. Cart untouched, or back on the same mark: record `after`. Swap the two names in the report command to test the other direction.

```powershell
.venv\Scripts\python.exe tools/rig.py record change_before_jan27 --duration 120 --motion stationary
.venv\Scripts\python.exe tools/rig.py record change_after_jan27 --duration 120 --motion stationary
.venv\Scripts\python.exe tools/change_report.py $env:USERPROFILE\aethertwin_rec\change_before_jan27 $env:USERPROFILE\aethertwin_rec\change_after_jan27 --lidar-height <LIDAR_H> --output reports/change_report/jan27_parked
```

  4. If time is left: record the loop of step 6 again as `commissioning_jan27_moved`, starting from the same place and going the same way
     (scans from opposite ends of a room show changes that are not there). Build both twins and compare them the same way. "REFUSED" is a
     result too: write down the reason it prints.
- **Truth for a room survey** (5 minutes): tape the room's length, width and ceiling height, each twice. In the empty lab room the
  5 November recording gives a ceiling height of 3.11 m +/- 0.06 m, never checked with a tape: measure that one first.

- **Halo LEDs** (needs the ring): wiring in [`HARDWARE_SETUP.md`](HARDWARE_SETUP.md) section 6. No ring has been
  seen working. Flashing needs an explicit "flash" and the port name.
- **Wired link** (needs a switch and a USB-Ethernet adapter, parked runs only):
  [`RASPBERRY_PI_WINDOWS.md`](RASPBERRY_PI_WINDOWS.md). Label those results wired.
- A 5-minute phone video for the photoreal layer: [`LAB_APPEARANCE.md`](LAB_APPEARANCE.md).

## How each command was checked (23 December 2026)

`tests/test_lab_runbook.py` passes every command above through the named script's own argument parser and checks the
files it reads. That checks names and syntax only.

| Command | Checked how | Still needs the rig |
|---|---|---|
| Event-list lines in step 8 | read from `core/pipeline.py` as of commit `68f9d99`; not run here | what a real start prints |
| `lab_preflight.py` | run on the laptop in a worktree without environments: exit 2, as expected there | a pass in the main checkout |
| `calibration_board.py` | run: exit 0, six pages | printing |
| `recording_qa.py` | run on the 5 November recordings (`self_mask_parked` `WARN`, `commissioning_scan` `FAIL`) and on a synthetic node's recording; `--target holes`: synthetic test | the new recordings |
| `suggest_self_mask.py`, `imu_bias_from_recording.py`, `targetless_extrinsics.py` | run on `self_mask_parked` (exit 1, 0, 1); `--compare`: parser only | the new mount |
| `calibrate_rig.py` | run on a real recording with no target: exit 2, nothing written; accepted path: synthetic tests only | a real target |
| `quick_scan_check.py` | run on three 5 November recordings and a simulated push | a good real push |
| `join_stops.py` | joins run on a real parked recording cut into four stops (0.00 m apart); whole builds on simulated rooms | real stops in different places |
| `lab_guide.py`, `score_session.py`, `paper_kit.py` | synthetic tests; the paper printed and looked at | the day |
| `speak.py` | every phrase heard on the laptop, 24 December | across a room, over noise |
| `main.py --mode build-twin` | run on the real 60 s bench recording (other input and output paths, assumed height, one thread): exit 0, LiDAR-only. On a simulated recording it stops (beam identities) | a moving scan from the mount |
| `Get-Content` lines | run on the 5 November twin manifest and run summary and on the bench twin above | |
| `score_landmarks.py`, `score_tracks.py` | synthetic tests | real points and recordings |
| `record_raw.py` (inside `rig.py record`) | run against the synthetic capture node, loopback | the Pi |
| `rig.py` find, push, node, status, check, record, evidence, shutdown | parser only | all of them |
| `lab_sync.sh push-secret` | syntax (`bash -n`) and usage text | the copy itself |
| `command_center --mode live` | parser only | the whole run |
| `robocopy`, `New-Item` | `robocopy` run between two scratch folders (exit 1, then 0 with `/L`); `New-Item` not run | the real drive |
