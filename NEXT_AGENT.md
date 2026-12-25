# Instructions for the next agent (operator laptop + physical rig)

You are continuing AetherTwin on the **operator laptop** (Windows 11, i9-13900H, RTX 4070 Laptop
GPU), which is the only processing host: there is no desktop host. You drive a **Raspberry Pi 5
capture node** over SSH through the laptop's Windows Mobile Hotspot; the Pi carries a **Unitree 4D
LiDAR L2** (on its Ethernet) and an **Orbbec Gemini 336L** (on USB 2), and an **ESP32-S3** status
board sits on the laptop's USB. The rig is a hand-pushed cart. You have no memory of earlier sessions.

The runbook for the next session at the rig is `docs/LAB_DAY.md`: steps, commands, gates and fallbacks. Where
another document disagrees with it, the runbook wins. `docs/HARDWARE_SETUP.md` covers parts, power, wiring and
building the calibration board. Two ready opening prompts:

- **Before the lab day:** "Read CLAUDE.md, NEXT_AGENT.md and docs/PRE_LAB_PLAN.md, then do the open software items in order."
- **On the lab day:** "Read CLAUDE.md, NEXT_AGENT.md and docs/LAB_DAY.md, then take me through the runbook from step 1."

---

## 1. Read first, in this order

0. `docs/START_HERE.md`: the whole project on one page.
1. `CLAUDE.md`: layout, commands, gotchas, conventions (short; re-read after compaction).
2. This file, then `docs/PRE_LAB_PLAN.md` (what is open before the day) and `docs/LAB_DAY.md` (the runbook).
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
- **Git:** work on a branch. When it is finished and the tests pass, fast-forward `main` to it (the owner's standing
  rule); never force-push or rewrite pushed history. Follow the attribution rules from your own session
  instructions; no model names or IDs in commits, PRs or files. The public copy (`aethertwin-lab`) and the public
  site are separate: both need the owner's yes each time.
- **Ask before anything physical or hard to reverse:** flashing the ESP32 (the human says "flash"
  and names the port), editing `/boot/firmware/config.txt`, changing network adapters or firewall
  rules, writing to an SD card, erasing devices, exposing any port beyond the private network.
- **Access:** SSH with `~/.ssh/aethertwin_ed25519` only, via `tools/rig.py` (and `deployment/lab/lab_sync.sh` with
  `PI=labpi@<lease>` for copying secrets). Never type, store or ask for passwords.
- **Lean context:** pipe noisy output through `tail`, use `--reporter=line`, keep a local untracked
  `PROGRESS.md` (in `.git/info/exclude`) with done / doing / next and measured numbers.

## 3. State (24 December 2026)

**Measured on the rig** (`reports/hardware/`, `reports/lab/README.md`, `docs/history/lab_2026-11.md`): raw streaming over Wi-Fi,
an empty-room parked recording, a twin from it, and a 15-minute LiDAR-only live run (p50 140 ms).

**Only simulated or replayed:** the four-hole calibration, moving scans, the change report's finding of moved things, the room
survey, people-tracking scores, the frame loop at about 75 ms, finding its own place at start-up.

**Not done on the rig:** camera-LiDAR calibration, a commissioning push that passes, tape-checked accuracy, the 30-minute run,
latency, LEDs, the wired link. `hardware_verified` is false.

**New since November, worth knowing at the lab**

| What | Where | Note |
|---|---|---|
| **The guide through the day** | `tools/lab_guide.py` | Runs the runbook's own commands, asks each tape value once, resumes where it stopped; short or full day (`--day`) |
| Verdict on a fresh scan | `tools/quick_scan_check.py` | `KEEP`, `KEEP PART` (exit 1), `RECORD AGAIN` (exit 2); before people and cart leave |
| Stop and scan | `tools/join_stops.py`, `docs/LAB_DAY.md` step 6 | The way to map the room when two pushes fail. Simulated rooms and one cut-up parked recording only |
| Whole-path correction | `slam_and_twin/path_refine.py` | On in `hotspot_build.yaml` (`commissioning_path_refine`) |
| Warnings at the end of a build: sliding, not level, position ran away, bent | `docs/LAB_DAY.md` step 7 | A small bend (about 0.1 m) still passes |
| All scores after the session | `tools/score_session.py` | Says "not measured" where an input is missing |
| Dress rehearsal | `tools/rehearse_day.py`, `reports/rehearsal/README.md` | Needs about 4 GB of free memory; not a lab result |
| Change report between two scans | `tools/change_report.py`, `reports/change_report/README.md` | Exit code 2 = refused, not "nothing changed". Parked pair first |
| Room survey | `tools/room_survey.py` | Refuses bent maps, and sometimes good ones |
| Stopped or crashed recording | README, "Workflows" | Ctrl-C closes it. After a crash: nothing writing any more, then delete `.recording.lock` |
| Odometry packages | `reports/odometry/README.md` | Dropped; rerun `tools/odometry_comparison.py` on the first real moving scan |
| The 5 November twin leans about 4 degrees | `docs/SHOWCASE.md` | The public replay still shows it on purpose; a new export follows the January scan |

## 4. Next tasks

1. **Baseline check** before changing code: `tools/repository_manifest.py --check`, `tools/fast_check.py --full`, and in `web/`
   `npm test` and `npm run build` with a clean `git status`. On 25 December: 1,555 Python tests passed (13 skipped), 139 web tests,
   45 browser tests. If `npm` fails with `ENOENT ... mkdir`, its cache points to a drive that is not connected: set `npm_config_cache`
   to a folder on `C:` for that shell.
2. **Until the lab day:** S1 to S12 of `docs/PRE_LAB_PLAN.md` are done; what is left there is by hand (H1 to H6). Faults found from now on
   get a failing test first, one change per commit, simulated results labelled. Code that records, builds or runs live is frozen from 3 January.
3. **On the lab day:** follow `docs/LAB_DAY.md`; for anything missing or dead, `docs/BACKUP_PLAN.md` (written by `tools/backup_plan.py --write`). At each step give the human numbered physical instructions, wait for the result, verify
   on the device and record the evidence under `reports/`. Record first, compute later.
4. **After it:** "After the session" in the runbook; then replace simulated claims by measured ones in the README, the landing page and the poster, export a new replay, and ask before anything goes public.

## 5. Later software work

`docs/REVIEW_AND_ROADMAP.md` (details and measured baselines).

## 6. How to work and report

- Plan before each step; research current vendor documentation before changing SDK versions or
  drivers; verify after every change (tests, build, and on hardware the observed behaviour); review
  your own diff.
- When the human must do something physical, give numbered, unambiguous steps (which cable, which
  port, what they should see), then wait. Ask instead of guessing about hardware details.
- After each milestone report what changed, measured results with their labels, test/CI status,
  what is still unverified, and the PR link.
