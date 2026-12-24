# Learning path: understand AetherTwin well enough to defend it

Six short lessons, in order. Each has the idea in plain words, an example you work by hand, where it lives in the code,
one experiment, three viva questions with short answers, and one thing to change after you have predicted the result.

| # | Lesson | About | It answers |
|---|---|---|---|
| 1 | [Poses and frames](01-poses-and-frames.md) | 30 min | Where is this point, and according to whom? |
| 2 | [Deskew: undoing motion within a sweep](02-deskew.md) | 40 min | Why does a straight wall come out bent? |
| 3 | [Matching scans (ICP), and when it lies](03-scan-matching-icp.md) | 50 min | How does the rig know where it stands? |
| 4 | [Occupancy, and what "unseen" means](04-occupancy-and-unseen.md) | 45 min | What may a robot assume about a place? |
| 5 | [Tracking people](05-tracking-people.md) | 45 min | Is this the same person as a moment ago? |
| 6 | [Measuring honestly](06-measuring-honestly.md) | 60 min | Why should anyone believe a number? |

The times are estimates for reading, doing the hand example and running the experiment.

## Know first

- Vectors and matrices: multiplying, transposing, rotating a point in 2D.
- Python and NumPy, enough to read a function.
- Basic probability: mean, variance, standard deviation.
- What the project is: read [`docs/CASE_STUDY.md`](../CASE_STUDY.md) once. For the picture-level story of each stage
  use the explainer ([text](../../web/src/explainer/content.ts), or the
  [public page](https://aethertwin-showcase.vercel.app/explainer)). These lessons do not repeat it.

No robot, sensor or GPU is needed.

## Running the experiments

From the repository folder, with the project's Python environment (see [`README.md`](../../README.md)). On Windows,
write `.venv\Scripts\python.exe` where the lessons write `python`.

```sh
python tools/learn/poses.py
```

Each experiment uses the project's own functions on small **synthetic** data (made by a program, not measured), gives
the same output every time, and is built to run in under a minute with under 500 MB of memory. A test holds the lessons
to the code: `tests/test_learning_path.py` runs every experiment, compares each output block in the lessons with what
the script prints, and checks that every file and function named here exists.

## Rules for the viva

1. Say what a number measures and on what data before you say the number.
2. "Synthetic", "recorded" and "live on the rig" are three different things. Never let one pass for another.
3. "I do not know, and this is how I would find out" is a good answer.
4. Bring up the limits yourself. [`docs/CASE_STUDY.md`](../CASE_STUDY.md), section 4, lists them.
