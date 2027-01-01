"""CPU-only experiment, hypothesis selection and advisory batch interfaces."""

import re
from collections import Counter
from copy import deepcopy
from pathlib import Path

from .bounds import dag, pure, select_experiment
from .engine import simulate
from .operating_point import at_point
from .isa import metadata, parse
from .profile import ROOT, check, digest, load, missing, residency


def model_id():
    files = {f.name: f.read_text() for f in sorted(ROOT.glob("*.py"))}
    files["write_service.json"] = (ROOT / "profiles/write_service.json").read_text()
    return digest(files)


def requests(p):
    rows = missing(p)
    rows.extend(
        dict(probe=k, parameter=x, reason=why)
        for k, x, why in [
            (
                "wmma_issue",
                "publish_delay",
                "scan matrix → store → wait with independent and RAW operands",
            ),
            ("issue_trace", "partial_slots", "measure 3, 5, 7 wave placement before extrapolating"),
            (
                "lds_residency",
                "barrier_slots",
                "separate TG limit from LDS and VGPR with small allocations",
            ),
            (
                "wmma_issue",
                "queue",
                "distinguish outstanding matrix depth from overlapping execution",
            ),
            ("gl0", "cache_routes", "need reuse distance and hit-level labels for auto cache"),
        ]
    )
    rows.extend(
        [
            dict(
                probe="gpu_sim_prob",
                family="lds_sync",
                parameter="admission_and_wake",
                reason="separate arrival, partial wait, restart and independent dispatch with PC controls",
            ),
            dict(
                probe="gpu_sim_prob",
                family="traffic",
                parameter="clause_arbitration",
                reason="pair global reads with/without s_clause across wave counts, PCs and cache levels",
            ),
            dict(
                probe="gpu_sim_prob",
                family="traffic",
                parameter="mixed_hit_ratios",
                reason="need per-level hit labels and controlled active WGP coverage",
            ),
            dict(
                probe="gpu_sim_prob",
                family="traffic",
                parameter="physical_outstanding_limit",
                reason="48 independent b32 reads constrain only the tested envelope",
            ),
            dict(
                probe="gpu_sim_prob",
                family="traffic",
                parameter="write_visibility",
                reason="vscnt release does not measure inter-agent visibility",
            ),
        ]
    )
    for row in rows:
        family = {
            "wmma_issue": "mixed",
            "lds_residency": "residency",
            "issue_trace": "streams",
        }.get(row["probe"])
        if family:
            row.update(probe="gpu_sim_prob", family=family)
    return rows


def identify(p, experiments, hypotheses, observations=None, tolerance=0.02):
    check(0 <= tolerance < 1 and experiments and hypotheses, "bad hypothesis scan")
    allowed = {"queue", "publish_delay", "backedge", "global_interval", "vgpr_latency"}
    table = {}
    for name, patch in hypotheses.items():
        check(
            set(patch) <= allowed
            and all(type(v) in (float, int) and v >= 0 for v in patch.values())
            and type(patch.get("queue", 1)) is int
            and patch.get("queue", 1) > 0,
            "invalid hypothesis",
        )
        q = dict(p, assumptions={**p["assumptions"], **patch})
        table[name] = {k: analyze(spec, q)["period"] for k, spec in experiments.items()}
    obs = observations or {}
    check(
        set(obs) <= experiments.keys() and all(v > 0 for v in obs.values()), "invalid observations"
    )
    keep = [
        k
        for k, row in table.items()
        if all(abs(row[j] / x - 1) <= tolerance for j, x in obs.items())
    ]
    pending = sorted(set(experiments) - set(obs))
    choice = None
    if len(keep) > 1 and pending:
        proposal = select_experiment({k: table[k].__getitem__ for k in keep}, pending)
        if proposal["variance"] > 0:
            choice = proposal
    return dict(
        predictions=table,
        survivors=keep,
        next_experiment=choice,
        unit="sclk/step",
        probe="gpu_sim_prob",
        status="contradicted" if not keep else "unique_in_grid" if len(keep) == 1 else "ambiguous",
    )


