"""The landing page's scan export keeps recorded order, real distances and nothing that moved."""
import gzip

import numpy as np

from tools import export_landing_scan as scan


def test_encoding_round_trips_within_its_stated_units():
    rng = np.random.default_rng(3); n = 500
    az, el, dist, light = rng.uniform(-180, 180, n), rng.uniform(-3, 90, n), rng.uniform(0.4, 15, n), rng.uniform(0, 1, n)
    raw = gzip.decompress(scan.encode(az, el, dist, light, np.array([200, 300])))
    for i, (values, unit) in enumerate(((az, scan.AZ), (el, scan.EL), (dist, scan.CM))):
        decoded = scan.unplanar(raw[i * 2 * n:(i + 1) * 2 * n]) * unit
        assert np.abs(decoded - values).max() <= unit / 2 + 1e-9
    assert list(np.frombuffer(raw[7 * n:7 * n + 4], "<u2")) == [200, 300]


def test_first_sweep_is_whole_then_one_return_per_step_of_view():
    az = np.r_[np.linspace(0, 2, 40), np.full(60, 90.0)]; el = np.full(100, 10.0); dist = np.full(100, 3.0)
    sweep = np.r_[np.zeros(40, int), np.repeat(np.arange(1, 7), 10)]
    chosen = scan.select(az, el, dist, sweep, np.ones(100, bool))
    assert list(chosen) == [*range(40), 40]


def test_returns_that_came_and_went_are_dropped_and_static_ones_kept():
    sweep = np.arange(600); still = np.tile([1.0, 1.0, 1.0], (600, 1)); visitor = np.tile([5.0, 5.0, 1.0], (60, 1))
    gone = scan.moved(np.r_[still, visitor], np.r_[sweep, np.arange(100, 160)])
    assert not gone[:600].any() and gone[600:].all()
