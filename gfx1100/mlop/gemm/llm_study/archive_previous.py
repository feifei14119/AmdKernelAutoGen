"""Rebuild archived winners solely as post-search rematch controls. No GPU."""
import argparse
import csv
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm_study import serial, table
from llm_study.serial import check, data, digest


def rows(path):
    with path.open() as stream:
        records = list(csv.DictReader(stream))
    by_id = {r["problem_id"]: r for r in records}
    check(len(by_id) == len(records), f"duplicate IDs in {path}")
    return by_id


def evidence(key, problem, entry, audit):
    folder = table.result_dir(key)
    panel_file = max(folder.glob("panel-*.json"))
    check(table.evidence_path(panel_file) == audit["evidence"], "stale audit")
    phase = panel_file.name.removeprefix("panel-")
    panel = data(panel_file)
    design = data(folder / ("serial-design-" + phase))
    search = data(folder / ("serial-search-" + phase))
    winner = search["winner"]
    name = winner["winner"]
    co = winner["co_sha256"]
    symbol = winner["kernel"]
    asm = folder / entry["assembly"]
    spec = serial.workload(problem)
    ld = [spec[x] for x in ("lda", "ldb", "ldc")]
    check(winner["problem"] == dict(spec, ld=ld) and winner["output"] == spec["output"],
          "incompatible archived workload")
    check(entry["assembly"] == symbol + ".s" and asm.parent == folder
          and symbol.endswith("__b128_guard_v1") and winner["sched_mode"] == 0,
          "unsafe symbol or scheduling mode")
    check(entry["winner"] == audit["winner"] == name
          and entry["co_sha256"] == audit["co_sha256"] == co
          and design["source_commit"] == audit["source_commit"], "archive identity mismatch")
    candidate, = (c for c in design["manifest"]["candidates"] if c["name"] == name)
    check(candidate["co_sha256"] == candidate["flat"]["co_sha256"] == co
          and digest(asm) == candidate["flat"]["sha256"], "archived assembly mismatch")
    table.validate(problem, panel)
    for stage, label, rounds in ((search["screen"], name, 8),
                                 (search["confirm"], name, 24), (panel, "ours", 24)):
        receipt = stage["candidates"][label]
        check(stage["verified"] is True and stage["rounds"] == rounds
              and stage["mnk"] == [spec[x] for x in "mnk"] and stage["ld"] == ld
              and all(stage[x] == spec[x] for x in ("layout", "dtype", "output"))
              and stage["arms"][label]["checked"] == 2*spec["m"]*spec["n"]
              and receipt["sha256"] == co and receipt["abi"] == "b128_guard_v1"
              and receipt["symbol"] == symbol
              and all(receipt[x] == winner[x] == int(audit[x]) for x in ("grid", "threads")),
              f"incompatible archived receipt for {key}/{label}")
    return asm, winner


def rebuild(asm, winner, dest, tools):
    dest.mkdir()
    obj = dest / "archive.o"
    co = dest / "recommended.co"
    subprocess.run([tools/"clang", "-target", "amdgcn-amd-amdhsa", "-mcpu=gfx1100",
                    "-c", asm, "-o", obj], check=True)
    subprocess.run([tools/"ld.lld", "-shared", obj, "-o", co], check=True)
    actual = digest(co)
    check(actual == winner["co_sha256"], f"CO mismatch in {dest}: {actual}")
    # Only a verified CO gets a rematch-compatible record. Preserve the original fields.
    serial.store(dest/"summary.json", winner)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--problem", help="default: all registered problems")
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    tools = Path(os.environ.get("ROCM_PATH", "/opt/rocm")) / "llvm/bin"
    problems = table.inventory()
    index = rows(table.ROOT.parent / "kernels.csv")
    audit = rows(table.ROOT / "final-audit.csv")
    check(problems.keys() == index.keys() == audit.keys(), "archive coverage mismatch")
    dest = args.out.resolve()
    check(dest.is_relative_to(Path("/tmp")) and not dest.is_relative_to(table.ROOT.parents[2]),
          "choose a new /tmp directory outside gfx1100")
    dest.mkdir()
    for key in ([args.problem] if args.problem else problems):
        asm, winner = evidence(key, problems[key], index[key], audit[key])
        rebuild(asm, winner, dest/key, tools)
        print(key, winner["co_sha256"], flush=True)


if __name__ == "__main__":
    main()