def analyze(spec, p=None, *, base=Path("."), detail=False):
    p = load() if p is None else p
    args = dict(spec)
    kind = args.pop("kind", "loop")
    if kind == "clock_bridge":
        from .clock_bridge import clock_bridge

        return clock_bridge(p, base=Path(base), **args)
    if kind == "clock_scan":
        from .operating_point import clock_scan

        return clock_scan(p, base=Path(base), **args)
    if kind == "bound":
        return dag(**args)
    if kind == "residency":
        return residency(p, **args)
    if kind == "stream":
        return dict(
            unit="sclk/instruction across TG", period=pure(p, **args), status="service_estimate"
        )
    if kind == "identify":
        return identify(p, **args)
    check(kind in ("loop", "att"), "unknown experiment")
    if kind == "att":
        # Read observed offsets only. Never manufacture ticks from shader cycles.
        from .profile import RECORD, read

        check(set(args) == {"op", "waves"}, "ATT requires a measured streams op and waves")
        data = read(RECORD)
        check(digest(data) == p["snapshot_sha256"], "wrong ATT snapshot")
        group = data["captures"]["issue_trace"]["samples"]
        if args["waves"] != 4:
            group = group["other_waves"][str(args["waves"])]
        series = group["rows"][args["op"]]
        row = series[str(max(map(int, series)))]
        check("issue_offsets" in row, "no measured issue offsets")
        return dict(
            unit="ATT ticks",
            status="observed",
            source=p["snapshot_sha256"],
            **args,
            rows=[dict(index=i, issue=t) for i, t in enumerate(row["issue_offsets"])],
        )
    check(("assembly" in args) ^ ("file" in args), "supply assembly or file")
    src = (
        args.pop("assembly") if "assembly" in args else (Path(base) / args.pop("file")).read_text()
    )
    check(
        not re.search(
            r"\.(wavefront_size:\s*64|amdhsa_wavefront_size32\s+0|amdhsa_workgroup_processor_mode\s+0)",
            src,
        ),
        "requires WGP wave32",
    )
    if "operating_point" in args:
        p = at_point(p, **args.pop("operating_point"))
    entry = args.pop("entry", None)
    code = parse(src, entry, args.pop("branches", None))
    launch = metadata(src)
    for key in ["vgpr", "sgpr", "lds", "dynamic", "grid"]:
        if key in args:
            check(key not in launch or args[key] == launch[key], f"metadata mismatch {key}")
            launch[key] = args.pop(key)
    inferred = []
    for key in ("vgpr", "sgpr"):
        minimum = max(
            (
                int(r[1:]) + 1
                for x in code
                for r in x.write + x.read
                if r[0] == key[0] and r[1:].isdigit()
            ),
            default=1,
        )
        if key not in launch:
            inferred.append(key)
        check(launch.setdefault(key, minimum) >= minimum, "register outside allocation")
    shape = re.search(r"\.reqd_workgroup_size:\s*\[(\d+),\s*(\d+),\s*(\d+)\]", src)
    if shape:
        from math import ceil, prod

        waves = ceil(prod(map(int, shape.groups())) / 32)
        check(args.setdefault("waves", waves) == waves, "workgroup size mismatch")
    waves = args.setdefault("waves", 4)
    groups = args.setdefault("groups", 1)
    launch.setdefault("grid", groups * p["wgp"])
    cap = residency(p, waves, **launch)
    check(
        groups <= cap["capacity"] and groups * waves <= sum(cap["waves_on_busiest_wgp"]),
        "resident TG count exceeds placement",
    )
    args.setdefault("active_wgps", min(p["wgp"], launch["grid"]))
    args.setdefault("steps", 1)
    show = args.pop("detail", False) or detail
    scenarios = args.pop("scenarios", [])
    r = simulate(p, code, detail=show, **args)
    if scenarios:
        r["sensitivity"] = {
            k: simulate(p, code, **dict(args, cache=k))["period"] for k in scenarios
        }
    if inferred:
        r["warnings"].append("inferred minimum register allocation: " + ",".join(inferred))
    if "lds" not in launch and any(x.unit.startswith("lds") for x in code):
        r["warnings"].append("LDS size unspecified, capacity optimistic")
    if r["warnings"]:
        r["coverage"] = "partial"
    return dict(
        r,
        profile=digest(p),
        model=model_id(),
        source=digest(src),
        configuration=args,
        launch=launch,
        residency=cap,
        counts=dict(Counter(x.unit for x in code)),
        probe_requests=requests(p),
    )


def batch(items, p=None, *, base=Path("."), cache=None, tolerance=0.02):
    p = load() if p is None else p
    cache = {} if cache is None else cache
    rows = []
    check(items and 0 <= tolerance < 1, "invalid batch")
    for name, item in items.items():
        try:
            spec = dict(item)
            check(spec.get("kind", "loop") == "loop", "compare loops only")
            if "file" in spec:
                check("assembly" not in spec, "ambiguous input")
                spec["assembly"] = (Path(base) / spec.pop("file")).read_text()
            key = digest([model_id(), p, spec])
            if key not in cache:
                cache[key] = analyze(spec, p)
            rows.append(dict(deepcopy(cache[key]), name=name, key=key))
        except (ValueError, KeyError, OSError, TypeError) as exc:
            rows.append(dict(name=name, status="unsupported", error=str(exc)))
    valid = sorted(
        (r for r in rows if r.get("advisory_rank") and r["status"] == "experimental"),
        key=lambda x: x["period"],
    )
    ties = [r["name"] for r in valid if r["period"] <= valid[0]["period"] * (1 + tolerance)]
    return dict(advisory_only=True, tied_best=ties, order=[r["name"] for r in valid], retained=rows)

# Public streaming API shares the exact same event kernel as analyze().
from .state import create_state, steady_state
