"""Offline instruction diagnostics from a GEMM delivery audit, without measurement."""
import argparse
from pathlib import Path

from asm_opt.core import read, require, sha
from S5_isaOpt.diagnostics.final_report import trace


def replay(audit, out):
    files = read(audit / "manifest.json")["files"]
    for name in ("recommended.s", "evidence/winner.att.json"):
        require(files.get(name) == sha(audit / name), f"delivery mismatch: {name}")
    evidence = audit / "evidence"
    meta = read(evidence / "winner.att.json")
    require("(gfx1100)" in meta["device"], "expected gfx1100")
    require(not out.resolve().is_relative_to(audit.resolve()), "output must be outside audit")
    out.mkdir(parents=True, exist_ok=False)
    trace(evidence, (audit / "recommended.s").read_text(), out)
    data = read(out / "ttrace.json")
    print(out / "ttrace.html")
    if not data["estimated_axes"]:
        print("Unverified ATT ticks only. No corrected cycle diagnostics.")
    for wave, axis in zip(data["waves"], data["estimated_axes"] or []):
        print(wave["name"], axis["clock_source"], axis.get("period_sclk", "no complete periods"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    replay(args.audit, args.out)
