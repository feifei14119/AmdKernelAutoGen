"""CPU-only causal WAR counterexamples and linked-ISA checks."""

import struct

import pytest

from . import witness as w


def test_factorial():
    cases = list(w.panel())
    assert len(cases) == len(set(cases)) == 64
    assert sum(map(w.eligible, cases)) == 48
    for row in cases:
        a, b = w.body(row, 0), w.body(row, 1)
        assert [(x, y) for x, y in zip(a, b, strict=True) if x != y] == [
            (w.DRAIN, "s_waitcnt_depctr depctr_va_vdst(1)")
        ]
        i = next(i for i, x in enumerate(a) if "s14, hwreg" in x)
        assert [x.split()[0] for x in a[i + 1 : i + 3]] == [
            w.KINDS["matrix"] if row[0] == "matrix" else "v_add_nc_u32"
        ] * 2
        with pytest.raises(ValueError):
            w.body(row, 2)


def test_no_masked_arithmetic():
    for row in w.panel():
        a, b, x, c = w.operands(row[0])
        assert len(set(a + b + x + c)) == len(a + b + x + c)
        u, v = w.result(row[0])
        assert len(set(u + v)) == len(u + v)
        if row[0] == "vector":
            assert (u, v) == ([0x817F6E5D], [0xB6D6E808])
        else:

            def halves(values):
                return struct.unpack("<16e", struct.pack("<8I", *values))

            dot1 = sum(a * b for a, b in zip(halves(a), halves(b)))
            dot2 = sum(x * b for x, b in zip(halves(x), halves(b)))
            assert u == [w.bits(k + dot1) for k in range(49, 57)]
            assert v == [w.bits(k + dot1 + dot2) for k in range(49, 57)]
            for r in range(4):
                for words in w.inputs(1, r):
                    assert all(y > z > 0 for y, z in zip(halves(words), halves(a)))
    assert w.inputs(1, 0)[:16] == w.inputs(1, 0)[16:]


def test_mutated_readbacks(tmp_path):
    path = tmp_path / "raw"
    rows = [("matrix", "ds", 0, 0, 0), ("vector", "global", 1, 1, 4)]
    order = [1, 0, 2, 3]
    raw = bytearray()
    for i in order:
        for words in w.inputs(2, 0):
            values = w.output(rows[i // 2], words)
            values[28:30] = [0xFFFF0, 16]
            raw.extend(struct.pack("<32I", *values))
    path.write_bytes(raw)
    assert w.inspect_file(path, rows, 2, [order])[0]["cycles"] == [32, 32]
    for j in range(32):
        damaged = bytearray(raw)
        damaged[(63 * 32 + j) * 4] ^= 1
        path.write_bytes(damaged)
        with pytest.raises(ValueError):
            w.inspect_file(path, rows, 2, [order])


@pytest.mark.skipif(not (w.LLVM / "clang").exists(), reason="ROCm LLVM unavailable")
def test_metadata_and_machine_words(tmp_path):
    rows = [("matrix", "ds", 1, 1, 0), ("vector", "global", 1, 0, 1)]
    p = tmp_path / "compiled"
    w.compile_panel(p, rows, 2)
    isa, notes, syms, kd = [
        (p / name).read_text() for name in ("isa", "notes", "symbols", "rodata")
    ]
    for bad in (
        isa.replace("BF881F9F", "BF880F9F", 1),
        isa.replace("exec_lo", "vcc_lo", 1),
        isa.replace("s_nop 3", "s_nop 1", 1),
        isa.replace("v[8:15]", "v[41:48]", 1),
    ):
        with pytest.raises(ValueError):
            w.verify(rows, 2, bad, notes, syms, kd)
    with pytest.raises(ValueError):
        w.verify(rows, 4, isa, notes, syms, kd)
    with pytest.raises(ValueError):
        w.verify(rows, 2, isa, notes, syms, kd.replace("08040000", "08000000"))
    with pytest.raises(ValueError):
        w.audit_group(p, rows, 2, lambda *args: False)
    with pytest.raises(ValueError):
        w.audit_group(p, [("matrix", "ds", 1, 0, 0)], 2, lambda *args: True)


def test_fail_closed(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        w.run(tmp_path / "unsafe", gpu=True)
    monkeypatch.setattr(w, "LAYOUTS", [(16, 24, 32, 23, 48)])
    with pytest.raises(ValueError):
        w.body(("matrix", "ds", 0, 1, 0), 1)
