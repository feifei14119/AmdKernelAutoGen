"""Frozen four-wave steady estimates. Inputs denote exact resource_probe templates."""

import re
from itertools import groupby

from .clock_model import require
from .clock_probe import FIXTURE
from .resource_probe import gemm


def runs(seq):
    return [(k, len(list(g))) for k, g in groupby(seq)]


def window(seq):
    """Return sclk per complete repeated probe window, including the loop backedge."""
    groups = runs(seq)
    require(
        seq.count("M") == 9 and max(n for k, n in groups if k == "M") <= 9,
        "requires nine independent matrices",
    )
    work = 9 * 34
    if set(seq) == {"M"}:
        return work
    if set(seq) == {"D", "M"}:
        require(seq.startswith("D") and seq.count("D") == 12, "wrong LDS shape")
        reads = [n for k, n in groups if k == "D"]
        require(len(reads) <= 3 and min(reads) >= 2, "unmeasured fragmentation")
        tail = groups[-1][1] if seq.endswith("M") else 0
        # Queue transition per separated burst; late LDS completion can extend
        # beyond the last independent matrix. Estimate only exposed cycles.
        return work + 12 + 24 * len(reads) + max(0, 42 + 5.6 * reads[-1] - 34 * tail)
    for tag in ("G", "W", "B", "S", "V", "A"):
        if set(seq) != {tag, "M"}:
            continue
        lengths = [n for k, n in groups if k == tag]
        require(
            max(lengths) <= 6 and sum(lengths) <= 9 and not (seq[0] == seq[-1] == tag),
            "unsupported burst",
        )
        if tag == "G":
            require(len(lengths) == 1, "multiple VMEM waits")
        return work + sum(
            dict(G=24 + n, W=24 + 5 * n, V=n + 1, A=2 + 5 * (n - 1), S=0, B=0)[tag] for n in lengths
        )
    raise ValueError("unmeasured window")


def schedule(k, rotated=False):
    """Rotate the first nine independent accumulators without changing reductions."""
    from .clock_probe import instrument

    require(type(k) is int and 0 <= k <= 9, "cut")

    def change(m):
        ops = (m[1] + m[3]).splitlines(True)
        if rotated:
            ops = ops[3:] + ops[:3]
        return "".join(ops[:k]) + m[2] + "".join(ops[k:])

    src, count = re.subn(
        r"((?:    v_wmma_[^\n]+\n){6})(    s_cbranch_scc1 \.Lsteady.*?\.Lcomp0\d+:\n)((?:    v_wmma_[^\n]+\n){3})",
        change,
        FIXTURE.read_text(),
        flags=re.S,
    )
    require(count == 4 and (rotated or instrument(src, "light", 20) == gemm(k, 20)), "wrong loop")
    return src


def core(src):
    """Only steady four-slot prefix schedules. Reject foreign instructions/dataflow."""
    match = re.search(r"((?:    v_wmma_[^\n]+\n)*)    s_cbranch_scc1 \.Lsteady130\n", src)
    require(match, "unknown kernel")
    k = match[1].count("v_wmma_")
    require(src in (schedule(k), schedule(k, True)), "unverified kernel body")
    # Fit cuts 2/4/8/9 only. Prior prefix6 measurements were visible during design.
    # Two 12D+9M phases and the residual overhead of the pipelined stores,
    # address updates, waits and barrier. Late publication exposes a second path.
    base = 2 * window("D" * 12 + "M" * 9) + 82
    early = max(0, 4 - k) * 12
    late = 147 - 34 * (9 - k)
    return base + early if k <= 6 else base + late
