"""Non-publishing reproduction of the complete project inventory."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def reproduce(study: Path, out: Path):
    sys.path.insert(0, str(study.parent))
    from llm_study import serial, table

    problems = table.inventory()
    with (study / "final-audit.csv").open() as f:
        budgets = [(r["problem_id"], r["designs"], int(r["rounds"])) for r in csv.DictReader(f)]
    if not problems or len(budgets) != len(problems) or set(problems) != {b[0] for b in budgets}:
        raise ValueError("audit and problem inventory differ")

    with (out / "budgets.csv").open("x") as stream:
        writer = csv.writer(stream)
        writer.writerow(("problem_id", "designs", "rounds"))
        writer.writerows(budgets)

    def run(name, *args):
        subprocess.run([sys.executable, "-B", study / name, *args], check=True)

    for i, (key, count, rounds) in enumerate(budgets, 1):
        problem = problems[key]
        # serial.py requires /tmp, and search validates absolute paths in manifests.
        # Move only after final verification. On interruption the logged scratch remains.
        root = out if out.is_relative_to("/tmp") else Path("/tmp")
        base = Path(tempfile.mkdtemp(prefix=f"case-{i:03d}-", dir=root))
        try:
            evaluate(base, i, key, count, rounds, problem, run, serial, table)
        finally:
            if root != out:
                shutil.move(str(base), out / base.name)


def evaluate(base, i, key, count, rounds, problem, run, serial, table):
    print(i, key, base, flush=True)
    run("serial.py", "--cpu-only", "--problem", key, "--count", count, "--work", base)
    job, = base.glob(key + "-*")
    run("search.py", job / "compiled", job / "search")
    llama = serial.use_llama(problem)
    run("rematch.py", job / "search", "--rounds", str(rounds), "--out", job / "external",
        *(["--llama"] if llama else []))
    names = ["ours", "hipblas"]
    if problem["dtype"] != "fp32":
        names.append("rocwmma")
    if llama:
        names.append("llama.cpp")
    panel = serial.panel(job / "external/summary.json", problem, names, rounds)
    winner = json.loads((job / "search/summary.json").read_text())
    if panel["candidates"]["ours"]["sha256"] != winner["co_sha256"]:
        raise ValueError(f"{key} CO mismatch")
    times = table.validate(problem, panel)
    ours = times.pop("ours")
    ratio = ours / min(times.values())
    print(json.dumps(dict(problem=key, ours_us=ours, external_us=times, ratio=ratio),
                     allow_nan=False), flush=True)
    # Existing external acceptance requirement in gfx1100/mlop/gemm/AGENTS.md.
    if ratio > 1.10:
        raise ValueError(f"{key} external performance gate failed")


if __name__ == "__main__":
    reproduce(*map(Path, sys.argv[1:]))
