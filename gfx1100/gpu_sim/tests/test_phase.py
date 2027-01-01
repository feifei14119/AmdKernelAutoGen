import pytest

from gpu_sim.audit.phase import ARCHIVE, PANEL, check_trace, compare, replay
from hw_prob.gpu_sim_prob import mixed


def test_runtime_mask():
    text = mixed.generate(4, PANEL, runtime_phase=True)
    assert text.count("%[mask]") == text.count('[mask]"s"(mask)') == 64
    assert "%[mask]" not in mixed.generate(4, PANEL)
    for waves, panel in ((2, PANEL), (4, "ingress-depth")):
        with pytest.raises(ValueError, match="invalid phase"):
            mixed.generate(waves, panel, runtime_phase=True)


def test_phase_trace_checks():
    row = dict(pc=132, samples=[[1, 2]] * 78)
    check_trace(row, row, 2)
    for bad in (dict(pc=260), dict(samples=[[1, 2]] * 77), dict(samples=[[1]] * 78)):
        with pytest.raises(ValueError):
            check_trace(row, row | bad, 2)


def test_direction_and_stability():
    rows = [
        dict(sclk=v, stable=True, phase_quantiles=[0] * 3)
        for v in (100, 104, 104, 100, 100, 104, 104, 100)
    ]
    assert compare(rows)["consistent"]
    rows[2]["stable"] = False
    assert not compare(rows)["consistent"]
    rows[2].update(stable=True, sclk=96)
    assert not compare(rows)["consistent"]


def test_phase_replay():
    report = replay(ARCHIVE)
    assert report["summary"] == {
        "negative": dict(count=16, stable=13, consistent=0),
        "intervention": dict(count=48, stable=29, consistent=0),
    }
    assert len({row["pc"] for row in report["rows"].values()}) == 64
