"""Exact conservative nonparametric interval for paired median ratios."""

import math
from statistics import median

from .core import require


def validate(policy):
    require(
        policy["method"] == "paired_sign_v1"
        and policy["pair_order"] == "balanced_random"
        and policy["primary"] in ("latency_us", "core_sclk")
        and policy["direction"] == "lower",
        "policy",
    )
    for k in ("confirm_pairs", "max_confirmations", "seed"):
        require(type(policy[k]) == int, "integer policy " + k)
    require(
        2 <= policy["confirm_pairs"] <= 512
        and policy["max_confirmations"] > 0
        and 0 < policy["family_alpha"] < 1
        and 0 < policy["regression_ratio_floor"] <= 1
        and 1 <= policy["min_speedup_ratio"] < math.inf,
        "invalid confidence policy",
    )


def compare(pairs, policy):
    validate(policy)
    n = len(pairs)
    require(n == policy["confirm_pairs"], "incomplete pairs")
    require(
        all(len(pair) == 2 and all(math.isfinite(t) and t > 0 for t in pair) for pair in pairs),
        "invalid timing",
    )
    ratios = sorted(a / b for a, b in pairs)
    tail = policy["family_alpha"] / (2 * policy["max_confirmations"])
    rank = 0
    cumulative = 0
    for j in range(n // 2):
        cumulative += math.comb(n, j)
        if cumulative / 2**n > tail:
            break
        rank = j + 1
    lo, hi = (ratios[rank - 1], ratios[-rank]) if rank else (None, None)
    verdict = "INCONCLUSIVE"
    if rank and lo > policy["min_speedup_ratio"]:
        verdict = "WIN"
    if rank and hi < policy["regression_ratio_floor"]:
        verdict = "LOSS"
    unit = "sclk" if policy["primary"] == "core_sclk" else "us"
    return {
        "verdict": verdict,
        "ratio": median(ratios),
        "interval": [lo, hi],
        "rank": rank,
        f"baseline_{unit}": median(a for a, b in pairs),
        f"candidate_{unit}": median(b for a, b in pairs),
    }
