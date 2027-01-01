"""Pre-register independent scheduling probes, collect, then audit CPU forecasts."""

import argparse
import fcntl
import os
import subprocess
from pathlib import Path

from hw_prob.gpu_sim_prob import mixed
from ..api import model_id
from ..fast import Model, steady
from ..fast.screen import estimate
from ..isa import parse
from ..profile import ROOT, GFX, check, digest, load, read, save

WAVES = (1, 2, 4)
POLICY = dict(significance=0.05, top_k=2, cache="GL0", warm=128, delay_ms=5)


def compiled(profile):
    for w in WAVES:
        model = Model(profile, waves=w, cache=POLICY["cache"])
        for name, split in mixed.cases("issue"):
            src = ".Lwindow:\n" + "\n".join(mixed.body(name))
            path = parse(src, branches={".Lwindow": True})
            yield f"{w}/{name}", split, src, tuple(map(model.compile, path))


def freeze():
    p = load()
    rows = {}
    for key, split, src, code in compiled(p):
        base = steady(code)
        rows[key] = dict(split=split, source=digest(src), estimate=estimate(code),
                         steady=base["period"], converged=base["converged"])
    sources = {f.name: mixed.core.sha(f) for f in (ROOT / "fast").glob("*.py")}
    probes = {f: mixed.core.sha(mixed.ROOT / f) for f in ("issue_pairs.hip", "mixed.py", "issue_pairs.py")}
    return dict(rows=rows, model=model_id(), profile=digest(p), fast=sources,
                probes=probes, policy=POLICY)


def capture(folder):
    check(read(folder / "freeze.json") == freeze(), "prediction drift")
    mode = Path("/sys/bus/pci/devices") / os.getenv("GPU_PCI", "0000:03:00.0") / "power_dpm_force_performance_level"
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with (folder / "clocks.json").open("x") as f:
            subprocess.run([GFX / "clock_control/clock.sh", "status"], stdout=f, check=True)
        for w in WAVES:
            check(mode.read_text().strip() == "auto", "AUTO required")
            mixed.collect(folder / f"w{w}", w, False, "issue")
            check(mode.read_text().strip() == "auto", "AUTO drift")
        save(folder / "capture.json", dict(policy="auto", frozen=digest(read(folder / "freeze.json")),
             clocks=mixed.core.sha(folder / "clocks.json"),
             panels=[mixed.core.sha(folder / f"w{w}/mixed.json") for w in WAVES]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--freeze", type=Path)
    mode.add_argument("--gpu", type=Path)
    args = cli.parse_args()
    if args.freeze:
        save(args.freeze / "freeze.json", freeze())
    else:
        capture(args.gpu)
