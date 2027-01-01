"""Explicit dual-clock sensitivity. Never mutate or silently recalibrate a profile."""

from copy import deepcopy
from math import isfinite
from statistics import median

from .profile import check, digest
from .traffic_model import LEVELS


def _positive(x):
    return type(x) in (int, float) and isfinite(x) and x > 0


def at_point(p, *, gfx_mhz, reference_mhz, read_ns=None, chip_read_gbs=None):
    """Compile once for simulate, create_state and fast.Model.

    read_ns is the *part* of the read base assumed invariant in physical time.
    The remainder, return port, issue, LDS and arithmetic stay in shader cycles.
    reference_mhz is an explicit assumption about the source calibration, not
    necessarily the card's advertised boost clock.
    """
    check("operating_point" not in p, "project the original profile only")
    check(_positive(gfx_mhz) and _positive(reference_mhz), "invalid shader MHz")
    read_ns = {} if read_ns is None else read_ns
    chip_read_gbs = {} if chip_read_gbs is None else chip_read_gbs
    for rates in (read_ns, chip_read_gbs):
        check(isinstance(rates, dict) and rates.keys() <= set(LEVELS)
              and all(map(_positive, rates.values())), "invalid memory quantity")
    # The hot path has a distinct per-SIMD return port without a chip arbiter.
    check("GL0" not in chip_read_gbs, "GL0 has no shared chip rate")
    q = deepcopy(p)
    q["clock_MHz"] = gfx_mhz
    q["read_chase_cycles"] = q["chase_cycles"].copy()
    traffic = q.get("traffic", {})
    for level, ns in read_ns.items():
        fields = [(q["read_chase_cycles"], level)]
        if level in traffic.get("read", {}):
            fields.append((traffic["read"][level], "base"))
        if level == "GL0" and "hot_read" in q["assumptions"]:
            fields.append((q["assumptions"]["hot_read"], "base"))
        for record, key in fields:
            fixed_cycles = record[key] - ns * reference_mhz / 1000
            check(fixed_cycles >= 0, f"{level} physical component exceeds reference base")
            value = record[key] + ns * (gfx_mhz - reference_mhz) / 1000
            check(_positive(value), "invalid projected delay")
            record[key] = value
    for level, gbs in chip_read_gbs.items():
        check(level in traffic.get("read", {}), "no chip read model for level")
        # At full grid, seconds/line at the chip rate times WGP count.
        cost = q["line_bytes"] * q["wgp"] * gfx_mhz / 1000 / gbs
        check(_positive(cost), "invalid projected service")
        traffic.setdefault("share", {})[level] = cost
    q["operating_point"] = dict(
        status="hypothesis", reference_profile=digest(p), gfx_mhz=gfx_mhz,
        reference_mhz=reference_mhz, read_ns=dict(read_ns), chip_read_gbs=dict(chip_read_gbs),
        unknown=["cache hit levels", "memory and fabric clock response",
                 "contention outside measured traffic envelope"],
    )
    return q


def _spread(values, limit):
    center = median(values)
    return center > 0 and max(abs(x / center - 1) for x in values) <= limit


def _pairs(capture):
    """Compare adjacent lengths in the provider's ABBA order, not marginal medians."""
    groups = {}
    for r in capture["rows"]:
        key = (r["family"], r["working_set_bytes"], r["waves"], r["phase"])
        groups.setdefault(key, []).append(r)
    for key, rows in groups.items():
        a, b = sorted(rows, key=lambda r: r["operations"])
        delta = b["operations"] - a["operations"]
        scale = 1e6 / capture["ref_khz"]
        cycles, ns = [], []
        for x, y in zip(a["samples"], b["samples"], strict=True):
            cycles.append((y["cycles"] - x["cycles"]) / delta)
            ns.append((y["ticks"] - x["ticks"]) * scale / delta)
        clocks = [x["cycles"] * 1000 / (x["ticks"] * scale)
                  for row in rows for x in row["samples"]]
        yield key, dict(clock_stable=a["stable"] and b["stable"],
                        gfx_mhz=clocks, sclk_per_op=cycles, ns_per_op=ns,
                        operations=[a["operations"], b["operations"]])


