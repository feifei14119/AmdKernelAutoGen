"""Observe VA threshold release times in a drained wave32 WMMA train."""
import argparse
import fcntl
import json
import os
from pathlib import Path
from statistics import median

from . import att_windows as w
from .att_raw import audit, mapped
from .common import require


PATTERNS = ((89,)*7, (0, 5, 60, 2, 37, 7, 13), (45, 55, 0, 0, 0, 4, 0))


def specs(check=False):
    for mode in (0, 2):
        for chains in (1, 4):
            for b in range(4):
                for c in ((2,) if check else range(4)):
                    for gap in (PATTERNS if check else (0, 39)):
                        for stepped in (False, True):
                            yield mode, chains, b, c, gap, stepped


def panel(check=False):
    for j, (mode, chains, b, c, gap, stepped) in enumerate(specs(check)):
        ops = []
        for i in range(8):
            a = 28 + c + 8*(i%chains)
            acc = f"v[{a}:{a+7}]"
            # Keep all eight B registers disjoint from accumulators.
            ops.append(f"{w.OP} {acc}, v[8:15], v[{16+b}:{23+b}], {acc}")
            if i < 7:
                ops.extend(["s_nop 0"]*(gap[i] if check else gap))
        for threshold in range(7 if stepped else 0, -1, -1):
            ops.append(f"s_waitcnt_depctr depctr_va_vdst({threshold})")
        yield j, mode, ops, False


def decode(path, check=False):
    gaps = audit(path)["gaps"]
    data = json.loads(path.read_text())["wave"]["instructions"]
    code = json.loads((path.parent/"code.json").read_text())["code"]
    rows = [(code[i][0], mapped(t+s,gaps)) for t, _, s, _, i in data]
    markers = [i for i,(op,_) in enumerate(rows) if "HW_REG_SHADER_CYCLES" in op]
    require(len(markers) == 2*w.REPS*len(list(specs(check))), "marker count")
    for j, mode, ops, _ in panel(check):
        k = 2*w.REPS*(j+1)
        a,b = markers[k-2:k]
        group = rows[a+1:b]
        require([op for op,_ in group] == ops, f"ISA mismatch {j}")
        setting = next(op for op,_ in reversed(rows[:a]) if op.startswith("s_setreg"))
        require(setting == f"s_setreg_imm32_b32 hwreg(26, 0, 2), {mode}", "wrong mode")
        zero = group[0][1]
        yield dict(span=rows[b][1]-rows[a][1],
                   issue=[t-zero for op,t in group if op.startswith(w.OP)],
                   release=[t-zero for op,t in group if op.startswith("s_waitcnt_depctr")])


def analyze(root, check=False):
    require((root/"bursts.inc").read_text() == w.generate(panel=list(panel(check))), "source mismatch")
    clocks = [list(map(int,line.split())) for line in (root/"ticks").read_text().splitlines()]
    require(len(clocks) == len(list(specs(check))) and
            all(len(t)==192 and min(t)>0 for t in clocks), "incomplete clocks")
    paths = sorted((root/"trace").rglob("se*_wv*.json"))
    require(len(paths)==6 and {p.name.split("_")[0] for p in paths} ==
            {f"se{i}" for i in range(6)}, "missing shader engine")
    traces = [list(decode(path, check)) for path in paths]
    records = []
    for j, (mode, chains, b, c, gap, stepped) in enumerate(specs(check)):
        if not stepped:
            continue
        samples = [wave[j] for wave in traces]
        records.append(dict(mode=mode, chains=chains, b=b, c=c, gap=gap,
                            control_sclk=median(clocks[j-1]), stepped_sclk=median(clocks[j]),
                            control_span=[wave[j-1]["span"] for wave in traces], samples=samples))
    return records


def calibrate(rows):
    table = {}
    for r in rows:
        if r["gap"] != 0:
            continue
        require(r["control_sclk"] == r["stepped_sclk"], "drain perturbation")
        release = r["samples"][0]["release"]
        stride = release[1]-release[0]
        require(all(s["release"] == [release[0]+i*stride for i in range(8)]
                    and s["span"] == r["stepped_sclk"] for s in r["samples"]), "unstable threshold")
        table[(r["mode"],r["chains"],r["b"],r["c"])] = (release[0], stride)
    return table


def validate(rows, table):
    errors = []
    for r in rows:
        latency, stride = table[(r["mode"],r["chains"],r["b"],r["c"])]
        for sample in r["samples"]:
            start = -stride
            for issue in sample["issue"]:
                start = max(issue, start+stride)
            errors.append(start+latency-sample["release"][-1])
    return dict(windows=len(errors), exact=errors.count(0), worst=max(map(abs,errors)))


def profile(grid, check):
    """Export the burst measurements only after independent mixed-interval checks."""
    from .common import sha
    rows = analyze(grid)
    table = calibrate(rows)
    independent = analyze(check, True)
    tests = validate(independent, table)
    require(tests["worst"] == 0, "release prediction mismatch")
    for r in rows + independent:
        require(r["control_sclk"] == r["stepped_sclk"] and
                all(t == r["control_sclk"] for t in r["control_span"]) and
                all(x["span"] == r["stepped_sclk"] for x in r["samples"]), "clock mismatch")
    return dict(schema="gfx11-queue/1", scope="diagnostic only", arch="gfx1100",
                isa=w.OP, waves=4, groups=1, validation=tests,
                captures=[dict(binary=sha(root/"bench"), ticks=sha(root/"ticks"),
                               raw=[sha(p) for p in sorted(root.rglob("*.att"))])
                          for root in (grid, check)],
                grid=[dict(mode=m, chains=k, b=b, c=c, first=f, stride=s)
                      for (m,k,b,c),(f,s) in table.items()])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--grid", type=Path, help="Validate mixed intervals against an existing grid")
    parser.add_argument("--profile", action="store_true", help="export checked timing profile")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--gpu", action="store_true")
    action.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    check = args.grid is not None
    if args.gpu:
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock","a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            w.capture(args.out.resolve(), panel=list(panel(check)))
    if args.profile:
        require(check, "--profile requires --grid")
        print(json.dumps(profile(args.grid,args.out), indent=2))
        raise SystemExit
    rows = analyze(args.out, check)
    table = calibrate(analyze(args.grid) if check else rows)
    print(json.dumps(dict(rows=rows, validation=validate(rows, table)), indent=2))
