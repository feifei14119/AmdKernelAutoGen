"""Read-only V1 decoder A/B for the gfx1100 att_windows single-wave-per-SE fixture."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
LIB = 'librocprof-trace-decoder.so'
U64 = ct.c_uint64
Ptr = ct.c_void_p


class PC(ct.Structure):
    _fields_ = [('address', U64), ('id', U64)]


class Inst(ct.Structure):
    _fields_ = [('packed', ct.c_uint32), ('duration', ct.c_int32),
                ('time', ct.c_int64), ('pc', PC)]


class Wave(ct.Structure):
    # Common V1 prefix. Only read single-record callbacks.
    _fields_ = [('header', U64*2), ('begin', U64), ('end', U64),
                ('timeline_size', U64), ('n', U64), ('timeline', Ptr),
                ('inst', ct.POINTER(Inst))]


Feed = ct.CFUNCTYPE(U64, ct.POINTER(Ptr), ct.POINTER(U64), Ptr)
Record = ct.CFUNCTYPE(ct.c_int, ct.c_int, Ptr, U64, Ptr)
Isa = ct.CFUNCTYPE(ct.c_int, Ptr, ct.POINTER(U64), ct.POINTER(U64), PC, Ptr)


def decode(lib, path):
    data = path.read_bytes()
    if len(data)<32 or int.from_bytes(data[:2], 'little') & 8191 != 401:
        raise ValueError('expected gfx11 SQTT')
    buffer = ct.create_string_buffer(data)
    pending = True
    waves = []

    @Feed
    def feed(ptr, size, _):
        nonlocal pending
        if not pending:
            return 0
        pending = False
        ptr[0], size[0] = ct.addressof(buffer), len(data)
        return len(data)

    @Record
    def record(kind, ptr, count, _):
        if kind == 3:
            if count != 1:
                return 1
            wave = ct.cast(ptr, ct.POINTER(Wave))[0]
            waves.append([i.time + (i.packed >> 8) for i in wave.inst[:wave.n]])
        return 0

    @Isa
    def isa(*args):
        return 3  # No address translation. Use the validated original JSON for indices.

    parse = lib.rocprof_trace_decoder_parse_data
    parse.argtypes = (Feed, Record, Isa, Ptr)
    parse.restype = ct.c_int
    status = parse(feed, record, isa, None)
    if status or len(waves) != 1:
        raise ValueError(f"decoder status {status}, {len(waves)} waves")
    return waves[0]


def compare(folder, libraries):
    ui, = folder.glob('ui_output_agent_*_dispatch_*')
    agent, dispatch = ui.name.split('agent_')[1].split('_dispatch_')
    code = json.loads((ui/'code.json').read_text())['code']
    reports = []
    for path in sorted(ui.glob('se*_wv*.json')):
        se = path.name.split('_')[0][2:]
        raw, = folder.glob(f'*/*_{agent}_shader_engine_{se}_{dispatch}.att')
        data = json.loads(path.read_text())
        rows = data['wave']['instructions']
        if len(rows) != data['num_stitched'] or len(rows) != data['num_insts']:
            raise ValueError(f'incomplete wave {path}')
        original = [t+s for t,_,s,_,_ in rows]
        times = {name:decode(lib,raw) for name,lib in libraries.items()}
        matches = [name for name,v in times.items() if v == original]
        if not matches or any(len(v)!=len(rows) for v in times.values()):
            raise ValueError(f'cannot verify original event indices for {path}')
        markers = [j for j,(*_,i) in enumerate(rows)
                   if 'HW_REG_SHADER_CYCLES' in code[i][0]]
        reports.append(dict(wave=path.stem, matched=matches, events=len(rows),
                            clocks={k:[v[j] for j in markers] for k,v in times.items()}))
    if not reports:
        raise ValueError('no wave records')
    return reports


def verify(folder, reports):
    # att_windows writes the final repetition for each case. Every pair
    # (plain, instrumented) has (2+3) clock reads repeated five times.
    ticks = [list(map(int,line.split())) for line in (folder.parent/'ticks').read_text().splitlines()]
    if len(ticks) not in (92,224) or len(reports)!=6 or any(len(row)!=192 for row in ticks):
        raise ValueError('expected att_windows control or holdout capture')
    n = (len(ticks)-20)//3
    windows = [(25*i+8,median(ticks[3*i])) for i in range(n)]
    windows += [(25*n+10*i+8,median(ticks[3*n+i])) for i in range(20)]
    summary = {}
    for name in reports[0]['clocks']:
        errors = []
        for row in reports:
            m = row['clocks'][name]
            if len(m) != 25*n+200:
                raise ValueError('unexpected clock markers')
            errors.extend(m[i+1]-m[i]-ref for i,ref in windows)
        summary[name] = dict(windows=len(errors), exact=errors.count(0), max_abs=max(map(abs,errors)))
    return summary


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('trace', type=Path, help='rocprofv3 directory containing raw ATT and ui_output')
    cli.add_argument("--require-patched", action="store_true", help="require patched JSON event times")
    cli.add_argument('--verify-windows', action='store_true', help='check att_windows hardware clocks')
    cli.add_argument('--baseline', type=Path, default=Path(os.getenv('ROCM_PATH','/opt/rocm'))/'lib'/LIB)
    args = cli.parse_args()
    libs = dict(original=ct.CDLL(str(args.baseline.resolve())),
                patched=ct.CDLL(str(HERE/'build/lib'/LIB)))
    reports = compare(args.trace, libs)
    if args.require_patched and any("patched" not in r["matched"] for r in reports):
        raise SystemExit("rocprofv3 did not export the patched event times")
    if args.verify_windows:
        result = verify(args.trace,reports)
        print(json.dumps(result,indent=2))
        if result['patched']['max_abs']:
            raise SystemExit(1)
    else:
        print(json.dumps(reports,indent=2))
