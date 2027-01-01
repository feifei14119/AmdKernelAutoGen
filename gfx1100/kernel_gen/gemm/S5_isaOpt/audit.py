"""Replay a complete experiment using evidence only, without a GPU."""

import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT)]
from asm_opt.core import canonical, digest, read, require, sha
from asm_opt.micro.profile import Profile

from workflow.handoff import check_pins
from workflow.handoff import check_files, check_queue, baselines
from S5_isaOpt.engine import Session
from workflow.experiment import generate


class Replay(Session):
    def record(self, path, data):
        # Compare original serialization. JSON reload would turn numeric CFG keys into strings.
        require(
            path.read_bytes() == (canonical(data) + "\n").encode(), "receipt drift " + str(path)
        )


def audit(root):
    root = root.resolve()
    check_files(root)
    job = read(root / "run.json")
    plan = Path(job["plan"])
    rows = {r["symbol"]: r for r in baselines(plan)}
    require(job["advisor"] is None and Path(job["kernels"]) == ROOT / "S3_asm/kernels"
            and job["baseline_sha256"] == digest(list(rows.values())), "ASM baseline drift")
    check_queue(job["queue"])
    require(set(job["queue"]) <= rows.keys(), "unknown parent")
    check_pins(root, job, job["tools"])
    model = Profile(job["profile"])
    require(digest(model.info) == digest(job["model"]), "model drift")
    if job["gpu"]:
        require(sha(root / "host") == read(root / "host.json")["sha256"], "host drift")
    results = [Replay(root, job, model, rows[k], audit=True).run() for k in job["queue"]]
    require(
        digest(dict(results=results, failed=[])) == digest(read(root / "summary.json")),
        "incomplete or changed summary",
    )
    with TemporaryDirectory() as tmp:
        dest = Path(tmp)
        generate(root, dest)
        for f in dest.rglob("*"):
            if f.is_file():
                require(sha(f) == sha(root / f.relative_to(dest)), "report drift " + f.name)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    print("verified", len(audit(parser.parse_args().run)))
