# Hardware setup guide (for the person at the bench)

This guide is for the human building and handling the physical rig: parts, wiring, power and the calibration board.
**The order of work at the rig, with commands, gates and fallbacks, is the runbook [`LAB_DAY.md`](LAB_DAY.md);** this
guide does not repeat it. Commands for setting up the Pi are in `docs/RASPBERRY_PI_WINDOWS.md`; the procedure is `docs/PHYSICAL_COMMISSIONING.md`.

Device bring-up has happened; what was measured is in
[`reports/hardware/pi/README.md`](../reports/hardware/pi/README.md) and
[`reports/hardware/halo/README.md`](../reports/hardware/halo/README.md). Calibration, commissioning,
the LEDs, wired transport and long runs are **not** done, and nothing is hardware-verified. Keep
recording what you observe (photos, serials, measured numbers) so the agent can put it in the evidence.

## 0. Parts as used

| Item | Role | Notes |
|---|---|---|
| Operator laptop: Windows 11, i9-13900H, RTX 4070 Laptop GPU | The only processing host: inference, mapping, recording, the studio; runs the agent | Its Mobile Hotspot is the Pi's network |
| Raspberry Pi 5 16 GB, active cooler, microSD | Capture node (Debian 13 Raspberry Pi OS, user `labpi`) | Never record long captures to the SD card |
| Pi supply: 3 A USB-C wall adapter | Works only with the USB current setting in section 3; an official 5 A (27 W) supply is better | Never a PC USB port |
| Unitree 4D LiDAR L2 + its own power adapter | 3D LiDAR + IMU, Ethernet straight into the Pi | Ethernet does not power it |
| Orbbec **Gemini 336L** (not 335L) + a **USB 2** cable | RGB-D camera on the Pi | USB 2 limits it to 640x400 at 30 fps (section 2) |
| ESP32-S3 DevKitC-style board (16 MB flash, 8 MB PSRAM, two USB-C ports) | Advisory status board ("halo") on the laptop | Flashed and link-tested; no LED ring yet |
| 24-pixel WS2812B ring (GRB), 5 V supply ≥ 2 A, 74AHCT125 level shifter, 330–470 Ω resistor, 1000 µF capacitor | Halo LEDs | **Not yet obtained/wired** |
| Hand-pushed robot cart (2WD chassis) | Carries the L2, the camera and the Pi | Its Arduino Uno + L298N stay off, batteries removed, never connected to AetherTwin |
| Floor power strip | L2 adapter and Pi supply | Cords trail from the cart |
| Four-hole calibration board (foam board, printed markers) | Calibration target | Section 7b; **not yet built** |
| Desktop monitor + Portronics USB-C hub (HDMI) | Fallback calibration target (`tools/screen_checkerboard.html`) | Driven from the laptop |
| Rigid plate/bracket, M3/M4 hardware, thread-locker | Holds the L2 and camera in a fixed relative pose | Calibration is valid only while nothing moves |
| Tape measure | Mount offsets, monitor size, room dimensions for the accuracy check | |
| Optional: unmanaged gigabit switch + USB-Ethernet adapter for the laptop (RTL8153 / AX88179) + Cat6 | Wired transport | Use **if available**; not done yet |

## 1. Mount the sensors on the cart (before calibration)

Runbook step 2. The rule behind it: the camera and the L2 must be rigid to each other from calibration to the last
recording; any knock voids the calibration.

## 2. Network and USB (as built)

```
 [L2 192.168.1.62]──Ethernet──[Pi 5 eth0 192.168.1.2]      [Gemini 336L]──USB 2──[Pi 5]
 [Pi 5 wlan0, DHCP 192.168.137.x] ~~Wi-Fi~~ [laptop Mobile Hotspot 192.168.137.1]
 [ESP32-S3]──native USB (COM8)──[laptop]                    [monitor]──HDMI──[USB-C hub]──[laptop]
```

- The L2 link came up at 100 Mb/s full duplex with no ping loss.
- The laptop's Mobile Hotspot (5 GHz if offered) carries everything from the Pi; Wi-Fi power save is
  off on the Pi's hotspot connection. A new DHCP lease changes the Pi's address; `tools/rig.py find` or the
  hotspot settings page gives it.
- The camera has only a USB 2 cable: it runs at 480M and offers 640x400 at 30 fps for depth and
  colour (full 1280x800 depth is 5 fps only). The Wi-Fi budget needs 640x400 anyway.
- **Wired, if a switch and adapter are available:** L2, Pi and the laptop's USB-Ethernet adapter on the
  switch, laptop at 192.168.1.10 (`deployment/lab/windows_sensor_adapter.ps1`, run as administrator).
  Keep that switch off any lab router.