def observations(captures):
    """Independent replay, retaining every rejected pair and every slope."""
    from hw_prob.gpu_sim_prob.operating_point import validate

    check(len(captures) >= 2, "need repeated operating point captures")
    groups = {}
    identity, sources, sample_ids = set(), [], set()
    for capture in captures:
        validate(capture)
        identity.add((capture["pci"], capture["ref_khz"], capture["source_sha256"]))
        sources.append(digest(capture))
        sample_ids.add(digest(sorted(digest(r["samples"]) for r in capture["rows"])))
        for key, samples in _pairs(capture):
            groups.setdefault(key, []).append(samples)
    check(len(identity) == 1, "different device, clock or source")
    check(len(sample_ids) == len(captures), "duplicate capture")
    points = []
    for (kind, span, waves, phase), runs in sorted(groups.items()):
        reasons, metrics = [], {}
        if not all(r["clock_stable"] for r in runs):
            reasons.append("clock drift or spread within a window length")
        for field, limit in (("gfx_mhz", .05), ("sclk_per_op", .10), ("ns_per_op", .10)):
            values = [v for r in runs for v in r[field]]
            # A negative first difference signals a regime change, not zero latency.
            if not _spread(values, limit):
                reasons.append("nonpositive or unstable " + field)
            metrics[field] = [min(values), median(values), max(values)]
        row = dict(family=kind, working_set_bytes=span, grid_waves=waves, phase=phase,
                   runs=runs, ranges=metrics, eligible=not reasons, rejected=reasons)
        if kind == "vmem":
            # Schema v1: one random-cycle permutation of 128 B lines; each
            # wave traverses a disjoint segment until the permutation wraps.
            row["touched_bytes_per_dispatch"] = [
                min(span, n * 128 * waves) for n in runs[0]["operations"]
            ]
        points.append(row)
    binaries = [c["binary_sha256"] for c in captures]
    warnings = ["chain differences include loop, waits and address dependencies",
                "grid waves do not establish concurrent residency or cache hits",
                "min/median/max are observations, not confidence bounds or clock locks"]
    if len(set(binaries)) > 1:
        warnings.append("distinct host binaries; matching source does not prove identical ISA")
    return dict(status="diagnostic_only", sources=sources, pci=captures[0]["pci"],
                binaries=binaries, warnings=warnings,
                points=points, eligible=sum(r["eligible"] for r in points))


def clock_scan(p, *, captures, base, loop=None):
    """Replay an optional independent ISA path at observed effective clocks."""
    from .api import analyze
    from .profile import read
    from hw_prob.gpu_sim_prob.common import sha
    from hw_prob.gpu_sim_prob.operating_point import parse

    check(isinstance(captures, list), "need capture paths")
    data = []
    for f in captures:
        path = base / f
        record = read(path)
        manifest = read(path.with_name("manifest.json"))
        check(manifest["kind"] == "operating_point" and manifest["files"][path.name] == sha(path)
              and manifest["sources"]["operating_point.hip"] == record["source_sha256"],
              "capture digest mismatch")
        raw = path.with_name("windows.txt").read_text().splitlines()
        try:
            replay = parse(raw, record["binary_sha256"])
        except StopIteration as exc:
            raise ValueError("truncated capture") from exc
        check(digest(replay) == digest(record), "raw capture mismatch")
        data.append(record)
    result = observations(data)
    if loop is not None:
        check(loop.get("kind", "loop") == "loop" and "operating_point" in loop,
              "supply an independent loop and its operating point assumptions")
        point = loop["operating_point"]
        check("gfx_mhz" not in point, "clock scan supplies observed gfx_mhz")
        at_point(p, gfx_mhz=point["reference_mhz"], **point)
        for row in result["points"]:
            if not row["eligible"]:
                continue
            row["projections"] = []
            for mhz in row["ranges"]["gfx_mhz"]:
                spec = dict(loop, operating_point=dict(point, gfx_mhz=mhz))
                r = analyze(spec, p, base=base)
                row["projections"].append({
                    k: r[k] for k in ("source", "model", "profile", "operating_point",
                                      "configuration", "period", "estimated_period_ns",
                                      "converged", "warnings")
                })
    return result
