# Existing LiDAR odometry against the project's own scan matching

Can an existing open-source odometry replace or complement the project's own scan matching? 24 December 2026.

## Answer

**Drop both packages for now; change nothing in the project. Keep the tool and run it again on the January lab recording.**

- In simulation RKO-LIO followed the loops better than the builder (worst error 2.5 cm against 3.6 cm, 9 ms per sweep). It did not
  meet the rule for replacing it, because in the bare corridor it had no good run and the builder had one.
- On the real parked LiDAR the same settings failed. The cart stood still and RKO-LIO wandered 1.5 m and turned round and round. The rule
  written before the runs cancels the live-pose verdict for that.
- No method can be trusted in a bare corridor. Boxes along the way remain the answer.

Since these runs the builder stops with an error above 4 m/s between two scans: corridor seed 312, which ran away to 395 m, now ends at scan 21.
The table shows the runs before that change.

## Result

Worst of six seeds: position error, turn error. *Good* and *lost* are defined in the rule below. Both packages with `indoor` settings.

| Input | Builder | RKO-LIO | KISS-ICP |
|---|---|---|---|
| SYNTHETIC slow turns, 30 deg/s | 6/6 good, 2.8 cm, 0.44 deg | 6/6, 1.9 cm, 0.33 deg | 6/6, 2.6 cm, 0.61 deg |
| SYNTHETIC limit, 60 deg/s | 6/6, 2.6 cm, 0.56 deg | 6/6, 1.9 cm, 0.41 deg | 6/6, 3.5 cm, 0.92 deg |
| SYNTHETIC turns of 5 Nov, 109 deg/s | 6/6, 3.3 cm, 1.02 deg | 6/6, 1.7 cm, 0.66 deg | 6/6, 2.8 cm, 1.94 deg |
| SYNTHETIC raised | 6/6, 2.9 cm, 0.36 deg | 6/6, 1.9 cm, 0.36 deg | 6/6, 3.2 cm, 0.71 deg |
| SYNTHETIC raised, tilted seat | 6/6, 3.6 cm, 0.58 deg | 6/6, 2.5 cm, 0.42 deg | 6/6, 2.7 cm, 0.79 deg |
| SYNTHETIC raised, tilted, 109 deg/s | 6/6, 2.2 cm, 1.06 deg | 6/6, 2.1 cm, 0.60 deg | 4/6, 4.4 cm, 2.12 deg |
| SYNTHETIC bare corridor | **1/6, 3 lost, 1 failed**, 222 cm, 0.35 deg | **0/6**, none lost, 40 cm, 0.33 deg | **0/6**, none lost, 46 cm, 1.40 deg |
| Real, parked 120 s: wander, turn between start and end (drift, not accuracy) | 6 cm, 1.0 deg | **146 cm, 107 deg** | **18 cm, 99 deg** |
| Real, parked 60 s, bench recording of 4 November: the same two figures | 4 cm, 0.2 deg | **151 cm, 134 deg** | **46 cm, 104 deg** |
| Median time per sweep, loops | 83 ms (lab PC, one thread, whole build with meshes) | 9 ms (laptop) | 26 ms (laptop) |

The two times come from different, busy machines and different work: they show the order of size only. With their shipped settings
(1 m voxels, made for streets) neither package had one good run in 42.

Applying the rule to RKO-LIO: 1 fails (corridor 0 good against 1), 2 is met in simulation and cancelled by the parked recording,
3 fails, so 4: drop. KISS-ICP: 1 and 2 fail (34 of 36 loops good), 3 fails: drop.

## Why the simulation and the real LiDAR disagree

- The packages register every sweep. Our simulator gives each sweep new random directions. The real L2 draws a line pattern that
  moves on a little each sweep, and the packages follow the pattern instead of the room. KISS-ICP turned steadily by about 1.35 deg per
  sweep, while the gyro showed no rotation (mean 0.0001 deg/s over 13 s). A rough check on the raw returns puts the pattern shift
  at about 1.5 deg per sweep. This is the known "one sweep per scan does not register on the L2".
- So the simulated single-sweep results are **too good**, and the simulator needs the L2's real scan pattern before it can answer this.
- Tried afterwards, not part of the rule: four sweeps per scan, as the builder does. Parked, RKO-LIO then wanders 9 cm and turns 4.4 deg, KISS-ICP 6 cm
  and 1.1 deg: no better than the builder. In the simulated fast turns that setting is bad (tuning: 3 of 9 and 0 of 9 good).

## The builder in a bare corridor

The corridor is the weakest point found here, and it is ours. Seed 312 is counted as failed: the build hit the in-memory point
budget. Run again with the disk store it finished with a position **395 m** off (`corridor_312_rerun.jsonl`). The trace shows a runaway: a scan
slides 0.4 m along the corridor, that false step becomes the speed used to predict the next scan, and the steps grow to 10 m while
the fit stays above 0.95 for the first ten of them (`corridor_312_trace.txt`). `weak_direction_scans` named 110 scans in every finished corridor run, so
the warning works. Not feeding the slide back as speed when that warning fires is worth its own change; it was not made here.

## Packages

