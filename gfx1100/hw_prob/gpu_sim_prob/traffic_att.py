"""Cross-check the timed instructions on a separately traced dispatch."""

import argparse
import fcntl
import json
import os
from statistics import median
from pathlib import Path
import subprocess

from .common import CORE, require, sha
from .traffic import body, cases


def trace(sample, out):
    out.mkdir()
    data = json.loads((sample / "traffic.json").read_text())
    exe = sample / "probe"
    require(data["panel"] == "joint" and sha(exe) == data["hashes"]["probe"], "wrong experiment")
    kernels = {}
    summaries = []
    for c in cases("joint"):
        key = (c["width"], c["n"], c["kind"])
        k = kernels.setdefault(key, len(kernels))
        if c["waves"] != 4 or c["level"] not in ("GL0", "DRAM") or c["n"] != 4:
            continue
        target = out / (c["level"] + "-" + c["kind"])
        args = [
            CORE / "bin/rocprofv3",
            "--att",
            "--att-simd-select",
            "0",
            "--att-target-cu",
            "1",
            "--att-library-path",
            CORE / "lib",
            "--att-shader-engine-mask",
            "63",
            "--kernel-include-regex",
            f"^bench{k}$",
            "--kernel-iteration-range",
            "[2-2]",
            "-d",
            target,
            "--",
            exe,
        ]
        line = " ".join(
            map(
                str,
                [k, *(c[field] for field in ("blocks", "waves", "size", "stride", "warm", "lo"))],
            )
        )
        with (out / (target.name + ".log")).open("x") as log:
            subprocess.run(args, input=line + "\n", text=True, stdout=log, stderr=log, check=True)
        files = sorted(target.rglob("se*_wv*.json"))
        require([p.name.split("_")[0] for p in files] == [f"se{x}" for x in range(6)], "missing SE")
        gaps = []
        ops = [s.split()[0] for s in body(c)]
        for path in files:
            obj = json.loads(path.read_text())
            inst = obj["wave"]["instructions"]
            require(obj["num_insts"] == obj["num_stitched"] == len(inst), "partial wave")
            table = {
                r[2]: ("clock" if "HW_REG_SHADER_CYCLES" in r[0] else r[0].split()[0])
                for r in json.loads((path.parent / "code.json").read_text())["code"]
                if r[0].strip()
            }
            events = [(table[line], t + stall) for t, _, stall, _, line in inst]
            marks = [i for i, (op, _) in enumerate(events) if op == "clock"]
            require(len(marks) == 2, "missing timed markers")
            seq = events[marks[0] + 1 : marks[1]]
            require([op for op, _ in seq] == ops * (3 * c["lo"]), "timed opcodes differ")
            for start in range(len(ops), len(seq) - len(ops), len(ops)):
                gaps.append([seq[j + 1][1] - seq[j][1] for j in range(start, start + len(ops))])
        summaries.append(
            dict(
                spec=c,
                ops=ops,
                gap_ticks=[median(v) for v in zip(*gaps)],
                hashes={f.name: sha(f) for f in files},
            )
        )
    (out / "att.json").write_text(json.dumps(dict(probe=sha(exe), rows=summaries), indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gpu", action="store_true", required=True)
    p.add_argument("--sample", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        trace(a.sample.resolve(), a.out.resolve())
