# Simulated moving scans: turn rate, LiDAR height, tilted seat (23 December 2026)

**SYNTHETIC.** `tools/moving_scan_trials.py`, seeds 300-307. A rigid cart drives a 1.2 m square loop in a room of boxes and
the real builder makes the twin. No vibration, wheel slip, people, dropouts or camera. The IMU errors are assumed, not measured.

| Condition (peak turn, LiDAR height, seat tilt) | Ideal IMU: good scans, worst position, worst heading | With assumed IMU errors |
|---|---|---|
| Slow turns (30 deg/s, 0.09 m, level) | 8 of 8, 3.1 cm, 0.40 deg | 6 of 6, 2.0 cm, 0.31 deg |
| Limit (60 deg/s, 0.09 m, level) | 8 of 8, 1.8 cm, 0.29 deg | 6 of 6, 2.0 cm, 0.44 deg |
| Turns of 5 Nov (109 deg/s, 0.09 m, level) | 8 of 8, 1.7 cm, 0.30 deg | 6 of 6, 2.1 cm, 1.12 deg |
| Raised (30 deg/s, 0.20 m, level) | 8 of 8, 2.8 cm, 0.42 deg | not run |
| Raised and tilted (30 deg/s, 0.20 m, 15 deg) | 8 of 8, 2.6 cm, 0.31 deg | not run |
| Raised, tilted, fast (109 deg/s, 0.20 m, 15 deg) | 8 of 8, 2.1 cm, 0.34 deg | 6 of 6, 2.1 cm, 0.98 deg |

Good: never more than 10 cm or 2 deg from the truth.

- In this simulation neither the height of 0.20 m nor the 15 deg tilt harms the path.
- With IMU errors (0.3 deg/s bias, 1 % scale, 20 ms late stamps, noise) the worst heading error grows with the turn rate: 0.31,
  0.44 and 1.12 deg. That fits the advice to turn slowly. It does not show that 60 deg/s is the exact limit.
- Fast turns alone did not break any simulated scan. The failed push of 5 November ended on a sensor dropout.
- **Longer pushes (three laps, seeds 310-313, 24 December):** the builder joined each scan only to its last 32, so errors added up: worst
  position 2.3 to 7.9 cm. With the path correction over the whole scan (`slam_and_twin/path_refine.py`) it is 0.9 to 1.7 cm.
- **The same correction on real data (24 December):** its limit for bare walls came from simulated rooms, which score 0.12 and more. The real
  bench room scores 0.013, so every comparison there was thrown away although each was right. Now the fit itself is asked: slid 0.3 m
  along the doubtful direction, real scans fit worse by 6.9 mm or more, simulated corridors of 20 m and longer by 3.2 mm or less (limit 5 mm). The correction
  also follows a drift while it grows. Three laps, seeds 310-317, after the change: worst position 1.2 to 1.7 cm (SYNTHETIC).
- A real room, floor and cart are harder. These figures are not a forecast for the lab.