## 3. Power (lessons from bring-up)

- **Never power the Pi from a PC USB port.** It under-volted and the camera dropped off USB.
- On a supply below 5 A the Pi 5 limits all its USB ports together to 600 mA, and the camera's IR laser
  tripped that. The fix on this Pi is `usb_max_current_enable=1` in `/boot/firmware/config.txt` (original
  kept as `config.txt.before-aethertwin`; delete the line and reboot to undo). An official 5 A supply
  makes it unnecessary.
- Check `vcgencmd get_throttled` reads `0x0` before and after every long run; anything else is a
  power or heat problem to fix first.
- The L2 always runs from its own adapter.

## 4. Raspberry Pi preparation (done)

Done once with `deployment/lab/pi_bootstrap.sh` (packages, SDKs, capture venv, native binding, static
`eth0`, chrony, inventory); see `docs/RASPBERRY_PI_WINDOWS.md`. You only need to repeat it for a new SD
card: Raspberry Pi Imager, 64-bit Raspberry Pi OS, your own login and password (the agent never needs
it), SSH with public-key authentication using the laptop's `~/.ssh/aethertwin_ed25519.pub`.

## 5. Device checks (done; repeat after changes)

The agent runs `tools/pi_device_check.py` on the Pi (L2 and camera through the capture node's own
drivers, one JSON report). You only watch that the L2 spins and the camera stays connected. Re-run it
after any cable, supply or mount change.

## 6. Status board (ESP32-S3)

The board has two USB-C ports and the firmware has a build for each
(`python hardware_halo/build_firmware.py --board ...`):

| Port | Windows | Build | Notes |
|---|---|---|---|
| labelled UART (CH343 bridge) | COM7 | `esp32s3` | Opening the port does not reset the board |
| native USB | COM8 | `esp32s3-usb` (**currently flashed**) | Opening the port resets the board (about 1 s "disconnected") |

To use the ring, set `hardware_halo: {enabled: true, port: COM8}`. No reflash is needed unless the firmware changes.

The older ESP32 DevKit V1 build (`--board esp32`) is still there for that board. Flashing needs your
explicit "flash" and the port name.

Ring wiring for the S3 (not yet done):

| Connection | From | To |
|---|---|---|
| LED data | GPIO18 → level shifter → 330–470 Ω resistor | Ring DIN |
| LED power | 5 V regulated supply + | Ring 5V |
| Common ground | Supply −, ESP32 GND, ring GND, shifter GND | all joined |
| Capacitor | 1000 µF across ring 5V and GND, close to the ring | |
| OLED (optional) | 3V3, GND, GPIO8 (SDA), GPIO9 (SCL) | OLED VCC, GND, SDA, SCL |

Mount the ring flat with pixel 0 on the forward arrow. Power the ring supply **before** connecting
data, and never run the ring at full white from USB power. Then you watch each colour with the agent:
blue = disconnected, magenta = source watchdog, amber = stale, teal / yellow / orange / red = fresh
severities by distance (3 / 2 / 1 m). The halo is advisory only; it stops nothing.

## 7. Camera-LiDAR calibration

Runbook step 5: the four-hole board (7b) first, the monitor as the fallback.

### 7b. The four-hole board (synthetic evidence only)

A flat board with four round holes and four ArUco markers, after FAST-Calib. The camera finds the markers, the LiDAR
finds the holes. **It has only ever run on simulated data: no board has been built and neither sensor has seen one.**

**Make it**

1. Matte, stiff, flat foam board 1000 x 800 mm, light-coloured (white), 5-10 mm thick. Glossy or black boards are a
   bad idea: the LiDAR may get no return.
2. `.venv\Scripts\python.exe tools/calibration_board.py --output reports/lab_jan27/calibration_board_A4.pdf`; print all six pages at
   "Actual size" (no fit-to-page) and check the 100 mm bar on each with a ruler.
3. Holes: radius 100 mm, centres at x +/-200, y +/-150 mm from the board centre (400 apart across, 300 down). Use the
   template page four times, or compass-cut. Cut cleanly; nothing may hang into a hole.
