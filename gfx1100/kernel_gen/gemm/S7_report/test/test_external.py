import pytest

from S6_bench.external.comparison import signature, summarize


def test_external_uses_same_batch_and_interleaved_samples():
    spec = dict(batch="a", symbol="kernel", assembly="abc", problem={}, output="fp32",
                packed="", launch={}, logical_bytes=3000)
    rows = [dict(round=str(r), arm=str((r+j)%3), us=str(1+(r+j)%3))
            for r in range(12) for j in range(3)]
    versions = dict.fromkeys(("llama.cpp", "ollama", "rocWMMA", "pin", "device"), "test")
    record = dict(identity=signature(spec), versions=versions, rows=rows)
    arms = summarize(record, spec)["arms"]
    assert [a["bandwidth"] for a in arms] == [3, 1.5, 1]
    assert all(len(a["samples"]) == 12 for a in arms)
    for key in ("batch", "assembly"):
        with pytest.raises(ValueError):
            summarize(record, dict(spec, **{key: "other"}))
    for samples in (rows[:-1], rows[::-1], [dict(rows[0], us="nan"), *rows[1:]]):
        with pytest.raises(ValueError):
            summarize(dict(record, rows=samples), spec)
