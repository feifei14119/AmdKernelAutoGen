"""Synthetic contrasts, never substitutes for hardware measurements."""
import pytest

from . import exposure as e


def synthetic(rows):
    page = 2
    for rep in range(e.SAMPLES):
        for (k, waves, rotate), slot in e.cases(rows):
            pipe, prefix, gap, space, width = rows[k]
            n = 1 + slot + rep * 2 * len(rows) * len(e.WAVES)
            exposed = max(0, 80 + rotate * 50 + (prefix == "reuse") * 4 - gap)
            t = 17 + rep + gap + (exposed if width else 0)
            data = " ".join(f"{t+j} 2 0 {n}" for j in range(waves))
            p = (page + rep%2) if rotate else rep%2
            page += 2 * rotate
            yield f"{rep} {k} {waves} {rotate} {p} {data}"


def test_paired_contrasts(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 6)
    results = e.analyze(synthetic(list(e.panel())))
    assert len(results) == 3 * 3 * 3 * 4 * 3
    for row in results:
        n = 80 + (row["policy"] == "rotating") * 50 + (row["prefix"] == "reuse") * 4
        for p in row["points"]:
            assert p["independent_ticks"]["median"] == p["gap"]
            assert p["hidden"]["median"] == min(n, p["gap"])
            assert p["excess"]["median"] == max(0, n - p["gap"])
        if row["prefix"] == "reuse":
            assert row["points"][0]["reuse_contrast"]["median"] == 4
        if row["policy"] == "rotating":
            assert row["points"][0]["rotation_contrast"]["median"] == 50
        assert not row["bracket"]["reversed"]


def test_samples(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 4)
    rows = [("matrix", "reuse", 8, "global", 4)]
    lines = list(synthetic(rows))
    assert len(e.read_samples(lines, rows)) == len(lines)
    for bad in [lines[:-1], lines + [lines[0]], [lines[0][:-2]] + lines[1:]]:
        with pytest.raises(ValueError):
            e.read_samples(bad, rows)
    for field, value in [(0, -1), (1, 5), (2, 3), (3, 1), (4, 1), (5, 0),
                         (5, 1 << 19), (6, 0), (7, 1), (8, 3)]:
        tokens = lines[0].split()
        tokens[field] = str(value)
        with pytest.raises(ValueError):
            e.read_samples([" ".join(tokens)] + lines[1:], rows)
    same = lines[3].split()
    same[4] = lines[1].split()[4]
    with pytest.raises(ValueError, match="rotating"):
        e.read_samples(lines[:3] + [" ".join(same)] + lines[4:], rows)


def test_order_and_width():
    rows = list(e.panel())
    assert len(rows) == len(set(rows))
    assert len(e.WAVES) * sum(r[3] == "global" for r in rows) * ((e.SAMPLES+1)//2) < 32767
    assert max(e.WAVES) * 32 * max(e.WIDTH) <= 1024
    for row in rows:
        pipe, prefix, gap, space, width = row
        code = e.timed(row)
        assert code[-3:] == ["s_waitcnt 0", e.work(pipe, 48, 16), e.DRAIN]
        assert code.count(e.DRAIN) == 1 + int(prefix != "none")
        if prefix != "none":
            assert code[1] == e.DRAIN
        if width:
            assert code[2 * (prefix != "none")].startswith(f"{space}_load_b{width * 32} ")
        assert sum(op.startswith(e.KINDS[pipe]) for op in code) == gap + 1 + (prefix != "none")


def test_disassembly_must_match():
    row = ("trans", "reuse", 0, "ds", 1)
    code = [
        "0010 <probe0>:",
        "s_setreg_imm32_b32 hwreg(26, 0, 2), 2", "s_mov_b32 s42, 3",
        e.DRAIN, "ds_store_b32 v60, v56", "s_waitcnt lgkmcnt(0)", "s_cmp_eq_u32 s42, 1",
        "s_cselect_b64 s[40:41], s[2:3], s[4:5]", e.DRAIN, "s_barrier",
        "s_getreg_b32 s7, hwreg(HW_REG_SHADER_CYCLES, 0, 20)",
        *e.timed(row), "s_getreg_b32 s8, hwreg(HW_REG_SHADER_CYCLES, 0, 20)",
        "s_sub_u32 s42, s42, 1", "s_cmp_lg_u32 s42, 0", "s_cbranch_scc1 65501",
        "s_setreg_imm32_b32 hwreg(26, 0, 2), 0",
    ]
    text = "\n".join(code).replace("s_waitcnt 0","s_waitcnt vmcnt(0) expcnt(0) lgkmcnt(0)")
    e.verify_isa(text, [row])
    for op in ["s_barrier", "ds_load_b32", "hwreg(26, 0, 2), 2", "lgkmcnt(0)",
               e.DRAIN, "s_cbranch_scc1", "v_exp_f32", "SHADER_CYCLES"]:
        with pytest.raises(ValueError):
            e.verify_isa(text.replace(op, "invalid"), [row])


def test_intervals_keep_counterexample():
    def point(n, low, high):
        return dict(gap=n, control=dict(p10=5, p90=7), excess=dict(p10=low, p90=high))
    points = [point(0, -1, 1), point(2, -5, 10), point(4, 4, 5)]
    assert e.classify(points) == dict(last_visible=4, first_within_spread=0, reversed=True)
    assert points[1]["state"] == "uncertain"
