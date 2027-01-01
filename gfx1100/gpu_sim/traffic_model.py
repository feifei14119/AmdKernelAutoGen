"""Offline identification and service accounting for coalesced traffic."""

from statistics import median

LEVELS = ("GL0", "GL1", "GL2", "MALL", "DRAM")


def clocks(rows):
    seen = set()
    for r in rows:
        c = r["spec"]
        key = tuple(sorted(c.items()))
        if key in seen or c["split"] != "train":
            raise ValueError("duplicate or held out traffic")
        seen.add(key)
        a, b, d = r["points"]
        if (
            len(a) != 5
            or len(b) != 5
            or len(d) != 5
            or min(a + b + d) <= 0
            or max(a + b + d) >= 524288
        ):
            raise ValueError("invalid traffic capture")
        lo = c["lo"]
        samples = [(y - x) / (2 * lo) for x, y in zip(a, d)]
        v = median(samples)
        samples.extend([(median(b) - median(a)) / lo, (median(d) - median(b)) / lo])
        if v > 0 and max(abs(t / v - 1) for t in samples) <= 0.05:
            yield c, v


def bandwidth(p, level, active, store=False):
    """Time per cache line at equal share of a measured chip bandwidth."""
    key = level.lower() + ("_write_GBs" if store else "_read_GBs")
    return p["line_bytes"] * active * p["clock_MHz"] / 1000 / p[key] if key in p else 0


def identify_depth(rows, p):
    observations = {name: [] for name in LEVELS}
    for c, v in clocks(rows):
        n = c["n"]
        if n not in (1, 4, 8, 16, 32, 40, 48) or c["kind"] != "read" or c["waves"] != 1:
            raise ValueError("unexpected depth control")
        level = c["level"]
        lines = n * c["width"] // 4
        if lines * bandwidth(p, level, c["blocks"]) <= p["chase_cycles"][level]:
            observations[level].append((lines, v))
    model = {}
    for level, points in observations.items():
        if len(points) < 5:
            raise ValueError("insufficient stable depths for " + level)
        # Robust line fit; use well separated sizes to suppress small alignment effects.
        slopes = [(y2 - y) / (x2 - x) for x, y in points for x2, y2 in points if x2 - x >= 8]
        spacing = max(1, median(slopes))
        # Address pair, vmcnt drain, loop decrement/compare and taken branch.
        base = median(y - x * spacing for x, y in points) - 6 - p["assumptions"]["backedge"]
        if not (0 < base and 1 <= spacing < 16):
            raise ValueError("unidentified return cost")
        model[level] = dict(base=round(base), spacing=round(spacing, 3), stable=len(points))
    return model


def identify_share(rows, p):
    """Derive saturation costs only from aligned, fully distributed training runs."""
    rates = {k: [] for k in ("GL0", "MALL", "DRAM")}
    for c, v in clocks(rows):
        level = c["level"]
        if c["waves"] not in (1, 4, 8, 16) or c["n"] not in (2, 4) or c["kind"] != "read":
            raise ValueError("unexpected contention training point")
        if level not in rates:
            continue
        lines = c["groups"] * c["waves"] * c["n"] * c["width"] // 4
        # At high load, elapsed time per line approaches the bottleneck service cost.
        if level == "GL0" or lines * bandwidth(p, level, p["wgp"]) >= p["chase_cycles"][level]:
            rates[level].append(v / lines)
    if min(map(len, rates.values())) < 3:
        raise ValueError("missing saturation evidence")
    return {k: round(min(v) if k == "GL0" else median(v), 3) for k, v in rates.items()}


def share_cost(p, level, active):
    cost = p["traffic"].get("share", {}).get(level)
    if cost is None:
        return bandwidth(p, level, active)
    return cost if level == "GL0" else cost * active / p["wgp"]


def identify_roof(rows, p):
    values = []
    for c, v in clocks(rows):
        if (
            c["level"] != "GL2"
            or c["kind"] != "read"
            or c["n"] not in (8, 16)
            or c["waves"] not in (8, 16)
            or c["blocks"] not in (24, p["wgp"])
        ):
            raise ValueError("invalid roof training")
        if c["blocks"] == p["wgp"]:
            values.append(v / (c["n"] * c["waves"] * c["width"] / 4))
    if len(values) < 3 or max(values) / min(values) > 1.1:
        raise ValueError("inconsistent saturated read rate")
    return round(median(values), 3)


def identify_stores(rows, mixed, p):
    """Small drained stores expose a common acknowledgement path across working sets."""
    points = []
    for c, v in clocks(rows):
        if c["kind"] != "store" or c["n"] not in (1, 4, 8, 16) or c["waves"] != 1:
            raise ValueError("unexpected store training")
        lines = c["n"] * c["width"] // 4
        if lines * bandwidth(p, c["level"], c["blocks"], True) <= p["chase_cycles"]["GL2"]:
            points.append((lines, v))
    slopes = [(b - a) / (j - i) for i, a in points for j, b in points if j - i >= 8]
    if len(points) < 20 or not slopes:
        raise ValueError("missing store controls")
    spacing = median(slopes)
    base = median(y - x * spacing for x, y in points) - 8 - p["assumptions"]["backedge"]
    if base <= 0 or spacing <= 0:
        raise ValueError("invalid store estimate")
    local = []
    rates = {"MALL": [], "DRAM": []}
    for c, v in clocks(mixed):
        if c["kind"] not in ("store", "duplex") or c["waves"] not in (1, 8) or c["n"] not in (2, 4):
            raise ValueError("unexpected duplex training")
        level = c["level"]
        amount = c["n"] * c["waves"] * c["width"] / 4
        if level == "GL0" and c["blocks"] == p["wgp"]:
            local.append(v / amount)
        if (
            level in rates
            and c["kind"] == "duplex"
            and amount * share_cost(p, level, c["blocks"]) > p["chase_cycles"][level]
        ):
            rates[level].append(v / (2 * amount))
    if not local or any(len(v) < 1 for v in rates.values()):
        raise ValueError("missing mixed traffic evidence")
    return dict(
        base=round(base),
        spacing=round(spacing, 3),
        local=round(min(local), 3),
        mixed={k: round(median(v), 3) for k, v in rates.items()},
    )
