"""Controlled extra full VA cuts around independent returning operations."""

from itertools import product
import subprocess

from . import exposure as e
from . import marginal as m
from .common import require, sha
from .drain import DRAIN, KINDS, summary

GROUPS = (4, 12, 24)
BURSTS = (1, 4)
REPS = (1, 2, 3)
CUTS = ("none", "before", "after")
POLICIES = (("ds", 0, "local"), ("global", 0, "primed"), ("global", 1, "rotating"))


def panel():
    for pipe, group, b, cut, rep, space in product(
        KINDS, GROUPS, BURSTS, CUTS, REPS, ("ds", "global")
    ):
        yield (pipe, (group, b, cut), rep, space, 4)


def base(row):
    pipe, (group, b, cut), rep, space, width = row
    require(
        pipe in KINDS
        and group in GROUPS
        and b in BURSTS
        and cut in CUTS
        and rep in REPS
        and space in ("ds", "global")
        and width == 4,
        "invalid mixed drain shape",
    )
    return pipe, (group // b, b, int(pipe == "matrix")), rep * b, space, width


def timed(row):
    args = base(row)
    _, (group, b, cut), rep, _, _ = row
    stream = m.sequence(args)
    seq = []
    for j in range(rep):
        k = (group + b) * j
        if j and cut == "before":
            seq.append(DRAIN)
        seq.extend(stream[k : k + b])
        if j and cut == "after":
            seq.append(DRAIN)
        seq.extend(stream[k + b : k + b + group])
    return seq + stream[-2:]


def kernel(index, row):
    return m.kernel(index, base(row), instructions=timed(row))


def compile_probe(directory):
    rows = list(panel())
    result = e.compile_probe(directory, rows, make_kernel=kernel, body=timed)
    m.verify_alignment((directory / "bench.isa").read_text(), len(rows))
    return result


def analyze(lines):
    rows = list(panel())
    data = e.read_samples(lines, rows)
    idx = {r: i for i, r in enumerate(rows)}
    result = []
    for pipe, group, b, waves, policy in product(
        KINDS, GROUPS, BURSTS, e.WAVES, POLICIES
    ):
        space, rotate, label = policy
        series = {}
        for cut, rep in product(CUTS, REPS):
            k = idx[pipe, (group, b, cut), rep, space, 4]
            series[cut, rep] = [
                max(data[i, k, waves, rotate]) for i in range(e.WARM, e.SAMPLES)
            ]
        for cut in CUTS[1:]:
            delta = {r: e.diff(series[cut, r], series["none", r]) for r in REPS}
            result.append(
                dict(
                    pipe=pipe,
                    group=group,
                    burst=b,
                    waves=waves,
                    policy=label,
                    cut=cut,
                    by_length={str(n): summary(delta[n]) for n in REPS},
                    slope=summary([v / 2 for v in e.diff(delta[3], delta[1])]),
                    midpoint_residual=summary(
                        [
                            y - (x + z) / 2
                            for x, y, z in zip(*delta.values(), strict=True)
                        ]
                    ),
                )
            )
    return result


def collect(directory):
    hashes = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    hashes["ticks"] = sha(raw)
    return dict(
        schema="gfx1100-mixed-drain/1",
        arch="gfx1100",
        mode=2,
        tg=1,
        width_bits=128,
        profiles=list(panel()),
        waves=e.WAVES,
        samples=e.SAMPLES,
        warmup=e.WARM,
        unit="SHADER_CYCLES",
        slope_unit="cycles per additional internal full VA cut",
        reduction="max wave within TG, paired by repetition",
        artifacts=hashes,
        results=analyze(raw.read_text().splitlines()),
    )
