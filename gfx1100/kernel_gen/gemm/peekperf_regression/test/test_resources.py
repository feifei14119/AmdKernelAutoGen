import json

import pytest

from peekperf_regression.clock_study import resource_data as rd
from peekperf_regression.clock_study import resource_probe as rp


def test_measurement():
    evidence = rd.read()
    report = rd.measure(evidence)
    assert report == json.loads(rd.ARCHIVE.with_suffix("").read_text())
    assert len(report) == 162 and len(evidence["cases"]) == 486
    assert not report["prefix1"]["stable"]
    assert report["prefix6"]["sclk"] == 765.828125
    assert rp.gemm(6, 20) == rp.cp.instrument(rp.cp.FIXTURE.read_text(), "light", 20)
    evidence["cases"]["light-0-36"]["att"].pop()
    with pytest.raises(ValueError, match="SE"):
        rd.measure(evidence)


def test_independent_validation():
    from peekperf_regression.clock_study import validate_execution as val

    got = val.score(rd.read(val.ARCHIVE))
    report = json.loads(val.ARCHIVE.with_suffix("").read_text())
    assert report.pop("sha256") == rd.sha(val.ARCHIVE)
    assert got == report
    assert got["summary"]["all"]["within2"] == 57
    assert got["ranking"]["gemm"] == dict(correct=27, unstable=9, reversed=0, unresolved=9)


def test_service_scope():
    from peekperf_regression.clock_study import execution, service

    def predict(**kw):
        return service.estimate(grid=48, threads=128, wave_size=32, lds_bytes=49152, **kw)

    assert predict(src=rp.cp.FIXTURE.read_text())["value"] == 766
    assert predict(window="D" * 12 + "T" + "R" * 9)["method"] == "measured window"
    assert predict(window="MMMMVVMMMMM")["value"] == 309
    for bad in (
        dict(window="MMMMMMM"),
        dict(src=execution.schedule(1)),
        dict(src=execution.schedule(6).replace("s_barrier", "s_nop 0")),
    ):
        with pytest.raises(ValueError):
            predict(**bad)


def test_cross_step_and_alignment():
    from peekperf_regression.clock_study import cross, phase_check, service

    measured = cross.score(rd.read(cross.ARCHIVE))
    assert measured == json.loads(cross.ARCHIVE.with_suffix("").read_text())
    checked = phase_check.score(rd.read(phase_check.ARCHIVE))
    assert checked == json.loads(phase_check.ARCHIVE.with_suffix("").read_text())
    assert len(checked) == 36 and all(v["stable"] for v in checked.values())
    shape = dict(grid=48, threads=128, wave_size=32, lds_bytes=49152)
    w = cross.mixed("W" * 6, 4)
    assert measured[w]["error"] > 0.16
    assert service.estimate(window=w, **shape)["value"] == measured[w]["sclk"]
    assert service.estimate(src=cross.generate("2468"), **shape)["cut"] == "2468"
    with pytest.raises(ValueError, match="tolerance"):
        service.estimate(src=cross.generate("6677"), **shape)
