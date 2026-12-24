# Removed in December 2026

Every path below is still in commit `43c567f`: `git show 43c567f:<path>`, or
`git restore --source=43c567f -- <path>` to bring it back.

Searches are `git grep` over all tracked files at `43c567f`, leaving out the path's own files,
`SOURCE_MANIFEST.json` (a hash of every tracked file), `reports/history/` (the old manifest) and the
built `web/dist/`. They cover code, tests, docs, `.cmd`/shell files, CI, `pyproject.toml`, `setup.py`
and the web pages' `source` / `data-source` citations.

## Simulation smoke runs

| Path | Files | Bytes | Why unused | Search that proves it |
|---|---|---|---|---|
| `artifacts/cache128_probe` | 7 | 1,210,107 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |
| `artifacts/final_mobile` | 6 | 1,259,485 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |
| `artifacts/install_smoke` | 7 | 1,106,345 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |
| `artifacts/native_pipeline_smoke` | 7 | 1,177,622 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |
| `artifacts/sample_recording_run` | 7 | 842,674 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |
| `artifacts/sample_replay_run` | 7 | 842,893 | Short simulated CPU run; its timings are quoted nowhere; no hardware data, photo or checkpoint | `git grep <folder name>`: only `.gitignore`, `tools/package_delivery.py` (also removed) and the old manifest; no code globs `artifacts/*` |

## Report logs, JUnit files and the old manifest

| Path | Files | Bytes | Why unused | Search that proves it |
|---|---|---|---|---|
| `reports/history/SOURCE_MANIFEST-2.0.0.json` | 1 | 184,953 | Hash list of the 2.0.0 release | `git grep SOURCE_MANIFEST-2.0.0.json` and its stem: no referrer |
| `reports/jetson-probe-windows.log` | 1 | 1,513 | Software-only probe log; `artifacts/jetson_probe_windows.json` stays | `git grep jetson-probe-windows.log` and its stem: no referrer |
| `reports/tiled_final_targeted_pytest.xml` | 1 | 7,059 | Old pytest result file; its count is cited by no report | `git grep tiled_final_targeted_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_bounded_mapping_pytest.xml` | 1 | 8,482 | Old pytest result file; its count is cited by no report | `git grep ubuntu_bounded_mapping_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_commissioning_pytest.xml` | 1 | 9,428 | Old pytest result file; its count is cited by no report | `git grep ubuntu_commissioning_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_correspondence_pytest.xml` | 1 | 3,542 | Old pytest result file; its count is cited by no report | `git grep ubuntu_correspondence_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_gemini_pytest.xml` | 1 | 6,220 | Old pytest result file; its count is cited by no report | `git grep ubuntu_gemini_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_native_rays_pytest.xml` | 1 | 950 | Old pytest result file; its count is cited by no report | `git grep ubuntu_native_rays_pytest.xml` and its stem: no referrer |
| `reports/ubuntu_timing_pytest.xml` | 1 | 8,128 | Old pytest result file; its count is cited by no report | `git grep ubuntu_timing_pytest.xml` and its stem: no referrer |
| `reports/wheel-build-final-retry.log` | 1 | 1,024 | Old build, install or run log | `git grep wheel-build-final-retry.log` and its stem: no referrer |
| `reports/wheel-build-final.log` | 1 | 67,206 | Old build, install or run log | `git grep wheel-build-final.log` and its stem: no referrer |
| `reports/wheel-build-release.log` | 1 | 1,024 | Old build, install or run log | `git grep wheel-build-release.log` and its stem: no referrer |
| `reports/wheel-build.log` | 1 | 1,024 | Old build, install or run log | `git grep wheel-build.log` and its stem: no referrer |
| `reports/wheel-install-windows.log` | 1 | 457 | Old build, install or run log | `git grep wheel-install-windows.log` and its stem: no referrer |
| `reports/windows-aethertwin-pytest.log` | 1 | 967 | Old build, install or run log | `git grep windows-aethertwin-pytest.log` and its stem: no referrer |
| `reports/windows-fresh-lock-install.log` | 1 | 865 | Old build, install or run log | `git grep windows-fresh-lock-install.log` and its stem: no referrer |
| `reports/windows-fresh-pip-check.log` | 1 | 31 | Old build, install or run log | `git grep windows-fresh-pip-check.log` and its stem: no referrer |
| `reports/windows-fresh-pip-lock-install.log` | 1 | 15,255 | Old build, install or run log | `git grep windows-fresh-pip-lock-install.log` and its stem: no referrer |
| `reports/windows-installed-final-wheel.log` | 1 | 471 | Old build, install or run log | `git grep windows-installed-final-wheel.log` and its stem: no referrer |
| `reports/windows-installed-replay.log` | 1 | 3,582 | Old build, install or run log | `git grep windows-installed-replay.log` and its stem: no referrer |
| `reports/windows-installed-sim.log` | 1 | 4,013 | Old build, install or run log | `git grep windows-installed-sim.log` and its stem: no referrer |
| `reports/windows-wheel-release-refresh.log` | 1 | 693 | Old build, install or run log | `git grep windows-wheel-release-refresh.log` and its stem: no referrer |
| `reports/windows_bounded_mapping_pytest.xml` | 1 | 8,482 | Old pytest result file; its count is cited by no report | `git grep windows_bounded_mapping_pytest.xml` and its stem: no referrer |
| `reports/windows_commissioning_pytest.xml` | 1 | 9,428 | Old pytest result file; its count is cited by no report | `git grep windows_commissioning_pytest.xml` and its stem: no referrer |
| `reports/windows_gemini_pytest.xml` | 1 | 6,220 | Old pytest result file; its count is cited by no report | `git grep windows_gemini_pytest.xml` and its stem: no referrer |

