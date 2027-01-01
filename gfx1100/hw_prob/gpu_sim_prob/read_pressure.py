"""gfx1100 independent DS/VM load trains and single-load completion windows."""
import argparse
import fcntl
import json
import os
from pathlib import Path
from statistics import median
import subprocess

from .common import CORE, require, sha
from .streams import probe
from .att_raw import audit, mapped

REPS = 5
HOST = Path(__file__).with_suffix(".hip")


def cases():
    for width in (4, 8, 12, 16):
        for stride in (0, 4, 8, 16, 32, 64, 128):
            if stride and stride < width:
                continue
            yield "ds", width, stride, 1
            yield "ds", width, stride, min(63, 224 // (width // 4))
    for width in (4, 8, 16):
        for pattern in ("repeat", "rotate", "scatter"):
            yield pattern, width, 1024 if pattern == "scatter" else width, min(63, 224 // (width // 4))


def prefixes():
    for kind, width, stride, limit in cases():
        if limit == 1 or kind == "rotate" or (kind == "ds" and stride not in (16 if width==12 else width, 128)):
            continue
        for n in (*range(1,49),limit):
            yield kind,width,stride,n


def generate(waves, mode, prefix=False):
    panel = list(prefixes() if prefix else cases())
    lines = [f"constexpr int waves={waves}, cases={len(panel)}, reps={REPS};",
             'extern "C" __global__ __launch_bounds__(128) void issue_trace(unsigned* ticks, const unsigned char* input) {',
             'unsigned a,b, lane=threadIdx.x%32, wave=threadIdx.x/32;',
             'extern __shared__ unsigned lds[];',
             'for(unsigned i=threadIdx.x;i<16384;i+=blockDim.x) lds[i]=i;',
             '__syncthreads();']
    clobber = ','.join(f'"v{i}"' for i in range(8, 240))
    for k, (kind, width, stride, count) in enumerate(panel):
        ds = kind == "ds"
        # Twenty 128 KiB pages per TG in each dispatch. Separate pages by width and repeat.
        base = ((4, 8, 16).index(width) + 1) * REPS if kind == "rotate" else 0
        lines += ['#pragma unroll 1', 'for(int r=0;r<reps;++r){',
                  f'unsigned addr=wave*{8192 if ds else 32768}+lane*{stride};',
                  'asm volatile(']
        ops = ['s_waitcnt 0', 's_waitcnt_vscnt null, 0', 's_waitcnt_depctr depctr_va_vdst(0)',
               f's_setreg_imm32_b32 hwreg(26,0,2), {mode}', 's_nop 3']
        if not ds:
            ops += ['v_mov_b32 v8, %2'] + [f'v_add_nc_u32 v{i}, 4096, v{i-1}' for i in range(9,16)]
            ops += ['s_waitcnt_depctr depctr_va_vdst(0)']
        ops += ['s_barrier', 's_getreg_b32 %0, hwreg(29,0,20)']
        for j in range(count):
            lo = 16 + j*(width//4)
            dest = f'v{lo}' if width == 4 else f'v[{lo}:{lo+width//4-1}]'
            off = j*width if kind == "scatter" else j*32*width
            if ds:
                ops.append(f'ds_load_b{width*8} {dest}, %2 offset:{j*64}')
            else:
                ops.append(f'global_load_b{width*8} {dest}, v{8+off//4096}, %3 offset:{off%4096}')
        drain = 's_waitcnt lgkmcnt(0)' if ds else 's_waitcnt vmcnt(0)'
        clock = 's_getreg_b32 %1, hwreg(29,0,20)'
        ops += [clock, drain] if prefix else [drain, clock]
        ops += ['s_setreg_imm32_b32 hwreg(26,0,2), 0', 's_nop 3']
        lines.extend(f'"{op}\\n"' for op in ops)
        page = f'({base}+r)' if kind == 'rotate' else '0'
        lines += [f': "=&s"(a),"=&s"(b): "v"(addr),"s"(input+(blockIdx.x*20+{page})*131072): "memory",{clobber});',
                  f'if(!lane) ticks[{k}*48*waves+blockIdx.x*waves+wave]=(b-a)&0xfffff;', '}']
    return '\n'.join(lines + ['}'])


def capture(root, waves, mode, prefix=False):
    root.mkdir()
    (root/'bursts.inc').write_text(generate(waves, mode, prefix))
    subprocess.run([CORE/'bin/hipcc', '-O2', '-Werror=inline-asm', '--offload-arch=gfx1100', '-I', root,
                    HOST, '-o', root/'bench'], check=True)
    (root/'config.json').write_text(json.dumps(dict(waves=waves, mode=mode, prefix=prefix, binary=sha(root/'bench'))))
    subprocess.run([root/'bench', root/'plain'], check=True)
    if not prefix:
        probe.capture(root, root/'bench', 0, target_cu=int(waves == 4))


def decode(path, mode):
    gaps = audit(path)["gaps"]
    code = json.loads((path.parent/"code.json").read_text())["code"]
    rows = [(code[i][0], mapped(t+s, gaps), mapped(t, gaps))
            for t, _, s, _, i in json.loads(path.read_text())["wave"]["instructions"]]
    markers = [i for i, r in enumerate(rows) if "HW_REG_SHADER_CYCLES" in r[0]]
    require(len(markers) == 2*REPS*len(list(cases())), "bad marker count")
    for k, (kind, width, stride, count) in enumerate(cases()):
        samples = []
        for rep in range(1, REPS):
            pos = 2*(k*REPS + rep)
            a,b = markers[pos:pos+2]
            setting = next(op for op,_,_ in rows[a-1::-1] if op.startswith('s_setreg'))
            require(setting == f"s_setreg_imm32_b32 hwreg(26, 0, 2), {mode}", "mode")
            op = ("ds" if kind == "ds" else "global") + f"_load_b{width*8}"
            train = rows[a+1:b-1]
            wait, release, attempt = rows[b-1]
            require(len(train)==count and all(r[0].split()[0]==op for r in train)
                    and wait == ("s_waitcnt lgkmcnt(0)" if kind=="ds" else "s_waitcnt vmcnt(0)"),
                    f"unexpected sequence {k}: {train[0]}, {wait}")
            issue = [t for _,t,_ in train]
            samples.append(dict(gaps=[y-x for x,y in zip(issue,issue[1:])],
                                span=rows[b][1]-rows[a][1], completion=release-issue[0],
                                wait=release-attempt))
        yield samples


def summarize(samples):
    gaps = [median(col) for col in zip(*(r["gaps"] for r in samples), strict=True)]
    return dict(gaps=gaps, first_break=next((j for j,g in enumerate(gaps,1) if g>1),None),
                first_over_four=next((j for j,g in enumerate(gaps,1) if g>4),None),
                **{key:median(r[key] for r in samples) for key in ("completion","wait","span")})


def analyze(root):
    cfg = json.loads((root/'config.json').read_text())
    waves, mode = cfg["waves"], cfg["mode"]
    require(sha(root/'bench') == cfg['binary'] and
            (root/'bursts.inc').read_text() == generate(waves,mode,cfg.get("prefix",False)), "binary or panel mismatch")
    if cfg.get("prefix"):
        data = [list(map(int,l.split())) for l in (root/"plain").read_text().splitlines()]
        require(all(len(row)==waves*48 and min(row)>0 for row in data),"bad prefix clocks")
        return dict(**cfg, records=[dict(kind=k,bits=8*w,stride=s,count=n,plain=median(row))
                       for (k,w,s,n),row in zip(prefixes(),data,strict=True)])
    paths = sorted(root.glob("trace/ui*/se*_wv*.json"))
    require(len(paths)==6 and {p.name.split('_')[0] for p in paths} ==
            {f"se{x}" for x in range(6)}, "missing SE")
    clocks = {}
    for key in ("ticks","plain"):
        data = [list(map(int,l.split())) for l in (root/key).read_text().splitlines()]
        require(len(data)==len(list(cases())) and all(len(r)==48*waves and min(r)>0 for r in data),
                "invalid hardware counters")
        clocks[key] = list(map(median,data))
    records = []
    for k,(spec,*groups) in enumerate(zip(cases(),*(decode(p,mode) for p in paths),strict=True)):
        kind,width,stride,count = spec
        stats = summarize([s for group in groups for s in group])
        records.append(dict(kind=kind, bits=8*width, stride=stride, count=count,
                            **stats, **{key:col[k] for key,col in clocks.items()}))
    return dict(**cfg, records=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--gpu",action="store_true")
    action.add_argument("--replay",action="store_true")
    parser.add_argument("--prefix",action="store_true")
    parser.add_argument("--waves",type=int,choices=(1,4),default=4)
    parser.add_argument("--mode",type=int,choices=(0,2),default=2)
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    if args.gpu:
        with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock","a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            capture(root,args.waves,args.mode,args.prefix)
    print(json.dumps(analyze(root),indent=2))
