"""CPU controls for the independent-younger WAR experiment."""

import re
import struct

import pytest

from . import war_order as q


def regs(text):
    out = set()
    for a, b, c in re.findall(r"v(?:(\d+)|\[(\d+):(\d+)\])", text):
        if a:
            out.add(int(a))
        else:
            out.update(range(int(b), int(c) + 1))
    return out


def test_unrelated_issue_and_all_overwrite_positions():
    cases = list(q.panel((0, 1, 2, 4, 8))) + list(q.panel((1,), individual=True))
    assert len(cases) == len(set(cases))
    seen = set()
    for row in cases:
        code, partial, none = (q.body(row, m) for m in q.WAIT)
        i = code.index(f"s_getreg_b32 s14, {q.w.CLOCK}") + 1
        stop = i + 1 + row.k
        assert code[stop] == q.DRAIN
        assert code[:stop] + code[stop + 1 :] == none
        assert partial[stop] == f"s_waitcnt_depctr depctr_va_vdst({max(row.k, 1)})"
        assert partial[:stop] + partial[stop + 1 :] == none
        u = regs(code[i])
        other = set()
        for line in code[i + 1 : stop]:
            dst = regs(line.split(",")[0])
            assert not (u | other) & regs(line)
            assert len(dst) == q.width(row.younger)
            other.update(dst)
        loads = code[stop + 1 : code.index("s_waitcnt 0", stop + 1)]
        target = set().union(*(regs(line.split(",")[0]) for line in loads))
        source = regs(code[i].split(",")[1 + row.role])
        want = source if row.word == -1 else {sorted(source)[row.word]}
        assert target == want and not target & other
        seen.add((row.older, row.role, row.word))
    for pipe, n in q.ARITY.items():
        for role in range(n):
            assert (pipe, role, -1) in seen
            if pipe == "matrix":
                assert all((pipe, role, i) in seen for i in range(8))


def test_distinguishable_versions():
    for pipe in q.KINDS:
        values, u = q.arithmetic(pipe, 0)
        assert len({tuple(q.arithmetic(pipe, j)[1]) for j in range(9)}) == 9
        for rep in range(4):
            for data in q.w.inputs(1, rep):
                for role, old in enumerate(values):
                    assert all(a != b for a, b in zip(old, data))
                    row = q.Case(pipe, pipe, 8, role, "ds", 1)
                    r = q.output(row, data)
                    assert r[: len(old)] == data[: len(old)]
                    assert r[8 : 8 + len(u)] == u
                    if pipe == "matrix":
                        form = "<8f" if role == 2 else "<16e"

                        def decode(x, form=form):
                            return struct.unpack(form, struct.pack("<8I", *x))

                        assert all(a > b > 0 for a, b in zip(decode(data), decode(old)))
                        for i in range(8):
                            actual = q.output(row._replace(word=i), data)
                            assert actual[:8] == old[:i] + [data[i]] + old[i + 1 :]


