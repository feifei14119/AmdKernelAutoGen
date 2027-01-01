"""Pair decoded ATT windows with shader-clock differences in the same dispatch."""
import argparse
import fcntl
import json
import os
import subprocess
from pathlib import Path
from statistics import median

from .att_raw import audit, mapped
from .common import CORE, require, sha
from .streams import probe

DRAIN = "s_waitcnt_depctr depctr_va_vdst(0)"
OP = "v_wmma_f32_16x16x16_f16"
COUNTS = (8, 32, 64)
REPS = 5


def cases(holdout=False):
    for mode in (0, 2):
        for chains in (1, 4):
            if holdout:
                for delay in (2,7,13,17,21,23,25,27,29,31,33,34,35,37,41,49,55):
                    yield mode, chains, delay, 11
                continue
            for fence in (False, True):
                for n in COUNTS:
                    yield mode, chains, fence, n


def body(chains, fence, n):
    for i in range(n):
        a = 24 + 8 * (i % chains)
        acc = f"v[{a}:{a+7}]"
        yield f"{OP} {acc}, v[8:15], v[16:23], {acc}"
        if type(fence) is int:
            yield from ["s_nop 0"] * fence
        elif fence:
            yield DRAIN
    if type(fence) is int or not fence:
        yield DRAIN


def windows(holdout=False):
    for j, (mode, chains, fence, n) in enumerate(cases(holdout)):
        program = list(body(chains, fence, n))
        yield 3*j, mode, program, False
        yield 3*j+1, mode, program, True
    index = 3*len(list(cases(holdout)))
    for mode in (0, 2):
        for delay in (0, 16, 32, 48, 64):
            for before in (False, True):
                gap = ["s_nop 0"] * delay
                packet = [next(body(1, False, 1))]
                packet += gap + [DRAIN] if before else [DRAIN] + gap
                yield index, mode, packet * 8, False
                index += 1


def generate(holdout=False, panel=None):
    # Restore normal mode before returning control to compiler-generated code.
    size = len(list(cases(holdout)))*3+20 if panel is None else len(panel)
    lines = [f"constexpr int waves=4, cases={size};",
             'extern "C" __global__ void issue_trace(unsigned* ticks) {',
             "unsigned a,b,c;"]
    last = 56 if panel is None else 64
    regs = ", ".join(f'"v{i}"' for i in range(8, last))
    for j, mode, program, split in (windows(holdout) if panel is None else panel):
        ops = [DRAIN, f"s_setreg_imm32_b32 hwreg(26,0,2), {mode}", "s_nop 3"]
        ops.extend(f"v_mov_b32 v{i}, 0" for i in range(8, last))
        code = ops + [DRAIN, "s_barrier", "s_getreg_b32 %0, hwreg(29,0,20)", *program[:(-1 if split else None)]]
        if split:
            code.append("s_getreg_b32 %2, hwreg(29,0,20)")
            code.append(DRAIN)
        code.extend([ "s_getreg_b32 %1, hwreg(29,0,20)",
                     "s_setreg_imm32_b32 hwreg(26,0,2), 0", "s_nop 3"])
        lines.extend(["#pragma unroll 1", f"for(int r=0;r<{REPS};++r) {{", "asm volatile("])
        lines.extend(f'"{op}\\n"' for op in code)
        outputs = '"=&s"(a),"=&s"(b)' + (',"=&s"(c)' if split else '')
        lines.extend([f': {outputs} :: "memory", {regs});', 'if(threadIdx.x%32==0) {'])
        for offset, diff in ([(0,"c-a"),(1,"b-c")] if split else [(0,"b-a")]):
            lines.append(f"ticks[{j+offset}*192+blockIdx.x*4+threadIdx.x/32]=({diff})&0xfffff;")
        lines.append("}}")
    return "\n".join(lines + ["}"])


def capture(root, holdout=False, panel=None):
    root.mkdir()
    (root / "bursts.inc").write_text(generate(holdout, panel))
    subprocess.run([CORE / "bin/hipcc", "-O2", "--offload-arch=gfx1100", "-I", root,
                    probe.HERE / "bench.hip", "-o", root / "bench"], check=True)
    probe.capture(root, root / "bench", 0)


