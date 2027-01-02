"""CPU-only checks for one-pass proposals, independent of kernel/plugin data."""
from itertools import combinations, permutations

import pytest

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2, validate
from asm_opt.frontend import parse
from asm_opt.micro.domain import Domain
from asm_opt.micro.proof import certify
from asm_opt.micro.tiered import compile_paths
from asm_opt.micro.weighted import schedule
from gpu_sim.fast import Model, steady
from gpu_sim.profile import load


@pytest.fixture(scope="module")
def model():
    return Model(load())


@pytest.fixture(params=("C", "D", "E"))
def mode(request):
    return request.param


def domain_for(lines, *, extra=(), groups=(), positions=None):
    program = parse("\n".join(lines))
    if positions is None:
        positions = list(range(len(program.code)))
    return Domain(program, dependencies(program, extra), positions, [positions], groups)


def test_all_forward_graphs_on_four_nodes(model, mode):
    # Enumerate linear extensions independently of Space and the scheduler.
    ids = list(range(4))
    pairs = list(combinations(ids, 2))
    lines = [f"v_mov_b32 v{i + 1}, v0" for i in ids]
    for mask in range(1 << len(pairs)):
        edges = [pair for bit, pair in enumerate(pairs) if mask & (1 << bit)]
        feasible = {seq for seq in permutations(ids)
                    if all(seq.index(i) < seq.index(j) for i, j in edges)}
        domain = domain_for(lines, extra=[Edge(i, j, "Semantic", "opaque") for i, j in edges])
        order, report = schedule(domain, model, mode, loops=[dict(positions=ids, period=1)])
        assert tuple(order) in feasible
        assert report["mode"] == mode and report["candidates"] == 1
        assert report["cpu_seconds"] >= 0
        assert domain.ids == ids


def test_dynamic_queries_and_critical_path_rename_invariance(model, mode):
    def run(base, name):
        lines = [f".{name}:", f"v_mov_b32 v{base}, v0", f"v_mov_b32 v{base+1}, v0",
                 f"v_add_f32 v{base+2}, v{base+1}, v0", f"v_mul_f32 v{base+3}, v{base+2}, v0"]
        domain = domain_for(lines)
        order, report = schedule(domain, model, mode, loops=[dict(positions=domain.ids, period=1)])
        if mode == "C":
            assert report["previews"] == 0
            assert order[0] == 1  # longer chain takes precedence over an independent leaf
        else:
            assert report["previews"] > report["commits"] == len(order)
        assert order.index(1) < order.index(2) < order.index(3)
        return order

    assert run(1, "start") == run(50, "changed") == run(1, "start")


@pytest.mark.parametrize("read,wait", [
    ("global_load_b32 v2, v0, s[0:1]", "s_waitcnt vmcnt(0)"),
    ("ds_load_b32 v2, v0", "s_waitcnt lgkmcnt(0)"),
])
def test_mode2_reproof_and_independent_period_replay(model, mode, read, wait):
    lines = [MODE2, "v_mov_b32 v1, v0", read, wait, "v_add_f32 v3, v2, v0", DRAIN, "s_endpgm"]
    ids = list(range(1, 6))
    domain = domain_for(lines, positions=ids)
    loops = [dict(positions=ids, period=2)]
    order, report = schedule(domain, model, mode, loops=loops)
    assert order[0] == 0 and order[-2:] == [5, 6]
    assert order.index(2) < order.index(3) < order.index(4)
    validate(domain.p, order, mandatory=True)
    if order != domain.ids:
        certify(domain.p, domain.graph, order, {}, domain.allowed, domain.level, domain.scopes)
    rebuilt = parse("\n".join(lines[i] for i in order))
    validate(rebuilt, mandatory=True)
    (_, ops, steps), = compile_paths(rebuilt, loops, model)
    expected = steady([ops[i] for i in ids], steps)
    actual, = report["periods"]
    for key in ("period", "converged", "scope"):
        assert actual[key] == expected[key]


