"""No GPU. Cross-check generated live ranges, linked ISA and readout logic."""

from itertools import product

import pytest

from . import release_window as rw
from .common import LLVM


def test_full_cross_and_boundaries():
    rows = list(rw.panel(True))
    assert len(rows) == len(set(rows)) == 312
    for part in rw.batches(rows):
        assert len(part) <= 128
        assert all(r._replace(before_branch=-1) in part for r in part)
    assert {r[1:6] for r in rows if r.window == "tail"} == set(
        product(rw.KINDS, rw.KINDS, ("ds", "global"), (1, 8), (-1, 0, 1, 2, 4, 7))
    )
    for row in rows:
        for arm in rw.ARMS:
            body = rw.timed(row, arm)
            rw.verify_hazards(body, row, arm)
            assert body.count(rw.DRAIN) == 1 + int(arm in ("reuse", "free"))
            if row.before_branch >= 0:
                j = body.index(f"s_branch {rw.SKIP}")
                assert body[:j] + body[j + 1 + rw.SKIP :] == rw.timed(
                    row._replace(before_branch=-1), arm
                )
            if row.window == "release":
                assert body.index(rw.LAST) < next(
                    i for i, x in enumerate(body) if x.startswith("ds_load")
                )
        assert rw.program(row, "open") == rw.program(row, "aa")
    for waves in (1, 4):
        for lane in range(waves * 32):
            assert (lane >> 2) * 32 + 32 <= waves * 32 * 8
            assert lane * 16 + 4096 + 16 <= 8192


def test_reject_alias_relaxation():
    row = rw.Row("tail", "matrix", "matrix", "ds", 8, 2, 0)
    seq = rw.timed(row, "reuse")

    def mutate(old, new):
        copy = seq.copy()
        copy[copy.index(old)] = new
        return copy

    for bad in (
        mutate(rw.DRAIN, rw.NOP),
        mutate("s_waitcnt 0", rw.NOP),
        mutate(f"s_branch {rw.SKIP}", "s_branch 1"),
        mutate(rw.loads("ds", 8, 16)[0], "ds_load_b128 v[42:45], v12"),
        mutate(
            next(x for x in seq if x.startswith("v_wmma") and "v[74:" in x),
            "v_wmma_f32_16x16x16_f16 v[74:81], v[56:63], v[16:23], v[74:81]",
        ),
    ):
        with pytest.raises(ValueError):
            rw.verify_hazards(bad, row, "reuse")
    with pytest.raises(ValueError):
        rw.timed(row, "partial")
    with pytest.raises(ValueError):
        rw.timed(row._replace(before_branch=8), "reuse")


def samples(rows, waves):
    for rep, order in enumerate(rw.cost.plan(len(rows), 12)):
        for k in order:
            r = rows[k // 4]
            cells = [rep, k, 1000]
            for lane in range(0, 32 * waves, 32):
                d = lane + 200 + (12, 11, 0, 0)[k % 4]
                if r.before_branch >= 0:
                    d += 10 + int(k % 4 == 0) * 2
                cells.extend(
                    [
                        0x35A00000 | (rep << 8) | lane,
                        1 + rep * len(order) + k,
                        0,
                        lane,
                        0xFFFFE,
                        d - 2,
                        2,
                        2,
                    ]
                )
            yield " ".join(map(str, cells))


def test_contrasts_and_truncation(tmp_path):
    rows = list(rw.panel(False))
    lines = list(samples(rows, 4))
    items = rw.analyze(lines, rows, 4, 12)
    for item in items:
        branch = item["before_branch"] >= 0
        assert item["ticks"]["open"]["median"] == 296 + int(branch) * 10
        assert item["abs_aa"]["p90"] == 0
        assert item["paired"]["free_minus_open"]["difference"]["median"] == 11
        if item["before_cut"]:
            assert item["late_minus_early"]["reuse"]["median"] == 0
        if branch:
            assert item["branch_minus_linear"]["reuse"]["median"] == 12
            assert item["branch_interaction"]["median"] == 2
    rw.write_table(tmp_path / "test.tsv", items)
    assert len((tmp_path / "test.tsv").read_text().splitlines()) == len(rows) + 1
    for bad in (
        lines[1:],
        lines[:-1],
        lines + [lines[-1]],
        [lines[0][:-1] + "1", *lines[1:]],
    ):
        with pytest.raises(ValueError):
            rw.analyze(bad, rows, 4, 12)


@pytest.mark.skipif(not (LLVM / "clang").is_file(), reason="ROCm LLVM needed")
def test_assembled_control_flow(tmp_path):
    rows = [
        rw.Row("release", "trans", "trans", "ds", 8, -1, 48),
        rw.Row("tail", "matrix", "vector", "global", 1, 0, 0),
        rw.Row("tail", "trans", "matrix", "ds", 8, 7, 0),
    ]
    rw.compile_panel(tmp_path / "cpu", rows, 4)
    isa, notes, symbols, rodata = (
        (tmp_path / "cpu" / name).read_text()
        for name in ("isa", "notes", "symbols", "rodata")
    )
    for original, replacement in [
        ("BFA00010", "BFA00011"),
        ("B980081A", "B980081B"),
        ("BF880F9F", "BF881F9F"),
    ]:
        changed = isa.replace(original, replacement)
        assert changed != isa
        with pytest.raises(ValueError):
            rw.verify(rows, 4, changed, notes, symbols, rodata)


def test_complete_reference_groups():
    for batch in rw.batches(list(rw.panel(True))):
        result = rw.analyze(samples(batch, 4), batch, 4, 12)
        assert len(result) == len(batch)
        for row, item in zip(batch, result, strict=True):
            if row.before_cut:
                assert item["late_minus_early"]["reuse"]["median"] == 0
