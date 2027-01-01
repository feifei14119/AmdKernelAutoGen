"""Publish only independently checked whole-kernel comparison panels."""
import argparse
import csv
from hashlib import sha256
import json
import math
import os
from functools import lru_cache
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
ARMS = ("ours", "rocwmma", "llama.cpp", "hipblas")


@lru_cache(maxsize=1)
def result_dirs():
    with (ROOT.parent / "kernels.csv").open() as f:
        rows = list(csv.DictReader(f))
    folders = {r["problem_id"]: ROOT.parent / r["directory"] for r in rows}
    if len(folders) != len(rows) or len(set(folders.values())) != len(rows):
        raise ValueError("duplicate problem or output directory")
    if any(path.parent != ROOT.parent / "out" for path in folders.values()):
        raise ValueError("invalid output directory")
    return folders


def result_dir(key):
    # New, unexported problems do not yet have a winner in kernels.csv.
    if Path(key).name != key or key in ("", ".", ".."):
        raise ValueError("invalid problem ID")
    return result_dirs().get(key, ROOT.parent / "out" / key)


def evidence_path(path):
    return os.path.relpath(path, ROOT)


def inventory():
    with (ROOT / "problems.csv").open() as f:
        rows = list(csv.DictReader(f))
    by_id = {r["problem_id"]: r for r in rows}
    if len(rows) != len(by_id):
        raise ValueError("duplicate IDs")
    return by_id


def validate(r, panel):
    m, n, k, *ld = [int(r[x]) for x in ("m", "n", "k", "lda", "ldb", "ldc")]
    logical = [k, k if r["layout"] == "rcr" else n, n]
    if (not panel["verified"] or panel["rounds"] < 3 or panel["mnk"] != [m, n, k]
            or panel.get("ld", logical) != ld or any(panel[x] != r[x] for x in ("dtype", "layout", "output"))):
        raise ValueError("incompatible problem or incomplete verification")
    arms = panel["arms"]
    if "ours" not in arms or not any(a in arms for a in ARMS[1:]):
        raise ValueError("need both our kernel and an external arm")
    for arm in arms.values():
        samples = arm["samples_us"]
        if (len(samples) != panel["rounds"] or not all(math.isfinite(t) and t > 0 for t in samples)
                or median(samples) != arm["median_us"]):
            raise ValueError("invalid samples")
    return {a: arms[a]["median_us"] for a in ARMS if a in arms}


def archive(problem, summary, phase):
    r = inventory()[problem]
    panel = json.loads(summary.read_text())
    validate(r, panel)
    ours = panel["candidates"]["ours"]
    if sha256(Path(ours["co"]).read_bytes()).hexdigest() != ours["sha256"]:
        raise ValueError("winner CO drift")
    dest = result_dir(problem) / (phase + ".json")
    dest.parent.mkdir(exist_ok=True, parents=True)
    payload = json.dumps(panel, indent=2, ensure_ascii=False)+"\n"
    if dest.exists() and dest.read_text() != payload:
        raise ValueError("choose another phase to preserve earlier measurements")
    dest.write_text(payload)


def render():
    rows = []
    for key, r in inventory().items():
        folder = result_dir(key)
        panels = sorted(folder.glob("panel-*.json"))
        values = {}
        if panels:
            panel = json.loads(panels[-1].read_text())
            times = validate(r, panel)
            us = times["ours"]
            best = min(t for a, t in times.items() if a != "ours")
            values = {a + "_us": f"{t:.6f}" for a, t in times.items()}
            values.update(ours_over_fastest=f"{us/best:.5f}", rounds=panel["rounds"],
                          ours_TFLOPS=f"{2*math.prod(panel['mnk']) / us / 1e6:.4f}",
                          evidence=evidence_path(panels[-1]))
            state = "measured" if us <= 1.10*best else "needs_analysis"
        elif (folder / "verification.json").exists():
            state = "baseline_verified"
        else:
            state = "pending"
        rows.append(dict(r, status=state, **values))
    with (ROOT / "performance.csv").open("w", newline="") as f:
        keys = [*inventory()[rows[0]["problem_id"]], "status", *(a+"_us" for a in ARMS),
                "ours_TFLOPS", "ours_over_fastest", "rounds", "evidence"]
        writer = csv.DictWriter(f, fieldnames=keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archive", nargs=3, metavar=("PROBLEM_ID", "PANEL_JSON", "STAGE"))
    args = cli.parse_args()
    if args.archive:
        key, file, stage = args.archive
        if not stage.isdecimal() or len(stage) != 3:
            cli.error("STAGE must be a three-digit sequence")
        archive(key, Path(file), "panel-" + stage)
    render()
