"""Per-wave VA_VDST retirement. Timing estimates never certify a dependency."""

import re


def deadline(tails, pipe, earliest):
    """FIFO timing within a pipe, independent completion across pipes."""
    tails[pipe] = max(tails.get(pipe, 0), earliest)
    return tails[pipe]


def guaranteed_domain(op):
    """Guide §4.7. Only recognised single TRANS32 operations get FIFO credit."""
    if re.fullmatch(r"v_(?:exp|rcp|rsq|log|sqrt|sin|cos)_f32(?:_e(?:32|64))?", op):
        return "trans32"
    return None


def evidence(samples):
    """Count visibility witnesses per ordered pipe pair, rejecting bad controls."""
    result = {}
    pipes = samples["pipes"]
    for row in samples["rows"]:
        pair = pipes[row["first"]], pipes[row["second"]]
        counts = result.setdefault(pair, dict(first_only=0, second_only=0))
        total = samples["waves"] * 32
        if sum(row[k] for k in (*counts, "both", "neither")) != total or (
            row["limit"] == 0 and row["both"] != total
        ):
            raise ValueError("invalid retirement sample or drained control")
        for name in counts:
            counts[name] += row[name]
    return result



def source_before_completion(first, second):
    """Conditional static gather rule. NOT a writeback/retirement ordering.

    Only exact full width unmodified operations are admitted by the caller.
    See §§1.4.1, 4.3.6, 4.6.9 and 5.4.4 of the GFX11 guide.
    """
    return first == second and first in {
        "v_add_nc_u32", "v_sub_nc_u32", "v_xor_b32",
        "v_wmma_f32_16x16x16_f16", "v_wmma_f32_16x16x16_bf16",
    }
