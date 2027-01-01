from collections import Counter
from random import Random
from gpu_sim.fast import Model
from gpu_sim.isa import decode
from gpu_sim.profile import load
from asm_opt.micro.tiered import choices, search
from asm_opt.frontend import parse
from asm_opt.analysis import dependencies


def test_ready_and_local():
    model = Model(load())
    ops = [model.compile(decode("v_mov_b32 v1, v0"))] * 5
    rows = list(choices([0, 0, 1, 2, 12], ops, 4, Random(13), Counter()))
    assert {name for name, _ in rows} == {"fast_beam", "local", "random", "critical"}
    for _, seq in rows:
        assert seq.index(0) < seq.index(2) < seq.index(4)
        assert seq.index(1) < seq.index(3) < seq.index(4)


def test_bounded():
    p = parse("ds_load_b128 v[40:43], v80\ns_add_u32 s1, s2, s3\ns_waitcnt 0")
    args = (
        p,
        dependencies(p, []),
        set(range(3)),
        [dict(positions=[0, 1, 2], period=1)],
        Model(load()),
        1,
    )
    rows, stats = search(*args, budget=8, keep=3)
    assert rows[0]["family"] == "parent"
    assert 1 <= stats["steady"] <= stats["fast"] <= 8
    assert (rows, stats) == search(*args, budget=8, keep=3)


def test_numerical_convergence_is_not_promotion():
    import pytest
    from asm_opt.micro.tiered import compile_paths, advice
    from asm_opt.schedule import schedule
    src = "v_add_f32 v2, v3, v4"
    loops = [dict(positions=[0], period=1)]
    p = parse(src)
    paths = compile_paths(p, loops, Model(load()))
    result = advice(paths, [0])
    assert result["coverage"] == "heuristic" and result["advisory_rank"]
    assert not result["promotion"]
    profile = dict(load(), operating_point={"gfx_mhz": 2000})
    with pytest.raises(ValueError, match="diagnostic"):
        compile_paths(p, loops, Model(profile))
    with pytest.raises(ValueError, match="diagnostic"):
        schedule([src], profile=profile)


def test_period_reuse_requires_identical_compiled_paths_and_step_count():
    from dataclasses import replace
    from asm_opt.micro.tiered import _period, score
    from gpu_sim.fast import steady

    op = Model(load()).compile(decode("v_mov_b32 v1, v0"))
    _period.cache_clear()
    for inst, steps in [(op, 1), (op, 1), (op, 2), (replace(op, issue=2), 1)]:
        want = steady([inst], steps)
        assert score([([0], {0: inst}, steps)], [0], True) == (
            want["period"], want["converged"])
    assert _period.cache_info().hits == 1
    assert _period.cache_info().misses == 3


def test_opcode_reuse_cannot_cross_profile_or_occupancy():
    from types import SimpleNamespace
    from asm_opt.micro.tiered import proposal_model
    space = SimpleNamespace(model=load(), launch_waves=1)
    first = proposal_model(space)
    assert proposal_model(space) is first
    space.launch_waves = 2
    second = proposal_model(space)
    assert second is not first
    space.model["assumptions"]["memory_queue"]["vmcnt"] += 1
    assert proposal_model(space) is not second
