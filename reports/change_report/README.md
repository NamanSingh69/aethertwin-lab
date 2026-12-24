# Change report: what was measured

Tool: `tools/change_report.py` (two scans in, `change_report.json` and a printable `change_report.html` out).
Method: `slam_and_twin/change_report.py`. Trials: `tools/change_trials.py`. Measured on 24 December 2026.

**In one sentence:** on real recordings where nothing changed it raised no false alarm, but all of them are from single
parked viewpoints; that it finds real moved furniture has not been shown yet, because no recording with written-down changes exists.

## How to use it

    python tools/change_report.py <earlier twin> <later twin> --output reports/my_change
    python tools/change_report.py <earlier twin> <parked recording> --output reports/my_change

Open `change_report.html` and print it if needed. "REFUSED" (exit code 2) means the scans could not be laid on each other
safely; no change is listed then, and that does not mean nothing changed. The output folder may not lie inside either scan, and
a missing or damaged file is named in one sentence. New in `change_report.json`: `map_revision` (the revision of the earlier
twin, as the studio computes it), `later_unseen_share` and `later_unseen` (later surface in places the earlier scan never saw),
and in `alignment` the entries `bend`, `places_checked` and `places_not_checked`.

## Real recordings, nothing changed (false alarms)

Parts of one recording compared with each other, in both directions. The recordings stay outside git.

| Recording | Parts | Comparisons | False changes |
|---|---|---|---|
| `self_mask_parked` (empty lab, rig on the floor) | 4 parts of 30 s | 12 | 0 |
| `wifi_stationary_60s` (bench, one person sitting there) | 2 halves | 2 | 0 |
| `wifi_stationary_600s`, from 40 % on (bench, after the person had left) | 6 parts of 60 s | 30 | 0 |

The first row was repeated with the checks for bent scans in place: 12 comparisons, 0 false changes, none refused. A parked
recording is not checked for a bend, only for having stood still. The other two rows are from before those checks.

The parts of one recording share the same viewpoint, so these are not 44 independent rooms: they are 12 pieces of three
recordings from two places. Before the fix below, the 60 s recording gave 1 false change between its halves, and neighbouring
fifths of the 600 s recording listed up to 8 pieces of a person who had only moved about during the scan.

## Real recordings from different times

Nobody wrote down what changed, so nothing here is a score. The camera shows part of what happened.

| Earlier -> later | Alignment | Reported | What is known |
|---|---|---|---|
| `wifi_stationary_600s` 0-25 % -> 40-100 % | 0.2 cm, see-through 11 % | 2 gone | A person beside the rig in the camera image has left: matches one. The other lies behind the camera |
| `self_mask_parked` -> first 7 s of `commissioning_scan`, 19 min later | 2.2 cm, 0.2 deg | 1 appeared, 2 gone, 1 moved | A person now sits front left in the camera image: matches the one that appeared. The other three cannot be checked |
| lab twin (5 Nov) -> the same 7 s | 4 deg between the two up directions | 2 appeared, 3 gone | The same places as in the row above; the move is listed as one gone and one appeared |
| `wifi_stationary_60s` -> `wifi_stationary_600s` 40-100 % | 0.6 cm | 1 appeared, 2 gone | The person has left: matches one of the two gone. The rest cannot be checked |
| bench twin -> the same | as above | the same three | A twin and its own recording give the same answer |
| lab twin -> either bench scan | **refused**, ambiguous | nothing | Different places; whether they overlap is not known |

The 4 degrees come from the lab twin: its build could not use gravity and assumed the scanner was level. The IMU of its own
recording puts gravity 4.25 degrees off. The build command now warns about this.

## What one viewpoint can and cannot show

`--drawn-in` shortens the returns of a real recording as if a box (0.3-0.6 m wide, 0.4-0.9 m high) stood in the room. Rays,
noise and furniture are real, the box is computed. `self_mask_parked`, halves, 50 boxes with at least half of the rays
aimed at them unobstructed:

| Distance | Boxes | Found as new | Found as gone |
|---|---|---|---|
| up to 2 m | 6 | 6 | 6 |
| 2-5 m | 32 | 28 | 28 |
| 5-7 m | 12 | 2 | 2 |

