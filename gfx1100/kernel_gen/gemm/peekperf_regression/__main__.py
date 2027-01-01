"""Compare an already published cold run. Never called by the production workflow."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT.parents[1]), str(ROOT / "S1_design")]
from asm_opt.core import read, require
from S5_isaOpt.diagnostics.online_report import verify
from .regression import describe, record
from .records import capture, comparable, snapshots


def main():
    home = ROOT / "S5_isaOpt/out"
    delivery = home / "hardware"
    verify(delivery)
    batch = read(delivery / "manifest.json")["batch"]
    require(batch.isdecimal(), "invalid batch")
    run = home / "online" / batch
    plan = run / "baseline/design/plan.json"
    row = describe(delivery, run, plan)
    pin = read(HERE / "pinned/reference.json")
    best = read(HERE / "pinned/best.json")
    out = HERE / "out"
    history = read(out / "records.json") if (out / "records.json").exists() else {}
    capture(HERE, delivery, run, plan, row, [pin, best, *history.values()])
    if sys.argv[1:] == ["--snapshot-only"]:
        return 0
    require(row["cold"] and comparable(row, row) and comparable(row, pin) and comparable(row, best),
            "not a comparable fresh Peek Perf delivery")
    peers = [x for x in [*history.values(), *(x for _, x in snapshots(HERE))]
             if x["batch"] != batch and comparable(row, x)]
    leader = max([best, *peers], key=lambda x: x["metric"]["rate"])
    record(delivery, run, plan, out)
    rate = row["metric"]["rate"]
    lines = ["## 固定参考与最高成绩", ""]
    for name, ref in (("固定参考", pin), ("最高成绩", leader)):
        metric = ref["metric"]
        lines.append(f"- {name} {ref['batch']} · {metric['rate']:.3f} TFLOPS · "
                     f"本次 {rate/metric['rate']-1:+.3%} · "
                     f"外窗 {metric['outer_ns']} → {row['metric']['outer_ns']} ns")
    text = "\n".join(lines) + "\n"
    with (out / "latest.md").open("a") as stream:
        stream.write("\n" + text)
    print(text)
    return int(rate < max(pin["metric"]["rate"], leader["metric"]["rate"]))


if __name__ == "__main__":
    raise SystemExit(main())
