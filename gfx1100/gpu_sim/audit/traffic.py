"""Freeze independent forecasts before collecting real traffic."""

import argparse
import json
import lzma
from pathlib import Path
from hw_prob.gpu_sim_prob import traffic
from ..api import model_id
from ..engine import simulate
from ..isa import parse
from ..profile import check, digest, load, read, save


def predict(p, c, src):
    code = parse(src, branches={".Ltraffic": True})
    result = simulate(
        p,
        code,
        cache=c["level"],
        overlap=c["kind"] in traffic.JOINT,
        waves=c["waves"],
        groups=c["groups"],
        active_wgps=min(p["wgp"], c["blocks"]),
    )
    prediction = dict(period=result["period"], converged=result["converged"])
    if "overlap" in result:
        prediction["overlap"] = result["overlap"]
    return prediction


def freeze(panel, p):
    rows = []
    for c in traffic.cases(panel):
        src = traffic.source(c)
        rows.append(dict(key=digest([c, src]), **predict(p, c, src)))
    return dict(panel=panel, model=model_id(), profile=digest(p), rows=rows)


def verify(data):
    panel = data["panel"]
    forecast = data["forecast"]
    check(panel == forecast["panel"], "panel changed")
    for c, r, f in zip(traffic.cases(panel), data["rows"], forecast["rows"], strict=True):
        check(
            c == r["spec"]
            and traffic.source(c) == r["source"]
            and f["key"] == digest([c, r["source"]]),
            "traffic source drift",
        )
        check(traffic.summary(r["points"], c["lo"]) == (r["sclk"], r["stable"]), "traffic clocks")


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("panel")
    a.add_argument("--forecast", type=Path, required=True)
    a.add_argument("--samples", type=Path)
    a.add_argument("--archive", type=Path)
    opt = a.parse_args()
    if opt.samples is None:
        save(opt.forecast, freeze(opt.panel, load()))
    else:
        data = read(opt.samples)
        data["forecast"] = read(opt.forecast)
        check(opt.panel == data["panel"] and opt.archive, "archive and matching panel required")
        verify(data)
        with lzma.open(opt.archive, "xt") as f:
            json.dump(dict(data=data, sha256=digest(data)), f)


def replay(name, p):
    from ..profile import ROOT
    from ..validation import score, comparison
    from statistics import mean

    with lzma.open(ROOT / f"reports/{name}-20261217.json.xz", "rt") as f:
        archive = json.load(f)
    data = archive["data"]
    check(archive["sha256"] == digest(data) and data["panel"] == name, "traffic digest")
    verify(data)
    groups = {}
    if name == "joint":
        att = read(ROOT / "reports/traffic-att-20261217.json")
        expected = [
            c
            for c in traffic.cases(name)
            if c["waves"] == 4 and c["n"] == 4 and c["level"] in ("GL0", "DRAM")
        ]
        check(
            att["probe"] == data["hashes"]["probe"]
            and [x["spec"] for x in att["rows"]] == expected,
            "unpaired traffic ATT",
        )
        for x in att["rows"]:
            check(
                x["ops"] == [op.split()[0] for op in traffic.body(x["spec"])]
                and len(x["hashes"]) == 6
                and len(x["gap_ticks"]) == len(x["ops"]),
                "incomplete traffic ATT",
            )
    for i, (r, f) in enumerate(zip(data["rows"], data["forecast"]["rows"], strict=True)):
        c = r["spec"]
        result = predict(p, c, r["source"])
        diagnostic = {}
        if c["level"] == "DRAM" and c["kind"] != "store":
            # Physical pins, not measured saturation. A violation challenges the
            # all-miss + concurrent-grid hypothesis, not the integrity of the clock.
            peak = p["bus_bits"] / 8 * 16 * p["mem_clock_MHz"] / 1000
            floor = (
                c["blocks"] * c["waves"] * c["n"] * 32 * c["width"] * p["clock_MHz"] / 1000 / peak
            )
            diagnostic = dict(
                all_miss_floor=floor,
                below_all_miss_floor=r["sclk"] < floor,
                touched_bytes=c["size"]
                // c["stride"]
                * c["blocks"]
                * c["waves"]
                * c["n"]
                * 32
                * c["width"],
            )
        groups.setdefault(c["split"], []).append(
            comparison(
                str(i),
                result["period"],
                r["sclk"],
                prior=f["period"],
                prior_converged=f["converged"],
                stable=r["stable"],
                converged=result["converged"],
                spec=c,
                **diagnostic,
                peak_waves=r["peak_waves"],
                **({"overlap": result["overlap"]} if "overlap" in result else {}),
            )
        )
    out = dict(
        sha256=archive["sha256"],
        forecast=data["forecast"]["model"],
        profile=data["forecast"]["profile"],
    )
    if name == "joint":
        out["att"] = dict(
            sha256=digest(att), paths=len(att["rows"]), se_per_path=6, unit="ATT tick"
        )
    for k, rows in groups.items():
        out[k] = dict(
            **score(rows, 0.05),
            prior_mean_error=mean(abs(x["prior"] / x["observed"] - 1) for x in rows),
            below_all_miss_floor=sum(x.get("below_all_miss_floor", False) for x in rows),
            unstable=sum(not x["stable"] for x in rows),
            unconverged=sum(not x["converged"] for x in rows),
        )
    if name in ("joint", "transfer_mix"):
        from ..validation import ranking

        schedules = {}
        for row in groups["holdout"]:
            c = row["spec"]
            key = f"{c['level']}/{c['waves']}/{c['n']}"
            schedules.setdefault(key, []).append(row)
        ranks = {key: ranking(items, k=1) for key, items in schedules.items()}
        totals = {k: sum(v[k] for v in ranks.values()) for k in ("correct", "significant", "ties")}
        n = totals["significant"]
        out["ranking"] = dict(
            **totals,
            groups=ranks,
            passed=bool(n and totals["correct"] / n >= 0.95),
            coverage=1 - totals["ties"] / n if n else 0,
            accuracy=totals["correct"] / n if n else 0,
        )
    return out
