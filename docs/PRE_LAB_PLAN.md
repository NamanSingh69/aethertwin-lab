# Before the January lab session: what is left to do

Written 24 December 2026 for the session around 5 January 2027. The steps of the day itself are in [`LAB_DAY.md`](LAB_DAY.md); this file is
what makes that day easier. The one-page overview is [`START_HERE.md`](START_HERE.md). Everything already built is listed in `CLAUDE.md` and the [README](../README.md).
Set the status in the tables when something is done, with its commit.

**Rule for the last days:** from 3 January on, no change to the code that records, builds or runs live. Only fixes for faults found
from now on, each with a test.

## What can spoil the day

| Risk | What we know | Answer |
|---|---|---|
| The pushed scan is unusable | The only real push failed: the LiDAR went silent for 9.6 s, turns reached 109 degrees a second | Quick check in step 6; stop-and-scan; H4 |
| The map is bent and nobody notices | A simulated scan came out 0.22 m off. Since 24 December the build corrects the whole path and warns of a bend | The build says so: step 7 |
| Time runs out | The plan is 195 minutes with no slack; the build of a 600 s scan alone took about 20, now 13 LiDAR-only and 17 with the camera (the latter on a simulated scan) | The short day (steps 1, 2, 3, 4, 6, 9, 12: 102 minutes) |
| Calibration is refused | The four-hole board has only ever met simulated data | H2; monitor; then LiDAR-only |
| The laptop runs out of memory | It stopped two rehearsals on 23 December | The preflight of step 1 checks it: close other apps |
| Parts are missing | Nothing will be ordered. Only no LiDAR, no 12 V for it, or nothing to read it with ends the recording | [`BACKUP_PLAN.md`](BACKUP_PLAN.md), H1 |

## Software

Done: S1 to S12, all finished by 24 December ([list with commits](history/lab_day_checks_2026-12.md)). What stays open can only be shown at the lab.

(The hands-on preparations H1 to H6, such as parts, room and test prints, are not part of this copy.)

## Fallbacks for the day

Rule: **record first, compute later.** A good raw recording can be processed at home; a missed one means another trip.

| If this fails | Then | Then |
|---|---|---|
| Pushed scan | Slower, shorter loop | Stop-and-scan (step 6), then one parked recording as in November |
| Four-hole board | Monitor target | LiDAR-only, and one recording with board and camera for later |
| Printed mount | Present mount, rigid camera joint, witness line | - |
| Live start refused | Cart exactly on the mark, choose Live again | Skip the live run, record steps 9 and 12 |
| Wi-Fi drops | Laptop next to the cart, 5 GHz hotspot | Shorter recordings |
| Laptop build too slow or out of memory | Close every other app; 300 s scan | Build at home |
| Too little time | The cut list in `LAB_DAY.md` | Parked before/after pair, tape spans and the backup are kept |

Three cheap ideas that give truth without extra equipment:

- **Two cartons with measured sides** in the room: their size in the map shows its scale even if the long tape spans are cut.
- **Measure between the taped stops** of stop-and-scan (step 6): that is the true path, so the map can be scored without a tracking system.
- **One phone films the whole session**: it settles later what stood where and who walked when.
