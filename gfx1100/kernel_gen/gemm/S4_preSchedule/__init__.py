"""Flat ASM -> proof-checked periodic ASM, before feedback search."""
import argparse
from pathlib import Path

from asm_opt.core import read, require, sha
from asm_opt.preschedule.warm_start import prepare


def main(argv):
    from gpu_sim.profile import load
    from asm_opt_plugin.online_space import Space
    from S5_isaOpt.online import configuration

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("flat", type=Path, help="verified Flat ASM with matching semantic and structured siblings")
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="new output .s file")
    args = parser.parse_args(argv)
    flat, plan = args.flat.resolve(), args.plan.resolve()
    data = read(plan)
    matches = [c for c in data["candidates"] if c["kernel_symbol"] + ".flat.s" == flat.name]
    require(len(matches) == 1, "provide one matching Flat ASM from the plan")
    cfg = configuration(Path(__file__).resolve().parents[1] / "S5_isaOpt/config/online_joint.json",
                        len(data["validation_order"]))
    sp = Space(plan, data, flat.parents[2], matches[0]["symbol"], load(), cfg)
    require(flat == (flat.parents[2] / "asm/kernels" / flat.name).resolve()
            and sha(flat) == source_hash(sp.program.source), "Flat ASM mismatch")
    rows, _ = prepare(sp, cfg["periodic_seeds"], cfg["first_round_fast"] or cfg["max_fast"])
    require(rows, "no distinct legal periodic schedule")
    child, _ = sp.prove(rows[0])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(child.source)
    print("Preschedule · CPU proposal", args.out)
    return 0


def source_hash(source):
    from hashlib import sha256
    return sha256(source.encode()).hexdigest()
