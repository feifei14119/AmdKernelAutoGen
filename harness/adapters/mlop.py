"""Non-publishing MLOP reproduction. Only sanitized budgets enter this runner."""
import argparse
import ast
import csv
import hashlib
import json
import math
from pathlib import Path
import shlex
from statistics import median
import subprocess
import sys

STUDY = Path(__file__).resolve().parents[2] / "gfx1100/mlop/gemm/llm_study"
# Existing external gate in gfx1100/mlop/gemm/AGENTS.md, independent of historical performance.
EXTERNAL_LIMIT = 1.10


def data(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(path, obj):
    with path.open("x") as stream:
        json.dump(obj, stream, sort_keys=True, allow_nan=False)


def records(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def regression_keys(study):
    keys = (study.parent / "regression/cases.txt").read_text().splitlines()
    if not keys or len(keys) != len(set(keys)) or any(not k.strip() for k in keys):
        raise ValueError("empty or duplicate regression cases")
    return keys


def budgets(study=STUDY, *, full=False):
    """Project the authorized last-stage budget only. No scores, winner IDs or COs."""
    base = records(study / "final-audit.csv")
    inventory = {p["problem_id"]: p for p in records(study / "problems.csv")}
    audit = study / "reproduction/p0"
    stages = {r["problem"]: r for r in records(audit / "audit.csv")}
    if not inventory or not (len(inventory) == len(base) == len(stages)):
        raise ValueError("inventory coverage mismatch")
    limit, = [ast.literal_eval(n.value) for n in ast.parse((study / "search.py").read_text()).body
              if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FINALIST_LIMIT" for t in n.targets)]
    selected_keys = None if full else regression_keys(study)
    plans = []
    for i, row in enumerate(base, 1):
        key = row["problem_id"]
        if selected_keys is not None and key not in selected_keys:
            continue
        spec = inventory[key]
        selected = stages[key]
        if int(selected["index"]) != i:
            raise ValueError("audit order mismatch")
        stage = selected["stage"]
        count, options = int(row["designs"]), []
        if stage.endswith("-expanded"):
            # Extract only typed budget options from the documented declaration.
            # In particular, no shell command or workload from the document is executed.
            source = (audit / "README.md").read_text().replace("\\\n", " ")
            command, = [shlex.split(s) for s in source.splitlines() if s.startswith("python3 -B -m S3_asm.")]
            count = int(command[command.index("--count") + 1])
            odd = int(command[command.index("--odd-strides") + 1])
            schedules = command[command.index("--schedules") + 1:command.index("--out")]
            if not schedules or not all(x.isidentifier() for x in schedules) or odd < 1:
                raise ValueError("invalid expanded budget")
            options = ["--odd-strides", str(odd), "--schedules", *schedules]
            stage = "waves"
        elif stage not in {"fresh", "supplement"} or int(selected["designs"]) != count:
            raise ValueError("unrecognized budget declaration")
        problem = {k:int(spec[k]) for k in ("m", "n", "k", "lda", "ldb", "ldc")}
        problem.update({k:spec[k] for k in ("layout", "dtype", "output")})
        plans.append(dict(key=key, problem=problem, stage=stage, finalists=limit, count=count, options=options,
                          rounds=int(row["rounds"]), screen=int(row["screen_rounds"]),
                          confirm=int(row["confirm_rounds"])))
    if selected_keys is not None and [plan["key"] for plan in plans] != selected_keys:
        raise ValueError("unknown or out-of-order regression cases")
    return plans


def arm(folder, label):
    rec = data(folder / "summary.json")
    digest = sha(folder / "recommended.co")
    if (rec["sched_mode"] != 0 or digest != rec["co_sha256"]
            or not rec["kernel"].endswith("__b128_guard_v1")):
        raise ValueError("invalid or unguarded CO")
    return dict(name=label, co_sha256=digest,
                candidate=[label, str(folder / "recommended.co"), rec["kernel"], rec["grid"], rec["threads"]])


def run(log, *args):
    with log.open("x") as stream:
        subprocess.run([sys.executable, "-B", *map(str, args)], check=True,
                       stdout=stream, stderr=subprocess.STDOUT)


def evaluate(study, case, plan, cc):
    problem = plan["problem"]
    job = case / "job"
    context = case / "context"
    expanded = plan["stage"] == "waves"
    if expanded:
        cc.declare(job, context / "search", expand="waves")
    else:
        job.mkdir()
    run(case / "generate.log", "-m", "S3_asm." + cc.serial.family(problem),
        "--mnk", *(problem[k] for k in "mnk"), "--ld", *(problem[k] for k in ("lda","ldb","ldc")),
        "--layout", problem["layout"], "--dtype", problem["dtype"], "--output", problem["output"],
        "--count", plan["count"], *plan["options"], "--out", job / "compiled")
    run(case / "search.log", study / "search.py", job / "compiled", job / "search")
    measured, _, winner, expected = cc.original(job)
    if measured != problem:
        raise ValueError("compiled workload mismatch")
    final = job / "search"
    if plan["stage"] != "fresh":
        context.mkdir()
        final = context / "search"
        run(case / "confirmation.log", study / "context_confirm.py", job, final, "--gpu",
            *(["--expand-waves"] if expanded else []))
        winner = cc.confirm(job, final, expand="waves" if expanded else False)
    run(case / "external.log", study / "rematch.py", final, "--rounds", plan["rounds"],
        "--out", case / "external", *(["--llama"] if cc.serial.use_llama(problem) else []))
    panel = cc.read_panel(problem, case / "external", [arm(final, "ours")],
                          plan["rounds"], cc.external(problem))
    if cc.conditions(panel) != expected:
        raise ValueError("external working point drift")
    times = cc.serial.table.validate(problem, panel)
    ours = times.pop("ours")
    score = dict(key=plan["key"], co=winner["co_sha256"], ours_us=ours, external_us=times,
                 ratio=ours / min(times.values()), stage=plan["stage"])
    write(case / "score.json", score)
    validate_case(case, plan)
    # Atomic publication after validation, so a crash cannot seal a partial result.
    (case / "score.json").rename(case / "complete.json")
    print(json.dumps(score, allow_nan=False), flush=True)


def validate_panel(folder, p, rounds):
    panel = data(folder / "summary.json")
    n = panel["ring"]
    if ((folder / "failure.json").exists() or panel["clock"] != "auto"
            or panel["verified"] is not True or panel["accumulator"] != "fp32" or not panel["device"]
            or type(n) is not int or n <= 0 or type(panel["warm"]) is not int
            or panel["warm"] != ((127 + n) // n) * n or panel["rounds"] != rounds
            or panel["mnk"] != [p[k] for k in "mnk"]
            or panel["ld"] != [p[k] for k in ("lda", "ldb", "ldc")]
            or any(panel[k] != p[k] for k in ("dtype", "output", "layout"))):
        raise ValueError("workload or AUTO timing mismatch")
    names = panel["index"]
    rows = records(folder / "samples.csv")
    if (not names or len(set(names)) != len(names) or set(names) != set(panel["arms"])
            or len(rows) != rounds * len(names)):
        raise ValueError("incomplete samples")
    for i, sample in enumerate(rows):
        r, j = divmod(i, len(names))
        idx = (r + j) % len(names)
        us = float(sample["us"])
        if (int(sample["round"]) != r or int(sample["arm"]) != idx
                or not math.isfinite(us) or us <= 0 or us != panel["arms"][names[idx]]["samples_us"][r]):
            raise ValueError("sample drift")
    for a in panel["arms"].values():
        if (len(a["samples_us"]) != rounds or median(a["samples_us"]) != a["median_us"]
                or a["checked"] != 2 * p["m"] * p["n"]
                or any(not math.isfinite(a[k]) or a[k] < 0 for k in ("max_abs", "max_scaled"))
                or a["max_scaled"] > 2.0001e-5 + {"fp32":0, "fp16":2**-11, "bf16":2**-8}[p["output"]] * 1.00003):
            raise ValueError("incomplete numerical verification or timing")
    return panel


def _bind(panel, candidates, order):
    if list(panel["index"][:len(order)]) != order or set(panel["candidates"]) != set(order):
        raise ValueError("panel candidate set or order mismatch")
    for name in order:
        c = candidates[name]
        receipt = panel["candidates"][name]
        if (receipt["sha256"] != c["co_sha256"]
                or receipt["symbol"] != c["candidate"][2]
                or [receipt["grid"], receipt["threads"]] != list(map(int, c["candidate"][3:]))):
            raise ValueError("panel candidate identity mismatch")


def _ranking(job, plan, screen, confirm):
    manifest = data(job / "compiled/candidates.json")
    summary = data(job / "search/summary.json")
    rejected = {r["geometry"] for r in summary["rejected"]}
    entries = [c for c in manifest["candidates"] if c["directory"] not in rejected]
    candidates = {e["name"]:e for e in entries}
    if not entries or len(entries) != len(candidates):
        raise ValueError("missing or duplicate compiled candidate")
    for c in entries:
        folder = job / "compiled" / c["directory"]
        for obj in [c] if c["kind"] == "hip" else [c, c["flat"]]:
            for field, digest in (("co", "co_sha256"), ("source", "sha256")):
                path = folder / obj[field]
                if (not path.resolve().is_relative_to((job / "compiled").resolve())
                        or sha(path) != obj[digest] or obj["co_sha256"] != c["co_sha256"]):
                    raise ValueError("compiled candidate changed")
    _bind(screen, candidates, list(candidates))
    ranked = sorted((k for k,c in candidates.items() if c["kind"] != "hip"),
                    key=lambda k:screen["arms"][k]["median_us"])
    order = ranked[:plan["finalists"]][::-1]
    _bind(confirm, candidates, order)
    selected = min(order, key=lambda k:confirm["arms"][k]["median_us"])
    if (summary["winner"] != selected or summary["co_sha256"] != candidates[selected]["co_sha256"]
            or summary["co_sha256"] != sha(job / "search/recommended.co")):
        raise ValueError("confirmation winner mismatch")
    return candidates, order


def validate_case(case, plan):
    p = plan["problem"]
    job = case / "job"
    primary = job / "search"
    final = primary if plan["stage"] == "fresh" else case / "context/search"
    screen = validate_panel(primary / "screen", p, plan["screen"])
    confirm = validate_panel(primary / "confirm", p, plan["confirm"])
    external = validate_panel(case / "external", p, plan["rounds"])
    candidates, finalists = _ranking(job, plan, screen, confirm)
    winner = arm(final, "ours")
    summary = data(final / "summary.json")
    if (summary["co_sha256"] != candidates[summary["winner"]]["co_sha256"]
            or summary["problem"] != dict(p, ld=external["ld"])):
        raise ValueError("final winner not bound to workload and candidate")
    _bind(external, {"ours": winner}, ["ours"])
    expected = ["ours", "hipblas"]
    if p["dtype"] != "fp32":
        expected.append("rocwmma")
        if p["layout"] == "rcr" and p["ldc"] == p["n"]:
            expected.append("llama.cpp")
    times = {k:a["median_us"] for k,a in external["arms"].items()}
    ours = times.pop("ours")
    score = data(case / ("complete.json" if (case / "complete.json").exists() else "score.json"))
    if (external["index"] != expected or winner["co_sha256"] != external["candidates"]["ours"]["sha256"]
            or score != dict(key=plan["key"], stage=plan["stage"], co=winner["co_sha256"],
                             ours_us=ours, external_us=times, ratio=ours / min(times.values()))
            or score["ratio"] > EXTERNAL_LIMIT):
        raise ValueError(f"{plan['key']} external acceptance failed")
    fields = ("device", "clock", "ring", "warm", "ring_cap", "graph_execution")
    if screen["executable"] != confirm["executable"]:
        raise ValueError("search host changed")
    panels = [screen, confirm]
    if final != primary:
        context = data(final / "summary.json")["context"]
        if not context["panels"] or (plan["stage"] == "waves") != (job / "expanded-context.json").exists():
            raise ValueError("missing confirmation declaration")
        field = context.get("field", finalists)
        if len(field) != len(context["panels"]) or len(set(field)) != len(field):
            raise ValueError("incomplete rotations")
        pooled = {name:[] for name in field}
        for i, receipt in enumerate(context["panels"]):
            folder = final / f"rotation-{i:02d}"
            panel = validate_panel(folder, p, plan["rounds"])
            _bind(panel, candidates, field[i:] + field[:i])
            for name in field:
                pooled[name].extend(panel["arms"][name]["samples_us"])
            if (panel["executable"] != external["executable"]
                    or receipt["summary_sha256"] != sha(folder / "summary.json")
                    or receipt["samples_sha256"] != sha(folder / "samples.csv")):
                raise ValueError("changed context")
            panels.append(panel)
        scores = {name:median(xs) for name,xs in pooled.items()}
        if plan["stage"] == "waves":
            fastest = [min(row) for row in zip(*pooled.values(), strict=True)]
            scores = {name:sorted(x/y for x,y in zip(xs,fastest,strict=True))[(3*len(xs)-1)//4]
                      for name,xs in pooled.items()}
        if min(field, key=scores.get) != summary["winner"]:
            raise ValueError("wrong rotation winner")
    if any(panel[k] != external[k] for panel in panels for k in fields):
        raise ValueError("working point drift")
    return score


def reproduce(study, out):
    sys.path.insert(0, str(study.parent))
    from llm_study import context_confirm as cc
    plans = data(out / "budgets.json")
    inventory = cc.serial.table.inventory()
    if [p["key"] for p in plans] != regression_keys(study):
        raise ValueError("regression selection mismatch")
    for index, plan in enumerate(plans, 1):
        case = out / f"case-{index:03d}"
        if cc.serial.workload(inventory[plan["key"]]) != plan["problem"]:
            raise ValueError("changed problem")
        if case.exists():
            if not (case / "complete.json").exists():
                raise ValueError("unfinished case requires independent recovery")
            validate_case(case, plan)
            continue
        case.mkdir()
        print(index, plan["key"], case, flush=True)
        evaluate(study, case, plan, cc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--gpu", action="store_true")
    args = parser.parse_args()
    if args.gpu:
        if args.out is None:
            parser.error("--gpu requires an output directory")
        reproduce(args.study, args.out)
    else:
        print(json.dumps(budgets(args.study), indent=2))
