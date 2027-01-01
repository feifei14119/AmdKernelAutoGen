"""Collect paired short AUTO diagnostics outside an Online batch."""

import argparse
import fcntl
import os
import re
import shutil
import subprocess
from contextlib import ExitStack
from pathlib import Path

from asm_opt.confirmation import measure
from asm_opt.core import read, require, save, sha
from asm_opt_plugin import measure_core
from asm_opt_plugin.core_worker import Clock, OversizedWindow
from clock_control.lease import current
from S5_isaOpt import workpoint

CADENCE = {"short": workpoint.SHORT_AUTO}
ARMS = (0, 0, 1, 1)


def verified_row(batch, dest):
    """Use only a batch's frozen recommendation and original uninstrumented CO."""
    archive = batch / "audit"
    manifest = read(archive / "manifest.json")

    def checked(name):
        path = archive / name
        require(sha(path) == manifest["files"].get(name), f"archive changed: {name}")
        return path

    summary = read(checked("summary.json"))
    require(summary == read(checked("evidence/summary.json")), "summary drift")
    winner = summary["winner"]
    require(re.fullmatch("[a-f0-9]{64}", winner), "invalid winner")
    job = read(checked("evidence/checkpoint.json"))
    row = None
    for key, stamp in sorted(job["steps"].items()):
        if not key.startswith("round-"):
            continue
        require(Path(key).name == key, "invalid checkpoint key")
        receipt = checked("evidence/" + key)
        require(sha(receipt) == stamp, "measurement receipt drift")
        rec = read(receipt)
        row = next((r for r in [rec["base"], *rec["rows"]] if r["id"] == winner), None)
        if row:
            break
    require(row is not None, "winner is absent from the archived trials")
    symbol = row["symbol"]
    require(re.fullmatch(r"[\w.-]+", symbol) and symbol not in (".", ".."), "invalid symbol")
    require(any(x["winner"] == winner and x["symbol"] == symbol and x.get("eligible", True)
                for x in summary["kernels"]), "unconfirmed design")
    co = checked(f"evidence/{symbol}/{winner}.co")
    src = checked(f"evidence/{symbol}/{winner}.s")
    require(sha(co) == row["plain_sha256"] and
            sha(src) == row["source_sha256"] == sha(checked("recommended.s")), "winner drift")
    dest.mkdir()
    shutil.copyfile(co, dest / "kernel.co")
    shutil.copyfile(src, dest / "kernel.s")
    meta = measure_core.build(dest.parent, src.read_text(), winner, row["m"], row["n"],
                              row["kernel"], verified_build=dest)
    for key in ("plain_sha256", "clock_sha256", "same_core_bytes"):
        require(meta[key] == row[key], f"timed binary or window drift: {key}")
    return row


def check_inputs(rows):
    require(len(rows) == 2 and all(rows[0][k] == rows[1][k]
            for k in ("m", "n", "k", "clock", "waves", "rotation")),
            "incompatible work, frequency, waves or input rotation")


def collect(args):
    out = args.out.resolve()
    require(not out.exists(), "use a new external evidence directory")
    require(current() is None, "AUTO diagnostics require an unlocked device")
    batches = [p.resolve() for p in args.batches]
    require(all(p.name.isdecimal() for p in batches) and batches[0].parent == batches[1].parent,
            "provide two numbered batches in the same archive")
    require(not any(out.is_relative_to(p) for p in batches), "cannot modify a frozen batch")
    require(args.device >= 0 and args.blocks > 0 and not args.blocks % 2 and args.reps > 0,
            "use a valid device, positive even block count and positive repeats")
    require(re.fullmatch(r"[a-f0-9]{4}:[a-f0-9]{2}:[a-f0-9]{2}\.[0-7]", args.pci),
            "invalid PCI address")
    os.environ["GPU_PCI"] = args.pci
    print("AUTO 未锁频，批前等待 5 ms。自动调频可能改变候选排序。", flush=True)
    out.mkdir(parents=True)
    rows = [verified_row(batch, out / f"arm{i}") for i, batch in enumerate(batches)]
    check_inputs(rows)
    seeds = [args.seed + i for i in range(2)]
    host = Path(measure_core.__file__).with_suffix(".cpp")
    subprocess.run([measure_core.ROCM / "bin/hipcc", "-O3", "--offload-arch=gfx1100",
                    host, "-o", out / "clock"], check=True)
    save(out / "rows.json", rows)
    save(out / "context.json", dict(
        batches=[p.name for p in batches], arms=ARMS, panels=2, blocks=args.blocks,
        reps=args.reps, seeds=seeds, rows=rows, device=args.device, pci=args.pci,
        protocols=CADENCE, order=["short"], host_sha256=sha(out / "clock"),
        manifests=[sha(p / "audit/manifest.json") for p in batches],
    ))
    for i, seed in enumerate(seeds):
        folder = out / f"short-{i}"
        folder.mkdir()
        with ExitStack() as stack:
            clock = Clock(stack, out, args.device)
            require(clock.auto5, "expected AUTO device")
            samples = measure(clock, [rows[a] for a in ARMS], seed, args.reps, args.blocks,
                              folder, invalid_window=OversizedWindow)
        for arm in samples:
            for sample in arm:
                workpoint.verify_cadence(sample["point"], CADENCE["short"])
        save(folder / "samples.json", samples)
        print(folder, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batches", nargs=2, type=Path, help="two Online batch directories")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", type=int, required=True)
    parser.add_argument("--pci", type=str.lower, required=True)
    parser.add_argument("--blocks", type=int, default=32)
    parser.add_argument("--reps", type=int, default=7)
    parser.add_argument("--seed", type=int, default=500021103)
    args = parser.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collect(args)


if __name__ == "__main__":
    main()
