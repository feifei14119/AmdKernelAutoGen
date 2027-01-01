"""Replay measured clocks separately from static, independent simulations."""

from dataclasses import replace
import hashlib
import itertools
import json
import lzma
from pathlib import Path
from statistics import mean, median

from .bounds import bank_factor, pure
from .engine import simulate
from .isa import parse
from .profile import (
    PROVIDER,
    RECORD,
    ROOT,
    WMMA,
    check,
    digest,
    peak,
    read,
    residency,
    slope,
)

ARCHIVE = ROOT / "reports/gpu_sim_prob-20261217-v7.json.xz"


def pack(directory, destination):
    root = Path(directory)
    samples = root / "samples"
    manifest = read(samples / "manifest.json")
    expected = {"transfer.json", *(f"{key}{i}.json" for key in ["lds", "trace"] for i in range(3))}
    check(
        manifest["schema"] == "gfx1100-gpu-sim-prob/2"
        and manifest["kind"] == "suite"
        and set(manifest["files"]) == expected,
        "incomplete suite",
    )
    data = dict(prediction=read(root / "prediction.json"), provider=manifest)
    for name, expected_sha in manifest["files"].items():
        path = samples / name
        check(
            hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha,
            "capture changed: " + name,
        )
        data[path.stem] = read(path)
    with lzma.open(destination, "xt") as f:
        json.dump(dict(sha256=digest(data), data=data), f)


def comparison(name, model, observed, **extra):
    check(observed > 0, "invalid sample")
    return dict(
        name=name, predicted=model, observed=observed, error=abs(model / observed - 1), **extra
    )


def score(rows, tolerance):
    check(rows, "empty evaluation")
    ok = [
        r["error"] <= tolerance and r.get("stable", True) and r.get("converged", True) for r in rows
    ]
    return dict(
        count=len(rows),
        accepted=sum(ok),
        passed=all(ok),
        tolerance=tolerance,
        mean_error=mean(r["error"] for r in rows),
        worst=max(rows, key=lambda r: r["error"]),
        rows=rows,
    )


def lds(p, samples):
    check(
        samples["device"]["arch"] == "gfx1100"
        and samples["device"]["mp"] == 48
        and len(samples["rows"]) == 51,
        "lds capture",
    )
    result = []
    for r in samples["rows"]:
        n = residency(p, r["waves"], r["vgpr"], lds=r["bytes"])["capacity"]
        result.append(
            comparison(
                f"{r['waves']}w-{r['bytes']}B-v{r['vgpr']}-static{r['static_B']}",
                n,
                peak(r),
                held_out=bool(
                    r["static_B"] or r["waves"] == 12 or r["bytes"] in (24576, 25600, 25604)
                ),
                matching_wgp=sum(h.get(str(n), 0) for h in r["peak_histograms"]),
                total=48 * len(r["peak_histograms"]),
            )
        )
    return score(result, 0)


def trace(p, groups):
    result = []
    for g in groups:
        w = g["waves_per_tg"]
        for k in [WMMA, *p["lds_service"]]:
            samples = g["rows"][k]
            last = samples[str(max(map(int, samples)))]
            result.append(
                comparison(
                    f"{w}w-{k}",
                    pure(p, k, w),
                    slope(g, k),
                    att_tail_ticks=last["tail_gap"],
                    waves=w,
                )
            )
    return score(result, 0.02)


def conflicts(p, t):
    rows = []
    for k in p["lds_service"]:
        width = int(k.lstrip("readwit"))
        stride = 16 if width == 12 else width
        for variant in ["bank", "segment", "vgpr"]:
            addr = [
                i * 128
                if variant == "bank"
                else i * 128 + i * stride % 128
                if variant == "segment"
                else i * stride
                for i in range(32)
            ]
            rows.append(
                comparison(
                    k + "_" + variant,
                    bank_factor(p, addr, width, k.startswith("write")),
                    slope(t, k + "_" + variant) / slope(t, k + "_control"),
                )
            )
    rows.append(
        comparison(
            "fma_bank",
            p["fma_bank"],
            slope(t, "fma_same_bank") / slope(t, "fma_spread"),
            calibration=True,
        )
    )
    return score(rows, 0.02)


