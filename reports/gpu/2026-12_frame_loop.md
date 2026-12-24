# Frame loop of a parked, LiDAR-only run on the laptop (23 Dec 2026)

**Result.** On a replay of the rig recording, the time per frame fell from 150-238 ms to 69-78 ms (p50, four alternating
runs each, laptop busy). The 35 ms target is not reached. Nothing here was measured on the rig.

All figures: replay of `self_mask_parked` (recorded on the rig on 5 Nov 2026) against the twin `aethertwin_twin_static`,
RTX 4070 Laptop, other programs open. A replay has no transport, web server or browser. It is not a live run.

## Before and after

`4acf34f` against `5a43506`. 120 frames per run, the first 15 left out, with the service's scene-encoder
thread and a stand-in for the receiver. Each cell is the median of four runs; the range is the lowest and highest run.

| Stage, ms | p50 before (range) | p50 after (range) | p95 before | p95 after |
|---|---|---|---|---|
| Whole frame | 188 (150-238) | 75 (69-78) | 273 | 107 |
| Localization | 41 (28-54) | 8.6 (7.8-9.0) | 88 | 12 |
| Occupancy | 45 (36-64) | 15 (14-17) | 82 | 28 |
| Perception and tracking | 90 (81-110) | 50 (47-52) | 146 | 72 |

The laptop was busier in these runs than earlier in the day. In quieter runs the old code took 122-142 ms (the rig: 140 ms).
The noise is the range in the table: the highest run is 13 % above the lowest after, and 59 % before.

Inner stages with the GPU synchronised at every border, no encoder thread, quietest pair of three (p50, ms):

| Part | Before | After |
|---|---|---|
| Occupancy update | 39.0 | 11.4 |
| Occupancy query | 1.8 | 0.3 |
| Camera network | 23.1 | not run |
| Spatial indices | 10.1 | 7.8 |
| Eigen descriptors | 3.8 | 3.4 |
| Network forward pass | 17.3 | 22.4 |
| Deskew | 5.3 | 4.8 |

## What the numbers of 5 Nov were

- **Localization, 48 ms.** The work itself takes 5 to 6 ms. The rest was waiting for the Python interpreter lock, which the
  scene encoder held while it turned the previous frame into JSON value by value.
- **Maximum, 940 ms.** The first GPU frame: 938 of its 949 ms were in perception (CUDA and library start-up). The replay
  shows the same, 421 to 1,488 ms.
- **New since 5 Nov.** The start localization compares the parked pose with the whole twin, inside the fourth frame. That
  frame took 9 to 26 s here. It happens once, but it will be the maximum of the next run. `live.parked_cross_check: false`
  skips it and gives up a safety check, so it was left on.

## Kept

| Commit | Change | Gain |
|---|---|---|
| `16d7620` | Scene encoder works on arrays | frame p50 122-142 to 85-105 ms; localization 33-37 to 5-7 ms |
| `33cff58` | Occupancy evidence on arrays when all tiles are resident | update p50 26-35 to 8-10 ms on its own; frame p50 112-127 to 63-79 ms |
| `376d3db` | Camera network skipped when no return is painted | perception p50 86 to 52 ms, lower in 9 of 9 blocks |
| `376d3db` | GPU warmed up at start | first frame 421-1,488 to 89-243 ms over all runs |
| `5a43506` | Search in the previous frame on a side thread | perception p50 -7.0, -3.5 and -3.1 ms in three runs |

All are exact. Each has a verbatim copy of the old code as its test oracle, compared with array equality. On the CPU, 60 replayed
frames give the same digest before and after (`995f7d73189a`). GPU runs cannot be compared this way: they differ from run to
run with the same code.

The camera gain varies. Comparing whole runs it was 1 to 22 ms in four pairs (two more had an overloaded laptop and are left out), because the GPU clocks lower when it has less to do. Without the
camera network the forward pass itself takes longer (17 to 22 ms above).

The occupancy arrays use at most 32 MiB, beside the existing map budget. `map_storage` reports them as `cell_array_bytes`.

## Rejected

| Idea | Measured |
|---|---|
| Ray casting on the GPU | At most 3.3 ms to gain, before any transfer |
| Asking the twin for distances once per frame instead of twice | 1.1 ms at the stage; frame p50 92.8 against 94.3 ms, no gain |
| More `workers` in the neighbour search | 2.5 ms with 1, 2.2 with 2, 3.7 with 8 |
| Marking ray cells without the faster minimum and maximum | No gain on its own; kept once those were fixed |
| Math attention kernel (approximate) | -0.6 to -4.6 ms of about 24, largest difference 3.6e-6. Not built |
| Existing GPU keep-alive at 20 ms | Perception 44/53/83 against 60/36/45 ms: not conclusive |

One packed transfer per frame was not built or measured; the estimate was about 1 ms.

## Largest remaining cost

The network forward pass, 22 ms. The GPU sat at 435-510 MHz (P5 and P8) during most of the run, against 1,980 MHz at full
clock, where the same pass takes 5 to 6 ms. A "maximum performance" power setting should therefore save up to about 17 ms. With it,
about 45 to 55 ms per frame looks possible. That is an estimate. The remaining CPU work alone is about 36 ms, so 35 ms
needs more than a faster GPU.

## To re-measure on the rig

- p50, p95 and maximum of a 15-minute run, with the service and a browser open.
- The same with the GPU power setting on maximum performance.
- The time of the start localization.

## Reproduce

    git archive 4acf34f | tar -x -C <old>
    <.venv-gpu python> tools/frame_loop_bench.py --root <old or this checkout> --frames 120 --encoder --load --out run.json

Alternate the two roots. `--stages` adds the inner parts. For the digest: `--device cpu --threads 1 --frames 60`.
Tests: `tests/test_scene_encoder_exact.py`, `tests/test_tile_arrays_exact.py`, `tests/test_lidar_only_perception_work.py`,
`tests/test_temporal_index_thread.py`.
