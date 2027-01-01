from . import marginal as m
from . import exposure as e
import pytest


def synthetic(rows):
    page = 2
    for rep in range(e.SAMPLES):
        for (k, waves, rotate), slot in e.cases(rows):
            pipe, (rate, burst, shift), n, space, width = rows[k]
            tag = 1 + slot + rep * 2 * len(rows) * len(e.WAVES)
            excess = (7 + n*(width+rotate) + 2*(n == 8)) if width else n*(space == "nop")
            t = 25 + rep + n*rate + excess
            packets = " ".join(f"{t+j} 2 0 {tag}" for j in range(waves))
            p = (page + rep%2) if rotate else rep%2
            page += 2 * rotate
            yield f"{rep} {k} {waves} {rotate} {p} {packets}"


def test_contrasts(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 6)
    rows = list(m.panel())
    values = m.analyze(synthetic(rows))
    assert len(values) == len(m.SHAPES)*4*3*3
    for x in values:
        marginal = x["width_bits"]//32 + (x["policy"] == "rotating")
        assert x["arithmetic"]["slope"]["median"] == x["per_read"]
        assert x["extra_vs_nop"]["slope"]["median"] == marginal-1
        result = x["extra_vs_arithmetic"]
        assert result["slope"]["median"] == marginal
        assert result["midpoint_residual"]["median"] == 2
        assert result["intercept"]["median"] == 7
        assert result["first"]["median"] == marginal+0.5
        assert result["last"]["median"] == marginal-0.5
    with pytest.raises(ValueError, match="incomplete"):
        m.analyze(list(synthetic(rows))[:-1])


def test_isa():
    rows = list(m.panel())
    assert len(rows) == len(set(rows))
    assert len(e.WAVES) * sum(r[3] == "global" for r in rows) * ((e.SAMPLES+1)//2) < 32767
    for i, row in enumerate(rows):
        pipe, (rate, burst, shift), n, space, width = row
        seq = m.timed(row)
        assert seq[-2:] == ["s_waitcnt 0", m.DRAIN]
        assert all("wait" not in s for s in seq[:-2])
        assert sum(s.startswith(m.KINDS[pipe]) for s in seq) == n*rate
        loads = [s for s in seq if "_load_" in s]
        assert len(loads) == len(set(loads)) == (n if width else 0)
        assert seq.count("s_nop 0") == (n if space == "nop" else 0)
        assert ".p2align 7" in m.kernel(i, row)


def test_entry_alignment():
    text = "s_getreg_b32 s3, hwreg(HW_REG_SHADER_CYCLES, 0, 20) // 000008: ABC\n" * 2
    m.verify_alignment(text, 1)
    with pytest.raises(ValueError):
        m.verify_alignment(text.replace("000008", "00000C"), 1)
