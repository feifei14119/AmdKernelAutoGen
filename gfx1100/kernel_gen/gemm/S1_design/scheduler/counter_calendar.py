"""Counter-domain checks on a frozen periodic Product macro schedule."""

from dataclasses import replace
from bisect import bisect_left
from math import floor
from .cadence import conflicts, POLICY as CADENCE
from .control_envelope import controlled, REFERENCE
from .panel_calendar import expand
from .retiming import lane_order, retime
from .counter_masks import uniform, POLICY as MASK_POLICY
from .service_schedule import EPS, FIXED, construct, verify

POLICY = "periodic-prefix-and-lds-drain-v1"


def events(group, unit, plan, steps, domain):
    """Request j of period r has rank r*N+j. No finite warmup assumption."""
    kinds = ("global_load",) if domain == "vmem" else ("ds_read", "ds_write")
    starts = plan["starts"]
    order = sorted(range(len(group)), key=starts.__getitem__)
    req = [i for i in order if group[i].op in kinds]
    if not req:
        return req, []

    def norm(key):
        a, q, b = key
        return a, q % unit, b

    where = {norm(group[i].key): (j, group[i].key[1]) for j, i in enumerate(req)}
    times = [starts[i] for i in req]
    full = {norm(x["id"]) for x in steps if x.get("max_outstanding") == 0}
    waits = []
    for v in order:
        x = group[v]
        if x.op != "wait_" + domain:
            continue
        required = []
        for key in x.after:
            if norm(key) in where:
                j, origin = where[norm(key)]
                required.append(j + len(req) * ((key[1] - origin) // unit))
        cut = bisect_left(times, starts[v]) - 1
        if norm(x.key) in full:
            required.append(cut)
        if not required or max(required) > cut:
            raise ValueError("wait lacks an earlier producer")
        waits.append((v, max(required), cut, norm(x.key) in full))
    return req, waits


def drain(group, unit, req, waits, omit=False, fill=0):
    """Place each drain after its minimal monotone request prefix.

    Anchor the latest covered instance and the next uncovered one for
    every family. A later period therefore cannot leak into a drain.
    """
    if not waits:
        return group, set()
    n = len(req)

    def key(i, shift):
        tag, q, part = group[i].key
        return tag, q + shift * unit, part

    result = [replace(x, after=x.after.copy()) for x in group]
    skipped = set()
    # With a younger request admitted to a drain the previous watermark
    # need not be the minimum. Require a periodic fixed point, including
    # the wait actually responsible for every covered request.
    minimum = max(last for _, last, _, _ in waits)
    for start in range(minimum, minimum + fill + 1):
        end = start - n
        drains = {}
        for v, last, cut, hard in waits:
            if omit and not hard and last <= end:
                continue
            end = max(end, min(cut, last + fill))
            drains[v] = end
        if end == start and drains:
            break
    else:
        return None, set()
    owner = key(next(reversed(drains)), -1)
    for v, last, cut, hard in waits:
        if v not in drains:
            result[v].after[owner] = False
            skipped.add(v)
            continue
        end = drains[v]
        owner = key(v, 0)
        if end > cut:
            raise ValueError("nonmonotone drain boundary")
        for j, i in enumerate(req):
            cycle = (end - j) // n
            result[v].after[key(i, cycle)] = False
            result[i].after[key(v, -cycle - 1)] = False
    return result, skipped


def check(group, unit, plan, steps, slots, domain, skipped=()):
    """Given fixed times, test FIFO watermarks and unconditional drains."""
    req, waits = events(group, unit, plan, steps, domain)
    n = len(req)
    done = []
    for i in req:
        x = group[i]
        end = plan["starts"][i] + x.ready
        for k, t in plan["services"][i].items():
            if k not in FIXED:
                end = max(end, t + x.costs[k])
        done.append(end)
    period = plan["period"]
    prefix = drains = peak = 0
    for v, last, cut, _ in waits:
        if v in skipped:
            continue
        t = plan["starts"][v]
        # Latest required and latest issued for each periodic request.
        if any(d + period * ((last - j) // n) > t + EPS for j, d in enumerate(done)):
            prefix += 1
        if any(d + period * ((cut - j) // n) > t + EPS for j, d in enumerate(done)):
            drains += 1
        # Minimum FIFO suffix that could remain unfinished, in request groups.
        if n:
            front = min(
                j + n * (floor((t + EPS - d) / period) + 1) for j, d in enumerate(done)
            )
            if front <= cut:
                whole, tail = divmod(cut - front + 1, n)
                peak = max(
                    peak,
                    (
                        whole * sum(group[i].count for i in req)
                        + sum(group[req[(front + j) % n]].count for j in range(tail))
                    )
                    // slots,
                )
    return dict(
        waits=len(waits) - len(skipped),
        prefix_conflicts=prefix,
        drain_conflicts=drains,
        grouped_suffix=peak,
    )


def source(ir, problem, profile, plan):
    group, slots = controlled(
        ir, problem, profile, plan.get("address_order", REFERENCE)
    )
    if "panel_policy" in plan:
        group = expand(ir, group, slots, plan["panel_policy"])
        if not group:
            raise ValueError("invalid drain grouping")
    return group, slots


def strengthen(group, unit, steps, plan, method):
    if method == "fixed":
        return group, set()
    if method not in ("retimed", "repacked", "covered", "neighbor", "issued"):
        raise ValueError("unknown counter policy")
    req, waits = events(group, unit, plan, steps, "lds")
    # The opposite endpoint of the prefix interval covers every request
    # issued before this wait in the original schedule.
    fill = int(method == "neighbor")
    if method in ("issued", "retimed"):
        fill = max((cut - last for _, last, cut, _ in waits), default=0)
    if method == "retimed":
        # Order is fixed here, so every older VMEM request must complete
        # before a wait on its younger peer, also across the period seam.
        requests, targets = events(group, unit, plan, steps, "vmem")
        group = [replace(x, after=x.after.copy()) for x in group]
        for v, last, _, _ in targets:
            for j, i in enumerate(requests):
                tag, q, part = group[i].key
                key = (tag, q + unit * ((last - j) // len(requests)), part)
                group[v].after[key] = False
    return drain(
        group,
        unit,
        req,
        waits,
        omit=method not in ("repacked", "retimed"),
        fill=fill,
    )


def inspect(group, unit, schedule, steps, slots, skipped=()):
    return {
        k: check(group, unit, schedule, steps, slots, k, skipped if k == "lds" else ())
        for k in ("vmem", "lds")
    }


def replay(ir, problem, profile, plan, proof, *, nominal=False):
    from .locality import CASES, scenario

    unit = ir["tiles_per_round"]
    steps = ir["phases"]["coreloop"]
    if proof.get("policy") != POLICY or proof.get("status") not in (
        "constructed",
        "unresolved",
    ):
        raise ValueError("invalid counter calendar")
    stress = profile if nominal else scenario(profile, "separate_both")
    group, slots = source(ir, problem, stress, plan)
    if proof["original"] != inspect(group, unit, plan, steps, slots):
        raise ValueError("counter timing mismatch")
    if proof["status"] != "constructed":
        return
    method = proof["method"]
    schedule = plan if method == "fixed" else proof["schedule"]
    if method == "retimed" and lane_order(schedule) != lane_order(plan):
        raise ValueError("resource order changed while retiming")
    profiles = (
        (profile,) if nominal else (profile, *(scenario(profile, k) for k in CASES))
    )
    for hw in profiles:
        check_timing(ir, problem, hw, plan, proof, compare=hw == stress)


def check_timing(ir, problem, hw, plan, proof, *, compare):
    unit = ir["tiles_per_round"]
    steps = ir["phases"]["coreloop"]
    method = proof["method"]
    schedule = plan if method == "fixed" else proof["schedule"]
    group, slots = source(ir, problem, hw, plan)
    modified, skipped = strengthen(group, unit, steps, plan, method)
    if modified is None:
        raise ValueError("nonperiodic counter coverage")
    verify(
        group,
        unit,
        plan["period"],
        schedule,
        ordered=True,
        spaced_math="math_cadence" in hw,
    )
    verify(
        modified,
        unit,
        plan["period"],
        schedule,
        ordered=True,
        spaced_math="math_cadence" in hw,
    )
    if "math_cadence" in hw and (
        hw["math_cadence"] != CADENCE or any(conflicts(group, schedule["starts"]))
    ):
        raise ValueError("inconsistent shared issue cadence")
    data = inspect(group, unit, schedule, steps, slots, skipped)
    if "mask_policy" in hw:
        if hw["mask_policy"] != MASK_POLICY:
            raise ValueError("unknown partial panel policy")
        masks = uniform(ir, group, slots, schedule)
        if masks["conflicts"] or (compare and masks != proof["masks"]):
            raise ValueError("inconsistent common VMEM suffix")
    if data["lds"]["drain_conflicts"] or data["vmem"]["prefix_conflicts"]:
        raise ValueError("incomplete counter prefix")
    if compare and data != proof["final"]:
        raise ValueError("counter metrics mismatch")


def audit(ir, problem, profile, plan, *, nominal=False):
    from .locality import scenario

    stress = profile if nominal else scenario(profile, "separate_both")
    group, slots = source(ir, problem, stress, plan)
    unit = ir["tiles_per_round"]
    steps = ir["phases"]["coreloop"]
    base = dict(policy=POLICY, original=inspect(group, unit, plan, steps, slots))
    stages = {}
    for method in ("fixed", "retimed", "repacked", "covered", "neighbor", "issued"):
        modified, skipped = strengthen(group, unit, steps, plan, method)
        if modified is None or (method == "covered" and not skipped):
            continue
        if method == "fixed":
            new = plan
        elif method == "retimed":
            new = retime(modified, unit, plan)
        else:
            new = construct(modified, unit, plan["period"], ordered=True)
        if new["status"] != "constructed":
            stages[method] = new["stage"]
            continue
        cadence_conflicts = 0
        if "math_cadence" in profile:
            cadence_conflicts = sum(1 for _ in conflicts(group, new["starts"]))
            if cadence_conflicts:
                if method == "fixed":
                    stages[method] = "cadence"
                    continue
                new = retime(modified, unit, new, cadence=True)
                if new["status"] != "constructed":
                    stages[method] = "cadence"
                    continue
        data = inspect(group, unit, new, steps, slots, skipped)
        if data["lds"]["drain_conflicts"] or data["vmem"]["prefix_conflicts"]:
            stages[method] = "counter"
            continue
        proof = dict(base, status="constructed", method=method, final=data)
        if "math_cadence" in profile:
            proof["cadence_conflicts_before_retiming"] = cadence_conflicts
        if "mask_policy" in profile:
            masks = uniform(ir, group, slots, new)
            if masks["conflicts"]:
                stages[method] = dict(reason="partial_panel", **masks)
                continue
            proof["masks"] = masks
        if method != "fixed":
            proof["schedule"] = new
        replay(ir, problem, profile, plan, proof, nominal=nominal)
        return proof
    return dict(base, status="unresolved", stage="counter", attempts=stages)