No false change in the 100 comparisons. What decides is how many returns land on the box (of about 370,000 used per half):
all 34 with at least 100 were found, 2 of the 16 with fewer.

- **It can** show that something in clear view, within about 5 m, came or went.
- **It cannot** show anything behind furniture, and it does not say so for places that were hidden in both scans: the unseen
  share only counts surfaces the earlier scan had seen.
- **It cannot** be relied on beyond about 5 m. Low objects far away get few returns from an upright LiDAR 9 cm above the floor.
- Halves of one recording test sensor noise, not a rig that was put back a little differently, and not a moving scan.

## SYNTHETIC rooms

Eight viewpoints per scan; one box removed, one added, one moved (four places per room), and the same rooms unchanged. Seeds
400-429 were used for choosing thresholds, seeds 445-459 only for this table.

| Second scan off by | Places found | False, changed rooms | False, 15 unchanged rooms |
|---|---|---|---|
| 0 cm | 60 of 60 | 0 | 0 |
| 5 cm | 60 of 60 | 2 | 2 |
| 10 cm | 60 of 60 | 2 | 4 |
| aligned by the tool itself, every pose off by 2 cm / 0.3 deg | 60 of 60 | 0 | 0 |

In the last row the tool never refused; its alignment error was 1.8 cm in the median and 4.5 cm at worst. This table is from
before the checks for bent scans; the next section has the tool as it is now.

Rooms that look the same turned around (10 rooms, seeds 445-454, changed and unchanged): 17 of 20 pairs refused, 3 aligned rightly within
3.3 cm. A refusal is the right answer there unless the clutter tells the two ends apart. With the tool as it is now, rooms 480-489: 7 of
20 refused, 13 aligned rightly within 3.8 cm. It looks at more places of a scan now, so it finds more often what tells the ends apart.

**Scans from opposite ends of a room show changes that are not there.** Unchanged rooms 480-489, the earlier scan from the one end and
the later from the other: none was laid down wrong (worst 4.8 cm; 8 of 10 look-alike rooms refused), but 6 of 10 ordinary rooms listed
1 or 2 false changes, and the 2 look-alike rooms that were accepted 1 and 4. The tool before the bend checks gives
the same result in all 10 ordinary rooms. Scan both times from about the same places; the page now says so. The script for this check
is not in the repository either.

## Bent scans (SYNTHETIC)

A path that drifts while the room is scanned gives a bent twin: part of it stands beside where it belongs, and walls look like
changes. The last places of one scan were laid down off by a fixed amount. Eight places per scan, 20 rooms per row, one box
removed, one added, one moved; every pose also has the 2 cm / 0.3 deg error of above.

| Second scan | Refused | Places found, accepted scans | Accepted with a false change | False changes |
|---|---|---|---|---|
| straight, changed rooms | 0 of 20 | 80 of 80 | 1 | 1 |
| straight, the same rooms unchanged | 0 of 20 | - | 2 | 2 |
| last 4 of 8 places off by 0.05 m / 0.5 deg | 1 of 20 | 76 of 76 | 4 | 4 |
| last 4 of 8, 0.1 m / 1 deg | 12 of 20 | 32 of 32 | 2 | 2 |
| last 4 of 8, 0.2 m / 2 deg | 20 of 20 | - | 0 | 0 |
| the same bend in the earlier scan | 20 of 20 | - | 0 | 0 |
| last 3 of 8, 0.3 m / 3 deg | 20 of 20 | - | 0 | 0 |
| last 3 of 6, 0.6 m / 5 deg | 20 of 20 | - | 0 | 0 |
| last 4 of 8, growing to 0.3 m / 3 deg | 20 of 20 | - | 0 | 0 |
| straight, and going on through a door into a new part | 1 of 20 | 65 of 76 | 1 | 1 |
| the same, the 4 places behind the door off by 0.3 m / 3 deg | 19 of 20 | 3 of 4 | 1 | 3 |

