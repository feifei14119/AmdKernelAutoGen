from itertools import combinations

import pytest
from gpu_sim import steady_state
from asm_opt import schedule
from asm_opt.core import ROOT, read
from asm_opt.schedule import run
from asm_opt.test.test_micro import M0, M1, LG, D0

PACKETS = ROOT / "examples/packets.json"
TEN = [f"ds_load_b128 v[{i}:{i+3}], v80" for i in range(40, 64, 4)] + [M0, M1] * 2


def test_all_paths():
    result = schedule(TEN, algorithm="exhaustive", waves=1)
    expected = set(combinations(range(10), 4))
    assert result["stats"]["evaluated"] == 210 and result["complete"]
    for row in result["ranked"]:
        order = row["order"]
        expected.remove(tuple(j for j, i in enumerate(order) if i >= 6))
    assert not expected
    for row in result["ranked"][::29]:
        direct = steady_state("\n".join(TEN[i] for i in row["order"]), waves=1, detail=False)
        assert direct["period"] == row["score"]
    exact = schedule(TEN, algorithm="exact", waves=1)
    assert exact["ranked"] == [
        dict(x, origin="exact") if x["origin"] != "parent" else x for x in result["ranked"]
    ]
    assert not exact["stats"]["pruned"]
    assert not schedule(TEN, algorithm="exact", budget=5)["model_optimal"]


def test_pruning():
    lines = [M0, M1, D0, "v_mov_b32 v70, v75", "s_mov_b32 s4, s5"]
    kw = dict(instructions=lines, objective="elapsed", top_k=1, tolerance=0)
    a, b = [schedule(**kw, algorithm=k) for k in ("exhaustive", "exact")]
    assert a["model_optimal"] and b["model_optimal"]
    assert a["ranked"][0]["score"] == b["ranked"][0]["score"]
    assert b["stats"]["pruned"] > 0


@pytest.mark.parametrize("mode", ["hybrid", "beam", "local", "exact", "exhaustive"])
def test_four_packets(mode):
    req = read(PACKETS) | dict(algorithm=mode, budget=16, dependencies=[[2, 5]], waves=1)
    a = schedule(**req)
    assert a == schedule(**req)
    assert 1 < a["stats"]["evaluated"] <= 16
    for row in a["ranked"]:
        o = row["order"]
        assert o.index(2) < o.index(5) < o.index(6) and o[-1] == 7


def test_wait_and_raw():
    data = [
        D0,
        "global_load_b32 v54, v75, s[4:5]",
        LG,
        "v_mov_b32 v72, v40",
        "v_add_f32 v74, v72, v72",
    ]
    addr = list(range(0, 128, 4))
    result = schedule(data, addresses={"1": addr}, algorithm="exhaustive")
    assert len(result["ranked"]) == 2
    for row in result["ranked"]:
        o = row["order"]
        assert o[2:] == (2, 3, 4)
        direct = steady_state(
            "\n".join(data[i] for i in o), waves=4, addresses={str(o.index(1)): addr}
        )
        assert direct["period"] == row["score"]
    for bad in (
        dict(dependencies=[[1, 0]]),
        dict(chains=[[0, 7]]),
        dict(instructions=["s_branch here"]),
        dict(instructions=["unknown"]),
    ):
        with pytest.raises(ValueError):
            schedule(**(dict(instructions=data) | bad))


def test_replay(tmp_path):
    out = tmp_path / "out"
    a = run(PACKETS, out)
    assert a == run(out, tmp_path / "again", True)
    (out / "rank-1.s").write_text("changed")
    with pytest.raises(ValueError, match="drift"):
        run(out, tmp_path / "wrong", True)


def test_dynamic_gpu_sim():
    from asm_opt.frontend import parse
    from asm_opt.micro.profile import Profile
    from asm_opt.micro.hardware import evaluate, simulate
    from gpu_sim.profile import load
    from gpu_sim.isa import decode
    from gpu_sim.engine import simulate as direct

    profile = Profile(device=load(), waves=2)
    p = parse("s_mov_b32 s1, s0\n.loop:\n" + M0 + "\n" + M1 + "\ns_cbranch_scc0 .loop")
    path = dict(positions=[1, 2, 3] * 2, period=2, name="cycle")
    row = evaluate(
        p, dict(loops=[path], pc=112), list(range(4)), {}, profile, dict(warmup=2, max_periods=10)
    )["paths"][0]
    code = [decode(M0, 116), decode(M1, 124), decode("s_cbranch_scc0 .loop", 132, taken=True)] * 2
    ref = direct(profile.device, code, waves=2, iterations=10, steps=2)
    assert row["interval"] == ref["period"] and row["stalls"] == ref["stalls"]
    assert row["unit"] == "sclk/step" and row["model"] == profile.info["gpu_sim"]
    assert simulate(parse("s_endpgm").code, profile)["coverage"] == "unsupported"
    assert simulate(p.code, Profile(None))["interval"] is None


def test_exact_equivalence_retains_all_ties():
    lines = [
        "s_mov_b32 s1, 1",
        "s_mov_b32 s2, 1",
        "s_mov_b32 s1, 0",
        "s_mov_b32 s2, 0",
        "s_mov_b32 s3, 3",
    ]
    a, b = [
        schedule(lines, algorithm=k, objective="elapsed", waves=1) for k in ("exhaustive", "exact")
    ]
    assert b["stats"]["merged"] > 0 and b["stats"]["expanded"] < a["stats"]["expanded"]
    assert len(a["ranked"]) == len(b["ranked"]) == 30
    assert [dict(x, origin="") for x in a["ranked"]] == [dict(x, origin="") for x in b["ranked"]]
