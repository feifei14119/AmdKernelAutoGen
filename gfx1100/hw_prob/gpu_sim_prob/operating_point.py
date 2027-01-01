"""Dual-clock gfx1100 dependency windows. No workload or simulator imports."""

from pathlib import Path
from statistics import median
import re
import subprocess

from .common import CORE, require, sha

SCHEMA = "gfx1100-operating-point/1"
SOURCE = Path(__file__).with_suffix(".hip")
SPANS = (0, 128, 8192, 1 << 20, 1 << 28)
WAVES = (1, 64)
LENGTH = {"valu": 4096, "lds": 512, "vmem": 64}
PHASES = ("initial", "loaded")
ORDER = (1, 2, 2, 1) * 4


def family(span):
    return {0: "valu", 128: "lds"}.get(span, "vmem")


def summarize(samples, ref_khz):
    """Each ratio is within one wave. Never divide unrelated marginal medians."""
    require(type(samples) is list and len(samples) == 8, "window count")
    cycles, ns, mhz = [], [], []
    for x in samples:
        require(type(x) is dict and set(x) == {"cycles", "ticks"}, "bad sample")
        c, t = x["cycles"], x["ticks"]
        require(type(c) is int and type(t) is int and c > 0 and t > 0, "bad clocks")
        elapsed = t * 1e6 / ref_khz
        # REALTIME encloses both SCLK reads. Below 4 GHz the outer
        # interval must fit in one 20-bit counter revolution.
        require(elapsed < 250000 and c <= 4 * elapsed, "clock wrap or envelope")
        cycles.append(c)
        ns.append(elapsed)
        mhz.append(1000 * c / elapsed)
    center = median(mhz)
    spread = (max(mhz) - min(mhz)) / center
    drift = abs(median(mhz[:4]) - median(mhz[4:])) / center
    return dict(sclk=median(cycles), ns=median(ns), gfx_mhz=center,
                spread=spread, drift=drift, stable=spread <= .05 and drift <= .02)


def validate(data):
    """Check complete coverage, same-window units and all derived statistics."""
    require(type(data) is dict and data.get("schema") == SCHEMA and
            data.get("arch") == "gfx1100", "wrong observation format")
    require(re.fullmatch(r"\d+:\d+:\d+", str(data.get("pci"))) and
            re.fullmatch("[0-9a-f]{64}", str(data.get("binary_sha256"))) and
            data.get("source_sha256") == sha(SOURCE), "missing or wrong probe identity")
    khz = data.get("ref_khz")
    require(type(khz) is int and 0 < khz < 10000000, "invalid wall clock")
    cal = data.get("reference_check")
    fields = ("ticks", "lower_ns", "upper_ns")
    require(type(cal) is dict and all(type(cal.get(k)) is int for k in fields), "missing reference")
    lo, hi = cal["lower_ns"], cal["upper_ns"]
    # Host monotonic can be slewed by timekeeping. Reject a wrong clock
    # rate and a host interval too noisy to distinguish a 1% scale error.
    require(lo >= 90_000_000 and 0 < hi-lo < .005*lo and
            .999*lo <= cal["ticks"] * 1e6 / khz <= 1.001*hi, "inconsistent reference clock")
    rows = data.get("rows")
    require(type(rows) is list and len(rows) == len(SPANS)*len(WAVES)*4, "missing rows")
    remaining = {(s, w, p, k * LENGTH[family(s)])
                 for s in SPANS for w in WAVES for p in PHASES for k in (1, 2)}
    warmed = {}
    for row in rows:
        require(type(row) is dict, "row format")
        span, waves, phase, n = (row.get(k) for k in ("working_set_bytes", "waves", "phase", "operations"))
        key = span, waves, phase, n
        require(all(type(v) is int for v in (span, waves, n)) and type(phase) is str
                and key in remaining and row.get("family") == family(span), "duplicate or unexpected row")
        remaining.remove(key)
        count, dt = row.get("warm_dispatches"), row.get("warm_ns")
        require(type(count) is int and type(dt) is int and dt >= 0 and
                ((phase == "loaded" and dt >= 100_000_000 and count > 0 and count % 32 == 0)
                 or (phase == "initial" and count == 0)), "bad conditioning")
        require(warmed.setdefault(key[:3], (count, dt)) == (count, dt), "mismatched conditioning")
        for k, v in summarize(row.get("samples"), khz).items():
            require(type(row.get(k)) is type(v) and row[k] == v, f"inconsistent {k}")
    return data


def parse(lines, binary_sha):
    lines = iter(lines)
    arch, rate, pci, ticks, lower, upper = next(lines).split()
    khz = int(rate)
    rows = []
    for span in SPANS:
        for waves in WAVES:
            for i, phase in enumerate(PHASES):
                grouped = {1: [], 2: []}
                kind = family(span)
                warm = None
                for k in ORDER:
                    row = tuple(map(int, next(lines).split()))
                    require(row[:4] == (span, waves, i, k*LENGTH[kind]) and len(row) == 8, "panel order")
                    require(warm is None or warm == row[4:6], "warm-up changed")
                    warm = row[4:6]
                    grouped[k].append(dict(cycles=row[6], ticks=row[7]))
                for k, samples in grouped.items():
                    rows.append(dict(family=kind, working_set_bytes=span, waves=waves,
                                     phase=phase, operations=k*LENGTH[kind], warm_dispatches=warm[0],
                                     warm_ns=warm[1], samples=samples, **summarize(samples, khz)))
    require(next(lines, None) is None, "extra sample")
    return validate(dict(schema=SCHEMA, arch=arch, pci=pci, ref_khz=khz,
                         reference_check=dict(ticks=int(ticks), lower_ns=int(lower), upper_ns=int(upper)),
                         source_sha256=sha(SOURCE), binary_sha256=binary_sha, rows=rows))


def collect(directory):
    exe = directory / "operating_point"
    subprocess.run([CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2", SOURCE, "-o", exe], check=True)
    raw = directory / "windows.txt"
    with raw.open("x") as f:
        subprocess.run([exe], check=True, stdout=f)
    return parse(raw.read_text().splitlines(), sha(exe))
