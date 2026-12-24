# 6. Measuring honestly

## The idea

A number is evidence only if it could have come out the other way. Five habits:

- **Public and held-out.** Choose a setting on some data (public seeds; a **seed** fixes what a random generator makes).
  Score it once on data you never looked at (held-out seeds). The first score is flattering, because you picked the
  setting that liked that data.
- **Not on what you built from.** Testing against the data a thing was made from is **in-sample**. It can be perfect by
  construction.
- **Baseline.** Compare with what you already had, on the same data, pair by pair.
- **Noise.** Run the same thing on different data. A gain smaller than that spread is not shown.
- **Synthetic is not real.** A generated room answers the question its author built into it.

The explainer lists [what is proven and what is not](../../web/src/explainer/content.ts).

The experiment tunes `tau0`, the distance a return must be from the twin before it counts as something new. The score is
**F1**: twice the correct alarms, divided by all alarms plus all returns that should have raised one.

## Worked example by hand

A new object returns 100 points. A filter flags 120 points, 90 of them on the object.

```
F1 = 2 * 90 / (120 + 100) = 0.818
```

Now choosing. Settings A and B are truly equal, and a room's score scatters by 0.1 around the truth. On two rooms A
averages 0.84 and B 0.80. Picking A and reporting 0.84 reports the luck as well as the setting. The next rooms give A
the same as B.

## Where it lives in the code

- `slam_and_twin/spatial_diff_engine.py::SpatialDiffEngine.foreground_mask`: the filter being tuned.
- `tools/mot_scoring.py::score`: tracking scores against known truth.
- `tools/tracking_trials.py::summarise`: pools runs and reports the smallest, middle and largest per run.
- `tools/relocalization_trials.py::make_room`: the synthetic rooms. Its file says which seeds were used for tuning and
  which may be reported.

## Experiment

```sh
python tools/learn/measuring.py
```

```text
  tau0 0.02              on the twin's own points   0.00%   on a fresh scan  25.35%
  tau0 0.14 (shipped)    on the twin's own points   0.00%   on a fresh scan   0.48%
  F1 from 0.545 to 0.988, mean 0.852, standard deviation 0.133
  mean gain over the shipped setting on the public rooms that chose it : +0.005
  mean gain of those same choices on the held-out rooms               : -0.036
  tau0   in the open   against a wall   open, off   wall, off
  0.10         0.782            0.641       0.645       0.427
  0.14         0.922            0.781       0.885       0.392
  0.18         0.975            0.024       0.967       0.283
  0.22         0.991            0.000       0.988       0.151
  best tau0: 0.22 for objects in the open, 0.14 for the cabinet against a wall
```

Read it in order:

1. On the twin's own points there are never false alarms, even at a threshold of 2 cm. That score means nothing.
2. The room alone moves the score between 0.55 and 0.99.
3. Choosing on two rooms promises a small gain and delivers a loss.
4. If the test scenes only had objects standing in the open, "larger is better" would look proven. A cabinet against a
   wall disappears completely at 0.22.

None of this says which `tau0` is right for the lab. It says how one would find out.

## Viva questions

### Q1. What is a held-out set, and why not tune on all the data?

Data kept back until the choice is made. A score on data used for choosing contains the luck of that data, so it is too
good. The project's trials do this: the tracker setting was chosen on seeds 1-9 and reported on seeds 200-209
([`reports/tracking/README.md`](../../reports/tracking/README.md)).

### Q2. You measured a gain. When do you believe it?

When it is larger than the run-to-run spread, against the old version on the same data, on data not used to choose it,
and on an idle machine for timing. One rehearsal's p95 of 776 ms is marked as not clean because the test suite was
running beside it ([`reports/rehearsal/README.md`](../../reports/rehearsal/README.md)). For empty-room false positives,
a twin built from the same recording gave 0.0 tracks a minute and a different recording gave 1.5
([`docs/aide2_tree.jsonl`](../aide2_tree.jsonl), entry C42).

### Q3 (weakness). Which of your results would you not defend as an accuracy?

All of them: nothing has been compared with independent ground truth on the real rig
([`docs/CASE_STUDY.md`](../CASE_STUDY.md), section 4). Tracking scores are synthetic, and so is every change the change
report has provably found; on real recordings it was only shown to stay quiet when nothing changed. ICP fitness is
agreement with our own twin. The speed-up from 381 to 240 ms compares a 30-minute rehearsal with a 10-minute one on
recorded data, so it is not like for like and is not live. What I can defend: what ran, for how long, and what was not
measured. What would change it: taped spans, a scored walk and a latency clip in the lab.

## Change one thing and predict

Choose on 8 public rooms instead of 2. **Before you run it:** what happens to the promised gain and to the held-out gain?

<details><summary>Check your prediction</summary>

With more rooms the luck averages out. All three choices stay with the shipped setting, so both gains are zero: an honest
"no improvement found".

```sh
python tools/learn/measuring.py --public 8
```

```text
  first choice: tau0 0.14
  mean gain over the shipped setting on the public rooms that chose it : +0.000
  mean gain of those same choices on the held-out rooms               : +0.000
```

Then try `--public 1`, choosing on a single room, and compare the two gains.

```sh
python tools/learn/measuring.py --public 1
```

```text
  first choice: tau0 0.18
  mean gain over the shipped setting on the public rooms that chose it : +0.029
  mean gain of those same choices on the held-out rooms               : -0.182
```

</details>
