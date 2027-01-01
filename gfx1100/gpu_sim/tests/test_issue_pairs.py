import pytest

from gpu_sim.audit.issue_pairs import compiled
from gpu_sim.audit.issue_report import report, summarize, ARCHIVE
from gpu_sim.fast import State
from gpu_sim.fast.screen import estimate
from gpu_sim.profile import load


def test_fast_path_carries_state():
    code = next(compiled(load()))[-1]
    state = State()
    for op in code:
        state.step(op)
    begin = state.clock
    for op in code:
        state.step(op)
    assert estimate(code, 2) == (state.clock-begin)/2
    for bad in ([], iter(code)):
        with pytest.raises(ValueError):
            estimate(bad)
    with pytest.raises(ValueError):
        estimate(code, 0)


def test_frozen_evidence():
    result = report(ARCHIVE)
    assert result["matches_current"]
    overlap = result["split"]["overlap"]
    for field in ("config", "body", "graph"):
        assert overlap[field]["overlap"] == 0
    holdout = result["holdout"]["estimate"]
    assert overlap["family"]["overlap"] == holdout["n"]
    assert holdout["counts"]["missed"] > 0
    assert holdout["counts"]["complete"] == 18


def test_reverse_and_unstable_are_visible():
    rows = [dict(group="a", order=order, actual=x, estimate=y,
                 stable=True, converged=True)
            for order,x,y in [("parent", 20, 10), ("a", 10, 25), ("b", 30, 25)]]
    result = summarize(rows, "estimate")
    assert result["counts"]["parent_reversed"] == 1
    assert result["counts"]["all_predicted_tie"] == 1
    assert result["counts"]["kept"] == 3
    rows[1]["stable"] = False
    result = summarize(rows, "estimate")
    assert result["counts"]["all_uncovered"] == 2
    assert result["false_prune"] is None and result["top2_recall"] is None
