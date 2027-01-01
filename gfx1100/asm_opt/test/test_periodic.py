"""Model-driven scheduling independent of operator-specific bindings."""
from functools import partial
from itertools import permutations
from types import SimpleNamespace
from dataclasses import replace

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import MODE2, DRAIN, validate
from asm_opt.frontend import parse
from asm_opt.micro import bridge
from asm_opt.preschedule import periodic
from asm_opt.space import Space
from asm_opt.timing import TimingContract, IssueWindow
from gpu_sim.fast import Model, Op, steady
from gpu_sim.profile import load


def test_carried_graph_contracts_paths_and_multiple_traversals():
    f = [(0, 1, 2), (1, 2, 3), (3, 4, 7)]
    b = [(2, 3, 4), (4, 0, 1), (1, 1, 5)]
    assert periodic._recurrence(f, b) == 8.5
    assert periodic._recurrence(f, b[:1]) == 0
    assert periodic._recurrence(f, []) == 0
    assert periodic._recurrence(f, b + [(0, 0, 19)]) == 19


def test_calendar_uses_unrolled_steps_and_cyclic_read_before_write():
    x = Op((1,), (2,), 0, 2, 6, 1, -1, (), 0, 0, 0)
    y = replace(x, read=(2,), write=(1,), latency=4)
    z = replace(x, read=(), write=(3,), latency=1)
    ops = {7: x, 9: y, 10: z}
    w = IssueWindow(1, 2, 3, 0, 8)
    timing = TimingContract(8, 2, {7:w, 9:w}, {}, (), "bound", 1)
    cal = periodic.calendar(list(ops), ops, 2, timing)
    assert cal.report["res_mii"] == 3
    assert cal.report["rec_mii"] == 5
    assert cal.report["interval"] == 8
    assert cal.earliest[9] == 6 and cal.latest[7] == 9
    assert cal.preferred == {7:2, 9:6}
    assert periodic.calendar(list(ops), ops, 1, timing).preferred == {}


def test_small_list_schedule_matches_exhaustive_steady_oracle():
    ids = [0, 1, 2, 3]
    view = Space([0, 1, 0, 0])
    domain = SimpleNamespace(ids=ids, regions=[(ids, view, view, None)])
    x = Op((), (1,), 3, 1, 3, 1, -1, (), 0, 0, 0)
    ops = {0: x, 1: replace(x, read=(1,), write=(), latency=1),
           2: replace(x, write=(), latency=1), 3: replace(x, write=(), latency=1)}
    def score(order):
        return steady([ops[i] for i in order])["period"]
    cal = periodic.calendar(ids, ops, 1)
    order = periodic.arrange(domain, (ids, ops, 1), cal, "lead")
    oracle = min(score(p) for p in permutations(ids) if view.legal(p))
    assert view.legal(order)
    assert score(order) == oracle < score(ids)


@pytest.mark.parametrize("read,wait", [("ds_load_b32 v3, v0", "s_waitcnt lgkmcnt(0)"),
                                      ("global_load_b32 v3, v0, s[0:1]", "s_waitcnt vmcnt(0)")])
def test_bridge_uses_existing_semantic_and_counter_proofs(read, wait):
    p = parse("\n".join([MODE2, read, wait, "v_mul_f32 v4, v3, v5",
                         "v_add_f32 v9, v8, v6", DRAIN, "s_endpgm"]))
    loops = [dict(positions=list(range(1,6)), period=1)]
    schedule = partial(periodic.merge_orders, timing=None, parent=list(range(7)))
    def collect(extra):
        out = []
        for name, child, proof in bridge.variants(p, loops, model=Model(load()), extra=extra,
                                                  fixed_only=True, scheduler=schedule):
            assert "periodic" in name
            validate(child, mandatory=True)
            seq = proof["depctr"]["merged_order"]
            assert seq.index(1) < seq.index(2) < seq.index(3)
            out.append(seq)
        return out
    assert any(seq.index(4) < seq.index(2) for seq in collect([]))
    assert all(seq.index(4) > seq.index(2) for seq in collect([Edge(2, 4, "Semantic", "guard")]))


def test_pressure_breaks_issue_tie_by_queued_service():
    from gpu_sim.fast import State
    state = State()
    state.ports[1] = 10
    first = Op((), (), 1, 1, 4, 1, 1, (), 16, 0, 1)
    ops = {0: first, 1: replace(first, port=2, counter=0)}
    cal = periodic.calendar([0, 1], ops, 1)
    # Outstanding scalar work fixes the same finish bound for both options.
    work = [0, 1, 1, 20]
    j, child = periodic._choose("pressure", state, ops, [0, 1], cal, 0, work)
    assert j == 1 and child.pending[0] and state.pending[0] == []
