"""Independent Mode 2 SALU destination, source-bank, gap and queue controls."""

from itertools import product
import subprocess

from . import exposure as e
from . import marginal as m
from .common import require, sha
from .drain import summary

WRITERS = {
    "control": "s_nop 0",
    "near": "s_mov_b32 s43, 1",
    "far": "s_mov_b32 s75, 1",
    "register": "s_mov_b32 s75, s42",
    "raw": "s_mov_b32 s40, s40",
    "distinct": "s_add_u32 s75, s40, s42",
    "same_bank": "s_add_u32 s75, s40, s41",
    "compare": "s_cmp_eq_u32 s42, 1",
}
GAPS = (0, 2, 5, 6, 7, 8, 10)
RATES = {"vector": 12, "trans": 3, "matrix": 1}
COUNTS = (1, 5, 37)
SPACES = ("ds", "global")
POLICIES = (("ds", 0, "local"), ("global", 0, "primed"), ("global", 1, "rotating"))


def panel():
    for writer, gap, space in product(WRITERS, GAPS, SPACES):
        yield "single", (writer, gap), 1, space, 1
    for pipe, n, side, length, space in product(
        RATES, COUNTS, ("before", "after"), m.LENGTHS, SPACES
    ):
        yield pipe, (side, n), length, space, 1


def base(row):
    pipe, (k, n), length, space, width = row
    require(space in SPACES and width == 1, "address shape")
    if pipe == "single":
        require(k in WRITERS and n in GAPS and length == 1, "invalid isolated probe")
        # Zero matrix operations, four chains initialized and checked as zero.
        return "matrix", (0, 1, 0), length, space, width
    require(pipe in RATES and k in ("before", "after") and n in COUNTS and length in m.LENGTHS,
            "invalid scalar overlap probe")
    return pipe, (RATES[pipe], 1, int(pipe == "matrix")), length, space, width


def timed(row):
    args = base(row)
    key, n = row[1]
    if row[0] == "single":
        instructions = m.sequence(args, before=[WRITERS[key]] + ["s_nop 0"]*n)
    else:
        instructions = m.sequence(args, **{key: [WRITERS["register"]]*n})
    # Keep the leading clock read outside every scalar-to-read gap.
    return ["s_nop 0"]*12 + instructions


def kernel(index, row):
    return m.kernel(index, base(row), instructions=timed(row), extra_clobbers=(75,))


def compile_probe(directory):
    rows = list(panel())
    result = e.compile_probe(directory, rows, make_kernel=kernel, body=timed)
    m.verify_alignment((directory / "bench.isa").read_text(), len(rows))
    return result


def contrasts():
    for space, rotate, policy in POLICIES:
        for waves in e.WAVES:
            for writer, gap in product(list(WRITERS)[1:], GAPS):
                a = ("single", (writer, gap), 1, space, 1)
                b = ("single", ("control", gap), 1, space, 1)
                yield f"single/{writer}/{gap}/{waves}/{policy}", waves, rotate, [(a, b)]
            for pipe, count in product(RATES, COUNTS):
                pairs = [
                    ((pipe, ("before", count), n, space, 1), (pipe, ("after", count), n, space, 1))
                    for n in m.LENGTHS
                ]
                yield f"stream/{pipe}/{count}/{waves}/{policy}", waves, rotate, pairs


def analyze(lines):
    rows = list(panel())
    data = e.read_samples(lines, rows)
    index = {row: i for i, row in enumerate(rows)}
    results = []
    for key, w, rot, pairs in contrasts():
        def ticks(row):
            return [max(data[i, index[row], w, rot]) for i in range(e.WARM, e.SAMPLES)]
        delta = [e.diff(ticks(a), ticks(b)) for a, b in pairs]
        d = {"key": key, "delta": [summary(x) for x in delta]}
        if len(delta) > 1:
            d.update(m.slopes(dict(zip(m.LENGTHS, delta, strict=True))))
        results.append(d)
    return results


def collect(directory):
    hashes = compile_probe(directory)
    raw = directory / "ticks"
    subprocess.run([directory / "bench", raw], check=True)
    hashes["ticks"] = sha(raw)
    return dict(schema="gfx1100-scalar-window/1", arch="gfx1100", mode=2, tg=1, width_bits=32,
                profiles=list(panel()), waves=e.WAVES, samples=e.SAMPLES, warmup=e.WARM,
                unit="SHADER_CYCLES", slope_unit="cycles per train, scalar before minus after",
                reduction="max wave within TG, paired by repetition", artifacts=hashes,
                results=analyze(raw.read_text().splitlines()))
