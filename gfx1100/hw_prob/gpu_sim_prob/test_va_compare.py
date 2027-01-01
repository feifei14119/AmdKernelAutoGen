"""CPU-only linked audit and synthetic payload, no device or workload."""

import re
import struct

import pytest

from . import va_compare as p


def test_all_lengths_wait_fields_and_isolation():
    rows = p.panel(True)
    assert len(set(rows)) == len(rows) == 45
    assert p.ARMS == (*range(15), "none", "nop", "old")
    for kind, n in rows:
        ops = list(p.arithmetic(kind, n))
        assert len(ops) == n
        touched = set()
        for j, line in enumerate(ops):
            dst = line.split()[1].rstrip(",")
            lo = 40 + p.width(kind) * (n - j - 1)
            assert dst == p.reg(lo, p.width(kind))
            assert not touched.intersection(range(lo, lo + p.width(kind)))
            touched.update(range(lo, lo + p.width(kind)))
            assert not any(
                int(x) >= 40 for x in re.findall(r"\d+", line.split(", ", 1)[1])
            )
        assert max(touched) < 160
        taps = list(p.taps(kind, n))
        for line in taps:
            assert line.split()[1] == "v1,"
        if kind == "matrix":
            words = [int(i) for line in taps for i in re.findall(r", v(\d+)", line)]
            assert words == list(range(40, 40 + 8 * n, 8))
        else:
            assert sum(int(re.search(r"_b(\d+)", t)[1]) // 32 for t in taps) == n
        for arm in p.ARMS:
            seq = p.body((kind, n), arm)
            start = seq.index("s_barrier") + 1
            if arm == "old":
                assert seq[start : start + len(taps)] == taps
            else:
                control = (
                    []
                    if arm == "none"
                    else [
                        "s_nop 0"
                        if arm == "nop"
                        else f"s_waitcnt_depctr depctr_va_vdst({arm})"
                    ]
                )
                expected = ops + control + taps + [p.DRAIN]
                assert seq[start : start + len(expected)] == expected
    for row, arm in [
        (("matrix", 16), 1),
        (("trans", 0), 0),
        (("vector", 1), 15),
        (("vector", 2), True),
    ]:
        with pytest.raises(ValueError):
            p.body(row, arm)


def test_guardrails_and_balanced():
    rows = p.panel(True)
    orders = list(p.plan(rows, 6))
    assert len(orders) == 6
    for i in range(0, 6, 2):
        assert sorted(orders[i]) == list(range(810))
        assert orders[i] == orders[i + 1][::-1]
    for samples in (0, 1, 3, 20):
        with pytest.raises(ValueError):
            list(p.plan(rows, samples))
    with pytest.raises(ValueError):
        p.compile_panel(None, rows, 8)


def synth(path, rows, waves, fn):
    orders = list(p.plan(rows, 2))
    pcs = [0xFFFE0000 + 512 * k for k in range(len(orders[0]))]
    with path.open("wb") as stream:
        for rep, order in enumerate(orders):
            for k in order:
                j, i = divmod(k, len(p.ARMS))
                kind, n = rows[j]
                for lane, tag in enumerate(p.tags(waves, rep)):
                    mask = fn(p.ARMS[i], lane, n)
                    data = [p.SENTINEL] * p.WORDS
                    data[:n] = [
                        p.POISON if mask & (1 << b) else p.FRESH[kind] for b in range(n)
                    ]
                    size = n * p.width(kind)
                    data[16 : 16 + size] = [p.FRESH[kind]] * size
                    data[136:146] = tag[:4] + [
                        p.POISON,
                        p.POISON,
                        2,
                        2,
                        lane,
                        (pcs[k] + 0x20000) & 0xFFFFFFFF,
                    ]
                    stream.write(p.RECORD.pack(*data))
    return orders, pcs


def test_adjacent_and_sensitivity(tmp_path):
    rows = [("matrix", 15), ("trans", 2), ("vector", 1)]
    path = tmp_path / "raw"

    def exact(a, lane, n):
        return (1 << min(a if isinstance(a, int) else n, n)) - 1

    orders, pcs = synth(path, rows, 1, exact)
    data = p.inspect_file(path, rows, 1, orders, pcs)
    report = p.analyze(rows, orders, data)
    assert {x["relation"] for x in report} == {"below", "equal", "above"}
    summary = p.summarize(report)
    assert summary["adjacent_observed"] == list(range(1, 15))
    assert summary["omission_sensitive"] == list(range(15))
    assert summary["status"] == "no_counterexample_observed"
    with pytest.raises(ValueError):
        p.analyze(rows, orders, data[:-1])
    synth(path, rows, 1, lambda a, lane, n: (1 << n) - 1 if a == "old" else 0)
    data = p.inspect_file(path, rows, 1, orders, pcs)
    summary = p.summarize(p.analyze(rows, orders, data))
    assert summary["adjacent_unresolved"] == list(range(1, 15))
    assert summary["omission_unresolved"] == list(range(15))


def test_wave_local_bound(tmp_path):
    path = tmp_path / "raw"
    rows = [("vector", 3)]
    for same in (True, False):

        def respond(a, lane, n, same=same):
            if a == "old":
                return 7
            if a == 1:
                return 1 << (lane % 2 if same else (lane // 32) % 2)
            return 0

        orders, pcs = synth(path, rows, 4, respond)
        data = p.inspect_file(path, rows, 4, orders, pcs)
        report = p.analyze(rows, orders, data)
        assert report[1]["peak"] == (2 if same else 1)
        assert bool(p.summarize(report)["violations"]) == same


def test_corruption(tmp_path):
    path = tmp_path / "raw"
    rows = [("matrix", 2)]
    orders, pcs = synth(path, rows, 1, lambda a, lane, n: 3 if a == "old" else 0)
    raw = path.read_bytes()
    for k, index, value in [
        (0, 0, p.POISON),
        (17, 0, p.FRESH["matrix"]),
        (1, 0, 5),
        (1, 15, 1),
        (1, 24, 0),
        (2, 136, 0),
        (3, 142, 1),
        (4, 144, 7),
        (1, 145, 0),
    ]:
        altered = bytearray(raw)
        struct.pack_into(
            "<I", altered, orders[0].index(k) * p.RECORD.size * 32 + index * 4, value
        )
        path.write_bytes(altered)
        with pytest.raises(ValueError):
            p.inspect_file(path, rows, 1, orders, pcs)
    for broken in (raw[:-1], raw + b"x"):
        path.write_bytes(broken)
        with pytest.raises(ValueError):
            p.inspect_file(path, rows, 1, orders, pcs)


@pytest.mark.skipif(not (p.w.LLVM / "clang").exists(), reason="requires ROCm LLVM")
def test_linked_mutations(tmp_path):
    rows = [("matrix", 15), ("vector", 3), ("trans", 1)]
    folder = tmp_path / "linked"
    p.compile_panel(folder, rows, 4)
    isa, notes, symbols, rodata = [
        (folder / f).read_text() for f in ("isa", "notes", "symbols", "rodata")
    ]
    assert len(p.pc_table(isa, 54)) == 54
    for text, changed in [
        ("BF88EF9F", "BF88DF9F"),
        ("BF882F9F", "BF882F9E"),
        ("B980081A", "B980081B"),
        ("ds_store_2addr_b32 v1, v40, v48", "ds_store_2addr_b32 v2, v40, v48"),
    ]:
        assert text in isa
        with pytest.raises(ValueError):
            p.verify(rows, 4, isa.replace(text, changed, 1), notes, symbols, rodata)
