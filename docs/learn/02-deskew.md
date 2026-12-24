# 2. Deskew: undoing motion within a sweep

## The idea

A LiDAR does not take a picture. It measures one point after another, and one **sweep** (a full pass, about a twelfth of
a second on this L2, [`reports/lab/README.md`](../../reports/lab/README.md)) takes time. If the sensor moves during the
sweep, each point is measured from a different place. Treat them all as measured from one place and walls bend.

**Deskewing** gives every point the sensor pose at its own instant, then re-expresses all points as seen from one
instant (here: the end of the sweep). The poses come from the **IMU**, a chip that measures turn rate (gyroscope) and
acceleration including gravity (accelerometer). Turn rate is added up once to get direction. Acceleration, with gravity
removed, is added up once for speed and again for position. Adding up like this is **integration**, and any steady error
in the input grows with time.

The picture version is the explainer's [un-blurring chapter and its lab](../../web/src/explainer/content.ts).

## Worked example by hand

A wall is at x = 5 m. The sensor turns at 90 degrees a second and drives towards the wall at 0.5 m/s. The sweep lasts
0.1 s, so by the end it has turned 9 degrees and moved 0.05 m.

Take the first return: it was measured at the start, from the origin, on the wall at (5, -2). Without deskewing we
pretend it was measured with the **end** pose: rotate (5, -2) by 9 degrees and add the 0.05 m.

```
x = 5 * cos 9 - (-2) * sin 9 + 0.05 = 4.938 + 0.313 + 0.050 = 5.301
```

The wall is at 5, so this point is 0.301 m behind it.

The second number to know: an accelerometer error `b` gives a position error of `b * t * t / 2`. With b = 0.7 m/s^2 and
t = 10 s that is 35 m.

## Where it lives in the code

- `slam_and_twin/imu_deskew.py::ContinuousTimeIMUDeskewer.deskew_sweep`: integrates the IMU, gives each point its pose.
- `slam_and_twin/imu_deskew.py::ContinuousTimeIMUDeskewer.correct_state`: lets localisation overwrite the pose and speed.
- `core/se3_math.py::so3_exp_batch`: one rotation per point, computed together.
- `slam_and_twin/imu_static_init.py::gravity_bias_from_still`: estimates the accelerometer **bias** (a constant error)
  along gravity from a still start.
- `core/pipeline.py::LabPipeline.process`: for a parked rig, puts the pose back to the station with zero speed after
  every sweep, so errors cannot pile up.

## Experiment

```sh
python tools/learn/deskew.py
```

```text
  turn only: a return 5 m away, taken at the start and placed with the end pose, moves 0.785 m
  no deskew: the wall is off by up to                        0.301 m
  deskewed with the IMU and the right starting speed          0.000 m
  deskewed with the IMU but the speed unknown (taken as 0)    0.050 m
```

The 0.000 is only possible because these IMU samples are exact. It shows the arithmetic is right, not how good the real
L2 is. The last line shows what an IMU cannot tell you: how fast you were already going.

## Viva questions

### Q1. Why give each point its own pose instead of one pose per sweep?

One pose is right for one instant only. A point measured 0.1 s earlier is then wrong by everything the sensor did in
that time. Turning is the worst part, because the error grows with distance: 9 degrees at 5 m is 0.785 m.

### Q2. An IMU gives no position and no speed. Where does the speed at the start of a sweep come from?

It is carried over from the previous sweep and corrected from outside. A parked rig is told the speed is zero. A moving
one takes it from the difference between successive localised poses
(`core/pipeline.py::LabPipeline.process`), then integrates from there.

### Q3 (weakness). Why can you not just integrate the IMU and know where the cart is?

Errors grow with time. At rest this L2's accelerometer read 10.52 m/s^2 instead of 9.81
([`reports/hardware/pi/imu_bias_still_60s.json`](../../reports/hardware/pi/imu_bias_still_60s.json), summarised in
`slam_and_twin/imu_static_init.py`), and a comment in `core/pipeline.py` puts the drift from that at about 35 m in 10 s.
From one resting orientation only the part of the bias along gravity can be found. So IMU integration is trusted only
for short gaps. Moving localisation is the weak part of the project: it drifted and stalled in rehearsal
([`docs/FUTURE_WORK.md`](../FUTURE_WORK.md), phase 2), and the plan is a proper LiDAR-inertial odometry.

## Change one thing and predict

Drive twice as fast, 1.0 m/s. **Before you run it:** which of the four numbers change, and to what?

<details><summary>Check your prediction</summary>

The turn-only number cannot change. The unknown-speed error is speed times sweep time, so it doubles. The undeskewed
wall gains the extra 0.05 m. The correctly deskewed wall stays flat.

```sh
python tools/learn/deskew.py --speed 1.0
```

```text
  turn only: a return 5 m away, taken at the start and placed with the end pose, moves 0.785 m
  no deskew: the wall is off by up to                        0.351 m
  deskewed with the IMU and the right starting speed          0.000 m
  deskewed with the IMU but the speed unknown (taken as 0)    0.100 m
```

</details>
