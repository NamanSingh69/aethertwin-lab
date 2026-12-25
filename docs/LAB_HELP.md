# What the messages mean (steps 7 and 8 of the lab day)

Open this only when a line of the build or of the event list needs explaining. The steps are in [`LAB_DAY.md`](LAB_DAY.md).

## Step 7: the end of the build

**Gap check** (only if the scan in step 6 had a `gap:`): after each gap the builder searches every place the cart
could have walked to (1 m/s) for one that explains the next scan as well as the place it chose. It prints one
`GAP CHECK:` line per gap, and again as the last lines of the build. A good one reads `the join is clearly the best
match`, and how far the scan would still shift by itself: more than 0.10 m deserves a look at the map there. A warning looks like this (the numbers are an example):

```text
WARNING: GAP CHECK: 9.6 s capture gap before scan 42: the join is AMBIGUOUS: another place 1.40 m away (turned 0 deg) fits about as well (0.81 against 0.83). Check the map there against the room; preferably record again.
```

Instead of `AMBIGUOUS` it may say `DOES NOT MATCH` or `COULD NOT BE CHECKED`; the text after it says why. The build
still finishes and the pose is the one it would have chosen without the check. Also ask the report:

```powershell
(Get-Content $env:USERPROFILE\aethertwin_twin_jan27\reconstruction.json | ConvertFrom-Json).commissioning.gap_join_warning
```

`True`: a gap needs a look. `False`: every gap is clear. No output: there was no gap. On a warning, **record again**
(step 6 of the runbook, a new name such as `commissioning_jan27_2`) while the cart and people are in place. Only if that cannot be
done, keep the map after comparing it with the room where the gap was (doubled or shifted walls and desks) and with
the taped spans. A clear result is evidence, not proof: it was tested in simulated rooms only.

**Is the map bent?** The build first corrects the path wherever the cart saw the same place twice, and says so:
`Path correction: moved scans by up to 0.20 m / 1.9 deg (17 places seen again)`. More than about 0.5 m deserves a look at the map. Then it lays the
places of the finished map on each other. If they do not fit it ends with

```text
WARNING: this map is bent: places of the scan disagree by up to 0.31 m / 2.4 deg about where the same walls are (limit 0.17 m / 2 deg). Do not use it for the live run; record the scan again, slower and in a shorter loop.
```

Do that: record again (step 6), or stop and scan.
`NOTE: a bend could NOT be ruled out` means parts of the room see too little of each other to compare: look at the map where they meet.

**Two other warnings the build may end with:**

`WARNING: <n> scans ... could slide in one direction` means a long bare stretch: lengths along it are not reliable. Stand a few
boxes or chairs along the way (they stay put during the scan) and record again. If it says `could slide up or down`, too little ceiling was seen: heights
are not reliable; keep the space above the scanner clear.
If the build stops with `The position ran away at scan <n>`, the same thing went further: no map is written. Record again.

`WARNING: no floor was measured and gravity from the IMU was not used` means the map leans as much as the scanner did (the
5 November map leans about 4 degrees for this reason). Record again and stand still for the first 3 seconds.


## Step 8: finding the place in the map

**What the event list says.** Each line begins `[LOCALIZATION] start N:`. No such line and no warning means the first
attempt was accepted.

| Line says | Meaning | Do |
|---|---|---|
| `refused, <reason>` | written at the first refused attempt; the service goes on trying | leave the cart still and wait for an `accepted` or a `gave up` line (allow four minutes) |
| `gave up after 5 attempts, <reason>` | it has stopped trying | cart on the start mark, select **Live** again in the source selector. Furniture changed since mapping: new map (steps 6 and 7) |
| `accepted on attempt K.` | accepted after a refusal in the same start | the check by eye above |
| `accepted on attempt K, but a place N m away fits as well (the room looks alike there)` | the accepted pose may be the wrong one of the two | **stop until** R confirms the cart is on the start mark, facing the marked way |
| `accepted on attempt K, but not compared with the rest of the map (<reason>)` | the whole-room comparison could not run | the same: **stop until** R confirms it |

| The reason in a `refused` line says | Do |
|---|---|
| `outside the parked trust region` | the cart is more than 1 m or 20 degrees from where the scan ended (with `--until-seconds`: began): put it on the mark |
| `does not match the twin` | furniture moved, or the wrong twin: check `--twin`; if the room changed, repeat steps 6 and 7 |
| `ambiguous` or `another pose ... explains the scan` | the place looks like another: clear people, restore the room; if it stays, move the start mark, then repeat steps 6 and 7 |
| `budget exceeded` | the map near the cart is too dense to load: raise `mapping.localization_max_points` in `config/profiles/hotspot.yaml`, start the service again |
| `insufficient overlap` | check the L2 is streaming (`rig.py status`) and the mount did not move |
| anything else | select Live once more; then treat it as never accepted |

**After acceptance** a knock is **not** detected, because the re-check is off by default: select Live again after any
touch. Only if someone turned it on (`live.parked_recheck_seconds`; no profile does) can two more lines appear:

| Line says | Do |
|---|---|
| `check K: ... perhaps people or objects hide the room` | step away from the cart and wait; it recovers by itself and writes `the station is confirmed again`. Only if it does not: start mark, then Live again |
| `check K: the rig has moved since it was localized` | cart on the start mark, then Live again |