## One-off release tools

| Path | Files | Bytes | Why unused | Search that proves it |
|---|---|---|---|---|
| `tools/finalize_release.py` | 1 | 9,581 | Assembled the 2.0.0 release reports once; the reports it wrote stay | `git grep <module name>`: no import, test, CI step or script runs it |
| `tools/promote_canonical.py` | 1 | 2,579 | Read `artifacts/canonical_training/`, which is not tracked | `git grep <module name>`: no import, test, CI step or script runs it |
| `tools/import_addendum.py` | 1 | 911 | Imported the addendum once; the result is in `docs/history/` | `git grep <module name>`: no import, test, CI step or script runs it |
| `tools/package_delivery.py` | 1 | 3,815 | Built a delivery zip; only `docs/REPOSITORY_STRUCTURE.md` mentioned it | `git grep <module name>`: no import, test, CI step or script runs it |

## Jetson deployment path

The rig captures on a Raspberry Pi and processes on the operator laptop (`docs/LAB_DAY.md`).
`git grep -i 'maintenance|jetson|deployment.edge|open3d_wheel|probe_jetson'` finds code users only
inside this set. The gateway Dockerfile, the Pi capture node and `config/profiles/laptop.yaml` use none
of it. The two test files test only this code and were removed with it. Evidence reports that mention
it (`reports/edge_open3d_wheel_verification.json`, `artifacts/jetson_probe_windows.json`) stay.

| Path | Files | Bytes | Why unused | Search that proves it |
|---|---|---|---|---|
| `maintenance` | 4 | 16,331 | Legacy readiness helpers with no command-line entry | imported only by `tools/probe_jetson.py` and `tests/test_jetson_identity.py`; listed in `pyproject.toml` packages (entry removed) |
| `deployment/edge` | 5 | 21,593 | NVIDIA container recipe | imported only by `tests/test_edge_open3d_wheel.py`; not in CI or Dependabot |
| `tools/probe_jetson.py` | 1 | 279 | Board probe | used only by `deployment/edge/` |
| `config/profiles/jetson_edge.yaml` | 1 | 117 | Jetson profile | used only by `maintenance/`, the edge Dockerfile and `test_jetson_identity.py` |
| `config/profiles/jetson_orin_nano_8gb.yaml` | 1 | 174 | Jetson profile | extended only by `jetson_edge.yaml` |
| `config/profiles/jetson_orin_nx_16gb.yaml` | 1 | 1,232 | Jetson profile | extended only by `jetson_orin_nano_8gb.yaml` |
| `tests/test_edge_open3d_wheel.py` | 1 | 8,775 | Tested only `deployment/edge/` (17 tests) | imports `deployment.edge.open3d_wheel` |
| `tests/test_jetson_identity.py` | 1 | 1,516 | Tested only `maintenance.hardware` and the Jetson profile (9 tests) | imports `maintenance.hardware` |

## Code

`imu_audit()` in `diagnostics/audits.py` (6 lines): `git grep -w imu_audit` finds only its definition;
diagnostics use `IMUAuditAccumulator`. `vee`, `compute_exact_ttc` and `evaluate_3d_obb_geofences` were
kept because `SPEC.md` names them.

## Moved, not removed

`HANDOFF.md`, `AETHERTWIN_IMPLEMENTATION_PLAN.md`, `AETHERTWIN_REVISED_PLAN.md` and
`PEAK_HIL_AND_UI_SPEC.md` are in `docs/history/`, unchanged.

## Total

85 files, 6,857,046 bytes removed.