def ranking(rows, k=3):
    # Ties receive no credit in pairwise accuracy. Give the top-k range across tied selections.
    correct = ties = 0
    reversed_pairs = []

    def tie(a, b):
        return max(a, b) <= 1.02 * min(a, b)

    for x, y in itertools.combinations(rows, 2):
        a, b = sorted([x, y], key=lambda r: r["observed"])
        if tie(a["observed"], b["observed"]):
            continue
        if tie(a["predicted"], b["predicted"]) or not all(
            r.get("converged", True) and r.get("stable", True) for r in (a, b)
        ):
            ties += 1
        elif a["predicted"] < b["predicted"]:
            correct += 1
        else:
            reversed_pairs.append([a["name"], b["name"]])
    n = correct + ties + len(reversed_pairs)
    cut = sorted(r["predicted"] for r in rows)[k - 1]
    target = {r["name"] for r in sorted(rows, key=lambda r: r["observed"])[:k]}
    tied = {r["name"] for r in rows if tie(cut, r["predicted"])}
    sure = {r["name"] for r in rows if r["predicted"] < cut and r["name"] not in tied}
    hit = len(sure & target)
    slots = k - len(sure)
    return dict(
        significant=n,
        correct=correct,
        ties=ties,
        inversions=reversed_pairs,
        coverage=(n - ties) / n if n else 0,
        accuracy=correct / n if n else 0,
        passed=bool(n and correct / n >= 0.95),
        k=k,
        top_k_recall_range=[
            (hit + max(0, slots - len(tied - target))) / k,
            (hit + min(slots, len(tied & target))) / k,
        ],
    )


def replay(p, archive=ARCHIVE):
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    d = obj["data"]
    check(obj["sha256"] == digest(d), "capture hash")
    check(
        d.get("provider", {}).get("schema") == "gfx1100-gpu-sim-prob/2",
        "generic validation requires a v2 hardware suite",
    )
    ls = [lds(p, d[f"lds{i}"]) for i in range(3)]
    ts = trace(p, [d[f"trace{i}"] for i in range(3)])
    panel = d["transfer"]
    frozen = d["prediction"]["transfer"]
    check(
        panel["waves"] == 4
        and panel["iterations"] == [64, 192, 320]
        and panel["att"]
        and len(panel["rows"]) == len(frozen) == 48
        and {x["pattern"] for x in panel["rows"]} == set(frozen),
        "incomplete transfer",
    )
    results = []
    for x in panel["rows"]:
        original = frozen[x["pattern"]]
        check(digest(x["source"]) == original["source"], "transfer source drift")
        code = parse(x["source"], branches={".Lwindow": True})
        a, b, c = x["points"]
        check(
            len(code) == len(x["att_gap_ticks"]) and len(a) == len(b) == len(c) == 5,
            "transfer evidence",
        )
        slopes = [(z - y) / 256 for y, z in zip(a, c)]
        obs = median(slopes)
        check(obs == x["sclk"] and obs > 0, "transfer slope")
        stable = (
            max(
                abs(t / obs - 1)
                for t in [*slopes, (median(b) - median(a)) / 128, (median(c) - median(b)) / 128]
            )
            <= 0.05
        )
        check(stable == x["stable"], "transfer stability")
        sim = simulate(p, code, waves=4, cache="GL0")
        results.append(
            comparison(
                x["pattern"],
                sim["period"],
                obs,
                stable=stable,
                converged=sim["converged"],
                frozen=original["period"],
            )
        )
    return dict(
        sha256=obj["sha256"],
        provider=d["provider"]["schema"],
        frozen=d["prediction"],
        transfer=score(results, 0.05),
        lds=[{k: v for k, v in r.items() if k != "rows" or not r["passed"]} for r in ls],
        trace=ts,
    )


