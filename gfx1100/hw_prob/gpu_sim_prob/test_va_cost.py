"""CPU-only safety, linked code and synthetic timing controls."""

from itertools import pairwise, permutations

import pytest

from . import va_cost as v


def test_independent_fixed_work():
    for full, n in ((False, 16), (True, 120)):
        rows = v.panel(full)
        assert len(rows) == len(set(rows)) == n
        for row in rows:
            _mix, group, ds = row
            ref = v.timed(row, "none")
            assert sum(x.startswith("ds_load") for x in ref) == (v.N if ds else 0)
            assert sum(x.startswith("v_") for x in ref) == v.N
            for arm in v.ARMS:
                ops = v.timed(row, arm)
                v.independent(ops)
                assert [x for x in ops[:-2] if x not in v.CUT.values()] == ref[:-2]
                assert len(ops) - len(ref) == (v.N // group - 1 if arm != "none" else 0)
                assert ops[-2:] == ["s_waitcnt 0", v.DRAIN]
                assert (
                    len(
                        [
                            x
                            for x in v.program(row, arm)
                            if x.startswith("s_waitcnt_depctr")
                        ]
                    )
                    >= 3
                )
    tail = ["s_waitcnt 0", v.DRAIN]
    op = "ds_load_b32 v145, v12"
    for bad in (
        [op, op, *tail],
        ["ds_load_b32 v48, v12", *tail],
        ["v_add_f32 v40, v40, v40", *tail],
        ["v_exp_f32 v48, v145", *tail],
        ["v_wmma_f32_16x16x16_f16 v[32:39], v[16:23], v[24:31], v[32:39]", *tail],
        [op, v.ONE],
    ):
        with pytest.raises(ValueError):
            v.independent(bad)


def test_balanced_quartets():
    orders = v.plan(11, 12)
    for first in range(0, len(orders), 4):
        for k in range(11):
            seqs = [
                [i % 4 for i in order if i // 4 == k]
                for order in orders[first : first + 4]
            ]
            assert all(sorted(x) == [0, 1, 2, 3] for x in zip(*seqs, strict=True))
            assert sorted((a, b) for seq in seqs for a, b in pairwise(seq)) == list(
                permutations(range(4), 2)
            )
    for order in orders:
        assert sorted(order) == list(range(44))
        assert all(
            len({i // 4 for i in order[j : j + 4]}) == 1
            for j in range(0, len(order), 4)
        )
    with pytest.raises(ValueError):
        v.plan(4, 11)


def synthetic(rows, reps, waves, delta):
    for rep, order in enumerate(v.plan(len(rows), reps)):
        for k in order:
            cells = [rep, k, 1000]
            for lane in range(0, waves * 32, 32):
                cuts = v.N // rows[k // 4][1] - 1
                ticks = 230 + rep + lane + cuts * delta[k % 4]
                start = 0xFFFF1
                cells.extend(
                    [
                        0x35A00000 | (rep << 8) | lane,
                        1 + k + rep * len(order),
                        0,
                        lane,
                        start,
                        (start + ticks) & 0xFFFFF,
                        2,
                        2,
                    ]
                )
            yield " ".join(map(str, cells))


@pytest.mark.parametrize(
    "delta,label",
    [
        ((9, 2, 0, 1), "d1_faster"),
        ((3, 9, 0, 1), "d1_slower"),
        ((3, 3, 0, 1), "inside_aa"),
    ],
)
def test_paired_readout(tmp_path, delta, label):
    rows = v.panel(False)
    report = v.analyze(synthetic(rows, 12, 4, delta), rows, 4, 12)
    for item in report:
        assert item["paired"]["d0_minus_d1"]["per_cut"]["median"] == delta[0] - delta[1]
        assert item["paired"]["d1_minus_none"]["per_cut"]["median"] == delta[1]
        assert item["ticks"]["none"]["median"] == 230 + 96 + 7.5
        assert item["direction"] == label
    path = tmp_path / "rows.tsv"
    v.write_table(path, report)
    assert len(path.read_text().splitlines()) == 1 + len(rows)


def test_validation_failures():
    rows = v.panel(False)
    data = list(synthetic(rows, 12, 4, (9, 2, 0, 1)))
    for i, x in (
        (0, 1),
        (2, 250000),
        (2, 1),
        (4, 0),
        (5, 1),
        (6, 3),
        (7, 1 << 20),
        (8, 0xFFFF1),
        (9, 1),
        (10, 0),
        (12, -1),
        (34, 0),
    ):
        cols = data[0].split()
        cols[i] = str(x)
        with pytest.raises(ValueError):
            v.analyze([" ".join(cols), *data[1:]], rows, 4, 12)
    for broken in (data[:-1], data + data[:1], [data[1], data[0], *data[2:]]):
        with pytest.raises(ValueError):
            v.analyze(broken, rows, 4, 12)


@pytest.mark.skipif(not (v.w.LLVM / "clang").exists(), reason="requires ROCm LLVM")
def test_linked_mutations(tmp_path):
    rows = [(tuple(v.KINDS), k, True) for k in (2, 3)]
    path = tmp_path / "bin"
    v.compile_panel(path, rows, 1)
    isa, notes, syms, rodata = [
        (path / x).read_text() for x in ("isa", "notes", "symbols", "rodata")
    ]
    for a, b in (
        ("BF881F9F", "BF880F9F"),
        ("BFA2FF", "BFA2F0"),
        ("B88E981D", "B88E001D"),
        ("ds_load_b32 v144, v12", "ds_load_b32 v16, v12"),
        ("B980081A", "B980001A"),
    ):
        assert a in isa
        with pytest.raises(ValueError):
            v.verify(rows, 1, isa.replace(a, b, 1), notes, syms, rodata)


def test_order_reversal_and_aa_noise():
    rows = v.panel(False)
    orders = v.plan(len(rows), 12)
    for order_bias, label in ((True, "unresolved"), (False, "inside_aa")):
        lines = []
        for line in synthetic(rows, 12, 1, (9, 2, 0, 1)):
            fields = list(map(int, line.split()))
            rep, k = fields[:2]
            if order_bias and k == 0 and orders[rep].index(0) < orders[rep].index(1):
                fields[8] -= 90
            if not order_bias and k == 2:
                fields[8] += 100
            lines.append(" ".join(map(str, fields)))
        item = v.analyze(lines, rows, 1, 12)[0]
        assert item["direction"] == label
        assert item["abs_aa"]["p90"] == (0 if order_bias else 100)