Every change on the accepted lists was checked against the true ones; nothing that was accepted lay more than 9 cm off. Straight
scans give a small false change now and then: 3 of these 40 runs, and 4 of 40 unchanged rooms when rooms 460-479 are counted too. The
table above shows none only because its rooms were few. Rooms 474 and 478 do the same with the tool as it was before the checks.

The tool before these checks (`491bf06`), on rooms 480-485 only: last 3 of 8 places off by 0.3 m / 3 deg, 1 of 6 accepted with 13 false
changes; last 3 of 6 off by 0.6 m / 5 deg, 2 of 6 accepted with 36. Now all are refused.

How it tells: the places of ONE scan are laid on each other. Both saw the same room, so a changed room cannot make them disagree;
a drifted path does. The limit is 0.17 m or 2 degrees: straight scans of the tuning rooms read up to 0.14 m / 1.6 degrees, so the
limit cannot be much tighter. One simulated moving recording built with the hotspot build profile (SYNTHETIC, whole pipeline)
was refused at 0.20 m; its path really is 0.22 m off, and with the true poses the check reads 0.04 m.

That bend is explained since 24 December: the builder joins each scan only to its last 32, so on the way back it never uses the
places it saw at the start, and small errors add up. `slam_and_twin/path_refine.py` now registers places far apart in time to each
other and settles the whole path (on in the hotspot build profile). The same recording then ends 1 cm from the truth instead of 20,
at most 6 cm off on the way, and passes the check (SYNTHETIC).

Rooms 460-479 were meant for this table. The first run on them showed two faults with later scans that go on through a door:
straight ones were called bent (the two faces of a wall were laid on each other), and room 466 was laid down 4.3 m wrong with 5 false
changes. The first run also accepted one bent scan behind a door with 4 false changes. The two faults were corrected, so the table
comes from rooms 480-499, which nothing was tuned on.

**What still slips through**

- Bends of about 0.1 m and less. They cannot be told from ordinary errors, and now and then make a false change (see the rows).
- Scans taken from opposite ends of the room: false changes in more than half of the rooms (see above).
- A bend in a part of the scan that shares no view with the rest (behind a door). It is only refused when it contradicts empty space
  seen earlier; a bend there and a real change can look exactly the same, and no tuning changes that. The page says how many places
  could not be checked.

An object pushed straight away from a single viewpoint stands in its own old shadow. It is listed as gone, and the new surface is
listed under `later_unseen`, not as a change: nobody can say it was not there before.

## Room survey on bent maps and odd rooms (SYNTHETIC)

`tools/room_survey.py`, trials `tools/room_survey_trials.py`, 20 rooms per row, seeds 520-539, tuned below 520. "No size" and
"no area" count the rooms where the tool said "not known"; the errors are the largest among the others.

| Room and scan | No size | No area | Largest size error | Largest area error | True size inside the stated +/- |
|---|---|---|---|---|---|
| straight, 1 place | 3 of 20 | 7 of 20 | 0.1 cm | 0.01 m2 | all |
| straight, 4 places | 0 | 1 | 2.3 cm | 0.12 m2 | all |
| the same, a twin without the frames | 2 | 3 | 2.3 cm | 0.12 m2 | all |
| rows of cupboards along the walls, 1 place | 12 | 15 | 0.4 cm | 0.04 m2 | all |
| rows of cupboards, 4 places | 1 | 2 | 2.7 cm | 0.25 m2 | all |
| rows of cupboards, 4 places, without the frames | 20 | 20 | - | - | - |
| four corners cut off by 0.8 m, 1 place | 6 | 20 | 0.3 cm | - | all |
| four corners cut off by 0.8 m, 4 places | 0 | 20 | 2.2 cm | - | all |
| 2 of 4 places off by 0.05 m / 0.5 deg | 5 | 6 | **6.3 cm** | **0.66 m2** | not in 2 of 15 widths and 2 of 14 areas |
| 2 of 4, 0.1 m / 1 deg | 19 | 20 | 2.0 cm | - | all (1 room) |
| 2 of 4, 0.2 m / 1.5 deg | 20 | 20 | - | - | - |
| 2 of 4, 0.3 m / 2 deg, also without the frames | 20 | 20 | - | - | - |
| 2 of 4, 0.5 m / 3 deg | 20 | 20 | - | - | - |
| 4 of 8, growing to 0.3 m / 2 deg | 20 | 20 | - | - | - |

