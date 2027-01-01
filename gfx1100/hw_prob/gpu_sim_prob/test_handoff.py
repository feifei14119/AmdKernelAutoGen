from collections import Counter
from hashlib import sha256
from . import handoff as h
from . import exposure as e
from . import marginal as m


def test_scalar_swap_and_registers():
    rows = list(h.panel())
    assert len(rows) == len(set(rows)) == 216
    for row in rows:
        pipe, (b, gap, side), count, space, width = row
        code = h.timed(row)
        alt = pipe, (b, gap, "before" if side == "after" else "after"), count, space, width
        assert Counter(code) == Counter(h.timed(alt))
        assert code[0].startswith("s_mov") == (side == "before")
        assert sum("_load_" in op for op in code) == b*count
        assert sum(op.startswith("s_mov_b32 s43,") for op in code) == gap*count
        assert code[-2:] == ["s_waitcnt 0", m.DRAIN]
        assert max(count*b, 1) <= 12 and h.RATES[pipe]*count*b % 4 == 0
        assert '"s43"' in h.kernel(0, row)
    assert len(e.WAVES) * sum(r[3] == "global" for r in rows) * ((e.SAMPLES+1)//2) < 32767


def test_contrasts(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 6)
    rows = list(h.panel())
    def synthetic():
        page = 2
        for rep in range(e.SAMPLES):
            for (k, waves, rotate), slot in e.cases(rows):
                _, (_, gap, side), count, _, _ = rows[k]
                tag = 1 + slot + rep*2*len(rows)*len(e.WAVES)
                t = 200 + 10*count + rep + (side == "before") * (count*gap + rotate + (count == 2))
                tokens = " ".join(f"{t+j} 2 0 {tag}" for j in range(waves))
                cur = page + rep%2 if rotate else rep%2
                page += 2 * rotate
                yield f"{rep} {k} {waves} {rotate} {cur} {tokens}"

    result = h.analyze(synthetic())
    assert len(result) == 216
    for item in result:
        assert item["slope"]["median"] == item["scalar_count"]
        assert item["midpoint_residual"]["median"] == 1


def test_old_panel_source_unchanged():
    import json
    from pathlib import Path
    directory = Path(__file__).resolve().parent / "regression" / "marginal"
    import gzip
    data = json.loads(gzip.decompress((directory/"1"/"marginal.json.gz").read_bytes()))
    source = e.generate(list(m.panel()), make_kernel=m.kernel)
    assert sha256(source.encode()).hexdigest() == data["artifacts"]["exposure.inc"]
