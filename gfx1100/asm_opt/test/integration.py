"""Explicit GPU acceptance. All generated files go inside a fresh directory."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from asm_opt.core import ROOT, new, save
from asm_opt.harness import ROCM, run
from asm_opt.test.kernels.generate import CASES, generate


def cli(*args):
    cmd = [sys.executable, "-B", "-m", "asm_opt", *map(str, args)]
    return json.loads(subprocess.check_output(cmd, text=True, cwd=ROOT.parent))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("out", type=Path)
    a.add_argument("--device", type=int, default=0)
    a.add_argument("--model", type=Path)
    a.add_argument("--no-trace", action="store_true")
    args = a.parse_args()
    out = new(args.out)
    src = out / "inputs"
    generate(src)
    host = out / "host"
    run(
        out,
        [
            ROCM / "bin/hipcc",
            "--offload-arch=gfx1100",
            ROOT / "test/kernels/host.cpp",
            "-O2",
            "-lcrypto",
            "-o",
            host,
        ],
    )
    ev = ["--evaluator", host, "--device", args.device, "--elements", 131072]
    summary = {}
    for name in CASES:
        for level in ("L1", "L2"):
            key = name + "-" + level
            path = out / key
            plugin = ROOT / "test/transpose_plugin.py" if name == "lds_transpose" else "generic"
            opt = ["--model", args.model.resolve()] if args.model else []
            t = cli(
                "tune",
                "--seed",
                src / (name + ".s"),
                "--level",
                level,
                "--plugin",
                plugin,
                "--budget",
                3,
                "--out",
                path,
                *opt,
            )
            pivot = t["selected"][0]
            r = cli("replay", "--run", path, "--variant", pivot, "--out", out / (key + "-replay"))
            assert r["source_sha256"] == pivot
            summary[key] = {"tune": t, "evaluated": []}
            trace = ["--trace"] if not args.no_trace and level == "L2" else []
            results = cli("batch", "--run", path, *ev, "--rounds", 3, *trace)
            for result in results["attempts"]:
                variant = result["variant"]
                assert result["status"] == "VERIFIED"
                if variant != "baseline":
                    assert result["original_co"] == summary[key]["evaluated"][0]["co"]
                summary[key]["evaluated"].append(result)
            base, cand = summary[key]["evaluated"][:2]
            assert base["co"] != cand["co"] and cand["original_co"] == base["co"]
            if key == "vector_add-L2":
                for label, comp in [("AA", base), ("AB", cand)]:
                    result = cli(
                        "confirm",
                        "--run",
                        path,
                        "--variant",
                        comp["variant"],
                        *ev,
                        "--policy",
                        ROOT / "test/policy.json",
                        "--reference",
                        base["attempt"],
                        "--attempt",
                        comp["attempt"],
                    )
                    summary[key][label] = result
            cli("report", "--run", path, "--out", path / "report")
            save(out / "summary.json", summary)
            print(key, "OK", len(t["selected"]), cand.get("complete_waves"), flush=True)


if __name__ == "__main__":
    main()
