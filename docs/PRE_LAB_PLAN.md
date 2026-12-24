# Before the January lab session: what is left to do

Written 24 December 2026 for the session around 5 January 2027. The steps of the day itself are in [`LAB_DAY.md`](LAB_DAY.md); this file is
what makes that day easier. Everything already built is listed in `CLAUDE.md` and the [README](../README.md).
Set the status in the tables when something is done, with its commit.

**Rule for the last days:** from 3 January on, no change to the code that records, builds or runs live. Only fixes for faults found
in the rehearsal (S6), each with a test.

## What can spoil the day

| Risk | What we know | Answer |
|---|---|---|
| The pushed scan is unusable | The only real push failed: the LiDAR went silent for 9.6 s, turns reached 109 degrees a second | S1-S4, H4 |
| The map is bent and nobody notices | A simulated scan came out 0.22 m off. Since 24 December the build corrects the whole path and warns of a bend | S1, S2 |
| Time runs out | The plan is 195 minutes with no slack; the build of a 600 s scan alone took about 20, now 13 LiDAR-only and 17 with the camera (the latter on a simulated scan) | S4, S5, S6, S10 |
| Calibration is refused | The four-hole board has only ever met simulated data | H2; monitor; then LiDAR-only |
| The laptop runs out of memory | It stopped two rehearsals on 23 December | S7 |
| Parts are missing | Nothing will be ordered. Only no LiDAR, no 12 V for it, or nothing to read it with ends the recording | [`BACKUP_PLAN.md`](BACKUP_PLAN.md), H1 |

## Software (for the agent, no rig needed)

Order = value for the day. S1 to S6 first; the rest only when those are done.

