# Project status — hardware facts updated to the 5 November 2026 lab session

**Dated snapshot.** Since then the raw-sensor transport has been built and run on the real devices, the processing host
is the Windows laptop (there is no A2000 desktop) and the camera is a Gemini **336L** (`reports/hardware/pi/`). The
current plan for the rig is [`LAB_DAY.md`](LAB_DAY.md); measured lab results are in `reports/lab/README.md`.

This repository preserves the accumulated implementation, original requirements,
trained synthetic models, demonstration data, reconstruction assets, frontend,
firmware sources and measured software evidence. It is a research platform;
simulation verification does not establish physical lab accuracy.

## Current hardware decision

Raspberry Pi 5 captures Unitree L2 points/IMU and Orbbec Gemini 336L RGB-D
(on a USB 2 cable, 640x400 at 30 fps) and streams them over the operator laptop's
Wi-Fi hotspot. The laptop (Windows 11, i9-13900H, RTX 4070 Laptop GPU) is the only
processing host: ML, mapping, tracking, planning and recording. There is no A2000
workstation in this setup. An ESP32-S3 is the status and halo board. Jetson and
2D LiDAR are not part of the active deployment plan (`reports/hardware/`,
`reports/lab/README.md`).

## What exists

- Deterministic simulation, immutable contracts, synchronization, continuous
  deskew, registration, reconstruction, tiled occupancy and recording/replay.
- Trained synthetic semantic/flow and Point-MAE checkpoints, training/evaluation
  workflows, tracking, risk/geofences and collision-checked trajectories.
- React/Three.js command center, Open3D/OpenCV viewers, scene telemetry, private
  scene gateway, commissioning jobs, virtual halo and firmware build evidence.
- Windows/Ubuntu x86 CPU and CUDA dependency locks, native ray implementation, source
  SDK bindings and repeatable tests.

## Evidence boundaries

`reports/release_validation.json` and `reports/ACCEPTANCE.md` describe the earlier
2.0.0 software release, including 323 Windows tests, 322 Ubuntu tests plus one
skip, and 41 browser tests plus one optional skip. Their hashes and performance
numbers are historical evidence, not a claim that this snapshot or new hardware
has rerun all release gates. The canonical synthetic model selected epoch 18
from 24 epochs; its scores are in `reports/canonical_checkpoint.json`.

This source snapshot also retains later recording-validation and occupancy
aggregation work. The legacy Jetson recipe, profiles and `maintenance/` readiness
helpers were removed in December 2026. New repository validation is reported
separately in `reports/github_snapshot_validation.json`.

Headline numbers from the real bench recordings (5 November, `docs/history/lab_2026-11.md`,
`reports/rehearsal/`) measure self-consistency, not accuracy: the 42 mm pose
spread is static precision (jitter) of a rig that never moved; the 2.6-2.7 cm
relocalization figure is the ICP registration residual (RMSE) against the twin,
not error against independent ground truth; the only trajectory error (ATE) is on
a SYNTHETIC loop in simulation. Processing on recorded data was p50 381 ms /
p95 570 ms a frame (plain profile) at first and p50 240 / p95 296 ms after exact speed-ups
(10-minute rehearsal), so the 35 ms target is not met.

## Done on the rig (by 5 November 2026)

- Pi-to-laptop raw-sensor transport with real L2 and Gemini data over Wi-Fi; a
  600 s stationary stream with no losses (`reports/hardware/pi/`).
- Windows CUDA dependency lock validated on the laptop GPU, simulation only
  (`reports/gpu/windows_cuda_lock_laptop.json`).
- First ESP32-S3 serial link test (`reports/hardware/halo/`).
- Cart mount, empty-room recording, mounted IMU bias, a LiDAR-only twin from the
  stationary recording and a 15-minute LiDAR-only live run, p50 140 ms a frame
  (`reports/lab/README.md`). No accuracy was measured.

## Remaining work

1. Measure the camera/LiDAR calibration. Supplied calibration is simulation-only.
2. Record a moving commissioning scan that passes QA; the 5 November push failed
   (LiDAR silent for 9.6 s, stopped after 81 s, turns up to 109 deg/s). It was built
   later as a test: 244 scans, no ground truth.
3. Survey landmark spans and run latency trials; neither has a number yet.
4. Do the 30-minute hardware run; `hardware_verified` stays false until then.
   35 ms remains a processing target that has not been met.
5. Evaluate real labelled lab recordings.
6. Fit and validate the LED ring and watchdog behaviour. Configure authenticated
   private remote deployment.

The step list is in `docs/LAB_DAY.md`.

Original specifications and approved historical plans are intentionally retained.
Where those mention Jetson, S2 or old sensor names, this current hardware decision
and the corrections in README take precedence for new deployment work.
