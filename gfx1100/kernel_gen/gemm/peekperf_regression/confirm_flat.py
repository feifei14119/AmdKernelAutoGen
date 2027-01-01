"""Independent K sweep for a frozen delivery, never updates selection."""

import argparse
import fcntl
import os
from pathlib import Path
from random import Random
from statistics import median
if __package__:
    from .flat_audit import call, read, save, require, sha, new, M, N, build_host
else:
    from flat_audit import call, read, save, require, sha, new, M, N, build_host


def confirm(root, delivery, ks=(1152, 1920, 2688)):
    panelset = read(root / "freeze.json")
    require(sha(root / "freeze.json") == delivery["frozen"], "different cohort")
    work = new(root / "confirmation")
    host = build_host(work)
    rng = Random(99113)
    for choice in delivery["panels"]:
        if not choice["selected"]:
            continue
        panel = next(p for p in panelset["panels"] if p["symbol"] == choice["symbol"])
        row = panel["rows"][choice["selected"]]
        require(row["source"] == choice["selected_hash"], "different kernel")
        verified = call(host, root, panel, row, "verify", ks, "0")
        require(
            all(
                x["verification"]["passed"] and x["verification"]["mode"] == "full"
                for x in verified[1:]
            ),
            "verify",
        )
        passes = []
        for i in range(10):
            order = rng.sample(ks, len(ks))
            info, *batches = call(
                host, root, panel, row, "pairs", order, "01101001" if i % 2 else "10010110"
            )
            samples = dict(zip(order, batches))
            times = [[median(x[j] for x in samples[k]) for k in ks] for j in (0, 1)]
            slope = [(t[-1] - t[0]) / (ks[-1] - ks[0]) for t in times]
            require(min(slope) > 0, "bad slope")
            passes.append(
                dict(
                    order=order,
                    samples=samples,
                    ratio=slope[1] / slope[0],
                    tflops=[2 * M * N / v / 1e6 for v in slope],
                    segments=[
                        (times[1][j + 1] - times[1][j]) / (times[0][j + 1] - times[0][j])
                        for j in range(2)
                    ],
                )
            )
        result = dict(
            verified=verified,
            ks=ks,
            passes=passes,
            ratio=median(x["ratio"] for x in passes),
            tflops=[median(x["tflops"][j] for x in passes) for j in (0, 1)],
        )
        print(choice["symbol"], result["ratio"], result["tflops"], [x["ratio"] for x in passes])
        save(work / (choice["symbol"] + ".json"), result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("delivery", type=Path)
    p.add_argument("--gpu", action="store_true", required=True)
    a = p.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        confirm(a.root.resolve(), read(a.delivery))