In this table every place has a pose error of 1.2 cm / 0.2 deg (sigma per axis). That is smaller than the 2 cm / 0.3 deg of the change
report trials, and it matters: with the larger error the survey also calls some straight maps bent. Measured on 80 further scans (rooms
540-559, after the limits were fixed; rows in `survey_pose_noise.jsonl`):

| Straight map, 20 rooms | Pose error of each place | No size | Largest size error | Size inside the +/- |
|---|---|---|---|---|
| 4 places | 1.2 cm / 0.2 deg | 0 | 3.2 cm | all |
| 8 places | 1.2 cm / 0.2 deg | 0 | 1.9 cm | all |
| 4 places | 2 cm / 0.3 deg | 2 | 4.5 cm | not in 1 of 18 widths |
| 8 places | 2 cm / 0.3 deg | **6** | 4.2 cm | not in 1 of 20 ceiling heights |

The limit stays: a refusal costs another scan, a wrong size may not be noticed. How large the error of a real moving scan is, is not known.

The rows behind the table above and the bent-scan table were not kept; the seeds and `tools/change_trials.py --full` or
`tools/room_survey_trials.py` give them again.

Before the fix the outermost copy of a doubled wall was taken for the wall (room 500, two of four places off by 0.3 m / 2 deg: width
7.64 +/- 0.04 m, true 7.34 m). Now parts of the recording are laid on each other as above, with a limit of 0.10 m or 1.5 degrees.
The survey before the fix (`491bf06`), rooms 520-529, four places:

| 2 of 4 places off by | Rooms given a size | Length wrong beyond its +/- | Largest size error |
|---|---|---|---|
| 0.1 m / 1 deg | 7 of 10 | 4 | 14 cm |
| 0.3 m / 2 deg | 8 of 10 | 8 | 34 cm |
| 0.5 m / 3 deg | 9 of 10 | 9 | 56 cm |

With four corners cut off by 0.8 m it gave all 10 rooms an area, 1.2 m2 too large in the median, never inside the stated +/-.

- A smaller bend passes, and the +/- does not cover it.
- A twin that does not keep what each place saw can only be searched for a second full-height surface inside a wall. A row of cupboards
  up to the ceiling looks the same there, so such rooms are refused. With the frames kept they are not.
- Corners cut off by less than about 0.5 m can go unnoticed and are counted as floor; the page says so.

## False alarms: causes and fixes

1. **Somebody moving during a scan** was listed as several small changes. A scan is now cut into looks; what most looks of
   its own scan saw empty was only passing. Somebody who sits still for most of a scan is still listed like furniture.
2. **Rays that run along a surface** counted as having gone through it. This made thin slivers in unchanged synthetic rooms
   (3 in 10 rooms at 0 cm, 12 in 10 at 10 cm; none and 1 after the fix). A quarter of a group must now be crossed steeply.
3. **A look-alike pose.** In a room that looks the same turned around, two scans from opposite ends were laid down 180 degrees
   wrong with a better match than the right pose, since the earlier scan had covered that side better. One ordinary room
   went 6.7 m wrong the same way. Poses are now also compared by what contradicts them. Scans from opposite ends, seeds
   445-454: all 10 symmetric rooms refused (5 would have been accepted 2.8 to 8.2 m wrong), 9 of 10 ordinary rooms aligned within
   6.3 cm, 1 refused, none laid down wrong. The script for this check is not in the repository; `tools/change_trials.py` holds the rest.

## Not proven

- That real moved furniture is found, and how exactly: needs the taped test in `docs/LAB_DAY.md` ("Truth for the change report").
- Two real twins from moving scans. Only synthetic ones were compared; a real moving scan can bend by more than 10 cm. The
  checks above should then refuse, but neither they nor their limits were tried on a real moving scan, and a good one may be refused.
- Any other room, LiDAR height or LiDAR.
