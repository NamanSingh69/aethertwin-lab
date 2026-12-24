# 3. Matching scans (ICP), and when it lies

## The idea

The rig finds out where it stands by laying its new scan over a stored map (the **twin**) and nudging it until the two
agree. **ICP** (iterative closest point) does this in a loop:

1. For every new point, find the closest map point.
2. Find the small rotation and shift that brings the pairs together.
3. Move the scan and repeat until the change is tiny.

**Point-to-plane** ICP does not pull a point towards its partner. It pulls it towards the flat surface through the
partner, along the surface's **normal** (the direction straight out of it). Sliding along the surface costs nothing.
That is fast and accurate, and it is also the trap: if every surface you see is parallel to one direction, nothing says
how far along that direction you are.

Two quality numbers come back. **Fitness** is the share of points that found a partner close enough. **RMSE** (root mean
square error) is the typical distance left over. Both say how well the pairs agree. Neither says the pose is right.

The explainer has no chapter on ICP; [its text](../../web/src/explainer/content.ts) covers the stages around it.

## Worked example by hand

The true shift of a scan is unknown. Each pair gives one equation: `normal . shift = distance left to the surface`.

In a corner, one wall has normal (1, 0) and the other (0, 1). A point on the first is 0.2 m off its wall, a point on the
second 0.1 m:

```
(1, 0) . (dx, dy) = -0.2    so dx = -0.2
(0, 1) . (dx, dy) = -0.1    so dy = -0.1
```

In a corridor both walls have normal (0, 1). Both equations read `dy = -0.1`. No equation contains dx. Every value of dx
fits equally well, with the same RMSE. ICP will return one of them without complaint.

## Where it lives in the code

- `slam_and_twin/icp_pose_graph.py::covariance_normals`: the normal at each point, from its neighbours.
- `slam_and_twin/icp_pose_graph.py::prepare_reference`: keeps only points on reasonably flat patches.
- `slam_and_twin/icp_pose_graph.py::point_to_plane_icp`: the loop. It also returns the **information matrix**: how
  firmly each of the six directions of motion is held.
- `slam_and_twin/icp_pose_graph.py::ICPPoseGraph.add_scan`: matches each scan to the last one and to the map, and
  refuses on poor fitness, RMSE, rank or too large a correction.
- `slam_and_twin/global_relocalization.py::parked_fits` and `slam_and_twin/global_relocalization.py::parked_decision`:
  the parked start. ICP from many starting places, then refusal if two different answers fit about equally.

## Experiment

```sh
python tools/learn/icp.py
```

```text
                            corner  corridor
  error along x, m           0.001     0.204
  error across, m            0.001     0.000
  fitness                    1.000     1.000
  RMSE, m                   0.0063    0.0051
  information rank               6         6
  weakest/strongest         0.5023    0.0001
  ICPPoseGraph.add_scan against the corridor map: accepted, 0.195 m from the truth
  the parked-start check on the same scan (parked_fits, parked_decision): refused
    ambiguous: two poses 0.50 m apart explain the scan almost equally (1.00 and 1.00)
```

In the corridor the answer is 20 cm wrong while fitness is perfect and RMSE is even smaller than in the corner. The one
number that gives it away is the weakest/strongest ratio: the direction along the corridor is held ten-thousandths as firmly as
the best one.

## Viva questions

### Q1. Why point-to-plane and not point-to-point?

A LiDAR almost never hits the same spot twice, so the closest map point is a neighbour on the same surface, not the same
point. Point-to-plane only asks the new point to lie on that surface, which is the true condition. Point-to-point would
drag it towards an arbitrary sample.

### Q2. Your live run had fitness 0.985 and RMSE 3.4 cm. Is that your accuracy?

No. It is how well the live scan agrees with our own twin
([`reports/lab/README.md`](../../reports/lab/README.md)). If the twin is wrong, or the pose slid along something flat or
matched a look-alike place, the agreement can still be good. On 5 November a push looked as if it had ended 0.38 m from
its start; that was a false match with a look-alike place (same file). Accuracy needs a truth measured another way, such
as taped marks.

### Q3 (weakness). Does your code notice when ICP has nothing to hold on to?

Not on the moving path. When `add_scan` has a stored map it refuses if the information matrix has rank below 6, but
with a little noise every direction gets a tiny non-zero value, so the rank stays 6. The experiment shows it accepting
a pose 19.5 cm wrong. That map check is what moving live localisation uses. The commissioning build uses the same class
without a stored map, so it matches scan to scan and refuses only on very low fitness; since 24 December it at least warns
when one direction holds less than 3 % of the evidence (a limit chosen on synthetic rooms, `weak_direction_line`). A parked live run is safer: the
parked start compares rival answers and refuses a tie. The next step is to choose that limit on real recordings, use it on
the moving path too, and report "not known" along the weak direction instead of a number.

## Change one thing and predict

Put a doorframe-like pillar across part of the corridor. **Before you run it:** what happens to the error along x, to
the weakest/strongest ratio and to the rank?

<details><summary>Check your prediction</summary>

The pillar's faces have normals along x, so one equation now contains dx. The error goes away and the weak direction is
held again, though still far less firmly than across the corridor. The rank was 6 before and is 6 after, which is why it
is useless as a warning here.

```sh
python tools/learn/icp.py --pillar
```

```text
  error along x, m           0.001     0.001
  information rank               6         6
  weakest/strongest         0.5023    0.0471
  ICPPoseGraph.add_scan against the corridor map: accepted, 0.001 m from the truth
```

</details>
