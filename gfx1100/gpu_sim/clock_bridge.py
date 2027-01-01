"""Set-valued two-domain chain diagnostics. No clock control or profile updates."""
from itertools import combinations
from statistics import median

from .operating_point import observations, _positive, _spread
from .profile import check, digest, read


def vertices(points, tick_error_ns=0):
    """Possible nonnegative (cycles, ns) from empirical frequency and cost boxes.

    Every constraint has the form a * fixed_cycles + b * physical_ns <= c.
    Each observed box must intersect the line. The two counters are correlated,
    so intersecting marginal boxes gives an outer envelope only.
    """
    bounds = [(-1, 0, 0), (0, -1, 0)]
    for r in points:
        lo, _, hi = [f / 1000 for f in r["gfx_mhz"]]
        cl, _, ch = r["sclk_per_op"]
        tl, _, th = r["ns_per_op"]
        # Long minus short includes two independently quantized intervals.
        tl, th = tl - tick_error_ns, th + tick_error_ns
        bounds.extend([(1, lo, ch), (-1, -hi, -cl), (1, hi, hi*th), (-1, -lo, -lo*tl)])
    result = set()
    for (a, b, c), (d, e, f) in combinations(bounds, 2):
        det = a*e - b*d
        if not det:
            continue
        x, y = (c*e - b*f)/det, (a*f - c*d)/det
        if all(i*x + j*y <= k + 1e-9 for i, j, k in bounds):
            result.add((max(0., x), max(0., y)))
    return sorted(result)


def interval(values):
    values = list(values)
    return [min(values), max(values)]


def predict(hull, mhz):
    cycles = interval(x + y*mhz/1000 for x, y in hull)
    return dict(gfx_mhz=mhz, sclk_per_op=cycles, ns_per_op=[c*1000/mhz for c in cycles])


def verify(run, hull, training):
    fields = (("gfx_mhz", .05), ("sclk_per_op", .10), ("ns_per_op", .10))
    result = {k: median(run[k]) for k, _ in fields}
    stable = run["clock_stable"] and all(_spread(run[k], tol) for k, tol in fields)
    pred = predict(hull, result["gfx_mhz"])
    # Outer REALTIME includes two GFX counter reads. Estimate only the
    # observation residual on the training pairs, never alter simulated cycles.
    residual = interval(t - 1000*c/median(r["gfx_mhz"]) for r in training
                        for c, t in zip(r["sclk_per_op"], r["ns_per_op"], strict=True))
    outer = [x + y for x, y in zip(pred["ns_per_op"], residual)]
    lo, hi = pred["sclk_per_op"]
    cycles_ok = lo-1e-9 <= result["sclk_per_op"] <= hi+1e-9
    outer_ok = outer[0]-1e-9 <= result["ns_per_op"] <= outer[1]+1e-9
    return dict(stable=stable, observed=result, predicted=pred, outer_ns=outer,
                residual_ns=residual, cycles_ok=cycles_ok, outer_ok=outer_ok,
                covered=cycles_ok and outer_ok)


