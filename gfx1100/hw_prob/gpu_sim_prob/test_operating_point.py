import pytest

from . import operating_point as op


def fixture():
    yield "gfx1100 100000 0:1:0 10000000 99990000 100010000"
    for s in op.SPANS:
        for w in op.WAVES:
            for p in range(2):
                for k in op.ORDER:
                    n = op.LENGTH[op.family(s)] * k
                    yield f"{s} {w} {p} {n} {p*32} {p*100000000} {k*20000} {k*1000}"


def test_dual_clock():
    data = op.parse(fixture(), "0"*64)
    assert all(r["stable"] and r["gfx_mhz"] == 2000 for r in data["rows"])
    samples = data["rows"][0]["samples"]
    samples[0]["ticks"] *= 2
    assert not op.summarize(samples, data["ref_khz"])["stable"]
    with pytest.raises(ValueError):
        op.validate(data)


@pytest.mark.parametrize("field,value", [("cycles", 0), ("ticks", 25000), ("cycles", 50000)])
def test_reject_wrap_and_bounds(field, value):
    samples = [dict(cycles=20000, ticks=1000) for _ in range(8)]
    samples[-1][field] = value
    with pytest.raises(ValueError):
        op.summarize(samples, 100000)


def test_panel_integrity():
    data = op.parse(fixture(), "0"*64)
    with pytest.raises(ValueError):
        op.validate(dict(data, ref_khz=1000000))
    with pytest.raises(ValueError):
        op.validate(dict(data, rows=data["rows"][:-1]))
    with pytest.raises(ValueError):
        op.validate(dict(data, rows=data["rows"][:1]*len(data["rows"])))


@pytest.mark.parametrize("label", ["first", "second"])
def test_replay_capture(label):
    import json

    directory = op.SOURCE.parent / "baseline" / "operating_point" / label
    path = directory / "operating_point.json"
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["kind"] == "operating_point"
    assert manifest["files"][path.name] == op.sha(path)
    data = json.loads(path.read_text())
    assert manifest["sources"][op.SOURCE.name] == data["source_sha256"]
    raw = (directory / "windows.txt").read_text().splitlines()
    assert op.parse(raw, data["binary_sha256"]) == data