| # | Work | Why | Done when | Status |
|---|---|---|---|---|
| S1 | **Say "this map is bent" at the end of the build.** Run the check of the change report (`scan_bend` in `slam_and_twin/change_report.py`) on every finished twin | Today only the change report and the survey look; the live run would use a bent map | Bent simulated maps (0.2 m and more) warn, straight ones and the real parked twin do not; `LAB_DAY.md` step 7 says what to do | done 24 Dec (`d7921e2`): the build prints "this map is bent" and notes it under `bend`; simulated bent map warns, the real parked twin does not |
| S2 | **Find out why one simulated push came out 0.22 m bent** while all trials in `reports/moving_scan/` stayed under 10 cm | The same could happen to the real scan | The cause is named and reproduced from a seed; fixed, or written into step 6 as a rule for the push | done 24 Dec (`d7921e2`): each scan was joined only to its last 32, so errors added up; whole-path correction added. Same recording: 1 cm off at the end instead of 20 (SYNTHETIC) |
| S3 | **Stop-and-scan as the second way to map the room.** 8 to 10 taped stops, about 30 s parked at each, joined into one map | Parked recordings are the kind that has worked on this cart. The builder has a `stations` mode, but no lab step uses it and it is untested on such a set | A simulated set joins within 5 cm; a wrong join is refused; the commands are in step 6 as the first fallback | done 24 Dec (`d7921e2` and the commit of this line), step 6. Simulated fresh rooms: 22 of 23 joined within 5 cm (one 5.7 cm), 0 of 12 stops from another room joined. Never tried on real separate stops |
| S4 | **A quick verdict on a fresh scan**: a coarse build that says "keep" or "record again", and use of the good stretch before a dropout | A bad scan is found while people and cart are still in place, not 25 minutes later | Under 4 minutes for a 600 s scan on this laptop; agrees with the full build on simulated good and bad scans | done 24 Dec (`d7921e2` and the commit of this line): `tools/quick_scan_check.py`. 600 s of real recording judged in 164 s: keep; the failed November push: record again. A shortened scan was built and used live in rehearsal. No good real push exists yet to test it on |
| S5 | **One script that leads through the day**: asks for each tape value once, fills it into every command, shows the gate, the fallback and the clock, saves progress and can resume | 15 placeholders are typed by hand into long commands today | Every command it runs equals the runbook's (tested against `LAB_DAY.md`); it can be stopped and resumed at any step | done 24 Dec (`d7921e2`): `tools/lab_guide.py` |
| S6 | **Dress rehearsal of the whole runbook**, with the capture node played back (`tools/replay_capture_node.py`), a stopwatch, and planted faults: link lost, LiDAR silent, disk nearly full, start refused | Commands were checked for spelling, never run in sequence | Both paths (calibrated on simulated data, LiDAR-only) run from step 1 to 12; times and faults are in `reports/rehearsal/` | done 24 Dec: `tools/rehearse_day.py`, results in `reports/rehearsal/`. Both paths reached the end and four planted faults did what the runbook says; what only the Pi can do was skipped and is listed |
| S7 | **Preflight also checks** free memory (4 GB), Windows power mode, sleep and the hotspot | It checks disk, mains power, GPU and git, not these | A `WARN` with the fix for each, tested | done 24 Dec (`eff7110`) |
| S8 | **Spoken push commands** from the laptop's own voice: "turn slower", "stop, hold still" | Today a beep and a line on a screen the pusher cannot see | Works offline; the push coach tests still pass | done 24 Dec (`6de30bf`); heard on the laptop on 24 December with `tools/speak.py --test`; not yet across a room |
| S9 | **One command for all scores after the session** (landmarks, tracks, latency, change report, survey) into one page | Nine scoring commands with hand-edited files | Runs on simulated inputs; says "not measured" where an input is missing | done 24 Dec (`204002a`): `tools/score_session.py` |
| S10 | **A faster full build**, with the same map to the last digit | About 20 minutes for 600 s | Measured before and after on `wifi_stationary_600s`; identical output | done 24 Dec (`d7921e2`): `wifi_stationary_600s` in 793 s; the old code needed 2199 s the same evening (one run each, some small jobs beside them). Identical arrays shown on the 60 s recording (206 to 83 s); on 600 s the map now differs on purpose, because S2 corrects the path |
| S11 | **Paper kit**: one sheet per person, the measurement form, the floor tape plan | The scribe has no laptop | One PDF, made from `LAB_DAY.md` values | done 24 Dec (`cb93d2a`): `tools/paper_kit.py`; print it after the last change to the runbook |
| S12 | **Second copy of the raw data on the Pi**, off by default | Saves a scan when the Wi-Fi fails. It would not have saved November's: there the LiDAR itself was silent | Loopback test only; not switched on before it has run on the rig | done 24 Dec (`907b8c1`): `--spool`, off by default, loopback test only |

Not worth the time now: a 35 ms frame (about 75 ms in replay is enough for a parked run), new networks, other odometry packages
(`reports/odometry/README.md`), motors, battery power, more visual effects.

(The hands-on preparations H1 to H6, such as parts, room and test prints, are not part of this copy.)

## Fallbacks for the day

Rule: **record first, compute later.** A good raw recording can be processed at home; a missed one means another trip.

| If this fails | Then | Then |
|---|---|---|
| Pushed scan | Slower, shorter loop | Stop-and-scan (S3), then one parked recording as in November |
| Four-hole board | Monitor target | LiDAR-only, and one recording with board and camera for later |
| Printed mount | Present mount, rigid camera joint, witness line | - |
| Live start refused | Cart exactly on the mark, choose Live again | Skip the live run, record steps 9 and 12 |
| Wi-Fi drops | Laptop next to the cart, 5 GHz hotspot | Shorter recordings |
| Laptop build too slow or out of memory | Close every other app; 300 s scan | Build at home |
| Too little time | The cut list in `LAB_DAY.md` | Parked before/after pair, tape spans and the backup are kept |

Three cheap ideas that give truth without extra equipment:

- **Two cartons with measured sides** in the room: their size in the map shows its scale even if the long tape spans are cut.
- **Measure between the taped stops** of S3: that is the true path, so the map can be scored without a tracking system.
- **One phone films the whole session**: it settles later what stood where and who walked when.