def decode(path, holdout=False):
    gaps = audit(path)["gaps"]
    data = json.loads(path.read_text())
    wave = data["wave"]
    require(data["num_insts"] == data["num_stitched"] == len(wave["instructions"]),
            "incomplete wave")
    code = json.loads((path.parent / "code.json").read_text())["code"]
    rows = [(code[i][0], t + stall, stall, duration - stall)
            for t, _, stall, duration, i in wave["instructions"]]
    markers = [i for i, r in enumerate(rows) if "HW_REG_SHADER_CYCLES" in r[0]]
    cursor = 0
    result = {}
    for j, mode, program, split in windows(holdout):
        cursor += (2 + int(split)) * REPS
        a, b = markers[cursor-2-int(split)], markers[cursor-1]
        group = rows[a+1:b]
        require([r[0] for r in group if "HW_REG_SHADER_CYCLES" not in r[0]] == program,
                f"unexpected instructions at {j}")
        setting = next(r[0] for r in reversed(rows[:a]) if r[0].startswith("s_setreg"))
        require(setting == f"s_setreg_imm32_b32 hwreg(26, 0, 2), {mode}", "wrong mode")
        result[j] = dict(estimate=mapped(rows[b][1], gaps)-mapped(rows[a][1], gaps),
                         span=rows[b][1]-rows[a][1],
                         estimated_wait=sum(mapped(t,gaps)-mapped(t-stall,gaps)
                                            for op,t,stall,_ in group if op == DRAIN),
                         net=sum(r[3] for r in group if r[0].startswith(OP)),
                         stall=sum(r[2] for r in group if r[0] == DRAIN))
    require(cursor == len(markers), "marker count")
    return result


def analyze(root, holdout=False):
    require((root / "bursts.inc").read_text() == generate(holdout), "source mismatch")
    paths = sorted((root / "trace").rglob("se*_wv*.json"))
    require(len(paths) == 6 and {p.name.split("_")[0] for p in paths} ==
            {f"se{i}" for i in range(6)}, "need six shader engines")
    traces = [decode(path, holdout) for path in paths]
    ticks = [list(map(int, row.split())) for row in (root / "ticks").read_text().splitlines()]
    require(len(ticks) == 3*len(list(cases(holdout)))+20 and
            all(len(row) == 192 and min(row) > 0 for row in ticks), "invalid clocks")
    clocks = list(map(median, ticks))

    def att(i):
        return {k: median(t[i][k] for t in traces) for k in ("span", "net", "stall")}

    measurements = []
    for j, (mode, chains, fence, n) in enumerate(cases(holdout)):
        i = 3*j
        measurements.append(dict(mode=mode, chains=chains, fence_each=False if holdout else fence,
                                 nops_per_instruction=fence if holdout else 0, count=n,
                                 estimated_sclk=[t[i]["estimate"] for t in traces],
                                 sclk=clocks[i], split_sclk=clocks[i+1:i+3], att_ticks=att(i)))
    delays = []
    i = 3*len(measurements)
    for mode in (0, 2):
        for delay in (0, 16, 32, 48, 64):
            delays.append(dict(mode=mode, nops=delay, after_sclk=clocks[i],
                               before_sclk=clocks[i+1], hidden_per_packet_sclk=(clocks[i]-clocks[i+1])/8,
                               estimated_before_wait_per_packet=median(
                                   t[i+1]["estimated_wait"]/8 for t in traces),
                               after_att=att(i), before_att=att(i+1)))
            i += 2
    # End-point slopes describe the entire train including its synchronization.
    # Hold out the intermediate count to check linearity, never infer per-cycle busy.
    slopes = []
    for start in range(0, 0 if holdout else len(measurements), 3):
        a, mid, b = measurements[start:start+3]
        slope = (b["sclk"] - a["sclk"]) / (b["count"] - a["count"])
        prediction = a["sclk"] + slope * (mid["count"] - a["count"])
        slopes.append(dict(mode=a["mode"], chains=a["chains"], fence_each=a["fence_each"],
                           sclk_per_packet=slope, residual_sclk=mid["sclk"]-prediction))
    return dict(schema="att-windows/1", slopes=slopes, scope="diagnostic only, 192 wave vs 6 ATT medians",
                binary=sha(root / "bench"), measurements=measurements, delays=delays)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--gpu", action="store_true")
    mode.add_argument("--replay", action="store_true")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--holdout", action="store_true")
    args = p.parse_args()
    root = args.out.resolve()
    if args.gpu:
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            capture(root, args.holdout)
    print(json.dumps(analyze(root, args.holdout), indent=2))
