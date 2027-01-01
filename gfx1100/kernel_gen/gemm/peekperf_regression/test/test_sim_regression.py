from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from peekperf_regression.sim_regression import load, paired_fit, paired_loops, verify_baseline


def test_baseline_integrity():
    verify_baseline()


def test_paired_replay():
    result = paired_loops(load())
    assert result["count"] == 38
    assert all(row["converged"] for row in result["rows"])
    assert all(row["sclk_per_k"] == row["frozen_sclk_per_k"] for row in result["rows"])
    assert result["mean_error"] < result["prior_mean_error"]
    with pytest.raises(ValueError):
        paired_fit([{}] * 3, 6)
