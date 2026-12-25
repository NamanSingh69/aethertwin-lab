# The scores one by one

[`LAB_DAY.md`](LAB_DAY.md), "After the session", runs all of these with one command (`tools/score_session.py`). They are here for repeating a
single one. `<WALK_LINE>` and `<CROSS_LINE>` are the taped line ends `x1,y1,x2,y2` in twin metres.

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
