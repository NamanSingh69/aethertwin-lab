# Recording QA: check every recording before processing it

`tools/recording_qa.py` is a fast quality gate for a recording from `tools/rig.py record`. Run it
right after each recording, before any long step (self-mask, calibration, build-twin). If the
recording is bad you find out in seconds, while the cart and the people are still in place, not
after a long processing run. The tool makes one streaming pass over the chunks with the repo's
reader (`ReplaySource`, which also verifies each chunk's sha256) and reads `capture_report.json`
and `recording_status.json`. It changes nothing: it only reads and reports.

```powershell
.venv\Scripts\python.exe tools/recording_qa.py $env:USERPROFILE\aethertwin_rec\<name> --purpose <purpose> --json $env:USERPROFILE\aethertwin_rec\<name>_qa.json
```

Purposes: `self_mask`, `stationary`, `calibration`, `mobile`, `commissioning`. Each check prints
**PASS**, **WARN** or **FAIL** with the measured value and a one-line fix. Exit code `0` means
everything passed, `1` means at least one warning, `2` means at least one failure.

- **FAIL:** re-record now, after the fix the hint gives.
- **WARN:** read the hint. Go on only if that step does not need what was flagged.

Checks:
- transport and recorder counters (lost clouds, camera or IMU frames, reconnects, clock jumps, recorder drops);
- frame count and rate against the requested duration, sweep-id gaps, and sweep start gaps (overlaps over 2 ms, holes over 50 ms);
- points per sweep and the range distribution;
- IMU rate and IMU coverage of every sweep;
- camera presence and age against the sweep end;
- depth: valid fraction and median depth;
- colour: over- and under-exposure, and blur (variance of the Laplacian);
- motion: 1 s IMU windows plus a coarse LiDAR ICP;
- start/end comparison (loop-closure hint);
- for calibration with the monitor (not the four-hole board), a count of different checkerboard poses.

The motion, distance and start/end numbers are screening heuristics, not odometry or loop
closures, and the hold count is an estimate. The step's own tool, for example `calibrate_rig.py`,
is still the authority.

Run time on the bench recordings (Wi-Fi, parked):
- `wifi_stationary_60s`: 15–20 s;
- `wifi_stationary_600s` (5.6 GB): about 3 minutes.

Results: see "Validation" below.

Tests on synthetic recordings: `tests/test_recording_qa.py`.

## What to look at, by purpose

The commands, in order, are in the runbook [`LAB_DAY.md`](LAB_DAY.md).

**`self_mask`** (runbook step 4). `cart stayed still` must not FAIL. It FAILs if the start-to-end LiDAR offset is over
0.1 m or 2 degrees, or if the gyro shows a turn: the self-mask boxes and the mounted IMU bias would both be wrong, so
record again. If it WARNs about shaking at the listed seconds, someone bumped the cart or a cord was pulled; record
again if that happened more than once. A high `share_below_0.5m` in `points per sweep and ranges` is expected (the cart
body) and is what the mask removes.

**`stationary`** (runbook step 9, and long stationary recordings). On the bench 600 s recording `cart stayed still`
WARNed: 14 one-second accelerometer windows showed bumps, but the LiDAR start/end offset stayed at 5 mm. That is
acceptable for a bias estimate. Bumps throughout the recording are not.

**`mobile`**. `transport losses` and `sweep ids` show a weak link; `cart moved` FAILs if the cart was still more than
95 % of the time; `max angular rate` WARNs above 60 degrees a second (too fast for deskew); `colour sharpness` WARNs if
more than 25 % of frames are blurred. `path_proxy_m` is a rough distance from a chained ICP, useful only to see that
the cart travelled about as far as it was pushed.

**`calibration`** (runbook step 5). For the monitor, pass `--cols 7 --rows 5 --square <m>`: `checkerboard holds` FAILs
below 10 different board poses and WARNs below 12 (holds within 10 cm and 5 degrees of each other count once, as
`calibrate_rig.py` counts them). `hold variety` WARNs if the holds do not span about 0.8 m in distance and both sides
of the image. `camera frames present` must PASS. The hold count is a sampled estimate; `--exact-holds` counts with
`calibrate_rig.py`'s own detector (about 0.12 s per frame, so roughly 7 minutes for 300 s). For the four-hole board,
pass `--target holes`: poses are not counted here (it warns), `calibrate_rig.py` counts them.

**`commissioning`** (runbook step 6). It FAILs a recording from the uncalibrated (bring-up) node, unless `--lidar-only`
says the session is on the LiDAR-only fallback, where it WARNs instead. It runs the `mobile` checks plus the loop hint:
`start and end look alike` WARNs when the last 3 s do not look like the first 3 s at any heading (voxel overlap below
0.7, or a start-to-end ICP offset over 0.75 m), so the scan probably has no loop closure. A 600 s scan takes about
3 minutes to check.

## Validation

- `wifi_stationary_60s` (real, Wi-Fi, parked, bring-up): PASS as `self_mask` and as
  `stationary`. 716 frames at 11.95 Hz, zero losses, sweep start gaps −0.77 to +0.75 ms,
  IMU 251 Hz, every sweep covered, camera present on every frame (|age| p95 18 ms), depth valid
  0.72 at a 2.47 m median, Laplacian variance about 1580, start-to-end ICP offset 5 mm / 0.35°.
  As `mobile` it FAILs (`cart moved`), as expected for a parked recording.
- `wifi_stationary_600s` (real, Wi-Fi, on the table, bring-up), `--purpose stationary`: WARN
  (exit 1) in 189 s. Every check PASSed except `cart stayed still`:
  - 7171 frames, zero losses;
  - sweep start gaps −0.76 to +4.72 ms, no overlap over 2 ms and no hole over 50 ms;
  - IMU 251 Hz, max gap 8.3 ms;
  - depth valid 0.74.

  `cart stayed still` WARNed on 14 accelerometer-only "shaking" windows (no gyro turn, max
  1.3°/s) while the start-to-end ICP offset was 5 mm / 0.08°. These look like bumps on the
  table, not a moved rig.
