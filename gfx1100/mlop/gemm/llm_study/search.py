"""Measure fixed S3 manifests and confirm the best assembly schedules."""
import argparse
import fcntl
import json
import os
import math
import re
from statistics import median
import shutil
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "kernel_gen/gemm"
FINALIST_LIMIT = 4


def inspect(directory):
    data = json.loads((directory / "candidates.json").read_text())
    p = data["plans"][0]["problem"]
    if any(plan["problem"] != p for plan in data["plans"]):
        raise ValueError("mixed problem")
    for c in data["candidates"]:
        base = directory / c["directory"]
        if Path(c["candidate"][1]).resolve() != (base / c["co"]).resolve():
            raise ValueError("candidate path")
        for record in [c] if c["kind"] == "hip" else [c, c["flat"]]:
            if record.get("sched_mode") != ("compiler" if c["kind"]=="hip" else 0):
                raise ValueError("fixed-study scheduling mode mismatch")
            for key, digest in (("source", "sha256"), ("co", "co_sha256")):
                if sha256((base / record[key]).read_bytes()).hexdigest() != record[digest]:
                    raise ValueError("changed artifact")
            if record["co_sha256"] != c["co_sha256"]:
                raise ValueError("flat mismatch")
        if c["kind"] != "hip":
            for op in c["isa"]:
                if op.startswith(("ds_permute", "ds_bpermute")) or (
                    op.startswith(("global_load", "global_store", "buffer_load", "buffer_store",
                                   "ds_load", "ds_store", "ds_read", "ds_write"))
                    and not op.endswith("_b128")
                ):
                    raise ValueError(op)
    return p, data["candidates"]


GUARD = "b128_guard_v1"
ERROR = re.compile(
    r"b128_guard_v1 rejected address failed \(6\) fixed\.cpp:\d+ "
    r"stage=(direct|verify_graph|warmup|timed) arm=(\d+) round=(-?\d+) "
    r"slot=(\d+) warm_graph=(-?\d+) ring=(\d+)"
)


def _read(path):
    return json.loads(path.read_text())


def _identities(p, choices, receipt):
    names = [c["name"] for c in choices]
    if (len(set(names)) != len(names) or receipt["index"] != names
            or set(receipt["candidates"]) != set(names)
            or receipt["mnk"] != [p[x] for x in "mnk"]
            or receipt["ld"] != [p[x] for x in ("lda","ldb","ldc")]
            or any(receipt[x] != p[x] for x in ("dtype","layout","output"))):
        raise ValueError("panel problem or arm order mismatch")
    for c in choices:
        name, co, symbol, grid, threads = c["candidate"]
        expected = dict(co=str(Path(co).resolve()), symbol=symbol, grid=int(grid),
                        threads=int(threads), sha256=c["co_sha256"],
                        abi=GUARD if symbol.endswith("__"+GUARD) else "gemm9")
        if c["name"] != name or receipt["candidates"][name] != expected:
            raise ValueError("changed panel arm")


def _rank(p, choices, directory, rounds):
    if (directory / "failure.json").exists():
        raise ValueError("failed panel cannot rank")
    panel = _read(directory / "summary.json")
    _identities(p, choices, panel)
    if (panel["verified"] is not True or panel["rounds"] != rounds
            or set(panel["arms"]) != set(panel["index"])):
        raise ValueError("unverified panel")
    for arm in panel["arms"].values():
        times = arm["samples_us"]
        if (arm["checked"] != 2*p["m"]*p["n"] or len(times) != rounds
                or any(not math.isfinite(v) or v<=0 for v in times)
                or any(not math.isfinite(arm[k]) or arm[k]<0 for k in ("max_abs","max_scaled"))
                or arm["median_us"] != median(times)):
            raise ValueError("invalid panel evidence")
    return sorted((c for c in choices if c["kind"] != "hip"),
                  key=lambda c: panel["arms"][c["name"]]["median_us"])


