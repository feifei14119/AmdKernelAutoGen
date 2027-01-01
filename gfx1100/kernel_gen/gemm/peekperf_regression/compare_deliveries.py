"""Independent, read-only comparison of the same GEMM candidate across two deliveries."""

import argparse
from copy import copy
from pathlib import Path
from time import time_ns

from workflow import clean
from peekperf_regression import deliver
from asm_opt.core import guard, new, read, require, save, sha
from asm_opt.frontend import parse
from asm_opt.harness import build
from asm_opt_plugin.baseline import Baseline
from asm_opt_plugin.evaluator import Evaluator, build_host
from asm_opt_plugin.mapping import Mapping
from workflow.handoff import dependencies


def rebuild(folder, base, dest):
    receipt = deliver.verify(folder.absolute())
    symbol = base.cand["symbol"]
    row = next((v for v in read(folder / "summary.json")["rows"] if v["symbol"] == symbol), None)
    require(row is not None and row["problem"] == base.cand["problem"], "different GEMM problem")
    require(
        Path(row["source"]).parts == ("kernels", base.cand["kernel_symbol"] + ".s"),
        "unexpected kernel path",
    )
    source = folder / row["source"]
    text = source.read_text()
    binary = build(dest, text, source.stem, list(range(len(parse(text).code))))
    require(binary["co"] == row["co_sha256"], "published CO not reproduced")
    return dict(
        plan=receipt["plan_sha256"],
        level=row["level"],
        co=binary["co"],
        source=binary["source"],
        model_us=row["model_us"],
        metadata=binary["metadata"],
    )


def compare(plan, key, old, newer, output, gpu):
    base = Baseline(plan, key)
    a = rebuild(old, base, output / "original")
    b = rebuild(newer, base, output / "revised")
    require(
        a["plan"] == sha(plan) and a["metadata"] == b["metadata"], "different baseline or resources"
    )
    cfg = read(clean.ROOT / "S5_isaOpt/config/default.json")
    report = dict(symbol=key, original=a, revised=b, problem=base.cand["problem"], gpu=gpu)
    save(output / "settings.json", report)
    if not gpu:
        return
    mapping = Mapping(parse(base.source.read_text()), base)
    mapping.base = copy(base)
    mapping.base.co = output / "original/kernel.co"
    mapping.base.gap = base.gap | dict(code_object_sha256=a["co"])
    ev = Evaluator(mapping, build_host(output), output)
    co = output / "revised/kernel.co"
    report["verification"] = ev.verify(co)
    for j, name in enumerate(("aa", "confirm", "series", "replicate")):
        report[name] = ev.pairs(
            mapping.base.co if name == "aa" else co,
            cfg["policy"],
            cfg["repeats"],
            cfg["seed"] + 1000 + j,
            name == "series",
        )
        for row in report[name]["rows"]:
            print(name, row["problem"]["k"], row["verdict"], row["ratio"], row["interval"])
    save(output / "comparison.json", report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("symbol")
    cli.add_argument("original", type=Path)
    cli.add_argument("revised", type=Path)
    cli.add_argument("--gpu", action="store_true")
    args = cli.parse_args()
    with (
        clean.locked(),
        guard([*dependencies(args.plan, [args.symbol]), args.original, args.revised]),
    ):
        out = new(clean.ROOT / "S5_isaOpt/runs" / ("paired-" + str(time_ns())))
        print(out, flush=True)
        compare(args.plan, args.symbol, args.original, args.revised, out, args.gpu)