4. Markers: cut each on its dashed 170 mm square and glue it flat, "TOP" up, centre at x +/-415, y +/-315 mm: id 0
   top-left, 1 top-right, 2 bottom-right, 3 bottom-left, seen from the printed face. The layout page shows it.
   (The lab's 3D printer is not needed; it could print a hole-edge guide, but none is designed.)
5. Measure what you built (from the board centre: x = distance from the left edge minus half the width, y = distance
   from the top edge minus half the height) and write anything that differs to a JSON file, millimetres:
   `{"holes_mm": [[-200,-150],[200,-150],[200,150],[-200,150]], "hole_radius_mm": 100,
   "markers_mm": [[-415,-315],[415,-315],[415,315],[-415,315]], "marker_size_mm": 150}` (every key optional).

**Check the marker-to-hole spacing** (the one fault the tool cannot see). The camera only sees the markers and the
LiDAR only sees the holes, so if all four markers sit off by the same amount relative to the holes (or your JSON says so
wrongly), everything still fits perfectly and the calibration is off by about that amount. In the simulation a 5 mm
common offset gave 8.5 mm error, 15 mm gave 10-16 mm, with the held-out pixel error unchanged. So, with a ruler,
measure from each marker's centre to the centre of the hole nearest it: all four must be **271 mm** (215 mm across,
165 mm down), within 2 mm, or go into the JSON file as measured. A single marker 15 mm or more out of place, swapped
ids, a mirrored layout or a hole radius 20 mm wrong are refused by the tool. A single marker out of place is judged by
how consistently it disagrees over the poses, so blur or dim light do not count against a good board: in the simulation
15 mm was refused in 69 of 72 sessions, 10 mm in 60, 5 mm in 17 (under 1 cm of error), and a correct board in 3. The
refusal names a marker, direction and size, but the camera often cannot tell which marker moved (right in about 6 of 10
cases): measure all four. Using the board upside down does no harm.

**After a session**, compare the printed `camera in LiDAR frame` x, y, z with a tape measurement from the LiDAR centre to
the camera lens. A tape is good to about 1 cm, so this catches errors of 2 cm and more, not smaller ones; agreement with
a monitor calibration is the better second opinion.

**No foam board** (simulated only, `reports/calibration_board/README.md`). Cut the smaller board from a flat carton
panel: **800 x 640 mm**, holes of **80 mm radius** at x +/-160, y +/-120 mm, markers **120 mm** at x +/-325, y +/-245 mm.
Print its sheets with `tools/calibration_board.py --preset carton --output ...` and give `calibrate_rig.py` the same
`--preset carton` (without it every pose is refused). The ruler check is **207 mm** (165 across, 125 down), not 271; a
`board.json` is read against this board. Use one uncreased panel, as flat as it can be (bend up to 10 mm was simulated;
glue strips behind it if it flexes, clear of the holes), and trim anything hanging into a hole. Stand it on a low box
**1.2-2.2 m** from the camera, from 1.4 m when turned (the far figures below are for the big board), and go well to the left and right of the
picture, or the positions may spread too little to be accepted.

**Use it:** runbook step 5 (poses, hold time, commands, gate). Placement figures that step relies on:

- The board stands on a box, stool or chair with the whole board **above the LiDAR** (the upright L2 sees nothing below
  its own height), with a wall or other surface **0.3 to about 1.5 m behind** it: returns seen through a hole are how
  the tool knows the hole is open. Open doorways, black cloth or windows behind a hole, or objects touching the back,
  reject the pose.
- **Distance** (camera to board centre), computed from the 640x400 intrinsics for a level camera within 7 cm of the
  LiDAR's height (about 9 cm off the floor, the old mount); the near limit is where the top markers leave the image:

  | support under the board | square-on | turned 35 degrees | far limit |
  |---|---|---|---|
  | 45 cm chair seat | 1.7-1.9 m (1.5-1.8 m tilted 15 degrees) | 2.0-2.2 m | 3 m |
  | low box, board bottom level with the LiDAR | 1.2-1.4 m | 1.4-1.7 m | 3 m |

  A low box (10-20 cm) is the better support. A camera tilted up moves the near limit closer. The 3 m limit is the
  simulated marker size in pixels, not a measured one.

Unknown until tried: the L2's real hole-edge behaviour (stray "mixed" returns), its range bias on black marker squares
against white board, and whether the returns are dense enough at 3 m.

## 8. Commissioning scan

Runbook steps 6 and 7 (background: `docs/PHYSICAL_COMMISSIONING.md` steps 5-8).

## 9. 30-minute live run

Runbook steps 8, 10 and 11.

## Safety and honesty rules

- AetherTwin commands no robot, motor or relay. The cart's motor electronics stay unpowered and
  disconnected; planned routes are advisory and the halo is a display.
- Keep the sensor network private; only the browser gateway may ever be exposed, with TLS and
  separate viewer/operator credentials.
- Until a measurement exists, the UI says "Hardware not tested" and reports keep
  `hardware_verified: false`. That is intentional; do not ask the agent to change it without evidence.