| Package | Licence | IMU | Needs | Source |
|---|---|---|---|---|
| RKO-LIO 0.4.3 | MIT | yes | pip wheel, Python 3.12, Windows and Linux | [PyPI](https://pypi.org/project/rko-lio/), [code](https://github.com/PRBonn/rko_lio), [paper](https://arxiv.org/abs/2509.06593) |
| KISS-ICP 1.3.0 | MIT | no | pip wheel, Python 3.12, Windows and Linux | [PyPI](https://pypi.org/project/kiss-icp/), [code](https://github.com/PRBonn/kiss-icp), [paper](https://arxiv.org/abs/2209.15397) |
| point_lio_unilidar | GPL-2.0 | yes | names the L2 (`unilidar_l2.yaml`); tested on Ubuntu 20.04 with ROS Noetic, `unilidar_sdk2`. **Not run** | [code](https://github.com/unitreerobotics/point_lio_unilidar) |
| small_gicp 1.0.1 | MIT | no | registration library, not an odometry. Not run | [code](https://github.com/koide3/small_gicp) |

FAST-LIO, GLIM and DLIO have no usable PyPI wheel (the PyPI "glim" is an unrelated project). MIT allows use in a product. GPL-2.0
code would have to stay a separate program, and shipping it brings the GPL's duties. Point-LIO is the one candidate made for this LiDAR, so
it is the one to try next if a machine with ROS Noetic is available.

## What the lab recording must show before anything changes

Record in January (slow cart, no dropouts, run `recording_qa.py` before leaving):

1. 30 s parked, then a loop past at least five floor marks with taped distances, 3 s stop on each, and back onto the start mark; 30 s parked.
2. The same loop once with slow turns (30 deg/s) and once with fast ones.
3. A corridor of 10 m or more, measured, once bare and once with boxes along the way.

A package comes back into question only if, on these recordings, it wanders less than 5 cm while parked, finishes every run, and its worst
error at the marks is at least a quarter smaller than the builder's. The builder must be measured at the same marks.

## Limits

- Simulation: rigid cart, flat floor, assumed IMU errors, random scan directions, no people, vibration or dropouts.
- Real data here is one LiDAR standing still. No moving accuracy was measured on real data for any method. The failed push of 5 November
  is not scored: it has no measured positions and the cart did not come back to its start.
- The builder sees the whole recording and may close loops; the packages only see the past.
- Convention check (`check.jsonl`, ideal IMU mounted askew): both packages stay within 2.3 cm. A wrong gyro sign, extrinsic or time order raises the
  error clearly. A wrong accelerometer sign does **not** show; that sign was compared with the RKO-LIO source instead.
- Settings were tuned on 9 loops (`tuning.jsonl`), 17 variants. None was tuned on real data.

## Repeat

```
py -3.12 -m venv C:/somewhere/venv-odometry            # never into the project environment; no lock file changes
C:/somewhere/venv-odometry/Scripts/python.exe -m pip install rko-lio==0.4.3 kiss-icp==1.3.0
python tools/odometry_comparison.py --check --odometry-python <that python>
python tools/odometry_comparison.py --seeds 310 311 312 313 314 315 --odometry-python <that python> --out rows.jsonl
python tools/odometry_comparison.py --recording <folder> --still 30 --work <new folder> --odometry-python <that python>
python tools/odometry_comparison.py --table rows.jsonl
```

Rows: `final_builder.jsonl`, `final_packages.jsonl`, `real_parked.jsonl`, `check.jsonl`, `tuning.jsonl`.

# The rule, as committed before the final runs (`4df9d78`)

The builder's final runs started right after that commit, the packages' after their settings were fixed in `905cd5c`. One correction in
between: *lost* was written as 1 m, the tool uses 0.5 m. It changes no verdict.

## Question

Should the project replace or complement its own scan matching with an existing odometry package, and for which case?

## Fixed before the final run (24 December 2026)

- Input: `tools/odometry_comparison.py`, SYNTHETIC. The six conditions of `tools/moving_scan_trials.py` and one bare corridor
  (30 m, no furniture: 6 m drive, then half a turn on the spot at 60 deg/s), all with the assumed IMU errors. Every method gets the
  same recording; the `input` field of each row proves it.
- Final seeds: **310 to 315**, run once. Settings were chosen on seeds 200 to 202 only. On seed 200 the builder was also seen in all
  seven conditions, so its corridor weakness (11 cm there) was known when this rule was written.
- Errors are counted at the ends of the builder's scans, from the first pose. A run is *good* if it is never more than 10 cm or 2 deg
  from the truth, *lost* above 0.5 m (`LOST_M`), *failed* if it gives no path. Failed and lost runs count as not good.

A package is judged with its `indoor` settings; `shipped` is shown for reference.

1. **Replace the builder's scan matching** only if, over the 36 loop runs, it has no failed and no lost run, all are good, its worst
   position error is at least a quarter smaller than the builder's, and its worst turn error is not larger. In the corridor it must
   have at least as many good runs as the builder.
2. **Complement, for live movement** (a pose for every sweep, which the offline builder cannot give) if all 36 loop runs are good and the median
   time per sweep on the laptop is below 40 ms, half of a sweep interval of the 12 Hz LiDAR.
3. **Complement, for bare corridors** if all 6 corridor runs are good and the builder has fewer good ones.
4. Otherwise **drop** it for that case.
5. Synthetic runs and parked recordings cannot lift a verdict above **watch**: nothing in the project changes before a moving lab
   recording with measured positions confirms it. Parked recordings are a drift check only and can lower a verdict: more than 5 cm of
   wander while the cart stands still cancels rule 2.
