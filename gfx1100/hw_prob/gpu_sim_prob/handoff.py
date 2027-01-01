"""Mode 2 held-out read trains bracketed by independent scalar issue."""

from itertools import product
import subprocess

from . import exposure as e
from . import marginal as m
from .common import require, sha
from .drain import summary

RATES = {"vector": 8, "trans": 4, "matrix": 4}
SCALARS = (2, 8, 30)
BURSTS = (3, 4)
REPEATS = (1, 2, 3)
SIDES = ("before", "after")


def panel():
    for pipe, b, gap, side, count, space in product(
        RATES, BURSTS, SCALARS, SIDES, REPEATS, ("ds", "global")
    ):
        yield (pipe, (b, gap, side), count, space, 2)


def base(row):
    pipe, (b, gap, side), count, space, width = row
    require(pipe in RATES and b in BURSTS and gap in SCALARS and side in SIDES
            and count in REPEATS and space in ("ds", "global") and width == 2,
            "invalid handoff shape")
    return pipe, (RATES[pipe], b, int(pipe == "matrix")), count*b, space, width


def timed(row):
    args = base(row)
    _, gap, side = row[1]
    # The same independent scalar stream moves as a whole. No NOP delay
    # encoding or change to memory, computation, or counter operations.
    return m.sequence(args, **{side: [f"s_mov_b32 s43, {i}" for i in range(gap)]})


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
    index = {r: i for i, r in enumerate(rows)}
    results = []
    policies = [("ds", 0, "local"), ("global", 0, "primed"), ("global", 1, "rotating")]
    for pipe, b, gap, waves, mode in product(RATES, BURSTS, SCALARS, e.WAVES, policies):
        space, rotate, policy = mode
        series = {}
        for side in SIDES:
            for n in REPEATS:
                k = index[pipe, (b, gap, side), n, space, 2]
                series[side, n] = [max(data[i, k, waves, rotate]) for i in range(e.WARM, e.SAMPLES)]
        delta = {n: e.diff(series["before", n], series["after", n]) for n in REPEATS}
        result = dict(pipe=pipe, burst=b, scalar_count=gap, waves=waves, policy=policy,
                      by_length={str(n): summary(delta[n]) for n in REPEATS},
                      slope=summary([x / 2 for x in e.diff(delta[3], delta[1])]),
                      midpoint_residual=summary([y-(x+z)/2 for x,y,z in
                                                 zip(*delta.values(), strict=True)]))
        results.append(result)
    return results


def collect(directory):
    hashes = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    hashes["ticks"] = sha(raw)
    return dict(schema="gfx1100-handoff/1", arch="gfx1100", mode=2, tg=1, width_bits=64,
                profiles=list(panel()), waves=e.WAVES, samples=e.SAMPLES, warmup=e.WARM,
                unit="SHADER_CYCLES", slope_unit="cycles per extra train, before minus after",
                reduction="max wave within TG, paired by repetition", artifacts=hashes,
                results=analyze(raw.read_text().splitlines()))
