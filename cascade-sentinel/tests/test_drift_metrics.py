import random
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from statistical_drift_engine.drift_metrics import (
    calculate_population_stability_index,
    execute_ks_distribution_test,
)


def _nominal_revenue(n, seed=1):
    rng = random.Random(seed)
    return [round(rng.uniform(5.0, 500.0), 2) for _ in range(n)]


def test_psi_near_zero_for_identical_distributions():
    baseline = _nominal_revenue(500, seed=1)
    current = _nominal_revenue(200, seed=2)  # same distribution, different draw
    psi = calculate_population_stability_index(baseline, current)
    assert psi < 0.1


def test_psi_large_for_shifted_distribution():
    baseline = _nominal_revenue(500, seed=1)
    shifted = [round(v * 1.35, 2) for v in _nominal_revenue(200, seed=2)]
    psi = calculate_population_stability_index(baseline, shifted)
    assert psi > 0.25


def test_psi_handles_degenerate_reference():
    assert calculate_population_stability_index([100.0] * 50, [100.0] * 20) == 0.0


def test_ks_fails_to_reject_for_identical_distributions():
    baseline = _nominal_revenue(500, seed=1)
    current = _nominal_revenue(200, seed=2)
    _, p_value = execute_ks_distribution_test(baseline, current)
    assert p_value > 0.01


def test_ks_rejects_for_shifted_distribution():
    baseline = _nominal_revenue(500, seed=1)
    shifted = [round(v * 1.35, 2) for v in _nominal_revenue(200, seed=2)]
    statistic, p_value = execute_ks_distribution_test(baseline, shifted)
    assert p_value < 0.01
    assert statistic > 0
