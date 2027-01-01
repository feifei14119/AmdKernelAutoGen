"""Paired perturbations on an already verified 48 TG FP16 RCR kernel."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess

from .measure_core import ROCM, build, require, sha
from asm_opt_plugin.measure_core import clock_waves


def variants(source, line, delay):
    lines = source.splitlines(keepends=True)
    require(1 <= line <= len(lines) and 1 <= delay <= 64, "invalid site or delay")
    require(lines[line-1].strip().startswith(("s_waitcnt", "v_wmma_")), "unsupported site")
    for pos in (line - 1, line):
        yield "".join(lines[:pos] + ["    s_nop 0\n"] * delay + lines[pos:])


def measure(args):
    root = args.out.resolve()
    root.mkdir()
    source = args.source.read_text()
    waves = clock_waves(source)
    symbol = re.search(r"(?m)^\.globl (\w+)$", source)[1]
    subprocess.run([ROCM/"bin/hipcc", "-O3", "--offload-arch=gfx1100",
                    Path(__file__).resolve().parents[1]/"asm_opt_plugin/measure_core.cpp", "-o", root/"host"], check=True)
    rows = []
    for line in args.lines:
        for delay in args.delays:
            for side, text in zip(("before", "after"), variants(source, line, delay)):
                name = str(len(rows))
                identity = build(root, text, name, args.m, args.n, symbol)
                rows.append(dict(line=line, delay=delay, side=side, identity=identity, samples=[]))
    commands = []
    for rep in range(6):
        order = list(range(len(rows)))
        if rep % 2:
            order.reverse()
        for i in order:
            commands.append(f"{i} {symbol} {args.m} {args.n} {args.copies} {i}.co {i}.clock.co "
                            f"7 945885295 {rep*7} 1 {args.k} {waves}\n")
    with (root/"log").open("w") as log:
        result = subprocess.run(["./host", "0", "0", "0"], cwd=root, text=True,
                                input="".join(commands), stdout=subprocess.PIPE, stderr=log,
                                env=dict(os.environ, GEMM_AUTO_PCI=args.pci, HSA_USE_SVM="0"), check=True)
    (root/"samples").write_text(result.stdout)
    cycles = None
    for block in result.stdout.strip().splitlines():
        if block.startswith("DONE "):
            require(cycles is not None, "missing clock vector")
            rows[int(block.split()[1])]["samples"].append(cycles)
            cycles = None
        elif block.startswith("OVERSIZED"):
            raise ValueError("invalid timing")
        elif block[0].isdigit():
            values = list(map(int, block.split()))
            require(len(values) == 48*waves*7*2, "incomplete block")
            cycles = median(values[::2])
    pairs = []
    for a,b in zip(rows[::2], rows[1::2]):
        require(len(a["samples"]) == len(b["samples"]) == 6, "missing blocks")
        diff = [y-x for x,y in zip(a["samples"], b["samples"])]
        pairs.append(dict(line=a["line"], delay=a["delay"], delta_sclk=median(diff), paired=diff))
    summary = dict(source=sha(args.source), rows=rows, pairs=pairs, pci=args.pci,
                   shape=[args.m,args.n,args.k], copies=args.copies)
    (root/"sensitivity.json").write_text(json.dumps(summary, indent=2))
    if args.delivery:
        render(args.delivery, root, args.trace)


def render(delivery, root, trace=None):
    """Read the frozen export, never change its signed-off manifest or its files."""
    from .att_view import write, time_axes
    manifest = json.loads((delivery/"manifest.json").read_text())
    sensitivity = json.loads((root/"sensitivity.json").read_text())
    for name in ("ttrace.html", "ttrace.json", "recommended.s"):
        require(sha(delivery/name) == manifest["files"][name], "delivery hash mismatch")
    require(sha(delivery/"recommended.s") == sensitivity["source"], "different source")
    meta = json.loads((delivery/"ttrace.json").read_text())
    html = (delivery/"ttrace.html").read_text()
    (table, streams), _ = json.JSONDecoder().raw_decode(html.split("const [code,streams]=", 1)[1])
    sites = {table[i-1][0] for _, rows in streams for _, _, _, i in rows}
    require(all(row["line"] in sites for row in sensitivity["pairs"]), "site outside trace")
    axes = time_axes(sorted(trace.glob("ui_output*/se*_wv*.json")), streams, (delivery/"recommended.s").read_text()) if trace else None
    write(root, table, streams, meta["clock_reference"], meta["att_code_object_sha256"],
          sensitivity["pairs"], axes)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--gpu", required=True, action="store_true")
    p.add_argument("--pci", required=True)
    p.add_argument("--trace", type=Path)
    p.add_argument("--delivery", type=Path)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    for name in ("m", "n", "k", "copies"):
        p.add_argument("--"+name, type=int, required=True)
    p.add_argument("--lines", type=int, nargs="+", required=True)
    p.add_argument("--delays", type=int, nargs="+", default=[16])
    args = p.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        measure(args)
