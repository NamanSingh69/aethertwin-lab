"""Export a time-ordered subset of one parked LiDAR recording for the showcase landing page.

Writes ``web/src/landing/scan.bin`` and ``scan.json``. Nothing is smoothed, filled in or moved: every exported point
is one return of the recording. Which returns are kept:

- the whole first sweep;
- then the first return in each small step of view (``STEP_AZ`` x ``STEP_EL`` degrees and a 15 % range step; twice as
  coarse above ``COARSE_ABOVE`` degrees, where the ceiling would take most of the budget), if that step was hit at
  least ``MIN_HITS`` times, so single stray returns are left out.

Left out for privacy: 20 cm cells whose returns came and went during the recording (anything that moved), and returns
closer than 35 cm (the rig itself). The room is rotated so its ceiling is level and its long wall follows the x axis;
that changes the view, never a distance. Files hold geometry and intensity only: no paths, names, addresses or ids.

    python tools/export_landing_scan.py --recording %USERPROFILE%/aethertwin_rec/self_mask_parked \
        --twin %USERPROFILE%/aethertwin_twin_static --recorded 2026-11-05

Binary layout (little-endian, gzip): zigzag deltas as uint16, low bytes then high bytes, for azimuth (0.1 deg),
elevation (0.05 deg) and range (cm); intensity as uint8 0..31; points per sweep as uint16; then the planner's 25 cm
grid as two packed bit arrays (known, occupied) in x, y, z order.
"""
from __future__ import annotations

import argparse, gzip, json
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "web" / "src" / "landing"
AZ, EL, CM = 0.1, 0.05, 0.01
STEP_AZ, STEP_EL, COARSE_ABOVE, COARSE, MIN_HITS, NEAR_M = 0.45, 0.30, 50.0, 2.0, 3, 0.35


def load(recording: Path) -> tuple[np.ndarray, np.ndarray]:
    """All returns as (x, y, z, intensity) and the sweep each belongs to, in recorded order."""
    points, sweeps, n = [], [], 0
    for path in sorted(recording.glob("chunk_*.npz")):
        with np.load(path, allow_pickle=False) as chunk:
            for key in sorted((k for k in chunk.files if k.endswith("_lidar_points")), key=lambda k: int(k.split("_")[0])):
                sweep = chunk[key]; points.append(sweep[:, :4].astype(np.float64)); sweeps.append(np.full(len(sweep), n)); n += 1
    return np.concatenate(points), np.concatenate(sweeps)


def level(points: np.ndarray) -> np.ndarray:
    """Rotation that makes the ceiling level and the walls axis-aligned (presentation only)."""
    high = points[(points[:, 2] > 2.3) & (np.hypot(points[:, 0], points[:, 1]) < 5)][::200, :3]
    rng, best = np.random.default_rng(0), (0, None, None)
    for _ in range(500):
        a, b, c = high[rng.choice(len(high), 3, replace=False)]; n = np.cross(b - a, c - a); n /= np.linalg.norm(n) + 1e-12
        inliers = np.abs((high - a) @ n) < 0.04
        if inliers.sum() > best[0]: best = (inliers.sum(), inliers, n)
    plane = high[best[1]]; n = np.linalg.svd(plane - plane.mean(0), full_matrices=False)[2][2]; n *= np.sign(n[2])
    v = np.cross(n, [0, 0, 1.0]); k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    tilt = np.eye(3) + k + k @ k / (1 + n[2])
    walls = points[(points[:, 2] > 0.3) & (points[:, 2] < 2.2)][::20, :3] @ tilt.T
    def sharpness(a: float) -> float:
        c, s = np.cos(a), np.sin(a)
        return sum(float((np.histogram(p, 400)[0].astype(float) ** 2).sum()) for p in (c * walls[:, 0] + s * walls[:, 1], c * walls[:, 1] - s * walls[:, 0]))
    a = max(np.radians(np.arange(0, 90, 0.25)), key=sharpness); c, s = np.cos(a), np.sin(a)
    return np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]]) @ tilt


def moved(xyz: np.ndarray, sweep: np.ndarray, cell: float = 0.2, windows: int = 30, span: int = 6) -> np.ndarray:
    """True for returns in cells where at least 80 % of all hits fall inside one fifth of the recording."""
    key = (np.floor(xyz / cell).astype(np.int64) + 500) @ np.array([1, 2000, 4_000_000])
    _, inverse = np.unique(key, return_inverse=True); window = sweep * windows // (sweep.max() + 1)
    hits = np.zeros((inverse.max() + 1, windows), np.int64); np.add.at(hits, (inverse, window), 1)
    total = np.cumsum(np.c_[np.zeros(len(hits), np.int64), hits], axis=1)
    burst = np.max([total[:, i + span] - total[:, i] for i in range(windows - span + 1)], axis=0)
    return ((burst >= 0.8 * total[:, -1]) & (total[:, -1] >= 12))[inverse]


