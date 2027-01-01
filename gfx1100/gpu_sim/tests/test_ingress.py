import pytest

from gpu_sim import create_state
from gpu_sim.audit.ingress import ARCHIVE, replay
from gpu_sim.engine import simulate
from gpu_sim.isa import parse
from gpu_sim.profile import load
from gpu_sim.read_queue import Port, ReadQueue


def test_initial_phase_continuation():
    lines = ["ds_store_b128 v0, v[4:7]", "s_waitcnt 0", "s_barrier", "v_mov_b32 v7, v3"]
    p = load()
    offsets = [0, 16, 0, 16]
    direct = simulate(p, parse("\n".join(lines)), wave_offsets=offsets, detail=True)
    prefix = create_state(p, wave_offsets=offsets)
    offsets[1] = 50
    for line in lines:
        prefix.step(line)
    assert prefix.steady_state() == direct
    assert prefix.fork().steady_state() == direct
    for bad in ([-1] * 4, [0, 1], [1.5] * 4):
        with pytest.raises(ValueError):
            create_state(p, wave_offsets=bad)


def test_pair_credits_and_grants():
    q = ReadQueue()
    for i in range(17):
        assert q.admit(0) == 0
        q.reserve(i + 10, 4, 4)
    assert q.admit(0) == 11
    assert q.admit(11) == 11 and len(q.credits) == 15
    port = Port()
    assert port.grant(0, 20, 5) == 20
    assert port.grant(1, 2, 5) == 2
    assert port.grant(2, 17, 5) == 25
    assert port.grant(30, 30, 5) == 30 and len(port.slots) == 1


def test_experiments_isolated():
    p = load()
    code = parse("ds_load_b128 v[4:7], v0\ns_waitcnt 0")
    original = simulate(p, code)
    assert original == simulate(p, code, wave_offsets=[0] * 4)
    for name in ("credit", "paired", "calendar", "tiered"):
        assert any(
            "diagnostic only" in w for w in simulate(p, code, dispatch_experiment=name)["warnings"]
        )
        with pytest.raises(ValueError):
            simulate(p, code, waves=1, dispatch_experiment=name)
        with pytest.raises(ValueError):
            simulate(p, parse("ds_store_b128 v0, v[4:7]"), dispatch_experiment=name)
    assert original == simulate(p, code)


def test_ingress_capture():
    panels = replay(ARCHIVE)["panels"]
    assert sum(len(v["rows"]) for v in panels.values()) == 567
    assert "tiered" not in panels["ingress-confirm"]["frozen_scores"]
    assert "tiered" in panels["ingress-transfer"]["frozen_scores"]
    for panel in panels.values():
        for row in panel["rows"]:
            assert sum(row["first_gap"].values()) == 78
        for s in panel["summary"].values():
            assert s["correct"] + s["ties"] + s["inversions"] == s["significant"]
