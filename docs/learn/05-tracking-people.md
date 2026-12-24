# 5. Tracking people

## The idea

Each sweep gives **detections**: clusters of points that look like a person, with no memory. A **tracker** joins them
over time into **tracks**, one identity per person, with a velocity.

A **Kalman filter** keeps a guess and how unsure it is (the **variance**). It **predicts** where the person should be
now, which makes it less sure. Then a detection arrives and it **updates**: it moves part of the way towards the
detection. That part is the **gain**: near 1 when the guess is vague, near 0 when the detector is noisy.

With several people the tracker must also decide which detection belongs to which track (**association**). A detection
too far from a track, counted in standard deviations (the **gate**), is not allowed to match it. The **Hungarian
algorithm** then picks the pairing with the lowest total cost. A track that gets no detection for `max_age` seconds is
dropped. A detection that matches no track starts a new one.

The explainer's [tracking chapter](../../web/src/explainer/content.ts) gives the picture.

## Worked example by hand

A new track sits at x = 0. A detection has 0.08 m noise, so its variance is R = 0.0064. The speed is unknown (variance
1). After dt = 0.1 s the predicted position variance is the old one, plus what the unknown speed adds, plus a small
**process noise** (0.8 * dt^3 / 3) for the person changing speed:

```
P = 0.0064 + 0.1^2 * 1 + 0.8 * 0.1^3 / 3 = 0.016667
K = P / (P + R) = 0.016667 / 0.023067    = 0.7225
new x = 0 + K * (0.10 - 0)               = 0.072
```

This one-step example uses the constant-velocity model. The configured default is constant acceleration (nine numbers:
position, velocity, acceleration).

## Where it lives in the code

- `tracking_and_navigation/kalman_9dof_tracker.py::transition_and_noise`: how a state moves in dt, and how much doubt
  that adds.
- `tracking_and_navigation/kalman_9dof_tracker.py::KalmanMultiObjectTracker.update`: predict, gate, assign, correct.
- `tracking_and_navigation/kalman_9dof_tracker.py::join_person_parts`: joins legs and torso found as two people
  (only with `stable_people` on).
- `core/pipeline.py::detections_from_prediction`: turns labelled voxels that are not in the twin into detections.
- `tools/mot_scoring.py::score`: scores tracks against known true positions.

## Experiment

```sh
python tools/learn/tracking.py
```

```text
  by hand: gain 0.7225, new x = gain * 0.10 = 0.07225 m
  tracker: new x = 0.07225 m
  hidden 0.5 s: 1
  hidden 1.5 s: 2
  tracker as shipped       : 6
  with stable_people on    : 1
```

The last two lines are one walker, never hidden. The detected centre moves up and down with whichever part of the body
the beams hit, the gate expects 8 cm, and the tracker keeps deciding that this is someone new.

## Viva questions

### Q1. What happens in one Kalman step?

Predict: move the state forward with the motion model and increase the variance. Update: compare the detection with the
prediction and move towards it by the gain, which weighs the two variances. The variance shrinks. While a person is
hidden only the predict half runs, so doubt keeps growing.

### Q2. Why not give each detection to the nearest track?

Two people can have the same nearest track, and "nearest" in metres ignores how sure each track is. The gate measures
distance in standard deviations, the cost also uses box overlap and appearance, and the Hungarian algorithm chooses all
pairs together.

### Q3 (weakness). How good is your people tracking?

On synthetic walkers the tracker as shipped is poor at keeping identities. End to end, on held-out seeds
([`reports/tracking/README.md`](../../reports/tracking/README.md)), MOTA was 0.02 and IDF1 0.30, with 31.5 false tracks a
minute. With `stable_people` on they were 0.79, 0.64 and 4.3. (**MOTA** is 1 minus the misses, false positives and
identity switches per true position; **IDF1** is how much of the time each person keeps one identity.) The setting is
off by default, and neither version has been scored on a real walking person. Nothing re-identifies someone who was
hidden longer than a second.

## Change one thing and predict

Let a track live 2 s without a detection instead of 1. **Before you run it:** how many ids do the three cases use? What
might a longer life cost in a room with several people?

<details><summary>Check your prediction</summary>

The 1.5 s gap is now bridged. The height problem is a different one and does not move. The cost, which this one-walker
experiment cannot show: stale tracks linger where nobody is, are still given to the planner, and can capture the next
person who passes.

```sh
python tools/learn/tracking.py --max-age 2.0
```

```text
  hidden 0.5 s: 1
  hidden 1.5 s: 1
  tracker as shipped       : 6
  with stable_people on    : 1
```

</details>