def select(az: np.ndarray, el: np.ndarray, rng: np.ndarray, sweep: np.ndarray, usable: np.ndarray) -> np.ndarray:
    fine = el < COARSE_ABOVE; scale = np.where(fine, 1.0, COARSE)
    row = np.floor((el + 10) / (STEP_EL * scale)).astype(np.int64); centre = np.clip((row + 0.5) * STEP_EL * scale - 10, -5, 89.5)
    column = np.floor((az + 180) * np.cos(np.radians(centre)) / (STEP_AZ * scale)).astype(np.int64)
    depth = np.floor(np.log(np.maximum(rng, 0.1)) / 0.15).astype(np.int64) + 50
    index = np.flatnonzero(usable); key = (((row * 4096 + column) * 256 + depth) * 2 + fine)[index]
    _, first, count = np.unique(key, return_index=True, return_counts=True)
    return np.union1d(index[first[count >= MIN_HITS]], np.flatnonzero(usable & (sweep == 0)))


def planar(values: np.ndarray) -> bytes:
    d = np.diff(np.r_[0, values.astype(np.int32)]); z = ((d << 1) ^ (d >> 31)).astype(np.uint16)
    return (z & 255).astype(np.uint8).tobytes() + (z >> 8).astype(np.uint8).tobytes()


def unplanar(raw: bytes) -> np.ndarray:
    n = len(raw) // 2; z = np.frombuffer(raw[:n], np.uint8).astype(np.int32) | np.frombuffer(raw[n:], np.uint8).astype(np.int32) << 8
    return np.cumsum((z >> 1) ^ -(z & 1))


def encode(az: np.ndarray, el: np.ndarray, rng: np.ndarray, intensity: np.ndarray, counts: np.ndarray, grid: bytes = b"") -> bytes:
    body = planar(np.rint(az / AZ)) + planar(np.rint(el / EL)) + planar(np.rint(rng / CM))
    body += np.rint(np.clip(intensity, 0, 1) * 31).astype(np.uint8).tobytes() + counts.astype("<u2").tobytes() + grid
    return gzip.compress(body, 9, mtime=0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recording", type=Path, required=True); parser.add_argument("--twin", type=Path, required=True)
    parser.add_argument("--recorded", required=True, help="recording date, YYYY-MM-DD"); parser.add_argument("--output", type=Path, default=OUT)
    args = parser.parse_args()
    points, sweep = load(args.recording); rotation = level(points); xyz = points[:, :3] @ rotation.T
    rng = np.linalg.norm(xyz, axis=1); safe = np.maximum(rng, 1e-6)
    az, el = np.degrees(np.arctan2(xyz[:, 1], xyz[:, 0])), np.degrees(np.arcsin(np.clip(xyz[:, 2] / safe, -1, 1)))
    gone = moved(xyz, sweep); chosen = select(az, el, rng, sweep, (rng > NEAR_M) & ~gone)
    total = int(sweep.max()) + 1; counts = np.bincount(sweep[chosen], minlength=total)
    report = json.loads((args.recording / "capture_report.json").read_text(encoding="utf-8"))
    with np.load(args.twin / "planning_grid.npz") as g: known, occupied, origin, cell = g["known"], g["occupied"], g["origin"], float(g["resolution"])
    floor_z = float(np.load(args.twin / "measured_map.npz")["floor_transform"][2, 3]); origin = origin - [0, 0, floor_z]
    data = encode(az[chosen], el[chosen], rng[chosen], points[chosen, 3], counts, np.packbits(known).tobytes() + np.packbits(occupied).tobytes())
    slice_z = 2
    meta = {
        "note": "a subset of the returns of one parked recording, in recorded order; LiDAR only, one viewpoint, nothing smoothed or filled in",
        "recorded": args.recorded, "shown": int(len(chosen)), "returns": int(len(points)), "sweeps": total,
        "seconds": round(report["sensor_time_span_s"], 1), "first_sweep": int(counts[0]), "first_sweep_returns": int((sweep == 0).sum()), "left_out_moving": int(gone.sum()),
        "units": {"azimuth_deg": AZ, "elevation_deg": EL, "range_m": CM, "intensity_max": 31},
        "sensor_height_m": 0.09, "rotation": np.round(rotation, 6).tolist(),
        "grid": {"shape": list(known.shape), "cell_m": cell, "origin": np.round(origin, 4).tolist(), "slice": slice_z,
                 "slice_known": int(known[:, :, slice_z].sum()), "slice_occupied": int(occupied[:, :, slice_z].sum()), "slice_cells": int(known.shape[0] * known.shape[1])},
    }
    args.output.mkdir(parents=True, exist_ok=True); (args.output / "scan.bin").write_bytes(data)
    (args.output / "scan.json").write_bytes((json.dumps(meta, indent=2) + "\n").encode())
    print(f"kept {len(chosen):,} of {len(points):,} returns from {total:,} sweeps ({gone.sum():,} moving returns left out); {len(data) / 1000:.0f} kB")


if __name__ == "__main__":
    main()
