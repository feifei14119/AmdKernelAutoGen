"""Replay emitted pair-dependent LDS and C addressing for every wave and lane."""

import pytest

from S3_asm.annotations import emitted, event_bindings
from S3_asm.lower import emit
from S3_asm.product import Product, admit, render
from S3_asm.test.test_products import baseline
from asm_opt.lds_address import access_spec, invariant_addresses
from asm_opt.semantic import cyclic_region
from gemm_memory import pack_row
from hardware import PROFILE_PATH, load_profile
from scheduler.search import pair_lds


@pytest.mark.parametrize("axis,grid,repeats", [("A", (1, 4), (4, 1)), ("B", (4, 1), (1, 4))])
def test_odd_waves_exchange_adjacent_fragments(axis, grid, repeats, tmp_path):
    b = baseline(axis, grid, repeats)
    assert pair_lds(b.pipe, load_profile(PROFILE_PATH)) == axis
    p, flat = emit(admit(b), tmp_path)
    r = Product(b)
    hip = render(b, "hip")
    assert "(wave_id & 1u)" in hip
    assert ("(i ^" if axis == "A" else "(j ^") in hip
    events, _, _, acc = emitted(b, p)
    lo, hi = cyclic_region(p, lambda x: x.kind == "wmma")
    values, _ = invariant_addresses(flat, r.name, lo, hi, r.threads, r.lds)
    bindings = event_bindings(p, events)
    fragments = set()
    for x in p.code:
        if x.memory != "ds:R":
            continue
        op = events[bindings[x.id]]
        frag, q, sub = op["fragment"], op["tile"], op["event"][2]
        fragments.add(frag)
        half = (int(x.writes[0][1:]) - r.slot(axis, frag, q, sub)) // 4
        assert half in (0, 1)
        k = 2 * sub + half
        _, _, reg, offset = access_spec(x)
        for tid, base in enumerate(values[reg]):
            wave = tid // 32
            row = (frag ^ (wave % 2)) * 16 + tid % 16
            slot = r.lds_slot(axis, q)
            pack = k * r.rows[axis] + pack_row(row, k, r.rows[axis], r.chunks)
            assert base + offset == 16 * (slot + pack)
    assert fragments == set(range(4))

    # Replay the generated writeback on a nonzero TG with a padded ldc.
    # v6 starts as the ordinary unpermuted byte address.
    stores = p.code[p.labels[".Lconsume"] :]
    start = next(i for i, x in enumerate(stores) if x.op == "s_and_b32")
    ldc = 775
    outputs = set()
    for tid in range(r.threads):
        wave, lane = divmod(tid, 32)
        m = r.bm + (wave // r.wn) * r.m * 16 + lane // 16
        n = r.bn + (wave % r.wn) * r.n * 16 + lane % 16
        reg = dict(s3=wave * 32, s15=ldc, s31=8 * ldc, v6=4 * (m * ldc + n))
        for x in stores[start:]:
            if x.op.startswith("s_wait") or x.op == "s_endpgm":
                continue
            _, dst, src, arg, *rest = x.text.replace(",", "").split()
            if x.op == "global_store_b32":
                address = reg[dst] + int(rest[0].split(":")[1])
                cell, e = divmod(int(src[1:]) - acc, 8)
                i, j = divmod(cell, r.n)
                if axis == "A":
                    i ^= wave % 2
                else:
                    j ^= wave % 2
                assert address == 4 * ((m + i * 16 + 2 * e) * ldc + n + j * 16)
                outputs.add(address)
            else:
                a, bval = (int(k) if k.isdigit() else reg[k] for k in (src, arg))
                reg[dst] = {
                    "s_and_b32": lambda: a & bval,
                    "s_lshl_b32": lambda: a << bval,
                    "s_sub_u32": lambda: a - bval,
                    "s_mul_i32": lambda: a * bval,
                    "v_add_nc_u32": lambda: a + bval,
                }[x.op]()
    assert len(outputs) == r.bm * r.bn
