# Before the January lab day: how things were checked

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

## The software list S1 to S12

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
