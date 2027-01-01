import pytest

from . import exposure as e
from . import mixed_drain as d


def test_cut_is_only_difference():
    rows = list(d.panel())
    assert len(rows) == len(set(rows)) == 324
    for row in rows:
        pipe, (group, b, cut), rep, space, width = row
        base = d.timed((pipe, (group, b, "none"), rep, space, width))
        actual = d.timed(row)
        assert [op for op in actual[:-2] if op != d.DRAIN] == base[:-2]
        assert actual[-2:] == ["s_waitcnt 0", d.DRAIN]
        assert actual.count(d.DRAIN) == (1 if cut == "none" else rep)
        if cut != "none" and rep > 1:
            assert actual.index(d.DRAIN) == group + b + (b if cut == "after" else 0)
        assert all(op.startswith(space + "_load_b128") for op in actual[:b])
    assert (
        len(e.WAVES) * sum(r[3] == "global" for r in rows) * ((e.SAMPLES + 1) // 2)
        < 32767
    )
    with pytest.raises(ValueError):
        d.timed(("vector", (4, 3, "none"), 1, "ds", 4))


def test_matched_cost(monkeypatch):
    monkeypatch.setattr(e, "SAMPLES", 5)
    rows = list(d.panel())

    def measurements():
        page = 2
        for i in range(e.SAMPLES):
            for (k, waves, rotate), slot in e.cases(rows):
                _, (_, _, cut), n, _, _ = rows[k]
                tag = 1 + slot + i * 2 * len(rows) * len(e.WAVES)
                t = (
                    200
                    + n * 10
                    + i
                    + (0 if cut == "none" else (n - 1) * (5 if cut == "before" else 9))
                )
                values = " ".join(f"{t+j} 2 0 {tag}" for j in range(waves))
                cur = page + i % 2 if rotate else i % 2
                page += 2 * rotate
                yield f"{i} {k} {waves} {rotate} {cur} {values}"

    report = d.analyze(measurements())
    assert len(report) == 432
    for result in report:
        assert result["slope"]["median"] == (5 if result["cut"] == "before" else 9)
        assert result["midpoint_residual"]["median"] == 0
        assert result["by_length"]["1"]["median"] == 0
