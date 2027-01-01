"""Opt-in LDS sensitivity analysis. Never imported by the scheduler or selection."""

from copy import copy
from math import isfinite

from ..core import digest, require
from .att_reference import evaluate

_SERIES = {"ds_load_b128": "read16", "ds_store_b128": "write16"}


def _series(samples, op, count):
    quality = samples["quality"]
    audit = quality["series"][op]
    attempts, failed = quality["attempts"], quality["failed"]
    selected, accepted, rejected = audit["selected"], audit["accepted"], audit["rejected"]
    require(
        accepted >= 3
        and accepted + len(rejected) + len(failed) == attempts
        and 1 <= selected <= attempts
        and str(selected) not in rejected
        and str(selected) not in failed,
        f"unverified issue_trace series {op}",
    )
    rows = samples["rows"][op]
    long = rows[str(count)]
    tail = long["tail_gap"]
    offsets = long["issue_offsets"]
    require(
        len(offsets) == count
        and offsets[0] == 0
        and offsets[-1] == long["last_issue"]
        and all(isfinite(b) and b >= a + 1 for a, b in zip(offsets, offsets[1:]))
        and type(tail) in (float, int)
        and isfinite(tail)
        and tail >= 1,
        f"invalid ATT issue times for {op}",
    )
    # Same paired controls as hw_prob/gpu_sim_prob/streams/calibrate.py. Shader ticks
    # only cross-check the capture, never substitute for ATT ticks.
    short = rows["16"]["shader_ticks"]
    require(short > 0, f"invalid shader time for {op}")
    slope = (long["shader_ticks"] - short) / (count - 16)
    require(isfinite(slope) and slope > 0, f"invalid shader slope for {op}")
    if op == "v_mov_b32_e32":
        require(tail == 1 and abs(slope - 1) <= 0.1, "issue_trace clock control")
    else:
        require(abs(slope - tail) <= max(0.5, slope * 0.1), f"inconsistent clocks for {op}")
    return tail


def _spacing(capture, arch, wave, grid, threads):
    # No interpolation from other_waves or unrelated widths / mixed bursts.
    s = capture["samples"]
    require(
        (arch, wave, grid, threads) == ("gfx1100", 32, 48, 128)
        and (s["arch"], s["wave"], s["grid"], s["waves_per_tg"]) == (arch, wave, grid, 4)
        and (s["traces_per_case"], s["shader_samples_per_case"]) == (24, 192),
        "requires calibrated gfx1100 wave32, 48 TG, 4 waves/TG",
    )
    _series(s, "v_mov_b32_e32", 64)
    return {opcode: _series(s, key, 32) for opcode, key in _SERIES.items()}


def _result(projection):
    paths = projection["paths"]
    return {
        "paths": paths,
        "interval": projection["priority"]
        if paths and all(p["converged"] and p["interval"] is not None for p in paths)
        else None,
    }


def diagnose(p, domain, order, fixes, profile, cfg, capture, *, arch, wave, grid, threads):
    """Compare the usual projection with a four-wave burst-spacing hypothesis.

    Pass captures.issue_trace from the matching snapshot and the actual launch
    shape. Only the b128 spacing changes. This is a sensitivity test, not a
    measurement of request completion, and never controls order or admission.
    """

    def project(model):
        return _result(evaluate(p, domain, order, fixes, model, cfg))

    result = dict(
        scope="diagnostic only",
        unit="projected ATT ticks",
        profile=profile.info["identity"],
        single=project(profile),
        four=None,
    )
    try:
        require(profile.params, "wmma_issue model unavailable")
        ops = {
            p.code[order[i]].op
            for loop in domain.get("loops", [])
            for i in loop["positions"]
            if p.code[order[i]].counter == "lgkm"
        }
        require(ops and ops <= _SERIES.keys(), "requires only b128 LDS on LGKM paths")
        spacing = _spacing(capture, arch, wave, grid, threads)
        mem = profile.params["mem"].copy()
        for op, gap in spacing.items():
            latency, _ = mem[op]
            mem[op] = [latency, gap]
        fingerprint = digest(capture)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        result["unsupported"] = str(exc)
        return result
    scenario = copy(profile)
    scenario.params = {**profile.params, "mem": mem}
    result.update(capture_sha256=fingerprint, spacing=spacing, four=project(scenario))
    return result
