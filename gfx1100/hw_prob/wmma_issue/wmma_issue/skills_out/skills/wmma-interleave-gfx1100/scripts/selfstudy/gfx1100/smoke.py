"""Independent arithmetic check: one WMMA, all matrix elements one, D = 16.

python3 -m selfstudy.gfx1100.smoke [--dry]
The expected result is computed from the matrix definition, not another GPU kernel.
"""
import argparse
import json
import os
import struct
from . import catalog, capture, hazard, kernel, paths


def build(w):
    k = kernel.Kernel('smoke_' + w)
    k.prologue()
    value = 0x3f803f80 if 'bf16' in w else 0x3c003c00
    if 'iu8' in w:
        value = 0x01010101
    if 'iu4' in w:
        value = 0x11111111
    for r in range(8, 40):
        k.emit(f'v_mov_b32 v{r}, 0x{value:x}', role='pro')
    k.emit(catalog.wmma_text(w, 64), role='item', cls=w)
    k.emit('s_waitcnt_depctr depctr_va_vdst(0)', role='epi')
    k.epilogue()
    return k


def run(dry=False):
    out = {}
    for w in catalog.names('wmma'):
        k = build(w)
        if dry:
            capture.assemble(k, os.path.join(paths.WORK, 'smoke'))
            continue
        data = hazard.run(k)
        got = list(struct.unpack_from('<32I', data))
        expected = 16 if 'i32' in w else 0x4c00 if w.startswith('wmma_f16_') else 0x4180 if w.startswith('wmma_bf16_') else 0x41800000
        ok = all(x == expected for x in got)
        out[w] = {'ok': ok, 'expected': expected, 'lane_results': got}
        print(w, 'OK' if ok else 'FAIL', flush=True)
    if not dry:
        # A validation report, not one of the append-only raw measurement files.
        with open(os.path.join(paths.RESULTS, 'smoke.json'), 'w') as f:
            json.dump(out, f, indent=1)
        if not out or not all(x['ok'] for x in out.values()):
            raise SystemExit('WMMA arithmetic smoke check failed')
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--dry', action='store_true')
    run(ap.parse_args().dry)
