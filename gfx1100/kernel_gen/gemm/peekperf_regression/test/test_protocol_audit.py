"""Synthetic crossover data, no cards, historical candidate IDs or benchmark data."""
from copy import deepcopy

import pytest

from peekperf_regression.diagnostics.protocol_audit import compare_panel


def panel():
    policy = dict(method="paired_sign_v1", primary="core_sclk", direction="lower",
                  pair_order="balanced_random", confirm_pairs=20, seed=1,
                  max_confirmations=8, family_alpha=.05, min_speedup_ratio=1.01,
                  regression_ratio_floor=.99)
    arms = [[dict(position=i if j % 2 == 0 else 3-i,
                  p50=time, point=dict(outer_ns=time, effective_mhz=1000., khz=100000))
             for j in range(policy["confirm_pairs"])] for i, time in enumerate([100, 100, 90, 90])]
    return arms, policy


def test_two_controls_and_unchanged_pair_rule():
    arms, policy = panel()
    result = compare_panel(arms, policy)
    assert result["comparable"] and all(result["aa"])
    assert result["pairs"] == [dict(cycles="WIN", outer="WIN")] * 2
    shifted = deepcopy(arms)
    for s in shifted[3]:
        s["point"]["effective_mhz"] *= 1.2
    result = compare_panel(shifted, policy)
    assert not result["comparable"] and result["aa"] == [True, False]


def test_reject_unbalanced_crossover():
    arms, policy = panel()
    with pytest.raises(ValueError, match="missing crossover arm"):
        compare_panel(arms[:-1], policy)
    arms[0][1]["position"] = 0
    with pytest.raises(ValueError, match="unbalanced"):
        compare_panel(arms, policy)


def test_short_and_legacy_archives_are_not_interchangeable():
    from peekperf_regression.diagnostics.protocol_audit import recorded_protocols
    short = {"short": "rotating-dual-clock-auto5-v3"}
    legacy = dict(short, long="rotating-dual-clock-auto5-v4")
    assert recorded_protocols({}) == legacy
    context = dict(manifests=["a", "b"], protocols=short, order=["short"])
    assert recorded_protocols(context) == short
    assert recorded_protocols(dict(context, protocols=legacy, order=["long", "short"])) == legacy
    with pytest.raises(ValueError, match="protocol drift"):
        recorded_protocols(dict(context, protocols=legacy))
    with pytest.raises(ValueError, match="protocol drift"):
        recorded_protocols(dict(context, protocols={"short": legacy["long"]}))