def instruction_streams(p, groups):
    # Reuse the actual probe's generator without invoking its compiler or GPU.
    import runpy

    gen = runpy.run_path(str(PROVIDER / "streams/probe.py"))
    rows = []
    for g in groups:
        w = g["waves_per_tg"]
        for op in ["v_mov_b32_e32", *gen["WMMA"], *sorted(gen["DS"]), *gen["VALU"]]:
            n = max(map(int, g["rows"][op]))
            _, lines = gen["burst"](op, n, w)
            marker = next(i for i, line in enumerate(lines) if "%[start]" in line)
            seq = parse("\n".join(lines[marker + 1 : -2]))
            check(len(seq) == n, "issue probe changed")
            sim = simulate(p, seq, waves=w, steps=n, iterations=8)
            rows.append(
                comparison(f"{w}w-{op}", sim["period"], slope(g, op), converged=sim["converged"])
            )
    return score(rows, 0.02)


def mixed_loops(p, archive=ROOT / "reports/mixed-20261217.json.xz"):
    """Archived independent probe. Pattern and split are never simulation inputs."""
    with lzma.open(archive, "rt") as f:
        obj = json.load(f)
    data = obj["data"]
    check(digest(data) == obj["sha256"], "mixed capture hash")
    results = {}
    for panel in data["panels"]:
        waves = panel["waves"]
        for split in ("train", "holdout"):
            rows = []
            for x in panel["rows"]:
                if x["split"] != split:
                    continue
                code = parse(x["source"], branches={".Lwindow": True})
                r = simulate(p, code, waves=waves, cache="GL0")
                a, b, c = x["points"]
                lo, mid, hi = panel.get("iterations", [16, 40, 64])
                check(0 < lo < mid < hi and mid - lo == hi - mid, "mixed grid")
                observed = median((z - y) / (hi - lo) for y, z in zip(a, c, strict=True))
                check(len(a) == len(b) == len(c) == 5 and observed == x["sclk"], "mixed slope")
                rows.append(
                    comparison(
                        x["pattern"],
                        r["period"],
                        observed,
                        prior=x["prior"],
                        prior_converged=x["prior_converged"],
                        stable=x["stable"],
                        converged=r["converged"],
                    )
                )
            group = score(rows, 0.05)
            group.update(
                prior_mean_error=mean(abs(x["prior"] / x["observed"] - 1) for x in rows),
                unstable=sum(not x["stable"] for x in rows),
                unconverged=sum(not x["converged"] for x in rows),
            )
            results[f"{waves}w_{split}"] = group
    return dict(sha256=obj["sha256"], prior_model=data["original_model"], panels=results)


def vmem_loops(p, panel_name="vmem"):
    """Check the frozen source, splits, stability and four-wave ATT coverage."""
    from hw_prob.gpu_sim_prob.mixed import body, cases

    check(panel_name in ("vmem", "overlap"), "invalid read panel")
    archive = ROOT / f"reports/{panel_name}-20261217.json.xz"

    with lzma.open(archive, "rt") as f:
        data = json.load(f)["data"]
    forecasts = {}
    check([panel["waves"] for panel in data["panels"]] == [1, 2, 4], "VMEM wave coverage")
    for panel in data["panels"]:
        w = panel["waves"]
        check(
            panel["iterations"] == [64, 192, 320]
            and [(row["pattern"], row["split"]) for row in panel["rows"]] == cases(panel_name),
            "VMEM path coverage",
        )
        for row in panel["rows"]:
            key = row["pattern"]
            code = list(body(key))
            check(row["source"] == ".Lwindow:\n" + "\n".join(code), "VMEM source mismatch")
            if w == 4:
                check(panel["att"] and len(code) == len(row["att_gap_ticks"]), "VMEM ATT")
            forecasts[f"{w}/{key}"] = [digest(row["source"]), row["prior"], row["prior_converged"]]
            a, b, c = row["points"]
            slopes = [(z - y) / 256 for y, z in zip(a, c, strict=True)]
            slopes += [(median(b) - median(a)) / 128, (median(c) - median(b)) / 128]
            check(
                row["sclk"] > 0
                and row["stable"] == (max(abs(v / row["sclk"] - 1) for v in slopes) <= 0.05),
                "VMEM stability",
            )
    check(digest(forecasts) == data["forecast"], "VMEM prediction mismatch")
    result = mixed_loops(p, archive)
    result.update(forecast=data["forecast"], prior_profile=data["profile"])
    rows = [r for key, v in result["panels"].items() if key.endswith("_holdout") for r in v["rows"]]
    result["modes"] = {}
    for mode in sorted({r["name"].split("/")[-1] for r in rows}):
        group = [r for r in rows if r["name"].endswith("/" + mode)]
        result["modes"][mode] = dict(
            count=len(group),
            accepted=score(group, 0.05)["accepted"],
            mean_error=mean(r["error"] for r in group),
            prior_mean_error=mean(abs(r["prior"] / r["observed"] - 1) for r in group),
        )
    return result


