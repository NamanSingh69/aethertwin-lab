# 4. Occupancy, and what "unseen" means

## The idea

The room is cut into small cubes (**voxels**). Each holds one number: how strongly the evidence says it is solid. A beam
that **ends** in a voxel raises it. A beam that **passes through** lowers it. The number is a **log-odds**:
`ln(p / (1 - p))`, where p is the probability of "solid". Zero means fifty-fifty. Adding log-odds is how independent
pieces of evidence combine.

A voxel can be in four states: occupied, free, seen but undecided, and **never observed**. The last one is not "empty".
The LiDAR cannot see behind a box, and a robot must not drive there because nothing was detected.

Two more rules keep the map current. The value is **clamped** (it cannot grow past 4 or below -4), so old certainty can
be overturned. It **decays** towards zero with time, so what was seen long ago counts for less.

The explainer's [mapping chapter and log-odds lab](../../web/src/explainer/content.ts) show this interactively. It uses
the decay of the shipped configuration ([`config/system_config.yaml`](../../config/system_config.yaml)), **0.98** per
0.1 s for the live map, with 0.18 m voxels. The class default, used when nothing is configured, is 0.96.

## Worked example by hand

One voxel. A hit adds 0.85 (that alone means p = 0.70). A pass takes away 0.4. Each 0.1 s the old value is multiplied
by 0.98. A voxel counts as occupied above 0.4 and free below -0.2.

```
hit                        0.85                    occupied
pass:  0.85  * 0.98 - 0.4 = 0.433                  still occupied
pass:  0.433 * 0.98 - 0.4 = 0.024                  undecided
pass:  0.024 * 0.98 - 0.4 = -0.376                 free
```

It takes three looks through a place to change the map's mind about one hit.

## Where it lives in the code

- `slam_and_twin/log_odds_octomap.py::traverse_voxels`: which voxels one beam crosses (the Amanatides-Woo walk).
- `slam_and_twin/log_odds_octomap.py::SparseMultiReturnVoxelMap.voxelize_and_update`: adds one cloud of evidence.
- `slam_and_twin/log_odds_octomap.py::SparseMultiReturnVoxelMap.query`: with `return_known` it also says whether the
  voxel was ever observed. An unknown voxel and an undecided one can both read 0.
- `tracking_and_navigation/safe_corridor_planner.py::PlannerGrid.from_voxel_map`: a planning cell is free only if every
  voxel in it is observed and free. Unknown blocks.
- `slam_and_twin/change_report.py::change_report`: what appeared, disappeared or moved between two scans.
- `core/pipeline.py::LabPipeline`: builds the live map with a `max_age` of 30 s.

## Experiment

```sh
python tools/learn/occupancy.py
```

```text
  a beam stops here    value +0.850  occupied
  one beam passes      value +0.433  occupied
  a second passes      value +0.024  undecided
  a third passes       value -0.376  free
    #......#????????????
    #.S....#????????????
  behind the box: known=False, value +0.000. The planner may stand there: False; in front of the box: True
  after 3.5 s if one beam crossed it, after 14.9 s if 40 did.
  same view          disappeared 1, appeared 0, share of the old surface not seen again 0.003
  screen in the way  disappeared 0, appeared 1, share of the old surface not seen again 0.303
```

Look at the drawing your run prints: the box casts a fan of `?` behind it. In the last two lines the same box is gone
both times. It is reported as gone only when later beams went **through** where it used to be. With a screen in the way,
the report says it could not look, not that the box disappeared.

## Viva questions

### Q1. What is the difference between "free" and "unknown", and who cares?

Free means beams have passed through the place recently. Unknown means no beam has reported on it. The planner treats
unknown as blocked. Mixing the two would let a robot drive into the shadow of a table.

### Q2. Why clamp and decay the value?

Without a clamp, a long look at a chair would pile up certainty that takes many beams to undo after it moved. Decay lets the
live map forget what it is no longer confirming. The stored twin of the room does not decay: it is loaded with a decay
of 1 (`core/pipeline.py`).

### Q3 (weakness). What does your map get wrong about a real, changing room?

The planner starts from the stored twin's grid. The live map can only add obstacles to it, and open cells the twin never
saw while it currently sees them free (`core/pipeline.py`). So a chair carried away stays blocked, a cell the twin knew
as free stays free even when nothing has looked at it lately, and a newly opened cell closes again about 3.5 s after the
last single beam crossed it. A 0.18 m voxel cannot show thin things well. The change report needs two scans aligned to a
few centimetres. On synthetic rooms it finds what changed; on three real recordings in which nothing changed, each from one
spot, it listed no false change ([`reports/change_report/README.md`](../../reports/change_report/README.md)). That it finds
real moved furniture has not been shown.

## Change one thing and predict

Use the class default decay, 0.96, instead of 0.98. **Before you run it:** after how many passes is the voxel free, and
how long does "free" now last without a new look?

<details><summary>Check your prediction</summary>

Still the third pass, but only just undecided after the second. The memory is about half as long.

```sh
python tools/learn/occupancy.py --decay 0.96
```

```text
  one beam passes      value +0.416  occupied
  a second passes      value -0.001  undecided
  a third passes       value -0.401  free
  after 1.7 s if one beam crossed it, after 7.4 s if 40 did.
```

</details>
