"""
Statistical Drift Detection Mechanics
(PDD Section 8 -- Cascade Data Sentinel, Statistical Drift Engine)

Two independent, complementary drift signals computed between a fixed
baseline reference window and a rolling current window of the same
numeric field:

  - Population Stability Index (PSI): decile-binned distribution
    distance. Conventional reading: < 0.1 no significant shift,
    0.1-0.25 moderate shift, > 0.25 significant shift.
  - Two-sample Kolmogorov-Smirnov test: nonparametric test of whether
    the two samples were drawn from the same distribution.

Pure functions, no I/O -- unit-tested directly, same "safety net before
touching the streaming stack" philosophy as worker/validator.py and
worker/lineage.py in Phase 0.
"""

import numpy as np
from scipy import stats

PSI_EPSILON = 1e-4  # floor for zero-count bins so log() never blows up


def calculate_population_stability_index(reference: list, current: list, bins: int = 10) -> float:
    """
    Bin edges are cut from the REFERENCE window's deciles, so the
    baseline is by construction perfectly balanced across bins; PSI then
    purely reflects how much of the current window's mass has moved
    across those same edges.
    """
    reference = np.asarray(reference, dtype=float)
    current = np.asarray(current, dtype=float)

    quantiles = np.linspace(0, 100, bins + 1)
    edges = np.unique(np.percentile(reference, quantiles))
    if edges.size < 3:
        return 0.0  # degenerate reference distribution (e.g. all-identical values) -- nothing to compare

    edges[0] = -np.inf
    edges[-1] = np.inf

    ref_counts, _ = np.histogram(reference, bins=edges)
    cur_counts, _ = np.histogram(current, bins=edges)

    ref_pct = np.clip(ref_counts / max(len(reference), 1), PSI_EPSILON, None)
    cur_pct = np.clip(cur_counts / max(len(current), 1), PSI_EPSILON, None)

    return float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))


def execute_ks_distribution_test(reference: list, current: list) -> tuple:
    """Two-sample KS test between the two windows. Returns (statistic, p_value)."""
    result = stats.ks_2samp(reference, current)
    return float(result.statistic), float(result.pvalue)
