"""Export compact fixed-design and verification records without bundling binaries."""
import argparse
import hashlib
import json
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def receipt(root, verify=False):
    plan = root / "design/plan.json"
    data = json.loads(plan.read_text())
    by_id = {c["symbol"]: c for c in data["candidates"]}
    rows = []
    if data["constraints"]["mode"] != "fixed" or data["objective"] != "kernel":
        raise ValueError("Expected fixed kernel objective")
    digest = sha(plan)
    problem = data["problem"]
    for symbol in data["validation_order"]:
        c = by_id[symbol]
        ir = c["frozen_ir"]
        if c["problem"] != problem:
            raise ValueError("candidate problem mismatch")
        row = dict(symbol=symbol, grid=ir["grid"], threads=ir["waves_per_tg"] * data["wave_size"],
                   tile=ir["block_mnk"], wave_repeat=ir["wave_repeat_mn"],
                   staged=sorted(ir["rings"]), lds_bytes=ir["resources"]["lds_bytes"],
                   model_us=c["model"]["model_us"], ir_sha256=c["ir_sha256"])
        if verify:
            folder = root / "candidates" / symbol / "verification"
            checks = {}
            for variant in ("hip", "asm", "flat"):
                report = json.loads((folder / (variant + ".json")).read_text())
                check = report["verification"]
                co_hash = sha(folder / (variant + ".co"))
                if (report["plan_sha256"] != digest or report["symbol"] != symbol or
                        report["problem"] != problem or report["shape_overridden"] or
                        report["code_object_sha256"] != co_hash or not check["passed"] or
                        check["verified_outputs"] != problem["m"] * problem["n"]):
                    raise ValueError(f"failed verification for {symbol}/{variant}")
                checks[variant] = dict(sha256=co_hash, verification=check,
                                       compiled=report["compiled"])
            row = dict(symbol=symbol, checks=checks)
        rows.append(row)
    if not rows:
        raise ValueError("empty validation queue")
    return dict(plan_sha256=digest, problem=problem, output=data["output_type"],
                objective=data["objective"], candidates=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(json.dumps(receipt(args.baseline, args.verify), indent=2))