def evaluate(records, requested, target):
    check(_positive(target) and _positive(requested), "invalid target or standard")
    check(len(records) == 6 and len({r["binary_sha256"] for r in records}) == 1,
          "require six runs with one binary")
    # Guard against duplicate samples even across the policy/holdout split.
    all_runs = observations(records)
    training = [observations([records[i], records[j]]) for i, j in ((0, 3), (1, 2))]
    rows = []
    for full, s, a in zip(all_runs["points"], *(r["points"] for r in training), strict=True):
        reasons = [label + ": " + reason for label, group in (("standard", s), ("auto", a))
                   for reason in group["rejected"]]
        row = {k: full[k] for k in ("family", "working_set_bytes", "grid_waves", "phase")}
        row.update(standard=s["ranges"], auto=a["ranges"], rejected=reasons)
        rows.append(row)
        if any(abs(f/requested - 1) > .05 for i in (0, 3, 4) for f in full["runs"][i]["gfx_mhz"]):
            reasons.append("STANDARD outside requested band")
        for run in full["runs"]:
            c, t = run["sclk_per_op"], run["ns_per_op"]
            if min(t) <= 0 or min(c) <= 0 or abs(median([1000*x/y for x, y in zip(c, t)])
                                                / median(run["gfx_mhz"]) - 1) > .05:
                reasons.append("invalid or inconsistent differential clock")
                break
        low, high = sorted([row["standard"], row["auto"]], key=lambda r: r["gfx_mhz"][1])
        if not low["gfx_mhz"][2] < target < high["gfx_mhz"][0]:
            reasons.append("target not strictly bracketed")
        if reasons:
            continue
        n, m = full["runs"][0]["operations"]
        row["tick_error_ns"] = 2e6 / records[0]["ref_khz"] / (m - n)
        hull = vertices([low, high], row["tick_error_ns"])
        if not hull:
            reasons.append("no nonnegative two-domain explanation")
            continue
        row["repeat"] = [verify(r, hull, group["runs"])
                         for r, group in zip(full["runs"][4:], (s, a), strict=True)]
        for repeat, policy in zip(row["repeat"], ("standard", "auto")):
            if (not repeat["stable"] or not repeat["covered"]
                    or abs(repeat["observed"]["gfx_mhz"]/row[policy]["gfx_mhz"][1]-1) > .05):
                reasons.append(policy + " repeat unstable or outside prediction")
        if not reasons:
            row["fixed_cycles"] = interval(x for x, y in hull)
            row["physical_ns"] = interval(y for x, y in hull)
            row["hypothesis"] = predict(hull, target)
    return dict(status="diagnostic_only", target_mhz=target, requested_standard_mhz=requested,
                pci=all_runs["pci"], sources=all_runs["sources"], points=rows,
                eligible=sum("hypothesis" in r for r in rows),
                warnings=all_runs["warnings"] + [
                    "Policy can change memory and fabric clocks. Components are not identified.",
                    "Endpoint repeats do not validate an intermediate frequency or another ISA."])


def clock_bridge(p, *, base, panel, target_mhz, scenario=None):
    from hw_prob.gpu_sim_prob.clock_pair import replay, sha

    path = base / panel
    manifest = read(path.with_name("manifest.json"))
    data = read(path)
    check(manifest["kind"] == "clock_pair" and manifest["files"][path.name] == sha(path)
          and manifest["sources"]["operating_point.hip"] == data["source_sha256"],
          "clock panel identity mismatch")
    for i, run in enumerate(data["runs"]):
        state = path.with_name(f"state{i}.json")
        check(sha(state) == manifest["files"][state.name] and read(state) == run,
              "policy evidence mismatch")
    result = evaluate(replay(path.parent, data), data["standard_mhz"], target_mhz)
    result.update(panel_digest=digest(data), binary_sha256=data["binary_sha256"])
    if scenario is not None:
        result["sensitivity"] = sensitivity(p, result, base=base, **scenario)
    return result


def sensitivity(p, report, *, base, working_set_bytes, grid_waves, phase, level,
                reference_mhz, loop):
    """Explicit what-if transfer of a chain slope to a user-assumed read path."""
    from .api import analyze
    from .traffic_model import LEVELS

    check(level in LEVELS and _positive(reference_mhz), "invalid reference or assumed cache")
    check(loop.get("kind", "loop") == "loop" and "operating_point" not in loop
          and loop.get("cache") == level, "need a loop with matching explicit read path")
    rows = [r for r in report["points"] if r["family"] == "vmem"
            and (r["working_set_bytes"], r["grid_waves"], r["phase"])
            == (working_set_bytes, grid_waves, phase)]
    check(len(rows) == 1 and "hypothesis" in rows[0], "unavailable chain evidence")
    row = rows[0]
    low, high = sorted([row[k]["gfx_mhz"] for k in ("standard", "auto")])
    check(low[0] <= reference_mhz <= high[2], "reference outside measured domain")
    cases = []
    # A control with zero physical component and both admissible slope endpoints.
    # These are scenarios, not timing bounds for discontinuous event schedules.
    for slope in sorted({0., *row["physical_ns"]}):
        point = dict(gfx_mhz=report["target_mhz"], reference_mhz=reference_mhz,
                     read_ns={level: slope} if slope else {})
        result = analyze(dict(loop, operating_point=point), p, base=base)
        cases.append({k: result[k] for k in ("source", "profile", "model", "operating_point",
                                             "configuration", "period", "estimated_period_ns",
                                             "converged", "warnings")})
    return dict(status="diagnostic_only", cases=cases, assumed_level=level,
                working_set_bytes=working_set_bytes, grid_waves=grid_waves, phase=phase,
                warning="Unverified transfer of chain sensitivity to read base. No ranking or bounds.")
