"""Regenerate one variant or compare the first batch with/without the queue model."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT)]
from asm_opt.core import canonical, digest, new, read, require, save, sha
from asm_opt.frontend import parse
from asm_opt.micro.portfolio import select
from asm_opt.reorder import edit

from S5_isaOpt.audit import audit


def ablation(pool, r, cfg):
    measured = {t["id"]: t["ratio"] for t in r["trials"] if "ratio" in t}

    def pick(items):
        choices = select(items, {}, cfg["batches"][0], cfg, 0)
        return {
            v["id"]: dict(family=v["family"], screen_ratio=measured.get(v["id"])) for v in choices
        }

    model = pick(pool)
    rules = pick([v | dict(score=0, projection={}) for v in pool])
    if r["trials"]:
        require(list(model) == [t["id"] for t in r["trials"] if t["round"] == 0], "selection drift")
    return dict(
        symbol=r["symbol"],
        overlap=len(model.keys() & rules.keys()),
        configured=model,
        rules=rules,
        unknown_rules=sum(v["screen_ratio"] is None for v in rules.values()),
    )


def replay(root, job, r, variant, out):
    folder = root / r["symbol"]
    v = next(
        (
            v
            for f in [folder / "archive.json", *sorted(folder.glob("refine_*.json"))]
            for v in read(f)["legal"]
            if v["id"] == variant
        ),
        None,
    )
    require(v is not None, "variant not present in audited archive")
    row = read(folder / "manifest.json")["parent"]
    p = parse((Path(job["kernels"]) / row["source"]).read_text())
    order, fixes = edit(len(p.code), v["actions"], "L2", [])
    source = p.render(order, fixes)
    require(digest(source.encode()) == v["source_sha256"], "source mismatch")
    for path in [root, Path(job["kernels"]), *map(Path, job["inputs"]), ROOT / "S5_isaOpt/selected"]:
        require(not out.resolve().is_relative_to(path), "protected output")
    dest = new(out)
    (dest / "kernel.s").write_text(source)
    save(
        dest / "replay.json",
        dict(
            symbol=row["symbol"],
            evidence_sha256=sha(root / "evidence.json"),
            parent=row["source_sha256"],
            variant=v,
        ),
    )
    return dest / "kernel.s"


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("run", type=Path)
    a.add_argument("--variant", nargs=2, metavar=("SYMBOL", "ID"))
    a.add_argument("--out", type=Path)
    args = a.parse_args()
    root = args.run.resolve()
    job = read(root / "run.json")
    require(
        bool(args.variant) == bool(args.out), "specify both --variant and --out for a single replay"
    )
    results = audit(root)
    if args.variant:
        sym, variant = args.variant
        require(sym in job["queue"], "unknown symbol")
        print(replay(root, job, results[job["queue"].index(sym)], variant, args.out))
    else:
        for row in results:
            pool = read(root / row["symbol"] / "archive.json")["legal"]
            print(canonical(ablation(pool, row, job["config"])))
