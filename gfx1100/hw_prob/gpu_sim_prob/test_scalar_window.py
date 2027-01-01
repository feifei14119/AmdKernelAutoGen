from collections import Counter
from . import scalar_window as p
from . import exposure as e


def test_panel():
    rows = list(p.panel())
    assert len(rows) == len(set(rows)) == 220
    assert sum(x[3]=="global" for x in rows)*len(e.WAVES)*((e.SAMPLES+1)//2) < 32767
    for row in rows:
        assert '"s75"' in p.kernel(0, row)
        assert p.timed(row)[:12] == ["s_nop 0"]*12
    for key, w, rot, pairs in p.contrasts():
        for a, b in pairs:
            left, right = p.timed(a), p.timed(b)
            if key.startswith("single/"):
                assert left[:12]+left[13:] == right[:12]+right[13:]
                assert not any(x.startswith("v_") for x in left)
            else:
                assert Counter(left) == Counter(right)


def test_differences(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 5)
    rows = list(p.panel())
    def synthetic():
        page = 2
        for rep in range(e.SAMPLES):
            for (k, waves, rotate), slot in e.cases(rows):
                pipe, (key, gap), n, _, _ = rows[k]
                nonce = 1 + slot + rep*2*len(rows)*len(e.WAVES)
                t = 200 + 10*n + rep + (key not in ("control", "after"))*(gap*n + rotate)
                tokens = " ".join(f"{t+j} 2 0 {nonce}" for j in range(waves))
                cur = page+rep%2 if rotate else rep%2
                page += 2*rotate
                yield f"{rep} {k} {waves} {rotate} {cur} {tokens}"
    entries = p.analyze(synthetic())
    assert len(entries) == 696
    for r in entries:
        kind, _, gap, _, policy = r["key"].split("/")
        if kind == "single":
            assert r["delta"][0]["median"] == int(gap)+(policy == "rotating")
        else:
            assert r["slope"]["median"] == int(gap)
            assert r["midpoint_residual"]["median"] == 0