def rejection(p, entries, directory):
    """Reconstruct one failed attempt. An ambiguous diagnostic is fatal."""
    if any((directory / name).exists() for name in ("summary.json","recommended.co","recommended.s")):
        raise ValueError("cannot resume a completed search")
    label = "confirm" if (directory/"confirm").exists() else "screen"
    target = directory/label
    if {x.name for x in target.iterdir()} != {"failure.json"}:
        raise ValueError("expected one failed panel without timing output")
    choices = entries
    if label=="confirm":
        choices = _rank(p, entries, directory/"screen", 8)[:FINALIST_LIMIT][::-1]
    f = _read(target/"failure.json")
    _identities(p, choices, f)
    lines = f["stderr"].splitlines()
    match = ERROR.fullmatch(lines[0]) if len(lines)==4 else None
    if (not match or f["verified"] is not False or f["returncode"] != 1
            or not re.fullmatch("[a-f0-9]{64}", f["executable"])):
        raise ValueError("only explicit address-guard failures are recoverable")
    stage = match[1]
    idx, r, slot, warm, ring = map(int, match.groups()[1:])
    if (idx>=len(choices) or ring!=f["ring"] or not 0<=slot<ring or ring<2
            or f["warm"]<128 or f["warm"]%ring or
            (not 0<=r<(24 if label=="confirm" else 8) if stage in ("timed","warmup") else r!=-1)
            or (not 0<=warm<f["warm"]//ring if stage=="warmup" else warm!=-1)
            or (stage=="direct" and slot!=0)):
        raise ValueError("invalid address-guard context")
    sizes = (p["m"]*p["lda"]*(4 if p["dtype"]=="fp32" else 2),
             (p["n"] if p["layout"]=="rcr" else p["k"])*p["ldb"]*(4 if p["dtype"]=="fp32" else 2),
             p["m"]*p["ldc"]*(4 if p["output"]=="fp32" else 2))
    for name,n,line in zip("ABC",sizes,lines[1:]):
        if not re.fullmatch(rf"{name} base=0x[0-9a-fA-F]+ slot_bytes={n} total_bytes={n*ring}",line):
            raise ValueError("unrecognised failure diagnostics")
    bad = choices[idx]
    if (bad["kind"]=="hip" or bad["abi"][-1]!=GUARD or "flat" not in bad
            or bad["candidate"][2]!=bad["directory"]+"__"+GUARD
            or f["candidates"][bad["name"]]["abi"]!=GUARD):
        raise ValueError("not a guarded assembly arm")
    geometry = bad["directory"]
    removed = [c["name"] for c in entries if c["directory"]==geometry]
    return dict(panel=label, arm=bad["name"], geometry=geometry, removed=removed, failure=f)


def history(p, entries, out):
    """Replay every rejection from original evidence, including its panel order."""
    rejected = []
    for i,d in enumerate(sorted(out.glob("rejected-*")),1):
        record = rejection(p,entries,d)
        if d.name!=f"rejected-{i:03d}" or _read(d/"rejection.json")!=record:
            raise ValueError("rejection history mismatch")
        rejected.append(record)
        entries = [c for c in entries if c["directory"]!=record["geometry"]]
    return entries, rejected


def search(directory, out, resume_guard=False):
    p, original = inspect(directory)
    out.mkdir(parents=True, exist_ok=resume_guard)
    entries, rejected = history(p,original,out)
    ld = [p[x] for x in ("lda", "ldb", "ldc")]

    def panel(label, choices, rounds):
        dest = out / label
        cmd = [sys.executable, "-B", "-m", "S6_bench.external.fixed", "--ours-only",
               "--mnk", *(str(p[x]) for x in "mnk"), "--ld", *map(str, ld),
               "--layout", p["layout"], "--dtype", p["dtype"], "--output", p["output"],
               "--rounds", str(rounds), "--out", str(dest)]
        for c in choices:
            cmd.extend(["--candidate", *map(str, c["candidate"])])
        subprocess.run(cmd, cwd=ROOT, check=True)
        return _rank(p,choices,dest,rounds)

    while any(c["kind"]!="hip" for c in entries):
        if not resume_guard:
            try:
                ranked = panel("screen", entries, 8)
                best = panel("confirm", ranked[:FINALIST_LIMIT][::-1], 24)[0]
                break
            except subprocess.CalledProcessError as e:
                if e.returncode!=1:
                    raise
        resume_guard = False
        if inspect(directory)!=(p,original):
            raise ValueError("changed search inputs")
        record = rejection(p,entries,out)
        archive = out/f"rejected-{len(rejected)+1:03d}"
        archive.mkdir()
        for label in ("screen","confirm"):
            if (out/label).exists():
                (out/label).rename(archive/label)
        (archive/"rejection.json").write_text(json.dumps(record,indent=2)+"\n")
        rejected.append(record)
        print(f"Guard rejected {record['arm']}, dropping {record['geometry']} and restarting",flush=True)
        entries = [c for c in entries if c["directory"]!=record["geometry"]]
    else:
        raise ValueError("no surviving assembly geometry")
    if inspect(directory)!=(p,original) or history(p,original,out)!=(entries,rejected):
        raise ValueError("changed search evidence")
    _, co, kernel, grid, threads = best["candidate"]
    shutil.copyfile(co, out / "recommended.co")
    shutil.copyfile(directory / best["directory"] / best["flat"]["source"], out / "recommended.s")
    summary = dict(problem=dict(p, ld=ld), output=p["output"], kernel=kernel,
                   grid=int(grid), threads=int(threads), co_sha256=best["co_sha256"],
                   winner=best["name"], sched_mode=best["sched_mode"], isa=best["isa"], trials=len(ranked),
                   rejected=rejected)
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--resume-guard",action="store_true",
                        help="validate and archive a prior guard-only failure before fresh screening")
    args = parser.parse_args()
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        search(args.directory.resolve(), args.out.resolve(), args.resume_guard)
