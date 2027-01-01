"""Confirm fixed-search winners together in one independent external panel."""
import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3] / "kernel_gen/gemm"


def command(args):
    cmd = [sys.executable, "-B", "-m", "S6_bench.external.fixed",
           "--rounds", str(args.rounds), "--out", str(args.out.resolve())]
    previous = None
    for label, run in (("ours", args.run), ("previous", args.previous)):
        if not run:
            continue
        summary = json.loads((run / "summary.json").read_text())
        co = (run / "recommended.co").resolve()
        if sha256(co.read_bytes()).hexdigest() != summary["co_sha256"]:
            raise ValueError("winner changed after search")
        p = summary["problem"]
        key = (p, summary["output"])
        if previous is None:
            cmd += ["--mnk", *(str(p[x]) for x in "mnk"), "--dtype", p["dtype"],
                    "--layout", p["layout"], "--ld", *map(str, p["ld"]), "--output", summary["output"]]
            previous = key
        elif key != previous:
            raise ValueError("incompatible workloads")
        cmd += ["--candidate", label, str(co), summary["kernel"], str(summary["grid"]), str(summary["threads"])]
    if args.llama:
        cmd.append("--llama")
    return cmd


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run", type=Path)
    ap.add_argument("--previous", type=Path)
    ap.add_argument("--llama", action="store_true")
    ap.add_argument("--rounds", type=int, default=24)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.run(command(args), cwd=ROOT, check=True)
