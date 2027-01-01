"""Run two external controls against a verified, freshly traced search."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def control(config, mode):
    import copy
    item = copy.deepcopy(config)
    online = item["online"]
    del online["trace_policy"]
    if mode == "static":
        online["static_proposals"] = True
        del online["sim_filter"]
    elif mode != "sim":
        raise ValueError("unknown control")
    return item


def budget(cfg):
    """Compare the actual frozen limits, including CPU speculation."""
    required = ("max_gpu", "max_fast", "max_seconds", "batches", "seed", "protocol")
    return {k: cfg[k] for k in required} | {k: cfg.get(k, default) for k, default in (
        ("search_protocol", None), ("prefetch_workers", 0), ("round_prefetch_workers", 0),
        ("prefetch_seconds", 180), ("first_round_fast", 0),
        ("round_fast_cap", 0), ("periodic_seeds", 0),
    )}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    batch, dest = args.batch.resolve(), args.output.resolve()
    cfg = json.loads((batch / "config.json").read_text())
    job = json.loads((batch / "job.json").read_text())
    if (job["mode"] != "fresh" or job["options"] or job["device"] or
            not (batch / "search/summary.json").exists()):
        parser.error("expected a completed default fresh search")
    dest.mkdir(parents=True, exist_ok=False)
    rows = {}
    def collect(run, name):
        d = run / "search"
        context = json.loads((d / "checkpoint.json").read_text())["context"]
        result = json.loads((d / "summary.json").read_text())
        winner = next(r for r in result["kernels"] if r["winner"] == result["winner"])
        comparable = {k: context[k] for k in ("plan", "origin", "tools", "model", "queue")}
        comparable["budget"] = budget(context["config"])
        if rows and comparable != rows["trace"]["inputs"]:
            raise ValueError("input or budget drift")
        rows[name] = dict(inputs=comparable, tested=result["tested"], elapsed=result["elapsed"],
                          rate=winner["rate"], outer=winner.get("outer_tflops"),
                          cycles=winner["cycles"], symbol=winner["symbol"])
        (dest / "comparison.json").write_text(json.dumps(rows, indent=2))
        print(name, winner["rate"], result["tested"], flush=True)
    collect(batch, "trace")
    for mode in ("sim", "static"):
        path = dest / (mode + ".json")
        path.write_text(json.dumps(control(cfg, mode)))
        cmd = [sys.executable, "-B", "workflow.py", "online"]
        out = dest / mode
        subprocess.run(cmd + ["optimize", "--gpu", "--from-asm", batch / "baseline",
                              "--isa-config", path, "--out", out], cwd=ROOT, check=True)
        subprocess.run(cmd + ["verify", "--out", out], cwd=ROOT, check=True)
        collect(out, mode)


if __name__ == "__main__":
    main()
