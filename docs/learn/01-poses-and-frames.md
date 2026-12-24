# 1. Poses and frames

## The idea

A **frame** is a point of view: an origin and three axes. The LiDAR has one, the camera has one, the room has one. The
same physical point has different numbers in each.

A **pose** says where one frame sits inside another: a rotation and a position. In code it is a 4x4 matrix. Write
`T_world_cart` for "the pose of the cart in the world". Applied to a point written in cart numbers, it gives the same
point in world numbers. Read chains from the inside out, and make the names meet:
`T_world_camera = T_world_cart @ T_cart_camera`.

**SE(3)** is the name for all such rigid poses in 3D (**SO(3)** is the rotations alone). A **twist** is six numbers,
three for turning and three for moving, both happening at a steady rate. The **exponential** turns a twist into a pose
and the **logarithm** goes back. This project orders a twist as `[rotation, translation]`; some books do the opposite.

The explainer has no chapter on frames; its [overview](../../web/src/explainer/content.ts) shows where they sit in the
pipeline.

## Worked example by hand

The cart stands at (2, 1) in the room, turned 90 degrees to the left. Something is 1 m straight ahead of it: (1, 0) in
cart numbers.

```
rotate by 90 degrees:  (x, y) -> (-y, x)      so (1, 0) -> (0, 1)
add the cart position: (0, 1) + (2, 1) = (2, 2)   in the room
```

Going back, subtract first, then rotate the other way: (2, 2) - (2, 1) = (0, 1), rotated by -90 degrees is (1, 0).

Now a twist: drive 1 m while turning 90 degrees. The path is a quarter circle of length 1, so its radius is
1 / (pi/2) = 0.637 m. You end at (0.637, 0.637), not at (1, 0).

## Where it lives in the code

- `core/se3_math.py::se3_exp` and `core/se3_math.py::se3_log`: twist to pose and back.
- `core/se3_math.py::inverse`: the reverse pose, using the transpose of the rotation instead of a general matrix inverse.
- `core/se3_math.py::transform_points`: apply a pose to many points.
- `core/se3_math.py::interpolate`: a pose part of the way between two poses, along the arc.
- `core/pipeline.py::LabPipeline.process`: chains `floor_transform` with the station pose, so that the floor of the
  twin is at height zero.
- `slam_and_twin/icp_pose_graph.py::_rigid_transform`: cleans small rounding errors out of a rotation, and refuses
  mirrors and stretches.

## Experiment

```sh
python tools/learn/poses.py
```

```text
  the same point in the world frame             : (2.000, 2.000, 0.000)
  back again with the inverse pose              : (1.000, 0.000, 0.000)
  T_world_cart @ T_cart_camera (names meet)     : (2.000, 2.210, 0.025)
  T_cart_camera @ T_world_cart (names do not)   : (2.210, 2.000, 0.025)   off by 0.297 m
  se3_exp(twist) ends at                        : (0.637, 0.637, 0.000)   not at (1, 0, 0): the path is an arc
  interpolate(..., 0.5), halfway along the path : (0.450, 0.186, 0.000)
  straight-line midpoint of the two ends        : (0.318, 0.318, 0.000)
```

The wrong order in LOOK AT 2 raises no error. It gives a plausible point 30 cm from the right one.

## Viva questions

### Q1. What does T_world_lidar mean, and how do you check a chain of them?

It is the pose of the LiDAR frame expressed in the world frame, so it turns LiDAR coordinates into world coordinates.
In a correct chain the neighbouring names are equal: world-cart then cart-camera gives world-camera. Matrix products do
not commute, so a swapped order is a silent bug.

### Q2. Why store a pose as a matrix but optimise it as six numbers?

A rotation matrix has nine entries but only three degrees of freedom. An optimiser that changed the nine freely would
produce something that is no longer a rotation. A six-number twist can take any value and the exponential always gives
a valid pose. The pose graph in `slam_and_twin/icp_pose_graph.py::ICPPoseGraph.optimize` solves for twists.

### Q3 (weakness). How well do you know where the camera is relative to the LiDAR?

Not well enough. A tape measure says about 21 cm in front and 2.5 cm higher
([`reports/lab/README.md`](../../reports/lab/README.md)), but there is no measured camera-LiDAR calibration, so the live
lab run used the LiDAR only and reported `calibration_measured` as false. Camera and LiDAR are not fused on the rig. The
procedure is written ([`docs/LAB_DAY.md`](../LAB_DAY.md), step 5) and still has to be done.

## Change one thing and predict

Turn 180 degrees instead of 90 during the same 1 m drive. **Before you run it:** where does the path end, and where is
its halfway point?

<details><summary>Check your prediction</summary>

A half circle of length 1 has radius 1 / pi = 0.318 m, so you end one diameter to the left.

```sh
python tools/learn/poses.py --turn-deg 180
```

```text
  se3_exp(twist) ends at                        : (0.000, 0.637, 0.000)   not at (1, 0, 0): the path is an arc
  interpolate(..., 0.5), halfway along the path : (0.318, 0.318, 0.000)
  straight-line midpoint of the two ends        : (0.000, 0.318, 0.000)
```

</details>
