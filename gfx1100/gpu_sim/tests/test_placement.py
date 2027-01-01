from statistics import median
import shutil
import pytest

from gpu_sim.profile import PROVIDER, WMMA, load, read
from gpu_sim.placement import calibrate
from gpu_sim.fast import Model, steady
from gpu_sim.isa import decode


SOURCE = PROVIDER / "regression/operand_layout"


def op(a, b, c, mode=2):
    return decode(
        f"{WMMA} v[{c}:{c + 7}], v[{a}:{a + 7}], v[{b}:{b + 7}], v[{c}:{c + 7}]",
        dep_mode=mode,
    )


def test_held_out_rotating_sources():
    profile = load()
    model = Model(profile)
    runs = [read(p)["rows"] for p in sorted(SOURCE.glob("run*.json"))]
    seen = set()
    for group in zip(*runs, strict=True):
        spec = group[0]
        if spec["chains"] != 6:
            continue
        a, b, c = spec["bases"]
        left, right = spec["sources"]
        assert (left, right) == (3, 4)
        seq = [
            model.compile(
                op(
                    a + 8 * (i % left),
                    b + 8 * ((i // left) % right),
                    c + 8 * (i % spec["chains"]),
                )
            )
            for i in range(spec["length"])
        ]
        expected = round(median(g["cycles"] for g in group))
        assert steady(seq)["period"] / len(seq) == expected
        seen.add(tuple(v % 4 for v in spec["bases"]))
    assert len(seen) == 64


def test_no_inference_of_dependencies():
    profile = load()
    fallback = profile["matrix"][WMMA]
    model = Model(profile)
    assert {
        model.compile(op(4, 16 + b, 32 + c)).service for b in range(4) for c in range(4)
    } == {32, 33, 34}
    assert model.compile(op(4, 17, 34)).latency == fallback
    for a, b, c, m in [(4, 17, 34, 0), (4, 5, 34, 2), (4, 17, 18, 2)]:
        assert model.compile(op(a, b, c, m)).service == fallback
    assert Model(profile, waves=1).compile(op(4, 17, 34)).service == fallback
    profile.pop("placement")
    assert Model(profile).compile(op(4, 17, 34)).service == fallback


def test_snapshot_sha(tmp_path):
    shutil.copytree(SOURCE, tmp_path / "x")
    (tmp_path / "x/run1.json").write_text("{}")
    with pytest.raises(ValueError, match="evidence"):
        calibrate(tmp_path / "x")


@pytest.mark.parametrize("waves,groups", [(4,2), (8,1), (2,2), (1,4)])
def test_resident_scope(waves, groups):
    from gpu_sim.engine import simulate
    from gpu_sim.state import create_state

    p = load()
    ops = [op(4,17,i) for i in (34,42,50,58)]
    kwargs = dict(waves=waves, groups=groups)
    base = simulate(dict(p, placement={}), ops, **kwargs)
    event = simulate(p, ops, **kwargs)
    assert event["period"] == base["period"]
    assert any("placement outside" in w for w in event["warnings"])
    state = create_state(p, detail=False, **kwargs)
    for x in ops:
        state.step(x)
    assert state.steady_state() == event
