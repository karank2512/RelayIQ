"""Isotonic calibrator tests: monotonicity, ECE non-increase on the fit set, round-trip."""

import random

import pytest

from relayiq.engines.calibrate import (
    IsotonicCalibrator,
    expected_calibration_error,
    reliability_table,
)


def test_monotone_over_grid():
    rng = random.Random(7)
    pairs = [(rng.random(), rng.random() < x * 0.5) for x in [rng.random() for _ in range(200)]]
    cal = IsotonicCalibrator().fit(pairs)
    grid = [i / 100 for i in range(101)]
    preds = [cal.predict(x) for x in grid]
    assert all(a <= b + 1e-12 for a, b in zip(preds, preds[1:], strict=False))


def test_ece_not_worse_after_fit():
    rng = random.Random(11)
    # scores skew high vs true accuracy -> miscalibrated input
    pairs = [(0.5 + 0.45 * rng.random(), rng.random() < 0.45) for _ in range(300)]
    cal = IsotonicCalibrator().fit(pairs)
    ece_before = expected_calibration_error(pairs)
    ece_after = expected_calibration_error([(cal.predict(c), ok) for c, ok in pairs])
    assert ece_after <= ece_before


def test_perfect_scores_fit_perfectly():
    pairs = [(0.3, False)] * 10 + [(0.9, True)] * 10
    cal = IsotonicCalibrator().fit(pairs)
    assert cal.predict(0.3) == pytest.approx(0.0)
    assert cal.predict(0.9) == pytest.approx(1.0)
    assert cal.predict(0.6) == pytest.approx(0.5)  # midpoint between blocks


def test_ties_pool_to_frequency():
    pairs = [(0.9, True), (0.9, False), (0.9, False)]
    cal = IsotonicCalibrator().fit(pairs)
    assert len(cal.blocks) == 1
    assert cal.predict(0.9) == pytest.approx(1 / 3)


def test_round_trip_dict():
    pairs = [(0.2, False), (0.7, True), (0.9, False)]
    cal = IsotonicCalibrator().fit(pairs)
    again = IsotonicCalibrator.from_dict(cal.to_dict())
    assert again.blocks == cal.blocks
    for x in [0.0, 0.35, 0.8, 1.0]:
        assert again.predict(x) == pytest.approx(cal.predict(x))


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        IsotonicCalibrator().fit([])
    with pytest.raises(ValueError):
        IsotonicCalibrator().fit([(1.5, True)])
    with pytest.raises(ValueError):
        IsotonicCalibrator().predict(0.5)
    with pytest.raises(ValueError):
        IsotonicCalibrator.from_dict({"type": "other"})


def test_out_of_range_score_clamps():
    cal = IsotonicCalibrator().fit([(0.4, False), (0.8, True)])
    assert cal.predict(-0.5) == cal.blocks[0].mean
    assert cal.predict(1.5) == cal.blocks[-1].mean


def test_reliability_table_shape():
    t = reliability_table([(0.05, False), (0.95, True)])
    assert len(t) == 10
    assert t[0]["n"] == 1 and t[9]["n"] == 1
    assert sum(b["n"] for b in t) == 2
