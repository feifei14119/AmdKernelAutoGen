import pytest
from gpu_sim.audit.dispatch import replay
from gpu_sim.audit.dispatch_guard import exposed
from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import load

M = "v_wmma_f32_16x16x16_f16 v[16:23], v[0:7], v[8:15], v[16:23]"
D = "ds_load_b128 v[40:43], v80"


def test_experimental_scope():
    p = load()
    code = parse("\n".join([D, D.replace("40:43", "44:47"), M, "s_waitcnt 0"]))
    assert exposed(p, code, 4)
    assert not exposed(p, parse("\n".join([D, M, M, "s_waitcnt 0"])), 4)
    before = simulate(p, code)
    with pytest.raises(ValueError):
        simulate(p, code, waves=2, dispatch_experiment="pressure")
    with pytest.raises(ValueError):
        simulate(p, code, split_sensitivity=True, dispatch_experiment="pressure")
    alt = simulate(p, code, dispatch_experiment="pressure", detail=True)
    assert any("diagnostic only" in w for w in alt["warnings"])
    assert before == simulate(p, code)


def test_capture():
    panels = replay()["panels"]
    assert sum(len(v["rows"]) for k, v in panels.items() if k != "odd_regression") == 438
    for item in panels.values():
        for score in item["summary"].values():
            assert score["correct"] + score["ties"] + score["inversions"] == score["significant"]
            assert len(score["reversed_pairs"]) == score["inversions"]
