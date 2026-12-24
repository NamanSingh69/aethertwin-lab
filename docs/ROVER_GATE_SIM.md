# Rover command gate: SIMULATION only

Groundwork for a possible self-driving version of the sensor cart. **Nothing here drives or has been tried on hardware.**
The cart is pushed by hand and its motors stay disconnected. The gate is not wired into `command_center` or the live
pipeline. No number below is a safety claim about a real cart.

| File | What it is |
|---|---|
| `tracking_and_navigation/rover_gate.py` | pure function: requested speed and turn + current state -> allowed command + reason |
| `tools/rover_gate_sim.py` | seeded closed loop with injected faults that checks the gate against ground truth |
| `tests/test_rover_gate.py`, `tests/test_rover_gate_sim.py` | the rules, and proof that the checks fail on broken gates |

```
python -m pytest -q -p no:cacheprovider tests/test_rover_gate.py tests/test_rover_gate_sim.py
python tools/rover_gate_sim.py --seeds 200                      # every case
python tools/rover_gate_sim.py --cases protected --seed 17      # replay one history
```

## What the gate does

It starts stopped. A **latched** stop holds until a new press of reset (a reset held down does not count), and the press
is refused while the cause is present: `startup`, `bad_input` (non-finite or impossible), `clock_backwards`,
`operator_stop`, `geofence` (inside a forbidden zone), `localization` (invalid, or older than 0.5 s), `command_stale`
(older than 0.5 s). Other stops **end by themselves** when the cause goes: `observation_stale`, `person` (within 0.8 m
in any direction), and `unknown_ahead`, `clearance`, `geofence` when no room is left (these three still allow turning on
the spot). Otherwise it limits speed (0.3 m/s, forward only), turn rate (0.6 rad/s), acceleration, and speed again so
the cart can stop inside the free distance after taking off the age of the sweep or pose.

## Stated bounds, and what they assume

- A wheel keeps its last command for at most 0.35 s: 0.2 s **actuator-side watchdog** plus 0.15 s command delay.
- Stopping distance from wheel speed `u`: `0.35 u + u² / (2 x 0.5)`; 0.23 m at the top wheel speed of 0.34 m/s.
- Stale data: the command is zero on the tick the age passes 0.5 s; the wheels stand within 1.1 s after that.
- Braking at least 0.5 m/s², wheel slip at most 12 %, footprint inside a 0.17 m circle about the turning centre, wheel
  spacing 0.128 m. The last two come from the 5 November tape and the mount design, not from a measured drive base.
- Free distances are what `free_distance` computes: they hold for every path whose heading stays within
  `Limits.heading_bound`. The repository's planner does not produce this number; an adapter would have to.

## What the simulation checks

On every step, against ground truth: command and ground speed within limits; nothing moving on stale data past the time
above; no motion after a latching fault without a reset; no contact while moving (over 3 mm/s); the commanded speed can still be
stopped inside the room that is really there; stopping distance within the bound; footprint outside unknown space and
forbidden zones. Faults: dropped and late sweeps, frozen localization, lost link, command flood, a person stepping in,
restart (also with reset stuck down), operator stop, clock jumping back, non-finite input, a zone drawn over the cart.

The checks were shown to fail on gates that ignore command age, sweep age or free space, reset themselves, skip the
acceleration limit, or assume faster braking or a shorter delay. A single optimistic number is largely absorbed by the
margins, so the braking and delay mutants also remove the 0.05 m margin.

Faults the sweeps found in the gate, fixed with a test each:

1. A pose held for up to 0.5 s was treated as current, so the distance to a zone was overstated.
2. Dropping the turn rate in one tick let the cart reach 0.303 m/s (one wheel sped up before the other slowed).

An actuator watchdog shorter than two gate ticks is also refused now (the gate could never build up speed with one).

## What it cannot protect against

Measured on 3,000 seeds per case (a run ends at its first contact). "Contact" is the footprint touching something
while moving.

| Case | Runs with contact | Also | Why the gate cannot help |
|---|---|---|---|
| Person appears within 0.1 m of the footprint | 2116 (70.5 %) | | closer than it can stop |
| Obstacle below the LiDAR window | 700 (23.3 %), all with the low obstacle | | never seen: below about 0.2 m with the planned mount, 0.09 m as measured on 5 November |
| Localization wrong but flagged valid, clearance from the map | 524 (17.5 %) | entered a forbidden zone in 117 | the map is looked up in the wrong place |
| The same, clearance also from the live sweep | 0 | zone 113, unknown space 142 | walls and objects are seen; map-only boundaries are not |
| Pose frozen under fresh time stamps, map clearance | 690 (23.0 %) | zone 159 | it looks current |
| One old sweep repeated under fresh time stamps | 707 (23.6 %) | | it looks current |
| The gate's clock and all ages stop advancing | 21 (0.7 %) | moving on stale data in 746 | it looks current; the actuator watchdog keeps being fed |
| Brakes at about a third of the assumed value | 0 | stopping bound broken in 444 (worst 1.48 x) | the bound assumes 0.5 m/s² |
| No watchdog on the motor side | 82 (2.7 %) | moving on stale data in 2725, stopping bound broken in 2398 | a silent gate cannot stop anything |

The 1,200-step (60 s) runs are chosen to provoke trouble, so these are **not** rates to expect in a room; they show that
the hazard is real and that the gate does not cover it.

Also outside the model, so not even measured: people who walk or run (the simulated person steps in and stands), a
person the tracker misses or loses, drop-offs and stairs, slopes, tipping, pushes, glass and dark or shiny surfaces,
LiDAR blind range and self-occlusion, a footprint bigger than 0.17 m (the planned mount's 300 mm anti-tip bars may be),
slip above 12 %, and any fault of the gate's own computer that the actuator watchdog does not see.

## What the simulation assumes

Sensing is exact geometry with 2 cm of noise, not a LiDAR or tracker model; the pose is within 1 cm unless a case says
otherwise; the room is rectangular with round obstacles; ages are computed by one honest clock. The gate and the
simulation were written by the same author and **have not had an independent review**.

## Before any motor is connected

1. A physical emergency stop that cuts motor power without software, and a watchdog on the motor controller (0.2 s or
   less) that needs a rising sequence number, so that a repeated or frozen command stops the motors too.
2. Measure braking deceleration on the lab floor, command-to-wheel delay, slip, footprint, wheel spacing and turning
   centre; put the measured values into `Limits` and the footprint radius, and rerun.
3. Free distances from the live sweep, not only the map, meeting the contract above with honest ages; check the real
   pipeline's worst age against 0.5 s.
4. Something that senses below the LiDAR window (bumper or short-range sensors) and at drop-offs.
5. An independent check of localization before any geofence relies on the pose.
6. An independent review of gate and simulation, then wheels off the ground, tethered at walking pace, an empty room,
   and only then people.
