# Calibration board from cardboard (no foam board)

**Every number here is SIMULATED.** No carton has been cut and neither sensor has seen one. The simulator is the one of the
foam board (`tests/hole_board_synth.py`), extended with ragged hole edges, a bent board and a brown face.

## Recommendation

Cardboard **800 x 640 mm**, `--preset carton`: four holes of **80 mm radius** at x +/-160, y +/-120 mm from the board
centre, four **120 mm** markers on 140 mm white squares at x +/-325, y +/-245 mm. Ruler check: marker centre to the
nearest hole centre **207 mm** (165 across, 125 down). Stand it on a low box, **1.2 to 2.2 m** from the camera, and use
the left and right edges of the picture. How to make it: [`docs/HARDWARE_SETUP.md`](../../docs/HARDWARE_SETUP.md) 7b.

Why this one: in the simulation it was accepted with every cardboard fault at once, its pose sets spread 0.30-0.31 m
against the 0.2 m the calibration asks for, and its markers are still read at 2.2 m. A 600 x 480 mm board was also
accepted, but with less room: spread 0.23-0.25 m, and its 90 mm markers were not read at 2.6 m. It has no preset.
If one flat piece of 1000 x 800 mm can be had, the foam board's own layout cut from it (no preset) passed too.

## Calibration trials

One trial is a session of 14 poses through the same detection, two passes and acceptance gates as
`tools/calibrate_rig.py`, at their default limits; no limit was changed. Errors are against the simulated camera pose, over
accepted sessions only. **Two trials per board** (one where marked), so the differences between rows are noise; the table
shows that nothing here broke, not which board is most accurate.

| board | accepted | poses used | position error mm, median / max | angle error deg, median / max |
|---|---|---|---|---|
| foam board layout, 1000 x 800, holes 100 | 2/2 | 26/28 | 4.4 / 5.8 | 0.10 / 0.11 |
| 800 x 640, holes 80, markers 120 | 2/2 | 27/28 | 4.4 / 7.7 | 0.11 / 0.13 |
| 600 x 480, holes 60, markers 90 | 2/2 | 27/28 | 4.6 / 6.6 | 0.17 / 0.17 |
| 1000 x 800, holes radius 80 | 2/2 | 27/28 | 6.5 / 9.3 | 0.15 / 0.17 |
| 1000 x 800, holes radius 60 | 2/2 | 27/28 | 6.6 / 6.9 | 0.16 / 0.19 |
| hole edges ragged, up to 3 mm | 2/2 | 27/28 | 6.4 / 10.4 | 0.19 / 0.25 |
| hole edges ragged, up to 6 mm | 2/2 | 25/28 | 6.1 / 6.8 | 0.11 / 0.14 |
| board bent 5 mm | 2/2 | 27/28 | 4.4 / 5.5 | 0.12 / 0.12 |
| board bent 10 mm | 2/2 | 27/28 | 4.3 / 5.5 | 0.10 / 0.18 |
| brown face, weaker LiDAR return | 2/2 | 27/28 | 6.7 / 7.2 | 0.16 / 0.20 |
| every hole and marker 5 mm off, not measured | 2/2 | 27/28 | 6.4 / 11.2 | 0.18 / 0.20 |
| cardboard 1000 x 800 (3 mm ragged, 5 mm bent, brown) | 2/2 | 27/28 | 5.2 / 7.3 | 0.11 / 0.14 |
| **cardboard 800 x 640** (same faults) | **2/2** | 27/28 | 3.2 / 4.4 | 0.10 / 0.11 |
| cardboard 600 x 480 (same faults) | 2/2 | 27/28 | 2.5 / 4.1 | 0.11 / 0.14 |
| worst 1000 x 800 (6 mm ragged, 10 mm bent, brown), one trial | 1/1 | 13/14 | 5.7 | 0.16 |
| worst 800 x 640 (same faults) | 2/2 | 27/28 | 4.2 / 4.3 | 0.14 / 0.19 |

31 of 31 sessions with a usable board were accepted; none was over 15 mm or 0.5 degrees (largest 11.2 mm, 0.25 degrees).

**Mistakes, one trial each, all refused (nothing written):**

| mistake | what refused it |
|---|---|
| carton built, `--preset carton` forgotten | no pose accepted (too few LiDAR points where the big board would stand, or no hole pattern); the solver then asks which board it is |
| carton cut with 100 mm holes | no pose accepted: "the hole rim sits +23 mm from the declared radius" |
| one carton marker 15 mm out of place | marker placement gate |

**Marker placement on the carton, camera only** (`marker_carton.jsonl`; brown face, 0.85 px blur, normal light; three
sessions each): a correct board passed 3/3, one marker 10 mm out was refused 3/3, 15 mm out 3/3. As on the foam board,
the named marker is often not the moved one, and an offset common to all four markers cannot be seen by any gate: the
ruler check stays necessary.

**Stand farther left and right with a smaller board.** A smaller board can stand nearer, and its pose sets then cover less
floor. In a first pass that placed the smaller boards within +/-24 degrees (1.1-2.4 m and 0.9-1.8 m), the first session of
800 x 640 and of 600 x 480 were both refused on `fitted board positions spread m` although their errors were 6 mm (those
rows are not kept). The gate was not loosened. The trials above place them within +/-30 degrees, at 1.1-2.5 m (800 x 640)
and 0.9-2.0 m (600 x 480); the foam board layout stays at +/-24 degrees, 1.4-3.0 m.

**Marker reading distance** (camera only, 8 poses each, not kept as raw rows): 120 mm markers were read in 8/8 poses at
2.2 m, 7-8/8 at 2.6 m and 2-3/8 at 3.0 m; 90 mm markers on brown in 8/8 at 1.8 m, 6/8 at 2.2 m and 0/8 at 2.6 m.

## What the simulation assumes, and what was not covered

- Brown cardboard: 40 % of the returns from the face lost, range noise 1.5 cm, grey 115 instead of 195 in the picture.
  **The L2's real return from kraft cardboard has not been measured.**
- Bend: a smooth curve across the width only, either way, the same in every pose. Not covered: bend along the height,
  twist, curled corners, and a board that **changes shape between poses**.
- Ragged edges: each hole's radius varies every 10 degrees. Torn flutes and flaps hanging into a hole are not modelled.
- Thickness 10 mm, as the foam board. Low box only (board bottom 2-12 cm above the LiDAR); no chair, no dim room, no
  common marker offset, no hole radius error between 3 and 20 mm, nothing larger than a 10 mm bend or 6 mm raggedness.
- Two trials cannot give a rate. How often a good carton session is refused, or a wrong one accepted, is not known.

## Run it again

`results.jsonl` holds one row per trial (34 rows, about 24 minutes of simulation on the laptop, plus 3 for the marker rows).

```
python tests/hole_calibration_study.py boards --seeds 100 101 --out reports/calibration_board/results.jsonl
python tests/hole_calibration_study.py board-table reports/calibration_board/results.jsonl
python tests/hole_calibration_study.py marker --preset carton --blurs 0.85 --no-dark --shifts 0 10 15 --seeds 100 101 102 --out reports/calibration_board/marker_carton.jsonl
```

`boards` skips trials already in the file and starts none after `--budget` seconds, so repeat it until it reports none
left. The kept rows are seeds 100 and 101 (mistakes: seed 100; worst 1000 x 800: seed 100).
