"""Predeclared comparability guards for dual-clock online panels."""
import os
from math import isfinite
from statistics import median

from asm_opt.core import require
from asm_opt.micro.feedback import paired

PROTOCOL = "rotating-dual-clock-v2"
SHORT_AUTO = "rotating-dual-clock-auto5-v3"
AUTO = "rotating-dual-clock-auto5-v4"
AUTO_MODES = (SHORT_AUTO, AUTO)
# Search is versioned separately: independent panel protocol stays unchanged.
FEEDBACK = "paired-feedback/1"
SHORT_SEARCH = "auto5-search-short-v1"
SETTLED_SEARCH = "auto5-search-settled-v1"


def protocol(point):
    if "gap_us" not in point:
        return PROTOCOL
    return AUTO if point.get("settle_ms") == 40 else SHORT_AUTO


def verify_cadence(point, mode):
    require(protocol(point) == mode, "changed clock protocol")
    if mode == SHORT_AUTO:
        copies = point["copies"]
        require("settle_ms" not in point
                and type(point["gap_us"]) is int and point["gap_us"] >= 5000
                and type(copies) is int and copies > 0
                and isfinite(point["warm_ms"]) and point["warm_ms"] > 0
                and type(point["warmed"]) is int
                and point["warmed"] == ((128 + copies - 1) // copies) * copies,
                "expected minimum complete-ring AUTO warmup")
    if mode == AUTO:
        require(point["gap_us"] >= 5000 and point["warm_ms"] >= 40
                and point["warmed"] >= max(128, point["copies"])
                and point["warmed"] % point["copies"] == 0, "invalid confirmation warmup")



def verify_search(rec, cfg):
    """Reject a cadence change even in a non-promoted or screened-out row."""
    if "feedback_protocol" in cfg:
        require(cfg["feedback_protocol"] == FEEDBACK and cfg.get("search_protocol") == SHORT_SEARCH,
                "unknown feedback protocol")
        require(all("_feedback" not in row for row in rec["rows"]), "unexpected feedback override")
    if "search_protocol" not in cfg:
        return  # historical searches have no explicit search protocol
    require((cfg["search_protocol"], cfg["protocol"]) in ((SHORT_SEARCH, SHORT_AUTO), (SETTLED_SEARCH, AUTO)),
            "unknown search protocol")
    copies = rec["base"]["rotation"]["copies"]

    def check(samples):
        require(samples, "missing search samples")
        for sample in samples:
            point = sample["point"]
            verify_cadence(point, cfg["protocol"])
            require(point["copies"] == copies, "search rotation drift")

    for key in ("asm_screen", "asm_confirm", "incumbent_confirm"):
        check(rec[key])
    for row in rec["rows"]:
        check(row["screen"])
        if row["confirmed"]:
            check(row["confirm"])


def auto_requested():
    standard = "GFX1100_STANDARD_MHZ" in os.environ
    mode = os.environ.get("GFX1100_CLOCK_POLICY", "standard" if standard else "auto")
    require(mode in ("auto","manual","standard") and (mode=="standard") == standard,
            "invalid or conflicting clock policy")
    return mode == "auto"


def measure(device, root, task, resume=False):
    from clock_control import lease, device as drm
    from clock_control.lock_server import STATE, POLICY
    from asm_opt.core import read
    if not auto_requested():
        return lease.guarded(device, root, task, resume=resume)
    if resume:
        job = read(root/"job.json")
        require(job.get("timing") == SHORT_AUTO and job.get("search_protocol") == SHORT_SEARCH,
                "AUTO search cadence changed, start a new batch")
    pci = os.environ.get("GPU_PCI", "0000:03:00.0")
    with drm(pci) as (ctx,path):
        require(not STATE.exists() and ctx.state()==0 and (path/POLICY).read_text().strip()=="auto",
                "requested AUTO, found an active clock manager or other policy")
    print("AUTO 未锁频，批前等待 5 ms，预排布、搜索和独立确认均短预热。自动调频可能影响排序。", flush=True)
    task(None)
    return None


def close(a, b, tolerance=0.05):
    return 0 < min(a, b) and max(a, b) <= (1 + tolerance) * min(a, b)


def comparable(a, b):
    """No post hoc dropping of individual blocks or slower observations."""
    if "point" not in a[0]:
        return True  # v1 replay
    def profile(samples):
        mhz = [s["point"]["effective_mhz"] for s in samples]
        center = median(mhz)
        split = len(mhz) // 2
        groups = [mhz[:split], mhz[split:]]
        stable = (close(*map(median, groups)) and
                  sum(close(x, center, .10) for x in mhz) >= .90 * len(mhz))
        memory = [s["mclk_after_hz"] for s in samples if s.get("mclk_after_hz")]
        return center, stable, median(memory) if memory else None

    x, sx, mx = profile(a)
    y, sy, my = profile(b)
    return (sx and sy and close(x, y) and (not mx or not my or close(mx, my))
            and len({s["point"]["khz"] for s in a + b}) == 1)


def corroborate(result, a, b, policy):
    if "point" not in a[0]:
        return result
    outer = paired(*[[s["point"]["outer_ns"] / 1000 for s in group]
                     for group in (a, b)], dict(policy, primary="latency_us"))
    return dict(result, outer=outer, comparable=comparable(a, b))


def win(result):
    return (result["verdict"] == "WIN" and result.get("comparable", True)
            and result.get("outer", result)["verdict"] == "WIN")


def aa_ok(aa):
    return (aa["verdict"] == "INCONCLUSIVE" and
            ("outer" not in aa or (aa["comparable"] and aa["outer"]["verdict"] == "INCONCLUSIVE"
             and close(aa["ratio"], 1) and close(aa["outer"]["ratio"], 1))))


def describe(row, panels, j):
    groups = [p["samples"][j] for p in panels]
    if "point" not in groups[0][0]:
        return {}
    samples = groups[0] + groups[1]
    ns = median(s["point"]["outer_ns"] for s in samples)
    memory = [s["mclk_after_hz"] for s in samples if s.get("mclk_after_hz")]
    return dict(protocol=protocol(samples[0]["point"]), outer_ns=ns,
                outer_tflops=2 * row["m"] * row["n"] * row["k"] / ns / 1000,
                effective_mhz=median(s["point"]["effective_mhz"] for s in samples),
                mclk_after_hz=median(memory) if memory else None,
                eligible=all(p["stable"] for p in panels) and comparable(*groups))


MIXED_BAND = "largest-pairwise-1.05-v1"


def comparable_finals(finals, band=None):
    """Choose by clock evidence alone, before inspecting any throughput."""
    require(band in (None, MIXED_BAND), "unknown cross-design clock policy")

    valid = [x for x in finals if x.get("eligible", True)]
    require(valid, "no stable dual-clock result; inspect A/A and operating points")
    if band == MIXED_BAND:
        require(valid[0]["protocol"] in AUTO_MODES and all(r["protocol"] == valid[0]["protocol"] for r in valid), "expected AUTO clocks")
        points = sorted(r["effective_mhz"] for r in valid)
        require(all(0 < f < float("inf") for f in points), "bad clock evidence")
        center = median(points)
        # A contiguous interval contains every intermediate eligible point.
        # Its extreme values must themselves be comparable.
        def key(low):
            group = [f for f in points if low <= f and close(low, f)]
            mid = median(group)
            return (-len(group), group[-1] / low, abs(mid - center), low)

        low = min(set(points), key=key)
        return [r for r in valid if low <= r["effective_mhz"] and close(low, r["effective_mhz"])]
    if "protocol" in valid[0]:
        # Across different problems SCLK is comparable only in one clock band.
        # Do not let a lone low-clock outlier determine that band.
        center = median(r["effective_mhz"] for r in valid)
        valid = [r for r in valid if close(r["effective_mhz"], center)]
        require(valid, "no common operating point across finalists")
    return valid


def best_of(finals, band=None):
    return max(comparable_finals(finals, band), key=lambda x: x["rate"])


def feedback_task(cfg, records, task):
    symbol, history, rnd, n, fast = task
    if not history or "feedback_protocol" not in cfg:
        return task
    states = [r for r in records if r["symbol"] == symbol and r["round"] < rnd]
    return symbol, _view(cfg, states, history), rnd, n, fast


def final_history(cfg, records, symbol):
    states = [r for r in records if r["symbol"] == symbol]
    return _view(cfg, states, [x for r in states for x in r["rows"]])


def _view(cfg, states, history):
    """Project ranking evidence only. Never overwrite a trial or its promotion."""
    if "feedback_protocol" not in cfg or not states:
        return history
    require(cfg["feedback_protocol"] == FEEDBACK, "unknown feedback protocol")
    from asm_opt.micro.feedback import ranking_view
    return ranking_view(states, history, comparable)