def aligned_cuts(p):
    """Compare cuts only within identical work, entry alignment and capture."""
    out = {}
    for name in ("aligned", "odd"):
        with lzma.open(ROOT / f"reports/{name}-20261217.json.xz", "rt") as f:
            obj = json.load(f)
        check(digest(obj["data"]) == obj["sha256"], "aligned capture hash")
        for panel in obj["data"]["panels"]:
            series = panel["series"]
            check(
                series not in out and panel["waves"] == 4 and panel["att"],
                "aligned capture identity",
            )
            groups = {}
            for i, x in enumerate(panel["rows"]):
                pc = x["pc"]
                check(
                    pc % 128 == 4 + (16 * (i // 22) if series.startswith("cut") else 0),
                    "alignment mismatch",
                )
                path = parse(x["source"], branches={".Lwindow": True})
                code = [replace(inst, pc=pc + inst.pc) for inst in path]
                check(len(code) == len(x["att_gap_ticks"]), "aligned ATT length")
                a, b, c = x["points"]
                check(
                    panel["iterations"] == [64, 192, 320]
                    and len(a) == len(b) == len(c) == 5
                    and median((z - y) / 256 for y, z in zip(a, c)) == x["sclk"],
                    "aligned slope",
                )
                pattern = x["pattern"]
                key = (
                    pc % 128,
                    pattern.count("D"),
                    len(pattern.lstrip("D").split("D")[0]),
                    pattern.endswith("TB"),
                )
                pair = groups.setdefault(key, [[], []])
                for alt, rows in enumerate(pair):
                    r = simulate(p, code, cache="GL0", split_sensitivity=bool(alt))
                    rows.append(
                        comparison(
                            pattern,
                            r["period"],
                            x["sclk"],
                            stable=x["stable"],
                            converged=r["converged"],
                            pc=pc,
                            split=x["split"],
                        )
                    )

            def summary(alt):
                rows = [r for pair in groups.values() for r in pair[alt]]
                ranks = [ranking(pair[alt]) for pair in groups.values()]
                n = sum(r["significant"] for r in ranks)
                correct = sum(r["correct"] for r in ranks)
                return dict(
                    score(rows, 0.05),
                    significant=n,
                    correct=correct,
                    ties=sum(r["ties"] for r in ranks),
                    inversions=sum(len(r["inversions"]) for r in ranks),
                    ranking_passed=bool(n and correct / n >= 0.95),
                )

            out[series] = dict(sha256=obj["sha256"], baseline=summary(0), sensitivity=summary(1))
    check(set(out) == {"cut1", "cut2", "lengths", "odd"}, "missing aligned panel")
    return out


def validate(p, archive=ARCHIVE):
    """Replay the independent hardware suite and report all measured gates."""
    from .audit.transfer import replay_panel
    from .audit import diversity, isolation
    from .audit.traffic import replay as replay_traffic
    from .audit import lds_sync as sync_audit
    from hw_prob.gpu_sim_prob import lds_sync

    record = read(RECORD)
    check(digest(record) == p["snapshot_sha256"], "snapshot mismatch")
    c = record["captures"]
    t = c["issue_trace"]["samples"]

    out = dict(
        profile=digest(p),
        residency=lds(p, c["lds_residency"]["samples"]),
        streams=trace(p, [t, *t["other_waves"].values()]),
        conflicts=conflicts(p, t),
        instruction_streams=instruction_streams(p, [t, *t["other_waves"].values()]),
        traffic={
            name: replay_traffic(name, p)
            for name in (
                "levels",
                "depth",
                "share",
                "roof",
                "stores",
                "duplex",
                "joint",
                "transfer_mix",
                "confirm",
            )
        },
        unseen=replay_panel("unseen", p),
        transfer=replay_panel("transfer", p),
        unrolled=replay_panel("unrolled", p),
        execution=mixed_loops(p, ROOT / "reports/execution-20261217.json.xz"),
        overlap=vmem_loops(p, "overlap"),
        vmem=vmem_loops(p),
        publication=mixed_loops(p, ROOT / "reports/publication-20261217.json.xz"),
        split_audit=isolation.audit(isolation.inventory()),
        diversity=diversity.replay(p),
        scope="generic",
        coverage=dict(
            absolute_cycles="per family",
            steady_throughput="paired slopes",
            issue_timing="ATT observed only",
            bottleneck="unverified",
            ranking="aligned cuts and matched traffic schedules",
            unseen_operators="unknown",
            promotion=False,
        ),
        mixed=mixed_loops(p),
        lds_blind=sync_audit.replay(p, sync_audit.BLIND, lds_sync.BLIND),
        lds_recheck=sync_audit.replay(p, sync_audit.RECHECK, lds_sync.RECHECK),
        lds_sync=sync_audit.replay(p),
        lds_confirm=sync_audit.replay(p, sync_audit.CONFIRM, lds_sync.CONFIRM),
        lds_verify=sync_audit.replay(p, sync_audit.VERIFY, lds_sync.VERIFY),
        pressure=mixed_loops(p, ROOT / "reports/pressure-20261217.json.xz"),
        sync=mixed_loops(p, ROOT / "reports/sync-20261217.json.xz"),
        aligned=aligned_cuts(p),
        repeat=replay(p, archive),
    )
    gates = {
        k: out[k]["passed"]
        for k in (
            "residency",
            "streams",
            "conflicts",
            "unseen",
            "transfer",
            "unrolled",
            "instruction_streams",
        )
    }
    gates.update(
        {
            panel + "_" + k: v["passed"]
            for panel in (
                "mixed",
                "lds_sync",
                "lds_confirm",
                "lds_verify",
                "lds_recheck",
                "lds_blind",
                "pressure",
                "sync",
                "execution",
                "publication",
                "vmem",
                "overlap",
            )
            for k, v in out[panel]["panels"].items()
            if k.endswith("_holdout")
        }
    )
    gates.update(
        diversity=out["diversity"]["passed"],
        odd_cycles=out["aligned"]["odd"]["baseline"]["passed"],
        odd_ranking=out["aligned"]["odd"]["baseline"]["ranking_passed"],
        repeat_lds=all(r["passed"] for r in out["repeat"]["lds"]),
        repeat_stream=out["repeat"]["trace"]["passed"],
    )
    for name, panel in out["traffic"].items():
        gates["traffic_" + name] = panel["holdout"]["passed"]
        if "ranking" in panel:
            gates["traffic_" + name + "_ranking"] = panel["ranking"]["passed"]
    gates["repeat_transfer"] = out["repeat"]["transfer"]["passed"]
    return dict(gates=gates, passed=all(gates.values()), **out)
