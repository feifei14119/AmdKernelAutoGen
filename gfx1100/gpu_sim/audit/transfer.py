"""CPU-only audit of transfer across instruction families. Never used as calibration."""

import json
import lzma
from collections import defaultdict
from statistics import mean, median

from ..api import model_id
from ..engine import simulate
from ..isa import parse
from ..profile import ROOT, check, digest, load
from ..validation import comparison, score


def replay_panel(name, profile):
    with lzma.open(ROOT / f"reports/{name}-20261217.json.xz", "rt") as f:
        obj = json.load(f)
    data = obj["data"]
    check(obj["sha256"] == digest(data), "capture hash")
    predictions = data["predictions"]
    groups = defaultdict(list)
    rows = []
    keys = set()
    for panel in data["panels"]:
        w = panel["waves"]
        check(
            w in (1, 2, 4) and panel["iterations"] == [64, 192, 320] and len(panel["rows"]) == 48,
            "invalid panel",
        )
        for x in panel["rows"]:
            key = f"{w}/{x['pattern']}"
            check(key not in keys and x["split"] == "holdout", "duplicate or mislabeled path")
            keys.add(key)
            source, prior, converged = predictions[key]
            check(source == digest(x["source"]), "forecast source mismatch")
            a, b, c = x["points"]
            check(len(a) == len(b) == len(c) == 5, "incomplete paired clocks")
            slopes = [(z - y) / 256 for y, z in zip(a, c)]
            obs = median(slopes)
            check(obs == x["sclk"] and obs > 0, "invalid slope")
            slopes.extend([(median(b) - median(a)) / 128, (median(c) - median(b)) / 128])
            stable = max(abs(v / obs - 1) for v in slopes) <= 0.05
            check(stable == x["stable"], "stability mismatch")
            code = parse(x["source"], branches={".Lwindow": True})
            if w == 4:
                check(panel["att"] and len(code) == len(x["att_gap_ticks"]), "incomplete ATT")
            sim = simulate(profile, code, waves=w, cache="GL0")
            row = comparison(
                key,
                sim["period"],
                obs,
                stable=stable,
                converged=sim["converged"],
                prior=prior,
                prior_converged=converged,
            )
            rows.append(row)
            groups[x["pattern"].split("/")[1]].append(row)
            groups["wmma" if any(i.unit == "matrix" for i in code) else "non_wmma"].append(row)
    check(keys == set(predictions) and len(rows) == 144, "incomplete audit")
    return dict(
        sha256=obj["sha256"],
        frozen_model=data["model"],
        frozen_profile=data["profile"],
        forecasts=digest(predictions),
        prior_mean_error=mean(abs(r["prior"] / r["observed"] - 1) for r in rows),
        groups={
            k: {key: value for key, value in score(v, 0.05).items() if key != "rows"}
            for k, v in groups.items()
        },
        **score(rows, 0.05),
    )


if __name__ == "__main__":
    p = load()
    print(
        json.dumps(
            dict(
                model=model_id(),
                profile=digest(p),
                **{n: replay_panel(n, p) for n in ("transfer", "unrolled", "unseen")},
            ),
            indent=2,
        )
    )