def test_readback_distinguishes_controls(tmp_path):
    rows = [
        q.Case("matrix", pipe, k, 2, "ds", 1, 5)
        for pipe, k in [("matrix", 8), ("vector", 2), ("matrix", 0)]
    ]
    order = list(range(len(rows) * 3))
    assert [q.classify(rows, i) for i in order] == [
        "D0",
        "same",
        "omitted",
        "D0",
        "mixed",
        "omitted",
        "D0",
        "D1_without_W",
        "omitted",
    ]
    raw = bytearray()
    for i in order:
        for lane in q.w.inputs(1, 0):
            data = q.output(rows[i // 3], lane)
            data[84:86] = [0xFFFE0, 16]
            raw.extend(struct.pack("<128I", *data))
    path = tmp_path / "raw"

    def check(*positions):
        buf = bytearray(raw)
        for idx, word in positions:
            buf[4 * (idx * 32 * q.WORDS + word)] ^= 1
        path.write_bytes(buf)
        return q.inspect_file(path, rows, 1, [order])

    assert all(not item["bad_lanes"] and item["cycles"] == [48] for item in check())
    assert [r["bad_lanes"] for r in check((1, 15), (2, 8), (4, 9), (7, 10))] == [
        0,
        1,
        1,
        0,
        1,
        0,
        0,
        1,
        0,
    ]
    for pos in [(0, 8), (1, 5), (1, 16), (1, 79), (1, 81), (1, 82), (1, 85), (2, 127)]:
        with pytest.raises(ValueError):
            check(pos)


@pytest.mark.skipif(not (q.w.LLVM / "clang").exists(), reason="ROCm LLVM unavailable")
def test_linked_triples(tmp_path):
    rows = [
        q.Case("matrix", "matrix", 8, 2, "ds", 0),
        q.Case("trans", "vector", 2, 0, "global", 1),
    ]
    p = tmp_path / "obj"
    q.compile_panel(p, rows, 8)
    isa, notes, symbols, kd = [
        (p / k).read_text() for k in ("isa", "notes", "symbols", "rodata")
    ]
    for old, new in [
        ("BF888F9F", "BF887F9F"),
        ("v[120:127]", "v[119:126]"),
        ("s_nop 3", "s_nop 2"),
        ("v_rcp_f32", "v_exp_f32"),
    ]:
        assert old in isa
        with pytest.raises(ValueError):
            q.verify(rows, 8, isa.replace(old, new, 1), notes, symbols, kd)
    with pytest.raises(ValueError):
        q.verify(rows, 1, isa, notes, symbols, kd)


def test_fail_closed(tmp_path, monkeypatch):
    p = tmp_path / "unused"
    for axes in [
        {"waves": [3]},
        {"layouts": [1, 1]},
        {"ks": [9]},
        {"samples": 1},
        {"gpu": 1},
    ]:
        with pytest.raises(ValueError):
            q.run(p, **axes)
    assert not p.exists()
    monkeypatch.setattr(q, "LAYOUTS", [(8, 9, 24, 32, 40, 48)])
    with pytest.raises(ValueError):
        q.body(next(q.panel()), "partial")


def test_no_wait_sensitivity_is_matched_by_case():
    rows = [
        q.Case("matrix", pipe, k, 2, "ds", 1, 5)
        for pipe, k in [("matrix", 8), ("vector", 2), ("matrix", 0)]
    ]
    fields = q.sensitivity(
        rows, [{"id": i, "bad_lanes": int(i in (2, 4, 7))} for i in range(9)]
    )
    assert fields == {"matrix/ds/8": {"tested": 1, "partial_bad": 0, "omitted_bad": 1}}


@pytest.mark.parametrize("individual", [False, True])
def test_accumulate_readonly_aliases(individual):
    cases = list(q.panel((1, 2, 8), individual=individual, accumulate=True))
    assert len(cases) == (8 if individual else 1) * 24
    for r in cases:
        assert r.older == r.younger == "matrix" and r.role in (0, 1)
        private = q.body(r, "partial")
        shared = q.body(r._replace(share_readonly=True), "partial")
        i = private.index(f"s_getreg_b32 s14, {q.w.CLOCK}") + 1
        assert [
            j for j, (x, y) in enumerate(zip(private, shared, strict=True)) if x != y
        ] == list(range(i + 1, i + 1 + r.k))
        d, a, b, c = map(regs, shared[i].split(","))
        assert c == d
        target = (a, b)[r.role]
        other = (b, a)[r.role]
        for code, common in [(private, set()), (shared, other)]:
            written = d.copy()
            for op in code[i + 1 : i + 1 + r.k]:
                dst, x, y, acc = map(regs, op.split(","))
                assert dst == acc and not written & regs(op)
                assert (x | y) & (a | b) == common and not dst & (a | b)
                written |= dst
            loads = code[i + 2 + r.k : code.index("s_waitcnt 0", i)]
            assert set().union(*(regs(line.split(",")[0]) for line in loads)) == (
                target if r.word < 0 else {sorted(target)[r.word]}
            )
        for bad in (r._replace(role=2), r._replace(younger="vector"), r._replace(k=0)):
            with pytest.raises(ValueError):
                q.body(bad, "partial")
    with pytest.raises(ValueError):
        list(q.panel(share_readonly=True))
