"""Post-search A/A and reciprocal comparisons. The archive never enters generation."""
import argparse
import json
from pathlib import Path
from statistics import median
import subprocess

from . import device, gfx1100, mlop
from .. import resources, sandbox


def archive(root, plans):
    """Locate the last authorized panel by content, independent of job numbering."""
    rows = {r["problem"]:r for r in mlop.records(mlop.STUDY / "reproduction/p0/audit.csv")}
    paths = {mlop.sha(path):path.parent for path in sorted(root.rglob("external/summary.json"))}
    result = {}
    for plan in plans:
        key = plan["key"]
        row = rows[key]
        path = paths[row["panel_sha256"]]
        panel = mlop.validate_panel(path, plan["problem"], plan["rounds"])
        previous = path.parent / "search"
        digest = mlop.arm(previous, "previous")["co_sha256"]
        if digest != row["co_sha256"] or digest != panel["candidates"]["ours"]["sha256"]:
            raise ValueError(f"incorrect reference {key}")
        result[key] = previous
    return result


def classify(panels):
    summaries = {}
    for order in ("aa", "ab", "ba"):
        a, b = [panels[order]["arms"][key]["samples_us"] for key in ("ours", "previous")]
        summaries[order] = dict(times=[median(a), median(b)],
                                ratio=median(x / y for x,y in zip(a, b, strict=True)))
    # A is the historical kernel. Retain direction only if paired and unpaired agree.
    elapsed = gfx1100.compare(*(s["times"] for s in summaries.values()))
    paired = gfx1100.compare(*([s["ratio"], 1] for s in summaries.values()))
    return dict(panels=summaries, judgment=elapsed if elapsed == paired else "unresolved")


def cross(root, out, plan, previous, current, workpoint, gpu):
    out.mkdir(exist_ok=True)
    study = root / "gfx1100/mlop/gemm/llm_study"
    p = plan["problem"]
    panels = {}
    for order in ("aa", "ab", "ba"):
        dest = out / order
        paths = [previous if c == "a" else current for c in order]
        digest = {name:mlop.arm(path, name)["co_sha256"]
                  for name, path in zip(("ours", "previous"), paths)}
        if not dest.exists():
            if not gpu:
                raise ValueError("missing panel; replay is read-only")
            if dest.with_suffix(".log").exists():
                raise ValueError("interrupted panel requires review")
            cmd = ["bash", "-euc", """
cd "$1/gfx1100/kernel_gen/gemm"
export ROCM_PATH=/opt/rocm
export PATH="/opt/rocm/llvm/bin:/opt/rocm/bin:$PATH"
export PYTHONPATH="$PWD:$PWD/S1_design:$1/gfx1100"
shift
exec python3 -B "$@"
""", "cross", str(root), str(study / "rematch.py"), str(paths[0]), "--previous", str(paths[1]),
                   "--rounds", str(plan["rounds"]), "--out", str(dest)]
            if "llama.cpp" in workpoint["arms"]:
                cmd.append("--llama")
            inputs = [path / name for path in (previous, current) for name in ("summary.json", "recommended.co")]
            wrapped = sandbox.prepare(root, out, cmd, inputs=inputs, gpu=True,
                                      **gfx1100.source_view(root, "mlop", comparison=True))
            with dest.with_suffix(".log").open("x") as log:
                subprocess.run(wrapped, check=True, stdout=log, stderr=log, timeout=1800)
        panel = mlop.validate_panel(dest, p, plan["rounds"])
        if (panel["index"] != ["ours", "previous", *workpoint["index"][1:]]
                or {n:r["sha256"] for n,r in panel["candidates"].items()} != digest
                or any(panel[k] != workpoint[k] for k in ("device", "ring", "warm", "graph_execution", "executable"))):
            raise ValueError("incompatible reciprocal comparison")
        panels[order] = panel
    result = classify(panels)
    result.update(problem=plan["key"], identical=(mlop.sha(current / "recommended.co")
                                                 == mlop.sha(previous / "recommended.co")))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--outputs", type=Path)
    parser.add_argument("--snapshot", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--gpu", action="store_true")
    args = parser.parse_args()
    plans = mlop.budgets()
    refs = archive(args.archive.resolve(), plans)
    if not args.outputs and not args.gpu:
        print(json.dumps(dict(verified_references=len(refs))))
        return
    if not (args.out and args.snapshot and args.outputs):
        parser.error("need --outputs, --snapshot, --out for comparisons")
    source, root, out = (p.resolve() for p in (args.outputs, args.snapshot, args.out))
    gfx1100.validate_output("mlop", source)
    out.mkdir(parents=True, exist_ok=True)
    if out.is_relative_to(source) or out.is_relative_to(root):
        raise ValueError("keep comparison evidence independent")
    from contextlib import nullcontext
    import uuid
    attempt = out / (uuid.uuid4().hex + ".jsonl")
    with resources.lease("gpu" if args.gpu else "cpu", 3600), (
            device.observe(attempt) if args.gpu else nullcontext()):
        for i, plan in enumerate(plans, 1):
            case = source / f"case-{i:03d}"
            current = case / ("job/search" if plan["stage"] == "fresh" else "context/search")
            workpoint = mlop.data(case / "external/summary.json")
            result = cross(root, out / case.name, plan, refs[plan["key"]], current, workpoint, args.gpu)
            print(json.dumps(result, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
