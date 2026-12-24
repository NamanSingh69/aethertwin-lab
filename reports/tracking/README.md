# Tracking evaluation on SYNTHETIC walkers

**Every number here is SYNTHETIC.** Generated rooms, generated people, ray-cast returns. Nothing here measures
tracking of real people, and it must not be quoted as the accuracy of the rig.

Data: `synthetic_trials_seeds_100_109.json` (80 runs, code at `4c97c30`), made by

    python tools/tracking_trials.py --seeds 100 101 102 103 104 105 106 107 108 109 --out <report.json>

(run on a CPU-only Linux box in four processes and joined with `--merge`; about 1 minute per case and seed on one
thread). Seed 1 was used to develop the generator and to find the defect below. No tracker, scorer or scene setting was
chosen on seeds 100-109 (the generator's unit tests check their geometry and run 3 s of seed 100), and none was changed
after this run.

**Update, 23 Dec 2026:** the opt-in setting `tracking.stable_people` (off by default) removes most of the split tracks on
these scenes: see "Steadier people" below. The sections after it describe the tracker as shipped, which is unchanged.

## Steadier people: `tracking.stable_people` (SYNTHETIC, opt-in)

Three changes under one setting, for detections classed as a person:

1. Person detections with centres within 0.3 m on the ground plane become one (legs found apart from a torso).
2. The measured height of a person is trusted to 0.25 m instead of 0.08 m, because it follows the part of the body hit.
3. Tracks seen twice or more are assigned first (`established_first`, which here applies to every class).

Tests: `tests/test_tracker_stability.py`. With the setting off the output is bit for bit as before
(`tests/test_aide2_c47_person_persistence.py`, bench recording included).

### Held-out result (seeds 200-209, scored once, code `d17369b` fixed before the run)

Eight cases pooled; mean over the ten seeds, +/- the standard deviation between seeds, range in brackets. Data:
`synthetic_trials_seeds_200_209.json`. "On" was scored beside the shipped pipeline on the same detections; a test holds
that to what the pipeline publishes with the setting on.

| end to end | off (as shipped) | on |
|---|---|---|
| recall | 0.890 +/- 0.030 (0.846..0.928) | 0.891 +/- 0.027 (0.849..0.925) |
| MOTA | 0.02 +/- 0.07 (-0.08..0.11) | 0.79 +/- 0.04 (0.74..0.83) |
| IDF1 | 0.30 +/- 0.03 (0.26..0.34) | 0.64 +/- 0.06 (0.56..0.74) |
| ID switches per seed | 72 +/- 8 (59..81), 716 in all | 27 +/- 4 (22..37), 271 in all |
| false tracks/min | 31.5 +/- 3.2 (26.6..38.2) | 4.3 +/- 1.1 (2.6..6.0) |
| track ids per walker | 6.6 | 3.1 |

MOTA and IDF1 rose in 70 of 70 runs with a walker. Recall changed by -0.010 to +0.009 per seed (16 runs up, 19 down, 35
the same). The empty room still gave no track. Tracker only (segmentation given): MOTA -0.38 to 0.87, IDF1 0.22 to 0.66,
recall 0.963 to 0.959. Control (ideal detections): MOTA 0.71 to 0.79, IDF1 0.46 to 0.58.

| case, end to end, off / on | recall | MOTA | IDF1 | ID switches | false tracks/min |
|---|---|---|---|---|---|
| one | 1.00 / 1.00 | -0.10 / 0.88 | 0.29 / 0.84 | 71 / 13 | 28.5 / 4.5 |
| crossing | 0.99 / 0.99 | -0.13 / 0.97 | 0.52 / 0.95 | 35 / 3 | 46.1 / 1.2 |
| stand_then_move | 1.00 / 1.00 | -0.20 / 0.95 | 0.33 / 0.91 | 48 / 5 | 28.7 / 1.3 |
| occlusion | 0.66 / 0.68 | -0.02 / 0.52 | 0.18 / 0.25 | 84 / 41 | 24.4 / 4.1 |
| leave_reenter | 0.96 / 0.96 | -0.10 / 0.89 | 0.30 / 0.54 | 41 / 12 | 19.2 / 1.2 |
| four | 0.83 / 0.83 | 0.17 / 0.73 | 0.27 / 0.62 | 275 / 111 | 66.8 / 9.0 |
| dropped | 0.93 / 0.93 | 0.06 / 0.70 | 0.24 / 0.40 | 162 / 86 | 49.5 / 12.4 |
| one_smooth (extra, not pooled) | 0.99 / 1.00 | -0.08 / 0.93 | 0.30 / 0.93 | 60 / 7 | 32.7 / 3.3 |

`one_smooth` is the walk of `one` with every change of velocity spread over 0.8 s. The gain does not depend on it.

### Ablation (development seeds 1-9, end to end, eight cases)

Every hypothesis alone, then together. The recorded detections were replayed through each variant
(`tools/tracker_ablation.py`), so all saw the same input. Data, also for the two other inputs and `one_smooth`:
`synthetic_ablation_seeds_1_9.json`. The setting was chosen on these seeds; the held-out table is the one to quote.

| variant | recall | MOTA | IDF1 | ID switches | false tracks/min | planner cover +0.5 s |
|---|---|---|---|---|---|---|
| as shipped | 0.894 | 0.06 | 0.30 | 666 | 30.4 | 0.69 |
| height noise 0.15 m | 0.893 | 0.43 | 0.42 | 480 | 16.8 | 0.76 |
| **height noise 0.25 m** | 0.891 | 0.48 | 0.42 | 453 | 13.8 | 0.84 |
| height left out of the gate | 0.888 | 0.47 | 0.36 | 566 | 14.0 | 0.58 |
| **join parts within 0.3 m** | 0.894 | 0.29 | 0.34 | 604 | 21.5 | 0.67 |
| **established first** | 0.896 | 0.10 | 0.35 | 575 | 33.5 | 0.69 |
| do not publish tracks seen once | 0.865 | 0.22 | 0.32 | 624 | 21.2 | 0.65 |
| do not publish unseen > 0.3 s | 0.842 | 0.43 | 0.32 | 1066 | 20.3 | 0.56 |
| do not publish any unseen | 0.671 | 0.49 | 0.29 | 3068 | 3.6 | 0.42 |
| do not publish unseen beside a seen track | 0.886 | 0.40 | 0.29 | 3061 | 18.9 | 0.62 |
| CA, jerk density 3 / 10 (now 0.8) | 0.888 / 0.882 | 0.09 / 0.10 | 0.32 / 0.33 | 666 / 736 | 27.8 / 25.0 | 0.68 / 0.64 |
| CV, acceleration density 0.8 / 2 / 5 | 0.889 / 0.886 / 0.880 | 0.11 / 0.12 / 0.11 | 0.34 / 0.37 / 0.41 | 643 / 666 / 734 | 24.7 / 19.5 / 15.6 | 0.70 / 0.71 / 0.73 |
| join + height 0.25 | 0.892 | 0.76 | 0.58 | 322 | 4.1 | 0.82 |
| join + height 0.25 + CV 2 | 0.881 | 0.78 | 0.60 | 254 | 1.6 | 0.79 |
| join + height 0.25 + unseen > 0.3 s hidden | 0.842 | 0.80 | 0.60 | 358 | 1.0 | 0.74 |
| join + height 0.25 + established first | 0.892 | 0.77 | 0.63 | 256 | 5.5 | 0.82 |
| `stable_people` as built (people only) | 0.891 | 0.77 | 0.62 | 259 | 5.3 | 0.81 |

- **Height is the main cause, split bodies the second, and they compound**: MOTA +0.43 and +0.23 alone, +0.70 together.
- **Established first** adds identity (322 to 256 switches) and costs about 1.4 false tracks a minute.
- **Hiding tracks treats the symptom.** It cuts false positives, costs recall and makes identities flicker. Not used.
- **Motion noise** matters for ideal detections (CV 5: IDF1 0.42 to 0.80), little for real ones. CV 2 on top of the first two
  lost recall in 38 of 63 runs (most while occluded), so the motion model stays. It is a lead if detections improve.

### Safety and the other consumers

- **Nothing is hidden or dropped.** Tracks seen once and tracks unseen for up to 1 s are still published, so planner, TTC,
  geofences, heatmap, halo and studio all get them, as before (a test checks the planner on both kinds).
- **Planner** (`planner_cover`: share of walker-frames in which a robot-radius box the planner avoids holds the walker's true
  place; held-out, off / on): now 0.917 / 0.933, 0.5 s ahead 0.679 / 0.805, 1 s ahead 0.362 / 0.431, with 4.0 / 2.4 m2
  blocked per sweep. The wider height noise also widens the planner's margin around a person. Both values 1 s ahead are low:
  this does not show that the planner is safe around people.
- **Geofences see slightly less**: walker within 0.2 m of a bare track box in 0.746 / 0.738 of frames. Some of the old cover came
  from stray duplicate boxes. A zone drawn tightly should keep a margin either way.
- **Heatmap**: 1.73 / 0.99 person positions per walker-frame, so one person no longer counts as nearly two.
- **Real recording** (20 s of the bench recording, nobody walking): 4 / 4 track ids, 3 / 4 person ids, 50 / 44 person positions, the same as
  `established_first` alone. It shows no harm and no gain.

### What stays unsolved

- Hidden or away longer than 1 s means a new id (occlusion IDF1 0.25, leave_reenter 0.54); nothing re-identifies people.
- Four walkers (111 switches) and dropped sweeps (86 switches, 12.4 false tracks/min) are still the weak cases.
- Two people closer than 0.3 m would become one track. These walkers never come nearer than 0.45 m, so that is not measured.
- 0.25 m and 0.3 m come from simulated bodies. No real walking person has been scored.

### Recommendation

Leave the default off until one real walking recording has been replayed with the setting off and on (`tools/score_tracks.py --mode
walk`, fewer ids for the same coverage). If that agrees, turn it on: nothing here got clearly worse (the geofence
share slipped by 0.008). Doing so in `system_config.yaml` or `hotspot.yaml` also means updating the tests that pin today's output.

## What runs

- Scene (`tools/synthetic_walkers.py`): parked upright LiDAR 9 cm above the floor, 83.6 ms sweeps of up to 5200
  returns, elevation 0-90 deg, range noise 8 mm; a room with nine boxes; walkers of two striding legs, a torso and a
  head, ray cast at each return's own time, so people hide each other.
- Twin: the real commissioning build from 40 sweeps of the empty room. Pipeline: the real parked, LiDAR-only
  `LabPipeline` (`hotspot_parked_fast.yaml`), every sweep processed. Parked localization was accepted in 80 of 80 runs.
- Cases: one walker; a crossing pair; standing 7-9 s then walking; walking behind a 1.8 m cabinet; leaving through a
  door and coming back; four walkers (each in an overlapping quarter of the floor); two walkers with 25 % of sweeps
  dropped plus holes of 0.6 s and 1.5 s; an empty room.
- Scores (`tools/mot_scoring.py`): ground plane, a track matches a walker within 0.5 m. Recall and MOTA count a walker
  in the room as missed while hidden. A false track is an id matched to a walker in under half of its frames.

## Result: the pipeline as shipped

### End to end (tracks published as a person)

| case (10 seeds) | recall | MOTA (per-seed range) | IDF1 (per-seed range) | ID switches | fragments | false tracks/min | position error, median m |
|---|---|---|---|---|---|---|---|
| one | 1.00 | -0.12 (-0.45..0.12) | 0.34 (0.21..0.61) | 61 | 6 | 28.2 | 0.18 |
| crossing | 0.99 | -0.04 (-0.33..0.41) | 0.52 (0.35..0.77) | 40 | 5 | 47.2 | 0.17 |
| stand_then_move | 0.99 | -0.08 (-0.33..0.32) | 0.40 (0.20..0.57) | 38 | 4 | 25.4 | 0.18 |
| occlusion | 0.60 | -0.03 (-0.53..0.20) | 0.17 (0.11..0.30) | 67 | 40 | 20.3 | 0.25 |
| leave_reenter | 0.97 | -0.06 (-0.78..0.45) | 0.30 (0.14..0.57) | 57 | 12 | 21.9 | 0.19 |
| four | 0.83 | 0.17 (0.01..0.29) | 0.27 (0.20..0.33) | 281 | 154 | 66.8 | 0.18 |
| dropped | 0.94 | 0.18 (0.03..0.30) | 0.26 (0.16..0.42) | 152 | 45 | 39.9 | 0.20 |
| empty | - | - | - | 0 | 0 | 0.0 | - |
| all cases | 0.89 | 0.06 (-0.78..0.45) | 0.32 (0.11..0.77) | 696 | 266 | 29.8 | 0.19 |

### Tracker only (which voxels are a walker is given by the ground truth)

The real novelty filter, clustering, box fit and tracker; no scene flow and no appearance embedding.

| case (10 seeds) | recall | MOTA (per-seed range) | IDF1 (per-seed range) | ID switches | fragments | false tracks/min | position error, median m |
|---|---|---|---|---|---|---|---|
| one | 1.00 | -0.45 (-0.70..-0.08) | 0.23 (0.12..0.50) | 70 | 1 | 29.1 | 0.12 |
| crossing | 1.00 | -0.47 (-0.74..-0.14) | 0.35 (0.29..0.46) | 65 | 2 | 67.0 | 0.12 |
| stand_then_move | 1.00 | -0.44 (-0.93..0.27) | 0.29 (0.10..0.49) | 68 | 0 | 30.7 | 0.12 |
| occlusion | 0.67 | -0.12 (-0.49..0.13) | 0.16 (0.12..0.21) | 82 | 35 | 24.8 | 0.17 |
| leave_reenter | 0.99 | -0.37 (-0.86..0.36) | 0.23 (0.11..0.55) | 60 | 10 | 24.0 | 0.12 |
| four | 0.97 | -0.37 (-0.52..-0.25) | 0.17 (0.11..0.20) | 434 | 56 | 122.8 | 0.13 |
| dropped | 0.99 | -0.02 (-0.24..0.14) | 0.21 (0.18..0.25) | 153 | 9 | 44.6 | 0.13 |
| empty | - | - | - | 0 | 0 | 0.0 | - |
| all cases | 0.96 | -0.33 (-0.93..0.36) | 0.22 (0.10..0.55) | 932 | 113 | 40.7 | 0.13 |

### Control (not a sensor result)

One detection per seen walker at the true position with exactly the noise the tracker assumes (0.08 m). It shows that the
harness gives high scores to a good input (crossing: IDF1 0.85) and what the tracker still loses by itself.

| case (10 seeds) | recall | MOTA (per-seed range) | IDF1 (per-seed range) | ID switches | fragments | false tracks/min | position error, median m |
|---|---|---|---|---|---|---|---|
| one | 1.00 | 0.73 (0.42..0.90) | 0.41 (0.21..0.94) | 35 | 0 | 3.0 | 0.07 |
| crossing | 1.00 | 0.86 (0.63..1.00) | 0.85 (0.69..1.00) | 8 | 0 | 6.6 | 0.06 |
| stand_then_move | 1.00 | 0.73 (0.43..0.93) | 0.72 (0.42..0.93) | 22 | 0 | 5.0 | 0.07 |
| occlusion | 0.75 | 0.55 (0.31..0.80) | 0.24 (0.15..0.42) | 49 | 33 | 3.0 | 0.08 |
| leave_reenter | 1.00 | 0.74 (0.47..0.94) | 0.43 (0.25..0.70) | 28 | 6 | 2.4 | 0.07 |
| four | 1.00 | 0.59 (0.41..0.75) | 0.34 (0.15..0.51) | 233 | 5 | 18.4 | 0.08 |
| dropped | 1.00 | 0.83 (0.72..0.96) | 0.44 (0.25..0.84) | 69 | 0 | 3.0 | 0.07 |
| empty | - | - | - | 0 | 0 | 0.0 | - |
| all cases | 0.98 | 0.69 (0.31..1.00) | 0.45 (0.15..1.00) | 444 | 44 | 5.0 | 0.07 |

## Reading it

- **Walkers are almost always covered, but by many short tracks.** End to end: recall 0.89, 6.4 track ids per
  walker, IDF1 0.32, MOTA 0.06. With that many tracks per person, recall flatters the tracker.
- **Most false positives are old positions still being published.** 12922 of 17632 (73 %) are coasted (predicted)
  positions and 11898 (67 %) lie within 0.5 m of a walker: a track that lost its detection runs on for up to 1 s
  next to the new one.
- **The detections are rougher than the tracker assumes.** Tracker only, a seen walker-frame gave no detection
  3716 times, one 15955 times and two or more 1288 times; detection centres scatter 0.25 m in height (median run)
  against an assumed 0.08 m in every direction.
- **Given segmentation is not an upper bound.** It scores below end to end. The network classed 81 % of walker voxels as a
  person and 12 % as ground, while the ground-truth labels keep them all; that the smaller clusters split less is a
  likely reason, not a tested one.
- **The empty room gave no person track** in 10 runs. The room is exactly the room the twin was built from, so this says
  nothing about phantoms in a room that has changed (on real recordings the repo has seen them).
- **Four walkers is the worst crowding tested; occlusion is the worst recall** (0.60): hidden longer than the 1 s track memory,
  a walker comes back under a new id. A new id after leaving the room is also counted as a switch; no tracker here tries
  to re-identify people.

## Defect found: a track seen once takes over an identity (fix is opt-in)

A new track's velocity and acceleration variances are broad priors, so its Mahalanobis distance to anything near is
small. A 99 % gate rejects 1 % of good detections; each rejection starts a new track, which can then win the next
detection from the established one. The identity moves and the old track coasts on as a second person.
`tracking.established_first: true` assigns tracks seen twice or more first
(test: `tests/test_tracker_newborn_priority.py`).

It is **off by default**: on the bench recording it changes the tracker's output, which
`tests/test_aide2_c47_person_persistence.py` pins bit for bit. Turning it on by default is a decision for the owner.

| case | end to end: IDF1 off / on | ID switches off / on | false tracks/min off / on | tracker only: IDF1 off / on | ID switches off / on | false tracks/min off / on | control: IDF1 off / on | ID switches off / on |
|---|---|---|---|---|---|---|---|---|
| one | 0.34 / 0.41 | 61 / 40 | 28.2 / 30.9 | 0.23 / 0.32 | 70 / 46 | 29.1 / 34.5 | 0.41 / 0.64 | 35 / 19 |
| crossing | 0.52 / 0.58 | 40 / 27 | 47.2 / 47.8 | 0.35 / 0.40 | 65 / 56 | 67.0 / 67.0 | 0.85 / 0.95 | 8 / 1 |
| stand_then_move | 0.40 / 0.47 | 38 / 31 | 25.4 / 27.0 | 0.29 / 0.31 | 68 / 60 | 30.7 / 29.4 | 0.72 / 0.83 | 22 / 12 |
| occlusion | 0.17 / 0.18 | 67 / 57 | 20.3 / 22.5 | 0.16 / 0.16 | 82 / 77 | 24.8 / 26.7 | 0.24 / 0.26 | 49 / 41 |
| leave_reenter | 0.30 / 0.33 | 57 / 39 | 21.9 / 21.9 | 0.23 / 0.24 | 60 / 55 | 24.0 / 27.3 | 0.43 / 0.47 | 28 / 21 |
| four | 0.27 / 0.33 | 281 / 247 | 66.8 / 72.8 | 0.17 / 0.21 | 434 / 395 | 122.8 / 133.2 | 0.34 / 0.45 | 233 / 176 |
| dropped | 0.26 / 0.33 | 152 / 111 | 39.9 / 45.9 | 0.21 / 0.28 | 153 / 120 | 44.6 / 50.6 | 0.44 / 0.49 | 69 / 50 |
| all cases | 0.32 / 0.38 | 696 / 552 | 29.8 / 32.3 | 0.22 / 0.26 | 932 / 809 | 40.7 / 44.1 | 0.45 / 0.55 | 444 / 320 |

Per run, on the seeds not used to find it (better / worse / same): ID switches end to end 49 / 10 / 21, tracker only
47 / 13 / 20, control 49 / 2 / 29; IDF1 end to end 59 / 10 / 1, tracker only 51 / 19 / 0, control 54 / 4 / 12.
**Cost: more false tracks** (control 5.0 to 9.0 a minute; end to end 29.8 to 32.3). The newborn that used
to take over the identity now stays seen-once and is coasted for 1 s as a phantom. The fix improves identity, it does
not make the scores good.

## Left as they are in the default (design choices, not changed to raise scores)

- A track seen once is published and coasted for up to 1 s (`min_hits=1`, `max_age=1`).
- One isotropic 0.08 m measurement noise for a box whose height and centre depend on which returns happened to hit.
  A lead only, from a one-off replay on seed 1 whose script was not kept: holding detection heights constant moved
  tracker-only MOTA over four cases from -0.37 to 0.37. Since confirmed on seeds 1-9; see `stable_people` above.
- A walker can split into two detections (sparse vertical sampling, `cluster_eps` 0.4 m); `stable_people` joins them.
- Instant turns seem to break tracks even with ideal detections: with the fix on, the control made 1 identity switch in
  10 runs of the straight crossing paths and 19 in 10 runs of the single walker's zig-zag. Real people do not turn within
  one sweep, so this part is probably harsher than life.

## What this cannot show

- SYNTHETIC: generated rooms, walkers, ray casting and noise. No real person, room or sensor was measured.
- Walkers are cylinders and a sphere with a simple stride: no arms, bags, chairs, sitting, bending or touching; they walk straight segments and turn at once (`one_smooth` spreads the turn).
- Ray directions are uniform in azimuth and elevation, not the L2 pattern; no intensity, reflectivity, dropouts, multi-returns, glass or timing jitter.
- The room is the same as when the twin was built (no moved furniture) and the rig never moves, so phantom tracks from a changed room do not appear here.
- The classifier checkpoint (assets/checkpoints/synthetic.pt) was trained on simulator people made of a cylinder and a sphere, much like these walkers, so its person labels here are optimistic. It was trained with a camera and gets LiDAR only, as an uncalibrated rig does. End-to-end scores say nothing about how real people would be classed.
- Every sweep is processed; a live run processes the latest sweep and drops older ones when it is slower than the sensor.
- Nothing about speed or latency of a live run, the camera, or a moving rig.
