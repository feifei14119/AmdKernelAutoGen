"""Matched-PC control for initial skew. Each pair uses the same executable."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
from . import mixed, common

PANEL = "ingress-phase"
MASKS = (0, 32, 32, 0, 0, 32, 32, 0)


def collect(out):
    out.mkdir()
    loops = out / "loops.inc"
    loops.write_text(mixed.generate(4, PANEL, runtime_phase=True))
    exe = out / "bench"
    src = mixed.ROOT / "mixed.hip"
    subprocess.run(
        [common.CORE / "bin/hipcc", "-O2", "--offload-arch=gfx1100", "-I", out, src, "-o", exe],
        check=True,
    )
    hashes = {f.name: common.sha(f) for f in (exe, loops, src)}
    traces = {}
    for i, mask in enumerate(MASKS):
        folder = out / f"{i}-{mask}"
        folder.mkdir()
        env = dict(os.environ, FF_PHASE_MASK=str(mask))
        ticks = folder / "ticks"
        common.require(common.sha(exe) == hashes["bench"], "executable changed")
        subprocess.run([exe, ticks, "long"], check=True, env=env)
        rows = mixed.analyze(ticks, 4, PANEL)
        hashes[folder.name] = common.sha(ticks)
        if i < 2:
            att = mixed.trace(folder, exe, rows, env=env)
            traces[str(mask)] = dict(
                att=att, rows=[dict(pc=r["pc"], samples=r["att_samples"]) for r in rows]
            )
    common.require(
        [r["pc"] for r in traces["0"]["rows"]] == [r["pc"] for r in traces["32"]["rows"]],
        "PC drift",
    )
    (out / "capture.json").write_text(json.dumps(dict(hashes=hashes, traces=traces)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collect(args.out.resolve())
