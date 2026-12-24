# Instructions for the next agent (operator laptop + physical rig)

You are continuing AetherTwin on the **operator laptop** (Windows 11, i9-13900H, RTX 4070 Laptop
GPU), which is the only processing host: there is no desktop host. You drive a **Raspberry Pi 5
capture node** over SSH through the laptop's Windows Mobile Hotspot; the Pi carries a **Unitree 4D
LiDAR L2** (on its Ethernet) and an **Orbbec Gemini 336L** (on USB 2), and an **ESP32-S3** status
board sits on the laptop's USB. The rig is a hand-pushed cart. You have no memory of earlier sessions.

The runbook for the next session at the rig is `docs/LAB_DAY.md`: steps, commands, gates and fallbacks. Where
another document disagrees with it, the runbook wins. `docs/HARDWARE_SETUP.md` covers parts, power, wiring and
building the calibration board. A ready opening prompt: "Read CLAUDE.md, NEXT_AGENT.md and docs/LAB_DAY.md, then take
me through the runbook from step 1."

---

## 1. Read first, in this order

1. `CLAUDE.md`: layout, commands, gotchas, conventions (short; re-read after compaction).
2. This file, then `docs/LAB_DAY.md` (the runbook).
3. `reports/hardware/pi/README.md` and `reports/hardware/halo/README.md`: what was measured.
4. `docs/RASPBERRY_PI_WINDOWS.md`: Pi setup, raw-sensor transport, Wi-Fi hotspot mode.
5. `docs/PHYSICAL_COMMISSIONING.md` and `docs/HARDWARE_SETUP.md`.
6. `docs/REVIEW_AND_ROADMAP.md` for the software backlog; `hardware_halo/README.md`,
   `native/README.md` when you reach those parts. `docs/history/HANDOFF.md` is history, not your task list.

## 2. Non-negotiable conventions

- **Evidence honesty.** Never claim hardware verification, accuracy or performance you did not
  measure on this hardware. Simulation, loopback, cloud GPUs and device bring-up are not lab
  results. `hardware_status` / `hardware_verified` stay `not_tested` / `false` until a measured test
  justifies changing them, and the change must cite the evidence file. Label every transport result
  **Wi-Fi** or **wired**.
- **Every measured result is recorded** under `reports/` or `artifacts/` with device models and
  serials, firmware and driver versions, OS, Python/torch/CUDA versions, settings, date and raw
  numbers (p50/p95/max, counts, drops). Large recordings stay on the laptop SSD, not in git.
- **Repository mechanics** (details in `CLAUDE.md`): regenerate `SOURCE_MANIFEST.json` for every
  commit (CI checks it); rebuild and commit `web/dist` with any web source change; some files are
  CRLF and must be edited bytes-preserving; Python style is dense, so match the surrounding code.
- **Git:** one branch per milestone from the current work (hardware work so far is on
  `hw/raw-transport`), one PR per milestone to `main`, keep CI green, never force-push or rewrite
  pushed history, never push directly to `main` unless the owner asks. Follow the attribution rules
  from your own session instructions; no model names or IDs in commits, PRs or files.
- **Ask before anything physical or hard to reverse:** flashing the ESP32 (the human says "flash"
  and names the port), editing `/boot/firmware/config.txt`, changing network adapters or firewall
  rules, writing to an SD card, erasing devices, exposing any port beyond the private network.
- **Access:** SSH with `~/.ssh/aethertwin_ed25519` only, via `tools/rig.py` (and `deployment/lab/lab_sync.sh` with
  `PI=labpi@<lease>` for copying secrets). Never type, store or ask for passwords.
- **Lean context:** pipe noisy output through `tail`, use `--reporter=line`, keep a local untracked
  `PROGRESS.md` (in `.git/info/exclude`) with done / doing / next and measured numbers.

## 3. State

What has been measured is in `reports/hardware/`, `reports/lab/README.md` (5 November: a LiDAR-only, 15-minute live
run; no calibration; the push failed its check) and `docs/history/lab_2026-11.md`. Not done on the rig: camera-LiDAR
calibration, a commissioning push that passes, the 30-minute run, LEDs, the wired link. `hardware_verified` is false.

## 4. Next tasks

1. **Baseline check** before changing code: `tools/repository_manifest.py --check`, pytest, and in
   `web/` `npm test` and `npm run build` with a clean `git status` (commands in `CLAUDE.md`). Report
   the counts.
2. **Hardware steps:** follow `docs/LAB_DAY.md`. At each step give the human numbered physical instructions, wait for
   the result, verify on the device and record the evidence under `reports/`.
3. **Laptop GPU measurements**, labelled as laptop results (no A2000 exists in this setup):
   `main.py --mode sim --device cuda --headless --max-frames 30` versus `--device cpu` (per-stage
   p50/p95 from `benchmark.json`); `perception.compile: true` (parity-gated, see
   `reports/inference_compile_cpu.json`); the browser renderer tiers with
   `node web/tools/run-benchmark.mjs` in headed Chrome on the NVIDIA GPU. The CUDA environment is
   `requirements-windows-cuda.lock` (`reports/gpu/windows_cuda_lock_laptop.json`).

## 5. Software backlog (after or alongside the hardware work)

From `docs/REVIEW_AND_ROADMAP.md` (details and measured baselines there):

- Wire a measured IMU bias into deskew from config (`slam_and_twin/imu_deskew.py` already accepts
  `gyro_bias`/`accel_bias`; nothing passes them yet).
- Native occupancy evidence updates in `native/voxel_rays`, byte-identical maps against the Python
  reference; planner tail (path checks, spline, MPPI), exactness first.
- Gateway on a real host with publicly trusted certificates; first release tag (`v*`).
- Enable code scanning and set `CODE_SCANNING=true` so CodeQL runs (owner action).

## 6. How to work and report

- Plan before each step; research current vendor documentation before changing SDK versions or
  drivers; verify after every change (tests, build, and on hardware the observed behaviour); review
  your own diff.
- When the human must do something physical, give numbered, unambiguous steps (which cable, which
  port, what they should see), then wait. Ask instead of guessing about hardware details.
- After each milestone report what changed, measured results with their labels, test/CI status,
  what is still unverified, and the PR link.
