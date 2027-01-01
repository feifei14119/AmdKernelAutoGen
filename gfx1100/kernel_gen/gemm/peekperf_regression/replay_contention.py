"""CPU-only retrospective comparison."""

import sys
from argparse import ArgumentParser
from itertools import combinations
from math import sqrt
from pathlib import Path
from types import SimpleNamespace

GEMM = Path(__file__).resolve().parents[1]
GFX = GEMM.parents[1]
sys.path.insert(0, str(GFX))

from asm_opt.core import Instruction, canonical, digest, read, require, sha
from asm_opt.test.contention import diagnose
from asm_opt.micro.profile import Profile


def ranks(rows, predictor, measurement):
    # All inputs have lower-is-better direction. Ties remain in tau-b denominator.
    same = different = x = y = 0
    for a, b in combinations(rows, 2):
        dx, dy = a[predictor] - b[predictor], a[measurement] - b[measurement]
        x += dx != 0
        y += dy != 0
        same += dx * dy > 0
        different += dx * dy < 0
    return dict(
        levels=len({r[predictor] for r in rows}),
        pairs=len(rows) * (len(rows) - 1) // 2,
        comparable=same + different,
        concordant=same,
        tau_b=(same - different) / sqrt(x * y) if x * y else None,
    )


def analyze(run, profile, capture):
    evidence = read(run / "evidence.json")

    def load(path):
        filename = run / path
        require(sha(filename) == evidence[str(path)], f"modified {filename}")
        return read(filename)

    job = load("run.json")
    require(profile.info["identity"] == job["model"]["identity"], "profile changed")
    require(job["inputs"][job["plan"]] == sha(job["plan"]), "plan changed")
    plan = read(job["plan"])
    reports = {}
    for symbol in job["queue"]:
        folder = Path(symbol)
        manifest = load(folder / "manifest.json")
        parent = manifest["parent"]
        result = load(folder / "result.json")
        design = next(x for x in plan["candidates"] if x["symbol"] == symbol)
        require(parent["semantic_sha256"] == design["semantic_sha256"], "semantic mismatch")
        model = design["model"]
        launch = dict(
            arch=plan["target"],
            wave=plan["wave_size"],
            grid=model["grid"],
            threads=model["threads"],
        )
        device = result["device"]
        require(
            launch["arch"] == device["arch"]
            and launch["wave"] == device["compiled"]["wavefront_size"]
            and launch["threads"] == launch["wave"] * model["waves"],
            "launch mismatch",
        )
        program = SimpleNamespace(
            code=[Instruction(**x) for x in load(folder / "analysis.json")["code"]]
        )
        paths = [folder / "archive.json"] + sorted(
            Path(k) for k in evidence if Path(k).parent == folder and Path(k).match("refine_*.json")
        )
        archive = {a["id"]: a for path in paths for a in load(path)["legal"]}
        finalists = {a["id"]: a for a in result["finalists"]}
        rows = []
        for trial in result["trials"]:
            key = trial["id"]
            a = archive[key]
            diag = diagnose(
                program,
                manifest["domain"],
                a["order"],
                {int(i): v for i, v in a["fixes"].items()},
                profile,
                job["config"]["scheduler"],
                capture,
                **launch,
            )
            require(diag["four"], diag.get("unsupported", "missing diagnostic"))
            single, four = diag["single"]["interval"], diag["four"]["interval"]
            require(
                single == trial["score"] == a["score"] and four is not None,
                f"inconsistent or unconverged {key}",
            )
            row = dict(
                id=key, family=trial["family"], single=single, four=four, screen=1 / trial["ratio"]
            )
            if key in finalists:
                timings = finalists[key]["timings"]
                trace = "l2" if key == result["tested"] else key
                require(timings["series"]["identity"]["co"] == trial["co"], "CO mismatch")
                row.update(
                    att=result["traces"][trace]["median"]["interval"],
                    slope=timings["series"]["candidate_us"]["slope_per_tile"],
                    confirm=1 / timings["confirm"]["ratio"],
                    replicate=1 / timings["replicate"]["ratio"],
                )
            rows.append(row)
        final = [r for r in rows if "att" in r]
        require(len(final) == len(finalists), "incomplete finalists")
        metrics = {
            name: {
                p: ranks(rows if name == "screen" else final, p, name) for p in ("single", "four")
            }
            for name in ("screen", "att", "slope", "confirm", "replicate")
        }
        reports[symbol] = dict(
            rows=rows,
            metrics=metrics,
            slots=result["slots"],
            launch=launch,
            spacing=diag["spacing"],
        )
    return reports


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--snapshot", type=Path, default=GEMM / "S1_design/hw_profile/rx7900xtx.json")
    parser.add_argument("--profile", type=Path, default=GFX / "hw_prob/gpu_sim_prob/baseline")
    args = parser.parse_args()
    capture = read(args.snapshot)["captures"]["issue_trace"]
    profile = Profile(args.profile)
    print(
        canonical(
            dict(
                profile=profile.info["identity"],
                capture_sha256=digest(capture),
                runs={str(r): analyze(r, profile, capture) for r in args.runs},
            )
        )
    )