def test_atomic_block_and_pinned_boundary(model, mode):
    lines = [f"v_mov_b32 v{i}, v0" for i in range(1, 7)]
    domain = domain_for(lines, groups=[
        dict(id="pair", instructions=[1, 2], ordering="atomic"),
        dict(id="fixed", instructions=[3], ordering="pinned"),
    ])
    order, _ = schedule(domain, model, mode, loops=[dict(positions=domain.ids, period=1)])
    assert order.index(2) == order.index(1) + 1
    assert order[3] == 3 and set(order[:3]) == {0, 1, 2}


def test_reject_unknown_mode_and_failed_admission(model, mode, monkeypatch):
    domain = domain_for(["v_mov_b32 v1, v0", "v_mov_b32 v2, v0"])
    loops = [dict(positions=domain.ids, period=1)]
    with pytest.raises(ValueError):
        schedule(domain, model, "unknown", loops=loops)
    monkeypatch.setattr(domain, "accepts", lambda *args, **kwargs: False)
    with pytest.raises(ValueError):
        schedule(domain, model, mode, loops=loops)


def test_partial_or_repeated_region_rejected(model, mode):
    domain = domain_for([f"v_mov_b32 v{i}, v0" for i in range(1, 4)])
    for path in ([0, 1], [0, 1, 2, 0]):
        with pytest.raises(ValueError):
            schedule(domain, model, mode, loops=[dict(positions=path, period=1)])


def test_default_path_keeps_fixed_code_outside_regions(model, mode):
    lines = ["v_mov_b32 v1, v0", "v_mov_b32 v2, v0", "s_nop 0",
             "v_add_f32 v3, v0, v2", "v_mul_f32 v4, v1, v0", "s_endpgm"]
    domain = domain_for(lines)
    order, _ = schedule(domain, model, mode)
    assert order[2] == 2 and order[5] == 5
    assert set(order[:2]) == {0, 1} and set(order[3:5]) == {3, 4}


@pytest.mark.parametrize("mode", ["D", "E"])
def test_independent_work_hides_dependency_stall(model, mode):
    domain = domain_for(["v_mov_b32 v1, v0", "v_add_f32 v2, v1, v0", "v_mov_b32 v3, v0"])
    loops = [dict(positions=domain.ids, period=1)]
    order, _ = schedule(domain, model, mode, loops=loops)
    (_, ops, _), = compile_paths(domain.p, loops, model)
    scores = {seq: steady([ops[i] for i in seq])["period"] for seq in permutations(domain.ids)
              if seq.index(0) < seq.index(1)}
    assert scores[tuple(order)] == min(scores.values()) < scores[tuple(domain.ids)]


def test_periodic_windows_account_for_loop_carried_dependency(model):
    domain = domain_for([".loop:", "v_add_f32 v2, v1, v0", "v_mul_f32 v1, v2, v0",
                         "v_mov_b32 v3, v0", "s_branch .loop"])
    loops = [dict(positions=domain.ids, period=2)]
    order, report = schedule(domain, model, "E", loops=loops)
    (_, ops, steps), = compile_paths(domain.p, loops, model)
    window, = report["windows"]
    assert window["recurrence"] == ops[0].latency + ops[1].latency
    assert window["target"] >= max(window["resource"], window["recurrence"])
    assert report["periods"][0]["period"] == steady([ops[i] for i in order], steps)["period"]


def test_replay_shared_region_across_paths(model, mode):
    lines = ["v_mov_b32 v1, v0", "v_mov_b32 v2, v0", "v_add_f32 v3, v2, v0",
             "s_cbranch_scc0 .exit", "s_nop 0", ".exit:", "s_nop 0"]
    domain = domain_for(lines)
    paths = [dict(positions=ids, period=1) for ids in ([0, 1, 2, 3, 5], domain.ids)]
    order, report = schedule(domain, model, mode, loops=paths)
    assert order == schedule(domain, model, mode, loops=paths[:1])[0]
    assert report["regions"] == report["candidates"] == 1
    assert len(report["periods"]) == 2
    for (ids, ops, steps), row in zip(compile_paths(domain.p, paths, model), report["periods"]):
        assert row["period"] == steady([ops[order[i]] for i in ids], steps)["period"]
