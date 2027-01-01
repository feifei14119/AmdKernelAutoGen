"""Run the independent hardware falsification panel under the device lock."""

import argparse
import fcntl
import os
from pathlib import Path

from asm_opt.depctr import binary, war_proof
from asm_opt.frontend import parse


def audit(source, dump, name, note):
    proof = war_proof(parse(source))
    binary(dump, name, metadata=note)
    return bool(proof) == bool(int(name.removeprefix("probe")) % 2)


def main():
    from hw_prob.gpu_sim_prob import witness

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gpu", action="store_true", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=8)
    args = parser.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        report = witness.run(args.out, gpu=args.gpu, samples=args.samples, audit=audit)
    print(report["status"])


if __name__ == "__main__":
    main()
